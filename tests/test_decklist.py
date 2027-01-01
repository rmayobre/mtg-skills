"""Tests for decklist import/export (decklist.py), deck math (deckmath.py) and
the export, mana and odds commands. Moxfield/Archidekt links use faked HTTP.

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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import build_db  # noqa: E402
import decklist  # noqa: E402
import deckmath  # noqa: E402
import mtg  # noqa: E402
import online  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"

ARENA = """About
Name Rats

Commander
1 Atraxa, Grand Unifier

Companion
1 Black Lotus

Deck
1 Sol Ring (C21) 263
20 Relentless Rats (ONE) 102

Sideboard
2 Lightning Bolt
"""

MTGO = """4 Lightning Bolt
20 Forest

2 Fire // Ice
SB: 1 Sol Ring
"""

MOXFIELD = """1 Sol Ring (C21) 263 *F*
1 Lightning Bolt (PLST) XLN-117 *E*

SIDEBOARD:
1 Black Lotus
"""

ARCHIDEKT = """1x Atraxa, Grand Unifier (one) 196 [Commander{top}]
1x Sol Ring (c21) 263 [Ramp,Artifact] ^Have,#37d67a^
1x Lightning Bolt (2x2) 117 *F* [Maybeboard{noDeck}{noPrice}]
2x Fire // Ice [Sideboard]
"""

CSV = """Count,Tradelist Count,Name,Edition,Condition,Language,Foil,Collector Number
4,0,Lightning Bolt,2x2,Near Mint,English,foil,117
1,0,"Fire // Ice",apc,Near Mint,English,,128
"""

DEK = """<?xml version="1.0" encoding="utf-8"?>
<Deck xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <NetDeckID>0</NetDeckID>
  <Cards CatID="1" Quantity="4" Sideboard="false" Name="Lightning Bolt" />
  <Cards CatID="2" Quantity="1" Sideboard="true" Name="Sol Ring" />
</Deck>
"""


def entries(deck, section):
    return [(e.qty, e.name) for e in deck.sections[section]]


class ParseTests(unittest.TestCase):
    def test_arena(self):
        d = decklist.parse(ARENA)
        self.assertEqual(d.name, "Rats")
        self.assertEqual(entries(d, "commander"), [(1, "Atraxa, Grand Unifier")])
        self.assertEqual(entries(d, "companion"), [(1, "Black Lotus")])
        self.assertEqual(entries(d, "main"), [(1, "Sol Ring"), (20, "Relentless Rats")])
        self.assertEqual(entries(d, "side"), [(2, "Lightning Bolt")])
        ring = d.sections["main"][0]
        self.assertEqual((ring.set_code, ring.number), ("C21", "263"))

    def test_mtgo_blank_line_and_sb_prefix(self):
        d = decklist.parse(MTGO)
        self.assertEqual(entries(d, "main"), [(4, "Lightning Bolt"), (20, "Forest")])
        self.assertEqual(entries(d, "side"), [(2, "Fire // Ice"), (1, "Sol Ring")])
        # Commander lists keep everything in the main deck.
        d = decklist.parse(MTGO, blank_line_sideboard=False)
        self.assertEqual(d.total("main"), 26)
        self.assertEqual(entries(d, "side"), [(1, "Sol Ring")])

    def test_moxfield_finish_and_hyphenated_number(self):
        d = decklist.parse(MOXFIELD)
        ring, bolt = d.sections["main"]
        self.assertEqual((ring.finish, bolt.finish), ("foil", "etched"))
        self.assertEqual((bolt.set_code, bolt.number), ("PLST", "XLN-117"))
        self.assertEqual(entries(d, "side"), [(1, "Black Lotus")])

    def test_archidekt_categories(self):
        d = decklist.parse(ARCHIDEKT)
        self.assertEqual(entries(d, "commander"), [(1, "Atraxa, Grand Unifier")])
        self.assertEqual(entries(d, "main"), [(1, "Sol Ring")])
        self.assertEqual(d.sections["main"][0].tags, ["Ramp", "Artifact"])
        self.assertEqual(entries(d, "maybe"), [(1, "Lightning Bolt")])
        self.assertEqual(d.sections["maybe"][0].finish, "foil")
        self.assertEqual(entries(d, "side"), [(2, "Fire // Ice")])

    def test_csv_and_dek(self):
        d = decklist.parse(CSV)
        self.assertEqual(entries(d, "main"), [(4, "Lightning Bolt"), (1, "Fire // Ice")])
        self.assertEqual(d.sections["main"][0].finish, "foil")
        self.assertEqual(d.sections["main"][0].set_code, "2X2")
        d = decklist.parse(DEK)
        self.assertEqual(entries(d, "main"), [(4, "Lightning Bolt")])
        self.assertEqual(entries(d, "side"), [(1, "Sol Ring")])

    def test_comment_headers_and_plain_names(self):
        d = decklist.parse("// Commander\nAtraxa, Grand Unifier\n// Mainboard\n3x Forest\n")
        self.assertEqual(entries(d, "commander"), [(1, "Atraxa, Grand Unifier")])
        self.assertEqual(entries(d, "main"), [(3, "Forest")])

    def test_export_round_trips(self):
        deck = decklist.parse(ARENA)
        for fmt in ("arena", "text", "archidekt", "json"):
            again = decklist.parse(decklist.export(deck, fmt))
            self.assertEqual(again.counts("commander"), deck.counts("commander"), fmt)
            self.assertEqual(again.counts("main"), deck.counts("main"), fmt)
            # Archidekt has no companion category, so companions travel in the sideboard.
            self.assertEqual(again.counts("side", "companion"), deck.counts("side", "companion"), fmt)
        # MTGO puts commanders and companions in the sideboard.
        mtgo = decklist.parse(decklist.export(deck, "mtgo"))
        self.assertEqual(mtgo.counts("main"), deck.counts("main"))
        self.assertEqual(mtgo.total("side"), 4)
        self.assertNotIn("(C21)", decklist.export(deck, "mtgo"))
        self.assertIn("1 Sol Ring (C21) 263", decklist.export(deck, "arena"))
        self.assertIn("1 Sol Ring 263", decklist.export(deck, "arena").replace("(C21) ", ""))
        self.assertNotIn("(C21)", decklist.export(deck, "arena", printings=False))

    def test_export_merges_duplicates_and_renames(self):
        deck = decklist.parse("2 Forest\n3 Forest\n1 Fire // Ice\n")
        out = decklist.export(deck, "text", display_names={"Fire // Ice": "Fire"})
        self.assertIn("5 Forest", out)
        self.assertIn("1 Fire\n", out)

    def test_resolve_reports_unknown(self):
        deck = decklist.parse("1 bolt\n1 Nope\n")

        def resolver(name):
            if name == "bolt":
                return "Lightning Bolt"
            raise ValueError(f"No card found matching {name!r}")

        problems = decklist.resolve(deck, resolver)
        self.assertEqual(entries(deck, "main"), [(1, "Lightning Bolt"), (1, "Nope")])
        self.assertEqual(problems, ["No card found matching 'Nope'"])


class MathTests(unittest.TestCase):
    def test_hypergeometric(self):
        # 4 copies in 60 cards, 7-card hand: 39.95%
        self.assertAlmostEqual(deckmath.prob_at_least(60, 4, 7, 1), 0.3995, places=4)
        self.assertAlmostEqual(deckmath.prob_at_least(60, 0, 7, 1), 0.0)
        self.assertAlmostEqual(deckmath.prob_at_least(60, 60, 7, 7), 1.0)
        total = sum(deckmath.hypergeom_pmf(40, 17, 7, k) for k in range(8))
        self.assertAlmostEqual(total, 1.0)

    def test_cards_seen(self):
        self.assertEqual(deckmath.cards_seen(0), 7)
        self.assertEqual(deckmath.cards_seen(3, on_play=True), 9)
        self.assertEqual(deckmath.cards_seen(3, on_play=False), 10)
        self.assertEqual(deckmath.cards_seen(3, on_play=True, first_turn_draw=True), 10)

    def test_karsten_land_formula(self):
        self.assertEqual(deckmath.recommended_lands(60, 2.0, 4)["lands"], round(19.59 + 3.8 - 1.12, 1))
        self.assertEqual(deckmath.recommended_lands(99, 3.0, 10, commander=True)["lands"],
                         round(31.42 + 9.39 - 2.8, 1))

    def test_sources_match_karsten_60_card_table(self):
        # Karsten 2022 (60 cards): 1C -> 13, CC -> 21, 1CC -> 18, CCC -> 23, 3C -> 10.
        for pips, turn, want in ((1, 2, 13), (2, 2, 21), (2, 3, 18), (3, 3, 23), (1, 4, 10)):
            self.assertEqual(deckmath.sources_needed(60, 24, pips, turn), want, (pips, turn))

    def test_produced_colors(self):
        forest = {"types": "Land", "subtypes": "Forest", "text": "({T}: Add {G}.)"}
        dual = {"types": "Land", "subtypes": "", "text": "{T}: Add {W} or {U}."}
        tower = {"types": "Land", "subtypes": "",
                 "text": "{T}: Add one mana of any color in your commander's color identity."}
        fetch = {"types": "Land", "subtypes": "",
                 "text": "{T}, Pay 1 life, Sacrifice: Search your library for a Forest or Plains card."}
        wilds = {"types": "Land", "subtypes": "",
                 "text": "{T}, Sacrifice: Search your library for a basic land card."}
        self.assertEqual(deckmath.produced_colors(forest), {"G"})
        self.assertEqual(deckmath.produced_colors(dual), {"W", "U"})
        self.assertEqual(deckmath.produced_colors(tower), set("WUBRG"))
        self.assertEqual(deckmath.produced_colors(fetch), {"G", "W"})
        self.assertEqual(deckmath.produced_colors(wilds), set("WUBRG"))

    def test_pips(self):
        self.assertEqual(deckmath.count_pips("{1}{W}{W}{U/B}{G/P}"), {"W": 2})


def run(db, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = mtg.main([*args] + (["--db", str(db)] if db else []))
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Path(cls.tmp.name) / "en.sqlite"
        build_db.build(build_db.load_json(FIXTURE), ["English"], cls.db)
        os.environ["MTG_AUTO_UPDATE"] = "0"

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("MTG_AUTO_UPDATE", None)
        cls.tmp.cleanup()

    def write(self, name, text):
        path = Path(self.tmp.name) / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_export_fixes_names_and_uses_front_faces(self):
        path = self.write("e.txt", "Commander\n1 atraxa grand unifier\n\nDeck\n4 lightning bolt\n2 Ice\n")
        code, out, err = run(self.db, "export", path, "--to", "mtgo")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "4 Lightning Bolt\n2 Fire // Ice\n\n1 Atraxa, Grand Unifier\n")
        code, out, _ = run(self.db, "export", path, "--json")
        data = json.loads(out)
        self.assertEqual(data["counts"]["main"], 6)

    def test_export_writes_file_and_warns_on_unknown(self):
        path = self.write("u.txt", "1 Lightning Bolt\n1 Totally Fake Card\n")
        target = Path(self.tmp.name) / "out.txt"
        code, out, err = run(self.db, "export", path, "--to", "archidekt", "--out", str(target))
        self.assertEqual(code, 0)
        self.assertIn("Totally Fake Card", err)
        self.assertEqual(target.read_text(encoding="utf-8"), "1x Lightning Bolt\n1x Totally Fake Card\n")

    def test_deck_companion_and_maybeboard(self):
        path = self.write("c.txt", ARENA + "\nMaybeboard\n1 Fire // Ice\n")
        code, out, _ = run(self.db, "deck", path, "--json")
        report = json.loads(out)
        self.assertEqual(report["companions"], ["Black Lotus"])
        self.assertEqual(report["maybeboard_count"], 1)
        self.assertEqual(report["sideboard_count"], 3)
        self.assertEqual(report["deck_name"], "Rats")

    def test_commander_flag_resolves_typed_name(self):
        path = self.write("f.txt", "1 Atraxa, Grand Unifier\n20 Relentless Rats\n")
        code, out, _ = run(self.db, "deck", path, "--commander", "atraxa", "--json")
        report = json.loads(out)
        self.assertEqual(report["commanders"], ["Atraxa, Grand Unifier"])
        self.assertEqual(report["main_count"], 20)

    def test_mana_report(self):
        path = self.write("m.txt", "4 Lightning Bolt\n4 Fire // Ice\n17 Forest\n35 Relentless Rats\n")
        code, out, err = run(self.db, "mana", path, "--json")
        self.assertEqual(code, 0, err)
        r = json.loads(out)
        self.assertEqual((r["deck_size"], r["lands"]), (60, 17))
        self.assertEqual(r["colors"]["G"]["sources"], 17)
        self.assertEqual(r["colors"]["R"]["sources"], 0)
        self.assertEqual(r["colors"]["B"]["hardest_card"]["card"], "Relentless Rats")
        self.assertGreater(r["colors"]["B"]["short_by"], 0)
        self.assertEqual(r["recommended_lands"]["basis"], "Karsten 2022, 60-card formula")
        code, text, _ = run(self.db, "mana", path)
        self.assertIn("SHORT by", text)

    def test_odds(self):
        code, out, _ = run(None, "odds", "--deck-size", "60", "--copies", "4", "--turns", "2", "--json")
        self.assertEqual(code, 0)
        r = json.loads(out)
        self.assertAlmostEqual(r["rows"][0]["on_play"], 0.3995, places=4)
        self.assertEqual(r["rows"][2]["cards_seen_draw"], 9)
        path = self.write("o.txt", "4 Lightning Bolt\n56 Forest\n")
        code, out, _ = run(self.db, "odds", "--deck", path, "--card", "bolt", "--json")
        r = json.loads(out)
        self.assertEqual((r["deck_size"], r["copies"]), (60, 4))
        code, out, _ = run(self.db, "odds", "--deck", path, "--lands", "--json")
        self.assertEqual(json.loads(out)["copies"], 56)
        code, _, err = run(None, "odds", "--copies", "4")
        self.assertEqual(code, 2)


MOXFIELD_JSON = {
    "name": "Rat Pack", "format": "commander",
    "boards": {
        "commanders": {"count": 1, "cards": {"a": {"quantity": 1, "card": {"name": "Atraxa, Grand Unifier", "set": "one", "cn": "196"}}}},
        "mainboard": {"count": 21, "cards": {
            "b": {"quantity": 20, "card": {"name": "Relentless Rats", "set": "one", "cn": "102"}},
            "c": {"quantity": 1, "finish": "foil", "card": {"name": "Sol Ring", "set": "c21", "cn": "263"}}}},
        "sideboard": {"count": 0, "cards": {}},
        "maybeboard": {"count": 1, "cards": {"d": {"quantity": 1, "card": {"name": "Black Lotus"}}}},
    },
}
ARCHIDEKT_JSON = {
    "name": "Bolt Tribal", "deckFormat": 2,
    "categories": [{"name": "Burn", "includedInDeck": True}, {"name": "Maybeboard", "includedInDeck": False},
                   {"name": "Ideas", "includedInDeck": False}],
    "cards": [
        {"quantity": 4, "categories": ["Burn"], "modifier": "Foil",
         "card": {"oracleCard": {"name": "Lightning Bolt"}, "edition": {"editioncode": "2x2"}, "collectorNumber": "117"}},
        {"quantity": 2, "categories": ["Sideboard"], "card": {"oracleCard": {"name": "Fire // Ice"}}},
        {"quantity": 1, "categories": ["Ideas"], "card": {"oracleCard": {"name": "Black Lotus"}}},
    ],
}


class UrlTests(unittest.TestCase):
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
        os.environ["MTG_AUTO_UPDATE"] = "0"
        self._orig = (online._urlopen, online.MIN_INTERVAL_SECONDS)
        online.MIN_INTERVAL_SECONDS = 0
        self.requests = []

    def tearDown(self):
        online._urlopen, online.MIN_INTERVAL_SECONDS = self._orig
        del os.environ["MTG_CACHE_DIR"]
        os.environ.pop("MTG_AUTO_UPDATE", None)
        self.tmp.cleanup()

    def fake(self, routes):
        def urlopen(request):
            self.requests.append(request)
            result = routes[urllib.parse.urlsplit(request.full_url).path]
            if isinstance(result, Exception):
                raise result
            return _Resp(json.dumps(result).encode("utf-8"))
        online._urlopen = urlopen

    def test_moxfield_url(self):
        self.fake({"/v3/decks/all/AbC-123": MOXFIELD_JSON})
        code, out, err = run(self.db, "deck", "https://www.moxfield.com/decks/AbC-123", "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["format"], "commander")  # taken from the Moxfield deck
        self.assertEqual(report["commanders"], ["Atraxa, Grand Unifier"])
        self.assertEqual(report["main_count"], 21)
        self.assertEqual(report["maybeboard_count"], 1)
        self.assertEqual(self.requests[0].full_url, "https://api2.moxfield.com/v3/decks/all/AbC-123")
        self.assertEqual(self.requests[0].headers["User-agent"], online.HEADERS["User-Agent"])

    def test_archidekt_url_to_arena(self):
        self.fake({"/api/decks/42/": ARCHIDEKT_JSON})
        code, out, err = run(self.db, "export", "https://archidekt.com/decks/42/bolt-tribal", "--to", "text")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "Deck\n4 Lightning Bolt (2X2) 117\n\nSideboard\n2 Fire // Ice\n\n"
                              "Maybeboard\n1 Black Lotus\n")
        deck = decklist.from_archidekt(ARCHIDEKT_JSON)
        self.assertEqual(deck.format, "modern")
        self.assertEqual(deck.sections["main"][0].finish, "foil")

    def test_no_network_and_bad_links(self):
        self.fake({"/v3/decks/all/x": OSError("blocked")})
        code, _, err = run(self.db, "deck", "https://moxfield.com/decks/x")
        self.assertEqual(code, 3)
        self.assertIn("api2.moxfield.com", err)
        code, _, err = run(self.db, "deck", "https://tappedout.net/mtg-decks/foo/")
        self.assertEqual(code, 2)
        self.assertIn("Only Moxfield", err)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


if __name__ == "__main__":
    unittest.main()
