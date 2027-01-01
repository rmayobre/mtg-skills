"""Tests for collection tracking and budget swaps.

The collection is written to a temp file ($MTG_COLLECTION). Online parts
(prices, Scryfall searches) use the faked HTTP from test_online; no network.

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
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import budget  # noqa: E402
import build_db  # noqa: E402
import collection as coll  # noqa: E402
import mtg  # noqa: E402
import online  # noqa: E402
from test_online import SOL_RING, FakeHTTP, http_error  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"

MANABOX = (
    "Name,Set code,Set name,Collector number,Foil,Rarity,Quantity,ManaBox ID,Scryfall ID,"
    "Purchase price,Misprint,Altered,Condition,Language,Purchase price currency\n"
    "Sol Ring,LEA,Limited Edition Alpha,270,normal,uncommon,2,1,abc,1.0,false,false,near_mint,en,USD\n"
    "Lightning Bolt,2X2,Double Masters 2022,117,foil,common,3,2,def,1.0,false,false,near_mint,en,USD\n"
    "Fire // Ice,APC,Apocalypse,128,normal,uncommon,1,3,ghi,1.0,false,false,near_mint,en,USD\n"
    "\"Atraxa, Grand Unifier\",ONE,Phyrexia: All Will Be One,196,normal,mythic,1,4,jkl,1.0,false,false,near_mint,en,USD\n"
    "Not A Real Card,XXX,Nowhere,1,normal,common,1,5,mno,1.0,false,false,near_mint,en,USD\n"
)
DECKBOX = (
    "Count,Tradelist Count,Name,Edition,Edition Code,Card Number,Condition,Language,Foil,Signed\n"
    "4,0,Relentless Rats,Phyrexia: All Will Be One,ONE,1,Near Mint,English,foil,\n"
    "1,0,Lightning Bolt,Limited Edition Alpha,LEA,161,Near Mint,English,,\n"
)
MOXFIELD_SEMICOLON = (
    "\"Count\";\"Name\";\"Edition\";\"Foil\"\n"
    "\"2\";\"Ice\";\"apc\";\"\"\n"
)


def card(name, usd, identity="", type_line="Artifact", text="", mana_cost="{2}"):
    return {"object": "card", "name": name, "type_line": type_line, "oracle_text": text,
            "mana_cost": mana_cost, "color_identity": list(identity), "prices": {"usd": usd}}


class ParseTests(unittest.TestCase):
    def test_manabox_csv(self):
        rows = coll.parse(MANABOX)
        self.assertEqual(len(rows), 5)
        bolt = rows[1]
        self.assertEqual((bolt["name"], bolt["qty"], bolt["foil"], bolt["set"], bolt["number"]),
                         ("Lightning Bolt", 3, True, "2X2", "117"))
        self.assertEqual(rows[3]["name"], "Atraxa, Grand Unifier")

    def test_deckbox_prefers_edition_code(self):
        rows = coll.parse(DECKBOX)
        self.assertEqual(rows[0]["set"], "ONE")
        self.assertTrue(rows[0]["foil"])
        self.assertFalse(rows[1]["foil"])

    def test_semicolon_csv(self):
        rows = coll.parse(MOXFIELD_SEMICOLON)
        self.assertEqual(rows, [{"name": "Ice", "qty": 2, "foil": False, "set": "APC", "number": None}])

    def test_plain_list(self):
        rows = coll.parse("Deck\n4x Lightning Bolt\nSol Ring (LEA) 270 *F*\n// comment\nForest\n")
        self.assertEqual([(r["name"], r["qty"], r["foil"], r["set"]) for r in rows],
                         [("Lightning Bolt", 4, False, None), ("Sol Ring", 1, True, "LEA"), ("Forest", 1, False, None)])

    def test_csv_without_name_column_is_an_error(self):
        with self.assertRaises(coll.CollectionError):
            coll.parse_csv("Qty,Set\n1,LEA\n")

    def test_missing_ignores_basics(self):
        short = coll.missing({"Sol Ring": 1, "Forest": 10, "Lightning Bolt": 4},
                             {"Lightning Bolt": 1}, ignore={"Forest"})
        self.assertEqual(short, {"Sol Ring": {"need": 1, "own": 0, "short": 1},
                                 "Lightning Bolt": {"need": 4, "own": 1, "short": 3}})


class BudgetRoleTests(unittest.TestCase):
    def test_roles(self):
        self.assertEqual(budget.roles("{T}: Add {C}{C}.", "Artifact"), ["mana-rock"])
        self.assertEqual(budget.roles("{T}: Add {G}.", "Creature — Elf Druid"), ["mana-dork"])
        self.assertEqual(budget.roles("Counter target spell.", "Instant"), ["counterspell"])
        self.assertEqual(budget.roles("Destroy all creatures.", "Sorcery"), ["board-wipe"])
        self.assertEqual(budget.roles("Lightning Bolt deals 3 damage to any target.", "Instant"), ["removal"])
        self.assertEqual(budget.roles(
            "Search your library for a basic land card, put it onto the battlefield tapped, then shuffle.",
            "Sorcery"), ["ramp"])
        self.assertEqual(budget.roles("Search your library for a card, put it into your hand.", "Sorcery"), ["tutor"])
        self.assertEqual(budget.roles("Draw two cards.", "Sorcery"), ["card-draw"])
        self.assertEqual(budget.roles("Flying", "Creature"), [])

    def test_swap_query(self):
        self.assertEqual(
            budget.swap_query("Sol Ring", "mana-rock", identity="", fmt="Commander", max_usd=1.5, max_mv=2),
            'otag:mana-rock -!"Sol Ring" id<=c f:commander usd<1.50 mv<=2')
        self.assertEqual(budget.swap_query("X", "card-draw"), '(otag:card-draw or otag:draw) -!"X"')
        self.assertEqual(budget.swap_query("X", "lifegain-matters"), 'otag:lifegain-matters -!"X"')


class CollectionCliTests(unittest.TestCase):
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
        self.env = {k: os.environ.get(k) for k in ("MTG_COLLECTION", "MTG_CACHE_DIR", "MTG_AUTO_UPDATE")}
        os.environ["MTG_COLLECTION"] = str(Path(self.tmp.name) / "collection.json")
        os.environ["MTG_CACHE_DIR"] = self.tmp.name
        os.environ["MTG_AUTO_UPDATE"] = "0"
        self._orig = (online._urlopen, online.MIN_INTERVAL_SECONDS)
        online.MIN_INTERVAL_SECONDS = 0
        online._urlopen = FakeHTTP({})  # any unexpected request fails loudly (KeyError)

    def tearDown(self):
        online._urlopen, online.MIN_INTERVAL_SECONDS = self._orig
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def write(self, name, text) -> str:
        p = Path(self.tmp.name) / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mtg.main([*args, "--db", str(self.db)])
        return code, out.getvalue(), err.getvalue()

    def fake(self, routes) -> FakeHTTP:
        fake = FakeHTTP(routes)
        online._urlopen = fake
        return fake

    def import_manabox(self):
        code, out, err = self.run_cli("collection", "import", self.write("mb.csv", MANABOX))
        self.assertEqual(code, 0, err)
        return out

    def test_import_status_and_unresolved(self):
        out = self.import_manabox()
        self.assertIn("Imported 7 cards (4 unique)", out)
        self.assertIn("Not A Real Card", out)
        stored = json.loads(Path(os.environ["MTG_COLLECTION"]).read_text(encoding="utf-8"))
        self.assertEqual(stored["cards"]["Lightning Bolt"], {"qty": 3, "foil": 3, "sets": ["2X2"]})
        self.assertEqual(stored["unresolved"], {"Not A Real Card": 1})
        code, out, _ = self.run_cli("collection", "status")
        self.assertIn("7 cards, 4 unique, 3 foil", out)

    def test_import_adds_and_replace_resets(self):
        self.import_manabox()
        self.run_cli("collection", "import", self.write("db.csv", DECKBOX))
        self.run_cli("collection", "import", self.write("mx.csv", MOXFIELD_SEMICOLON))
        code, out, _ = self.run_cli("collection", "have", "lightning bolt", "Fire // Ice", "Relentless Rats")
        self.assertIn("Lightning Bolt: 4 owned (3 foil)", out)
        self.assertIn("Fire // Ice: 3 owned", out)  # "Ice" face name resolved to the full card
        self.assertIn("Relentless Rats: 4 owned (4 foil)", out)
        self.run_cli("collection", "import", self.write("db.csv", DECKBOX), "--replace")
        code, out, _ = self.run_cli("collection", "export")
        self.assertEqual(out.split("\n")[:2], ["1 Lightning Bolt", "4 Relentless Rats"])

    def test_no_collection_message(self):
        code, _, err = self.run_cli("search", "--owned")
        self.assertEqual(code, 2)
        self.assertIn("collection import", err)

    def test_search_owned(self):
        self.import_manabox()
        code, out, _ = self.run_cli("search", "--owned", "--json")
        names = {r["name"] for r in json.loads(out)}
        self.assertEqual(names, {"Sol Ring", "Lightning Bolt", "Fire // Ice", "Atraxa, Grand Unifier"})
        code, out, _ = self.run_cli("search", "--owned", "--identity", "<=R", "--json")
        self.assertEqual({r["name"] for r in json.loads(out)}, {"Sol Ring", "Lightning Bolt"})

    def test_commanders(self):
        self.import_manabox()
        code, out, _ = self.run_cli("collection", "commanders", "--json")
        result = json.loads(out)
        self.assertEqual([r["commander"] for r in result], ["Atraxa, Grand Unifier"])
        self.assertEqual(result[0]["owned_nonland"], 1)  # Sol Ring fits WUBG; Bolt and Fire // Ice are red

    def test_missing_with_prices(self):
        self.import_manabox()
        fake = self.fake({"/cards/collection": {"data": [
            card("Black Lotus", "25000.00"),
            card("Relentless Rats", "0.30", "B", "Creature — Rat"),
        ], "not_found": []}})
        deck = self.write("deck.txt", "Commander\n1 Atraxa, Grand Unifier\n\nDeck\n1 Sol Ring\n"
                                      "1 Black Lotus\n20 Relentless Rats\n10 Forest\n")
        code, out, err = self.run_cli("collection", "missing", deck, "--prices", "--json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["deck_cards"], 33)
        self.assertEqual(result["owned_cards"], 12)  # Atraxa, Sol Ring, 10 basics
        self.assertEqual([m["name"] for m in result["missing"]], ["Black Lotus", "Relentless Rats"])
        self.assertEqual(result["missing"][1]["usd"], 6.0)
        self.assertEqual(result["usd_total"], 25006.0)
        self.assertEqual(result["source"], "https://scryfall.com")
        body = json.loads(fake.requests[0].data.decode("utf-8"))
        self.assertEqual(sorted(i["name"] for i in body["identifiers"]), ["Black Lotus", "Relentless Rats"])

    def test_read_only_home_explains(self):
        blocker = Path(self.tmp.name) / "a-file"  # a file where the folder should be
        blocker.write_text("", encoding="utf-8")
        with mock.patch.dict(os.environ, {"MTG_COLLECTION": str(blocker / "collection.json")}):
            with self.assertRaises(coll.CollectionError) as caught:
                coll.save(coll.empty())
        self.assertIn("Could not save the collection", str(caught.exception))
        self.assertIn("MTG_COLLECTION", str(caught.exception))

    def test_missing_without_network_still_lists_cards(self):
        self.import_manabox()
        self.fake({"/cards/collection": OSError("no route to host")})
        deck = self.write("deck.txt", "1 Sol Ring\n1 Black Lotus\n")
        code, out, err = self.run_cli("collection", "missing", deck, "--prices")
        self.assertEqual(code, 3)
        self.assertIn("1 Black Lotus", out)
        self.assertIn("online lookup failed", err)

    def test_clear(self):
        self.import_manabox()
        code, out, _ = self.run_cli("collection", "clear")
        self.assertIn("Deleted", out)
        self.assertFalse(Path(os.environ["MTG_COLLECTION"]).exists())

    # --------------------------------------------------------------- budget

    def test_budget_single_card(self):
        self.import_manabox()
        fake = self.fake({
            "/cards/named": SOL_RING,  # Sol Ring at $1.50
            "/cards/search": {"total_cards": 2, "has_more": False, "data": [
                card("Arcane Signet", "0.40"), card("Fire // Ice", "0.25")]},
        })
        code, out, err = self.run_cli("budget", "Sol Ring", "--format", "commander", "--json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["roles"], ["mana-rock"])
        self.assertEqual(result["usd"], 1.5)
        self.assertEqual(result["query"], 'otag:mana-rock -!"Sol Ring" id<=c f:commander usd<1.50 mv<=2')
        self.assertEqual([s["name"] for s in result["swaps"]], ["Arcane Signet", "Fire // Ice"])
        self.assertEqual(result["swaps"][1]["owned"], 1)  # marked from the collection
        sent = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.requests[-1].full_url).query)
        self.assertEqual(sent["q"], [result["query"]])
        self.assertEqual(result["url"], "https://scryfall.com/search?" + urllib.parse.urlencode({"q": result["query"]}))

    def test_budget_text_links_scryfall(self):
        signet = dict(card("Arcane Signet", "0.40"), scryfall_uri="https://scryfall.com/card/cmr/297/arcane-signet")
        self.fake({"/cards/named": SOL_RING,
                   "/cards/search": {"total_cards": 1, "has_more": False, "data": [signet]}})
        code, out, err = self.run_cli("budget", "Sol Ring")
        self.assertEqual(code, 0, err)
        self.assertIn("https://scryfall.com/card/cmr/297/arcane-signet", out)
        self.assertIn("Search: https://scryfall.com/search?q=otag%3Amana-rock", out)
        self.assertTrue(out.strip().endswith("Source: https://scryfall.com"))

    def test_budget_tag_and_max_price_skip_price_lookup(self):
        fake = self.fake({"/cards/search": http_error("https://api.scryfall.com/cards/search", 404)})
        code, out, err = self.run_cli("budget", "Lightning Bolt", "--tag", "burn", "--max-price", "0.5", "--any-mv")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(fake.requests), 1)
        self.assertIn("Scryfall found nothing for: otag:burn", out)

    def test_budget_deck(self):
        fake = self.fake({
            "/cards/collection": {"data": [
                card("Sol Ring", "1.50"), card("Black Lotus", "25000.00"),
                card("Relentless Rats", "0.30", "B", "Creature — Rat")], "not_found": []},
            "/cards/search": {"total_cards": 1, "has_more": False, "data": [card("Mana Vault", "40.00")]},
        })
        deck = self.write("deck.txt", "Commander\n1 Atraxa, Grand Unifier\nDeck\n1 Sol Ring\n1 Black Lotus\n"
                                      "20 Relentless Rats\n10 Forest\n")
        code, out, err = self.run_cli("budget", "--deck", deck, "--over", "1", "--json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["identity"], "WUBG")
        self.assertEqual(result["deck_usd"], 25007.5)
        self.assertEqual([c["card"] for c in result["cards"]], ["Black Lotus", "Sol Ring"])
        searches = [r for r in fake.requests if "/cards/search" in r.full_url]
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(searches[-1].full_url).query)["q"][0]
        self.assertIn("id<=wubg", q)
        self.assertIn("usd<1.50", q)


if __name__ == "__main__":
    unittest.main()
