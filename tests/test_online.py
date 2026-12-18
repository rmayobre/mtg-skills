"""Tests for the online lookups (Scryfall, Commander Spellbook) with faked HTTP.

No network is used: online._urlopen is replaced with a fake that records each
request and returns canned JSON.

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "mtg" / "scripts"))

import build_db  # noqa: E402
import mtg  # noqa: E402
import online  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"

SOL_RING = {
    "object": "card", "name": "Sol Ring", "mana_cost": "{1}", "type_line": "Artifact",
    "oracle_text": "{T}: Add {C}{C}.", "color_identity": [], "set": "c21",
    "set_name": "Commander 2021", "collector_number": "263", "rarity": "uncommon",
    "edhrec_rank": 1, "prices": {"usd": "1.50", "usd_foil": None, "eur": "1.20", "tix": "0.10"},
    "image_uris": {"normal": "https://cards.scryfall.io/normal/sol.jpg"},
    "scryfall_uri": "https://scryfall.com/card/c21/263/sol-ring",
    "purchase_uris": {"tcgplayer": "https://tcgplayer.example/sol"},
}
FIRE_ICE = {
    "object": "card", "name": "Fire // Ice", "type_line": "Instant // Instant",
    "color_identity": ["R", "U"], "set": "mh2", "prices": {"usd": "0.25"},
    "card_faces": [
        {"name": "Fire", "mana_cost": "{1}{R}", "oracle_text": "Fire deals 2 damage divided as you choose.",
         "image_uris": {"normal": "https://cards.scryfall.io/normal/fire.jpg"}},
        {"name": "Ice", "mana_cost": "{1}{U}", "oracle_text": "Tap target permanent.\nDraw a card."},
    ],
}


def variant(vid, cards, produces, identity="C", requires=()):
    return {
        "id": vid, "status": "OK", "identity": identity, "manaNeeded": "{2}",
        "uses": [{"card": {"name": c}, "quantity": 1} for c in cards],
        "requires": [{"template": {"name": t}} for t in requires],
        "produces": [{"feature": {"name": p}, "quantity": 1} for p in produces],
        "easyPrerequisites": "All permanents on the battlefield.", "notablePrerequisites": "",
        "description": "Tap and untap.", "popularity": 1234, "bracketTag": "S",
    }


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FakeHTTP:
    """Replaces online._urlopen. `routes` maps a URL path to a JSON body or an exception."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        path = urllib.parse.urlsplit(request.full_url).path
        result = self.routes[path]
        if callable(result):
            result = result(request)
        if isinstance(result, Exception):
            raise result
        return FakeResponse(json.dumps(result).encode("utf-8"))


def http_error(url, code, body=b""):
    return urllib.error.HTTPError(url, code, "error", {}, io.BytesIO(body))


class OnlineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dbdir = tempfile.TemporaryDirectory()
        cls.db = Path(cls.dbdir.name) / "en.sqlite"
        build_db.build(build_db.load_json(FIXTURE), ["English"], cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.dbdir.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["MTG_CACHE_DIR"] = self.tmp.name
        self._orig = (online._urlopen, online.MIN_INTERVAL_SECONDS)
        online.MIN_INTERVAL_SECONDS = 0

    def tearDown(self):
        online._urlopen, online.MIN_INTERVAL_SECONDS = self._orig
        del os.environ["MTG_CACHE_DIR"]
        self.tmp.cleanup()

    def fake(self, routes) -> FakeHTTP:
        fake = FakeHTTP(routes)
        online._urlopen = fake
        return fake

    def run_cli(self, *args, db=True):
        out, err = io.StringIO(), io.StringIO()
        argv = [*args] + (["--db", str(self.db)] if db else ["--db", str(Path(self.tmp.name) / "missing.sqlite")])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mtg.main(argv)
        return code, out.getvalue(), err.getvalue()

    # ------------------------------------------------------------- scryfall

    def test_scryfall_search_sends_headers_and_query(self):
        fake = self.fake({"/cards/search": {"total_cards": 2, "has_more": False, "data": [SOL_RING, FIRE_ICE]}})
        code, out, _ = self.run_cli("scryfall", "otag:ramp", "id<=c", "--json")
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual([c["name"] for c in result["cards"]], ["Sol Ring", "Fire // Ice"])
        self.assertEqual(result["cards"][0]["prices"], {"usd": "1.50", "eur": "1.20", "tix": "0.10"})
        # double-faced card: text and image come from the faces
        self.assertIn("Draw a card.", result["cards"][1]["oracle_text"])
        self.assertEqual(result["cards"][1]["mana_cost"], "{1}{R} // {1}{U}")
        self.assertEqual(result["cards"][1]["image"], "https://cards.scryfall.io/normal/fire.jpg")
        req = fake.requests[0]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
        self.assertEqual(query["q"], ["otag:ramp id<=c"])
        self.assertEqual(query["order"], ["edhrec"])
        self.assertTrue(result["source"].startswith("Source: Scryfall (https://scryfall.com) — https://scryfall.com/search?q=otag%3Aramp"))
        self.assertTrue(req.get_header("User-agent"))
        self.assertIn("application/json", req.get_header("Accept"))

    def test_scryfall_follows_pages_up_to_limit(self):
        def page(request):
            if "page=2" in request.full_url:
                return {"total_cards": 2, "has_more": False, "data": [FIRE_ICE]}
            return {"total_cards": 2, "has_more": True,
                    "next_page": "https://api.scryfall.com/cards/search?q=x&page=2", "data": [SOL_RING]}
        fake = self.fake({"/cards/search": page})
        result = online.scryfall_search("x", limit=5)
        self.assertEqual(len(result["cards"]), 2)
        self.assertEqual(len(fake.requests), 2)

    def test_scryfall_no_matches_is_not_an_error(self):
        url = "https://api.scryfall.com/cards/search"
        self.fake({"/cards/search": http_error(url, 404, b'{"details": "Your query didn\'t match any cards."}')})
        code, out, _ = self.run_cli("scryfall", "otag:nonsense")
        self.assertEqual(code, 0)
        self.assertIn("no cards matched", out)

    def test_responses_are_cached(self):
        fake = self.fake({"/cards/named": SOL_RING})
        for _ in range(2):
            code, out, _ = self.run_cli("price", "sol", "ring")
            self.assertEqual(code, 0)
            self.assertIn("$1.50", out)
            self.assertIn("https://cards.scryfall.io/normal/sol.jpg", out)
            self.assertIn("Source: Scryfall (https://scryfall.com) — https://scryfall.com/card/c21/263/sol-ring", out)
        self.assertEqual(len(fake.requests), 1)

    def test_price_works_without_database(self):
        self.fake({"/cards/named": SOL_RING})
        code, out, _ = self.run_cli("price", "Sol Ring", "--json", db=False)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["set"], "C21")

    def test_no_network_explains_how_to_enable_it(self):
        self.fake({"/cards/named": urllib.error.URLError("Name or service not known")})
        code, out, err = self.run_cli("price", "Sol Ring")
        self.assertEqual(code, 3)
        self.assertIn("api.scryfall.com", err)
        self.assertIn("network access", err)

    def test_proxy_403_is_reported_as_network_block(self):
        self.fake({"/cards/named": http_error("https://api.scryfall.com/cards/named", 403)})
        code, _, err = self.run_cli("price", "Sol Ring")
        self.assertEqual(code, 3)
        self.assertIn("network access", err)

    def test_rate_limit_message(self):
        self.fake({"/cards/named": http_error("https://api.scryfall.com/cards/named", 429)})
        code, _, err = self.run_cli("price", "Sol Ring")
        self.assertEqual(code, 3)
        self.assertIn("429", err)

    # ---------------------------------------------------- commander spellbook

    def test_combos_for_card(self):
        fake = self.fake({"/variants/": {"count": 1, "results": [
            variant("1-2", ["Sol Ring", "Atraxa, Grand Unifier"], ["Infinite colorless mana"], "WUBG",
                    requires=["An untapper"])]}})
        code, out, _ = self.run_cli("combos", "--card", "Sol Ring", "--identity", "wubg")
        self.assertEqual(code, 0, out)
        self.assertIn("Sol Ring + Atraxa, Grand Unifier + [An untapper]", out)
        self.assertIn("Infinite colorless mana", out)
        self.assertIn("https://commanderspellbook.com/combo/1-2/", out)
        self.assertIn("Source: Commander Spellbook (https://commanderspellbook.com) — "
                      "https://commanderspellbook.com/search/?q=card%3A%22Sol+Ring%22", out)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.requests[0].full_url).query)
        self.assertEqual(query["q"], ['card:"Sol Ring" coloridentity<=wubg'])

    def test_combos_for_deck_posts_canonical_names(self):
        fake = self.fake({"/find-my-combos": {"results": {
            "identity": "WUBG",
            "included": [variant("1", ["Sol Ring", "Relentless Rats"], ["Win the game"])],
            "almostIncluded": [variant("2", ["Sol Ring", "Black Lotus"], ["Infinite mana"])],
            "almostIncludedByAddingColors": [variant("3", ["Sol Ring", "Lightning Bolt"], ["x"], "R")],
        }}})
        deck = Path(self.tmp.name) / "deck.txt"
        deck.write_text("Commander\n1 Atraxa, Grand Unifier\n\nDeck\n1 sol ring\n20 Relentless Rats\n", encoding="utf-8")
        code, out, _ = self.run_cli("combos", "--deck", str(deck), "--json")
        self.assertEqual(code, 0, out)
        result = json.loads(out)
        self.assertEqual(result["included"][0]["produces"], ["Win the game"])
        self.assertEqual(result["almost_included"][0]["missing"], ["Black Lotus"])
        self.assertEqual(result["almost_with_more_colors"], 1)
        self.assertIn("https://commanderspellbook.com/find-my-combos/", result["source"])
        req = fake.requests[0]
        self.assertEqual(req.get_method(), "POST")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["commanders"], [{"card": "Atraxa, Grand Unifier", "quantity": 1}])
        self.assertIn({"card": "Sol Ring", "quantity": 1}, body["main"])  # typo-cased name fixed by the DB

    def test_combos_needs_an_input(self):
        code, _, err = self.run_cli("combos")
        self.assertEqual(code, 2)
        self.assertIn("--card", err)


if __name__ == "__main__":
    unittest.main()
