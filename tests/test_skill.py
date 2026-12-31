"""End-to-end tests: build a DB from the sample fixture, then query it with the skill CLI.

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
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import build_db  # noqa: E402
import mtg  # noqa: E402
import package_skill  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"


def run_cli(db: Path, *args: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = mtg.main([*args, "--db", str(db)])
    return code, out.getvalue()


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        data = build_db.load_json(FIXTURE)
        cls.en = Path(cls.tmp.name) / "en.sqlite"
        cls.en_de = Path(cls.tmp.name) / "en_de.sqlite"
        cls.en_counts = build_db.build(data, ["English"], cls.en)
        cls.en_de_counts = build_db.build(data, ["English", "German"], cls.en_de)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_language_parsing(self):
        self.assertEqual(build_db.parse_languages("en"), ["English"])
        self.assertEqual(build_db.parse_languages("en, ja,English"), ["English", "Japanese"])
        with self.assertRaises(SystemExit):
            build_db.parse_languages("xx")

    def test_english_only_drops_foreign_printings_and_translations(self):
        self.assertEqual(self.en_counts["foreign_names"], 0)
        self.assertEqual(self.en_de_counts["foreign_names"], 1)
        self.assertEqual(self.en_counts["printings"] + 1, self.en_de_counts["printings"])
        code, out = run_cli(self.en, "sets", "--json")
        self.assertNotIn("FBB", [s["code"] for s in json.loads(out)])

    def test_oracle_cards_are_deduplicated(self):
        code, out = run_cli(self.en, "card", "lightning bolt", "--json")
        rec = json.loads(out)
        self.assertEqual(len(rec["faces"]), 1)
        self.assertEqual(sorted(rec["printing_sets"]), ["2X2", "LEA"])
        # edhrec rank comes from the newest printing
        self.assertEqual(rec["faces"][0]["edhrec_rank"], 15)

    def test_multiface_lookup_by_face_name(self):
        code, out = run_cli(self.en, "card", "Ice", "--json")
        rec = json.loads(out)
        self.assertEqual(rec["name"], "Fire // Ice")
        self.assertEqual([f["face_name"] for f in rec["faces"]], ["Fire", "Ice"])

    def test_fuzzy_name(self):
        code, out = run_cli(self.en, "card", "lightnin bolt")
        self.assertEqual(code, 0, out)
        self.assertIn("Lightning Bolt", out)

    def test_foreign_name_lookup_when_language_included(self):
        code, out = run_cli(self.en_de, "card", "Blitzschlag", "--json")
        self.assertEqual(json.loads(out)["name"], "Lightning Bolt")

    def test_search_identity_and_format(self):
        code, out = run_cli(self.en, "search", "--identity", "<=UR", "--format", "commander", "--json")
        names = {r["name"] for r in json.loads(out)}
        self.assertEqual(names, {"Lightning Bolt", "Fire // Ice", "Sol Ring"})

    def test_search_commander_keyword(self):
        code, out = run_cli(self.en, "search", "--commander", "--keyword", "Flying", "--json")
        self.assertEqual([r["name"] for r in json.loads(out)], ["Atraxa, Grand Unifier"])

    def test_deck_check(self):
        deck = Path(self.tmp.name) / "deck.txt"
        deck.write_text(
            "Commander\n1 Atraxa, Grand Unifier\n\nDeck\n1 Sol Ring\n30 Relentless Rats\n"
            "2 Lightning Bolt (2X2) 117\n40 Forest\n1 Black Lotus\n",
            encoding="utf-8",
        )
        code, out = run_cli(self.en, "deck", str(deck), "--format", "commander", "--json")
        report = json.loads(out)
        problems = "\n".join(report["problems"])
        self.assertFalse(report["legal"])
        self.assertIn("Black Lotus: banned", problems)
        self.assertIn("Lightning Bolt: color identity R", problems)
        self.assertNotIn("Relentless Rats", problems)
        self.assertNotIn("Forest", problems)

    def test_sql_is_read_only(self):
        code, out = run_cli(self.en, "sql", "DELETE FROM cards")
        self.assertEqual(code, 2)

    def test_xz_database_is_unpacked_on_first_use(self):
        xz = Path(self.tmp.name) / "shipped" / "mtg.sqlite.xz"
        build_db.compress_xz(self.en, xz)
        cache = Path(self.tmp.name) / "cache"
        os.environ["MTG_CACHE_DIR"] = str(cache)
        try:
            for _ in range(2):  # second run reuses the unpacked copy
                code, out = run_cli(xz, "card", "Sol Ring", "--json")
                self.assertEqual(code, 0, out)
                self.assertEqual(json.loads(out)["name"], "Sol Ring")
        finally:
            del os.environ["MTG_CACHE_DIR"]
        self.assertEqual(len(list(cache.glob("*.sqlite"))), 1)
        self.assertEqual(list(cache.glob("*.partial")), [])

    def test_restricted_search(self):
        code, out = run_cli(self.en, "search", "--format", "vintage", "--json")
        legal = {r["name"] for r in json.loads(out)}
        code, out = run_cli(self.en, "search", "--format", "vintage", "--restricted", "--json")
        with_restricted = {r["name"] for r in json.loads(out)}
        self.assertNotIn("Sol Ring", legal)
        self.assertIn("Sol Ring", with_restricted)

    def test_legalities_view(self):
        code, out = run_cli(self.en, "sql", "SELECT status FROM legalities WHERE name = 'Black Lotus' AND format = 'vintage'", "--json")
        self.assertEqual(json.loads(out), [{"status": "Restricted"}])

    def test_size_limit(self):
        skill = Path(self.tmp.name) / "big" / "personal-tutor"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: personal-tutor\n---\n", encoding="utf-8")
        ds = Path(self.tmp.name) / "big" / "mtg-dataset-en.tar.xz"
        ds.write_bytes(b"x" * 2_000_000)
        out = Path(self.tmp.name) / "big.zip"
        with self.assertRaises(SystemExit):
            package_skill.package(skill, out, datasets=[ds], max_mb=1)
        self.assertEqual(package_skill.package(skill, out, datasets=[ds], max_mb=3)["files"], 2)

    def make_skill(self, name):
        skill = Path(self.tmp.name) / name / "personal-tutor"
        (skill / "data").mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: personal-tutor\n---\n", encoding="utf-8")
        # A local dev build in data/ must never end up in a zip.
        (skill / "data" / "mtg.sqlite").write_bytes(self.en.read_bytes())
        return skill

    def test_package_skill_only_has_no_data(self):
        skill = self.make_skill("skill")
        out = Path(self.tmp.name) / "out.zip"
        package_skill.package(skill, out)
        with zipfile.ZipFile(out) as zf:
            self.assertEqual(sorted(zf.namelist()), ["personal-tutor/SKILL.md"])

    def test_package_bundle_includes_dataset(self):
        skill = self.make_skill("bundle")
        ds = Path(self.tmp.name) / "bundle" / "mtg-dataset-en.tar.xz"
        ds.write_bytes(b"archive")
        out = Path(self.tmp.name) / "bundle.zip"
        package_skill.package(skill, out, datasets=[ds])
        with zipfile.ZipFile(out) as zf:
            self.assertEqual(sorted(zf.namelist()), ["personal-tutor/SKILL.md", "personal-tutor/data/mtg-dataset-en.tar.xz"])
        with self.assertRaises(SystemExit):
            package_skill.package(skill, out, datasets=[self.en])  # not a dataset archive

    def test_package_plugin(self):
        skill = self.make_skill("plugin-src")
        manifest = ROOT / "plugins" / "mtg" / ".claude-plugin" / "plugin.json"
        out = Path(self.tmp.name) / "plugin.zip"
        package_skill.package(skill, out, manifest=manifest, version="v1.2.3")
        with zipfile.ZipFile(out) as zf:
            self.assertEqual(sorted(zf.namelist()), [
                "mtg/.claude-plugin/plugin.json",
                "mtg/README.md",
                "mtg/skills/personal-tutor/SKILL.md",
            ])
            plugin = json.loads(zf.read("mtg/.claude-plugin/plugin.json"))
        self.assertEqual(plugin["name"], "mtg")
        self.assertEqual(plugin["version"], "1.2.3")

    def test_marketplace_points_at_plugin_asset(self):
        # The release workflow uploads mtg-plugin.zip; the marketplace must ask for that name.
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        entry = next(p for p in market["plugins"] if p["name"] == "mtg")
        self.assertEqual(entry["source"]["source"], "archive")
        self.assertTrue(entry["source"]["url"].endswith("/releases/latest/download/mtg-plugin.zip"))
        self.assertNotIn("version", entry)  # the version comes from plugin.json in the zip


if __name__ == "__main__":
    unittest.main()
