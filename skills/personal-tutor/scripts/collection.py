"""The user's card collection: import from CSV exports or plain lists, store, compare.

Standard library only. mtg.py exposes this as the `collection` command and the
`search --owned` filter.

Where the collection lives
--------------------------
The skill folder may be read-only (claude.ai), and a collection is personal
data, so it is never written inside the skill. It is stored as JSON at:

1. $MTG_COLLECTION, when set (a file path), else
2. ~/.mtg-skill/collection.json

Supported inputs
----------------
* CSV exports from ManaBox, Deckbox, Moxfield, Archidekt, Dragon Shield,
  TCGplayer and most other tools. Columns are found by header name (see
  COLUMN_ALIASES), so no per-tool format flag is needed. Only a name column
  is required; quantity defaults to 1.
* Plain text lists, one card per line: `4 Lightning Bolt`, `4x Lightning Bolt`,
  `1 Sol Ring (C21) 263`, or just `Sol Ring`.

The stored file keeps one entry per card name (all printings added together):

    {"version": 1, "updated": "...", "sources": [...],
     "cards": {"Sol Ring": {"qty": 3, "foil": 1, "sets": ["C21", "LEA"]}},
     "unresolved": {"Some Typo": 1}}
"""

from __future__ import annotations

import csv
import datetime
import io
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset import ALLOW_WRITE  # noqa: E402

VERSION = 1

# Header names (lowercased, spaces/underscores removed) for each field, best
# match first. Deckbox has both "Edition" (a set *name*) and "Edition Code";
# listing the code first makes us prefer it.
COLUMN_ALIASES = {
    "name": ["name", "cardname", "card", "cardtitle", "productname"],
    "qty": ["quantity", "count", "qty", "amount", "havecount", "totalquantity"],
    "set": ["setcode", "editioncode", "set", "edition", "expansioncode", "setname", "editionname"],
    "number": ["collectornumber", "cardnumber", "number", "collectorsnumber", "cn"],
    "foil": ["foil", "finish", "printing", "isfoil"],
}

# Values of the foil/finish column that mean "foil" (ManaBox: foil/etched,
# Deckbox: foil, Archidekt: Foil/Etched, others: yes/true/1).
FOIL_VALUES = {"foil", "etched", "yes", "true", "1", "y", "f"}

# A plain list line: optional count (with optional x), name, optional "(SET) number".
LIST_LINE = re.compile(r"^\s*(?:(\d+)\s*x?\s+)?(.+?)\s*(?:\(([A-Za-z0-9]+)\)\s*([\w-]*))?\s*(?:\*[A-Z]\*)?\s*$")
SECTION_WORDS = {"deck", "main", "maindeck", "mainboard", "sideboard", "side", "sb",
                 "commander", "commanders", "collection", "maybeboard"}


class CollectionError(Exception):
    """Raised for unreadable input. The message is meant for the user."""


# ------------------------------------------------------------------ storage

def path() -> Path:
    explicit = os.environ.get("MTG_COLLECTION")
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".mtg-skill" / "collection.json"


def empty() -> dict:
    return {"version": VERSION, "updated": None, "sources": [], "cards": {}, "unresolved": {}}


def load() -> dict:
    """The stored collection, or an empty one if nothing was imported yet."""
    p = path()
    if not p.exists():
        return empty()
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise CollectionError(f"Could not read the collection at {p}: {e}")
    base = empty()
    base.update(data)
    return base


def save(data: dict) -> Path:
    p = path()
    data["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp = p.with_suffix(".partial")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, p)  # never leave a half-written file behind
    except OSError as e:
        raise _write_error(p, e)
    return p


def _write_error(p: Path, err: OSError) -> CollectionError:
    return CollectionError(
        f"Could not save the collection at {p} ({err}). Nothing was changed. {ALLOW_WRITE}, or "
        "set MTG_COLLECTION to a file it can write to (and use the same value every time)."
    )


def clear() -> bool:
    p = path()
    if p.exists():
        try:
            p.unlink()
        except OSError as e:
            raise _write_error(p, e)
        return True
    return False


# ------------------------------------------------------------------ parsing

def _norm_header(h: str) -> str:
    return re.sub(r"[\s_\-]", "", (h or "").strip().lower())


def _find_columns(headers: list) -> dict:
    """Map our field names to column indexes, using COLUMN_ALIASES."""
    normed = [_norm_header(h) for h in headers]
    found = {}
    for field, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normed:
                found[field] = normed.index(alias)
                break
    return found


def _looks_like_csv(text: str) -> bool:
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if "," not in first and "\t" not in first and ";" not in first:
        return False
    try:
        headers = next(csv.reader([first], dialect=_sniff(first)))
    except (csv.Error, StopIteration):
        return False
    return "name" in _find_columns(headers)


def _sniff(sample: str):
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        return csv.excel


def _int(raw, default=1) -> int:
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def parse_csv(text: str) -> list:
    """Rows from a CSV export: [{"name", "qty", "foil", "set", "number"}]."""
    lines = text.lstrip("\ufeff")
    # Some exports (Deckbox, older TCGplayer) start with a title line; skip to the header.
    all_lines = lines.splitlines()
    start = 0
    for i, ln in enumerate(all_lines[:5]):
        if _looks_like_csv(ln):
            start = i
            break
    body = "\n".join(all_lines[start:])
    reader = csv.reader(io.StringIO(body), dialect=_sniff(all_lines[start] if all_lines else ""))
    try:
        headers = next(reader)
    except StopIteration:
        return []
    cols = _find_columns(headers)
    if "name" not in cols:
        raise CollectionError("The CSV has no card name column (expected a header like 'Name' or 'Card Name').")

    def cell(row, field):
        i = cols.get(field)
        return row[i].strip() if i is not None and i < len(row) else ""

    rows = []
    for row in reader:
        name = cell(row, "name")
        if not name:
            continue
        qty = _int(cell(row, "qty")) if "qty" in cols else 1
        if qty <= 0:
            continue
        rows.append({
            "name": name,
            "qty": qty,
            "foil": cell(row, "foil").lower() in FOIL_VALUES,
            "set": cell(row, "set").upper() or None,
            "number": cell(row, "number") or None,
        })
    return rows


def parse_list(text: str) -> list:
    """Rows from a plain list (`4 Lightning Bolt`, `1 Sol Ring (C21) 263`)."""
    rows = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("//") or line.lower().rstrip(":") in SECTION_WORDS:
            continue
        foil = "*F*" in line
        m = LIST_LINE.match(line)
        if not m:
            continue
        rows.append({
            "name": m.group(2).strip(),
            "qty": int(m.group(1) or 1),
            "foil": foil,
            "set": (m.group(3) or "").upper() or None,
            "number": m.group(4) or None,
        })
    return rows


def parse(text: str) -> list:
    """Rows from either a CSV export or a plain list, detected automatically."""
    if _looks_like_csv(text) or any(_looks_like_csv(ln) for ln in text.splitlines()[:5]):
        return parse_csv(text)
    return parse_list(text)


# ---------------------------------------------------------------- combining

def merge(data: dict, rows: list, resolve, source: str) -> dict:
    """Add parsed rows to the collection.

    ``resolve(name)`` returns the canonical card name, or None when the card
    is unknown (unknown names are kept under "unresolved" so nothing is lost).
    Returns a summary of what was added.
    """
    cards = data.setdefault("cards", {})
    unresolved = data.setdefault("unresolved", {})
    added, unknown = 0, Counter()
    cache = {}
    for r in rows:
        raw = r["name"]
        if raw not in cache:
            cache[raw] = resolve(raw)
        name = cache[raw]
        if name is None:
            unknown[raw] += r["qty"]
            unresolved[raw] = unresolved.get(raw, 0) + r["qty"]
            continue
        entry = cards.setdefault(name, {"qty": 0, "foil": 0, "sets": []})
        entry["qty"] += r["qty"]
        if r.get("foil"):
            entry["foil"] += r["qty"]
        if r.get("set") and r["set"] not in entry["sets"]:
            entry["sets"].append(r["set"])
        added += r["qty"]
    if source and source not in data.setdefault("sources", []):
        data["sources"].append(source)
    return {"cards_added": added, "unique_added": len({cache[r["name"]] for r in rows} - {None}),
            "unknown": dict(unknown)}


def owned_counts(data: dict) -> dict:
    """card name -> copies owned."""
    return {n: e.get("qty", 0) for n, e in data.get("cards", {}).items()}


def missing(wanted: dict, owned: dict, ignore=()) -> dict:
    """Cards in ``wanted`` (name -> qty) that ``owned`` doesn't cover.

    Returns name -> {"need", "own", "short"}. Names in ``ignore`` (basic lands)
    are skipped: everyone has those.
    """
    out = {}
    for name, need in wanted.items():
        if name in ignore:
            continue
        own = owned.get(name, 0)
        if own < need:
            out[name] = {"need": need, "own": own, "short": need - own}
    return out


def summary(data: dict) -> dict:
    cards = data.get("cards", {})
    return {
        "path": str(path()),
        "updated": data.get("updated"),
        "sources": data.get("sources", []),
        "unique_cards": len(cards),
        "total_cards": sum(e.get("qty", 0) for e in cards.values()),
        "foil_cards": sum(e.get("foil", 0) for e in cards.values()),
        "unresolved": data.get("unresolved", {}),
    }
