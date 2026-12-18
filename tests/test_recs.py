"""Tests for the EDHREC (`edhrec`) and 17Lands (`limited`) commands with faked HTTP.

No network is used: online._urlopen is replaced with test_online.FakeHTTP.
The JSON shapes follow what json.edhrec.com and www.17lands.com serve (see
the module docstrings); the sandbox that wrote these tests could not reach
either site, so keep these fixtures in step with the real responses.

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
sys.path.insert(0, str(ROOT / "tests"))

import build_db  # noqa: E402
import edhrec  # noqa: E402
import limited  # noqa: E402
import mtg  # noqa: E402
import online  # noqa: E402
from test_online import FakeHTTP, http_error  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"


def cardview(name, inclusion, potential, synergy):
    slug = edhrec.slugify(name)
    return {"name": name, "sanitized": slug, "url": f"/cards/{slug}", "inclusion": inclusion,
            "num_decks": inclusion, "potential_decks": potential, "synergy": synergy,
            "label": f"{inclusion} decks"}


ATRAXA_PAGE = {
    "header": "Atraxa, Grand Unifier (Commander)",
    "num_decks_avg": 5000,
    "container": {"json_dict": {
        "card": {"name": "Atraxa, Grand Unifier", "num_decks": 5000},
        "cardlists": [
            {"tag": "highsynergycards", "header": "High Synergy Cards", "cardviews": [
                cardview("Relentless Rats", 1000, 5000, 0.45),
                cardview("Black Lotus", 900, 5000, 0.20),
            ]},
            {"tag": "topcards", "header": "Top Cards", "cardviews": [
                cardview("Sol Ring", 4500, 5000, 0.02),
                cardview("Lightning Bolt", 100, 5000, -0.05),
            ]},
            {"tag": "creatures", "header": "Creatures", "cardviews": [
                cardview("Relentless Rats", 1000, 5000, 0.45),
            ]},
        ],
    }},
    "panels": {"taglinks": [{"value": "Proliferate", "slug": "proliferate", "count": 1200},
                            {"value": "Superfriends", "slug": "superfriends", "count": 800}]},
}

AVERAGE_DECK = {"deck": ["1 Atraxa, Grand Unifier", "1 Sol Ring", "30 Relentless Rats", "1 Forest"]}


def rating(name, color, rarity, gih, games=5000, alsa=4.0, ata=3.0, types=("Creature",)):
    return {"name": name, "color": color, "rarity": rarity, "types": list(types),
            "ever_drawn_win_rate": gih, "ever_drawn_game_count": games,
            "opening_hand_win_rate": gih - 0.01, "drawn_win_rate": gih + 0.01,
            "win_rate": gih - 0.02, "game_count": games * 2,
            "drawn_improvement_win_rate": gih - 0.55, "avg_seen": alsa, "avg_pick": ata,
            "url": "/static/images/x.jpg"}


ONE_RATINGS = [
    rating("Atraxa, Grand Unifier", "WUBG", "mythic", 0.66, alsa=1.2, ata=1.1),
    rating("Relentless Rats", "B", "common", 0.52, alsa=9.5, ata=8.0),
    rating("Lightning Bolt", "R", "common", 0.60, alsa=2.5),
    rating("Sol Ring", "", "uncommon", 0.62, types=("Artifact",)),
    rating("Black Lotus", "", "mythic", 0.58, types=("Artifact",)),
    rating("Forest", "", "common", 0.50, games=10, types=("Land",)),
    rating("Fire // Ice", "UR", "uncommon", 0.57),
]
# Grades are relative to the set: a spread of plain filler around 55%.
ONE_RATINGS += [rating(f"Filler {i}", "WUBRG"[i % 5], "common", 0.53 + (i % 5) * 0.01) for i in range(20)]

COLOR_RATINGS = [
    {"is_summary": True, "color_name": "Two-color", "wins": 100, "games": 200},
    {"is_summary": False, "color_name": "Rakdos (BR)", "wins": 5800, "games": 10000},
    {"is_summary": False, "color_name": "Azorius (WU)", "wins": 5300, "games": 10000},
    {"is_summary": False, "color_name": "Mono-Red", "wins": 600, "games": 1000},
]


class RecsTestBase(unittest.TestCase):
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

    def run_cli(self, *args, db=True, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        argv = [*args] + (["--db", str(self.db)] if db else ["--db", str(Path(self.tmp.name) / "missing.sqlite")])
        old_stdin = sys.stdin
        if stdin is not None:
            sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = mtg.main(argv)
        finally:
            sys.stdin = old_stdin
        return code, out.getvalue(), err.getvalue()

    def write(self, name, text) -> str:
        path = Path(self.tmp.name) / name
        path.write_text(text, encoding="utf-8")
        return str(path)


class EdhrecTests(RecsTestBase):
    def test_slugs(self):
        self.assertEqual(edhrec.slugify("Atraxa, Praetors' Voice"), "atraxa-praetors-voice")
        self.assertEqual(edhrec.slugify("Lim-Dûl the Necromancer"), "lim-dul-the-necromancer")
        self.assertEqual(edhrec.slugify("Esika, God of the Tree // The Prismatic Bridge"), "esika-god-of-the-tree")
        self.assertEqual(edhrec.commander_slug(["Tymna the Weaver", "Thrasios, Triton Hero"]),
                         "thrasios-triton-hero-tymna-the-weaver")
        self.assertEqual(edhrec.page_path("atraxa", "+1/+1 Counters", "budget"), "atraxa/1-1-counters/budget")

    def test_commander_page_default_lists(self):
        fake = self.fake({"/pages/commanders/atraxa-grand-unifier.json": ATRAXA_PAGE})
        code, out, err = self.run_cli("edhrec", "atraxa,", "grand", "unifier")
        self.assertEqual(code, 0, err)
        self.assertIn("EDHREC: Atraxa, Grand Unifier — 5000 decks", out)
        self.assertIn("https://edhrec.com/commanders/atraxa-grand-unifier", out)
        self.assertIn("Relentless Rats  (20% of 5000 decks, +45% synergy)", out)
        self.assertIn("Sol Ring  (90% of 5000 decks, +2% synergy)", out)
        self.assertNotIn("Creatures:", out)  # not a default list
        # Black Lotus is banned in Commander in the offline data, so it is flagged.
        self.assertIn("Black Lotus  (18% of 5000 decks, +20% synergy)  [not legal in Commander", out)
        self.assertIn("Proliferate [proliferate] 1200", out)
        self.assertIn("Source: EDHREC (https://edhrec.com) — https://edhrec.com/commanders/atraxa-grand-unifier", out)
        self.assertEqual(urllib.parse.urlsplit(fake.requests[0].full_url).netloc, "json.edhrec.com")

    def test_sort_by_synergy_merges_lists_and_skips_deck_cards(self):
        self.fake({"/pages/commanders/atraxa-grand-unifier.json": ATRAXA_PAGE})
        deck = self.write("deck.txt", "Commander\n1 Atraxa, Grand Unifier\nDeck\n1 relentless rats\n")
        code, out, err = self.run_cli("edhrec", "Atraxa, Grand Unifier", "--sort", "synergy",
                                      "--deck", deck, "--json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        names = [c["name"] for c in result["lists"][0]["cards"]]
        self.assertEqual(names, ["Black Lotus", "Sol Ring", "Lightning Bolt"])
        self.assertFalse(result["lists"][0]["cards"][0]["commander_legal"])

    def test_theme_and_budget_paths(self):
        fake = self.fake({"/pages/commanders/atraxa-grand-unifier/proliferate/budget.json": ATRAXA_PAGE})
        code, _, err = self.run_cli("edhrec", "Atraxa, Grand Unifier", "--theme", "proliferate",
                                    "--budget", "budget")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(fake.requests), 1)

    def test_partner_pair(self):
        fake = self.fake({"/pages/commanders/thrasios-triton-hero-tymna-the-weaver.json": ATRAXA_PAGE})
        code, _, err = self.run_cli("edhrec", "Tymna the Weaver", "--partner", "Thrasios, Triton Hero", db=False)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(fake.requests), 1)

    def test_redirect_is_followed(self):
        self.fake({"/pages/commanders/atraxa.json": {"redirect": "/commanders/atraxa-grand-unifier"},
                   "/pages/commanders/atraxa-grand-unifier.json": ATRAXA_PAGE})
        page = edhrec.commander_page(["Atraxa"])
        self.assertEqual(page["num_decks"], 5000)

    def test_unknown_commander(self):
        url = "https://json.edhrec.com/pages/commanders/nobody.json"
        self.fake({"/pages/commanders/nobody.json": http_error(url, 404)})
        code, _, err = self.run_cli("edhrec", "Nobody", db=False)
        self.assertEqual(code, 3)
        self.assertIn("EDHREC has no commander page", err)

    def test_average_deck_prints_a_decklist(self):
        self.fake({"/pages/average-decks/atraxa-grand-unifier.json": AVERAGE_DECK})
        code, out, err = self.run_cli("edhrec", "Atraxa, Grand Unifier", "--average")
        self.assertEqual(code, 0, err)
        self.assertIn("Commander\n1 Atraxa, Grand Unifier\n\nDeck\n1 Sol Ring\n30 Relentless Rats", out)
        # The output is a valid decklist for the offline deck checker.
        deck = self.write("avg.txt", out)
        code, out2, err2 = self.run_cli("deck", deck)
        self.assertEqual(code, 0, err2)

    def test_no_network_names_edhrec_host(self):
        self.fake({"/pages/commanders/atraxa-grand-unifier.json": urllib.error.URLError("no route")})
        code, _, err = self.run_cli("edhrec", "Atraxa, Grand Unifier")
        self.assertEqual(code, 3)
        self.assertIn("json.edhrec.com", err)
        self.assertIn("network access", err)


class LimitedTests(RecsTestBase):
    def test_ratings_grades_and_query(self):
        fake = self.fake({"/card_ratings/data": ONE_RATINGS})
        code, out, err = self.run_cli("limited", "ratings", "one", "--limit", "3")
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[1].startswith("A+  Atraxa, Grand Unifier  [WUBG M]  GIH 66%"), lines[1])
        self.assertEqual(len(lines), 6)
        # Homepage + the exact 17Lands page, then the CC BY 4.0 attribution.
        self.assertTrue(lines[-2].startswith("Source: 17Lands (https://www.17lands.com) — "
                                             "https://www.17lands.com/card_ratings?expansion=ONE&format=PremierDraft"),
                        lines[-2])
        self.assertEqual(lines[-1], limited.CREDIT)
        self.assertIn("CC BY 4.0", lines[-1])
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.requests[0].full_url).query)
        self.assertEqual(q["expansion"], ["ONE"])
        self.assertEqual(q["format"], ["PremierDraft"])
        self.assertEqual(q["start_date"], ["2023-02-03"])  # the set's release date from the offline data
        self.assertNotIn("colors", q)

    def test_ratings_filters_and_low_sample(self):
        self.fake({"/card_ratings/data": ONE_RATINGS})
        code, out, err = self.run_cli("limited", "ratings", "ONE", "--card-color", "C", "--json")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["credit"], limited.CREDIT)
        self.assertIn("https://www.17lands.com/card_ratings?", result["source"])
        cards = result["cards"]
        self.assertEqual([c["name"] for c in cards], ["Sol Ring", "Black Lotus", "Forest"])
        self.assertIsNone(cards[-1]["grade"])  # 10 games is too few to grade

    def test_sort_by_alsa_is_ascending(self):
        self.fake({"/card_ratings/data": ONE_RATINGS})
        code, out, _ = self.run_cli("limited", "ratings", "ONE", "--sort", "alsa", "--json", "--limit", "1")
        self.assertEqual(json.loads(out)["cards"][0]["name"], "Atraxa, Grand Unifier")

    def test_colors(self):
        fake = self.fake({"/color_ratings/data": COLOR_RATINGS})
        code, out, err = self.run_cli("limited", "colors", "ONE", "--json", db=False)
        self.assertEqual(code, 0, err)
        rows = json.loads(out)["archetypes"]
        self.assertEqual([r["colors"] for r in rows], ["R", "BR", "WU"])
        self.assertEqual(rows[1]["win_rate"], 58.0)
        self.assertIn("https://www.17lands.com/color_ratings?expansion=ONE", json.loads(out)["source"])
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.requests[0].full_url).query)
        self.assertEqual(q["event_type"], ["PremierDraft"])
        self.assertEqual(q["start_date"], ["2016-01-01"])  # no offline data: everything

    def test_pick_ranks_pack_and_marks_colors(self):
        self.fake({"/card_ratings/data": ONE_RATINGS})
        pool = self.write("pool.txt", "1 Relentless Rats\n1 Filler 2\n1 Filler 3\n")
        code, out, err = self.run_cli("limited", "pick", "ONE", "relentless rats", "Lightning Bolt",
                                      "Fire", "Mystery Card", "--pool", pool, "--pick", "1", "--json")
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        self.assertEqual(res["your_colors"], "BR")
        self.assertEqual([c["name"] for c in res["ranked"]], ["Lightning Bolt", "Fire // Ice", "Relentless Rats"])
        self.assertEqual([c["on_color"] for c in res["ranked"]], [True, False, True])
        self.assertEqual([c["may_wheel"] for c in res["ranked"]], [False, False, True])
        self.assertEqual(res["not_found"], ["Mystery Card"])

    def test_pick_with_colors_requests_color_data(self):
        fake = self.fake({"/card_ratings/data": ONE_RATINGS})
        code, _, err = self.run_cli("limited", "pick", "ONE", "Sol Ring", "--colors", "gw")
        self.assertEqual(code, 0, err)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.requests[0].full_url).query)
        self.assertEqual(q["colors"], ["WG"])

    def test_pool_builds_best_pair(self):
        self.fake({"/card_ratings/data": ONE_RATINGS})
        pool = ["1 Atraxa, Grand Unifier", "1 Lightning Bolt", "1 Sol Ring", "1 Fire // Ice", "2 Forest"]
        pool += [f"1 Filler {i}" for i in range(20)]
        path = self.write("pool.txt", "\n".join(pool))
        code, out, err = self.run_cli("limited", "pool", "ONE", path, "--json")
        self.assertEqual(code, 0, err)
        res = json.loads(out)
        best = res["builds"][0]
        # Red has Lightning Bolt and the best red filler; Sol Ring is colorless and fits every pair.
        self.assertIn("R", best["colors"])
        self.assertIn("Sol Ring", best["spells"])
        self.assertNotIn("Forest", best["spells"])
        self.assertEqual(sum(best["basics"].values()), 17)
        self.assertEqual(res["cards"], 26)
        # Text output contains a deck section the `deck` command can read.
        code, out, err = self.run_cli("limited", "pool", "ONE", path)
        self.assertEqual(code, 0, err)
        self.assertIn("\nDeck\n", out)

    def test_basic_split_follows_pips(self):
        chosen = [{"cost": "{B}{B}", "colors": "B"}, {"cost": "{1}{R}", "colors": "R"}]
        self.assertEqual(limited.basic_split(chosen, "BR", 17), {"Swamp": 11, "Mountain": 6})
        hybrid = [{"cost": "{B/R}", "colors": "BR"}]
        self.assertEqual(sum(limited.basic_split(hybrid, "BR", 17).values()), 17)

    def test_no_ratings_yet(self):
        self.fake({"/card_ratings/data": []})
        code, _, err = self.run_cli("limited", "ratings", "ZZZ", db=False)
        self.assertEqual(code, 2)
        self.assertIn("no ratings", err)

    def test_no_network_names_17lands_host(self):
        self.fake({"/card_ratings/data": http_error("https://www.17lands.com/card_ratings/data", 403)})
        code, _, err = self.run_cli("limited", "ratings", "ONE")
        self.assertEqual(code, 3)
        self.assertIn("www.17lands.com", err)

    def test_cached_between_commands(self):
        fake = self.fake({"/card_ratings/data": ONE_RATINGS})
        self.run_cli("limited", "ratings", "ONE")
        self.run_cli("limited", "pick", "ONE", "Sol Ring")
        self.assertEqual(len(fake.requests), 1)


if __name__ == "__main__":
    unittest.main()
