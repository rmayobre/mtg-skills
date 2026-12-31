"""Budget swaps: cheaper cards that do the same job.

Standard library only. This module has no network code of its own: it guesses
a card's role from its Oracle text (offline) and builds a Scryfall query; mtg.py
runs that query through online.py and shows the results as the `budget` command.

How a swap is found
-------------------
1. ``roles(text, type_line)`` guesses what the card does (mana rock, removal,
   card draw, ...) from its Oracle text, most specific role first.
2. Each role maps to one or more Scryfall function tags (``otag:``), the
   community labels for what a card does. Synonym tags are OR-ed so a renamed
   tag still matches.
3. ``swap_query`` combines the tag with the deck's limits: color identity,
   format legality, a price ceiling (``usd<``), a mana value ceiling, and
   excludes the card itself. Results are sorted by EDHREC popularity, so the
   most played cheap option comes first.

The caller can always pass its own tag (``--tag``) when the guess is wrong.
"""

from __future__ import annotations

import re

# role -> Scryfall function tags (OR-ed). Keep the names in SKILL.md's tag list.
ROLE_TAGS = {
    "mana-rock": ["mana-rock"],
    "mana-dork": ["mana-dork"],
    "ramp": ["ramp"],
    "board-wipe": ["board-wipe", "sweeper"],
    "counterspell": ["counterspell"],
    "removal": ["removal"],
    "tutor": ["tutor"],
    "card-draw": ["card-draw", "draw"],
    "recursion": ["recursion", "reanimate"],
    "sacrifice-outlet": ["sacrifice-outlet"],
    "token-generator": ["token-generator"],
    "lifegain": ["lifegain"],
}

# (role, pattern on lowercased Oracle text, optional pattern on type line).
# Order matters: the first matches are the most specific roles.
_RULES = [
    ("mana-rock", r"\{t\}[^.]*: add \{", r"artifact"),
    ("mana-dork", r"\{t\}[^.]*: add \{", r"creature"),
    ("ramp", r"search your library for (?:up to \w+ )?(?:a |an |two )?(?:basic )?(?:land|forest|plains|island|swamp|mountain)", None),
    ("ramp", r"put (?:a|an|up to \w+) (?:basic )?land cards? [^.]*onto the battlefield", None),
    ("ramp", r"you may play an additional land", None),
    ("board-wipe", r"(?:destroy|exile) all (?:other )?(?:nonland )?(?:creatures|permanents|artifacts|enchantments|nonland permanents)", None),
    ("board-wipe", r"all (?:other )?creatures get -\d+/-\d+", None),
    ("board-wipe", r"deals? \d+ damage to each creature", None),
    ("counterspell", r"counter target [^.]*spell", None),
    ("removal", r"(?:destroy|exile) target (?:[\w-]+ )*(?:creature|permanent|artifact|enchantment|planeswalker)", None),
    ("removal", r"deals? (?:\d+|x) damage to (?:any target|target (?:creature|planeswalker))", None),
    ("removal", r"target creature gets -\d+/-\d+", None),
    ("removal", r"return target (?:nonland )?(?:creature|permanent) to its owner's hand", None),
    ("tutor", r"search your library for (?:a|an) (?!basic land|land)[^.]*card", None),
    ("recursion", r"return [^.]*from your graveyard to (?:your hand|the battlefield)", None),
    ("card-draw", r"draws? (?:a|two|three|four|x|\w+) cards?", None),
    ("sacrifice-outlet", r"sacrifice (?:a|another) (?:creature|permanent|artifact)[^.]*:", None),
    ("token-generator", r"create (?:a|an|one|two|three|x|\w+) [^.]*tokens?", None),
    ("lifegain", r"you gain \d+ life", None),
]


def roles(text: str | None, type_line: str | None) -> list:
    """Guess a card's roles from its Oracle text, most specific first."""
    low = (text or "").lower()
    type_low = (type_line or "").lower()
    found = []
    for role, text_re, type_re in _RULES:
        if role in found:
            continue
        if type_re and not re.search(type_re, type_low):
            continue
        if re.search(text_re, low):
            found.append(role)
    # A mana rock or dork is also ramp; say it once.
    if ("mana-rock" in found or "mana-dork" in found) and "ramp" in found:
        found.remove("ramp")
    return found


def tag_clause(role_or_tag: str) -> str:
    """Scryfall clause for a role, or for a raw tag the caller passed."""
    tags = ROLE_TAGS.get(role_or_tag, [role_or_tag])
    parts = [f"otag:{t}" for t in tags]
    return parts[0] if len(parts) == 1 else "(" + " or ".join(parts) + ")"


def swap_query(name: str, role_or_tag: str, *, identity: str | None = None,
               fmt: str | None = None, max_usd: float | None = None,
               max_mv: float | None = None, card_type: str | None = None) -> str:
    """Scryfall query for cheaper cards that fill the same role as ``name``."""
    terms = [tag_clause(role_or_tag), f'-!"{name}"']
    if identity is not None:
        terms.append(f"id<={identity.lower() or 'c'}")
    if fmt:
        terms.append(f"f:{fmt.lower()}")
    if max_usd is not None:
        terms.append(f"usd<{max_usd:.2f}")
    if max_mv is not None:
        terms.append(f"mv<={int(max_mv)}")
    if card_type:
        terms.append(f"t:{card_type.lower()}")
    return " ".join(terms)


def main_type(type_line: str | None) -> str | None:
    """The card type a swap should usually share (creature, instant, ...)."""
    low = (type_line or "").lower().split("—")[0]
    for t in ("creature", "planeswalker", "battle", "artifact", "enchantment", "instant", "sorcery", "land"):
        if t in low:
            return t
    return None
