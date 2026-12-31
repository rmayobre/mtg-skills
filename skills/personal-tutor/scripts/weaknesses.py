"""`weaknesses`: run both simulators on a deck and report where it struggles.

1. Goldfishing (goldfish.py) shows problems inside the deck: lands, colors, a
   late commander, cards stuck in hand. The rates are compared with BENCHMARKS,
   what the same simulation gives for a few hundred published decks.
2. Forge (forge.py), when installed, plays full games against opponents. This
   module reads each game's log and compares the games the deck won with those
   it lost: what went wrong early, what dealt the damage, which cards never got cast.

The output is meant to be read once by an agent that then suggests swaps, so it
is short, says how sure each finding is, and leaves the suggestions to the reader.

Standard library only. Without Forge or Java the goldfishing half still works.
"""

from __future__ import annotations

import random
import re
import sys
import types
from collections import Counter
from math import comb
from pathlib import Path
from statistics import median
from typing import Dict, List, Optional

import forge
import goldfish

# (median, worst quarter starts at, worst tenth starts at) for goldfish's problem rates.
# Measured 2026-12-30 by goldfishing the decks that ship with Forge 2.0.16, 500 games each:
# 179 Commander precons, and 203 60-card decks (73 precons, 130 tournament-style).
BENCHMARKS = {
    "commander": {"mulligan": (0.36, 0.39, 0.41), "land_screw": (0.02, 0.03, 0.04), "color_screw": (0.33, 0.44, 0.55),
                  "flood": (0.24, 0.27, 0.30), "out_of_plays": (0.02, 0.04, 0.06), "late_commander": (0.09, 0.15, 0.22)},
    "60-card": {"mulligan": (0.15, 0.17, 0.20), "land_screw": (0.05, 0.07, 0.09), "color_screw": (0.17, 0.27, 0.48),
                "flood": (0.17, 0.20, 0.23), "out_of_plays": (0.09, 0.17, 0.36)},
}
PROBLEM_NAMES = {
    "mulligan": "Mulligans its opening hand", "land_screw": "Short on lands", "color_screw": "Short on colors",
    "flood": "Draws too many lands", "out_of_plays": "Runs out of plays", "late_commander": "Commander comes down late",
}

MIN_EACH = 5        # wins and losses needed before comparing them
SURE = 0.05         # chance of a fluke we accept across all comparisons of one kind
WORTH_SAYING = 0.03  # a problem rate this close to a typical deck's is not a finding
SEEN_ENOUGH = 5     # copies a card should have been drawn (expected) before calling it rarely cast

SOLO_CAVEAT = "The solo games have no opponent and skip much card text."
FULL_CAVEAT = ("Forge's AI played every seat. It is weak with combo, control and counterspells, so some \"weaknesses\" "
               "may be the AI's. ")


# ------------------------------------------------------------ reading one Forge game

DAMAGE = re.compile(r"^Damage: (.+?) \(\d+\) deals (\d+) (?:non-)?combat damage to Ai\((\d+)\)-")
LIFE = re.compile(r"^Life: Life: Ai\((\d+)\)-.* (-?\d+) > (-?\d+)$")


def read_game(game: dict, names: List[str], start_life: int, own_cards=frozenset()) -> dict:
    """What happened to the first deck (seat 0) in one game from forge.LogReader.

    Turns are the deck's own turns, counted from 1. `own_cards` are card names only
    this deck plays, to tell its own damage to itself from the opponents'.
    """
    me = re.escape(f"Ai(1)-{names[0]}")
    turn_line = re.compile(rf"^Turn: Turn \d+ \({me}\)")
    cast_line = re.compile(rf"^Add To Stack: {me} cast (.+?)(?: targeting .*)?$")
    land_line = re.compile(rf"^Land: {me} played ")
    mulligan_line = re.compile(rf"^Mulligan: {me} has mulliganed")
    life = {seat: start_life for seat in range(len(names))}
    turn = lands = mulligans = 0
    lands_by, casts, life_at, damage = [], [], [], Counter()
    for line in game["log"]:
        if turn_line.match(line):
            turn += 1
            lands_by.append(lands)
            # Life at the start of this turn: ours, and the healthiest opponent's.
            life_at.append((life[0], max(life[s] for s in life if s)))
        elif cast_line.match(line):
            casts.append((turn, cast_line.match(line).group(1)))
        elif land_line.match(line):
            lands += 1
            if lands_by:
                lands_by[-1] = lands
        elif mulligan_line.match(line):
            mulligans += 1
        elif DAMAGE.match(line):
            source, amount, seat = DAMAGE.match(line).groups()
            if seat == "1" and source not in own_cards:
                damage[source] += int(amount)
        elif LIFE.match(line):
            seat, _, now = LIFE.match(line).groups()
            life[int(seat) - 1] = int(now)
    winner = game["winner"]
    # Opening hand after mulligans (the first is free in multiplayer), plus one card a turn
    # except the first turn of a two-player game. Extra card draw is not in the log.
    many = len(names) > 2
    seen = 7 - max(0, mulligans - many) + turn - (game["first"] == 0 and not many and turn > 0)
    return {
        "cards_seen": seen,
        "result": "draw" if winner is None else "win" if winner == 0 else "loss",
        "first": game["first"] == 0, "turns": turn, "mulligans": mulligans, "lands_by": lands_by, "casts": casts,
        "life_at": life_at, "damage": damage, "start_life": start_life,
        "winner_life": life[winner] if winner is not None else None,
    }


# --------------------------------------------------------------- won against lost games

def _lands_short(g):
    return g["lands_by"][3] <= 2 if g["turns"] >= 4 else None


def _slow_start(g):
    return sum(t <= 4 for t, _ in g["casts"]) <= 1 if g["turns"] >= 4 else None


def _behind(g):
    if g["turns"] < 6:
        return None
    ours, theirs = g["life_at"][5]
    return theirs - ours >= g["start_life"] / 4


def _idle_end(g):
    if g["turns"] < 4:
        return None
    active = {t for t, _ in g["casts"]}
    return sum(t not in active for t in range(g["turns"] - 2, g["turns"] + 1)) >= 2


def signs(players: int, commanders: Dict[str, int]) -> list:
    """[(label, early, test)]: things that can go wrong. test gives True, False, or None if the game was too short.

    Early signs come before the result is settled, so they can explain it. The
    late one describes how a game ended and says less about the cause.
    """
    out = [("took a mulligan", True, lambda g: g["mulligans"] > (1 if players > 2 else 0)),
           ("2 or fewer lands played by turn 4", True, _lands_short),
           ("cast 0-1 spells by turn 4", True, _slow_start),
           ("well behind on life after turn 5", True, _behind)]
    if players == 2:
        out.insert(0, ("went second", True, lambda g: not g["first"]))
    else:
        out[0] = ("mulliganed below seven cards", True, out[0][2])
    if len(commanders) == 1:
        name, cost = next(iter(commanders.items()))
        due = max(2, cost + 2)

        def late(g):
            return not any(c == name and t <= due for t, c in g["casts"]) if g["turns"] >= due else None
        out.append((f"commander not cast by turn {due}", True, late))
    out.append(("cast nothing in 2+ of its last 3 turns", False, _idle_end))
    return out


def fisher(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact test for the table [[a, b], [c, d]]: how likely a gap this big is by luck."""
    row, col, n = a + b, a + c, a + b + c + d

    def ways(x):
        return comb(col, x) * comb(n - col, row - x)
    here = ways(a)
    total = sum(w for w in map(ways, range(max(0, row + col - n), min(row, col) + 1)) if w <= here)
    return total / comb(n, row)


def compare_signs(games: List[dict], tests: list) -> List[dict]:
    """How often each sign showed up in lost and in won games. `clear` allows for testing several at once."""
    rows = []
    early = sum(is_early for _, is_early, _ in tests)
    for label, is_early, test in tests:
        seen = [(test(g), g["result"]) for g in games if g["result"] != "draw"]
        count = Counter((bool(hit), result) for hit, result in seen if hit is not None)
        lost, won = count[True, "loss"], count[True, "win"]
        lost_n, won_n = lost + count[False, "loss"], won + count[False, "win"]
        if not lost_n or not won_n:
            continue
        p = fisher(lost, lost_n - lost, won, won_n - won)
        without = count[False, "win"] + count[False, "loss"]
        rows.append({
            "sign": label, "early": is_early, "in_losses": [lost, lost_n], "in_wins": [won, won_n],
            "win_rate_with": round(won / (won + lost), 3) if won + lost else None,
            "win_rate_without": round(count[False, "win"] / without, 3) if without else None,
            "p": round(p, 4),
            "clear": is_early and p * early < SURE and lost * won_n > won * lost_n,
        })
    return rows


def card_results(games: List[dict], copies: Dict[str, int], library: int) -> List[dict]:
    """Per nonland card: casts against how many copies were probably drawn, and the win rate with it cast."""
    decided = [g for g in games if g["result"] != "draw"]
    drawn_share = sum(min(library, g["cards_seen"]) for g in games) / library
    rows = []
    for name, n in copies.items():
        casts = sum(c == name for g in games for _, c in g["casts"])
        with_it = [g["result"] == "win" for g in decided if any(c == name for _, c in g["casts"])]
        others = sum(g["result"] == "win" for g in decided) - sum(with_it)
        without = len(decided) - len(with_it)
        p = fisher(sum(with_it), len(with_it) - sum(with_it), others, without - others) if decided else 1.0
        rows.append({
            "card": name, "copies": n, "casts": casts, "expected_drawn": round(n * drawn_share, 1),
            "games_cast": len(with_it), "wins_when_cast": sum(with_it),
            "win_rate_cast": round(sum(with_it) / len(with_it), 3) if with_it else None,
            "win_rate_not_cast": round(others / without, 3) if without else None,
            "clear": p * len(copies) < SURE,
        })
    return rows


# ------------------------------------------------------------------------- opponents

def forge_precons(folder: Path, commander: bool, count: int, seed: int) -> List[tuple]:
    """[(.dck text, name)]: `count` preconstructed decks from the user's copy of Forge."""
    where = folder / "res" / "quest" / ("commanderprecons" if commander else "precons")
    paths = sorted(where.glob("*.dck"))
    random.Random(seed).shuffle(paths)
    out = []
    for path in paths:
        if len(out) == count:
            break
        text = path.read_text(encoding="utf-8", errors="replace")
        main = re.search(r"^\[main\]\s*$(.*?)(?=^\[|\Z)", text, re.I | re.M | re.S)
        size = sum(int(q) for q in re.findall(r"^(\d+) ", main.group(1), re.M)) if main else 0
        has_commander = bool(re.search(r"^\[commander\]\s*^\d", text, re.I | re.M))
        # The file must be a whole deck of the right kind; some precons are 40 cards.
        if has_commander != commander or not (98 <= size <= 99 if commander else 60 <= size <= 65):
            continue
        name = forge.short_name(re.sub(r"\[.*?\]", "", path.stem))
        out.append((re.sub(r"^Name=.*$", lambda _: f"Name={name}", text, count=1, flags=re.M), name))
    return out


# -------------------------------------------------------------------------- findings

def goldfish_findings(r: dict, commander_costs: Dict[str, int]) -> tuple:
    """(problem rates worse than most published decks', which benchmark was used)."""
    size = r["deck_size"]
    kind = "commander" if r["commander"] and 98 <= size <= 99 else "60-card" if 58 <= size <= 62 else None
    problems = r["problems"]
    rates = {key: (problems[key]["rate"], problems[key]["meaning"])
             for key in ("land_screw", "color_screw", "flood", "out_of_plays")}
    rates["mulligan"] = (1 - r["opening"]["mulligans"].get("0", 0), "opening seven not kept")
    if len(commander_costs) == 1:
        name, cost = next(iter(commander_costs.items()))
        due = min(max(cost + 1, 2), r["turns"])
        rates["late_commander"] = (1 - r["commander"][name]["cast_by_turn"][due - 1], f"{name} not cast by turn {due}")
    out = []
    for key, (rate, meaning) in rates.items():
        bench = BENCHMARKS.get(kind, {}).get(key)
        if not bench or rate < max(bench[1], bench[0] + WORTH_SAYING):
            continue
        colors = ", ".join(f"{c} {v:.0%}" for c, v in problems[key].get("colors", {}).items()) if key in problems else ""
        out.append({
            "level": "weakness" if rate >= bench[2] else "possible", "from": "solo games",
            "finding": PROBLEM_NAMES[key],
            "evidence": f"{rate:.0%} of games ({meaning}{'; ' + colors if colors else ''}); a typical {kind} deck "
                        f"has {bench[0]:.0%}, the worst tenth {bench[2]:.0%} or more",
        })
    return out, kind


def game_findings(matches: List[dict], rows: List[dict]) -> List[dict]:
    """Matchups below an even share, and signs that separate lost games from won ones."""
    out = []
    for m in matches:
        n, rate, (low, high) = m["finished"], m["win_rate"], m["win_rate_95"]
        if not n or rate >= m["even_share"]:
            continue
        sure = high < m["even_share"] and n >= 10  # a 0-5 start is not proof yet
        if high < m["even_share"] or (n >= 10 and rate <= m["even_share"] * 0.75):
            out.append({"level": "weakness" if sure else "possible", "from": "full games",
                        "finding": f"Loses to {' + '.join(m['opponents'])}",
                        "evidence": f"won {m['wins']} of {n}, {rate:.0%} (95% range {low:.0%} to {high:.0%}); "
                                    f"an even share is {m['even_share']:.0%}"})
    for row in rows:
        (lost, lost_n), (won, won_n) = row["in_losses"], row["in_wins"]
        gap = lost / lost_n - won / won_n
        if row["early"] and (row["clear"] or (lost >= 3 and gap >= 0.2)):
            out.append({"level": "weakness" if row["clear"] else "possible", "from": "full games",
                        "finding": f"Loses more when it {row['sign']}" if not row["sign"].startswith(("2 or", "well", "comm"))
                        else f"Loses more with: {row['sign']}",
                        "evidence": f"in {lost} of {lost_n} losses, {won} of {won_n} wins"
                                    + ("" if row["clear"] else "; could still be luck")})
    return out


# --------------------------------------------------------------------------- command

def register(sub, common, mtg) -> None:
    """Add the `weaknesses` command. `mtg` is the mtg.py module (load_deck, emit, UsageError...)."""
    p = sub.add_parser(
        "weaknesses", parents=[common], help="Find a deck's weak spots with solo and full simulated games",
        description="Goldfishes a deck, plays it against opponents with Forge if that is installed, compares won and "
                    "lost games, and lists the deck's weaknesses with the evidence for each.")
    p.add_argument("file", help="Decklist file, or a Moxfield/Archidekt URL")
    p.add_argument("--vs", action="append", metavar="DECK", default=[],
                   help="Opponent decklist or URL; repeat for more, each is its own matchup. "
                        "Default: preconstructed decks that come with Forge")
    p.add_argument("--precons", type=int, metavar="N", help="Use N of Forge's preconstructed decks as (extra) opponents "
                                                            "(default 3 without --vs)")
    p.add_argument("--table", action="store_true",
                   help="Commander: put all opponents at one table instead of one-on-one games; many times slower")
    p.add_argument("--format", help="commander, or any 60- or 40-card format")
    p.add_argument("--commander", action="append", help="Commander name (if not in the list)")
    p.add_argument("--games", type=int, default=40, help="Full games in total, over all opponents (default 40)")
    p.add_argument("--max-minutes", type=float, default=8, help="Stop the full games after this long (default 8)")
    p.add_argument("--game-timeout", type=int, help="Seconds before one game is given up (default 120, commander 300)")
    p.add_argument("--jobs", type=int, help="Forge processes at once (default: from CPU and memory; ~1-2 GB each)")
    p.add_argument("--seed", type=int, default=1, help="Seed for the games and the choice of precons (default 1)")
    p.add_argument("--logs", metavar="DIR", help="Save each full game's play-by-play here")
    p.add_argument("--allow-missing", action="store_true", help="Play without the cards Forge doesn't have")
    p.add_argument("--goldfish-only", action="store_true", help="Skip the full games")
    p.add_argument("--treat", action="append", metavar="NAME=SPEC", help="Correct a card in the solo games; see goldfish")
    p.set_defaults(func=lambda conn, args: cmd_weaknesses(conn, args, mtg))


def cmd_weaknesses(conn, args, mtg) -> None:
    precons = args.precons if args.precons is not None else (0 if args.vs else 3)
    if args.games < 1 or args.max_minutes <= 0 or precons < 0 or (args.jobs is not None and args.jobs < 1) \
            or (args.game_timeout is not None and args.game_timeout < 1):
        raise mtg.UsageError("--games, --jobs, --game-timeout and --max-minutes must be above zero.")
    if "-" in [args.file] + args.vs:
        raise mtg.UsageError("weaknesses reads the deck more than once, so save it to a file instead of using '-'.")

    solo, sim, deck = _goldfish(conn, args, mtg)
    costs = {c.name: c.cost for c in sim.commanders}
    findings, kind = goldfish_findings(solo, costs)
    report = {"deck": args.file, "findings": findings, "solo": {
        "games": solo["games"], "compared_with": kind, "library": solo["deck_size"], "lands": solo["lands_in_deck"],
        "commander_median_turn": {n: c["median_turn"] for n, c in solo["commander"].items()},
        "slowest_cards": [dict(card=n, average_wait=c["average_wait"], cast_rate=c["cast_rate"])
                          for n, c in goldfish.slow_cards(solo)],
        "never_cast_solo": solo["model"]["held"] + solo["model"]["never_cast"],
        "simplified_cards": sorted(solo["model"]["simplified"]), "unknown_cards": solo["unknown_cards"]}}
    try:
        if args.goldfish_only:
            raise forge.ForgeError("--goldfish-only was used.")
        report["full"] = _full_games(conn, args, mtg, sim, deck, solo["format"], precons)
        findings += game_findings(report["full"]["matches"], report["full"]["won_vs_lost"])
    except forge.ForgeError as e:
        report["full"] = {"skipped": str(e)}
    findings.sort(key=lambda f: f["level"] != "weakness")
    report["caveat"] = ("" if "skipped" in report["full"] else FULL_CAVEAT) + SOLO_CAVEAT
    mtg.emit(args, report, format_report(report))


def _goldfish(conn, args, mtg) -> tuple:
    overrides = goldfish.parse_treats(conn, mtg, args.treat)
    sim, deck, unknown = goldfish.build_deck(conn, mtg, args.file, args.format, args.commander, overrides)
    for name in overrides:
        if name not in {c.name for c in sim.library + sim.commanders}:
            raise mtg.UsageError(f"{name} is not in the deck")
    fmt = mtg.deck_format(args, deck)
    options = types.SimpleNamespace(games=5000, turns=10, seed=args.seed, draw=False, two_player=False,
                                    keep=None, no_mulligans=False, life=None)
    result = goldfish.simulate(sim, goldfish._settings(options, mtg, sim, fmt, ()))
    result.update(format=fmt, unknown_cards=unknown, model=goldfish.model_summary(sim))
    return result, sim, deck


def _full_games(conn, args, mtg, sim, deck, fmt: Optional[str], precons: int) -> dict:
    """Play the matches and add up everything the report needs."""
    if fmt in forge.UNSUPPORTED:
        raise forge.ForgeError(f"Forge can't simulate {fmt}.")
    folder = forge.find_forge()
    java, _ = forge.find_java()
    loaded, game_type = forge.load_decks(conn, mtg, [args.file] + args.vs, fmt if fmt else None, args.commander)
    commander = game_type == "commander"
    decks = list(zip(forge.dck_texts(conn, mtg, loaded), [name for _, name in loaded]))
    decks += forge_precons(folder, commander, precons, args.seed)
    mine, foes = decks[0], decks[1:]
    if not foes:
        raise forge.ForgeError("There is no opponent: pass --vs or --precons.")
    if args.table:
        if not commander or len(foes) > 5:
            raise mtg.UsageError("--table is for Commander, with up to 5 opponents.")
        tables = [foes]
    else:
        tables = [[foe] for foe in foes]
    if args.games < len(tables):
        raise mtg.UsageError(f"--games must be at least {len(tables)}, one per opponent.")
    names = [[mine[1]] + [name for _, name in table] for table in tables]
    matches = [([mine[0]] + [text for text, _ in table], args.games // len(tables) + (i < args.games % len(tables)))
               for i, table in enumerate(tables)]
    logs = Path(args.logs) if args.logs else None
    if logs:
        try:
            logs.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise mtg.UsageError(f"Cannot write logs to {logs}: {e}")

    def on_game(count, game):
        seats = names[game["match"]]
        who = f"{seats[game['winner']]} won" if game["winner"] is not None else game["outcome"]
        print(f"Game {count}/{args.games} ({' vs '.join(seats)}): {who}", file=sys.stderr, flush=True)
        if logs:
            game["file"] = f"game-{count:03}.txt"
            (logs / game["file"]).write_text("\n".join(game["log"]) + "\n", encoding="utf-8")

    jobs = args.jobs or forge.default_jobs(args.games)
    print(f"Playing {args.games} full games with Forge, {jobs} at a time...", file=sys.stderr, flush=True)
    run = forge.play_matches(
        java, folder, matches, jobs=jobs, max_seconds=args.max_minutes * 60, allow_missing=args.allow_missing,
        on_game=on_game, type=game_type, game_timeout=args.game_timeout or (300 if commander else 120), seed=args.seed)
    played = [g for m in run["matches"] for g in m["games"]]
    if run["missing"] and not args.allow_missing and not played:
        raise forge.missing_cards(folder, run["missing"])

    aliases = _face_names(conn, mtg, sim)
    foe_text = "\n".join(text for text, _ in foes)
    own = frozenset(n for n in aliases if not re.search(rf"^\d+ {re.escape(n)}(\||$)", foe_text, re.M))
    start_life = 40 if commander else 20
    read, summaries, files = [], [], []
    for seats, match in zip(names, run["matches"]):
        total = forge.summarize(match["games"], seats)
        summaries.append({"opponents": seats[1:], "finished": total["finished"], "wins": total["decks"][0]["wins"],
                          "win_rate": total["decks"][0]["win_rate"], "win_rate_95": total["decks"][0]["win_rate_95"],
                          "even_share": round(1 / len(seats), 3), "not_counted": total["timeouts"] + total["errors"],
                          "missing_cards": match["missing"]})
        for g in match["games"]:
            if g["outcome"] in ("win", "draw"):
                stats = read_game(g, seats, start_life, own)
                stats["casts"] = [(t, aliases.get(c, c)) for t, c in stats["casts"]]
                read.append(stats)
                files.append(g.get("file"))
    return dict(_analyze(read, files, sim, len(names[0])), matches=summaries, stopped_early=run["stopped"],
                games_requested=args.games, engine=f"Forge {forge.forge_version(folder)}",
                format=game_type, precons=precons, logs=str(logs) if logs else None, source=forge.FORGE_SITE)


def _face_names(conn, mtg, sim) -> Dict[str, str]:
    """{name Forge may log: card name}: a card's own name and those of its faces."""
    out = {}
    for name in {c.name for c in sim.library + sim.commanders}:
        out[name] = name
        for face in mtg.card_faces(conn, name):
            if face.get("face_name"):
                out[face["face_name"]] = name
    return out


def _analyze(read: List[dict], files: list, sim, players: int) -> dict:
    wins = [g for g in read if g["result"] == "win"]
    losses = [g for g in read if g["result"] == "loss"]
    costs = {c.name: c.cost for c in sim.commanders}
    enough = len(wins) >= MIN_EACH and len(losses) >= MIN_EACH
    spells = Counter(c.name for c in sim.library if not c.is_land and not c.land_back)
    cards = card_results(read, dict(spells), len(sim.library)) if read else []
    hurt, hurt_games = Counter(), Counter()
    for g in losses:
        hurt.update(g["damage"])
        hurt_games.update(g["damage"].keys())
    # Typical losses to read first: those whose length is closest to the median loss.
    middle = median(g["turns"] for g in losses) if losses else 0
    typical = sorted((abs(g["turns"] - middle), f) for g, f in zip(read, files) if g["result"] == "loss" and f)
    return {
        "finished": len(read), "wins": len(wins), "losses": len(losses), "draws": len(read) - len(wins) - len(losses),
        "median_win_turn": median(g["turns"] for g in wins) if wins else None,
        "median_loss_turn": middle or None,
        "close_losses": sum(g["winner_life"] <= g["start_life"] / 4 for g in losses),
        "won_vs_lost": compare_signs(read, signs(players, costs)) if enough else [],
        "enough_to_compare": enough,
        "damage_taken_in_losses": [{"source": s, "damage": n, "games": hurt_games[s]} for s, n in hurt.most_common(8)],
        "rarely_cast": sorted((c for c in cards if c["expected_drawn"] >= SEEN_ENOUGH
                               and c["casts"] < c["expected_drawn"] / 4), key=lambda c: -c["expected_drawn"]),
        "cards": cards, "typical_losses": [f for _, f in typical[:3]],
    }


# ---------------------------------------------------------------------------- report

def _share(pair) -> str:
    k, n = pair
    return f"{k}/{n} ({k / n:.0%})"


def format_report(r: dict) -> str:
    solo, full = r["solo"], r["full"]
    lines = [f"Weakness report for {r['deck']}", ""]
    if "skipped" in full:
        lines += [f"Full games: not played. {full['skipped']}", "So there are no win rates; the rest is from solo games."]
    else:
        lines.append(f"Win rate over {full['finished']} full {full['format']} games ({full['engine']}, AI against AI):")
        for m in full["matches"]:
            foe = " + ".join(m["opponents"])
            if not m["finished"]:
                missing = f" (Forge doesn't have {', '.join(m['missing_cards'])})" if m["missing_cards"] else ""
                lines.append(f"  vs {foe}: no finished games{missing}")
                continue
            low, high = m["win_rate_95"]
            lines.append(f"  vs {foe}: {m['wins']} of {m['finished']}, {m['win_rate']:.0%} (95% range {low:.0%} to "
                         f"{high:.0%}; even share {m['even_share']:.0%})")
        if full["format"] == "commander" and all(len(m["opponents"]) == 1 for m in full["matches"]):
            lines.append("  Played one-on-one, not at a four-player table.")
        turns = [f"{what} on its turn {full[key]:g}" for what, key in (("wins", "median_win_turn"),
                                                                       ("loses", "median_loss_turn")) if full[key]]
        if turns:
            lines.append(f"  Usually {' and '.join(turns)}. Close losses (winner at a quarter of its life or less): "
                         f"{full['close_losses']} of {full['losses']}")
        if full["precons"]:
            lines.append("  Some opponents are preconstructed decks that come with Forge, easier than tuned decks.")
        skipped = sum(m["not_counted"] for m in full["matches"])
        if skipped:
            lines.append(f"  Not counted: {skipped} games over the time limit or with an engine error")
        if full["stopped_early"]:
            lines.append(f"  Stopped at --max-minutes; {full['finished']} of {full['games_requested']} games finished. "
                         "Long games are underrepresented.")
        played_without = sorted({c for m in full["matches"] if m["finished"] for c in m["missing_cards"]})
        if played_without:
            lines.append(f"  Played WITHOUT these cards, which Forge doesn't have: {', '.join(played_without)}")

    lines += ["", "Findings (weakness = clear in the numbers, possible = check it):"]
    lines += [f"  [{f['level']}] {f['finding']}, {f['from']}: {f['evidence']}" for f in r["findings"]] \
        or ["  None: nothing stands out from typical decks or separates losses from wins."]
    if not solo["compared_with"]:
        lines.append("  (No benchmark for this deck size, so solo problem rates were not judged; see `goldfish`.)")

    if "skipped" not in full:
        lines.append("")
        if full["enough_to_compare"]:
            lines.append("Won against lost games (own turns):")
            width = max(len(row["sign"]) for row in full["won_vs_lost"])
            lines.append(f"  {'':<{width}}  {'in losses':>12}  {'in wins':>12}  win rate with / without")
            for row in full["won_vs_lost"]:
                rates = " / ".join("-" if v is None else f"{v:.0%}"
                                   for v in (row["win_rate_with"], row["win_rate_without"]))
                lines.append(f"  {row['sign']:<{width}}  {_share(row['in_losses']):>12}  {_share(row['in_wins']):>12}  "
                             f"{rates}" + ("  clear" if row["clear"] else ""))
        else:
            lines.append(f"Won and lost games were not compared: that needs {MIN_EACH} of each, and there were "
                         f"{full['wins']} wins and {full['losses']} losses.")
        if full["damage_taken_in_losses"]:
            lines.append("Most damage taken in losses: " + "; ".join(
                f"{d['source']} {d['damage']} (in {d['games']} of {full['losses']})" for d in full["damage_taken_in_losses"]))
        if full["rarely_cast"]:
            lines.append("Drawn but rarely cast (stuck in hand, or the AI can't use it): " + "; ".join(
                f"{c['card']} (about {c['expected_drawn']:.0f} drawn, {c['casts']} cast)" for c in full["rarely_cast"][:10]))
        for word, better in (("more", True), ("less", False)):
            names = [f"{c['card']} ({c['win_rate_cast']:.0%} cast, {c['win_rate_not_cast']:.0%} not)"
                     for c in full["cards"] if c["clear"] and (c["win_rate_cast"] > c["win_rate_not_cast"]) == better]
            if names:
                lines.append(f"Clearly wins {word} often when it casts: {'; '.join(names)}")
        if full["typical_losses"]:
            lines.append(f"Typical losses to read: {', '.join(str(Path(full['logs']) / f) for f in full['typical_losses'])}")

    lines += ["", f"Solo games ({solo['games']}): {solo['library']}-card library, {solo['lands']} lands"
              + "".join(f"; {n} usually cast by turn {t}" if t else f"; {n} cast in under half the games"
                        for n, t in solo["commander_median_turn"].items())]
    if solo["slowest_cards"]:
        lines.append("Longest in hand: " + "; ".join(
            f"{c['card']} ({c['average_wait']:.1f} turns, cast {c['cast_rate']:.0%} of the time)" for c in solo["slowest_cards"]))
    if solo["never_cast_solo"]:
        lines.append(f"Not judged by the solo games (need an opponent): {', '.join(solo['never_cast_solo'])}")
    if solo["simplified_cards"]:
        lines.append(f"{len(solo['simplified_cards'])} cards had some text ignored in the solo games; "
                     "`goldfish --explain` lists them.")
    if solo["unknown_cards"]:
        lines.append("Unrecognized cards: " + "; ".join(solo["unknown_cards"]))
    lines += ["", r["caveat"]]
    if "skipped" not in full:
        lines.append(f"Source: {full['source']}")
    return "\n".join(lines)
