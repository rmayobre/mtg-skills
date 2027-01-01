#!/usr/bin/env python3
"""Download MTGJSON AllPrintings and build a trimmed SQLite database for the skill.

Only the Python standard library is used, so this runs on a bare GitHub runner
and on a developer machine without installing anything.

The trim works by language:
  * Oracle card data (rules text, types, legalities, rulings) is always English,
    because that is the only language MTGJSON publishes Oracle text in.
  * A printing is kept when its `language` is one of the selected languages.
  * Translated names/text (MTGJSON `foreignData`) are kept only for selected
    non-English languages.

So `--languages en` (the default) keeps English printings and drops every
translation. Adding a language later is `--languages en,de`.

Claude skills have a 30 MB limit on their uncompressed contents, so the release
ships the database xz-compressed (`--xz`). The skill's query script unpacks it
to a temp folder on first use.

Usage:
  python3 build/build_db.py --out dist/mtg.sqlite --xz skills/personal-tutor/data/mtg.sqlite.xz
  python3 build/build_db.py --input AllPrintings.json.xz --languages en,ja --out ...
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import lzma
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
from pathlib import Path

ALL_PRINTINGS_URL = "https://mtgjson.com/api/v5/AllPrintings.json.xz"
SCHEMA_VERSION = 2

# Short codes (Scryfall style) -> MTGJSON language names.
LANGUAGES = {
    "en": "English",
    "de": "German",
    "fr": "French",
    "it": "Italian",
    "es": "Spanish",
    "pt": "Portuguese (Brazil)",
    "ja": "Japanese",
    "ko": "Korean",
    "ru": "Russian",
    "zhs": "Chinese Simplified",
    "zht": "Chinese Traditional",
    "he": "Hebrew",
    "la": "Latin",
    "grc": "Ancient Greek",
    "ar": "Arabic",
    "sa": "Sanskrit",
    "ph": "Phyrexian",
    "qya": "Quenya",
}

# Legality status is stored as a small integer; the `legalities` view decodes it.
STATUS_CODES = {"Legal": 1, "Restricted": 2, "Banned": 3}

# Base tables use integer card ids to keep the file small. Views with the
# readable column names (legalities, rulings, printings, foreign_names) sit on
# top for queries; they take no space.
SCHEMA = """
CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE sets (
    code            TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    type            TEXT,
    release_date    TEXT,
    block           TEXT,
    parent_code     TEXT,
    base_set_size   INTEGER,
    total_set_size  INTEGER,
    is_online_only  INTEGER NOT NULL DEFAULT 0
);

-- One row per unique Oracle card name.
CREATE TABLE card_names (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE
);

-- One row per card face of each unique Oracle card.
CREATE TABLE cards (
    id               INTEGER PRIMARY KEY,
    card_id          INTEGER NOT NULL REFERENCES card_names (id),
    name             TEXT NOT NULL,   -- full name, e.g. 'Fire // Ice'
    face_name        TEXT,            -- face name for multi-face cards, else NULL
    side             TEXT,            -- 'a', 'b', ... for multi-face cards
    layout           TEXT,
    mana_cost        TEXT,
    mana_value       REAL,
    colors           TEXT,            -- e.g. 'UR' (WUBRG order), '' for colorless
    color_identity   TEXT,
    color_indicator  TEXT,
    type_line        TEXT,
    supertypes       TEXT,            -- space separated
    types            TEXT,
    subtypes         TEXT,
    text             TEXT,
    power            TEXT,
    toughness        TEXT,
    loyalty          TEXT,
    defense          TEXT,
    hand             TEXT,
    life             TEXT,
    keywords         TEXT,            -- comma separated
    is_reserved      INTEGER NOT NULL DEFAULT 0,
    is_funny         INTEGER NOT NULL DEFAULT 0,
    can_be_commander INTEGER NOT NULL DEFAULT 0,
    can_be_brawl_commander INTEGER NOT NULL DEFAULT 0,
    edhrec_rank      INTEGER,
    first_printing   TEXT,
    oracle_id        TEXT,
    UNIQUE (name, face_name)
);

CREATE TABLE formats (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE
);

CREATE TABLE card_legality (
    card_id    INTEGER NOT NULL,
    format_id  INTEGER NOT NULL,
    status     INTEGER NOT NULL,      -- 1 Legal, 2 Restricted, 3 Banned
    PRIMARY KEY (card_id, format_id)
) WITHOUT ROWID;

CREATE TABLE card_ruling (
    card_id  INTEGER NOT NULL,
    date     TEXT,
    text     TEXT NOT NULL
);

-- One row per printing in a kept language. Multi-face cards get one row, for the front face.
CREATE TABLE printing (
    id             INTEGER PRIMARY KEY,
    card_id        INTEGER NOT NULL,
    set_code       TEXT NOT NULL,
    number         TEXT,
    rarity         TEXT,
    artist         TEXT,
    flavor_text    TEXT,
    language       TEXT NOT NULL,
    finishes       TEXT,            -- comma separated: nonfoil,foil,etched
    availability   TEXT,            -- comma separated: paper,mtgo,arena
    border_color   TEXT,
    frame_version  TEXT,
    is_promo       INTEGER NOT NULL DEFAULT 0,
    is_online_only INTEGER NOT NULL DEFAULT 0,
    scryfall_id    TEXT,
    multiverse_id  TEXT
);

-- Translations for selected non-English languages (empty for an English-only build).
CREATE TABLE card_foreign (
    card_id      INTEGER NOT NULL,
    face_name    TEXT,
    language     TEXT NOT NULL,
    foreign_name TEXT,
    text         TEXT,
    type_line    TEXT,
    UNIQUE (card_id, face_name, language)
);

CREATE VIEW legalities AS
    SELECT n.name, f.name AS format,
           CASE l.status WHEN 1 THEN 'Legal' WHEN 2 THEN 'Restricted' ELSE 'Banned' END AS status
    FROM card_legality l
    JOIN card_names n ON n.id = l.card_id
    JOIN formats f ON f.id = l.format_id;

CREATE VIEW rulings AS
    SELECT n.name, r.date, r.text
    FROM card_ruling r JOIN card_names n ON n.id = r.card_id;

CREATE VIEW printings AS
    SELECT n.name, p.*
    FROM printing p JOIN card_names n ON n.id = p.card_id;

CREATE VIEW foreign_names AS
    SELECT n.name, f.face_name, f.language, f.foreign_name, f.text, f.type_line
    FROM card_foreign f JOIN card_names n ON n.id = f.card_id;
"""

INDEXES = """
CREATE INDEX idx_card_names_nocase ON card_names (name COLLATE NOCASE);
CREATE INDEX idx_cards_card_id ON cards (card_id);
CREATE INDEX idx_cards_face_nocase ON cards (face_name COLLATE NOCASE);
CREATE INDEX idx_ruling_card ON card_ruling (card_id);
CREATE INDEX idx_printing_card ON printing (card_id);
CREATE INDEX idx_printing_set ON printing (set_code);
CREATE INDEX idx_foreign_name ON card_foreign (foreign_name COLLATE NOCASE);
"""

COLOR_ORDER = "WUBRG"


def parse_languages(raw: str) -> list[str]:
    """Turn 'en,de' (codes or full MTGJSON names) into MTGJSON language names."""
    names = []
    by_name = {v.lower(): v for v in LANGUAGES.values()}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        name = LANGUAGES.get(part.lower()) or by_name.get(part.lower())
        if name is None:
            valid = ", ".join(sorted(LANGUAGES))
            raise SystemExit(f"Unknown language {part!r}. Use one of: {valid}")
        if name not in names:
            names.append(name)
    if not names:
        raise SystemExit("At least one language is required")
    return names


def colors_str(values) -> str | None:
    if values is None:
        return None
    return "".join(c for c in COLOR_ORDER if c in values)


def joined(values, sep=" ") -> str | None:
    if not values:
        return None
    return sep.join(values)


def flag(value) -> int:
    return 1 if value else 0


def download(url: str, dest: Path) -> None:
    print(f"Downloading {url}", file=sys.stderr)
    req = urllib.request.Request(url, headers={"User-Agent": "mtg-skills-build"})
    with urllib.request.urlopen(req) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 20)
    print(f"Downloaded {dest.stat().st_size / 1e6:.1f} MB", file=sys.stderr)


def load_json(path: Path) -> dict:
    opener = lzma.open if path.suffix == ".xz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def compress_xz(src: Path, dest: Path) -> None:
    """xz-compress src to dest. preset 9 + extreme gives the smallest file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(src, "rb") as fin, lzma.open(dest, "wb", preset=9 | lzma.PRESET_EXTREME) as fout:
        shutil.copyfileobj(fin, fout, length=1 << 20)


def build(all_printings: dict, languages: list[str], out_path: Path) -> dict:
    """Write the trimmed database. Returns row counts."""
    keep_langs = set(languages)
    foreign_langs = keep_langs - {"English"}

    if out_path.exists():
        out_path.unlink()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(out_path)
    db.executescript(SCHEMA)

    sets = all_printings["data"]
    # Newest sets first so Oracle fields like edhrecRank come from the latest printing.
    ordered = sorted(sets.values(), key=lambda s: s.get("releaseDate") or "", reverse=True)

    card_ids: dict[str, int] = {}       # card name -> card_names.id
    format_ids: dict[str, int] = {}     # format name -> formats.id
    seen_faces: set = set()
    seen_rulings: set = set()
    seen_foreign: set = set()
    kept_sets: set = set()

    card_rows, legal_rows, ruling_rows, printing_rows, foreign_rows = [], [], [], [], []

    for s in ordered:
        for c in s.get("cards", []):
            name = c["name"]
            face = c.get("faceName")
            lang = c.get("language", "English")

            new_name = name not in card_ids
            if new_name:
                card_ids[name] = len(card_ids) + 1
            cid = card_ids[name]

            # Back faces repeat the printing of the front face, so keep only one row.
            is_front = c.get("side") in (None, "a")
            if lang in keep_langs and is_front:
                ids = c.get("identifiers", {})
                printing_rows.append((
                    cid, s["code"], c.get("number"), c.get("rarity"),
                    c.get("artist"), c.get("flavorText"), lang,
                    joined(c.get("finishes"), ","), joined(c.get("availability"), ","),
                    c.get("borderColor"), c.get("frameVersion"),
                    flag(c.get("isPromo")), flag(c.get("isOnlineOnly")),
                    ids.get("scryfallId"), ids.get("multiverseId"),
                ))
                kept_sets.add(s["code"])

            if (name, face) not in seen_faces:
                seen_faces.add((name, face))
                lead = c.get("leadershipSkills") or {}
                card_rows.append((
                    cid, name, face, c.get("side"), c.get("layout"), c.get("manaCost"),
                    c.get("manaValue", c.get("convertedManaCost")),
                    colors_str(c.get("colors")), colors_str(c.get("colorIdentity")),
                    colors_str(c.get("colorIndicator")), c.get("type"),
                    joined(c.get("supertypes")), joined(c.get("types")),
                    joined(c.get("subtypes")), c.get("text"), c.get("power"),
                    c.get("toughness"), c.get("loyalty"), c.get("defense"),
                    c.get("hand"), c.get("life"), joined(c.get("keywords"), ","),
                    flag(c.get("isReserved")), flag(c.get("isFunny")),
                    flag(lead.get("commander")), flag(lead.get("brawl")),
                    c.get("edhrecRank"), c.get("firstPrinting"),
                    c.get("identifiers", {}).get("scryfallOracleId"),
                ))

            if new_name:
                for fmt, status in (c.get("legalities") or {}).items():
                    code = STATUS_CODES.get(status)
                    if code is None:  # "Not Legal" or unknown: absence means not legal
                        continue
                    if fmt not in format_ids:
                        format_ids[fmt] = len(format_ids) + 1
                    legal_rows.append((cid, format_ids[fmt], code))

            for r in c.get("rulings") or []:
                key = (cid, r.get("date"), r.get("text"))
                if key not in seen_rulings:
                    seen_rulings.add(key)
                    ruling_rows.append(key)

            for f in c.get("foreignData") or []:
                flang = f.get("language")
                if flang not in foreign_langs:
                    continue
                key = (cid, face, flang)
                if key in seen_foreign:
                    continue
                seen_foreign.add(key)
                foreign_rows.append((
                    cid, face, flang, f.get("faceName") or f.get("name"),
                    f.get("text"), f.get("type"),
                ))

    set_rows = [
        (
            s["code"], s["name"], s.get("type"), s.get("releaseDate"), s.get("block"),
            s.get("parentCode"), s.get("baseSetSize"), s.get("totalSetSize"),
            flag(s.get("isOnlineOnly")),
        )
        for s in ordered
        if s["code"] in kept_sets
    ]

    db.executemany("INSERT INTO sets VALUES (?,?,?,?,?,?,?,?,?)", set_rows)
    db.executemany("INSERT INTO card_names (id, name) VALUES (?, ?)",
                   [(i, n) for n, i in card_ids.items()])
    db.executemany(
        "INSERT INTO cards (card_id, name, face_name, side, layout, mana_cost, mana_value, colors,"
        " color_identity, color_indicator, type_line, supertypes, types, subtypes, text,"
        " power, toughness, loyalty, defense, hand, life, keywords, is_reserved, is_funny,"
        " can_be_commander, can_be_brawl_commander, edhrec_rank, first_printing, oracle_id)"
        " VALUES (" + ",".join("?" * 29) + ")",
        card_rows,
    )
    db.executemany("INSERT INTO formats (id, name) VALUES (?, ?)",
                   [(i, n) for n, i in format_ids.items()])
    db.executemany("INSERT INTO card_legality VALUES (?,?,?)", legal_rows)
    db.executemany("INSERT INTO card_ruling VALUES (?,?,?)", ruling_rows)
    # Sorting by card keeps a card's printings on neighbouring pages (faster lookups, better compression).
    printing_rows.sort(key=lambda r: (r[0], r[1], r[2] or ""))
    db.executemany(
        "INSERT INTO printing (card_id, set_code, number, rarity, artist, flavor_text, language,"
        " finishes, availability, border_color, frame_version, is_promo, is_online_only,"
        " scryfall_id, multiverse_id) VALUES (" + ",".join("?" * 15) + ")",
        printing_rows,
    )
    db.executemany("INSERT INTO card_foreign VALUES (?,?,?,?,?,?)", foreign_rows)
    db.executescript(INDEXES)

    src_meta = all_printings.get("meta", {})
    meta = {
        "schema_version": str(SCHEMA_VERSION),
        "languages": ",".join(languages),
        "mtgjson_version": src_meta.get("version", ""),
        "mtgjson_date": src_meta.get("date", ""),
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    db.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    db.commit()
    db.execute("VACUUM")
    db.close()

    return {
        "sets": len(set_rows),
        "cards": len(card_ids),
        "card_faces": len(card_rows),
        "legalities": len(legal_rows),
        "rulings": len(ruling_rows),
        "printings": len(printing_rows),
        "foreign_names": len(foreign_rows),
    }


def table_sizes(path: Path) -> list:
    """Bytes used per table/index, if this SQLite build has the dbstat table."""
    db = sqlite3.connect(path)
    try:
        return db.execute(
            "SELECT name, sum(pgsize) FROM dbstat GROUP BY name ORDER BY 2 DESC"
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        db.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="Output SQLite path")
    ap.add_argument("--xz", type=Path, help="Also write an xz-compressed copy here (what the skill ships)")
    ap.add_argument("--input", type=Path, help="Local AllPrintings.json(.xz); downloaded if omitted")
    ap.add_argument("--url", default=ALL_PRINTINGS_URL, help="Download URL for AllPrintings.json.xz")
    ap.add_argument(
        "--languages",
        default=os.environ.get("MTG_LANGUAGES", "en"),
        help="Comma separated language codes or names to keep (default: en)",
    )
    args = ap.parse_args(argv)
    languages = parse_languages(args.languages)

    with tempfile.TemporaryDirectory() as tmp:
        src = args.input
        if src is None:
            src = Path(tmp) / "AllPrintings.json.xz"
            download(args.url, src)
        print(f"Loading {src}", file=sys.stderr)
        data = load_json(src)
        counts = build(data, languages, args.out)
        del data

    print(f"Languages: {', '.join(languages)}")
    for k, v in counts.items():
        print(f"{k}: {v}")
    print(f"Database size: {args.out.stat().st_size / 1e6:.1f} MB ({args.out})")
    sizes = table_sizes(args.out)
    if sizes:
        print("Largest tables/indexes:")
        for name, size in sizes[:8]:
            print(f"  {name}: {size / 1e6:.1f} MB")
    if args.xz:
        compress_xz(args.out, args.xz)
        print(f"Compressed size: {args.xz.stat().st_size / 1e6:.1f} MB ({args.xz})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
