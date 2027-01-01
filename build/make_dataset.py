#!/usr/bin/env python3
"""Pack a built database and the Comprehensive Rules into a dataset archive.

Writes two files into --out-dir:

  mtg-dataset-<lang>.tar.xz   dataset.json + mtg.sqlite + rules.txt + NOTICE.md
  mtg-dataset-<lang>.json     the same dataset.json plus the archive's name, size
                              and sha256. The skill downloads this small file
                              first to decide whether to fetch the archive.

Why .tar.xz and not .tar.gz: xz packs the SQLite file noticeably smaller than
gzip (the release job summary prints both sizes), which matters for the 30 MB skill limit (the bundle zip carries the
archive), and Python's standard library reads it (tarfile + lzma) with no
installs. The file names stay the same on every release so that
https://github.com/<owner>/<repo>/releases/latest/download/<name> always points
at the newest data.

Usage:
  python3 build/make_dataset.py --db dist/en/mtg.sqlite --rules dist/rules.txt \
      --language en --version v1.2.3 --out-dir dist/release
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import lzma
import sqlite3
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import dataset  # noqa: E402  (names and format shared with the skill at runtime)
import rules as cr  # noqa: E402

# Credits and MTGJSON's MIT license notice. MIT requires the notice to ship with
# copies of the data, so every archive carries this file.
NOTICE = ROOT / "skills" / "personal-tutor" / "NOTICE.md"
CREDITS = {
    "card_data": "MTGJSON (https://mtgjson.com), by Zach Halpern and the MTGJSON team. "
                 "MIT License, Copyright (c) 2018-Present Zach Halpern. See NOTICE.md.",
    "rules": "Magic: The Gathering Comprehensive Rules, Wizards of the Coast "
             "(https://magic.wizards.com/en/rules).",
    "notice": "Unofficial Fan Content permitted under the Wizards of the Coast Fan Content Policy. "
              "Not approved/endorsed by Wizards.",
}


def db_meta(db_path: Path) -> dict:
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return {k: v for k, v in db.execute("SELECT key, value FROM meta")}
    finally:
        db.close()


def make(db_path: Path, rules_path, language: str, version: str, out_dir: Path) -> dict:
    """Write the archive and its manifest. Returns the manifest dict."""
    meta = db_meta(db_path)
    info = {
        "format": dataset.DATASET_FORMAT,
        "language": language,
        "languages": meta.get("languages", ""),
        "schema_version": int(meta.get("schema_version", 0)),
        "version": version,
        "built_at": meta.get("built_at", ""),
        "mtgjson_version": meta.get("mtgjson_version", ""),
        "mtgjson_date": meta.get("mtgjson_date", ""),
        "rules_effective": cr.load(rules_path).effective if rules_path else None,
        "credits": CREDITS,
    }
    if info["schema_version"] != dataset.SCHEMA_VERSION:
        raise SystemExit(f"{db_path} has schema {info['schema_version']}, but the skill expects "
                         f"{dataset.SCHEMA_VERSION}. Update dataset.SCHEMA_VERSION with build_db.py.")

    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / dataset.archive_name(language)
    info_bytes = (json.dumps(info, indent=2) + "\n").encode("utf-8")
    # preset 9 | EXTREME gives the smallest file; it is built once per release.
    with tarfile.open(archive, "w:xz", preset=9 | lzma.PRESET_EXTREME) as tar:
        entry = tarfile.TarInfo("dataset.json")
        entry.size = len(info_bytes)
        tar.addfile(entry, io.BytesIO(info_bytes))
        tar.add(db_path, arcname="mtg.sqlite")
        if rules_path:
            tar.add(rules_path, arcname="rules.txt")
        tar.add(NOTICE, arcname="NOTICE.md")

    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest = dict(info, archive=archive.name, size=archive.stat().st_size, sha256=sha)
    (out_dir / dataset.manifest_name(language)).write_text(json.dumps(manifest, indent=2) + "\n",
                                                           encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, required=True, help="Database from build/build_db.py")
    ap.add_argument("--rules", type=Path, help="Comprehensive Rules TXT from build/fetch_rules.py")
    ap.add_argument("--language", required=True, help="Dataset language code, used in the file names")
    ap.add_argument("--version", default="dev", help="Release tag, e.g. v1.2.3")
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    m = make(args.db, args.rules, args.language.lower(), args.version, args.out_dir)
    print(f"Dataset {m['archive']}: {m['size'] / 1e6:.1f} MB, version {m['version']}, "
          f"languages {m['languages']}, sha256 {m['sha256'][:16]}...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
