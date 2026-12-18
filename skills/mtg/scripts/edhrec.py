"""Commander recommendations from EDHREC (online, opt-in).

EDHREC (https://edhrec.com) counts the cards in hundreds of thousands of
public Commander decklists. For every commander it publishes, as static JSON
on json.edhrec.com, which cards those decks play:

* ``inclusion``      how many decks with this commander play the card
* ``potential_decks`` how many of those decks could play it (color identity)
* ``synergy``        how much more often the card shows up with this commander
                      than in other decks of the same colors (a fraction, so
                      0.35 means +35 percentage points)

EDHREC has no official API. These are the same JSON files its website loads.
To stay polite we fetch one page per question, cache it for a day (through
online.request_json), space requests out, and always link back to the page.

mtg.py wires this module up as the ``edhrec`` command through ``register``.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import online  # noqa: E402  (shared HTTP: cache, spacing, error messages)

EDHREC_JSON = "https://json.edhrec.com/pages"
EDHREC_SITE = "https://edhrec.com"


def source_line(site: str, page: str | None = None) -> str:
    """'Source: <homepage>' plus the exact page, the same format as online.py's other commands."""
    return f"Source: {site}" + (f" ({page})" if page and page != site else "")

NETWORK_HELP = (
    "This sandbox could not reach json.edhrec.com. Commander recommendations need "
    "network access: in Claude, turn on network access for code execution (Settings > "
    "Capabilities) and allow json.edhrec.com. Until then, use the offline `search` "
    "command (--identity '<=XYZ' --format commander --order edhrec) and say that "
    "EDHREC data was not available."
)

# Card list tags EDHREC uses on commander pages, in the order the site shows them.
CATEGORIES = {
    "newcards": "New cards",
    "highsynergycards": "High synergy cards",
    "topcards": "Top cards",
    "gamechangers": "Game changers",
    "creatures": "Creatures",
    "instants": "Instants",
    "sorceries": "Sorceries",
    "utilityartifacts": "Utility artifacts",
    "enchantments": "Enchantments",
    "battles": "Battles",
    "planeswalkers": "Planeswalkers",
    "utilitylands": "Utility lands",
    "manaartifacts": "Mana artifacts",
    "lands": "Lands",
}
# Shown when the user asks for no particular category: the lists that answer
# "what should I play with this commander?" best.
DEFAULT_CATEGORIES = ("highsynergycards", "topcards", "gamechangers", "newcards")


# ------------------------------------------------------------------------ slugs

def slugify(name: str) -> str:
    """Turn a card name into EDHREC's URL slug.

    "Atraxa, Praetors' Voice" -> "atraxa-praetors-voice"
    "Lim-Dûl the Necromancer" -> "lim-dul-the-necromancer"
    "Esika, God of the Tree // The Prismatic Bridge" -> "esika-god-of-the-tree"
    """
    front = name.split("//")[0].strip()
    # Drop accents: "û" -> "u".
    ascii_name = unicodedata.normalize("NFKD", front).encode("ascii", "ignore").decode("ascii")
    ascii_name = ascii_name.lower().replace("'", "").replace("\u2019", "")
    ascii_name = re.sub(r"[^a-z0-9]+", "-", ascii_name)
    return ascii_name.strip("-")


def commander_slug(names: list[str]) -> str:
    """Slug for one commander, or for a partner pair (EDHREC sorts the pair by name)."""
    slugs = sorted(slugify(n) for n in names if n.strip())
    return "-".join(slugs)


def page_path(slug: str, theme: str | None = None, budget: str | None = None) -> str:
    """Path under /commanders/ for a commander, optionally a theme and/or budget page."""
    path = slug
    if theme:
        path += "/" + slugify(theme)
    if budget:
        path += "/" + budget  # "budget" or "expensive"
    return path


# ---------------------------------------------------------------------- fetching

def _fetch(path: str):
    """GET https://json.edhrec.com/pages/<path>.json. Returns None for an unknown page."""
    try:
        data = online.request_json(f"{EDHREC_JSON}/{path}.json", not_found_ok=True)
        # EDHREC answers some aliases with a redirect object instead of the page.
        if isinstance(data, dict) and isinstance(data.get("redirect"), str):
            target = data["redirect"].strip("/")
            data = online.request_json(f"{EDHREC_JSON}/{target}.json", not_found_ok=True)
        return data
    except online.OnlineError as e:
        if str(e).startswith("This sandbox could not reach"):
            raise online.OnlineError(NETWORK_HELP)
        raise


def _percent(part, whole):
    try:
        return round(100.0 * float(part) / float(whole), 1) if whole else None
    except (TypeError, ValueError):
        return None


def _slim_cardview(cv: dict) -> dict:
    """Keep what Claude needs from one EDHREC card entry."""
    synergy = cv.get("synergy")
    try:
        synergy = round(100.0 * float(synergy), 1) if synergy is not None else None
    except (TypeError, ValueError):
        synergy = None
    potential = cv.get("potential_decks")
    inclusion = cv.get("inclusion") if cv.get("inclusion") is not None else cv.get("num_decks")
    return {
        "name": cv.get("name"),
        "inclusion_pct": _percent(inclusion, potential),
        "decks": inclusion,
        "potential_decks": potential,
        "synergy_pct": synergy,
        "url": f"{EDHREC_SITE}{cv['url']}" if str(cv.get("url") or "").startswith("/") else None,
    }


def commander_page(names: list[str], theme: str | None = None, budget: str | None = None) -> dict:
    """Popular and synergistic cards for a commander (or partner pair).

    Returns {"commander", "url", "num_decks", "lists": [{"tag", "header", "cards"}], "themes"}.
    Raises OnlineError when EDHREC has no page for it.
    """
    slug = commander_slug(names)
    path = page_path(slug, theme, budget)
    data = _fetch(f"commanders/{path}")
    if not data:
        what = " + ".join(names) + (f" (theme {theme})" if theme else "")
        raise online.OnlineError(
            f"EDHREC has no commander page for {what} (looked for /commanders/{path}). "
            "Check the spelling with the offline `card` command; partners must both be given."
        )
    container = (data.get("container") or {}).get("json_dict") or {}
    lists = []
    for cl in container.get("cardlists") or []:
        lists.append({
            "tag": cl.get("tag"),
            "header": cl.get("header") or CATEGORIES.get(cl.get("tag"), cl.get("tag")),
            "cards": [_slim_cardview(cv) for cv in cl.get("cardviews") or []],
        })
    themes = []
    for t in ((data.get("panels") or {}).get("taglinks") or []):
        themes.append({"name": t.get("value"), "slug": t.get("slug"), "decks": t.get("count")})
    card = container.get("card") or {}
    return {
        "commander": " + ".join(names),
        "theme": theme,
        "budget": budget,
        "url": f"{EDHREC_SITE}/commanders/{path}",
        "num_decks": data.get("num_decks_avg") or card.get("num_decks"),
        "lists": lists,
        "themes": themes,
    }


DECK_LINE = re.compile(r"^\s*(\d+)\s*x?\s+(.+?)\s*$")


def average_deck(names: list[str], budget: str | None = None) -> dict:
    """EDHREC's "average deck" for a commander, as {"commander", "url", "cards": [(qty, name)]}."""
    path = page_path(commander_slug(names), None, budget)
    data = _fetch(f"average-decks/{path}")
    if not data:
        raise online.OnlineError(f"EDHREC has no average deck for {' + '.join(names)}.")
    cards = []
    for line in data.get("deck") or []:
        m = DECK_LINE.match(str(line))
        if m:
            cards.append((int(m.group(1)), m.group(2)))
    if not cards:
        # Older/other shape: archidekt-style entries {"q": 1, "n": "Sol Ring"} or {"name": ...}.
        for e in data.get("archidekt") or []:
            nm = e.get("n") or e.get("name")
            if nm:
                cards.append((int(e.get("q") or 1), nm))
    return {"commander": " + ".join(names), "url": f"{EDHREC_SITE}/average-decks/{path}", "cards": cards}


# --------------------------------------------------------------------------- CLI

def register(sub, common, ctx) -> None:
    """Add the `edhrec` command to mtg.py's parser. ``ctx`` carries mtg.py helpers."""
    p = sub.add_parser(
        "edhrec", parents=[common], help="[online] EDHREC recommendations for a commander",
        description="Popular and high-synergy cards that EDHREC sees in decks with this commander. "
                    "Inclusion = share of eligible decks playing the card; synergy = how much more "
                    "often than in other decks of the same colors.")
    p.add_argument("commander", nargs="+", help="Commander name")
    p.add_argument("--partner", help="Second commander (partner, background, friends forever)")
    p.add_argument("--theme", help="EDHREC theme page, e.g. tokens, +1-+1-counters (see the themes list)")
    p.add_argument("--budget", choices=["budget", "expensive"], help="Budget or expensive version of the page")
    p.add_argument("--category", action="append", choices=sorted(CATEGORIES),
                   help="Only these card lists (repeatable). Default: high synergy, top, game changers, new")
    p.add_argument("--all", action="store_true", help="Show every card list (creatures, lands, ...)")
    p.add_argument("--sort", choices=["edhrec", "synergy", "inclusion"], default="edhrec",
                   help="edhrec keeps EDHREC's order per list; synergy/inclusion merge the lists and re-rank")
    p.add_argument("--deck", help="Decklist file ('-' for stdin): leave out cards the deck already has")
    p.add_argument("--average", action="store_true",
                   help="Print EDHREC's average deck as a decklist (check it with `deck`)")
    p.add_argument("--limit", type=int, default=15, help="Cards per list (default 15)")
    p.set_defaults(func=lambda conn, args: cmd_edhrec(conn, args, ctx))


def _canonical(conn, ctx, name: str) -> str:
    """Fix the user's spelling with the offline database when it is available."""
    if conn is None:
        return name
    try:
        return ctx.resolve_name(conn, name)
    except ctx.UsageError:
        return name


def _not_commander_legal(conn, names: list[str]) -> set[str]:
    """Names (of those given) that the offline data says are banned or not legal in Commander."""
    if conn is None or not names:
        return set()
    marks = ",".join("?" * len(names))
    legal = {r[0] for r in conn.execute(
        f"SELECT name FROM legalities WHERE format = 'commander' AND status = 'Legal' AND name IN ({marks})",
        names)}
    known = {r[0] for r in conn.execute(f"SELECT name FROM card_names WHERE name IN ({marks})", names)}
    return known - legal


def _fmt_card(c: dict, flagged: set[str]) -> str:
    bits = []
    if c["inclusion_pct"] is not None:
        bits.append(f"{c['inclusion_pct']:g}% of {c['potential_decks']} decks")
    if c["synergy_pct"] is not None:
        bits.append(f"{c['synergy_pct']:+g}% synergy")
    flag = "  [not legal in Commander per offline data]" if c["name"] in flagged else ""
    return f"  {c['name']}" + (f"  ({', '.join(bits)})" if bits else "") + flag


def cmd_edhrec(conn, args, ctx) -> None:
    names = [_canonical(conn, ctx, " ".join(args.commander))]
    if args.partner:
        names.append(_canonical(conn, ctx, args.partner))

    if args.average:
        deck = average_deck(names, args.budget)
        lines = [f"// EDHREC average deck for {deck['commander']}: {deck['url']}", "Commander"]
        lines += [f"1 {n}" for n in names]
        lines.append("")
        lines.append("Deck")
        lines += [f"{q} {n}" for q, n in deck["cards"] if n not in names]
        source = source_line(EDHREC_SITE, deck["url"])
        lines.append("// " + source)
        ctx.emit(args, dict(deck, source=source), "\n".join(lines))
        return

    page = commander_page(names, args.theme, args.budget)

    owned = set()
    if args.deck:
        text = sys.stdin.read() if args.deck == "-" else Path(args.deck).read_text(encoding="utf-8")
        main, side, commanders = ctx.parse_deck(text, blank_line_sideboard=False)
        owned = {_canonical(conn, ctx, n).lower() for n in list(main) + list(side) + list(commanders)}

    wanted = None if args.all else set(args.category or DEFAULT_CATEGORIES)
    lists = [cl for cl in page["lists"] if wanted is None or cl["tag"] in wanted]
    for cl in lists:
        cl["cards"] = [c for c in cl["cards"] if c["name"] and c["name"].lower() not in owned]

    if args.sort != "edhrec":
        # Merge every chosen list into one ranking, keeping each card once.
        seen, merged = set(), []
        for cl in lists:
            for c in cl["cards"]:
                if c["name"] not in seen:
                    seen.add(c["name"])
                    merged.append(c)
        key = "synergy_pct" if args.sort == "synergy" else "inclusion_pct"
        merged.sort(key=lambda c: c[key] if c[key] is not None else -1e9, reverse=True)
        lists = [{"tag": args.sort, "header": f"By {args.sort}", "cards": merged}]

    for cl in lists:
        cl["cards"] = cl["cards"][: args.limit]
    flagged = _not_commander_legal(conn, sorted({c["name"] for cl in lists for c in cl["cards"]}))
    for cl in lists:
        for c in cl["cards"]:
            c["commander_legal"] = c["name"] not in flagged if conn is not None else None

    source = source_line(EDHREC_SITE, page["url"])
    result = dict(page, lists=lists, source=source)
    head = f"EDHREC: {page['commander']}"
    if page["theme"]:
        head += f", theme {page['theme']}"
    if page["budget"]:
        head += f" ({page['budget']})"
    if page["num_decks"]:
        head += f" — {page['num_decks']} decks"
    lines = [head, page["url"]]
    if args.deck:
        lines.append("(cards already in the deck are left out)")
    for cl in lists:
        if not cl["cards"]:
            continue
        lines.append(f"{cl['header']}:")
        lines += [_fmt_card(c, flagged) for c in cl["cards"]]
    if page["themes"]:
        top = sorted(page["themes"], key=lambda t: -(t["decks"] or 0))[:10]
        lines.append("Themes (use --theme SLUG): " + ", ".join(
            f"{t['name']} [{t['slug']}]" + (f" {t['decks']}" if t["decks"] else "") for t in top))
    lines.append(source)
    ctx.emit(args, result, "\n".join(lines))
