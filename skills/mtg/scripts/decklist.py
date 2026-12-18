"""Read and write Magic decklists in the common text formats.

Standard library only, no database access, so any script can import it:

    import decklist
    deck = decklist.load("my-deck.txt")          # a path, '-' for stdin, or a URL
    deck = decklist.parse(text)                  # Arena, MTGO, Moxfield, Archidekt, CSV, .dek
    deck.counts("main")                          # Counter of name -> quantity
    unknown = decklist.resolve(deck, resolver)   # fix names with a callable (mtg.resolve_name)
    print(decklist.export(deck, "arena"))        # arena, mtgo, moxfield, archidekt, text, json

A Deck has five sections, in this order: commander, companion, main, side,
maybe. Each holds a list of Entry objects (name, quantity, optional set code,
collector number, foil/etched finish and tags such as Archidekt categories).

Formats read (detected automatically):

* Arena: ``Commander`` / ``Companion`` / ``Deck`` / ``Sideboard`` headers,
  ``4 Lightning Bolt (STA) 42`` lines, an optional ``About`` / ``Name ...`` block.
* MTGO .txt: plain ``4 Lightning Bolt`` lines; a blank line starts the
  sideboard (when ``blank_line_sideboard`` is on); ``SB: 2 Duress`` lines.
* Moxfield text: ``1 Sol Ring (C21) 263 *F*`` and a ``SIDEBOARD:`` header.
* Archidekt text: ``1x Sol Ring (c21) 263 [Ramp]``; the ``Commander``,
  ``Sideboard`` and ``Maybeboard`` categories (and ``{noDeck}``) pick the section.
* CSV exports with a quantity column (Count, Quantity, Qty) and a Name column.
* MTGO .dek XML (``<Cards Quantity="4" Sideboard="false" Name="..."/>``).

``fetch_url`` pulls a public deck from a Moxfield or Archidekt link through
``online.py`` (cached and rate limited). It is the only part that needs network.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

SECTIONS = ("commander", "companion", "main", "side", "maybe")

# Header words (lowercase, trailing ':' removed) that switch the current section.
HEADERS = {
    "commander": "commander", "commanders": "commander",
    "companion": "companion", "companions": "companion",
    "deck": "main", "main": "main", "maindeck": "main", "mainboard": "main", "main deck": "main",
    "sideboard": "side", "side": "side", "sb": "side",
    "maybeboard": "maybe", "maybe": "maybe", "considering": "maybe",
}

EXPORT_FORMATS = ("arena", "mtgo", "moxfield", "archidekt", "text", "json")

# One card line: quantity (optional, "4", "4x", "4 x"), name, then optional
# "(SET) NUMBER", finish marker (*F*, *E*, or any *X*) and Archidekt extras.
CARD_LINE = re.compile(
    r"""^(?:(?P<qty>\d+)\s*[xX]?\s+)?          # 4 / 4x / 4 x
        (?P<name>.+?)                          # card name (lazy)
        (?:\s+\((?P<set>[A-Za-z0-9]{2,8})\)    # (SET)
           (?:\s+(?P<num>[^\s\[\]*^]+))?)?     # collector number: 263, XLN-117, 12★
        (?:\s+\*(?P<finish>[A-Za-z]+)\*)?      # *F* foil, *E* etched
        $""",
    re.VERBOSE,
)
ARCHIDEKT_CATEGORIES = re.compile(r"\s*\[([^\]]*)\]\s*$")
ARCHIDEKT_LABEL = re.compile(r"\s*\^[^^]*\^\s*")
FINISHES = {"F": "foil", "FOIL": "foil", "E": "etched", "ETCHED": "etched"}


class DeckError(Exception):
    """A decklist could not be read. The message is meant for the user."""


@dataclass
class Entry:
    name: str
    qty: int = 1
    set_code: Optional[str] = None
    number: Optional[str] = None
    finish: Optional[str] = None  # None (nonfoil), "foil" or "etched"
    tags: List[str] = field(default_factory=list)


@dataclass
class Deck:
    name: Optional[str] = None
    format: Optional[str] = None
    source: Optional[str] = None  # file path or URL it came from
    sections: Dict[str, List[Entry]] = field(default_factory=lambda: {s: [] for s in SECTIONS})

    # ---- convenience views used by mtg.py and other skill scripts

    def entries(self, *sections: str) -> List[Entry]:
        """Entries of the given sections (all sections when none are given)."""
        out: List[Entry] = []
        for s in sections or SECTIONS:
            out.extend(self.sections[s])
        return out

    def counts(self, *sections: str) -> Counter:
        """Card name -> total quantity over the given sections."""
        c: Counter = Counter()
        for e in self.entries(*sections):
            c[e.name] += e.qty
        return c

    def total(self, *sections: str) -> int:
        return sum(e.qty for e in self.entries(*sections))

    def add(self, section: str, entry: Entry) -> None:
        if section not in self.sections:
            raise ValueError(f"unknown section {section!r}")
        self.sections[section].append(entry)

    def move(self, name: str, to: str) -> None:
        """Move every copy of a card (by exact name) into another section."""
        moved = []
        for s in SECTIONS:
            keep = []
            for e in self.sections[s]:
                (moved if e.name == name else keep).append(e)
            self.sections[s] = keep
        if not moved:
            moved = [Entry(name, 1)]
        self.sections[to].extend(moved)

    def merged(self) -> "Deck":
        """A copy with duplicate lines (same name, printing, finish) combined per section."""
        out = Deck(self.name, self.format, self.source)
        for s in SECTIONS:
            index: Dict[Tuple, Entry] = {}
            for e in self.sections[s]:
                key = (e.name, e.set_code, e.number, e.finish)
                if key in index:
                    index[key].qty += e.qty
                    index[key].tags = sorted(set(index[key].tags) | set(e.tags))
                else:
                    index[key] = Entry(e.name, e.qty, e.set_code, e.number, e.finish, list(e.tags))
            out.sections[s] = list(index.values())
        return out

    def to_dict(self) -> dict:
        return {
            "name": self.name, "format": self.format, "source": self.source,
            "counts": {s: self.total(s) for s in SECTIONS},
            "sections": {s: [asdict(e) for e in self.sections[s]] for s in SECTIONS},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Deck":
        deck = cls(data.get("name"), data.get("format"), data.get("source"))
        for s in SECTIONS:
            for e in (data.get("sections") or {}).get(s) or []:
                deck.add(s, Entry(**e))
        return deck


# --------------------------------------------------------------------- reading

def load(source: str, *, blank_line_sideboard: bool = True) -> Deck:
    """Read a deck from a file path, '-' (stdin), or a Moxfield/Archidekt URL."""
    if is_url(source):
        return fetch_url(source)
    if source == "-":
        text = sys.stdin.read()
    else:
        try:
            text = Path(source).read_text(encoding="utf-8-sig")
        except OSError as e:
            raise DeckError(f"Cannot read decklist {source}: {e.strerror or e}")
    deck = parse(text, blank_line_sideboard=blank_line_sideboard)
    deck.source = source
    return deck


def parse(text: str, *, blank_line_sideboard: bool = True) -> Deck:
    """Parse a decklist in any supported format (detected from the text)."""
    text = text.lstrip("\ufeff")
    stripped = text.lstrip()
    if stripped.startswith("<?xml") or stripped.startswith("<Deck"):
        return parse_dek(text)
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    if _looks_like_csv_header(first):
        return parse_csv(text)
    if stripped.startswith("{"):
        try:
            return Deck.from_dict(json.loads(text))
        except (ValueError, TypeError) as e:
            raise DeckError(f"JSON decklist is not in this skill's format: {e}")
    return parse_text(text, blank_line_sideboard=blank_line_sideboard)


def parse_text(text: str, *, blank_line_sideboard: bool = True) -> Deck:
    """Arena, MTGO, Moxfield, Archidekt and plain text lists."""
    deck = Deck()
    current = "main"
    side_pending = False  # MTGO: a blank line after main-deck cards starts the sideboard
    in_about = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if blank_line_sideboard and current == "main" and deck.sections["main"]:
                side_pending = True
            in_about = False
            continue
        if line.startswith("//") or line.startswith("#"):
            # Comment line; some exports write section names as "// Sideboard".
            word = line.lstrip("/#").strip().lower().rstrip(":")
            if word in HEADERS:
                current, side_pending = HEADERS[word], False
            continue
        low = line.lower().rstrip(":").strip()
        if low == "about":
            in_about = True
            continue
        if in_about:
            if low.startswith("name "):
                deck.name = line[5:].strip()
            continue
        if low in HEADERS:
            current, side_pending = HEADERS[low], False
            continue

        section = "side" if side_pending else current
        if low.startswith("sb:"):
            section, line = "side", line[3:].strip()

        # Archidekt: "^Have,#37d67a^" labels and a trailing "[Cat1,Cat2{noDeck}]".
        line = ARCHIDEKT_LABEL.sub(" ", line).strip()
        tags: List[str] = []
        m = ARCHIDEKT_CATEGORIES.search(line)
        if m:
            line = line[:m.start()].strip()
            section, tags = _archidekt_section(m.group(1), section)

        m = CARD_LINE.match(line)
        if not m:
            continue
        name = m.group("name").strip()
        if not name or name.lower() in HEADERS:
            continue
        finish = FINISHES.get((m.group("finish") or "").upper())
        deck.add(section, Entry(
            name=name,
            qty=int(m.group("qty") or 1),
            set_code=(m.group("set") or "").upper() or None,
            number=m.group("num"),
            finish=finish,
            tags=tags,
        ))
    return deck


def _archidekt_section(raw: str, default: str) -> Tuple[str, List[str]]:
    """Map Archidekt categories like 'Commander{top}' or 'Maybeboard{noDeck}{noPrice}'."""
    section = default
    tags = []
    no_deck = False
    for part in raw.split(","):
        flags = re.findall(r"\{(\w+)\}", part)
        word = re.sub(r"\{\w+\}", "", part).strip()
        if "noDeck" in flags:
            no_deck = True
        key = word.lower()
        if key in ("commander", "commanders"):
            section = "commander"
        elif key in ("sideboard",):
            section = "side"
        elif key in ("maybeboard", "maybe", "considering"):
            section = "maybe"
        elif key in ("companion",):
            section = "companion"
        elif word:
            tags.append(word)
    if no_deck and section in ("main",):
        section = "maybe"
    return section, tags


def _looks_like_csv_header(line: str) -> bool:
    if "," not in line:
        return False
    cols = {c.strip().strip('"').lower() for c in line.split(",")}
    return "name" in cols and bool(cols & {"count", "quantity", "qty"})


def parse_csv(text: str) -> Deck:
    """CSV exports (Moxfield, Archidekt, Deckbox, ...). Needs Count/Quantity and Name columns."""
    deck = Deck()
    reader = csv.DictReader(io.StringIO(text))
    fields = {f.strip().lower(): f for f in reader.fieldnames or []}

    def col(row, *names):
        for n in names:
            if n in fields and row.get(fields[n]) not in (None, ""):
                return row[fields[n]].strip()
        return None

    for row in reader:
        name = col(row, "name", "card name")
        if not name:
            continue
        qty = col(row, "count", "quantity", "qty") or "1"
        board = (col(row, "board", "section", "category", "categories") or "main").lower()
        section = "main"
        for word, sec in HEADERS.items():
            if board.startswith(word):
                section = sec
                break
        foil = (col(row, "foil", "finish", "printing") or "").lower()
        deck.add(section, Entry(
            name=name,
            qty=int(qty) if qty.isdigit() else 1,
            set_code=(col(row, "edition", "set", "set code") or "").upper() or None,
            number=col(row, "collector number", "card number", "number"),
            finish="etched" if "etched" in foil else ("foil" if foil in ("foil", "true", "yes", "1") else None),
        ))
    return deck


def parse_dek(text: str) -> Deck:
    """MTGO .dek XML files."""
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        raise DeckError(f"Not a valid MTGO .dek file: {e}")
    deck = Deck()
    for card in root.iter("Cards"):
        name = card.get("Name")
        if not name:
            continue
        section = "side" if (card.get("Sideboard") or "").lower() == "true" else "main"
        qty = card.get("Quantity") or "1"
        deck.add(section, Entry(name=name, qty=int(qty) if qty.isdigit() else 1))
    return deck


# --------------------------------------------------------------------- resolve

def resolve(deck: Deck, resolver: Callable[[str], str]) -> List[str]:
    """Replace each entry's name with ``resolver(name)`` (canonical card name).

    The resolver raises an exception for unknown names; those entries keep their
    typed name and the error messages are returned. Pass mtg.resolve_name bound
    to a connection, e.g. ``lambda n: mtg.resolve_name(conn, n)``.
    """
    cache: Dict[str, Optional[str]] = {}
    problems: List[str] = []
    for e in deck.entries():
        if e.name not in cache:
            try:
                cache[e.name] = resolver(e.name)
            except Exception as err:  # resolver decides what "unknown" means
                cache[e.name] = None
                problems.append(str(err))
        if cache[e.name]:
            e.name = cache[e.name]
    return problems


# --------------------------------------------------------------------- writing

def export(deck: Deck, fmt: str, *, display_names: Optional[Dict[str, str]] = None,
           printings: bool = True) -> str:
    """Write a deck as text for another app.

    fmt: arena, mtgo, moxfield, archidekt, text (plain "4 Name" with headers) or json.
    display_names maps a card name to the name the target app expects (e.g. a
    double-faced card's front face for Arena and MTGO). printings=False drops
    set codes and collector numbers.
    """
    fmt = fmt.lower()
    if fmt not in EXPORT_FORMATS:
        raise DeckError(f"Unknown export format {fmt!r}; use one of: {', '.join(EXPORT_FORMATS)}")
    if fmt == "json":
        return json.dumps(deck.to_dict(), indent=2, ensure_ascii=False)
    names = display_names or {}
    deck = deck.merged()

    def line(e: Entry, *, x: bool = False, with_printing: bool = printings, lower_set: bool = False,
             finish_marker: bool = False) -> str:
        out = f"{e.qty}{'x' if x else ''} {names.get(e.name, e.name)}"
        if with_printing and e.set_code:
            out += f" ({e.set_code.lower() if lower_set else e.set_code})"
            if e.number:
                out += f" {e.number}"
        if finish_marker and e.finish:
            out += " *E*" if e.finish == "etched" else " *F*"
        return out

    s = deck.sections
    blocks: List[List[str]] = []
    if fmt in ("arena", "text"):
        titles = {"commander": "Commander", "companion": "Companion", "main": "Deck",
                  "side": "Sideboard", "maybe": "Maybeboard"}
        keep = SECTIONS if fmt == "text" else ("commander", "companion", "main", "side")
        if fmt == "arena" and deck.name:
            blocks.append(["About", f"Name {deck.name}"])
        for sec in keep:
            if s[sec]:
                blocks.append([titles[sec]] + [line(e) for e in s[sec]])
    elif fmt == "mtgo":
        # MTGO: main deck, blank line, sideboard. Commanders and companions go in the sideboard.
        blocks.append([line(e, with_printing=False) for e in s["main"]])
        side = s["commander"] + s["companion"] + s["side"]
        if side:
            blocks.append([line(e, with_printing=False) for e in side])
    elif fmt == "moxfield":
        # Moxfield's text import: commanders first (pick them in the import dialog),
        # then the deck, then a SIDEBOARD: block. Companions go in the sideboard.
        blocks.append([line(e, finish_marker=True) for e in s["commander"] + s["main"]])
        side = s["companion"] + s["side"]
        if side:
            blocks.append(["SIDEBOARD:"] + [line(e, finish_marker=True) for e in side])
        if s["maybe"]:
            blocks.append(["MAYBEBOARD:"] + [line(e, finish_marker=True) for e in s["maybe"]])
    elif fmt == "archidekt":
        cats = {"commander": "Commander{top}", "companion": "Sideboard", "side": "Sideboard",
                "maybe": "Maybeboard{noDeck}{noPrice}"}
        rows = []
        for sec in SECTIONS:
            for e in s[sec]:
                tag = cats.get(sec) or ",".join(e.tags)
                text = line(e, x=True, lower_set=True, finish_marker=True)
                rows.append(text + (f" [{tag}]" if tag else ""))
        blocks.append(rows)
    return "\n\n".join("\n".join(b) for b in blocks if b) + "\n"


# ------------------------------------------------------------------ deck links

MOXFIELD_URL = re.compile(r"^https?://(?:www\.)?moxfield\.com/decks/([A-Za-z0-9_-]+)")
ARCHIDEKT_URL = re.compile(r"^https?://(?:www\.)?archidekt\.com/(?:api/)?decks/(\d+)")
MOXFIELD_API = "https://api2.moxfield.com/v3/decks/all/{id}"
ARCHIDEKT_API = "https://archidekt.com/api/decks/{id}/"


def is_url(source: str) -> bool:
    return bool(re.match(r"^https?://", source or ""))


def fetch_url(url: str) -> Deck:
    """Download a public Moxfield or Archidekt deck (needs network; uses online.py's cache)."""
    import online  # sibling module; imported here so offline users never load it

    m = MOXFIELD_URL.match(url)
    if m:
        data = online.request_json(MOXFIELD_API.format(id=m.group(1)), not_found_ok=True)
        if data is None:
            raise online.OnlineError(f"Moxfield has no public deck at {url} (is it private?)")
        deck = from_moxfield(data)
    else:
        m = ARCHIDEKT_URL.match(url)
        if not m:
            raise DeckError("Only Moxfield (moxfield.com/decks/...) and Archidekt "
                            "(archidekt.com/decks/...) links can be imported. "
                            "For other sites, paste the exported text list instead.")
        data = online.request_json(ARCHIDEKT_API.format(id=m.group(1)), not_found_ok=True)
        if data is None:
            raise online.OnlineError(f"Archidekt has no public deck at {url} (is it private?)")
        deck = from_archidekt(data)
    deck.source = url
    return deck


# Moxfield board names -> our sections.
MOXFIELD_BOARDS = {"commanders": "commander", "companions": "companion", "mainboard": "main",
                   "sideboard": "side", "maybeboard": "maybe"}


def from_moxfield(data: dict) -> Deck:
    """Moxfield deck JSON (v3 'boards' shape, or the older v2 top-level boards)."""
    deck = Deck(name=data.get("name"), format=(data.get("format") or None))
    boards = data.get("boards") or {}
    for board, section in MOXFIELD_BOARDS.items():
        raw = boards.get(board)
        cards = (raw or {}).get("cards") if isinstance(raw, dict) and "cards" in raw else (raw or data.get(board) or {})
        for item in (cards or {}).values():
            card = item.get("card") or {}
            name = card.get("name")
            if not name:
                continue
            finish = item.get("finish") or ("foil" if item.get("isFoil") else None)
            deck.add(section, Entry(
                name=name,
                qty=int(item.get("quantity") or 1),
                set_code=(card.get("set") or "").upper() or None,
                number=card.get("cn"),
                finish={"foil": "foil", "etched": "etched"}.get(str(finish).lower()),
            ))
    return deck


ARCHIDEKT_FORMATS = {1: "standard", 2: "modern", 3: "commander", 4: "legacy", 5: "vintage",
                     6: "pauper", 8: "frontier", 9: "future", 10: "penny", 11: "1v1",
                     12: "duel", 13: "brawl", 14: "oathbreaker", 15: "pioneer", 16: "historic",
                     17: "paupercommander", 18: "alchemy", 19: "explorer", 20: "historicbrawl",
                     21: "gladiator", 22: "premodern", 23: "predh", 24: "timeless"}


def from_archidekt(data: dict) -> Deck:
    """Archidekt deck JSON from archidekt.com/api/decks/<id>/."""
    deck = Deck(name=data.get("name"), format=ARCHIDEKT_FORMATS.get(data.get("deckFormat")))
    outside = {c.get("name") for c in data.get("categories") or [] if c.get("includedInDeck") is False}
    for item in data.get("cards") or []:
        card = item.get("card") or {}
        name = (card.get("oracleCard") or {}).get("name") or card.get("name")
        if not name:
            continue
        cats = [c for c in item.get("categories") or [] if c]
        lowered = {c.lower() for c in cats}
        if "commander" in lowered:
            section = "commander"
        elif "companion" in lowered:
            section = "companion"
        elif "sideboard" in lowered:
            section = "side"
        elif "maybeboard" in lowered or (cats and cats[0] in outside):
            section = "maybe"
        else:
            section = "main"
        modifier = str(item.get("modifier") or "").lower()
        deck.add(section, Entry(
            name=name,
            qty=int(item.get("quantity") or 1),
            set_code=((card.get("edition") or {}).get("editioncode") or "").upper() or None,
            number=card.get("collectorNumber"),
            finish=modifier if modifier in ("foil", "etched") else None,
            tags=[c for c in cats if c.lower() not in ("commander", "sideboard", "maybeboard", "companion")],
        ))
    return deck


def iter_names(deck: Deck, sections: Iterable[str] = SECTIONS) -> List[str]:
    """Distinct card names in the given sections, in list order."""
    seen: Dict[str, None] = {}
    for e in deck.entries(*sections):
        seen.setdefault(e.name, None)
    return list(seen)
