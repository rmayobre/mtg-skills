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

Usage:
  python3 build/build_db.py --out skills/mtg/data/mtg.sqlite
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
SCHEMA_VERSION = 1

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

-- One row per card face of each unique Oracle card.
CREATE TABLE cards (
    id               INTEGER PRIMARY KEY,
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

CREATE TABLE legalities (
    name    TEXT NOT NULL,   -- cards.name
    format  TEXT NOT NULL,
    status  TEXT NOT NULL,   -- Legal | Banned | Restricted | Not Legal
    PRIMARY KEY (name, format)
) WITHOUT ROWID;

CREATE TABLE rulings (
    name  TEXT NOT NULL,     -- cards.name
    date  TEXT,
    text  TEXT NOT NULL
);

-- One row per printing (per face) in a kept language.
CREATE TABLE printings (
    uuid           TEXT PRIMARY KEY,
    name           TEXT NOT NULL,   -- cards.name
    face_name      TEXT,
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
) WITHOUT ROWID;

-- Translations for selected non-English languages (empty for an English-only build).
CREATE TABLE foreign_names (
    name        TEXT NOT NULL,      -- cards.name
    face_name   TEXT,
    language    TEXT NOT NULL,
    foreign_name TEXT,
    text        TEXT,
    type_line   TEXT,
    UNIQUE (name, face_name, language)
);
"""

INDEXES = """
CREATE INDEX idx_cards_name_nocase ON cards (name COLLATE NOCASE);
CREATE INDEX idx_cards_face_nocase ON cards (face_name COLLATE NOCASE);
CREATE INDEX idx_rulings_name ON rulings (name);
CREATE INDEX idx_printings_name ON printings (name);
CREATE INDEX idx_printings_set ON printings (set_code);
CREATE INDEX idx_foreign_name ON foreign_names (foreign_name COLLATE NOCASE);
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

    seen_faces: set[tuple[str, str | None]] = set()
    seen_names: set[str] = set()
    seen_rulings: set[tuple[str, str, str]] = set()
    seen_foreign: set[tuple[str, str | None, str]] = set()
    kept_sets: set[str] = set()

    card_rows, legal_rows, ruling_rows, printing_rows, foreign_rows = [], [], [], [], []

    for s in ordered:
        for c in s.get("cards", []):
            name = c["name"]
            face = c.get("faceName")
            lang = c.get("language", "English")

            if lang in keep_langs:
                ids = c.get("identifiers", {})
                printing_rows.append((
                    c["uuid"], name, face, s["code"], c.get("number"), c.get("rarity"),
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
                    name, face, c.get("side"), c.get("layout"), c.get("manaCost"),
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

            if name not in seen_names:
                seen_names.add(name)
                for fmt, status in (c.get("legalities") or {}).items():
                    legal_rows.append((name, fmt, status))

            for r in c.get("rulings") or []:
                key = (name, r.get("date"), r.get("text"))
                if key not in seen_rulings:
                    seen_rulings.add(key)
                    ruling_rows.append(key)

            for f in c.get("foreignData") or []:
                flang = f.get("language")
                if flang not in foreign_langs:
                    continue
                key = (name, face, flang)
                if key in seen_foreign:
                    continue
                seen_foreign.add(key)
                foreign_rows.append((
                    name, face, flang, f.get("faceName") or f.get("name"),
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
    db.executemany(
        "INSERT INTO cards (name, face_name, side, layout, mana_cost, mana_value, colors,"
        " color_identity, color_indicator, type_line, supertypes, types, subtypes, text,"
        " power, toughness, loyalty, defense, hand, life, keywords, is_reserved, is_funny,"
        " can_be_commander, can_be_brawl_commander, edhrec_rank, first_printing, oracle_id)"
        " VALUES (" + ",".join("?" * 28) + ")",
        card_rows,
    )
    db.executemany("INSERT INTO legalities VALUES (?,?,?)", legal_rows)
    db.executemany("INSERT INTO rulings VALUES (?,?,?)", ruling_rows)
    db.executemany(
        "INSERT OR IGNORE INTO printings VALUES (" + ",".join("?" * 17) + ")", printing_rows
    )
    db.executemany("INSERT INTO foreign_names VALUES (?,?,?,?,?,?)", foreign_rows)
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
        "cards": len(card_rows),
        "legalities": len(legal_rows),
        "rulings": len(ruling_rows),
        "printings": len(printing_rows),
        "foreign_names": len(foreign_rows),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="Output SQLite path")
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

    size_mb = args.out.stat().st_size / 1e6
    print(f"Languages: {', '.join(languages)}")
    for k, v in counts.items():
        print(f"{k}: {v}")
    print(f"Database size: {size_mb:.1f} MB ({args.out})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
