"""Tests for the goldfish simulator: reading cards, paying mana, playing games, the command.

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import build_db  # noqa: E402
import deckmath  # noqa: E402
import goldfish  # noqa: E402
import goldfish_cards as gc  # noqa: E402
import mtg  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"
W, U, B, R, G, C = (gc.BIT[x] for x in "WUBRGC")


def card(name, types, cost=None, text="", **extra):
    """A SimCard from the columns the simulator reads. `types` is like "Basic Land — Forest"."""
    left, _, subtypes = types.partition(" — ")
    words = left.split()
    supertypes = [w for w in words if w in ("Basic", "Legendary", "Snow")]
    face = {"mana_cost": cost, "text": text, "supertypes": " ".join(supertypes), "subtypes": subtypes,
            "types": " ".join(w for w in words if w not in supertypes), "layout": "normal"}
    face.update(extra)
    return gc.read_card(name, [face] + extra.pop("more", []))


FOREST = card("Forest", "Basic Land — Forest", text="({T}: Add {G}.)")
ISLAND = card("Island", "Basic Land — Island", text="({T}: Add {U}.)")
BEAR = card("Bear", "Creature — Bear", "{1}{G}", power="2")
SOL_RING = card("Sol Ring", "Artifact", "{1}", "{T}: Add {C}{C}.")


class ReadCardTests(unittest.TestCase):
    def test_costs(self):
        self.assertEqual(gc.parse_cost("{2}{W/U}{B}"), (4, (W | U, B), 0))
        self.assertEqual(gc.parse_cost("{X}{X}{G}"), (1, (G,), 2))
        self.assertEqual(gc.parse_cost("{1}{B/P}{B/P}"), (1, (), 0))  # Phyrexian mana is paid with life

    def test_mana_sources(self):
        self.assertEqual(SOL_RING.mana, (C, C))
        signet = card("Signet", "Artifact", "{2}", "{1}, {T}: Add {W}{U}.")
        self.assertEqual(signet.mana, (W | U,))  # nets one mana
        elf = card("Elf", "Creature — Elf", "{G}", "{T}: Add {G}.", power="1")
        self.assertEqual((elf.mana, elf.mana_immediate), ((G,), False))
        petal = card("Petal", "Artifact", "{0}", "{T}, Sacrifice this artifact: Add one mana of any color.")
        self.assertEqual((petal.mana, petal.one_shot), ((), (gc.ANY,)))
        pain = card("Pain", "Land", text="{T}: Add {C}.\n{T}: Add {W} or {U}. This land deals 1 damage to you.")
        self.assertEqual(pain.mana, (W | U | C,))
        temple = card("Temple", "Land", text="{T}: Add {C}{C}. Activate only if you control five or more lands.")
        self.assertEqual((temple.mana, temple.min_lands), ((C, C), 5))

    def test_lands_entering_tapped(self):
        def rule(text):
            c = card("Test Land", "Land", text=text + "\n{T}: Add {W} or {U}.")
            return c.tapped, c.tapped_n
        self.assertEqual(rule("This land enters tapped."), ("always", 0))
        self.assertEqual(rule("This land enters tapped unless you control two or fewer other lands."), ("unless_fewer", 2))
        self.assertEqual(rule("This land enters tapped unless you control two or more other lands."), ("unless_more", 2))
        self.assertEqual(rule("This land enters tapped unless you have two or more opponents."), ("unless_multiplayer", 0))
        self.assertEqual(rule("As this land enters, you may pay 2 life. If you don't, it enters tapped."), ("", 0))
        self.assertEqual(rule("This land enters tapped unless you control a Plains or an Island.")[0], "unless_type")

    def test_effects(self):
        cultivate = card("Cultivate", "Sorcery", "{2}{G}", "Search your library for up to two basic land cards, reveal "
                         "those cards, put one onto the battlefield tapped and the other into your hand, then shuffle.")
        self.assertEqual((cultivate.on_cast.ramp, cultivate.on_cast.land_to_hand, cultivate.role), (1, 1, "mana"))
        arena = card("Arena", "Enchantment", "{1}{B}{B}", "At the beginning of your upkeep, you draw a card and lose 1 life.")
        self.assertEqual((arena.each_turn.draw, arena.on_cast.draw), (1, 0))
        drifter = card("Drifter", "Creature — Elemental", "{4}{U}", "Flying\nWhen this creature enters, draw two cards.",
                       power="2")
        self.assertEqual(drifter.on_cast.draw, 2)
        bolt = card("Bolt", "Instant", "{R}", "Bolt deals 3 damage to any target.")
        self.assertEqual((bolt.on_cast.damage, bolt.role), (3, "damage"))
        charm = card("Charm", "Instant", "{R}{W}", "Choose one —\n• Charm deals 4 damage to target player.\n• Draw a card.")
        self.assertEqual((charm.on_cast.damage, charm.on_cast.draw), (4, 0))

    def test_effects_that_do_not_happen_alone(self):
        counter = card("Denial", "Instant", "{1}{U}", "Counter target spell. Draw a card.")
        self.assertEqual(counter.role, "held")
        beast = card("Beast", "Instant", "{2}{G}", "Destroy target permanent. Its controller creates a 3/3 green Beast "
                     "creature token.")
        self.assertEqual((beast.on_cast.tokens, beast.role), (0, "held"))
        maybe = card("Maybe", "Creature — Cat", "{G}", "When this creature enters, if you control a Dog, draw a card.",
                     power="1")
        self.assertFalse(maybe.on_cast)
        self.assertTrue(maybe.notes)

    def test_override(self):
        study = card("Study", "Enchantment", "{2}{U}", "Whenever an opponent casts a spell, you may draw a card.")
        fixed = gc.apply_override(study, "drawturn:1,cost:1,mana:GA")
        self.assertEqual((fixed.each_turn.draw, fixed.cost, fixed.mana), (1, 1, (G, gc.ANY)))
        self.assertEqual((study.each_turn.draw, study.cost), (0, 3))  # the original is untouched
        for bad in ("draw", "draw:x", "fly:1", "mana:Z"):
            with self.assertRaises(ValueError):
                gc.apply_override(study, bad)


class PayTests(unittest.TestCase):
    def test_can_pay_needs_distinct_sources(self):
        gold = card("Gold", "Sorcery", "{W}{U}", "Draw a card.")
        self.assertTrue(goldfish.can_pay(gold, [W | U, U]))
        self.assertFalse(goldfish.can_pay(gold, [U, U]))
        self.assertFalse(goldfish.can_pay(gold, [W | U]))

    def test_payment_agrees_with_can_pay_on_random_pools(self):
        rng = random.Random(3)
        for _ in range(500):
            pips = tuple(rng.choice([W, U, B, W | U, U | B]) for _ in range(rng.randint(0, 4)))
            spell = gc.SimCard("X", cost=len(pips) + rng.randint(0, 2), pips=pips, checks=gc.cost_checks(pips))
            pool = [rng.choice([W, U, B, W | U, gc.ANY, C]) for _ in range(rng.randint(0, 7))]
            if goldfish.can_pay(spell, pool):
                self.assertEqual(len(goldfish.pay(spell, pool)), len(pool) - spell.cost)

    def test_keeps_flexible_mana(self):
        spell = card("Spell", "Creature — Cat", "{1}{G}", power="1")
        self.assertEqual(goldfish.pay(spell, [gc.ANY, G, C]), [gc.ANY])


class GameTests(unittest.TestCase):
    def run_deck(self, library, commanders=(), **settings):
        settings.setdefault("games", 1500)
        return goldfish.simulate(goldfish.SimDeck(list(library), list(commanders)), goldfish.Settings(**settings))

    def test_land_drops_match_the_exact_odds(self):
        blank = gc.SimCard("Blank", castable=False)
        r = self.run_deck([FOREST] * 24 + [blank] * 36, games=6000, turns=4, mulligans=False)
        for t in range(1, 5):
            # Making every land drop through turn t needs i lands by turn i; at least t by turn t bounds it above.
            exact = deckmath.prob_at_least(60, 24, 6 + t, t)
            got = r["by_turn"][t - 1]["every_land_drop"]
            self.assertAlmostEqual(got, exact, delta=0.03)

    def test_same_seed_same_result(self):
        deck = [FOREST] * 24 + [BEAR] * 36
        self.assertEqual(self.run_deck(deck, games=50), self.run_deck(deck, games=50))
        self.assertNotEqual(self.run_deck(deck, games=50), self.run_deck(deck, games=50, seed=2))

    def test_a_known_game(self):
        # Only Forests and Bears, 7 cards each way: bears land on turns 2, 3 (one each) and attack a turn later.
        g = goldfish.Game(goldfish.SimDeck([FOREST] * 10 + [BEAR] * 10), goldfish.Settings(turns=3, mulligans=False),
                          random.Random(0))
        g.hand, g.library = [FOREST, FOREST, FOREST, BEAR, BEAR], [FOREST] * 5
        g.play()
        self.assertEqual([row["spent"] for row in g.rows], [0, 2, 2])
        self.assertEqual([row["damage"] for row in g.rows], [0, 0, 2])

    def test_mana_rock_is_used_at_once(self):
        four = card("Four", "Creature — Ox", "{3}", power="4")
        g = goldfish.Game(goldfish.SimDeck([FOREST] * 20), goldfish.Settings(turns=2, mulligans=False), random.Random(0))
        g.hand, g.library = [FOREST, FOREST, SOL_RING, four], [FOREST] * 5
        g.play()
        self.assertEqual([c.name for c, _ in g.cast_on], ["Sol Ring", "Four"])
        self.assertEqual([t for _, t in g.cast_on], [1, 2])

    def test_commander_turn_and_color_screw(self):
        boss = card("Boss", "Legendary Creature — Bear", "{1}{G}{G}", power="3")
        good = self.run_deck([FOREST] * 40 + [BEAR] * 59, [boss], turns=6, multiplayer=True, free_mulligan=True)
        self.assertGreater(good["commander"]["Boss"]["cast_by_turn"][2], 0.85)
        self.assertEqual(good["commander"]["Boss"]["cast_by_turn"][1], 0)
        bad = self.run_deck([FOREST] * 8 + [ISLAND] * 32 + [BEAR] * 59, [boss], turns=6)
        self.assertGreater(bad["problems"]["color_screw"]["rate"], 0.5)
        self.assertEqual(list(bad["problems"]["color_screw"]["colors"]), ["G"])
        self.assertLess(bad["commander"]["Boss"]["cast_by_turn"][2], good["commander"]["Boss"]["cast_by_turn"][2])

    def test_mulligans(self):
        settings = goldfish.Settings(turns=1, free_mulligan=True)
        g = goldfish.Game(goldfish.SimDeck([BEAR] * 60), settings, random.Random(0))
        self.assertEqual((g.mulligans, g.paid_mulligans, len(g.hand), len(g.library)), (4, 3, 4, 56))

    def test_fetch_and_bounce_lands(self):
        wilds = card("Wilds", "Land", text="{T}, Sacrifice this land: Search your library for a basic land card, put it "
                     "onto the battlefield tapped, then shuffle.")
        karoo = card("Karoo", "Land", text="This land enters tapped.\nWhen this land enters, return a land you control "
                     "to its owner's hand.\n{T}: Add {G}{U}.")
        g = goldfish.Game(goldfish.SimDeck([FOREST] * 20), goldfish.Settings(turns=3, mulligans=False), random.Random(0))
        g.hand, g.library = [wilds, karoo], [BEAR, BEAR, ISLAND, BEAR]
        g.play()
        self.assertEqual([row["lands"] for row in g.rows], [1, 1, 2])
        self.assertEqual(g.rows[-1]["mana"], 3)
        self.assertIn("Karoo", [c.name for c in g.lands])

    def test_library_can_run_out(self):
        r = self.run_deck([FOREST] * 4 + [BEAR] * 4, games=5, turns=10)
        self.assertEqual(r["by_turn"][-1]["turn"], 10)


class CommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.db = cls.dir / "mtg.sqlite"
        with contextlib.redirect_stdout(io.StringIO()):
            build_db.main(["--input", str(FIXTURE), "--out", str(cls.db)])
        cls.rats = cls.dir / "rats.txt"
        cls.rats.write_text("Deck\n36 Relentless Rats\n24 Forest\n", encoding="utf-8")
        cls.bolts = cls.dir / "bolts.txt"
        cls.bolts.write_text("Deck\n4 Lightning Bolt\n4 Sol Ring\n28 Relentless Rats\n24 Forest\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_cli(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = mtg.main(["goldfish", "--db", str(self.db), "--games", "100", *map(str, argv)])
        self.assertEqual(result, code, err.getvalue())
        return out.getvalue() if code == 0 else err.getvalue()

    def test_report(self):
        out = self.run_cli(self.bolts, "--card", "Lightning Bolt", "--show", "1", "--explain")
        for text in ("Goldfished 100 games", "Color screw: ", "Lightning Bolt, by turn:", "--- Game 1 ---",
                     "Sol Ring: mana: taps for C C", "Assumptions:"):
            self.assertIn(text, out)

    def test_json_and_overrides(self):
        base = json.loads(self.run_cli(self.rats, "--json"))
        self.assertEqual((base["deck_size"], base["lands_in_deck"], base["kill"]["by_turn"][-1]), (60, 24, 0))
        fixed = json.loads(self.run_cli(self.rats, "--json", "--treat", "Relentless Rats=damage:20", "--treat",
                                        "Forest=mana:B"))
        self.assertGreater(fixed["kill"]["by_turn"][-1], 0.9)
        self.assertEqual(fixed["model"]["corrected"], ["Forest", "Relentless Rats"])

    def test_commander_rules(self):
        deck = self.dir / "atraxa.txt"
        deck.write_text("Commander\n1 Atraxa, Grand Unifier\n\nDeck\n40 Forest\n59 Relentless Rats\n", encoding="utf-8")
        r = json.loads(self.run_cli(deck, "--format", "commander", "--json"))
        self.assertEqual((r["kill"]["life"], r["multiplayer"], r["keep"], r["deck_size"]), (40, True, [3, 5], 99))
        self.assertEqual(r["commander"]["Atraxa, Grand Unifier"]["not_cast"], 1)

    def test_compare(self):
        out = self.run_cli(self.rats, "--compare", self.bolts)
        self.assertIn("All land drops through turn 4", out)
        self.assertEqual(json.loads(self.run_cli(self.rats, "--compare", self.rats, "--json"))["comparison"][0]["clear"],
                         False)

    def test_errors(self):
        self.assertIn("NAME=SPEC", self.run_cli(self.rats, "--treat", "Forest", code=2))
        self.assertIn("not in the deck", self.run_cli(self.rats, "--card", "Black Lotus", code=2))
        self.assertIn("--keep", self.run_cli(self.rats, "--keep", "5-2", code=2))
        tiny = self.dir / "tiny.txt"
        tiny.write_text("3 Forest\n", encoding="utf-8")
        self.assertIn("at least 7", self.run_cli(tiny, code=2))


if __name__ == "__main__":
    unittest.main()
