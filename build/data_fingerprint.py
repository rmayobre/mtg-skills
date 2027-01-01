#!/usr/bin/env python3
"""Summarize the parts of a build that should trigger a new release, and compare two summaries.

The weekly refresh in .github/workflows/release.yml rebuilds the data, writes a
fingerprint with this script, and compares it with the fingerprint attached to
the latest GitHub release. A new release is published only if they differ.

MTGJSON's own version/date changes on every daily build, so it can't tell us
whether anything we care about changed. Instead the fingerprint records:

  - banlists: every Banned or Restricted card, per format
  - sets: every set's name, release date, and number of printings in the
    build (so new sets and newly spoiled cards both show up)
  - rules: the Comprehensive Rules "effective as of" date and a hash of the text

It is plain JSON with readable content (not just a hash) so the comparison can
say what changed in the release notes.

Usage:
  python3 build/data_fingerprint.py write --db dist/mtg.sqlite --rules skills/personal-tutor/data/rules.txt \
      --out dist/data-fingerprint.json
  python3 build/data_fingerprint.py compare OLD.json NEW.json   # exit 0 same, 1 changed

`compare` treats a missing OLD file as "changed" (for example the first
release made before fingerprints existed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import rules as cr  # noqa: E402  (same parser the skill uses at runtime)

FINGERPRINT_VERSION = 1
# Cap how many names a single line of the change summary lists.
MAX_NAMES = 15


def fingerprint(db_path: Path, rules_path: Path | None) -> dict:
    """Build the fingerprint dict from a built database and (optionally) the rules TXT."""
    db = sqlite3.connect(db_path)
    try:
        # {format: {"Banned": [names], "Restricted": [names]}}
        banlists: dict = {}
        rows = db.execute(
            "SELECT format, status, name FROM legalities WHERE status != 'Legal' "
            "ORDER BY format, status, name"
        )
        for fmt, status, name in rows:
            banlists.setdefault(fmt, {}).setdefault(status, []).append(name)

        # {code: {"name", "release_date", "printings"}}
        sets = {}
        rows = db.execute(
            "SELECT s.code, s.name, s.release_date, COUNT(p.id) "
            "FROM sets s LEFT JOIN printing p ON p.set_code = s.code "
            "GROUP BY s.code ORDER BY s.code"
        )
        for code, name, release_date, printings in rows:
            sets[code] = {"name": name, "release_date": release_date, "printings": printings}

        meta = dict(db.execute("SELECT key, value FROM meta"))
    finally:
        db.close()

    rules = None
    if rules_path is not None:
        text = rules_path.read_text(encoding="utf-8")
        rules = {
            "effective": cr.Rules(text).effective,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }

    return {
        "fingerprint_version": FINGERPRINT_VERSION,
        # Kept for reference only; not compared (they change every day).
        "mtgjson_version": meta.get("mtgjson_version", ""),
        "languages": meta.get("languages", ""),
        "banlists": banlists,
        "sets": sets,
        "rules": rules,
    }


def _names(names) -> str:
    names = sorted(names)
    shown = ", ".join(names[:MAX_NAMES])
    if len(names) > MAX_NAMES:
        shown += f", and {len(names) - MAX_NAMES} more"
    return shown


def describe_changes(old: dict | None, new: dict) -> list[str]:
    """Human readable lines describing what changed. Empty list means nothing did."""
    if old is None:
        return ["No fingerprint on the previous release, so this build is treated as new."]
    lines = []

    if old.get("languages") != new.get("languages"):
        lines.append(f"Languages changed: {old.get('languages')} -> {new.get('languages')}")

    # Banlists: report additions and removals per format and status.
    old_b, new_b = old.get("banlists", {}), new.get("banlists", {})
    for fmt in sorted(set(old_b) | set(new_b)):
        for status in ("Banned", "Restricted"):
            before = set(old_b.get(fmt, {}).get(status, []))
            after = set(new_b.get(fmt, {}).get(status, []))
            if after - before:
                lines.append(f"{fmt}: newly {status.lower()}: {_names(after - before)}")
            if before - after:
                lines.append(f"{fmt}: no longer {status.lower()}: {_names(before - after)}")

    # Sets: new, removed, and changed (name, date, or printings count).
    old_s, new_s = old.get("sets", {}), new.get("sets", {})
    added = [c for c in new_s if c not in old_s]
    removed = [c for c in old_s if c not in new_s]
    if added:
        lines.append("New sets: " + _names(f"{new_s[c]['name']} ({c})" for c in added))
    if removed:
        lines.append("Removed sets: " + _names(f"{old_s[c]['name']} ({c})" for c in removed))
    for code in sorted(set(old_s) & set(new_s)):
        a, b = old_s[code], new_s[code]
        if a == b:
            continue
        parts = []
        if a.get("printings") != b.get("printings"):
            parts.append(f"{a.get('printings')} -> {b.get('printings')} printings")
        if a.get("release_date") != b.get("release_date"):
            parts.append(f"release date {a.get('release_date')} -> {b.get('release_date')}")
        if a.get("name") != b.get("name"):
            parts.append(f"renamed from {a.get('name')}")
        lines.append(f"Set updated: {b.get('name')} ({code}): " + "; ".join(parts))

    old_r, new_r = old.get("rules") or {}, new.get("rules") or {}
    if old_r.get("sha256") != new_r.get("sha256"):
        if old_r.get("effective") != new_r.get("effective"):
            lines.append(
                f"Comprehensive Rules updated: effective {old_r.get('effective')} -> {new_r.get('effective')}"
            )
        else:
            lines.append(f"Comprehensive Rules text changed (still effective {new_r.get('effective')})")

    return lines


def load(path: Path) -> dict | None:
    if not path.exists() or path.stat().st_size == 0:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    w = sub.add_parser("write", help="Write the fingerprint of a build")
    w.add_argument("--db", type=Path, required=True, help="Built SQLite database (uncompressed)")
    w.add_argument("--rules", type=Path, help="Comprehensive Rules TXT included in the build")
    w.add_argument("--out", type=Path, required=True, help="Where to write the fingerprint JSON")

    c = sub.add_parser("compare", help="Print what changed; exit 1 if anything did")
    c.add_argument("old", type=Path, help="Fingerprint of the latest release (may be missing)")
    c.add_argument("new", type=Path, help="Fingerprint of this build")

    args = ap.parse_args(argv)

    if args.command == "write":
        data = fingerprint(args.db, args.rules)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        n_banned = sum(len(v) for f in data["banlists"].values() for v in f.values())
        print(f"Fingerprint: {len(data['sets'])} sets, {n_banned} banned/restricted entries, "
              f"rules effective {(data['rules'] or {}).get('effective')} -> {args.out}")
        return 0

    lines = describe_changes(load(args.old), load(args.new))
    if not lines:
        print("No changes to banlists, sets, or the Comprehensive Rules since the latest release.")
        return 0
    for line in lines:
        print(f"- {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
