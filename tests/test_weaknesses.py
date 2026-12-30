"""Tests for the weakness report (weaknesses.py), and for playing several Forge matches at once.

Forge is never run here: a small Python script stands in for `java`, as in test_forge.py.

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_forge  # noqa: E402  (also puts the scripts folder on sys.path)

import forge  # noqa: E402
import weaknesses  # noqa: E402

LOG = """Mulligan: Ai(1)-my cast deck has mulliganed down to 6 cards.
Mulligan: Ai(1)-my cast deck has kept a hand of 6 cards
Turn: Turn 1 (Ai(2)-foe)
Land: Ai(2)-foe played Forest (90)
Turn: Turn 2 (Ai(1)-my cast deck)
Land: Ai(1)-my cast deck played Mountain (18)
Add To Stack: Ai(1)-my cast deck cast Lightning Bolt targeting [Ai(2)-foe]
Life: Life: Ai(2)-foe 20 > 17
Add To Stack: Ai(2)-foe cast Lightning Bolt targeting [Ai(1)-my cast deck]
Damage: Lightning Bolt (3) deals 3 non-combat damage to Ai(1)-my cast deck.
Damage: Barbarian Ring (4) deals 1 non-combat damage to Ai(1)-my cast deck.
Life: Life: Ai(1)-my cast deck 20 > 16
Turn: Turn 3 (Ai(2)-foe)
Damage: Bear Token (7) deals 18 combat damage to Ai(1)-my cast deck.
Life: Life: Ai(1)-my cast deck 16 > -2
Turn: Turn 4 (Ai(1)-my cast deck)""".splitlines()


def game(result="loss", turns=6, lands=4, casts=((1, "A"), (2, "B"), (6, "A")), **changes):
    out = {"result": result, "first": True, "turns": turns, "mulligans": 0, "damage": Counter(), "start_life": 20,
           "lands_by": [min(t, lands) for t in range(1, turns + 1)], "casts": list(casts), "cards_seen": 13,
           "life_at": [(20, 20)] * turns, "winner_life": 20}
    return dict(out, **changes)


class ReadGameTests(unittest.TestCase):
    def test_reads_only_the_first_seat(self):
        g = weaknesses.read_game({"log": LOG, "winner": 1, "first": 1}, ["my cast deck", "foe"], 20, {"Barbarian Ring"})
        self.assertEqual((g["result"], g["turns"], g["mulligans"], g["first"]), ("loss", 2, 1, False))
        self.assertEqual(g["casts"], [(1, "Lightning Bolt")])
        self.assertEqual(g["lands_by"], [1, 1])
        self.assertEqual(g["life_at"], [(20, 20), (-2, 17)])
        self.assertEqual(g["damage"], {"Lightning Bolt": 3, "Bear Token": 18})  # not its own Barbarian Ring
        self.assertEqual(g["cards_seen"], 6 + 2)
        self.assertEqual(g["winner_life"], 17)


class StatisticsTests(unittest.TestCase):
    def test_fisher(self):
        self.assertAlmostEqual(weaknesses.fisher(3, 1, 1, 3), 0.4857, places=4)  # the "lady tasting tea" table
        self.assertAlmostEqual(weaknesses.fisher(10, 0, 0, 10), 2 / 184756, places=9)
        self.assertEqual(weaknesses.fisher(0, 5, 0, 5), 1.0)

    def rows(self, games):
        return {r["sign"]: r for r in weaknesses.compare_signs(games, weaknesses.signs(2, {"Boss": 3}))}

    def test_a_real_difference_is_clear_and_a_small_one_is_not(self):
        games = [game("loss", lands=2) for _ in range(12)] + [game("win") for _ in range(12)]
        games[0]["mulligans"] = 1
        rows = self.rows(games)
        lands = rows["2 or fewer lands played by turn 4"]
        self.assertTrue(lands["clear"])
        self.assertEqual((lands["in_losses"], lands["in_wins"], lands["win_rate_with"]), ([12, 12], [0, 12], 0.0))
        self.assertFalse(rows["took a mulligan"]["clear"])
        found = weaknesses.game_findings([], list(rows.values()))
        self.assertEqual([(f["level"], "2 or fewer lands" in f["finding"]) for f in found], [("weakness", True)])

    def test_short_games_and_wins_with_the_sign(self):
        games = [game("loss", turns=3, lands=2, casts=[]) for _ in range(6)] + [game("win", lands=2) for _ in range(6)]
        rows = self.rows(games)
        self.assertNotIn("2 or fewer lands played by turn 4", rows)  # no loss lasted four turns
        games = [game("loss") for _ in range(12)] + [game("win", lands=2) for _ in range(12)]
        self.assertFalse(self.rows(games)["2 or fewer lands played by turn 4"]["clear"])  # it goes with winning

    def test_commander_sign(self):
        test = weaknesses.signs(4, {"Boss": 3})[-2][2]  # due by turn 5
        self.assertIsNone(test(game(turns=4)))
        self.assertTrue(test(game(casts=[(6, "Boss")])))
        self.assertFalse(test(game(casts=[(5, "Boss")])))

    def test_card_results(self):
        rows = {r["card"]: r for r in weaknesses.card_results([game("win"), game()], {"A": 4, "Z": 2}, 52)}
        self.assertEqual((rows["A"]["casts"], rows["A"]["games_cast"], rows["A"]["expected_drawn"]), (4, 2, 2.0))
        self.assertEqual((rows["Z"]["casts"], rows["Z"]["win_rate_cast"]), (0, None))

    def test_matchup_findings(self):
        match = {"opponents": ["foe"], "finished": 30, "wins": 5, "win_rate": 0.167, "win_rate_95": [0.07, 0.34],
                 "even_share": 0.5}
        self.assertEqual(weaknesses.game_findings([match], [])[0]["level"], "weakness")
        self.assertEqual(weaknesses.game_findings([dict(match, even_share=0.25)], [])[0]["level"], "possible")
        self.assertEqual(weaknesses.game_findings([dict(match, even_share=0.167)], []), [])
        self.assertEqual(weaknesses.game_findings([dict(match, finished=5, wins=0)], [])[0]["level"], "possible")

    def test_chunks_cover_every_match_first(self):
        self.assertEqual(forge._chunks([(None, 10), (None, 10)], 3), [(0, 5), (1, 10), (0, 5)])
        self.assertEqual(forge._chunks([(None, 4)] * 3, 2), [(0, 4), (1, 4), (2, 4)])
        self.assertEqual(forge._chunks([(None, 2)], 4), [(0, 1), (0, 1)])


@unittest.skipIf(os.name == "nt", "the fake java is a script with a #! line")
class CommandTests(test_forge.CommandTests):
    """Reuses the fake Forge set up in test_forge; its games are always lost by the first deck."""

    def report(self, *argv):
        code, out, err = self.run_cli("weaknesses", str(self.deck), *argv, "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def add_precon(self, name, body):
        folder = Path(os.environ["FORGE_HOME"]) / "res" / "quest" / "precons"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"[metadata]\nName=old\n{body}")

    def test_two_opponents_with_logs(self):
        logs = self.dir / "logs"
        report = self.report("--vs", str(self.deck), "--vs", str(self.deck), "--games", "7", "--jobs", "2",
                             "--logs", str(logs))
        full = report["full"]
        self.assertEqual([(m["finished"], m["wins"]) for m in full["matches"]], [(4, 0), (3, 0)])
        self.assertFalse(full["enough_to_compare"])
        self.assertEqual(len(full["typical_losses"]), 3)
        self.assertTrue((logs / full["typical_losses"][0]).is_file())
        self.assertIn("Loses to red", [f["finding"] for f in report["findings"]])
        self.assertEqual(len(self.calls()), 2)
        text = weaknesses.format_report(report)
        self.assertIn("vs red: 0 of 4, 0%", text)
        self.assertIn("Won and lost games were not compared", text)

    def test_commander_is_one_on_one_unless_a_table_is_asked_for(self):
        self.deck.write_text("Commander\n1 Atraxa, Grand Unifier\n\nDeck\n99 Forest\n")
        foes = ["--vs", str(self.deck)] * 2 + ["--games", "2", "--jobs", "1"]
        report = self.report(*foes)
        self.assertEqual([m["even_share"] for m in report["full"]["matches"]], [0.5, 0.5])
        self.assertIn("one-on-one", weaknesses.format_report(report))
        self.assertEqual([m["even_share"] for m in self.report(*foes, "--table")["full"]["matches"]], [0.333])

    def test_precons_are_the_default_opponents(self):
        self.add_precon("Good One [X] [2020].dck", "[Main]\n60 Forest|LEA|1\n[Sideboard]\n15 Forest\n")
        self.add_precon("Too Small.dck", "[Main]\n40 Forest\n")
        report = self.report("--games", "2")
        self.assertEqual([m["opponents"] for m in report["full"]["matches"]], [["Good One"]])
        self.assertIn("Name=Good One\n", self.calls()[0]["decks"][1])

    def test_without_forge_the_solo_half_still_works(self):
        os.environ["FORGE_HOME"] = str(self.dir / "nowhere")
        report = self.report()
        self.assertIn("FORGE_HOME", report["full"]["skipped"])
        self.assertEqual(report["solo"]["games"], 5000)
        text = weaknesses.format_report(report)
        self.assertIn("there are no win rates", text)
        self.assertNotIn("AI played every seat", text)
        self.assertIn("--goldfish-only", self.report("--goldfish-only")["full"]["skipped"])
        self.assertFalse(self.out.exists(), "java was not used")

    def test_solo_findings_use_the_benchmark(self):
        self.deck.write_text("12 Forest\n48 Lightning Bolt\n")
        report = self.report("--goldfish-only")
        self.assertEqual(report["solo"]["compared_with"], "60-card")
        found = {f["finding"]: f["level"] for f in report["findings"]}
        self.assertEqual(found["Short on lands"], "weakness")

    def test_missing_cards_and_bad_arguments(self):
        os.environ["FAKE_FORGE"] = "missing"
        report = self.report("--vs", str(self.deck), "--games", "1")
        self.assertIn("doesn't have: Sol Ring", report["full"]["skipped"])
        deck = str(self.deck)
        self.assertEqual(self.run_cli("weaknesses", "-")[0], 2)
        self.assertEqual(self.run_cli("weaknesses", deck, "--games", "0")[0], 2)
        self.assertEqual(self.run_cli("weaknesses", deck, "--vs", deck, "--table")[0], 2)
        self.assertEqual(self.run_cli("weaknesses", deck, "--vs", deck, "--vs", deck, "--games", "1")[0], 2)


# Only the new command tests should run here, not the inherited ones again.
for _name in dir(test_forge.CommandTests):
    if _name.startswith("test_"):
        setattr(CommandTests, _name, None)
del _name


if __name__ == "__main__":
    unittest.main()
