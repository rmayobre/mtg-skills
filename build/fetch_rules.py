#!/usr/bin/env python3
"""Download the latest Magic: The Gathering Comprehensive Rules TXT for the skill.

Wizards renames the file on every update (for example
"MagicCompRules 20261106.txt"), so this reads the rules page and takes the TXT
link from it instead of hardcoding a URL. The text is cleaned up (encoding,
line endings; see skills/personal-tutor/scripts/rules.py), parsed once to make sure it
looks right, and written as UTF-8.

Usage:
  python3 build/fetch_rules.py --out skills/personal-tutor/data/rules.txt
  python3 build/fetch_rules.py --url "https://media.wizards.com/.../MagicCompRules 20261106.txt" --out ...
  python3 build/fetch_rules.py --input MagicCompRules.txt --out ...   # local file, no download

Runs only at build time. The skill itself never touches the network.
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import rules as cr  # noqa: E402  (the skill's own parser, so build and runtime agree)

RULES_PAGE = "https://magic.wizards.com/en/rules"
USER_AGENT = "Mozilla/5.0 (compatible; mtg-skill-build)"

# A real rules file has thousands of rules and hundreds of glossary terms.
# These floors catch a truncated download or an HTML error page.
MIN_RULES = 2000
MIN_GLOSSARY = 300
# Rules the skill's instructions point at; a file without them is not usable.
REQUIRED_RULES = ("100.1", "601.2", "702.19", "903.4")

# href="...MagicCompRules 20261106.txt" (the space may be literal or %20).
TXT_LINK_RE = re.compile(r"""href\s*=\s*["']([^"']*?MagicCompRules[^"']*?\.txt)["']""", re.IGNORECASE)
# Fallback for links that sit in embedded JSON instead of an href ("https:\/\/media...").
TXT_ANY_RE = re.compile(r"""(https?:[^"'<>]*?MagicCompRules[^"'<>]*?\.txt)""", re.IGNORECASE)


def fetch(url: str) -> bytes:
    # Quote spaces and other unsafe characters but keep the URL's own structure.
    safe_url = urllib.parse.quote(url, safe=":/?&=%#")
    req = urllib.request.Request(safe_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def find_txt_url(page_html: str, page_url: str = RULES_PAGE) -> str:
    """Pick the Comprehensive Rules TXT link from the rules page.

    If the page lists more than one (it normally doesn't), take the newest by
    the date stamp in the filename.
    """
    found = [m.group(1) for m in TXT_LINK_RE.finditer(page_html)]
    if not found:
        found = [m.group(1).replace("\\/", "/") for m in TXT_ANY_RE.finditer(page_html)]
    links = [urllib.parse.urljoin(page_url, link.strip()) for link in found]
    if not links:
        raise SystemExit(f"No Comprehensive Rules .txt link found on {page_url}; pass --url instead")

    def stamp(link: str) -> str:
        m = re.search(r"(\d{8})", urllib.parse.unquote(link))
        return m.group(1) if m else ""

    return max(links, key=stamp)


def check(rules: cr.Rules) -> list[str]:
    """Problems that mean the file is not the full Comprehensive Rules."""
    problems = []
    n_rules = sum(1 for e in rules.entries if e["kind"] in ("rule", "subrule"))
    if n_rules < MIN_RULES:
        problems.append(f"only {n_rules} rules parsed (expected at least {MIN_RULES})")
    if len(rules.glossary) < MIN_GLOSSARY:
        problems.append(f"only {len(rules.glossary)} glossary terms parsed (expected at least {MIN_GLOSSARY})")
    missing = [n for n in REQUIRED_RULES if n not in rules.by_number]
    if missing:
        problems.append("missing rules " + ", ".join(missing))
    if not rules.effective:
        problems.append("no 'effective as of' date near the top")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True, help="Where to write the cleaned UTF-8 TXT")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--url", help="Rules TXT URL (skips reading the rules page)")
    src.add_argument("--input", type=Path, help="Local rules TXT (no download)")
    ap.add_argument("--page", default=RULES_PAGE, help="Page that links to the rules TXT")
    ap.add_argument("--no-check", action="store_true",
                    help="Skip the size sanity checks (for small test files)")
    args = ap.parse_args(argv)

    if args.input:
        source = str(args.input)
        raw = args.input.read_bytes()
    else:
        source = args.url or find_txt_url(fetch(args.page).decode("utf-8", errors="replace"), args.page)
        print(f"Downloading {source}", file=sys.stderr)
        raw = fetch(source)

    text = cr.decode_rules_bytes(raw)
    try:
        rules = cr.Rules(text)
    except ValueError as e:
        raise SystemExit(f"{source}: {e}")
    problems = [] if args.no_check else check(rules)
    if problems:
        raise SystemExit(f"{source} does not look like the full Comprehensive Rules: " + "; ".join(problems))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    n_rules = sum(1 for e in rules.entries if e["kind"] in ("rule", "subrule"))
    print(f"Comprehensive Rules: effective {rules.effective}, {n_rules} rules, "
          f"{len(rules.glossary)} glossary terms, {args.out.stat().st_size / 1e6:.1f} MB")
    print(f"Rules source: {urllib.parse.unquote(source)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
