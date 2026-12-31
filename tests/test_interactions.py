"""Tests for the rules interaction walkthrough (interaction and cite commands).

Uses a small hand-made rules file and the card fixture. Run:
python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import build_db  # noqa: E402
import interactions  # noqa: E402
import mtg  # noqa: E402
import rules as cr  # noqa: E402

RULES = ROOT / "tests" / "fixtures" / "MagicCompRules.interactions.sample.txt"
CARDS = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"


def card(name, text, type_line="Enchantment", keywords=None, layout="normal"):
    """A card record shaped like mtg.card_record() returns, for cards not in the fixture."""
    face = {"name": name, "face_name": None, "text": text, "type_line": type_line,
            "keywords": keywords, "layout": layout}
    return {"name": name, "faces": [face], "rulings": []}


BLOOD_MOON = card("Blood Moon", "Nonbasic lands are Mountains.")
URBORG = card("Urborg, Tomb of Yawgmoth", "Each land is a Swamp in addition to its other land types.",
              "Legendary Land")
SCALES = card("Hardened Scales", "If one or more +1/+1 counters would be put on a creature you control, "
                                 "that many plus one +1/+1 counters are put on it instead.")
SEASON = card("Doubling Season", "If an effect would put one or more counters on a permanent you control, "
                                 "it puts twice that many of those counters on that permanent instead.")


def topics(analysis):
    return [h["topic"] for h in analysis["hooks"]]


class AnalyzeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = cr.load(RULES)

    def test_type_changing_cards_share_layer_4(self):
        data = interactions.walkthrough(self.rules, [BLOOD_MOON, URBORG])
        moon, urborg = (c["hooks"] for c in data["cards"])
        self.assertIn("type_change", [h["topic"] for h in moon])
        self.assertIn("land_type", [h["topic"] for h in urborg])
        self.assertIn("type:legendary", [h["topic"] for h in urborg])
        notes = [n["note"] for n in data["shared"]]
        self.assertTrue(any("layer 4" in n and "dependency" in n for n in notes), notes)
        layers = next(s for s in data["steps"] if s["step"] == "layers")
        numbers = [r["number"] for r in layers["rules"]]
        self.assertIn("613.8a", numbers)
        self.assertEqual(numbers, sorted(numbers, key=interactions._sort_key))

    def test_competing_replacement_effects(self):
        data = interactions.walkthrough(self.rules, [SCALES, SEASON])
        self.assertTrue(any("616.1e" in n["rules"] for n in data["shared"]))
        repl = next(s for s in data["steps"] if s["step"] == "replacement")
        self.assertIn("616.1", [r["number"] for r in repl["rules"]])

    def test_replacement_and_trigger_note(self):
        leyline = card("Leyline of the Void", "If a card would be put into an opponent's graveyard "
                                              "from anywhere, exile it instead.")
        wurm = card("Wurmcoil Engine", "When this creature dies, create a 3/3 token.", "Artifact Creature")
        data = interactions.walkthrough(self.rules, [leyline, wurm])
        self.assertTrue(any("603.2g" in n["rules"] for n in data["shared"]))
        self.assertIn("ltb_trigger", topics({"hooks": data["cards"][1]["hooks"]}))

    def test_own_name_and_reminder_text(self):
        rec = card("Atraxa, Grand Unifier", "Flying (This creature can't be blocked except by creatures "
                                            "with flying or reach.)\nWhen Atraxa enters, reveal the top "
                                            "ten cards of your library.", "Legendary Creature",
                   keywords="Flying, Vigilance")
        found = topics(interactions.analyze_card(self.rules, rec))
        self.assertIn("etb_trigger", found)
        self.assertIn("keyword:flying", found)
        self.assertIn("keyword:vigilance", found)
        # "can't" only appears in reminder text, which is dropped
        self.assertNotIn("cant", found)

    def test_keyword_actions(self):
        rec = card("Altar", "Sacrifice a creature: Exile target card from a graveyard.", "Artifact")
        found = topics(interactions.analyze_card(self.rules, rec))
        self.assertIn("action:sacrifice", found)
        self.assertIn("action:exile", found)
        self.assertIn("targets", found)

    def test_missing_rules_are_marked(self):
        bolt = card("Lightning Bolt", "Lightning Bolt deals 3 damage to any target.", "Instant")
        data = interactions.walkthrough(self.rules, [bolt])
        missing = [r["number"] for s in data["steps"] for r in s["rules"] if r["missing"]]
        self.assertIn("120.3", missing)  # not in the fixture
        self.assertNotIn("704.5g", missing)
        # One card: no baseline rules
        self.assertNotIn("117.4", [r["number"] for s in data["steps"] for r in s["rules"]])


class CiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = cr.load(RULES)

    def test_references(self):
        self.assertEqual(interactions.references("See rules 614.1c\u2013d and rule 613.7."),
                         ["614.1c", "614.1d", "613.7"])
        self.assertEqual(interactions.references("(see rule 704, \u201cState-Based Actions\u201d)"), ["704"])

    def test_cite_follows_one_level(self):
        found = interactions.cite(self.rules, ["614.12"], follow=1)
        self.assertEqual([(e["number"], e["via"]) for e in found],
                         [("614.12", None), ("614.1c", "614.12"), ("614.1d", "614.12")])

    def test_cite_section_reference_adds_heading_only(self):
        found = interactions.cite(self.rules, ["117.5"], follow=1)
        self.assertEqual([e["number"] for e in found], ["117.5", "704"])

    def test_cite_depth_and_missing(self):
        self.assertEqual([e["number"] for e in interactions.cite(self.rules, ["613.3"], follow=0)], ["613.3"])
        deep = [e["number"] for e in interactions.cite(self.rules, ["603.3b"], follow=2)]
        self.assertEqual(deep, ["603.3b", "101.4"])
        missing = interactions.cite(self.rules, ["999.1"])
        self.assertTrue(missing[0]["missing"])


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = Path(cls.tmp.name) / "en.sqlite"
        build_db.build(build_db.load_json(CARDS), ["English"], cls.db)
        mock_env = {"MTG_AUTO_UPDATE": "0"}
        cls._old = {k: os.environ.get(k) for k in mock_env}
        os.environ.update(mock_env)

    @classmethod
    def tearDownClass(cls):
        for k, v in cls._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        cls.tmp.cleanup()

    def run_cli(self, *args, db=True):
        out, err = io.StringIO(), io.StringIO()
        extra = ["--rules", str(RULES)] + (["--db", str(self.db)] if db else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mtg.main([*args, *extra])
        return code, out.getvalue(), err.getvalue()

    def test_interaction_text(self):
        code, out, _ = self.run_cli("interaction", "Atraxa, Grand Unifier", "Relentless Rats", "--why")
        self.assertEqual(code, 0)
        self.assertIn("Rules interaction: Atraxa, Grand Unifier + Relentless Rats", out)
        self.assertIn("When Atraxa enters", out)                      # Oracle text
        self.assertIn("enters-the-battlefield trigger (603.6a)", out)  # Atraxa's hooks
        self.assertIn("modifies power/toughness (613.4c)", out)        # Relentless Rats
        self.assertIn("702.2  Deathtouch", out)
        self.assertIn("why: every interaction", out)
        self.assertIn("117.4", out)

    def test_interaction_json_and_fuzzy_names(self):
        code, out, _ = self.run_cli("interaction", "lightning bolt", "Fire", "--json", "--rulings")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual([c["name"] for c in data["cards"]], ["Lightning Bolt", "Fire // Ice"])
        self.assertIn("layout:split", [h["topic"] for h in data["cards"][1]["hooks"]])
        self.assertEqual(data["effective"], "November 6, 2026")

    def test_unknown_card(self):
        code, _, err = self.run_cli("interaction", "Nonexistent Card Name")
        self.assertEqual(code, 2)
        self.assertIn("No card found", err)

    def test_cite_needs_no_database(self):
        code, out, _ = self.run_cli("cite", "614.12", db=False)
        self.assertEqual(code, 0)
        self.assertIn("614.12. Some replacement effects", out)
        self.assertIn("-- referenced by 614.12", out)
        self.assertIn("614.1d Continuous effects", out)


if __name__ == "__main__":
    unittest.main()
