"""Turn Oracle text into the simple card model that goldfish.py plays with.

Standard library only, no database access. ``read_card(name, faces)`` takes the
face dicts from the `cards` table (front face first) and returns a SimCard: its
cost, what mana it makes, and the few effects that matter when a deck plays
alone (cards drawn, lands fetched, Treasure, damage, creature tokens).

This is pattern matching, not a rules engine. Whatever a pattern doesn't cover
does nothing in the simulation, and `SimCard.notes` says so, so the reader can
judge the result or correct a card with ``apply_override`` (``--treat``).

Mana is counted in units. Each unit is a bitmask of the colors it could be, so
a Command Tower is one unit of W|U|B|R|G and a Sol Ring is two units of C.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from itertools import combinations
from typing import FrozenSet, List, Optional, Tuple

BIT = {"W": 1, "U": 2, "B": 4, "R": 8, "G": 16, "C": 32}
ANY = 31  # any color (not colorless)
BASIC_TYPES = {"Plains": 1, "Island": 2, "Swamp": 4, "Mountain": 8, "Forest": 16}
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10}
NUM = r"(\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten)"
PERMANENTS = {"Creature", "Artifact", "Enchantment", "Planeswalker", "Battle", "Land"}

Units = Tuple[int, ...]


def number(word: str) -> int:
    return int(word) if word.isdigit() else WORDS.get(word.lower(), 1)


@dataclass(frozen=True)
class Fetch:
    """Which lands a "search your library" effect can find."""
    basic: bool = False
    subtypes: FrozenSet[str] = frozenset()  # empty = any type

    def matches(self, card: "SimCard") -> bool:
        return (card.is_land and (card.is_basic or not self.basic)
                and (not self.subtypes or bool(self.subtypes & card.subtypes)))


@dataclass
class Effect:
    draw: int = 0
    draw_x: bool = False  # draws X cards
    discard: int = 0
    new_hand: bool = False  # discards or shuffles away the hand before drawing (Wheel of Fortune)
    ramp: int = 0         # lands put onto the battlefield
    ramp_tapped: bool = True
    land_to_hand: int = 0
    fetch: Fetch = field(default_factory=Fetch)
    treasure: int = 0     # one-shot mana of any color
    ritual: Units = ()    # mana that disappears at end of turn
    land_drops: int = 0   # extra land plays this turn
    damage: int = 0
    tokens: int = 0       # total power of creature tokens made

    def __bool__(self) -> bool:
        return bool(self.draw or self.draw_x or self.ramp or self.land_to_hand or self.treasure
                    or self.ritual or self.land_drops or self.damage or self.tokens)


@dataclass
class SimCard:
    name: str
    is_land: bool = False
    is_basic: bool = False
    is_creature: bool = False
    is_permanent: bool = False
    subtypes: FrozenSet[str] = frozenset()
    # Casting. `pips` holds one color mask per colored (or {C}) symbol.
    castable: bool = True
    cost: int = 0
    pips: Units = ()
    x: int = 0
    checks: Tuple[Tuple[int, int], ...] = ()
    # Mana: units it taps for every turn, or once (Lotus Petal, Mana Vault).
    mana: Units = ()
    one_shot: Units = ()
    mana_immediate: bool = True  # can be used the turn it arrives
    # Lands.
    tapped: str = ""       # "" never, "always", or a condition: see goldfish.enters_tapped
    tapped_n: int = 0
    tapped_types: FrozenSet[str] = frozenset()
    min_lands: int = 0     # Temple of the False God
    sac_lands: int = 0     # other lands sacrificed as it enters (Lotus Field)
    bounce: bool = False   # returns a land to hand (Azorius Chancery)
    fetchland: Optional[Fetch] = None
    land_back: Optional["SimCard"] = None  # spell // land cards
    # Battlefield.
    power: int = 0
    power_x: bool = False  # enters with X +1/+1 counters
    haste: bool = False
    leaves: bool = False   # sacrificed for its effect, so it never attacks
    extra_land_drops: int = 0
    on_cast: Effect = field(default_factory=Effect)
    each_turn: Effect = field(default_factory=Effect)
    notes: List[str] = field(default_factory=list)
    overridden: bool = False

    @property
    def is_mana(self) -> bool:
        """Accelerates mana: rocks, dorks, land ramp, Treasure makers, extra land drops."""
        return not self.is_land and bool(self.mana or self.one_shot or self.on_cast.ramp or self.on_cast.treasure
                                         or self.each_turn.ramp or self.each_turn.treasure or self.extra_land_drops)

    @property
    def is_ritual(self) -> bool:
        return bool(self.on_cast.ritual) and not self.is_permanent

    @property
    def held(self) -> bool:
        """An instant or sorcery with nothing to do in a solo game (removal, counterspells)."""
        return not self.is_land and not self.is_permanent and not self.on_cast

    @property
    def role(self) -> str:
        if self.is_land:
            return "land"
        if not self.castable:
            return "uncastable"
        if self.is_mana or self.is_ritual:
            return "mana"
        if self.held:
            return "held"
        if self.on_cast.draw or self.on_cast.draw_x or self.each_turn.draw or self.on_cast.land_to_hand:
            return "draw"
        if self.is_creature:
            return "creature"
        if self.on_cast or self.each_turn:
            return "damage"
        return "no effect"


# ---------------------------------------------------------------------- costs

def parse_cost(raw: Optional[str]) -> Tuple[int, Units, int]:
    """(total mana with X = 0, color masks of the colored pips, number of X symbols)."""
    total, pips, x = 0, [], 0
    for sym in re.findall(r"\{([^}]+)\}", raw or ""):
        if sym.isdigit():
            total += int(sym)
        elif sym == "X":
            x += 1
        elif "P" in sym.split("/"):
            continue  # Phyrexian mana: pay 2 life
        elif sym.startswith("2/"):
            total += 1  # monocolored hybrid: the deck normally has the color
            pips.append(BIT.get(sym[2:], ANY))
        else:
            mask = 0
            for part in sym.split("/"):
                mask |= BIT.get(part, 0)
            total += 1
            if mask:  # {S} and other odd symbols count as generic
                pips.append(mask)
    return total, tuple(pips), x


def cost_checks(pips: Units) -> Tuple[Tuple[int, int], ...]:
    """(colors, units needed) pairs that decide whether a pool can pay the pips.

    By Hall's theorem the pips can be matched to different mana units exactly
    when, for each union S of pip colors, at least as many units can make a
    color in S as there are pips that only accept colors in S.
    """
    distinct = set(pips)
    unions = set()
    for r in range(1, len(distinct) + 1):
        for combo in combinations(distinct, r):
            mask = 0
            for m in combo:
                mask |= m
            unions.add(mask)
    return tuple((s, sum(1 for p in pips if p & ~s == 0)) for s in sorted(unions))


# ----------------------------------------------------------------------- mana

def _mana_units(clause: str) -> Tuple[Units, bool]:
    """Units made by the text after "Add", and whether the amount was a guess."""
    variable = bool(re.search(r"\bfor each\b|\bequal to\b|\bX\b|amount of", clause))
    groups = [g for g in re.split(r",\s*(?:or\s+)?|\s+or\s+", clause.split(" for each")[0]) if "{" in g]
    options = []
    for g in groups:
        masks = tuple(BIT[s] for s in re.findall(r"\{([WUBRGC])\}", g))
        if masks:
            options.append(masks)
    if options:
        if variable:
            return (union(options),), True
        if len(options) == 1:
            return options[0], False
        return (union(options),) * max(len(o) for o in options), False
    m = re.match(r"\s*(?:an additional )?" + NUM + r"\b.*\bmana\b", clause)
    if m and not variable:
        return (ANY,) * number(m.group(1)), False
    return ((ANY,), True) if "mana" in clause else ((), False)


def union(options) -> int:
    mask = 0
    for o in options:
        for m in o:
            mask |= m
    return mask


ABILITY = re.compile(r"^(?:[A-Z][a-z]+ \u2014 )?(?P<cost>[^:\"]*\{T\}[^:\"]*): (?P<text>(?:Add|For each) .*)$")


def _read_mana(card: SimCard, lines: List[str]) -> None:
    """Fill in card.mana / card.one_shot from its "{T}: Add ..." abilities and basic land types."""
    best: List[int] = []
    any_mask = 0
    once: Units = ()
    if card.is_land:
        for t in card.subtypes:
            any_mask |= BASIC_TYPES.get(t, 0)
    if any_mask:
        best = [any_mask]
    for line in lines:
        m = ABILITY.match(line)
        if not m:
            continue
        cost, text = m.group("cost"), m.group("text")
        sacrificed = "Sacrifice ~" in cost
        # What is left of the cost after the parts we understand must be empty.
        rest = re.sub(r"\{[^}]*\}|Pay \d+ life|Sacrifice ~|Remove an? \w+ counter from ~|[,\s]", "", cost)
        clause = text.split("dd ", 1)[-1].split(".")[0]
        units, guessed = _mana_units(clause)
        if "counter on ~" in clause:
            units = ()  # Everflowing Chalice: starts with nothing
        if rest or not units:
            card.notes.append("a mana ability with an extra cost is ignored")
            continue
        if guessed:
            card.notes.append("variable mana counted as 1")
        paid = parse_cost("".join(s for s in re.findall(r"\{[^}]*\}", cost) if s not in ("{T}", "{Q}")))[0]
        if paid:  # a Signet turns 1 mana into 2: one extra mana of either color
            units = (union([units]),) * (len(units) - paid)
        if not units:
            continue  # filters mana without adding any
        needs = re.search(r"Activate only if you control " + NUM + r" or more lands", text)
        if needs:
            card.min_lands = number(needs.group(1))
        elif re.search(r"Activate only if|Spend this mana only|exiled card|among", text):
            card.notes.append("mana restriction ignored")
        if sacrificed and not card.is_land:
            once = max(once, units, key=len)
        elif "Spend this mana only" in text and best and len(units) > len(best):
            continue  # e.g. Eldrazi Temple: keep the unrestricted amount
        elif len(units) > len(best):
            if len(units) == 1:
                any_mask |= units[0]
            best = list(units)
        elif len(units) == len(best) == 1:
            any_mask |= units[0]
    if len(best) == 1 and any_mask:
        best = [any_mask]
    # "Doesn't untap" rocks (Mana Vault, Grim Monolith) are worth their mana once.
    if best and any("~ doesn't untap during your untap step" in ln for ln in lines):
        once, best = tuple(best), []
    card.mana, card.one_shot = tuple(best), once
    for line in lines:
        m = re.match(r"Each land is an? (\w+) in addition to its other land types", line)
        if m and card.is_land and not card.mana:  # Urborg, Tomb of Yawgmoth
            card.mana = (BASIC_TYPES.get(m.group(1), ANY),)
            card.notes.append("other lands don't gain its type")
        # Wild Growth, Utopia Sprawl
        m = re.match(r"Whenever enchanted (?:land|Forest) is tapped for mana, its controller adds (.*)", line)
        if m:
            clause = m.group(1).split(".")[0]
            card.mana = _mana_units(clause)[0] or (ANY,)
            card.mana_immediate = False


# -------------------------------------------------------------------- effects

CONDITION = re.compile(r"\b(?:if|unless|for each|equal to|where X|that many)\b", re.I)
DRAW = re.compile(r"\bdraws? " + NUM + r" (?:additional )?cards?\b(?! for each)", re.I)
TO_HAND = re.compile(r"\bput (?:up to )?" + NUM + r" of (?:them|those cards) into your hand", re.I)
EXILE_PLAY = re.compile(r"\bexile the top (?:" + NUM + r" )?cards? of your library", re.I)
DISCARD = re.compile(r"\bdiscards? " + NUM + r" cards?\b", re.I)
SEARCH = re.compile(r"\bsearch your library for (.*)", re.I)
DAMAGE = re.compile(r"\bdeals? (\d+) damage to (?:any target|target player|target opponent|each opponent|each player)", re.I)
LOSE = re.compile(r"\b(?:target|each) (?:opponent|player) loses (\d+) life", re.I)
# "create", not "creates": the latter is someone else (Beast Within, An Offer You Can't Refuse).
TOKEN = re.compile(r"\bcreate " + NUM + r" (?:tapped )?(?:and attacking )?(\d+)/\d+ [^.]*?creature tokens?", re.I)
TREASURE = re.compile(r"\bcreate " + NUM + r" (?:tapped )?Treasure tokens?", re.I)
LAND_FROM_HAND = re.compile(r"\byou may put (?:a|up to one) land card from your hand onto the battlefield", re.I)
PUT_BACK = re.compile(r"\bput " + NUM + r" cards? from your hand on (?:top|the bottom)", re.I)
# Spells that need something of an opponent's to point at.
NEEDS_TARGET = re.compile(r"^(?:Counter|Destroy|Exile) (?:up to one )?target (?![^.]*you control)", re.M)
LAND_DROP = re.compile(r"\bplay (?:up to )?(an|one|two|three) additional lands?", re.I)


def _read_search(sentence: str, eff: Effect) -> bool:
    m = SEARCH.search(sentence)
    if not m:
        return False
    what = re.split(r", (?:put|reveal|then)|\band put\b", m.group(1))[0]
    types = frozenset(t for t in BASIC_TYPES if t in what)
    if not types and "land" not in what:
        # A tutor: close enough to drawing the card you want.
        if re.search(r"into your hand", sentence):
            eff.draw += 1
            return True
        return False
    n = re.match(r"(?:up to )?" + NUM, what)
    count = number(n.group(1)) if n else 1
    eff.fetch = Fetch("basic" in what, types)
    if re.search(r"put one onto the battlefield", sentence):  # Cultivate
        eff.ramp += 1
        eff.land_to_hand += count - 1
    elif "onto the battlefield" in sentence:
        eff.ramp += count
    elif "into your hand" in sentence:
        eff.land_to_hand += count
    eff.ramp_tapped = "battlefield tapped" in sentence
    return bool(eff.ramp or eff.land_to_hand)


def read_effect(text: str) -> Tuple[Effect, bool]:
    """Sum the known effects in a piece of rules text. Second value: something was skipped."""
    eff, skipped = Effect(), False
    # Joins "search ... . Put them onto the battlefield" written as two sentences.
    text = re.sub(r"\. (Put (?:them|that card|those cards|it) onto)", r", \1", text)
    for sentence in re.split(r"(?<=[.!])\s+|\n", text):
        s = sentence.strip()
        if not s:
            continue
        if re.search(r"\bdraws? X cards\b", s, re.I):
            eff.draw_x = True
            continue
        if CONDITION.search(s):
            skipped = True
            continue
        found = _read_search(s, eff)
        if not found:
            if not re.search(r"\bopponents? (?:may )?draws?\b|\bcontroller (?:may )?draws?\b", s, re.I):
                for m in DRAW.finditer(s):
                    eff.draw += number(m.group(1))
                    found = True
            for rx in (TO_HAND, EXILE_PLAY):
                m = rx.search(s)
                if m and (rx is TO_HAND or re.search(r"\byou may (?:play|cast)\b", text)):
                    eff.draw += number(m.group(1) or "one")
                    found = True
        m = DISCARD.search(s)
        if m and not re.search(r"\bopponents?\b|\btarget player discards\b", s, re.I):
            eff.discard += number(m.group(1))
        if eff.draw and re.search(r"\b(?:discards?|shuffles?) (?:their|your) (?:hand|graveyard and hand|hand and graveyard)\b", text, re.I):
            eff.new_hand = True
        m = PUT_BACK.search(s)  # Brainstorm
        if m:
            eff.discard += number(m.group(1))
        for m in DAMAGE.finditer(s):
            eff.damage += int(m.group(1))
        for m in LOSE.finditer(s):
            eff.damage += int(m.group(1))
        for m in TOKEN.finditer(s):
            eff.tokens += number(m.group(1)) * int(m.group(2))
        for m in TREASURE.finditer(s):
            if "opponent" not in s:
                eff.treasure += number(m.group(1))
        m = LAND_DROP.search(s)
        if m:
            eff.land_drops += number(m.group(1))
        if LAND_FROM_HAND.search(s):  # Growth Spiral
            eff.land_drops += 1
        m = re.match(r"Add (.*?)\.?$", s, re.I)
        if m:
            units, guessed = _mana_units(m.group(1))
            eff.ritual += units
            skipped = skipped or guessed
    return eff, skipped


def _best_mode(text: str) -> str:
    """For "Choose one —" cards keep only the mode that does the most in a solo game."""
    if "\n\u2022" not in text or not re.search(r"\bchoose\b", text, re.I):
        return text
    head, *modes = text.split("\n\u2022")
    def worth(mode: str) -> int:
        e, _ = read_effect(mode)
        return 3 * (e.draw + e.ramp + e.treasure) + 2 * e.land_to_hand + e.damage + e.tokens
    return head.split("\n")[0] + "\n" + max(modes, key=worth)


# ----------------------------------------------------------------- whole cards

SELF = r"this (?:creature|land|artifact|enchantment|permanent|Aura|Equipment|Vehicle|Saga|Class|Case|Room|planeswalker|spell|card)\b"
ENTERS = re.compile(r"^When(?:ever)? (?:~ enters(?: the battlefield)?(?: or [^,]*)?|you cast ~), (.*)", re.I | re.S)
EACH_TURN = re.compile(r"^At the beginning of (?:your|each player's|each) (?:first main phase|precombat main phase|upkeep|"
                       r"draw step|end step|postcombat main phase|combat on your turn), (.*)|"
                       r"^At the beginning of combat on your turn, (.*)", re.I)
CHEAPER = re.compile(r"\bcosts? (?:up to )?(?:\{[^}]+\}|X) less to cast\b|rather than pay this spell's mana cost"
                     r"|^(?:Affinity|Delve|Convoke|Improvise|Evoke|Dash|Blitz|Emerge|Miracle|Madness|Spectacle|Foretell"
                     r"|Prowl|Suspend|Overload|Plot|Warp|Sneak|Impending)\b", re.M)
KEYWORD_LINE = re.compile(r"^[A-Z][a-z]+(?: [a-z]+)?(?:, [a-z]+(?: [a-z]+)?)*(?: (?:\{[^}]+\})+| \d+)?$")


def _normalize(name: str, face: dict) -> str:
    """Oracle text without reminder text or quoted (granted) abilities, with the card's own name as ~."""
    text = face.get("text") or ""
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.sub(r"\"[^\"]*\"", "", text)
    own = face.get("face_name") or name
    names = {own, own.split(",")[0]}
    if "Legendary" in (face.get("supertypes") or ""):
        names.add(own.split(" ")[0])  # "Atraxa enters"
    for n in sorted(names, key=len, reverse=True):
        if len(n) > 2:
            text = re.sub(r"(?<!\w)" + re.escape(n) + r"(?!\w)", "~", text)
    text = re.sub(SELF, "~", text, flags=re.I)
    return "\n".join(ln.strip() for ln in text.split("\n") if ln.strip())


def _read_land_entry(card: SimCard, text: str) -> None:
    """Whether a land enters tapped, and under which condition."""
    for s in re.split(r"(?<=\.)\s+|\n", text):
        if not re.search(r"\benters tapped\b", s) or "~" not in s and "it enters" not in s:
            continue
        types = frozenset(t for t in BASIC_TYPES if t in s)
        m = re.search(r"unless you control " + NUM + r" or (fewer|more) (other|basic) lands", s)
        if m:
            card.tapped = {"fewer": "unless_fewer", "more": "unless_more"}[m.group(2)]
            if m.group(3) == "basic":
                card.tapped = "unless_basics"
            card.tapped_n = number(m.group(1))
        elif re.search(r"If you control " + NUM + r" or more other lands", s):
            card.tapped = "unless_fewer"
            card.tapped_n = number(re.search(r"control " + NUM, s).group(1)) - 1
        elif "unless you control a" in s and types:
            card.tapped, card.tapped_types = "unless_type", types
        elif "two or more opponents" in s:
            card.tapped = "unless_multiplayer"
        elif "If you don't" in s and "you may pay" in text:
            card.tapped = ""  # shock lands: pay the life
        elif "If you don't" in s and "you may reveal" in text:
            shown = frozenset(t for t in BASIC_TYPES if re.search(r"you may reveal [^.]*" + t, text))
            card.tapped, card.tapped_types = ("unless_reveal", shown) if shown else ("always", frozenset())
        elif "unless" in s or s.startswith("If"):
            card.tapped = "always"
            card.notes.append("condition for entering untapped ignored")
        else:
            card.tapped = "always"
        return


def read_card(name: str, faces: List[dict]) -> SimCard:
    """Build the simulation model of one card. ``faces`` empty: an unknown card, never cast."""
    if not faces:
        return SimCard(name, castable=False, notes=["unknown card"])
    front = faces[0]
    types = set((front.get("types") or "").split())
    card = SimCard(
        name,
        is_land="Land" in types,
        is_basic="Basic" in (front.get("supertypes") or ""),
        is_creature="Creature" in types,
        is_permanent=bool(types & PERMANENTS),
        subtypes=frozenset((front.get("subtypes") or "").split()),
    )
    text = _normalize(name, front)
    lines = text.split("\n") if text else []
    if card.is_land:
        _read_mana(card, lines)
        _read_land_entry(card, text)
        card.bounce = "return a land you control to its owner's hand" in text
        back = next((f for f in faces[1:] if "Land" in (f.get("types") or "").split()), None)
        if back is not None and front.get("layout") == "modal_dfc":  # Pathways: either side
            other = read_card(name, [dict(back, layout="normal")])
            card.mana = (union([card.mana, other.mana]),)
        if re.search(r"\bsacrifice two (?:untapped )?lands\b", text):
            card.sac_lands = 2
        if "When you play another land, sacrifice ~" in text:
            card.notes.append("never sacrificed here")
        if not card.mana and re.search(r"~ is the chosen type", text):  # Multiversal Passage
            card.mana = (ANY,)
        if not card.mana:
            for line in lines:
                m = re.match(r"\{T\}(?:, Pay \d+ life)?, Sacrifice ~: (Search .*)", line) \
                    or re.match(r"When ~ enters, sacrifice it\. When you do, (search .*)", line)
                eff = read_effect(m.group(1))[0] if m else Effect()
                if eff.ramp:
                    card.fetchland = eff.fetch
                    if eff.ramp_tapped:
                        card.tapped = "always"
            if card.fetchland is None:
                card.notes.append("makes no mana here")
        return card

    if not front.get("mana_cost") and (front.get("layout") != "meld"):
        card.castable = False
        card.notes.append("no mana cost, so it is never cast")
    card.cost, card.pips, card.x = parse_cost(front.get("mana_cost"))
    card.checks = cost_checks(card.pips)
    if CHEAPER.search(text):
        card.notes.append("cheaper or alternative cost ignored")
    for f in faces[1:]:
        if front.get("layout") == "modal_dfc" and "Land" in (f.get("types") or "").split():
            card.land_back = read_card(name, [dict(f, layout="normal")])

    if card.is_permanent:
        if card.is_creature:
            power = front.get("power") or "0"
            card.power = int(power) if power.isdigit() else 0
            if not power.isdigit():
                card.notes.append("variable power counted as 0")
            m = re.search(r"~ enters with (X|" + NUM[1:-1] + r") \+1/\+1 counters? on it(?=\.|$)", text, re.M)
            if m and m.group(1) == "X":
                card.power_x = True
            elif m:
                card.power += number(m.group(1))
            keywords = {k.strip() for k in (front.get("keywords") or "").split(",")}
            keyword_lines = " ".join(ln for ln in lines if KEYWORD_LINE.match(ln)).lower()
            card.haste = "haste" in keyword_lines
            if "Defender" in keywords and "defender" in keyword_lines:
                card.power = 0
            if "double strike" in keyword_lines:
                card.power *= 2
        _read_mana(card, lines)
        enters_tapped = re.search(r"^~ enters tapped", text, re.M)
        if (card.is_creature and not card.haste) or enters_tapped:
            card.mana_immediate = False
        skipped = False
        card.leaves = bool(re.search(r"When ~ enters, sacrifice it unless", text))  # Uro
        for line in lines:
            line = re.sub(r"^[A-Z][A-Za-z' ]+ \u2014 (?=When|At )", "", line)  # ability words
            m = ENTERS.match(line) or re.match(r"^(?:I, II, III|I, II|I) \u2014 (.*)", line)
            if m:
                part, skip = read_effect(_best_mode(_with_modes(m.group(1), line, text)))
                card.on_cast = _add(card.on_cast, part)
                skipped = skipped or skip or not part
                continue
            m = EACH_TURN.match(line)
            if m:
                part, skip = read_effect(_best_mode(_with_modes(m.group(1) or m.group(2), line, text)))
                if "on top of your library" in line:
                    part.draw, skip = 0, True  # Sylvan Library: better cards, not more cards
                card.each_turn = _add(card.each_turn, part)
                skipped = skipped or skip or not part
                continue
            m = re.match(r"^Sacrifice ~: (Search your library for .*)", line)  # Sakura-Tribe Elder
            if m:
                card.on_cast, card.leaves = _add(card.on_cast, read_effect(m.group(1))[0]), True
                continue
            m = re.match(r"^((?:\{\w+\})+)(?:, \{T\})?, Sacrifice ~: (Search your library for .*)", line)
            if m and read_effect(m.group(2))[0].ramp:  # Wayfarer's Bauble
                card.on_cast, card.leaves = _add(card.on_cast, read_effect(m.group(2))[0]), True
                card.cost += parse_cost(m.group(1))[0]
                card.notes.append("cast and used at once, for the combined cost")
                continue
            m = LAND_DROP.search(line)
            if m and "each of your turns" in line and not CONDITION.search(line):
                card.extra_land_drops += number(m.group(1))
                continue
            if ABILITY.match(line) or KEYWORD_LINE.match(line) or "enters tapped" in line \
                    or line.startswith(("Enchant ", "\u2022", "Whenever enchanted")) or "doesn't untap" in line:
                continue
            skipped = True
    else:
        spell_lines = [ln for ln in lines
                       if not re.match(r"^(?:When(?:ever)?|Kicker|Flashback|Cycling|Overload|Buyback|Entwine)\b", ln)]
        body = _best_mode("\n".join(spell_lines))
        card.on_cast, skipped = read_effect(body)
        extra = re.search(r"^As an additional cost to cast ~, [^.]*sacrifice ([^.]*)", text, re.M)
        if extra and re.search(r"\bland\b", extra.group(1)):  # Harrow, Crop Rotation
            card.on_cast.ramp = max(0, card.on_cast.ramp - 1)
        elif extra:
            card.notes.append("sacrifice cost ignored")
        if NEEDS_TARGET.search(body):
            card.on_cast = Effect()
        skipped = skipped or len(spell_lines) < len(lines) or not card.on_cast
    if skipped:
        card.notes.append("part of its text has no effect here" if (card.on_cast or card.each_turn or card.mana
                          or card.one_shot or card.extra_land_drops) else "text has no effect here")
    return card


def _with_modes(effect: str, line: str, text: str) -> str:
    """The effect of a trigger line plus its bullet modes, which follow on the next lines."""
    after = text.split(line, 1)[-1]
    bullets = re.match(r"((?:\n\u2022[^\n]*)+)", after)
    return effect + (bullets.group(1) if bullets else "")


def _add(a: Effect, b: Effect) -> Effect:
    fetch = b.fetch if (b.ramp or b.land_to_hand) else a.fetch
    tapped = b.ramp_tapped if b.ramp else a.ramp_tapped
    return Effect(a.draw + b.draw, a.draw_x or b.draw_x, a.discard + b.discard, a.new_hand or b.new_hand, a.ramp + b.ramp, tapped,
                  a.land_to_hand + b.land_to_hand, fetch, a.treasure + b.treasure, a.ritual + b.ritual,
                  a.land_drops + b.land_drops, a.damage + b.damage, a.tokens + b.tokens)


# ------------------------------------------------------------------- overrides

OVERRIDE_HELP = ("cost:N, mana:GG (letters WUBRGC, A = any color), once:AAA (one-shot mana), draw:N, drawturn:N, "
                 "ramp:N, treasure:N, treasureturn:N, damage:N, damageturn:N, tokens:N (total power), "
                 "tokensturn:N, power:N, haste, landdrop:N, hold (never cast), blank (no effects)")


def apply_override(card: SimCard, spec: str) -> SimCard:
    """A copy of the card with parts of its model replaced, e.g. "draw:2,power:0". Raises ValueError."""
    out = replace(card, on_cast=replace(card.on_cast), each_turn=replace(card.each_turn), overridden=True)
    for item in spec.split(","):
        key, _, value = item.strip().partition(":")
        key = key.lower()
        if key == "blank":
            out.on_cast, out.each_turn, out.mana, out.one_shot = Effect(), Effect(), (), ()
            out.power = out.extra_land_drops = 0
        elif key == "hold":
            out.castable = False
        elif key == "haste":
            out.haste, out.mana_immediate = True, True
        elif key in ("mana", "once"):
            letters = value.upper()
            if not letters or set(letters) - set("WUBRGCA"):
                raise ValueError(f"{key} needs letters from WUBRGC or A, not {value!r}")
            setattr(out, "mana" if key == "mana" else "one_shot",
                    tuple(ANY if ch == "A" else BIT[ch] for ch in letters))
        else:
            if not value.isdigit():
                raise ValueError(f"cannot read {item.strip()!r}; use {OVERRIDE_HELP}")
            n = int(value)
            if key == "cost":
                out.castable, out.cost = True, n
                out.pips = card.pips[:n]
                out.checks = cost_checks(out.pips)
            elif key == "power":
                out.power = n
            elif key == "landdrop":
                out.extra_land_drops = n
            elif key in ("draw", "ramp", "treasure", "damage", "tokens"):
                setattr(out.on_cast, key, n)
            elif key in ("drawturn", "treasureturn", "damageturn", "tokensturn"):
                setattr(out.each_turn, key[:-4], n)
            else:
                raise ValueError(f"unknown setting {key!r}; use {OVERRIDE_HELP}")
    return out
