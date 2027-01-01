"""Optional online lookups for data the offline MTGJSON database does not have.

Two free public APIs, both called with the standard library only (urllib):

* Scryfall (https://scryfall.com/docs/api): full Scryfall search syntax,
  including community function tags (``otag:ramp``, ``otag:sacrifice-outlet``),
  plus daily prices and card image links.
* Commander Spellbook (https://commanderspellbook.com): known combos for a
  card, and the combos a decklist contains or is one card away from.

Every response is cached on disk (default 24 hours) so repeat questions do not
hit the APIs again, and requests are spaced out to respect Scryfall's rate
guidance. When the sandbox has no network, every call raises OnlineError with a
message that explains how to enable access, so the caller can fall back to the
offline commands.

mtg.py imports this module and exposes it as the `scryfall`, `price`, and
`combos` commands.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset import ALLOW_NETWORK, home_cache  # noqa: E402

SCRYFALL_API = "https://api.scryfall.com"
SPELLBOOK_API = "https://backend.commanderspellbook.com"
SPELLBOOK_SITE = "https://commanderspellbook.com"
SCRYFALL_SITE = "https://scryfall.com"


def scryfall_search_url(query: str) -> str:
    """The scryfall.com page that shows the same search, for citing in answers."""
    return f"{SCRYFALL_SITE}/search?{urllib.parse.urlencode({'q': query})}"


def source_line(site: str, page: str | None = None) -> str:
    """'Source: <homepage>' plus the exact page when there is one."""
    return f"Source: {site}" + (f" ({page})" if page else "")

# Scryfall asks every client to send a User-Agent and an Accept header.
# A generic client name is used on purpose: no user details leave the sandbox.
HEADERS = {
    "User-Agent": "mtg-skill/1.0 (agent skill)",
    "Accept": "application/json;q=0.9,*/*;q=0.8",
}

TIMEOUT_SECONDS = 20
# Scryfall allows about 10 requests/second in general and 2/second for search
# and named lookups. Half a second between any two calls keeps us under both.
MIN_INTERVAL_SECONDS = 0.5
DEFAULT_TTL_SECONDS = 24 * 3600  # Scryfall prices update once a day

NETWORK_HELP = (
    "This sandbox could not reach {host}. Online lookups need network access. "
    + ALLOW_NETWORK +
    " If hosts are limited, allow api.scryfall.com and backend.commanderspellbook.com "
    "(api2.moxfield.com or archidekt.com for deck links). Until then, "
    "use the offline commands (card, search, deck) and say that live data "
    "(prices, Scryfall tags, combos) was not available."
)


class OnlineError(Exception):
    """Raised for any failed online lookup. The message is meant for the user."""


# ------------------------------------------------------------------------ cache

def cache_dir() -> Path:
    base = os.environ.get("MTG_CACHE_DIR")
    if base:
        return Path(base) / "http"
    try:
        return Path(tempfile.gettempdir()) / "mtg-skill" / "http"
    except OSError:  # no writable temp folder (read-only sandbox); writes here are best effort
        return home_cache() / "http"


def ttl_seconds() -> int:
    raw = os.environ.get("MTG_ONLINE_TTL")
    return int(raw) if raw and raw.isdigit() else DEFAULT_TTL_SECONDS


def _cache_path(method: str, url: str, body: bytes | None) -> Path:
    key = hashlib.sha256(method.encode() + b" " + url.encode() + b"\n" + (body or b"")).hexdigest()
    return cache_dir() / f"{key}.json"


def _read_cache(path: Path):
    try:
        if time.time() - path.stat().st_mtime > ttl_seconds():
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_cache(path: Path, data) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".partial")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except OSError:
        pass  # caching is best effort


# -------------------------------------------------------------------- transport

def _throttle() -> None:
    """Wait so that two requests (even from separate runs) are spaced out.

    Each CLI call is a new process, so the last request time is kept in a
    small file in the cache folder rather than in memory.
    """
    stamp = cache_dir() / "last_request"
    try:
        wait = MIN_INTERVAL_SECONDS - (time.time() - stamp.stat().st_mtime)
        if wait > 0:
            time.sleep(wait)
    except OSError:
        pass
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
    except OSError:
        pass


def _urlopen(request: urllib.request.Request):
    """Seam for tests: they replace this function to fake HTTP responses."""
    return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)


def request_json(url: str, data=None, *, use_cache: bool = True, not_found_ok: bool = False):
    """GET (or POST when ``data`` is given) a JSON API and return the parsed body.

    Returns None for a 404 when ``not_found_ok`` is set (Scryfall uses 404 for
    "no cards matched"). Raises OnlineError for everything else that fails.
    """
    body = json.dumps(data).encode("utf-8") if data is not None else None
    method = "POST" if body is not None else "GET"
    path = _cache_path(method, url, body)
    if use_cache:
        cached = _read_cache(path)
        if cached is not None:
            return cached.get("body")

    headers = dict(HEADERS)
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    host = urllib.parse.urlsplit(url).hostname or url
    _throttle()
    try:
        with _urlopen(request) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = _error_detail(e)
        if e.code == 404 and not_found_ok:
            _write_cache(path, {"body": None})
            return None
        if e.code == 429:
            raise OnlineError(f"{host} is rate limiting requests (HTTP 429). Wait a minute and try again.")
        if e.code in (403, 407) and not detail:
            # A bare 403 usually comes from the sandbox's egress proxy, not the API.
            raise OnlineError(NETWORK_HELP.format(host=host))
        raise OnlineError(f"{host} returned HTTP {e.code}" + (f": {detail}" if detail else ""))
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise OnlineError(NETWORK_HELP.format(host=host) + f" (error: {reason})")
    except ValueError:
        raise OnlineError(f"{host} sent a response that is not JSON")
    _write_cache(path, {"body": parsed})
    return parsed


def _error_detail(err: urllib.error.HTTPError) -> str:
    """Pull the human-readable message out of an API error body, if any."""
    try:
        payload = json.loads(err.read().decode("utf-8"))
    except Exception:
        return ""
    if isinstance(payload, dict):
        return str(payload.get("details") or payload.get("detail") or payload.get("message") or "")
    return ""


# --------------------------------------------------------------------- scryfall

SCRYFALL_ORDERS = ("edhrec", "name", "cmc", "usd", "eur", "tix", "released", "rarity", "power", "penny")


def _slim_card(c: dict) -> dict:
    """Keep the fields the agent needs from a Scryfall card object."""
    faces = c.get("card_faces") or []
    images = c.get("image_uris") or (faces[0].get("image_uris") if faces and faces[0].get("image_uris") else {}) or {}
    text = c.get("oracle_text")
    if text is None and faces:
        text = "\n----\n".join(f.get("oracle_text", "") for f in faces)
    return {
        "name": c.get("name"),
        "mana_cost": c.get("mana_cost") or " // ".join(f.get("mana_cost", "") for f in faces) or None,
        "type_line": c.get("type_line"),
        "oracle_text": text,
        "color_identity": "".join(c.get("color_identity") or []),
        "set": (c.get("set") or "").upper(),
        "set_name": c.get("set_name"),
        "collector_number": c.get("collector_number"),
        "rarity": c.get("rarity"),
        "edhrec_rank": c.get("edhrec_rank"),
        "prices": {k: v for k, v in (c.get("prices") or {}).items() if v},
        "image": images.get("normal") or images.get("large"),
        "scryfall_uri": c.get("scryfall_uri"),
        "purchase_uris": c.get("purchase_uris") or {},
    }


def scryfall_search(query: str, order: str = "edhrec", limit: int = 25, unique: str = "cards") -> dict:
    """Run a Scryfall search. Returns {"total": N, "cards": [slim cards]}.

    Fetches at most a few pages (175 cards each) to stay light on the API.
    """
    params = urllib.parse.urlencode({"q": query, "order": order, "unique": unique})
    url = f"{SCRYFALL_API}/cards/search?{params}"
    cards, total = [], 0
    pages = 0
    while url and len(cards) < limit and pages < 3:
        page = request_json(url, not_found_ok=True)
        pages += 1
        if page is None:  # 404 = no matches
            break
        total = page.get("total_cards", total)
        cards += [_slim_card(c) for c in page.get("data", [])]
        url = page.get("next_page") if page.get("has_more") else None
    return {"query": query, "total": total, "cards": cards[:limit], "url": scryfall_search_url(query)}


def scryfall_card(name: str, set_code: str | None = None) -> dict:
    """Look up one card by (fuzzy) name, optionally a specific set's printing."""
    params = {"fuzzy": name}
    if set_code:
        params["set"] = set_code.lower()
    card = request_json(f"{SCRYFALL_API}/cards/named?{urllib.parse.urlencode(params)}", not_found_ok=True)
    if card is None:
        raise OnlineError(f"Scryfall found no card named {name!r}" + (f" in set {set_code}" if set_code else ""))
    return _slim_card(card)


# Scryfall's /cards/collection takes at most 75 identifiers per request.
COLLECTION_BATCH = 75


def scryfall_prices(names: list) -> dict:
    """Prices for many cards at once: {"cards": {name: slim card}, "not_found": [names]}.

    Uses Scryfall's /cards/collection endpoint (one POST per 75 names), so a
    whole decklist costs a couple of requests instead of one per card. The
    printing Scryfall returns is its default one, so prices are typical, not
    the cheapest printing.
    """
    found, not_found = {}, []
    unique = list(dict.fromkeys(n for n in names if n))
    for i in range(0, len(unique), COLLECTION_BATCH):
        batch = unique[i:i + COLLECTION_BATCH]
        page = request_json(f"{SCRYFALL_API}/cards/collection",
                            data={"identifiers": [{"name": n} for n in batch]}) or {}
        by_lower = {n.lower(): n for n in batch}
        for c in page.get("data") or []:
            slim = _slim_card(c)
            # Map the answer back to the name we asked for. Scryfall answers a
            # face name ("Fire") with the full name ("Fire // Ice").
            full = (c.get("name") or "")
            faces = [f.get("name", "") for f in c.get("card_faces") or []]
            key = by_lower.get(full.lower()) or next(
                (by_lower[f.lower()] for f in faces if f.lower() in by_lower), full)
            found[key] = slim
        not_found += [x.get("name") for x in page.get("not_found") or [] if x.get("name")]
    return {"cards": found, "not_found": not_found}


def usd(card: dict):
    """A card's USD price as a float (non-foil, else foil, else etched), or None."""
    prices = (card or {}).get("prices") or {}
    for key in ("usd", "usd_foil", "usd_etched"):
        try:
            return float(prices[key])
        except (KeyError, TypeError, ValueError):
            continue
    return None


# ---------------------------------------------------------- commander spellbook

def _slim_variant(v: dict) -> dict:
    """Keep the fields the agent needs from a Commander Spellbook variant."""
    return {
        "id": v.get("id"),
        "cards": [u.get("card", {}).get("name") for u in v.get("uses") or []],
        "also_requires": [r.get("template", {}).get("name") for r in v.get("requires") or []],
        "produces": [p.get("feature", {}).get("name") for p in v.get("produces") or []],
        "identity": v.get("identity"),
        "mana_needed": v.get("manaNeeded") or "",
        "prerequisites": "\n".join(x for x in (v.get("easyPrerequisites"), v.get("notablePrerequisites")) if x),
        "steps": v.get("description") or "",
        "popularity": v.get("popularity"),
        "bracket": v.get("bracketTag"),
        "url": f"{SPELLBOOK_SITE}/combo/{v.get('id')}/" if v.get("id") else None,
    }


def spellbook_search(query: str, limit: int = 10) -> dict:
    """Search combos with Spellbook syntax, e.g. card:"Sol Ring" or coloridentity:bg."""
    params = urllib.parse.urlencode({"q": query, "limit": limit, "ordering": "-popularity"})
    page = request_json(f"{SPELLBOOK_API}/variants/?{params}") or {}
    return {
        "query": query,
        "total": page.get("count", 0),
        "combos": [_slim_variant(v) for v in page.get("results") or []],
    }


def spellbook_find_my_combos(main: dict, commanders: dict, limit: int = 20) -> dict:
    """Combos in a deck (``included``) and one card away (``almost_included``).

    ``main`` and ``commanders`` map card name -> quantity.
    """
    body = {
        "main": [{"card": n, "quantity": q} for n, q in main.items()],
        "commanders": [{"card": n, "quantity": q} for n, q in commanders.items()],
    }
    page = request_json(f"{SPELLBOOK_API}/find-my-combos?limit={int(limit)}", data=body) or {}
    results = page.get("results") or {}
    in_deck = set(main) | set(commanders)
    almost = []
    for v in results.get("almostIncluded") or []:
        slim = _slim_variant(v)
        slim["missing"] = [c for c in slim["cards"] if c not in in_deck]
        almost.append(slim)
    return {
        "identity": results.get("identity"),
        "included": [_slim_variant(v) for v in results.get("included") or []],
        "almost_included": almost,
        "almost_with_more_colors": len(results.get("almostIncludedByAddingColors") or []),
    }
