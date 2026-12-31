"""Deck math: draw odds, land counts and colored-source counts. Offline, stdlib only.

Pure functions, so other skill scripts can import them:

    import deckmath
    deckmath.prob_at_least(60, 4, 7, 1)        # P(at least one of 4 copies in a 7-card hand)
    deckmath.cards_seen(3, on_play=True)       # cards seen by your turn 3 draw
    deckmath.recommended_lands(60, 2.4, 4)     # Karsten's land-count regression
    deckmath.sources_needed(60, 24, pips=2, turn=2)   # colored sources for a CC two-drop
    deckmath.mana_report(cards, ...)            # full report for a resolved decklist

The land formula and the colored-source method follow Frank Karsten's 2022
TCGplayer articles ("How Many Lands Do You Need in Your Deck? An Updated
Analysis" and "How Many Sources Do You Need to Consistently Cast Your Spells?
A 2022 Update"). Karsten built his source tables by simulation, with London
mulligans. Here the same question is answered exactly with the hypergeometric
distribution, without mulligans:

    the smallest number of sources S such that, among the games where you have
    hit your land drops by turn T (at least T lands among the cards seen),
    at least P of the lands are sources of the color, with probability
    >= 90% for a one-drop, +1 percentage point per mana value above one.

For 60-card decks this matches his published numbers within about one source;
for 99-card Commander decks it comes out a few sources higher (more
conservative), because the free Commander mulligan is not modeled.
"""

from __future__ import annotations

import re
from collections import Counter
from math import comb
from typing import Dict, Iterable, List, Optional

COLORS = "WUBRG"
BASIC_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}

# --------------------------------------------------------------- probability


def hypergeom_pmf(population: int, successes: int, draws: int, k: int) -> float:
    """P(exactly k successes) drawing `draws` cards without replacement."""
    if k < 0 or k > successes or k > draws or draws - k > population - successes:
        return 0.0
    return comb(successes, k) * comb(population - successes, draws - k) / comb(population, draws)


def prob_at_least(population: int, successes: int, draws: int, k: int = 1) -> float:
    """P(at least k successes) drawing `draws` cards from `population`."""
    draws = max(0, min(draws, population))
    return sum(hypergeom_pmf(population, successes, draws, i) for i in range(k, min(successes, draws) + 1))


def cards_seen(turn: int, on_play: bool = True, first_turn_draw: bool = False, hand_size: int = 7) -> int:
    """Cards seen by the given turn's draw step. Turn 0 is the opening hand.

    On the play you skip your first draw, unless first_turn_draw is set:
    multiplayer Commander games let the first player draw on turn 1 too.
    """
    if turn <= 0:
        return hand_size
    skipped = 1 if on_play and not first_turn_draw else 0
    return hand_size + turn - skipped


def draw_odds(deck_size: int, copies: int, max_turn: int = 5, at_least: int = 1,
              first_turn_draw: bool = False, hand_size: int = 7) -> List[dict]:
    """Rows of P(at least `at_least` copies seen) for the opening hand and each turn, on the play and draw."""
    rows = []
    for t in range(0, max_turn + 1):
        play = cards_seen(t, True, first_turn_draw, hand_size)
        draw = cards_seen(t, False, first_turn_draw, hand_size)
        rows.append({
            "turn": t,
            "cards_seen_play": play,
            "cards_seen_draw": draw,
            "on_play": prob_at_least(deck_size, copies, play, at_least),
            "on_draw": prob_at_least(deck_size, copies, draw, at_least),
        })
    return rows


# ----------------------------------------------------------------- land count

def recommended_lands(deck_size: int, avg_mv: float, cheap_draw_ramp: int = 0,
                      companion: bool = False, commander: bool = False) -> dict:
    """Karsten's 2022 land-count regression.

    60 cards: 19.59 + 1.90 * avg MV - 0.28 * cheap draw/ramp + 0.27 * companion
    99-card Commander (deck without the commander): 31.42 + 3.13 * avg MV - 0.28 * cheap draw/ramp
    Other sizes (40-card Limited, 80-card, ...) scale the 60-card formula, which
    Karsten calls a rough guide; Limited decks often want a land more for colors.
    avg MV is the average mana value of the nonland cards (X counts as 0).
    """
    if commander:
        value = 31.42 + 3.13 * avg_mv - 0.28 * cheap_draw_ramp
        basis = "Karsten 2022, 99-card Commander formula"
    else:
        scale = deck_size / 60.0
        value = (19.59 + 1.90 * avg_mv) * scale - 0.28 * cheap_draw_ramp + 0.27 * (1 if companion else 0)
        basis = ("Karsten 2022, 60-card formula" if deck_size == 60
                 else f"Karsten 2022 60-card formula scaled to {deck_size} cards (rough guide)")
    return {"lands": round(value, 1), "rounded": int(round(value)), "basis": basis}


# ------------------------------------------------------------ colored sources

def source_threshold(turn: int) -> float:
    """Target probability: 90% on turn 1, one point more per turn (Karsten 2022)."""
    return min(0.90 + 0.01 * (max(turn, 1) - 1), 0.99)


def prob_sources(deck_size: int, lands: int, sources: int, seen: int, pips: int, turn: int) -> float:
    """P(at least `pips` sources among the cards seen | at least `turn` lands seen)."""
    others = lands - sources
    spells = deck_size - lands
    hit = total = 0
    for s in range(0, min(sources, seen) + 1):
        for o in range(0, min(others, seen - s) + 1):
            rest = seen - s - o
            if rest > spells or s + o < turn:
                continue
            ways = comb(sources, s) * comb(others, o) * comb(spells, rest)
            total += ways
            if s >= pips:
                hit += ways
    return hit / total if total else 0.0


def sources_needed(deck_size: int, lands: int, pips: int, turn: int, *,
                   on_play: bool = True, first_turn_draw: bool = False,
                   threshold: Optional[float] = None) -> Optional[int]:
    """Fewest sources of one color to cast a spell with `pips` of it on `turn`.

    Returns None when even an all-source mana base can't reach the target
    (too few lands for the turn).
    """
    turn = max(turn, 1)
    target = source_threshold(turn) if threshold is None else threshold
    seen = cards_seen(turn, on_play, first_turn_draw)
    for s in range(0, lands + 1):
        if prob_sources(deck_size, lands, s, seen, pips, turn) >= target:
            return s
    return None


def land_drop_odds(deck_size: int, lands: int, max_turn: int = 6, *,
                   on_play: bool = True, first_turn_draw: bool = False) -> List[dict]:
    """P(at least T lands by turn T) for T = 1..max_turn (no mulligans)."""
    return [{"turn": t, "probability": prob_at_least(deck_size, lands, cards_seen(t, on_play, first_turn_draw), t)}
            for t in range(1, max_turn + 1)]


# ----------------------------------------------------------- card inspection
# These read the face dicts from the `cards` table (mana_cost, types, subtypes,
# text, mana_value). Only the front face (side 'a' or the only face) is passed
# unless noted.

PIP = re.compile(r"\{([^}]+)\}")


def count_pips(mana_cost: Optional[str]) -> Counter:
    """Colored pips per color in a mana cost. Hybrid and Phyrexian symbols are skipped
    (they can be paid another way); {2/W} counts as nothing too."""
    out: Counter = Counter()
    for sym in PIP.findall(mana_cost or ""):
        if sym in COLORS:
            out[sym] += 1
    return out


def is_land(face: dict) -> bool:
    return "Land" in (face.get("types") or "").split()


def produced_colors(face: dict) -> set:
    """Colors of mana a land (face) can make or fetch, from its types and Oracle text."""
    colors = set()
    for sub in (face.get("subtypes") or "").split():
        if sub in BASIC_TYPES:
            colors.add(BASIC_TYPES[sub])
    text = face.get("text") or ""
    for clause in re.findall(r"\b[Aa]dd ([^.]*)", text):
        colors |= {c for c in re.findall(r"\{([WUBRG])\}", clause)}
        if re.search(r"any (?:one )?(?:color|type)|any combination of colors|commander's color identity", clause):
            colors |= set(COLORS)
    for target in re.findall(r"[Ss]earch your library for ([^.]*?)cards?\b", text):
        found = {BASIC_TYPES[w] for w in re.findall(r"Plains|Island|Swamp|Mountain|Forest", target)}
        if found:
            colors |= found
        elif "basic land" in target:
            colors |= set(COLORS)
    return colors


CHEAP_DRAW_RAMP = re.compile(
    r"\bdraws? (?:a|an|one|two|three|\w+) cards?\b"
    r"|\b[Aa]dd (?:\{|one mana|two mana|three mana|mana)"
    r"|[Ss]earch your library for (?:a|an|up to \w+) (?:basic )?(?:land|Forest|Plains|Island|Swamp|Mountain)"
    r"|\bcreate (?:a|an|two|three|\w+) (?:tapped )?Treasure",
)


def is_cheap_draw_or_ramp(face: dict) -> bool:
    """Nonland card with mana value <= 2 that draws cards or makes/fetches mana (Karsten's adjustment)."""
    if is_land(face):
        return False
    mv = face.get("mana_value") or 0
    return mv <= 2 and bool(CHEAP_DRAW_RAMP.search(face.get("text") or ""))


# ----------------------------------------------------------------- the report

def mana_report(cards: Iterable[dict], *, commander_format: bool = False,
                companion: bool = False, deck_colors: Optional[str] = None,
                cheap_draw_ramp: Optional[int] = None) -> dict:
    """Land count, curve and color-source analysis for a resolved deck.

    `cards` are dicts with: name, qty, section ('commander', 'main'),
    faces (rows from the `cards` table, front face first) and optionally
    rarity (for spell/land MDFCs, which Karsten counts as 0.38 land, or 0.74 if mythic).
    Sideboard and maybeboard cards should not be passed.
    """
    cards = list(cards)
    main = [c for c in cards if c["section"] == "main"]
    commanders = [c for c in cards if c["section"] == "commander"]
    deck_size = sum(c["qty"] for c in main)
    extra = bool(commander_format)  # multiplayer Commander: the first player draws on turn 1

    lands = 0
    mdfc_lands = 0.0
    mdfc_names: List[str] = []
    mdfc_count = 0
    sources: Counter = Counter()
    source_cards: Dict[str, List[str]] = {c: [] for c in COLORS}
    nonland_mv: List[float] = []
    curve: Counter = Counter()
    cheap: List[str] = []
    pip_totals: Counter = Counter()
    spells = []  # (name, pips Counter, turn, section)

    for c in cards:
        faces = c["faces"]
        front = faces[0]
        back_land = next((f for f in faces[1:] if is_land(f)), None)
        if c["section"] == "main" and is_land(front):
            lands += c["qty"]
            for col in produced_colors(front):
                sources[col] += c["qty"]
                source_cards[col].append(c["name"])
            continue
        if c["section"] == "main" and back_land is not None and front.get("layout") == "modal_dfc":
            weight = 0.74 if (c.get("rarity") or "").lower() == "mythic" else 0.38
            mdfc_lands += weight * c["qty"]
            mdfc_names.append(c["name"])
            mdfc_count += c["qty"]
            for col in produced_colors(back_land):
                sources[col] += c["qty"]
                source_cards[col].append(c["name"] + " (back)")
        mv = float(front.get("mana_value") or 0)
        pips = count_pips(front.get("mana_cost"))
        turn = max(int(mv), sum(pips.values()), 1)
        spells.append((c["name"], pips, turn, c["section"]))
        if c["section"] == "main":
            nonland_mv += [mv] * c["qty"]
            curve[min(int(mv), 7)] += c["qty"]
            for col, n in pips.items():
                pip_totals[col] += n * c["qty"]
            if is_cheap_draw_or_ramp(front):
                cheap.append(c["name"])

    avg_mv = sum(nonland_mv) / len(nonland_mv) if nonland_mv else 0.0
    n_cheap = cheap_draw_ramp if cheap_draw_ramp is not None else sum(
        c["qty"] for c in main if c["name"] in set(cheap))
    rec = recommended_lands(deck_size, avg_mv, n_cheap, companion=companion,
                            commander=commander_format and deck_size >= 90)

    # Which colors count: the commander's identity, or the colors the spells use.
    allowed = set(deck_colors) if deck_colors is not None else (
        {col for _, p, _, _ in spells for col in p} | {col for col in COLORS if sources[col]})
    effective_lands = lands + mdfc_count  # an MDFC can be played as a land
    colors = {}
    for col in COLORS:
        if col not in allowed:
            continue
        worst = None
        for name, pips, turn, section in spells:
            if not pips.get(col):
                continue
            need = sources_needed(deck_size, max(effective_lands, 1), pips[col], turn,
                                  on_play=True, first_turn_draw=extra) if deck_size else None
            key = (need if need is not None else 10 ** 6, pips[col], -turn)
            if worst is None or key > worst["_key"]:
                worst = {"_key": key, "card": name, "pips": pips[col], "turn": turn,
                         "needed": need, "section": section}
        have = sources[col]
        entry = {"sources": have, "pips_in_deck": pip_totals[col]}
        if worst:
            worst.pop("_key")
            entry["hardest_card"] = worst
            entry["needed"] = worst["needed"]
            entry["short_by"] = max(0, worst["needed"] - have) if worst["needed"] is not None else None
        colors[col] = entry

    return {
        "deck_size": deck_size,
        "lands": lands,
        "mdfc_lands": mdfc_names,
        "land_equivalents": round(lands + mdfc_lands, 2),
        "avg_mana_value": round(avg_mv, 2),
        "nonland_cards": len(nonland_mv),
        "curve": {("7+" if k == 7 else str(k)): v for k, v in sorted(curve.items())},
        "cheap_draw_ramp": {"count": n_cheap, "cards": cheap},
        "recommended_lands": rec,
        "land_drops": land_drop_odds(deck_size, effective_lands, 6, on_play=True, first_turn_draw=extra)
        if deck_size else [],
        "colors": colors,
        "commanders": [c["name"] for c in commanders],
        "assumptions": ("On the play" + (", drawing on turn 1 (multiplayer Commander)" if extra else "") +
                        "; target 90% for one-drops +1 point per mana value, given you hit your "
                        "land drops; no mulligans. Sources count lands (and MDFC land backs) "
                        "only, not mana rocks or dorks."),
    }
