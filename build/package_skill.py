#!/usr/bin/env python3
"""Zip a skill directory into the claude.ai skill upload format.

The zip contains the skill folder at its top level:

  mtg/
    SKILL.md
    scripts/...
    references/...
    data/mtg.sqlite

Usage:
  python3 build/package_skill.py skills/mtg dist/mtg-skill-en.zip
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".DS_Store"}


def package(skill_dir: Path, out: Path, require_data: bool = True) -> int:
    skill_dir = skill_dir.resolve()
    if not (skill_dir / "SKILL.md").is_file():
        raise SystemExit(f"{skill_dir} has no SKILL.md")
    if require_data and not any((skill_dir / "data").glob("*.sqlite")):
        raise SystemExit(f"{skill_dir}/data has no .sqlite file; run build/build_db.py first")

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(skill_dir.rglob("*")):
            rel = path.relative_to(skill_dir.parent)
            if path.is_dir() or SKIP_DIRS & set(rel.parts) or path.suffix in SKIP_SUFFIXES:
                continue
            if path.name == ".gitkeep":
                continue
            zf.write(path, rel.as_posix())
    return out.stat().st_size


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("skill_dir", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--allow-missing-data", action="store_true")
    args = ap.parse_args(argv)
    size = package(args.skill_dir, args.out, require_data=not args.allow_missing_data)
    print(f"Wrote {args.out} ({size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
