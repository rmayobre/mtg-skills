#!/usr/bin/env python3
"""Query the bundled Magic: The Gathering card database (built from MTGJSON).

Standard library only. Run `python3 mtg.py --help` or `python3 mtg.py <command> --help`.

Commands:
  card NAME            Oracle text, types, legalities (add --rulings, --printings)
  search [filters]     Find cards by name/text/type/colors/mana value/format/...
  printings NAME       Every printing of a card (set, number, rarity, artist)
  rulings NAME         Official rulings for a card
  set CODE             Set details and its card list
  sets [--query Q]     List sets
  deck FILE            Check a decklist: counts, legality, color identity, curve
  export FILE          Convert a decklist for Arena, MTGO, Moxfield, Archidekt (or JSON)
  mana FILE            Deck math: land count, colored sources, curve (Karsten method)
  odds                 Draw odds: chance to see N copies by a given turn
  goldfish FILE        Simulate solo games: mulligans, mana, commander turn, clock (see goldfish.py)
  simulate DECK DECK   Full AI-vs-AI games between decks, win rates (needs Forge, see forge.py)
  forge [status|setup] The Forge rules engine that simulate uses: check or download it
  weaknesses FILE      Find a deck's weak spots: goldfish + Forge games, won vs lost (see weaknesses.py)
  sql QUERY            Run a read-only SQL query (see references/schema.md)
  info                 Database build info (MTGJSON version, languages)
  data [status|update] Which card data is in use; download the newest now
  rules [NUMBER|WORDS] Comprehensive Rules: a rule by number (903.4) or a keyword search
  glossary TERM        Comprehensive Rules glossary entry
  interaction CARD ... Rules reading list for how cards interact (see interactions.py)
  cite NUMBER ...      Rules by number plus the rules they refer to

Online (need network; see online.py):
  scryfall QUERY       Scryfall search syntax, incl. function tags (otag:ramp)
  price NAME           Today's prices, image and purchase links from Scryfall
  combos               Commander Spellbook combos for cards or a decklist
  edhrec COMMANDER     EDHREC popular/high-synergy cards for a commander (see edhrec.py)
  limited ACTION SET   17Lands draft ratings, pick order, sealed pool builds (see limited.py)
  budget NAME|--deck F Cheaper cards with the same role (Scryfall tags + prices)
  (deck, export and mana also accept a public Moxfield or Archidekt deck URL)

Your collection (stored outside the skill; see collection.py):
  collection import F  Add a ManaBox/Deckbox/Moxfield/... CSV or a plain list
  collection [status|list|have|missing|commanders|export|clear]
  search --owned       Limit a search to cards you own

Add --json to any command for machine-readable output.
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import json
import lzma
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import urllib.parse
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget  # noqa: E402  (sibling module: budget swap roles and queries)
import collection as coll  # noqa: E402  (sibling module: the user's card collection)
import dataset  # noqa: E402  (sibling module: finds, unpacks, and updates card data)
import decklist  # noqa: E402  (sibling module: decklist parsing, export, Moxfield/Archidekt links)
import deckmath  # noqa: E402  (sibling module: draw odds, land and color-source math)
import forge  # noqa: E402  (sibling module: full AI games with the Forge engine)
import edhrec  # noqa: E402  (sibling module: EDHREC commander recommendations, online)
import goldfish  # noqa: E402  (sibling module: solo-play simulation)
import limited  # noqa: E402  (sibling module: 17Lands draft/sealed helper, online)
import online  # noqa: E402  (sibling module, stdlib only)
import rules as cr  # noqa: E402  (sibling module: Comprehensive Rules parser)
import weaknesses  # noqa: E402  (sibling module: deck weakness report from both simulators)
import interactions  # noqa: E402  (sibling module: interaction and cite commands)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
# Local development builds (build/build_db.py, build/fetch_rules.py) write these.
# They win over datasets so a developer always queries what they just built.
DEFAULT_DB = DATA_DIR / "mtg.sqlite"
DEFAULT_RULES = DATA_DIR / "rules.txt"
# Older releases (v1.x) shipped only an xz-compressed database here.
DEFAULT_DB_XZ = DATA_DIR / "mtg.sqlite.xz"
# Release data now comes as a dataset archive (database + rules), either bundled
# in data/ or downloaded from GitHub releases. See dataset.py.

COLOR_ORDER = "WUBRG"
COLOR_WORDS = {
    "white": "W", "blue": "U", "black": "B", "red": "R", "green": "G",
    "colorless": "C", "c": "C",
}

# Formats where a deck is a 100-card singleton with a commander.
COMMANDER_FORMATS = {"commander", "oathbreaker", "brawl", "standardbrawl", "duel", "paupercommander", "predh"}
SINGLETON_FORMATS = COMMANDER_FORMATS
DECK_SIZE = {"commander": 100, "duel": 100, "paupercommander": 100, "predh": 100,
             "brawl": 100, "standardbrawl": 60, "oathbreaker": 60}
UNLIMITED_COPIES = (
    "A deck can have any number of cards named",
    "A deck can have up to",
)
BASIC_LANDS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes",
               "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
               "Snow-Covered Mountain", "Snow-Covered Forest", "Snow-Covered Wastes"}


class UsageError(Exception):
    pass


# --------------------------------------------------------------------------- db

def unpack_xz(xz_path: Path) -> Path:
    """Decompress the shipped .xz database once into a temp folder and reuse it.

    The cache file name includes the archive's size and mtime, so a new release
    unpacks again instead of reading a stale copy.
    """
    st = xz_path.stat()
    cache_dir = Path(os.environ.get("MTG_CACHE_DIR") or Path(tempfile.gettempdir()) / "mtg-skill")
    target = cache_dir / f"mtg-{st.st_size}-{int(st.st_mtime)}.sqlite"
    if target.exists():
        return target
    cache_dir.mkdir(parents=True, exist_ok=True)
    print("Unpacking card database (first run only)...", file=sys.stderr)
    # Write to a temp name and rename, so an interrupted unpack never leaves a broken file.
    fd, tmp_name = tempfile.mkstemp(dir=cache_dir, suffix=".partial")
    try:
        with os.fdopen(fd, "wb") as out, lzma.open(xz_path, "rb") as src:
            shutil.copyfileobj(src, out, length=1 << 20)
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return target


def find_db(path: str | None) -> Path:
    explicit = path or os.environ.get("MTG_DB")
    if explicit:
        db_path = Path(explicit)
        if db_path.suffix == ".xz" and db_path.exists():
            return unpack_xz(db_path)
        if db_path.exists():
            return db_path
        raise UsageError(f"Database not found at {db_path}")
    if DEFAULT_DB.exists():
        return DEFAULT_DB
    ds = active_dataset()
    if ds is not None:
        return ds.db
    if DEFAULT_DB_XZ.exists():
        return unpack_xz(DEFAULT_DB_XZ)
    raise UsageError(no_data_message())


# The dataset in use for this run (set by active_dataset), so `info` can report it.
_ACTIVE: dict = {}


def active_dataset():
    """The newest bundled or downloaded dataset for the chosen language, or None."""
    if "ds" not in _ACTIVE:
        lang = dataset.chosen_language(DATA_DIR)
        try:
            _ACTIVE["ds"] = dataset.best(DATA_DIR, lang)
        except dataset.DatasetError as e:
            print(f"warning: {e}", file=sys.stderr)
            _ACTIVE["ds"] = None
    return _ACTIVE["ds"]


def no_data_message() -> str:
    lang = dataset.chosen_language(DATA_DIR)
    state = dataset.read_state(lang)
    reason = _ACTIVE.get("update_error") or state.get("error") or "no download was tried (automatic updates are off)"
    return (
        f"No card data found. This skill gets its data from {dataset.RELEASES_URL} "
        f"({dataset.archive_name(lang)}), and the download failed: {reason}\n"
        "Without data, answer from general knowledge only and say the card data was unavailable."
    )


def uses_release_data(args) -> bool:
    """True when this run reads release datasets, not explicit or local dev files."""
    if getattr(args, "db", None) or os.environ.get("MTG_DB") or DEFAULT_DB.exists():
        return False
    if not getattr(args, "needs_db", True) and (
            getattr(args, "rules", None) or os.environ.get("MTG_RULES") or DEFAULT_RULES.exists()):
        return False  # rules commands with their own rules file
    return True


def auto_update(args) -> None:
    """Once a day (and whenever there is no data at all), fetch newer data if the network allows.

    Never fails the command: on any error the local data is used as it is.
    """
    if not dataset.auto_update_enabled() or not uses_release_data(args):
        return
    lang = dataset.chosen_language(DATA_DIR)
    try:
        have_data = dataset.best(DATA_DIR, lang) is not None or DEFAULT_DB_XZ.exists()
    except dataset.DatasetError:
        have_data = False
    try:
        result = dataset.check_for_update(DATA_DIR, lang, force=not have_data)
    except dataset.DatasetError as e:
        # No network etc. no_data_message() reports it if there is no data at all.
        _ACTIVE["update_error"] = str(e)
        return
    if result["status"] == "updated":
        _ACTIVE.clear()
        print(f"Updated card data to {dataset.describe(result['dataset'])}.", file=sys.stderr)
    elif result["status"] == "needs_new_skill":
        latest = result["latest"].get("version", "a newer release")
        print(f"note: card data {latest} needs a newer version of this skill; still using the "
              f"installed data. Update the skill from {dataset.RELEASES_URL}.", file=sys.stderr)


def connect(path: str | None) -> sqlite3.Connection:
    db_path = find_db(path)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def rows_to_dicts(rows) -> list[dict]:
    return [dict(r) for r in rows]


def resolve_name(conn: sqlite3.Connection, query: str) -> str:
    """Find the canonical card name for a user-typed name. Raises UsageError if none."""
    q = query.strip()
    for sql in (
        "SELECT name FROM card_names WHERE name = ? LIMIT 1",
        "SELECT name FROM card_names WHERE name = ? COLLATE NOCASE LIMIT 1",
        "SELECT name FROM cards WHERE face_name = ? COLLATE NOCASE LIMIT 1",
        "SELECT name FROM foreign_names WHERE foreign_name = ? COLLATE NOCASE LIMIT 1",
    ):
        row = conn.execute(sql, (q,)).fetchone()
        if row:
            return row["name"]

    like = conn.execute(
        "SELECT name FROM card_names WHERE name LIKE ? ORDER BY length(name) LIMIT 10",
        (f"%{q}%",),
    ).fetchall()
    if len(like) == 1:
        return like[0]["name"]

    all_names = [r["name"] for r in conn.execute("SELECT name FROM card_names")]
    close = difflib.get_close_matches(q, all_names, n=5, cutoff=0.75)
    lowered = {n.lower(): n for n in all_names}
    close_ci = difflib.get_close_matches(q.lower(), list(lowered), n=5, cutoff=0.75)
    if close_ci and (not like) and len(close_ci) == 1:
        return lowered[close_ci[0]]
    suggestions = [r["name"] for r in like] or close or [lowered[c] for c in close_ci]
    if suggestions:
        raise UsageError(f"No exact match for {query!r}. Did you mean: " + "; ".join(suggestions))
    raise UsageError(f"No card found matching {query!r}")


def card_faces(conn, name: str) -> list[dict]:
    return rows_to_dicts(conn.execute(
        "SELECT * FROM cards WHERE name = ? ORDER BY side, id", (name,)
    ))


def legalities(conn, name: str) -> dict:
    return {r["format"]: r["status"] for r in conn.execute(
        "SELECT format, status FROM legalities WHERE name = ? ORDER BY format", (name,)
    )}


def rulings(conn, name: str) -> list[dict]:
    return rows_to_dicts(conn.execute(
        """SELECT r.date, r.text FROM card_ruling r JOIN card_names n ON n.id = r.card_id
           WHERE n.name = ? ORDER BY r.date, r.rowid""", (name,)
    ))


def printings(conn, name: str) -> list[dict]:
    return rows_to_dicts(conn.execute(
        """SELECT p.set_code, s.name AS set_name, s.release_date, p.number, p.rarity,
                  p.artist, p.language, p.finishes, p.is_promo, p.scryfall_id
           FROM printings p LEFT JOIN sets s ON s.code = p.set_code
           WHERE p.name = ?
           ORDER BY s.release_date, p.set_code, p.number""",
        (name,),
    ))


def card_record(conn, name: str, with_rulings=False, with_printings=False) -> dict:
    faces = card_faces(conn, name)
    rec = {"name": name, "faces": faces, "legalities": legalities(conn, name)}
    sets = conn.execute(
        "SELECT DISTINCT set_code FROM printings WHERE name = ?", (name,)
    ).fetchall()
    rec["printing_sets"] = [r["set_code"] for r in sets]
    if with_rulings:
        rec["rulings"] = rulings(conn, name)
    if with_printings:
        rec["printings"] = printings(conn, name)
    return rec


# ----------------------------------------------------------------------- format

def format_face(f: dict) -> list[str]:
    title = f["face_name"] or f["name"]
    head = title + (f"  {f['mana_cost']}" if f["mana_cost"] else "")
    lines = [head, f["type_line"] or ""]
    if f["text"]:
        lines.append(f["text"])
    stats = []
    if f["power"] is not None or f["toughness"] is not None:
        stats.append(f"{f['power']}/{f['toughness']}")
    if f["loyalty"]:
        stats.append(f"Loyalty {f['loyalty']}")
    if f["defense"]:
        stats.append(f"Defense {f['defense']}")
    if stats:
        lines.append(" ".join(stats))
    return lines


def format_card(rec: dict) -> str:
    faces = rec["faces"]
    out = []
    for i, f in enumerate(faces):
        if i:
            out.append("----")
        out.extend(format_face(f))
    first = faces[0]
    mv = first["mana_value"]
    mv = int(mv) if mv is not None and float(mv).is_integer() else mv
    meta = [f"Mana value: {mv}", f"Color identity: {first['color_identity'] or 'C'}"]
    if first["layout"] and first["layout"] != "normal":
        meta.append(f"Layout: {first['layout']}")
    if first["keywords"]:
        meta.append(f"Keywords: {first['keywords']}")
    if first["is_reserved"]:
        meta.append("Reserved List")
    if first["can_be_commander"]:
        meta.append("Can be your commander")
    if first["edhrec_rank"]:
        meta.append(f"EDHREC rank: {first['edhrec_rank']}")
    out.append("")
    out.append(" | ".join(meta))
    legal = rec["legalities"]
    if legal:
        groups: dict[str, list[str]] = {}
        for fmt, status in legal.items():
            groups.setdefault(status, []).append(fmt)
        for status in ("Legal", "Restricted", "Banned"):
            if status in groups:
                out.append(f"{status}: {', '.join(groups[status])}")
    else:
        out.append("Not legal in any format")
    sets = rec.get("printing_sets") or []
    out.append(f"Printed in {len(sets)} set(s)" + (f": {', '.join(sets[:15])}" + (" ..." if len(sets) > 15 else "") if sets else ""))
    if "rulings" in rec:
        out.append("")
        out.append(f"Rulings ({len(rec['rulings'])}):")
        out.extend(f"  {r['date']}: {r['text']}" for r in rec["rulings"])
    if "printings" in rec:
        out.append("")
        out.append(format_printings(rec["printings"]))
    return "\n".join(out)


def format_printings(rows: list[dict]) -> str:
    lines = [f"Printings ({len(rows)}):"]
    for p in rows:
        promo = " promo" if p["is_promo"] else ""
        lines.append(
            f"  {p['release_date'] or '?':10}  {p['set_code']:6} #{p['number'] or '?':<6} "
            f"{p['rarity'] or '':9} {p['set_name'] or ''} — {p['artist'] or 'unknown artist'}"
            f" [{p['finishes'] or ''}]{promo}"
        )
    return "\n".join(lines)


def summary_line(r: dict) -> str:
    mv = r["mana_value"]
    mv = int(mv) if mv is not None and float(mv).is_integer() else mv
    pt = f" {r['power']}/{r['toughness']}" if r.get("power") is not None else ""
    return f"{r['name']}  {r['mana_cost'] or ''}  (MV {mv})  — {r['type_line']}{pt}"


def emit(args, data, text: str) -> None:
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        print(text)


# --------------------------------------------------------------------- commands

def parse_colors(raw: str) -> set[str]:
    raw = raw.strip()
    if raw.lower() in COLOR_WORDS:
        return {COLOR_WORDS[raw.lower()]} - {"C"}
    letters = {ch.upper() for ch in raw if ch.upper() in COLOR_ORDER + "C"}
    if not letters and raw:
        raise UsageError(f"Unrecognized colors {raw!r}; use letters from WUBRG or C")
    return letters - {"C"}


def color_clause(column: str, raw: str, params: list) -> str:
    """Scryfall-like color matching.

    'UR'  -> exactly U and R      '>=UR' -> includes at least U and R
    '<=UR'-> only U and/or R (subset, includes colorless)   'C' -> colorless
    """
    op = "="
    for prefix in (">=", "<=", "=", ">", "<"):
        if raw.startswith(prefix):
            op, raw = prefix, raw[len(prefix):]
            break
    wanted = parse_colors(raw)
    clauses = []
    expr = f"coalesce({column}, '')"
    if op in ("=",):
        for c in COLOR_ORDER:
            clauses.append(f"instr({expr}, '{c}') {'>' if c in wanted else '='} 0")
    elif op in (">=", ">"):
        clauses += [f"instr({expr}, '{c}') > 0" for c in wanted]
        if op == ">":
            clauses.append(f"length({expr}) > {len(wanted)}")
    elif op in ("<=", "<"):
        clauses += [f"instr({expr}, '{c}') = 0" for c in COLOR_ORDER if c not in wanted]
        if op == "<":
            clauses.append(f"length({expr}) < {len(wanted)}")
    return "(" + " AND ".join(clauses or ["1"]) + ")"


def numeric_clause(column: str, raw: str, params: list) -> str:
    m = re.fullmatch(r"\s*(>=|<=|!=|=|>|<)?\s*(\d+(?:\.\d+)?)\s*", raw)
    if not m:
        raise UsageError(f"Expected a number with optional comparison (e.g. '<=3'), got {raw!r}")
    op = m.group(1) or "="
    params.append(float(m.group(2)))
    return f"CAST({column} AS REAL) {op} ?"


def cmd_card(conn, args):
    name = resolve_name(conn, " ".join(args.name))
    rec = card_record(conn, name, args.rulings, args.printings)
    emit(args, rec, format_card(rec))


def cmd_search(conn, args):
    where, params = [], []
    for term in args.name or []:
        where.append("(c.name LIKE ? OR c.face_name LIKE ?)")
        params += [f"%{term}%"] * 2
    for term in args.text or []:
        where.append("c.text LIKE ?")
        params.append(f"%{term}%")
    for term in args.type or []:
        neg = term.startswith("-")
        term = term.lstrip("-")
        where.append(f"c.type_line {'NOT ' if neg else ''}LIKE ?")
        params.append(f"%{term}%")
    for term in args.keyword or []:
        where.append("(',' || coalesce(c.keywords,'') || ',') LIKE ?")
        params.append(f"%,{term},%")
    if args.colors:
        where.append(color_clause("c.colors", args.colors, params))
    if args.identity:
        where.append(color_clause("c.color_identity", args.identity, params))
    if args.mv:
        where.append(numeric_clause("c.mana_value", args.mv, params))
    if args.power:
        where.append(numeric_clause("c.power", args.power, params))
    if args.toughness:
        where.append(numeric_clause("c.toughness", args.toughness, params))
    if args.format:
        where.append(
            "EXISTS (SELECT 1 FROM card_legality l JOIN formats f ON f.id = l.format_id "
            "WHERE l.card_id = c.card_id AND f.name = ? AND l.status IN (1, ?))"
        )
        params += [args.format.lower(), 2 if args.restricted else 1]
    if args.rarity:
        where.append("EXISTS (SELECT 1 FROM printing p WHERE p.card_id = c.card_id AND p.rarity = ?)")
        params.append(args.rarity.lower())
    if args.set:
        where.append("EXISTS (SELECT 1 FROM printing p WHERE p.card_id = c.card_id AND p.set_code = ? COLLATE NOCASE)")
        params.append(args.set)
    if args.commander:
        where.append("c.can_be_commander = 1")
    if not args.include_funny:
        where.append("c.is_funny = 0")
    if args.owned:
        load_owned_table(conn)
        where.append("c.name IN (SELECT name FROM temp.owned)")

    order = {
        "name": "c.name",
        "mv": "c.mana_value, c.name",
        "edhrec": "c.edhrec_rank IS NULL, c.edhrec_rank, c.name",
        "power": "CAST(c.power AS REAL) DESC, c.name",
    }[args.order]
    sql = (
        "SELECT c.name, c.face_name, c.mana_cost, c.mana_value, c.type_line, c.text, "
        "c.power, c.toughness, c.colors, c.color_identity, c.edhrec_rank "
        "FROM cards c " + ("WHERE " + " AND ".join(where) if where else "") +
        f" GROUP BY c.name ORDER BY {order} LIMIT ?"
    )
    params.append(args.limit)
    rows = rows_to_dicts(conn.execute(sql, params))
    if args.json:
        emit(args, rows, "")
        return
    if not rows:
        print("No cards matched.")
        return
    for r in rows:
        print(summary_line(r))
        if args.show_text and r["text"]:
            print("    " + r["text"].replace("\n", "\n    "))
    if len(rows) == args.limit:
        print(f"(showing first {args.limit}; raise --limit for more)")


def cmd_printings(conn, args):
    name = resolve_name(conn, " ".join(args.name))
    rows = printings(conn, name)
    emit(args, {"name": name, "printings": rows}, f"{name}\n" + format_printings(rows))


def cmd_rulings(conn, args):
    name = resolve_name(conn, " ".join(args.name))
    rows = rulings(conn, name)
    text = f"{name} — {len(rows)} ruling(s)\n" + "\n".join(f"{r['date']}: {r['text']}" for r in rows)
    emit(args, {"name": name, "rulings": rows}, text)


def cmd_set(conn, args):
    s = conn.execute("SELECT * FROM sets WHERE code = ? COLLATE NOCASE", (args.code,)).fetchone()
    if not s:
        s = conn.execute("SELECT * FROM sets WHERE name LIKE ? ORDER BY release_date DESC LIMIT 1",
                         (f"%{args.code}%",)).fetchone()
    if not s:
        raise UsageError(f"No set found for {args.code!r}")
    s = dict(s)
    cards = rows_to_dicts(conn.execute(
        """SELECT p.number, c.name, p.rarity, c.mana_cost, c.type_line
           FROM printing p JOIN cards c ON c.card_id = p.card_id AND coalesce(c.side, 'a') = 'a'
           WHERE p.set_code = ? GROUP BY p.number, c.name
           ORDER BY CAST(p.number AS INTEGER), p.number""",
        (s["code"],),
    ))
    s["cards"] = cards
    lines = [f"{s['name']} ({s['code']}) — {s['type']}, released {s['release_date']}, "
             f"{s['total_set_size']} cards"]
    if not args.no_cards:
        lines += [f"  #{c['number']:<5} {c['rarity'] or '':9} {c['name']}  {c['mana_cost'] or ''}" for c in cards]
    emit(args, s, "\n".join(lines))


def cmd_sets(conn, args):
    sql, params = "SELECT code, name, type, release_date, total_set_size FROM sets", []
    clauses = []
    if args.query:
        clauses.append("(name LIKE ? OR code LIKE ?)")
        params += [f"%{args.query}%"] * 2
    if args.type:
        clauses.append("type = ?")
        params.append(args.type)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY release_date DESC LIMIT ?"
    params.append(args.limit)
    rows = rows_to_dicts(conn.execute(sql, params))
    emit(args, rows, "\n".join(
        f"{r['release_date']}  {r['code']:6} {r['name']} ({r['type']}, {r['total_set_size']})" for r in rows))


def parse_deck(text: str, blank_line_sideboard: bool = True):
    """Parse a decklist into (main, side, commanders) Counters of typed names.

    Kept for older callers; new code should use decklist.parse / load_deck.
    Companions count as sideboard, maybeboard cards are dropped."""
    deck = decklist.parse(text, blank_line_sideboard=blank_line_sideboard)
    return deck.counts("main"), deck.counts("side", "companion"), deck.counts("commander")


def load_deck(conn, source: str, fmt: str | None = None, commanders=(), companions=()):
    """Read a decklist (path, '-' or Moxfield/Archidekt URL) and resolve its names.

    Returns (deck, unknown): a decklist.Deck whose entry names are canonical
    card names where the database knows them, and the "No card found" messages
    for the rest. `fmt` only decides whether a blank line starts the sideboard
    (not in Commander formats). Names passed as commanders/companions are moved
    into those sections. With conn None, names are left as typed.
    Other features (collections, budget swaps, recommendations) build on this.
    """
    fmt = fmt.lower() if fmt else None
    try:
        deck = decklist.load(source, blank_line_sideboard=fmt not in COMMANDER_FORMATS)
    except decklist.DeckError as e:
        raise UsageError(str(e))
    unknown = decklist.resolve(deck, lambda n: resolve_name(conn, n)) if conn is not None else []
    for section, names in (("commander", commanders), ("companion", companions)):
        for name in names or ():
            deck.move(resolve_name(conn, name) if conn is not None else name, section)
    return deck, unknown


def deck_format(args, deck) -> str | None:
    """--format, else the format a Moxfield/Archidekt deck says it is."""
    fmt = args.format or deck.format
    return fmt.lower() if fmt else None


def cmd_deck(conn, args):
    deck, unknown = load_deck(conn, args.file, args.format, args.commander, getattr(args, "companion", None))
    fmt = deck_format(args, deck)
    known = {n for n in decklist.iter_names(deck)
             if conn.execute("SELECT 1 FROM card_names WHERE name = ?", (n,)).fetchone()}
    resolved = {n: n for n in known}
    main = deck.counts("main")
    side = deck.counts("side", "companion")
    commanders = deck.counts("commander")

    problems = []

    def total(counter):
        return sum(counter.values())

    identity = set()
    for c in commanders:
        if c in resolved:
            face = card_faces(conn, resolved[c])[0]
            identity |= set(face["color_identity"] or "")

    curve, types, colors_used = Counter(), Counter(), Counter()
    combined = Counter()
    for name, qty in list(main.items()) + list(commanders.items()):
        if name not in resolved:
            continue
        canon = resolved[name]
        combined[canon] += qty
        face = card_faces(conn, canon)[0]
        if "Land" not in (face["types"] or "").split():
            mv = int(face["mana_value"] or 0)
            curve[min(mv, 7)] += qty
        for t in (face["types"] or "").split():
            types[t] += qty
        for ch in face["color_identity"] or "":
            colors_used[ch] += qty
        if fmt in COMMANDER_FORMATS and commanders:
            outside = set(face["color_identity"] or "") - identity
            if outside and name not in commanders:
                problems.append(f"{canon}: color identity {''.join(sorted(outside))} is outside the commander's identity")

    for name, qty in side.items():
        if name in resolved:
            combined[resolved[name]] += qty

    if fmt:
        for canon, qty in combined.items():
            status = legalities(conn, canon).get(fmt, "Not Legal")
            if status == "Banned":
                problems.append(f"{canon}: banned in {fmt}")
            elif status == "Not Legal":
                problems.append(f"{canon}: not legal in {fmt}")
            elif status == "Restricted" and qty > 1:
                problems.append(f"{canon}: restricted in {fmt} (max 1, deck has {qty})")
            face = card_faces(conn, canon)[0]
            unlimited = canon in BASIC_LANDS or any(p in (face["text"] or "") for p in UNLIMITED_COPIES)
            limit = 1 if fmt in SINGLETON_FORMATS else 4
            if not unlimited and qty > limit:
                problems.append(f"{canon}: {qty} copies (max {limit} in {fmt})")
        size = total(main) + total(commanders)
        if fmt in DECK_SIZE:
            if size != DECK_SIZE[fmt]:
                problems.append(f"Deck has {size} cards including commander(s); {fmt} requires exactly {DECK_SIZE[fmt]}")
        elif total(main) < 60:
            problems.append(f"Main deck has {total(main)} cards; minimum is 60")
        if fmt not in COMMANDER_FORMATS and total(side) > 15:
            problems.append(f"Sideboard has {total(side)} cards; maximum is 15")
        if fmt in COMMANDER_FORMATS and not commanders:
            problems.append("No commander given (add a 'Commander' section or --commander NAME)")

    report = {
        "format": fmt,
        "main_count": total(main),
        "sideboard_count": total(side),
        "commanders": [resolved.get(c, c) for c in commanders],
        "companions": list(deck.counts("companion")),
        "maybeboard_count": deck.total("maybe"),
        "deck_name": deck.name,
        "commander_identity": "".join(c for c in COLOR_ORDER if c in identity) if commanders else None,
        "curve": {("7+" if k == 7 else str(k)): v for k, v in sorted(curve.items())},
        "types": dict(types.most_common()),
        "color_identity_counts": {c: colors_used[c] for c in COLOR_ORDER if colors_used[c]},
        "unknown_cards": unknown,
        "problems": problems,
        "legal": (not problems and not unknown) if fmt else None,
    }
    lines = []
    if deck.name:
        lines.append(f"{deck.name}" + (f" ({fmt})" if fmt else ""))
    lines.append(f"Main: {report['main_count']}  Sideboard: {report['sideboard_count']}"
                 + (f"  Maybeboard: {report['maybeboard_count']} (not checked)" if report["maybeboard_count"] else ""))
    if report["companions"]:
        lines.append(f"Companion: {', '.join(report['companions'])}")
    if commanders:
        lines.append(f"Commander(s): {', '.join(report['commanders'])} (identity {report['commander_identity'] or 'C'})")
    lines.append("Curve (non-land, by mana value): " + "  ".join(f"{k}:{v}" for k, v in report["curve"].items()))
    lines.append("Types: " + ", ".join(f"{k} {v}" for k, v in report["types"].items()))
    lines.append("Cards by color identity: " + ", ".join(f"{k} {v}" for k, v in report["color_identity_counts"].items()))
    if unknown:
        lines.append("Unrecognized cards:")
        lines += [f"  {u}" for u in unknown]
    if fmt:
        if problems:
            lines.append(f"NOT legal for {fmt}:")
            lines += [f"  - {p}" for p in problems]
        elif not unknown:
            lines.append(f"Legal for {fmt}.")
    emit(args, report, "\n".join(lines))


def cmd_sql(conn, args):
    query = " ".join(args.query)
    if not re.match(r"^\s*(SELECT|WITH|PRAGMA\s+table_info)\b", query, re.IGNORECASE):
        raise UsageError("Only SELECT / WITH / PRAGMA table_info queries are allowed")
    cur = conn.execute(query)
    rows = [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchmany(args.limit)]
    if args.json:
        emit(args, rows, "")
        return
    if not rows:
        print("(no rows)")
        return
    cols = list(rows[0])
    print("\t".join(cols))
    for r in rows:
        print("\t".join("" if r[c] is None else str(r[c]).replace("\n", "\\n") for c in cols))


def cmd_info(conn, args):
    meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
    for table in ("card_names", "cards", "printing", "sets", "card_ruling", "card_foreign"):
        meta[f"{table}_rows"] = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    try:
        meta["comprehensive_rules_effective"] = load_rules(args.rules).effective or "unknown"
    except UsageError:
        meta["comprehensive_rules_effective"] = "not bundled"
    ds = _ACTIVE.get("ds")
    if ds is not None and uses_release_data(args):
        meta["data_version"] = ds.info.get("version") or "unversioned"
        meta["data_source"] = ds.source
    emit(args, meta, "\n".join(f"{k}: {v}" for k, v in meta.items()))


# ------------------------------------------------------------------------ data

def cmd_data(conn, args):
    """`data status` shows which data is in use; `data update` downloads the newest now."""
    lang = (args.language or dataset.chosen_language(DATA_DIR)).strip().lower()
    if args.action == "update":
        if args.language:
            dataset.save_language(lang)
        try:
            result = dataset.check_for_update(DATA_DIR, lang, force=True)
        except dataset.DatasetError as e:
            raise online.OnlineError(str(e))
        _ACTIVE.clear()
        status = result["status"]
        if status == "updated":
            text = f"Downloaded card data {dataset.describe(result['dataset'])}."
        elif status == "up_to_date":
            text = f"Card data is up to date: {dataset.describe(result['dataset'])}."
        else:
            text = (f"The latest card data ({result['latest'].get('version')}) needs a newer version "
                    f"of this skill. Download the skill again from {dataset.RELEASES_URL}.")
        emit(args, {"status": status, "language": lang,
                    "dataset": result["dataset"].summary() if result.get("dataset") else None}, text)
        return

    # status
    info: dict = {"language": lang, "auto_update": dataset.auto_update_enabled(),
                  "download_from": dataset.base_url()}
    if getattr(args, "db", None) or os.environ.get("MTG_DB"):
        info["in_use"] = {"source": "explicit --db / $MTG_DB"}
    elif DEFAULT_DB.exists():
        info["in_use"] = {"source": "local build", "path": str(DEFAULT_DB)}
    else:
        ds = active_dataset()
        info["in_use"] = ds.summary() if ds else None
        if ds:
            info["in_use"]["age_days"] = round(dataset.age_days(ds), 1)
    info["bundled"] = sorted(dataset.bundled_archives(DATA_DIR))
    state = dataset.read_state(lang)
    if state.get("checked_at"):
        info["last_check"] = dt_text(state["checked_at"])
        latest = state.get("latest") or {}
        info["latest_release_data"] = latest.get("version")
        if latest and str(latest.get("schema_version")) != str(dataset.SCHEMA_VERSION):
            info["note"] = "The latest data needs a newer version of this skill."
        if state.get("error"):
            info["last_error"] = state["error"]
    lines = []
    for k, v in info.items():
        if isinstance(v, dict):
            lines.append(f"{k}:")
            lines.extend(f"  {kk}: {vv}" for kk, vv in v.items())
        else:
            lines.append(f"{k}: {v if v is not None else 'none'}")
    emit(args, info, "\n".join(lines))


def dt_text(ts: float) -> str:
    return datetime.datetime.fromtimestamp(float(ts), datetime.timezone.utc).isoformat(timespec="minutes")


# ----------------------------------------------------------------------- online

def _price_text(prices: dict) -> str:
    labels = {"usd": "$", "usd_foil": "$ foil ", "usd_etched": "$ etched ",
              "eur": "EUR ", "eur_foil": "EUR foil ", "tix": "tix "}
    return ", ".join(f"{labels.get(k, k + ' ')}{v}" for k, v in prices.items()) or "no price listed"


def cmd_scryfall(conn, args):
    result = online.scryfall_search(" ".join(args.query), args.order, args.limit, args.unique)
    if args.json:
        emit(args, result, "")
        return
    cards = result["cards"]
    if not cards:
        print("Scryfall: no cards matched.")
        print(online.source_line(online.SCRYFALL_SITE, result["url"]))
        return
    print(f"Scryfall: {result['total']} card(s) match; showing {len(cards)}.")
    for c in cards:
        print(f"{c['name']}  {c['mana_cost'] or ''}  — {c['type_line']}  [{_price_text(c['prices'])}]")
        if args.show_text and c["oracle_text"]:
            print("    " + c["oracle_text"].replace("\n", "\n    "))
    print(online.source_line(online.SCRYFALL_SITE, result["url"]))


def cmd_price(conn, args):
    c = online.scryfall_card(" ".join(args.name), args.set)
    lines = [
        f"{c['name']} — {c['set_name']} ({c['set']}) #{c['collector_number']}, {c['rarity']}",
        f"Prices (Scryfall, updated daily): {_price_text(c['prices'])}",
    ]
    if c["image"]:
        lines.append(f"Image: {c['image']}")
    for shop, url in c["purchase_uris"].items():
        lines.append(f"Buy ({shop}): {url}")
    lines.append(online.source_line(online.SCRYFALL_SITE, c["scryfall_uri"]))
    emit(args, c, "\n".join(lines))


def _format_combo(v: dict) -> list[str]:
    head = " + ".join(v["cards"])
    if v["also_requires"]:
        head += " + " + " + ".join(f"[{t}]" for t in v["also_requires"])
    lines = [f"* {head}  (identity {v['identity'] or 'C'})",
             f"  Produces: {', '.join(v['produces'])}"]
    if v.get("missing"):
        lines.append(f"  Missing: {', '.join(v['missing'])}")
    if v["mana_needed"]:
        lines.append(f"  Mana needed: {v['mana_needed']}")
    lines.append(f"  {v['url']}")
    return lines


def cmd_combos(conn, args):
    if args.deck:
        # Spellbook matches exact English names, so load_deck fixes typos with the offline DB when we have it.
        deck, _ = load_deck(conn, args.deck, "commander", args.commander)
        main_cards = deck.counts("main", "side", "companion")
        commanders = deck.counts("commander")
        result = online.spellbook_find_my_combos(main_cards, commanders, args.limit)
        if args.json:
            emit(args, result, "")
            return
        lines = [f"Deck identity: {result['identity'] or '?'}",
                 f"Combos in the deck ({len(result['included'])}):"]
        for v in result["included"]:
            lines += _format_combo(v)
        lines.append(f"One card away ({len(result['almost_included'])}):")
        for v in result["almost_included"]:
            lines += _format_combo(v)
        if result["almost_with_more_colors"]:
            lines.append(f"({result['almost_with_more_colors']} more need colors outside the deck's identity)")
        lines.append(online.source_line(online.SPELLBOOK_SITE))
        print("\n".join(lines))
        return

    terms = [f'card:"{n}"' for n in args.card or []]
    if args.identity:
        terms.append(f"coloridentity<={args.identity}")
    if args.query:
        terms.append(args.query)
    if not terms:
        raise UsageError("Give --card NAME, --query Q, or --deck FILE")
    result = online.spellbook_search(" ".join(terms), args.limit)
    if args.json:
        emit(args, result, "")
        return
    lines = [f"Commander Spellbook: {result['total']} combo(s) for {result['query']}; showing {len(result['combos'])}."]
    for v in result["combos"]:
        lines += _format_combo(v)
    search = f"{online.SPELLBOOK_SITE}/search/?{urllib.parse.urlencode({'q': result['query']})}"
    lines.append(online.source_line(online.SPELLBOOK_SITE, search))
    print("\n".join(lines))


# ---------------------------------------------------------- deck import/export

# Layouts where Arena and MTGO name the card by its front face only.
FRONT_FACE_LAYOUTS = {"transform", "modal_dfc", "adventure", "flip", "meld", "reversible_card", "prepare"}


def front_face_names(conn, names) -> dict:
    """Map 'A // B' names of double-faced/adventure cards to 'A' (what Arena and MTGO expect)."""
    out = {}
    if conn is None:
        return out
    for name in names:
        if " // " not in name:
            continue
        row = conn.execute("SELECT layout, face_name FROM cards WHERE name = ? ORDER BY side LIMIT 1",
                           (name,)).fetchone()
        if row and row["layout"] in FRONT_FACE_LAYOUTS and row["face_name"]:
            out[name] = row["face_name"]
    return out


def cmd_export(conn, args):
    deck, unknown = load_deck(conn, args.file, args.format, args.commander, args.companion)
    for u in unknown:
        print(f"warning: {u} (kept as typed)", file=sys.stderr)
    if args.json:
        args.to = "json"
    names = front_face_names(conn, decklist.iter_names(deck)) if args.to in ("arena", "mtgo") else {}
    if args.to == "moxfield" and deck.sections["commander"]:
        print("note: Moxfield's text import lists commanders with the deck; choose "
              + ", ".join(e.name for e in deck.sections["commander"]) + " as commander in its import dialog.",
              file=sys.stderr)
    if args.to == "arena" and deck.sections["maybe"]:
        print("note: Arena has no maybeboard; those cards were left out.", file=sys.stderr)
    text = decklist.export(deck, args.to, display_names=names, printings=not args.no_printings)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {deck.total('commander', 'companion', 'main', 'side')} cards to {args.out} ({args.to}).")
    else:
        sys.stdout.write(text)


# ------------------------------------------------------------------- deck math

def _pct(p: float) -> str:
    return f"{p * 100:.1f}%"


def cmd_odds(conn, args):
    deck_size, copies = args.deck_size, args.copies
    label = f"{copies} cop{'y' if copies == 1 else 'ies'}"
    if args.deck:
        if conn is None:
            raise UsageError(no_data_message())
        deck, _ = load_deck(conn, args.deck, args.format, args.commander)
        counts = deck.counts("main")
        deck_size = deck.total("main")
        if args.card:
            wanted = [resolve_name(conn, c) for c in args.card]
            copies = sum(counts.get(n, 0) for n in wanted)
            missing = [n for n in wanted if n not in counts]
            if missing:
                print(f"note: not in the main deck: {', '.join(missing)}", file=sys.stderr)
            label = " / ".join(wanted) + f" ({copies} in deck)"
        elif args.lands:
            copies = sum(q for n, q in counts.items()
                         if any(deckmath.is_land(f) for f in card_faces(conn, n)[:1]))
            label = f"lands ({copies} in deck)"
        elif args.copies is None:
            raise UsageError("With --deck, give --card NAME (repeatable) or --lands")
    if deck_size is None or copies is None:
        raise UsageError("Give --deck-size and --copies, or --deck FILE with --card NAME / --lands")
    if not 0 <= copies <= deck_size:
        raise UsageError(f"--copies must be between 0 and the deck size ({deck_size})")
    extra = bool(args.multiplayer)
    rows = deckmath.draw_odds(deck_size, copies, args.turns, args.at_least, extra, args.hand)
    result = {"deck_size": deck_size, "copies": copies, "at_least": args.at_least, "what": label,
              "multiplayer_first_draw": bool(extra), "rows": rows}
    if args.seen is not None:
        result["seen"] = {"cards": args.seen,
                          "probability": deckmath.prob_at_least(deck_size, copies, args.seen, args.at_least)}
    lines = [f"Chance to see at least {args.at_least} of {label} in a {deck_size}-card deck"
             + (" (first player draws on turn 1)" if extra else "") + ":",
             "  turn   on the play   on the draw"]
    for r in rows:
        t = "hand" if r["turn"] == 0 else f"T{r['turn']}"
        lines.append(f"  {t:5}  {_pct(r['on_play']):>11}   {_pct(r['on_draw']):>11}")
    if args.seen is not None:
        lines.append(f"In {args.seen} cards seen: {_pct(result['seen']['probability'])}")
    lines.append("(Hypergeometric, no mulligans.)")
    emit(args, result, "\n".join(lines))


def first_printing_rarity(conn, name: str) -> str | None:
    row = conn.execute(
        """SELECT p.rarity FROM printings p LEFT JOIN sets s ON s.code = p.set_code
           WHERE p.name = ? ORDER BY s.release_date LIMIT 1""", (name,)).fetchone()
    return row["rarity"] if row else None


def cmd_mana(conn, args):
    deck, unknown = load_deck(conn, args.file, args.format, args.commander, args.companion)
    fmt = deck_format(args, deck)
    commander_format = fmt in COMMANDER_FORMATS if fmt else bool(deck.sections["commander"])
    cards = []
    identity = set()
    for section in ("commander", "main"):
        for name, qty in deck.counts(section).items():
            faces = card_faces(conn, name)
            if not faces:
                continue  # unknown card, reported below
            if section == "commander":
                identity |= set(faces[0]["color_identity"] or "")
            cards.append({"name": name, "qty": qty, "section": section, "faces": faces,
                          "rarity": first_printing_rarity(conn, name) if len(faces) > 1 else None})
    report = deckmath.mana_report(
        cards, commander_format=commander_format, companion=bool(deck.sections["companion"]),
        deck_colors="".join(sorted(identity)) if deck.sections["commander"] else None,
        cheap_draw_ramp=args.ramp)
    report["format"] = fmt
    report["unknown_cards"] = unknown

    rec = report["recommended_lands"]
    lines = [f"Main deck: {report['deck_size']} cards, {report['lands']} lands"
             + (f" + {len(report['mdfc_lands'])} spell/land MDFC(s) (= {report['land_equivalents']} land equivalents)"
                if report["mdfc_lands"] else ""),
             f"Average mana value (nonland): {report['avg_mana_value']}  over {report['nonland_cards']} cards",
             "Curve: " + "  ".join(f"{k}:{v}" for k, v in report["curve"].items()),
             f"Cheap card draw / ramp (MV<=2): {report['cheap_draw_ramp']['count']}"
             + (f" ({', '.join(report['cheap_draw_ramp']['cards'][:12])}"
                + (" ..." if len(report['cheap_draw_ramp']['cards']) > 12 else "") + ")"
                if report["cheap_draw_ramp"]["cards"] and args.ramp is None else ""),
             f"Recommended lands: {rec['lands']} (~{rec['rounded']}) — {rec['basis']}"]
    diff = report["land_equivalents"] - rec["lands"]
    if abs(diff) >= 1:
        lines.append(f"  This deck runs {abs(diff):.1f} {'more' if diff > 0 else 'fewer'} land(s) than recommended.")
    lines.append("Land drops: " + "  ".join(f"T{r['turn']} {_pct(r['probability'])}" for r in report["land_drops"]))
    if report["colors"]:
        lines.append("Colored sources (have / needed for the hardest card):")
        for col, c in report["colors"].items():
            hard = c.get("hardest_card")
            if hard:
                need = hard["needed"] if hard["needed"] is not None else "more than the land count"
                flag = f"  SHORT by {c['short_by']}" if c.get("short_by") else ""
                lines.append(f"  {col}: {c['sources']} / {need}  ({hard['card']}: {hard['pips']} pip(s) on turn "
                             f"{hard['turn']}){flag}")
            else:
                lines.append(f"  {col}: {c['sources']} (no spells need {col})")
    if unknown:
        lines.append("Unrecognized cards (left out):")
        lines += [f"  {u}" for u in unknown]
    lines.append("Assumptions: " + report["assumptions"])
    emit(args, report, "\n".join(lines))



ONLINE_COMMANDS = {"scryfall", "price", "combos", "budget", "edhrec", "limited"}
# Commands that work without card data (names are left as typed).
DB_OPTIONAL_COMMANDS = ONLINE_COMMANDS | {"export", "odds"}


# ------------------------------------------------------------------ collection

def load_owned_table(conn) -> dict:
    """Put the user's collection in a temp table `owned(name, qty)` for SQL joins.

    The database is opened read-only, but TEMP tables live in a separate
    in-memory database, so this works. Returns name -> qty.
    """
    data = coll.load()
    owned = coll.owned_counts(data)
    if not owned:
        raise UsageError(f"No collection imported yet ({coll.path()}). Run `collection import FILE` first.")
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS owned (name TEXT PRIMARY KEY, qty INTEGER)")
    conn.execute("DELETE FROM temp.owned")
    conn.executemany("INSERT INTO temp.owned VALUES (?, ?)", owned.items())
    return owned


def exact_name(conn, raw: str):
    """Canonical card name for an exact (case-insensitive) or face name, else None.

    Imports use this rather than resolve_name: a fuzzy guess on thousands of
    collection rows would silently file cards under the wrong name.
    """
    q = raw.strip()
    for sql in (
        "SELECT name FROM card_names WHERE name = ? COLLATE NOCASE LIMIT 1",
        "SELECT name FROM cards WHERE face_name = ? COLLATE NOCASE LIMIT 1",
        "SELECT name FROM foreign_names WHERE foreign_name = ? COLLATE NOCASE LIMIT 1",
    ):
        row = conn.execute(sql, (q,)).fetchone()
        if row:
            return row["name"]
    # "Fire/Ice" or "Fire // Ice" spelled with other spacing
    if "/" in q:
        parts = [p.strip() for p in q.split("/") if p.strip()]
        row = conn.execute("SELECT name FROM card_names WHERE name = ? COLLATE NOCASE LIMIT 1",
                           (" // ".join(parts),)).fetchone()
        if row:
            return row["name"]
    return None


def read_input(file: str) -> str:
    if file == "-":
        return sys.stdin.read()
    try:
        return Path(file).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return Path(file).read_text(encoding="latin-1")


def deck_wanted(conn, text: str, extra_commanders=()) -> tuple:
    """(wanted name -> qty, commander names, unknown names) for a decklist."""
    main, side, commanders = parse_deck(text, blank_line_sideboard=False)
    for c in extra_commanders:
        main.pop(c, None)
        commanders[c] = 1
    wanted, unknown, cmdrs = Counter(), [], []
    for section in (commanders, main):
        for n, q in section.items():
            try:
                name = resolve_name(conn, n)
            except UsageError:
                unknown.append(n)
                continue
            wanted[name] += q
            if section is commanders:
                cmdrs.append(name)
    return wanted, cmdrs, unknown


def _money(x) -> str:
    return "?" if x is None else f"${x:,.2f}"


def cmd_collection(conn, args):
    action, rest = args.action, args.target
    if action == "import":
        if not rest:
            raise UsageError("Give the file to import: collection import FILE (or - for stdin)")
        rows = coll.parse(read_input(rest[0]))
        if not rows:
            raise UsageError("No cards found in that file.")
        data = coll.empty() if args.replace else coll.load()
        result = coll.merge(data, rows, lambda n: exact_name(conn, n),
                            "stdin" if rest[0] == "-" else Path(rest[0]).name)
        where = coll.save(data)
        result.update(coll.summary(data))
        lines = [f"Imported {result['cards_added']} cards ({result['unique_added']} unique) into {where}.",
                 f"Collection now: {result['total_cards']} cards, {result['unique_cards']} unique."]
        if result["unknown"]:
            names = list(result["unknown"])
            lines.append(f"{len(names)} name(s) not found in the card data (kept as unresolved): "
                         + "; ".join(names[:15]) + (" ..." if len(names) > 15 else ""))
        emit(args, result, "\n".join(lines))
        return

    if action == "clear":
        removed = coll.clear()
        emit(args, {"cleared": removed, "path": str(coll.path())},
             f"Deleted the collection at {coll.path()}." if removed else "There was no collection to delete.")
        return

    data = coll.load()
    owned = coll.owned_counts(data)

    if action == "status":
        s = coll.summary(data)
        if not owned:
            emit(args, s, f"No collection imported yet. It would be stored at {s['path']}.")
            return
        lines = [f"Collection at {s['path']} (updated {s['updated']})",
                 f"{s['total_cards']} cards, {s['unique_cards']} unique, {s['foil_cards']} foil",
                 f"Imported from: {', '.join(s['sources']) or '?'}"]
        if s["unresolved"]:
            lines.append(f"{len(s['unresolved'])} unresolved name(s): " + "; ".join(list(s["unresolved"])[:10]))
        emit(args, s, "\n".join(lines))
        return

    if not owned:
        raise UsageError(f"No collection imported yet ({coll.path()}). Run `collection import FILE` first.")

    if action in ("list", "export"):
        needle = " ".join(rest).lower()
        items = sorted((n, e) for n, e in data["cards"].items() if needle in n.lower())
        if action == "list":
            items = items[:args.limit]
        emit(args, [{"name": n, **e} for n, e in items],
             "\n".join(f"{e['qty']} {n}" for n, e in items) or "No cards matched.")
        return

    if action == "have":
        if not rest:
            raise UsageError("Give card names: collection have NAME [NAME ...] (quote names with spaces)")
        result = []
        for raw in rest:
            try:
                name = resolve_name(conn, raw)
            except UsageError:
                name = raw
            e = data["cards"].get(name, {})
            result.append({"name": name, "qty": e.get("qty", 0), "foil": e.get("foil", 0), "sets": e.get("sets", [])})
        emit(args, result, "\n".join(
            f"{r['name']}: {r['qty']} owned" + (f" ({r['foil']} foil)" if r["foil"] else "")
            + (f", sets {', '.join(r['sets'])}" if r["sets"] else "") for r in result))
        return

    if action == "missing":
        if not rest:
            raise UsageError("Give a decklist file: collection missing FILE [--prices]")
        wanted, _, unknown = deck_wanted(conn, read_input(rest[0]), args.commander or [])
        short = coll.missing(wanted, owned, ignore=BASIC_LANDS)
        # Basic lands count as owned: everyone has them.
        have = sum(q if n in BASIC_LANDS else min(q, owned.get(n, 0)) for n, q in wanted.items())
        result = {"deck_cards": sum(wanted.values()), "owned_cards": have,
                  "missing": [{"name": n, **v} for n, v in sorted(short.items())], "unknown": unknown}
        price_error = None
        if args.prices and short:
            try:
                priced = online.scryfall_prices(list(short))
                total = 0.0
                for m in result["missing"]:
                    card = priced["cards"].get(m["name"])
                    each = online.usd(card) if card else None
                    m["usd_each"] = each
                    m["scryfall_uri"] = card.get("scryfall_uri") if card else None
                    m["usd"] = None if each is None else round(each * m["short"], 2)
                    total += m["usd"] or 0
                result["missing"].sort(key=lambda m: -(m.get("usd") or 0))
                result["usd_total"] = round(total, 2)
                result["source"] = online.SCRYFALL_SITE
            except online.OnlineError as e:
                price_error = e
        lines = [f"You own {result['owned_cards']} of the deck's {result['deck_cards']} cards "
                 f"(basic lands not counted as missing). Missing {sum(v['short'] for v in short.values())}:"]
        for m in result["missing"]:
            price = f"  {_money(m.get('usd'))}" if "usd" in m else ""
            if m.get("scryfall_uri"):
                price += f"  {m['scryfall_uri']}"
            have = f" (have {m['own']})" if m["own"] else ""
            lines.append(f"{m['short']} {m['name']}{have}{price}")
        if "usd_total" in result:
            lines.append(f"Estimated cost: {_money(result['usd_total'])} (Scryfall daily prices, typical printing)")
            lines.append(online.source_line(online.SCRYFALL_SITE))
        if unknown:
            lines.append("Not found in the card data: " + "; ".join(unknown))
        emit(args, result, "\n".join(lines))
        if price_error:
            raise price_error
        return

    if action == "commanders":
        load_owned_table(conn)
        fmt = (args.format or "commander").lower()
        rows = conn.execute(
            "SELECT c.name, max(c.color_identity) AS identity, max(c.type_line) AS type_line, "
            "max(c.can_be_commander) AS can_cmd FROM cards c JOIN temp.owned o ON o.name = c.name "
            "WHERE EXISTS (SELECT 1 FROM card_legality l JOIN formats f ON f.id = l.format_id "
            "  WHERE l.card_id = c.card_id AND f.name = ? AND l.status = 1) "
            "GROUP BY c.name", (fmt,)).fetchall()
        pool = [(r["name"], set(r["identity"] or ""), "Land" in (r["type_line"] or "")) for r in rows]
        out = []
        for r in rows:
            if not r["can_cmd"]:
                continue
            ident = set(r["identity"] or "")
            fits = [p for p in pool if p[1] <= ident and p[0] != r["name"]]
            out.append({"commander": r["name"], "identity": r["identity"] or "C",
                        "owned_playable": len(fits), "owned_nonland": sum(1 for p in fits if not p[2]),
                        "owned_lands": sum(1 for p in fits if p[2])})
        out.sort(key=lambda x: (-x["owned_nonland"], x["commander"]))
        out = out[:args.limit]
        emit(args, out, "\n".join(
            f"{x['commander']} ({x['identity']}): {x['owned_nonland']} nonland + {x['owned_lands']} land cards you own fit"
            for x in out) or "You own no cards that can be a commander in this format.")
        return

    raise UsageError(f"Unknown collection action {action!r}")


# ---------------------------------------------------------------------- budget

def card_brief(conn, name: str):
    """Offline facts budget swaps need: name, text, type_line, mana_value, identity."""
    if conn is None:
        return None
    try:
        name = resolve_name(conn, name)
    except UsageError:
        return None
    faces = card_faces(conn, name)
    return {
        "name": name,
        "text": "\n".join(f["text"] or "" for f in faces),
        "type_line": " // ".join(f["type_line"] or "" for f in faces),
        "mana_value": faces[0]["mana_value"],
        "identity": faces[0]["color_identity"] or "",
    }


def find_swaps(conn, name: str, args, *, identity=None, price=None, owned=None) -> dict:
    """Cheaper cards with the same role as `name` (one Scryfall search)."""
    info = card_brief(conn, name)
    if info is None:  # no offline data: describe the card from Scryfall instead
        c = online.scryfall_card(name)
        info = {"name": c["name"], "text": c["oracle_text"], "type_line": c["type_line"],
                "mana_value": None, "identity": c["color_identity"]}
        price = online.usd(c) if price is None else price
    if price is None and args.max_price is None:
        price = online.usd(online.scryfall_card(info["name"]))
    roles = [args.tag] if args.tag else budget.roles(info["text"], info["type_line"])
    result = {"card": info["name"], "usd": price, "roles": roles, "query": None, "url": None, "swaps": []}
    if not roles:
        result["note"] = ("Could not tell this card's role from its text. Pass --tag with a Scryfall "
                          "function tag (e.g. removal, ramp, card-draw).")
        return result
    ceiling = args.max_price if args.max_price is not None else price
    max_mv = None
    if not args.any_mv and info["mana_value"] is not None:
        max_mv = info["mana_value"] + 1
    query = budget.swap_query(
        info["name"], roles[0],
        identity=identity if identity is not None else info["identity"],
        fmt=args.format, max_usd=ceiling, max_mv=max_mv,
        card_type=budget.main_type(info["type_line"]) if args.same_type else None)
    found = online.scryfall_search(query, "edhrec", args.limit)
    result["query"], result["url"] = query, found["url"]
    for c in found["cards"]:
        result["swaps"].append({"name": c["name"], "usd": online.usd(c), "mana_cost": c["mana_cost"],
                                "type_line": c["type_line"], "owned": (owned or {}).get(c["name"], 0),
                                "oracle_text": c["oracle_text"], "scryfall_uri": c["scryfall_uri"]})
    if not result["swaps"]:
        result["note"] = f"Scryfall found nothing for: {query}. Try --tag with another role, --any-mv, or a higher --max-price."
    return result


def _swap_lines(r: dict, show_text: bool) -> list:
    head = f"{r['card']} ({_money(r['usd'])})"
    if r["roles"]:
        head += f" — role: {r['roles'][0]}" + (f" (also {', '.join(r['roles'][1:])})" if len(r["roles"]) > 1 else "")
    lines = [head]
    for s in r["swaps"]:
        owned = f"  [you own {s['owned']}]" if s["owned"] else ""
        link = f"  {s['scryfall_uri']}" if s.get("scryfall_uri") else ""
        lines.append(f"  -> {s['name']}  {s['mana_cost'] or ''}  {_money(s['usd'])}{owned}{link}")
        if show_text and s["oracle_text"]:
            lines.append("       " + s["oracle_text"].replace("\n", "\n       "))
    if r.get("note"):
        lines.append(f"  ({r['note']})")
    if r.get("url"):
        lines.append(f"  Search: {r['url']}")
    return lines


def cmd_budget(conn, args):
    try:
        owned = coll.owned_counts(coll.load())
    except coll.CollectionError:
        owned = {}
    identity = args.identity
    if not args.deck:
        if not args.name:
            raise UsageError("Give a card name, or --deck FILE")
        r = find_swaps(conn, " ".join(args.name), args, identity=identity, owned=owned)
        r["source"] = online.SCRYFALL_SITE
        emit(args, r, "\n".join(_swap_lines(r, args.show_text) + [online.source_line(online.SCRYFALL_SITE)]))
        return

    if conn is None:
        raise UsageError("budget --deck needs the offline card data to read the decklist.")
    wanted, cmdrs, unknown = deck_wanted(conn, read_input(args.deck), args.commander or [])
    if identity is None:
        # Commander: the commander's identity. Otherwise: every color the deck uses.
        names = cmdrs or list(wanted)
        letters = set()
        for n in names:
            letters |= set((card_faces(conn, n)[0]["color_identity"] or ""))
        identity = "".join(c for c in COLOR_ORDER if c in letters)
    candidates = [n for n in wanted if n not in BASIC_LANDS and n not in cmdrs]
    priced = online.scryfall_prices(candidates)
    prices = {n: online.usd(priced["cards"].get(n)) for n in candidates}
    expensive = sorted((n for n in candidates if prices[n] is not None), key=lambda n: -prices[n])
    if args.over is not None:
        expensive = [n for n in expensive if prices[n] > args.over]
    expensive = expensive[:args.top]
    total = round(sum((prices[n] or 0) * wanted[n] for n in candidates), 2)
    results = [find_swaps(conn, n, args, identity=identity, price=prices[n], owned=owned) for n in expensive]
    out = {"identity": identity or "C", "deck_usd": total, "cards": results, "unknown": unknown,
           "source": online.SCRYFALL_SITE}
    lines = [f"Deck price about {_money(total)} (Scryfall daily prices, typical printing; basics and commander excluded).",
             f"Cheaper options for the {len(results)} most expensive card(s), identity {identity or 'C'}:"]
    for r in results:
        lines += _swap_lines(r, args.show_text)
    lines.append(online.source_line(online.SCRYFALL_SITE))
    emit(args, out, "\n".join(lines))



# ------------------------------------------------------------- rules commands

def load_rules(path: str | None) -> cr.Rules:
    explicit = path or os.environ.get("MTG_RULES")
    if explicit:
        rules_path = Path(explicit)
    elif DEFAULT_RULES.exists():
        rules_path = DEFAULT_RULES
    else:
        ds = active_dataset()
        rules_path = ds.rules if ds is not None else None
        if rules_path is None:
            raise UsageError(no_data_message())
    if not rules_path.exists():
        raise UsageError(
            f"Comprehensive Rules not found at {rules_path}. Release datasets include rules.txt; "
            "for a local build run build/fetch_rules.py."
        )
    try:
        return cr.load(rules_path)
    except ValueError as e:
        raise UsageError(f"{rules_path}: {e}")


def format_rule(e: dict) -> str:
    # Rules print as "903.4. Text" (as in the document), subrules as "903.4a Text".
    sep = "" if e["kind"] == "subrule" else "."
    body = e["text"].replace("\n", "\n    ")
    return f"{e['number']}{sep} {body}"


def cmd_rules(conn, args):
    rules = load_rules(args.rules)
    query = " ".join(args.query).strip()
    header = f"Comprehensive Rules (effective {rules.effective or 'date unknown'})"

    if not query:
        # Table of contents: chapters and sections, to find where to look.
        toc = [e for e in rules.entries if e["kind"] in ("chapter", "section")]
        lines = [header, ""] + [("" if e["kind"] == "chapter" else "  ") + format_rule(e) for e in toc]
        lines.append(f"\nGlossary: {len(rules.glossary)} terms (use the glossary command)")
        emit(args, {"effective": rules.effective, "contents": toc}, "\n".join(lines))
        return

    if cr.looks_like_number(query):
        found = rules.lookup(query)
        if not found:
            number = cr.normalize_number(query)
            close = difflib.get_close_matches(number, list(rules.by_number), n=5, cutoff=0.6)
            hint = f" Nearby: {', '.join(close)}" if close else ""
            raise UsageError(f"No rule {number} in the rules effective {rules.effective}.{hint}")
        emit(args, {"effective": rules.effective, "rules": found},
             header + "\n\n" + "\n\n".join(format_rule(e) for e in found))
        return

    # Only exact or containing matches here; close spellings are noise next to search results.
    terms = rules.find_terms(query, fuzzy=False)[:3]
    found = rules.search(query, args.limit)
    lines = [header]
    for g in terms:
        lines += ["", f"Glossary: {g['term']}", "    " + g["text"].replace("\n", "\n    ")]
    lines.append("")
    if found:
        lines.append(f"Rules containing all of: {query}")
        lines += ["", "\n\n".join(format_rule(e) for e in found)]
        if len(found) == args.limit:
            lines.append(f"\n(showing first {args.limit}; raise --limit or add words to narrow it)")
    else:
        lines.append(f"No rule contains all of: {query}. Try fewer or different words.")
    emit(args, {"effective": rules.effective, "glossary": terms, "rules": found}, "\n".join(lines))


def cmd_glossary(conn, args):
    rules = load_rules(args.rules)
    query = " ".join(args.term)
    found = rules.find_terms(query)
    if not found:
        found = rules.search_glossary(query)
    if not found:
        raise UsageError(f"No glossary term matches {query!r}. Try: rules {query}")
    text = "\n\n".join(f"{g['term']}\n    " + g["text"].replace("\n", "\n    ") for g in found)
    emit(args, {"effective": rules.effective, "glossary": found}, text)


# -------------------------------------------------------------------------- cli

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Output JSON")
    common.add_argument("--db", help="Path to mtg.sqlite (default: ../data/mtg.sqlite or $MTG_DB)")
    common.add_argument("--rules", help="Path to the Comprehensive Rules TXT (default: ../data/rules.txt or $MTG_RULES)")

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 parents=[common])
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("card", parents=[common], help="Look up one card")
    p.add_argument("name", nargs="+")
    p.add_argument("--rulings", action="store_true", help="Include rulings")
    p.add_argument("--printings", action="store_true", help="Include every printing")
    p.set_defaults(func=cmd_card)

    p = sub.add_parser("search", parents=[common], help="Search cards with filters",
                       description="All filters combine with AND. Repeat --text/--type/--name to add more terms.")
    p.add_argument("--name", action="append", help="Name contains")
    p.add_argument("--text", action="append", help="Rules text contains (literal, case-insensitive)")
    p.add_argument("--type", action="append", help="Type line contains, e.g. 'Legendary Creature', 'Elf'; exclude with --type=-Creature")
    p.add_argument("--keyword", action="append", help="Has keyword ability, e.g. Flying")
    p.add_argument("--colors", help="Colors: 'UR' exactly, '>=UR' at least, '<=UR' within, 'C' colorless")
    p.add_argument("--identity", help="Color identity, same syntax as --colors (commander: '<=BG')")
    p.add_argument("--mv", help="Mana value, e.g. 3, '<=2', '>=5'")
    p.add_argument("--power", help="Power, e.g. '>=4'")
    p.add_argument("--toughness", help="Toughness, e.g. '<=1'")
    p.add_argument("--format", help="Legal in format (commander, modern, standard, pauper, ...)")
    p.add_argument("--restricted", action="store_true", help="With --format, also include restricted cards")
    p.add_argument("--rarity", help="Has a printing at this rarity (common/uncommon/rare/mythic)")
    p.add_argument("--set", help="Has a printing in this set code")
    p.add_argument("--commander", action="store_true", help="Only cards that can be a commander")
    p.add_argument("--include-funny", action="store_true", help="Include Un-set / acorn cards")
    p.add_argument("--order", choices=["name", "mv", "edhrec", "power"], default="edhrec")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--show-text", action="store_true", help="Print rules text under each result")
    p.add_argument("--owned", action="store_true", help="Only cards in your imported collection")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("printings", parents=[common], help="List printings of a card")
    p.add_argument("name", nargs="+")
    p.set_defaults(func=cmd_printings)

    p = sub.add_parser("rulings", parents=[common], help="Rulings for a card")
    p.add_argument("name", nargs="+")
    p.set_defaults(func=cmd_rulings)

    p = sub.add_parser("set", parents=[common], help="Set details and card list")
    p.add_argument("code")
    p.add_argument("--no-cards", action="store_true")
    p.set_defaults(func=cmd_set)

    p = sub.add_parser("sets", parents=[common], help="List sets, newest first")
    p.add_argument("--query")
    p.add_argument("--type", help="expansion, core, commander, masters, ...")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_sets)

    p = sub.add_parser("deck", parents=[common], help="Analyze/validate a decklist (file, '-', or Moxfield/Archidekt URL)")
    p.add_argument("file")
    p.add_argument("--companion", action="append", help="Companion name (if not in the list)")
    p.add_argument("--format", help="Validate against this format")
    p.add_argument("--commander", action="append", help="Commander name (if not in the list)")
    p.set_defaults(func=cmd_deck)

    p = sub.add_parser("export", parents=[common], help="Convert a decklist (file, '-', or Moxfield/Archidekt URL)",
                       description="Reads Arena, MTGO (.txt/.dek), Moxfield, Archidekt and CSV lists, or a public "
                                   "Moxfield/Archidekt deck URL (needs network), fixes card names with the "
                                   "offline data, and writes the list for another app.")
    p.add_argument("file")
    p.add_argument("--to", choices=decklist.EXPORT_FORMATS, default="arena")
    p.add_argument("--out", help="Write to this file instead of stdout")
    p.add_argument("--no-printings", action="store_true", help="Leave out set codes and collector numbers")
    p.add_argument("--format", help="Deck format (a blank line is not a sideboard break in commander formats)")
    p.add_argument("--commander", action="append", help="Move this card into the commander section")
    p.add_argument("--companion", action="append", help="Move this card into the companion section")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("mana", parents=[common], help="Deck math: lands, colored sources, curve (Karsten)",
                       description="Recommends a land count (Karsten 2022 regression) and checks each "
                                   "color's sources against the hardest card to cast on curve.")
    p.add_argument("file", help="Decklist file, '-' for stdin, or a Moxfield/Archidekt URL")
    p.add_argument("--format", help="Deck format (commander formats use the 99-card formula)")
    p.add_argument("--commander", action="append", help="Commander name (if not in the list)")
    p.add_argument("--companion", action="append", help="Companion name (if not in the list)")
    p.add_argument("--ramp", type=int, help="Override the count of cheap card draw / ramp spells")
    p.set_defaults(func=cmd_mana)

    p = sub.add_parser("odds", parents=[common], help="Draw odds (hypergeometric) by turn",
                       description="Chance to see at least N of some cards in the opening hand and each "
                                   "turn, on the play and the draw. Either --deck-size and --copies, or "
                                   "--deck FILE with --card NAME (repeatable, adds copies) or --lands.")
    p.add_argument("--deck-size", type=int, default=None)
    p.add_argument("--copies", type=int, default=None, help="Copies of the card(s) you want to find")
    p.add_argument("--deck", help="Decklist to count copies and deck size from")
    p.add_argument("--card", action="append", help="With --deck: card to find (repeat to add copies of several)")
    p.add_argument("--lands", action="store_true", help="With --deck: odds for lands")
    p.add_argument("--format", help="Deck format, for reading --deck")
    p.add_argument("--commander", action="append", help="With --deck: commander name (not counted in the deck)")
    p.add_argument("--at-least", type=int, default=1)
    p.add_argument("--turns", type=int, default=5, help="Last turn to show (default 5)")
    p.add_argument("--hand", type=int, default=7, help="Opening hand size (6 after a mulligan to 6, ...)")
    p.add_argument("--seen", type=int, help="Also give the odds within exactly this many cards seen")
    p.add_argument("--multiplayer", action="store_true",
                   help="First player draws on turn 1 (multiplayer Commander)")
    p.set_defaults(func=cmd_odds)

    p = sub.add_parser("sql", parents=[common], help="Read-only SQL")
    p.add_argument("query", nargs="+")
    p.add_argument("--limit", type=int, default=200)
    p.set_defaults(func=cmd_sql)

    p = sub.add_parser("info", parents=[common], help="Database build info")
    p.set_defaults(func=cmd_info)

    p = sub.add_parser("data", parents=[common], help="Card data in use; 'update' downloads the newest",
                       description="status (default) shows which card data is in use and when it was "
                                   "last checked. update downloads the latest release's data now "
                                   "(needs network).")
    p.add_argument("action", nargs="?", choices=["status", "update"], default="status")
    p.add_argument("--language", help="Dataset language code (en, de, ja, ...); 'update' remembers it")
    p.set_defaults(func=cmd_data, needs_db=False, manages_data=True)

    p = sub.add_parser("scryfall", parents=[common], help="[online] Scryfall search, incl. otag: function tags",
                       description="Full Scryfall syntax: otag:ramp id<=bg f:commander usd<1 ...")
    p.add_argument("query", nargs="+")
    p.add_argument("--order", choices=online.SCRYFALL_ORDERS, default="edhrec")
    p.add_argument("--unique", choices=["cards", "prints", "art"], default="cards")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--show-text", action="store_true", help="Print Oracle text under each result")
    p.set_defaults(func=cmd_scryfall)

    p = sub.add_parser("price", parents=[common], help="[online] Prices, image and buy links from Scryfall")
    p.add_argument("name", nargs="+")
    p.add_argument("--set", help="Price a specific set's printing")
    p.set_defaults(func=cmd_price)

    p = sub.add_parser("combos", parents=[common], help="[online] Commander Spellbook combos",
                       description="Combos using --card (repeatable), or with --deck, the combos a decklist "
                                   "has and the ones it is one card away from.")
    p.add_argument("--card", action="append", help="Combo must use this card")
    p.add_argument("--identity", help="Limit to a color identity, e.g. bg (with --card/--query)")
    p.add_argument("--query", help="Raw Spellbook search, e.g. 'result:\"Infinite mana\"'")
    p.add_argument("--deck", help="Decklist file ('-' for stdin) to check with find-my-combos")
    p.add_argument("--commander", action="append", help="Commander name (if not in the list)")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_combos)

    # EDHREC and 17Lands commands live in their own modules; they get mtg.py's helpers via ctx.
    ctx = argparse.Namespace(parse_deck=parse_deck, resolve_name=resolve_name, emit=emit, UsageError=UsageError)
    edhrec.register(sub, common, ctx)
    limited.register(sub, common, ctx)
    p = sub.add_parser("budget", parents=[common], help="[online] Cheaper cards with the same role",
                       description="Finds cheaper cards that do the same job, using Scryfall function "
                                   "tags and prices. The role is guessed from Oracle text; --tag overrides it.")
    p.add_argument("name", nargs="*", help="Card to replace")
    p.add_argument("--deck", help="Decklist file ('-' for stdin): swaps for its most expensive cards")
    p.add_argument("--commander", action="append", help="Commander name (if not in the list)")
    p.add_argument("--identity", help="Color identity limit, e.g. bg (default: the card's, or the deck's)")
    p.add_argument("--format", help="Only cards legal in this format (commander, modern, ...)")
    p.add_argument("--max-price", type=float, help="Price ceiling in USD (default: cheaper than the card)")
    p.add_argument("--tag", help="Scryfall function tag to match instead of the guessed role")
    p.add_argument("--same-type", action="store_true", help="Only swaps of the same card type")
    p.add_argument("--any-mv", action="store_true", help="Allow any mana value (default: up to the card's + 1)")
    p.add_argument("--over", type=float, help="With --deck: only cards above this USD price")
    p.add_argument("--top", type=int, default=5, help="With --deck: how many expensive cards to swap")
    p.add_argument("--limit", type=int, default=5, help="Swaps per card")
    p.add_argument("--show-text", action="store_true", help="Print Oracle text under each swap")
    p.set_defaults(func=cmd_budget)

    p = sub.add_parser("collection", parents=[common], help="Your card collection: import, check, compare",
                       description="status (default) | import FILE [--replace] | list [TEXT] | have NAME... | "
                                   "missing DECKFILE [--prices] | commanders | export | clear")
    p.add_argument("action", nargs="?", default="status",
                   choices=["status", "import", "list", "have", "missing", "commanders", "export", "clear"])
    p.add_argument("target", nargs="*", help="File, card names, or filter text, depending on the action")
    p.add_argument("--replace", action="store_true", help="import: replace the collection instead of adding")
    p.add_argument("--prices", action="store_true", help="missing: add today's prices (online)")
    p.add_argument("--commander", action="append", help="missing: commander name (if not in the list)")
    p.add_argument("--format", help="commanders: format to check legality in (default commander)")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_collection)

    # Rules commands read data/rules.txt and do not need the card database.
    p = sub.add_parser("rules", parents=[common], help="Comprehensive Rules by number or keyword",
                       description="With a number (903.4, 702.19b, 903, 9) prints that rule and the rules "
                                   "under it. With words, lists rules containing all of them, plus any "
                                   "matching glossary term. With nothing, prints the table of contents.")
    p.add_argument("query", nargs="*")
    p.add_argument("--limit", type=int, default=15, help="Max keyword search results")
    p.set_defaults(func=cmd_rules, needs_db=False)

    p = sub.add_parser("glossary", parents=[common], help="Comprehensive Rules glossary term")
    p.add_argument("term", nargs="+")
    p.set_defaults(func=cmd_glossary, needs_db=False)

    # Full game simulation (simulate, forge) lives in its own module.
    forge.register(sub, common, sys.modules[__name__])

    # Rules interaction walkthroughs live in their own module.
    interactions.register(sub, common, sys.modules[__name__])
    # So does the solo-play simulator.
    goldfish.register(sub, common, sys.modules[__name__])
    # And the report that runs both simulators.
    weaknesses.register(sub, common, sys.modules[__name__])
    return ap


def main(argv: list[str] | None = None) -> int:
    # Windows pipes default to a legacy code page that lacks characters card text uses
    # (like the minus sign in loyalty abilities), and printing them would crash.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    conn = None
    try:
        if not getattr(args, "manages_data", False):
            auto_update(args)
        if args.command in DB_OPTIONAL_COMMANDS:
            # Online commands work without the database; combos --deck uses it to fix names if present.
            try:
                conn = connect(args.db)
            except UsageError:
                conn = None
        elif getattr(args, "needs_db", True):
            # Rules commands set needs_db=False: they read data/rules.txt only.
            conn = connect(args.db)
        args.func(conn, args)
    except online.OnlineError as e:
        print(f"online lookup failed: {e}", file=sys.stderr)
        return 3
    except coll.CollectionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except sqlite3.Error as e:
        print(f"sqlite error: {e}", file=sys.stderr)
        return 2
    finally:
        if conn is not None:
            conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
