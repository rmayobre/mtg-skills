"""Parse and search the Magic: The Gathering Comprehensive Rules text file.

Standard library only, no network. The release build downloads the official TXT
from Wizards (see build/fetch_rules.py) and ships it as data/rules.txt; mtg.py's
`rules` and `glossary` commands use this module to read it.

The file looks like this (after the title, intro, and a table of contents):

    1. Game Concepts                      <- chapter heading

    100. General                          <- section heading

    100.1. These Magic rules apply ...    <- rule (number ends with a period)

    100.1a A two-player game is ...       <- subrule (letter, no period)

    Example: ...                          <- continuation of the rule above

    Glossary

    Abandon                               <- glossary term
    To turn a face-up ongoing scheme ...  <- its definition (until a blank line)

    Credits
    ...
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

# ---------------------------------------------------------------- decoding

# Characters that turn up in some releases of the TXT and read badly in a terminal.
_REPLACEMENTS = {
    "\u00a0": " ",   # no-break space
    "\u2002": " ",   # en space
    "\u2003": " ",   # em space
    "\u200b": "",    # zero-width space
    "\ufeff": "",    # stray byte-order marks in the middle of the file
}


def decode_rules_bytes(raw: bytes) -> str:
    """Turn the downloaded TXT into clean text with '\\n' line endings.

    Wizards has shipped the file in several encodings over the years: UTF-8
    with a BOM (current), UTF-16 with a BOM, Windows-1252, and UTF-8 that was
    decoded as Windows-1252 and saved again (so a curly apostrophe shows up
    as three junk characters). Line endings are CRLF, sometimes with stray CRs.
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    text = fix_mojibake(text)
    # "\r\r\n" and "\r\n" become one newline; a lone "\r" is also a newline.
    text = re.sub(r"\r+\n", "\n", text).replace("\r", "\n")
    for bad, good in _REPLACEMENTS.items():
        text = text.replace(bad, good)
    # Trailing spaces are noise and break exact heading matches like "Glossary".
    return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n") + "\n"


def fix_mojibake(text: str) -> str:
    """Undo UTF-8 text that was mis-decoded as Windows-1252 (an em dash read as three junk characters)."""
    # "\u00e2\u20ac" is how the lead bytes of curly quotes and dashes look after that mistake.
    if "\u00e2\u20ac" not in text:
        return text
    try:
        return _cp1252_bytes(text).decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text  # mixed or genuinely odd text: leave it alone


def _cp1252_bytes(text: str) -> bytes:
    """Encode as Windows-1252, the way the mistaken decode would have read it.

    Bytes that Windows-1252 leaves undefined (0x81, 0x8D, 0x8F, 0x90, 0x9D)
    come through such a decode as the control characters U+0081 etc., so map
    those back to the same byte. The closing curly quote (E2 80 9D) needs this.
    """
    out = bytearray()
    for ch in text:
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            if ord(ch) > 0xFF:
                raise
            out.append(ord(ch))
    return bytes(out)


# ----------------------------------------------------------------- parsing

CHAPTER_RE = re.compile(r"^([1-9])\.\s+(\S.*)$")             # "9. Casual Variants"
SECTION_RE = re.compile(r"^(\d{3})\.\s+(\S.*)$")             # "903. Commander"
RULE_RE = re.compile(r"^(\d{3}\.\d+)\.?\s+(\S.*)$")          # "903.4. The Commander ..."
SUBRULE_RE = re.compile(r"^(\d{3}\.\d+[a-z])\.?\s+(\S.*)$")  # "903.4a If ..."
EFFECTIVE_RE = re.compile(r"effective as of ([A-Z][a-z]+ \d{1,2}, \d{4})")


class Rules:
    """Parsed Comprehensive Rules.

    entries: list of dicts {"number", "kind", "text"} in document order, where
             kind is "chapter", "section", "rule", or "subrule".
    by_number: number -> entry.
    glossary: list of {"term", "text"} in document order.
    """

    def __init__(self, text: str):
        self.text = text
        m = EFFECTIVE_RE.search(text[:5000])
        self.effective = m.group(1) if m else None
        self.entries: list[dict] = []
        self.by_number: dict[str, dict] = {}
        self.glossary: list[dict] = []
        self._parse(text.split("\n"))

    # The file starts with a table of contents that repeats every chapter and
    # section heading, and "Glossary" / "Credits" appear there too. The real
    # rules start at the first numbered rule (100.1.), and the real glossary is
    # the last "Glossary" line before the last "Credits" line.
    def _parse(self, lines: list[str]) -> None:
        first_rule = next((i for i, l in enumerate(lines) if RULE_RE.match(l)), None)
        if first_rule is None:
            raise ValueError("No numbered rules found; is this the Comprehensive Rules TXT?")
        credits = max((i for i, l in enumerate(lines) if l.strip() == "Credits"), default=len(lines))
        glossary = max((i for i, l in enumerate(lines[:credits]) if l.strip() == "Glossary"), default=credits)
        if glossary < first_rule:
            glossary = credits  # no glossary after the rules

        # Walk back from the first rule to pick up its chapter and section headings.
        start = first_rule
        while start > 0 and (not lines[start - 1].strip()
                             or SECTION_RE.match(lines[start - 1]) or CHAPTER_RE.match(lines[start - 1])):
            start -= 1

        current = None
        chapter, section = 0, 0
        for line in lines[start:glossary]:
            if not line.strip():
                continue
            entry = None
            for kind, regex in (("subrule", SUBRULE_RE), ("rule", RULE_RE),
                                ("section", SECTION_RE), ("chapter", CHAPTER_RE)):
                m = regex.match(line)
                if m:
                    entry = {"number": m.group(1), "kind": kind, "text": m.group(2).strip()}
                    break
            # A numbered list line inside a rule ("1. ...") is not a new chapter
            # or section: headings only ever count upward.
            if entry and entry["kind"] == "chapter":
                if int(entry["number"]) <= chapter:
                    entry = None
                else:
                    chapter = int(entry["number"])
            elif entry and entry["kind"] == "section":
                n = int(entry["number"])
                if n <= section or n // 100 != chapter:
                    entry = None
                else:
                    section = n
            if entry is None:
                # "Example: ..." and other continuation lines belong to the rule above.
                if current is not None:
                    current["text"] += "\n" + line.strip()
                continue
            self.entries.append(entry)
            self.by_number[entry["number"]] = entry
            current = entry

        self._parse_glossary(lines[glossary + 1:credits])

    def _parse_glossary(self, lines: list[str]) -> None:
        # Blocks separated by blank lines: the first line is the term, the rest
        # is the definition.
        block: list[str] = []
        for line in lines + [""]:
            if line.strip():
                block.append(line.strip())
                continue
            if len(block) >= 2:
                self.glossary.append({"term": block[0], "text": "\n".join(block[1:])})
            elif block and self.glossary:
                # A definition that was split by an extra blank line.
                self.glossary[-1]["text"] += "\n" + block[0]
            block = []

    # ------------------------------------------------------------- lookups

    def lookup(self, number: str) -> list[dict]:
        """A rule and everything under it.

        "903.4a" -> that subrule; "903.4" -> the rule and its subrules;
        "903" -> the section heading and all its rules; "9" -> the chapter
        heading and its section headings (not every rule, which would be huge).
        """
        number = normalize_number(number)
        if number not in self.by_number:
            return []
        entry = self.by_number[number]
        if entry["kind"] == "subrule":
            return [entry]
        if entry["kind"] == "rule":
            sub = re.compile(re.escape(number) + r"[a-z]$")
            return [entry] + [e for e in self.entries if sub.match(e["number"])]
        if entry["kind"] == "section":
            prefix = number + "."
            return [entry] + [e for e in self.entries if e["number"].startswith(prefix)]
        return [entry] + [e for e in self.entries
                          if e["kind"] == "section" and e["number"].startswith(number)]

    def search(self, query: str, limit: int = 15) -> list[dict]:
        """Rules whose text contains every word of the query (case-insensitive).

        A rule whose whole text is the query (a keyword's heading) comes first,
        then rules that contain the query as a phrase, then rules with more
        hits; ties keep document order.
        """
        words = query_words(query)
        if not words:
            return []
        phrase = " ".join(words)
        scored = []
        for pos, e in enumerate(self.entries):
            low = fold(e["text"])
            if not all(w in low for w in words):
                continue
            hits = sum(low.count(w) for w in words)
            # A keyword's own heading ("702.19. Trample") ranks first.
            scored.append((low.rstrip(".") != phrase, phrase not in low, -hits, pos, e))
        scored.sort(key=lambda t: t[:4])
        return [t[4] for t in scored[:limit]]

    def find_terms(self, query: str, fuzzy: bool = True) -> list[dict]:
        """Glossary entries for a term: exact match, else terms containing it,
        else (with fuzzy) close spellings."""
        q = " ".join(query_words(query))
        if not q:
            return []
        exact = [g for g in self.glossary if g["term"].lower() == q]
        if exact:
            return exact
        # Terms like "Attacking Creature" or "Commander Damage" (no "Commander, the").
        partial = [g for g in self.glossary if q in g["term"].lower()]
        if partial:
            return sorted(partial, key=lambda g: len(g["term"]))
        if not fuzzy:
            return []
        terms = {g["term"].lower(): g for g in self.glossary}
        return [terms[t] for t in difflib.get_close_matches(q, list(terms), n=3, cutoff=0.75)]

    def search_glossary(self, query: str, limit: int = 10) -> list[dict]:
        """Glossary entries whose definition contains every word of the query."""
        words = query_words(query)
        return [g for g in self.glossary
                if words and all(w in fold(g["term"] + " " + g["text"]) for w in words)][:limit]


def normalize_number(raw: str) -> str:
    """'Rule 903.4.' / 'CR 903.4' / '903.4A' -> '903.4'."""
    s = raw.strip().lower()
    s = re.sub(r"^(cr|rule|rules)\s*", "", s)
    return s.rstrip(".")


NUMBER_RE = re.compile(r"^(?:(?:cr|rules?)\s*)?(\d{3}(?:\.\d+[a-z]?)?|[1-9])\.?$", re.IGNORECASE)


def looks_like_number(raw: str) -> bool:
    return bool(NUMBER_RE.match(raw.strip()))


def fold(text: str) -> str:
    """Lowercase and straighten curly apostrophes, so "opponent's" matches either form."""
    return text.lower().replace("\u2019", "'").replace("\u2018", "'")


def query_words(query: str) -> list[str]:
    q = fold(query).replace('"', " ").replace("\u201c", " ").replace("\u201d", " ")
    return [w for w in q.split() if w]


def load(path: Path) -> Rules:
    return Rules(decode_rules_bytes(Path(path).read_bytes()))
