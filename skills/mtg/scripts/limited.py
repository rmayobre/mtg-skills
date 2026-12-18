"""Limited (draft and sealed) help from 17Lands card ratings (online, opt-in).

17Lands (https://www.17lands.com) collects game logs from MTG Arena players
who use its tracker and publishes per-card statistics for each set. The ones
used here:

* GIH WR  ``ever_drawn_win_rate``: win rate of games where the card was in
          hand at some point (drawn or in the opening hand). The best single
          measure of card quality.
* OH WR   ``opening_hand_win_rate``   * GD WR ``drawn_win_rate``
* GP WR   ``win_rate`` (games where it was in the deck)
* IWD     ``drawn_improvement_win_rate``: GIH WR minus "not drawn" win rate
* ALSA    ``avg_seen``: average pick it was last seen at (how late it goes)
* ATA     ``avg_pick``: average pick it is taken at

Letter grades are computed here from GIH WR relative to the set's other cards
(how many standard deviations above or below the average), similar to the
grades 17Lands shows. They are a heuristic, not 17Lands' own numbers.

Requests go through online.request_json: cached for a day, spaced out, generic
User-Agent. One request per question (two when a color pair is asked for).

mtg.py wires this module up as the ``limited`` command through ``register``.
"""

from __future__ import annotations

import datetime
import re
import statistics
import sys
import urllib.parse
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import online  # noqa: E402  (shared HTTP: cache, spacing, error messages)

SEVENTEEN_LANDS = "https://www.17lands.com"
# 17Lands' public data is CC BY 4.0; every answer carries this credit (see NOTICE.md).
CREDIT = ("Data: 17Lands (https://www.17lands.com), CC BY 4.0. "
          "Grades, rankings and builds are computed by this skill from it.")


def source_line(site: str, page: str | None = None) -> str:
    """'Source: <homepage>' plus the exact page, the same format as online.py's other commands."""
    return f"Source: {site}" + (f" ({page})" if page and page != site else "")

def page_url(path: str, **params) -> str:
    """The 17Lands web page (not the JSON) that shows the same numbers."""
    return f"{SEVENTEEN_LANDS}{path}?{urllib.parse.urlencode({k: v for k, v in params.items() if v})}"

NETWORK_HELP = (
    "This sandbox could not reach www.17lands.com. Draft ratings need network access: "
    "in Claude, turn on network access for code execution (Settings > Capabilities) and "
    "allow www.17lands.com. Until then, judge cards from their Oracle text (offline "
    "`set CODE` and `card NAME`) and say that 17Lands data was not available."
)

FORMATS = ("PremierDraft", "TradDraft", "QuickDraft", "Sealed", "TradSealed", "ArenaDirect_Sealed")
USER_GROUPS = ("all", "top", "middle", "bottom")
# Cards with fewer "in hand" games than this get no grade: the win rate is noise.
MIN_GAMES = 200
COLOR_ORDER = "WUBRG"
PAIRS = ["WU", "UB", "BR", "RG", "WG", "WB", "UR", "BG", "WR", "UG"]
GUILD = {"WU": "Azorius", "UB": "Dimir", "BR": "Rakdos", "RG": "Gruul", "WG": "Selesnya",
         "WB": "Orzhov", "UR": "Izzet", "BG": "Golgari", "WR": "Boros", "UG": "Simic"}
# z-score cutoffs for letter grades (highest first).
GRADES = [(2.0, "A+"), (1.67, "A"), (1.33, "A-"), (1.0, "B+"), (0.67, "B"), (0.33, "B-"),
          (0.0, "C+"), (-0.33, "C"), (-0.67, "C-"), (-1.0, "D+"), (-1.33, "D"), (-1.67, "D-")]
SORT_KEYS = {"gih": "gih_wr", "oh": "oh_wr", "gd": "gd_wr", "gp": "gp_wr", "iwd": "iwd",
             "alsa": "alsa", "ata": "ata"}


def color_key(colors: str) -> str:
    """Letters in WUBRG order, upper case: 'gw' -> 'WG'."""
    up = colors.upper()
    return "".join(c for c in COLOR_ORDER if c in up)


# ---------------------------------------------------------------------- fetching

def _fetch(path: str, params: dict):
    url = f"{SEVENTEEN_LANDS}{path}?{urllib.parse.urlencode({k: v for k, v in params.items() if v})}"
    try:
        return online.request_json(url)
    except online.OnlineError as e:
        if str(e).startswith("This sandbox could not reach"):
            raise online.OnlineError(NETWORK_HELP)
        raise


def _pct(value):
    try:
        return round(100.0 * float(value), 1) if value is not None else None
    except (TypeError, ValueError):
        return None


def _num(value, digits=2):
    try:
        return round(float(value), digits) if value is not None else None
    except (TypeError, ValueError):
        return None


def _slim_rating(r: dict) -> dict:
    types = r.get("types")
    if isinstance(types, list):
        types = " ".join(types)
    return {
        "name": r.get("name"),
        "color": color_key(r.get("color") or ""),
        "rarity": (r.get("rarity") or "").lower(),
        "types": types or "",
        "gih_wr": _pct(r.get("ever_drawn_win_rate")),
        "gih_games": r.get("ever_drawn_game_count"),
        "oh_wr": _pct(r.get("opening_hand_win_rate")),
        "gd_wr": _pct(r.get("drawn_win_rate")),
        "gp_wr": _pct(r.get("win_rate")),
        "gp_games": r.get("game_count"),
        "iwd": _pct(r.get("drawn_improvement_win_rate")),
        "alsa": _num(r.get("avg_seen")),
        "ata": _num(r.get("avg_pick")),
    }


def add_grades(cards: list[dict]) -> dict:
    """Give each card a letter grade from its GIH WR. Returns the set's mean/stdev."""
    rated = [c["gih_wr"] for c in cards
             if c["gih_wr"] is not None and (c["gih_games"] or 0) >= MIN_GAMES]
    mean = statistics.mean(rated) if rated else None
    sd = statistics.pstdev(rated) if len(rated) > 1 else None
    for c in cards:
        c["grade"] = None
        c["z"] = None
        if mean is None or not sd or c["gih_wr"] is None or (c["gih_games"] or 0) < MIN_GAMES:
            continue
        z = (c["gih_wr"] - mean) / sd
        c["z"] = round(z, 2)
        c["grade"] = next((g for cut, g in GRADES if z >= cut), "F")
    return {"mean_gih_wr": round(mean, 1) if mean is not None else None,
            "stdev": round(sd, 2) if sd else None, "rated_cards": len(rated)}


def card_ratings(set_code: str, fmt: str = "PremierDraft", colors: str | None = None,
                 start: str | None = None, end: str | None = None, user_group: str | None = None) -> dict:
    """17Lands card ratings for a set. ``colors`` limits to decks of that color pair."""
    end = end or datetime.date.today().isoformat()
    params = {"expansion": set_code.upper(), "format": fmt, "start_date": start or "2016-01-01",
              "end_date": end, "colors": color_key(colors) if colors else None,
              "user_group": user_group if user_group and user_group != "all" else None}
    data = _fetch("/card_ratings/data", params)
    cards = [_slim_rating(r) for r in data or [] if isinstance(r, dict) and r.get("name")]
    stats = add_grades(cards)
    return {"set": set_code.upper(), "format": fmt, "colors": params["colors"],
            "start_date": params["start_date"], "end_date": end, "user_group": user_group or "all",
            "url": page_url("/card_ratings", expansion=set_code.upper(), format=fmt, colors=params["colors"],
                            start_date=params["start_date"], user_group=params["user_group"]),
            **stats, "cards": cards}


COLOR_NAME = re.compile(r"\(([WUBRG]+)\)")
MONO = {"White": "W", "Blue": "U", "Black": "B", "Red": "R", "Green": "G"}


def color_ratings(set_code: str, fmt: str = "PremierDraft", start: str | None = None,
                  end: str | None = None) -> dict:
    """Win rate of each color combination (archetype) in a set."""
    end = end or datetime.date.today().isoformat()
    params = {"expansion": set_code.upper(), "event_type": fmt, "start_date": start or "2016-01-01",
              "end_date": end, "combine_splash": "true"}
    data = _fetch("/color_ratings/data", params)
    rows = []
    for r in data or []:
        if not isinstance(r, dict) or r.get("is_summary"):
            continue
        name = r.get("color_name") or ""
        m = COLOR_NAME.search(name)
        code = m.group(1) if m else next((v for k, v in MONO.items() if k in name), "")
        games = r.get("games") or 0
        rows.append({"colors": color_key(code), "name": name, "games": games, "wins": r.get("wins"),
                     "win_rate": _pct((r.get("wins") or 0) / games) if games else None})
    rows.sort(key=lambda r: r["win_rate"] if r["win_rate"] is not None else -1, reverse=True)
    return {"set": set_code.upper(), "format": fmt, "start_date": params["start_date"],
            "end_date": end, "archetypes": rows,
            "url": page_url("/color_ratings", expansion=set_code.upper(), event_type=fmt,
                            start_date=params["start_date"], combine_splash="true")}


# ------------------------------------------------------------------ name lookup

class RatingIndex:
    """Find a card's rating by full name, front face, or case-insensitively."""

    def __init__(self, cards: list[dict]):
        self.by_key = {}
        for c in cards:
            full = c["name"].lower()
            self.by_key.setdefault(full, c)
            self.by_key.setdefault(full.split(" // ")[0].strip(), c)

    def get(self, name: str):
        key = name.lower().strip()
        return self.by_key.get(key) or self.by_key.get(key.split(" // ")[0].strip())


# ------------------------------------------------------------------- sealed pool

def _card_info(conn, name: str, rating: dict | None) -> dict:
    """Colors, mana value, mana cost and types from the offline data, else from 17Lands."""
    info = {"colors": rating["color"] if rating else "", "mv": None, "cost": "",
            "types": rating["types"] if rating else ""}
    if conn is not None:
        row = conn.execute(
            "SELECT colors, mana_value, mana_cost, type_line FROM cards WHERE name = ? "
            "ORDER BY side LIMIT 1", (name,)).fetchone()
        if row:
            info.update(colors=row[0] or "", mv=row[1], cost=row[2] or "", types=row[3] or "")
    return info


def build_pool(entries: list[tuple[str, int]], ratings: dict, conn=None, spells: int = 23) -> dict:
    """Rank the 10 two-color pairs for a sealed pool (or a draft pool) and suggest a build.

    Each card counts with its GIH WR; cards 17Lands has no rating for count at
    the set's average minus one standard deviation, so an unknown card never
    looks better than a known one. A pair's score is the average of its best
    ``spells`` playable non-land cards (colorless cards fit every pair).
    """
    index = RatingIndex(ratings["cards"])
    mean = ratings["mean_gih_wr"] or 55.0
    floor = mean - (ratings["stdev"] or 3.0)
    cards = []
    for name, qty in entries:
        r = index.get(name)
        info = _card_info(conn, r["name"] if r else name, r)
        is_land = "Land" in (info["types"] or "")
        for _ in range(qty):
            cards.append({"name": name, "rating": r, "value": r["gih_wr"] if r and r["gih_wr"] else floor,
                          "grade": r["grade"] if r else None, "land": is_land, **info})

    builds = []
    for pair in PAIRS:
        playable = [c for c in cards if not c["land"] and set(c["colors"]) <= set(pair)]
        playable.sort(key=lambda c: -c["value"])
        chosen = playable[:spells]
        if not chosen:
            continue
        score = sum(c["value"] for c in chosen) / len(chosen)
        # Penalize pairs that cannot fill the deck: missing slots count as the floor.
        if len(chosen) < spells:
            score = (score * len(chosen) + floor * (spells - len(chosen))) / spells
        creatures = sum(1 for c in chosen if "Creature" in (c["types"] or ""))
        curve = Counter(min(int(c["mv"]), 6) for c in chosen if c["mv"] is not None)
        lands_in_pool = sorted({c["name"] for c in cards if c["land"] and c["name"] not in BASICS.values()})
        builds.append({
            "colors": pair, "guild": GUILD[pair], "score": round(score, 2),
            "playables": len(playable), "creatures": creatures,
            "curve": {("6+" if k == 6 else str(k)): v for k, v in sorted(curve.items())},
            "spells": [c["name"] for c in chosen],
            "bench": [c["name"] for c in playable[spells:spells + 5]],
            "basics": basic_split(chosen, pair, 17),
            "pool_lands": lands_in_pool,
        })
    builds.sort(key=lambda b: -b["score"])

    # Splash candidates: off-color cards graded B+ or better with one off-color pip.
    splash = []
    if builds:
        best = set(builds[0]["colors"])
        for c in cards:
            extra = set(c["colors"]) - best
            if c["land"] or len(extra) != 1 or not c["grade"] or c["grade"] not in ("A+", "A", "A-", "B+"):
                continue
            pips = sum(c["cost"].count("{" + x + "}") for x in extra) if c["cost"] else 1
            if pips <= 1:
                splash.append({"name": c["name"], "color": "".join(extra), "grade": c["grade"]})
    unrated = sorted({c["name"] for c in cards if c["rating"] is None and not c["land"]})
    return {"set": ratings["set"], "format": ratings["format"], "cards": len(cards), "url": ratings["url"],
            "builds": builds, "splash": splash, "unrated": unrated}


BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}


def basic_split(chosen: list[dict], pair: str, lands: int) -> dict:
    """Split basic lands by colored mana symbols in the chosen spells' costs."""
    pips = Counter()
    for c in chosen:
        if c["cost"]:
            for x in pair:
                pips[x] += c["cost"].count("{" + x + "}") + len(re.findall(r"\{[^}]*/" + x + r"\}|\{" + x + r"/[^}]*\}", c["cost"]))
        else:
            for x in c["colors"]:
                pips[x] += 1
    total = sum(pips[x] for x in pair) or 1
    first = round(lands * pips[pair[0]] / total) if pips[pair[0]] or pips[pair[1]] else lands // 2
    first = max(min(first, lands - 4), 4)  # never fewer than 4 of a main color
    return {BASICS[pair[0]]: first, BASICS[pair[1]]: lands - first}


# --------------------------------------------------------------------------- CLI

def register(sub, common, ctx) -> None:
    """Add the `limited` command to mtg.py's parser. ``ctx`` carries mtg.py helpers."""
    p = sub.add_parser(
        "limited", parents=[common], help="[online] Draft/sealed help from 17Lands ratings",
        description="ratings SET: card ratings and grades. colors SET: archetype win rates. "
                    "pick SET CARD...: rank the cards in a pack. pool SET FILE: best colors and a "
                    "40-card build for a sealed pool or finished draft.")
    p.add_argument("action", choices=["ratings", "colors", "pick", "pool"])
    p.add_argument("set", help="Set code, e.g. FDN, DSK")
    p.add_argument("cards", nargs="*", help="pick: the cards in the pack. pool: the pool file ('-' for stdin)")
    p.add_argument("--format", dest="event", default=None, choices=FORMATS,
                   help="17Lands event type (default PremierDraft; Sealed has fewer games)")
    p.add_argument("--colors", help="Only decks of these colors, e.g. WU (ratings, pick)")
    p.add_argument("--rarity", help="ratings: only this rarity (common, uncommon, rare, mythic)")
    p.add_argument("--card-color", help="ratings: only cards of exactly these colors (W, WU, C for colorless)")
    p.add_argument("--sort", choices=sorted(SORT_KEYS), default="gih", help="ratings: sort column")
    p.add_argument("--pool", help="pick: file with the cards already picked, to show which pack cards are on-color")
    p.add_argument("--pick", type=int, help="pick: pick number in this pack (1-14), to estimate what wheels")
    p.add_argument("--start", help="First day of data (YYYY-MM-DD; default: the set's release date)")
    p.add_argument("--end", help="Last day of data (default today)")
    p.add_argument("--user-group", choices=USER_GROUPS, help="Only players in this 17Lands skill group")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(func=lambda conn, args: cmd_limited(conn, args, ctx))


def _release_date(conn, set_code: str) -> str | None:
    if conn is None:
        return None
    row = conn.execute("SELECT release_date FROM sets WHERE code = ? COLLATE NOCASE", (set_code,)).fetchone()
    return row[0] if row and row[0] else None


def _read_list(ctx, path: str) -> list[tuple[str, int]]:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    main, side, commanders = ctx.parse_deck(text, blank_line_sideboard=False)
    total = Counter()
    for part in (main, side, commanders):
        total.update(part)
    return list(total.items())


def _rating_line(c: dict) -> str:
    def f(v, suffix=""):
        return "-" if v is None else f"{v:g}{suffix}"
    grade = c.get("grade") or "?"
    low = "" if (c["gih_games"] or 0) >= MIN_GAMES else "  (few games)"
    return (f"{grade:<3} {c['name']}  [{c['color'] or 'C'} {c['rarity'][:1].upper()}]  "
            f"GIH {f(c['gih_wr'], '%')}  OH {f(c['oh_wr'], '%')}  IWD {f(c['iwd'], 'pp')}  "
            f"ALSA {f(c['alsa'])}  ATA {f(c['ata'])}{low}")


def _pool_colors(ctx, conn, path: str, index: RatingIndex) -> str:
    """The two colors a picked pool leans toward, weighted by card quality."""
    weight = Counter()
    for name, qty in _read_list(ctx, path):
        r = index.get(name)
        colors = r["color"] if r else _card_info(conn, name, None)["colors"]
        z = (r or {}).get("z")
        for x in colors:
            weight[x] += qty * (1.0 + max(z or 0.0, 0.0))
    return color_key("".join(x for x, _ in weight.most_common(2)))


def cmd_limited(conn, args, ctx) -> None:
    """Run one action and print its answer with the 17Lands credit (CC BY 4.0 attribution)."""
    emit = ctx.emit

    def credited_emit(args_, data, text):
        source = source_line(SEVENTEEN_LANDS, data.get("url"))
        emit(args_, dict(data, source=source, credit=CREDIT), text + "\n" + source + "\n" + CREDIT)

    ctx = type(ctx)(**dict(vars(ctx), emit=credited_emit))
    _run_limited(conn, args, ctx)


def _run_limited(conn, args, ctx) -> None:
    set_code = args.set.upper()
    start = args.start or _release_date(conn, set_code)

    if args.action == "colors":
        res = color_ratings(set_code, args.event or "PremierDraft", start, args.end)
        lines = [f"17Lands archetype win rates, {set_code} {res['format']} ({res['start_date']} to {res['end_date']}):"]
        for r in res["archetypes"]:
            if r["win_rate"] is not None:
                lines.append(f"  {r['colors'] or '?':<5} {r['name']}: {r['win_rate']}% over {r['games']} games")
        ctx.emit(args, res, "\n".join(lines))
        return

    if args.action == "pool":
        if len(args.cards) != 1:
            raise ctx.UsageError("pool takes one file: limited pool SET FILE")
        ratings = card_ratings(set_code, args.event or "PremierDraft", None, start, args.end, args.user_group)
        if not ratings["cards"]:
            raise ctx.UsageError(f"17Lands has no ratings for {set_code} {ratings['format']} yet.")
        res = build_pool(_read_list(ctx, args.cards[0]), ratings, conn)
        lines = [f"Pool of {res['cards']} cards, rated with 17Lands {set_code} {ratings['format']} GIH WR "
                 f"(set average {ratings['mean_gih_wr']}%)."]
        for b in res["builds"][:3]:
            lines.append(f"\n{b['guild']} ({b['colors']}): score {b['score']}, {b['playables']} playables, "
                         f"{b['creatures']} creatures among the {len(b['spells'])} chosen spells, curve {b['curve']}"
                         + (f". Short of 23 spells: add {23 - len(b['spells'])} more lands or off-color cards"
                            if len(b["spells"]) < 23 else ""))
        if res["builds"]:
            b = res["builds"][0]
            lines.append(f"\nSuggested {b['guild']} build (save it and check it with `deck FILE`):")
            lines.append("Deck")
            for name, qty in Counter(b["spells"]).items():
                lines.append(f"{qty} {name}")
            for land, qty in b["basics"].items():
                lines.append(f"{qty} {land}")
            if b["bench"]:
                lines.append(f"// Next best: {', '.join(b['bench'])}")
            if b["pool_lands"]:
                lines.append(f"// Nonbasic lands in the pool (check if they fit these colors): {', '.join(b['pool_lands'])}")
        if res["splash"]:
            lines.append("Splash candidates: " + ", ".join(f"{s['name']} ({s['color']}, {s['grade']})" for s in res["splash"]))
        if res["unrated"]:
            lines.append("No 17Lands rating (counted as below average): " + ", ".join(res["unrated"]))
        ctx.emit(args, res, "\n".join(lines))
        return

    ratings = card_ratings(set_code, args.event or "PremierDraft", args.colors, start, args.end, args.user_group)
    if not ratings["cards"]:
        raise ctx.UsageError(f"17Lands has no ratings for {set_code} {ratings['format']} yet "
                             "(new sets take a few days; check the set code).")
    head = (f"17Lands {set_code} {ratings['format']}"
            + (f", {ratings['colors']} decks" if ratings["colors"] else "")
            + f" ({ratings['start_date']} to {ratings['end_date']}); set average GIH WR {ratings['mean_gih_wr']}%")

    if args.action == "ratings":
        cards = ratings["cards"]
        if args.rarity:
            cards = [c for c in cards if c["rarity"].startswith(args.rarity.lower()[:1])]
        if args.card_color:
            want = "" if args.card_color.upper() == "C" else color_key(args.card_color)
            cards = [c for c in cards if c["color"] == want]
        key = SORT_KEYS[args.sort]
        reverse = args.sort not in ("alsa", "ata")  # lower ALSA/ATA = picked earlier
        cards = sorted(cards, key=lambda c: (c[key] is None, -(c[key] or 0) if reverse else (c[key] or 0)))
        shown = cards[: args.limit]
        out = dict(ratings, cards=shown)
        ctx.emit(args, out, "\n".join([head] + [_rating_line(c) for c in shown]))
        return

    # pick
    if not args.cards:
        raise ctx.UsageError("pick needs the cards in the pack: limited pick SET \"Card A\" \"Card B\" ...")
    index = RatingIndex(ratings["cards"])
    colors = color_key(args.colors) if args.colors else (
        _pool_colors(ctx, conn, args.pool, index) if args.pool else "")
    ranked, missing = [], []
    for name in args.cards:
        r = index.get(name)
        if r is None:
            missing.append(name)
            continue
        on_color = bool(colors) and set(r["color"]) <= set(colors)
        wheel = bool(args.pick and r["alsa"] and r["alsa"] >= args.pick + 8)
        ranked.append(dict(r, on_color=on_color if colors else None, may_wheel=wheel))
    ranked.sort(key=lambda c: -(c["gih_wr"] if c["gih_wr"] is not None else 0))
    res = {"set": set_code, "format": ratings["format"], "url": ratings["url"], "your_colors": colors or None,
           "ranked": ranked, "not_found": missing}
    lines = [head]
    if colors:
        lines.append(f"Your colors: {colors} (cards marked * are on-color)")
    for i, c in enumerate(ranked, 1):
        mark = "*" if c["on_color"] else " "
        lines.append(f"{i:>2}.{mark}{_rating_line(c)}" + ("  may wheel" if c["may_wheel"] else ""))
    if missing:
        lines.append("Not in 17Lands data (check spelling or set): " + ", ".join(missing))
    ctx.emit(args, res, "\n".join(lines))
