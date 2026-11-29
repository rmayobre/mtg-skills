#!/usr/bin/env python3
"""Zip a skill directory into the claude.ai skill upload format.

The zip contains the skill folder at its top level:

  mtg/
    SKILL.md
    scripts/...
    references/...
    data/mtg.sqlite

Usage:
  python3 build/package_skill.py skills/mtg dist/mtg-skill-en.zip --max-mb 29

Claude limits a skill's *uncompressed* contents to 30 MB, so --max-mb checks
the total size of the files going into the zip, not the zip itself.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".DS_Store"}


def skill_files(skill_dir: Path) -> list:
    files = []
    for path in sorted(skill_dir.rglob("*")):
        rel = path.relative_to(skill_dir.parent)
        if path.is_dir() or SKIP_DIRS & set(rel.parts) or path.suffix in SKIP_SUFFIXES:
            continue
        if path.name == ".gitkeep":
            continue
        files.append((path, rel.as_posix()))
    return files


def package(skill_dir: Path, out: Path, require_data: bool = True, max_mb: float = None) -> dict:
    """Write the zip. Returns {"files": n, "uncompressed": bytes, "zip": bytes}."""
    skill_dir = skill_dir.resolve()
    if not (skill_dir / "SKILL.md").is_file():
        raise SystemExit(f"{skill_dir} has no SKILL.md")
    data_dir = skill_dir / "data"
    if require_data and not (any(data_dir.glob("*.sqlite")) or any(data_dir.glob("*.sqlite.xz"))):
        raise SystemExit(f"{data_dir} has no database; run build/build_db.py first")

    files = skill_files(skill_dir)
    total = sum(path.stat().st_size for path, _ in files)
    if max_mb is not None and total > max_mb * 1e6:
        biggest = sorted(files, key=lambda f: f[0].stat().st_size, reverse=True)[:5]
        detail = "\n".join(f"  {rel}: {p.stat().st_size / 1e6:.1f} MB" for p, rel in biggest)
        raise SystemExit(
            f"Skill is {total / 1e6:.1f} MB uncompressed, over the {max_mb} MB limit.\n{detail}"
        )

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path, rel in files:
            zf.write(path, rel)
    return {"files": len(files), "uncompressed": total, "zip": out.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("skill_dir", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--allow-missing-data", action="store_true")
    ap.add_argument("--max-mb", type=float, help="Fail if the uncompressed skill is larger than this")
    args = ap.parse_args(argv)
    info = package(args.skill_dir, args.out, require_data=not args.allow_missing_data,
                   max_mb=args.max_mb)
    print(f"Skill files: {info['files']}, uncompressed {info['uncompressed'] / 1e6:.1f} MB")
    print(f"Wrote {args.out} ({info['zip'] / 1e6:.1f} MB zipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
