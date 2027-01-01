#!/usr/bin/env python3
"""Zip a skill directory into the claude.ai skill upload format, or into a
Claude Code plugin.

Files already in the skill's data/ folder are never packaged (local dev
builds live there). Card data goes in only when --dataset names a dataset
archive from build/make_dataset.py. So one skill folder makes:

  skill only (no --dataset)       downloads its data on first use
  bundle (--dataset ...tar.xz)    works offline; for claude.ai uploads

The skill zip contains the skill folder at its top level:

  personal-tutor/
    SKILL.md
    scripts/...
    references/...
    data/mtg-dataset-en.tar.xz     (bundle only)

With --plugin-manifest, the zip is a Claude Code plugin instead. The marketplace
in .claude-plugin/marketplace.json installs it with an `archive` source:

  mtg/
    .claude-plugin/plugin.json   (copied from the manifest, with "version" set)
    README.md                    (and any other files next to .claude-plugin/)
    skills/personal-tutor/SKILL.md
    skills/personal-tutor/scripts/...
    skills/personal-tutor/data/...   (only with --dataset)

Usage:
  python3 build/package_skill.py skills/personal-tutor dist/mtg-skill.zip --max-mb 29
  python3 build/package_skill.py skills/personal-tutor dist/mtg-skill-bundle-en.zip --max-mb 29 \
      --dataset dist/mtg-dataset-en.tar.xz
  python3 build/package_skill.py skills/personal-tutor dist/mtg-plugin.zip --max-mb 29 \
      --plugin-manifest plugins/mtg/.claude-plugin/plugin.json --version v1.2.3

Claude limits a skill's *uncompressed* contents to 30 MB, so --max-mb checks
the total size of the files going into the zip, not the zip itself.
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".DS_Store"}


def skill_files(skill_dir: Path, datasets=()) -> list:
    """(path on disk, path in zip) for the skill's files, plus any dataset archives."""
    files = []
    data_dir = skill_dir / "data"
    for path in sorted(skill_dir.rglob("*")):
        rel = path.relative_to(skill_dir.parent)
        if path.is_dir() or SKIP_DIRS & set(rel.parts) or path.suffix in SKIP_SUFFIXES:
            continue
        if path.name == ".gitkeep" or data_dir in path.parents:
            continue
        files.append((path, rel.as_posix()))
    for ds in datasets:
        ds = Path(ds)
        if not ds.name.startswith("mtg-dataset-") or not ds.name.endswith(".tar.xz"):
            raise SystemExit(f"{ds} is not a dataset archive (mtg-dataset-<lang>.tar.xz)")
        files.append((ds, f"{skill_dir.name}/data/{ds.name}"))
    return files


def plugin_manifest(manifest_path: Path, version: str = None) -> bytes:
    """Read plugin.json and stamp the release version into it.

    Claude Code compares this version to decide whether an installed plugin
    needs updating, so every release must carry a new one.
    """
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if version:
        manifest["version"] = version.lstrip("v")
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def package(skill_dir: Path, out: Path, datasets=(), max_mb: float = None,
            manifest: Path = None, version: str = None) -> dict:
    """Write the zip. Returns {"files": n, "uncompressed": bytes, "zip": bytes}.

    Without `manifest`, the zip is a skill upload (<name>/SKILL.md at the top).
    With it, the zip is a plugin (<name>/.claude-plugin/plugin.json and
    <name>/skills/<name>/SKILL.md), named after the manifest's "name".
    """
    skill_dir = skill_dir.resolve()
    if not (skill_dir / "SKILL.md").is_file():
        raise SystemExit(f"{skill_dir} has no SKILL.md")
    files = skill_files(skill_dir, datasets)
    manifest_bytes = None
    prefix = ""
    if manifest is not None:
        manifest_bytes = plugin_manifest(manifest, version)
        plugin_name = json.loads(manifest_bytes)["name"]
        prefix = f"{plugin_name}/skills/"
        # Other files in the plugin folder (README.md, later shared files) go in as they are.
        plugin_dir = manifest.resolve().parent.parent
        extras = [(path, f"{plugin_name}/{rel}") for path, rel in
                  ((p, p.relative_to(plugin_dir).as_posix()) for p in sorted(plugin_dir.rglob("*")))
                  if path.is_file() and path.resolve() != manifest.resolve()
                  and path.suffix not in SKIP_SUFFIXES and path.name != ".gitkeep"]
    else:
        extras = []
    # The size limit applies to the skill itself, which is what Claude loads.
    total = sum(path.stat().st_size for path, _ in files)
    if max_mb is not None and total > max_mb * 1e6:
        biggest = sorted(files, key=lambda f: f[0].stat().st_size, reverse=True)[:5]
        detail = "\n".join(f"  {rel}: {p.stat().st_size / 1e6:.1f} MB" for p, rel in biggest)
        raise SystemExit(
            f"Skill is {total / 1e6:.1f} MB uncompressed, over the {max_mb} MB limit.\n{detail}"
        )

    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        if manifest_bytes is not None:
            zf.writestr(f"{plugin_name}/.claude-plugin/plugin.json", manifest_bytes)
        for path, rel in extras:
            zf.write(path, rel)
        for path, rel in files:
            zf.write(path, prefix + rel)
    return {"files": len(files) + len(extras), "uncompressed": total, "zip": out.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("skill_dir", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--dataset", type=Path, action="append", default=[],
                    help="Dataset archive to bundle into data/ (repeatable). Without it the zip has no data.")
    ap.add_argument("--max-mb", type=float, help="Fail if the uncompressed skill is larger than this")
    ap.add_argument("--plugin-manifest", type=Path,
                    help="Build a Claude Code plugin zip using this plugin.json")
    ap.add_argument("--version", help="Version to write into the plugin manifest (a leading v is dropped)")
    args = ap.parse_args(argv)
    info = package(args.skill_dir, args.out, datasets=args.dataset,
                   max_mb=args.max_mb, manifest=args.plugin_manifest, version=args.version)
    print(f"Skill files: {info['files']}, uncompressed {info['uncompressed'] / 1e6:.1f} MB")
    print(f"Wrote {args.out} ({info['zip'] / 1e6:.1f} MB zipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
