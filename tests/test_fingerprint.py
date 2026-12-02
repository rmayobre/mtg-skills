"""Tests for build/data_fingerprint.py (the weekly refresh's "did anything change?" check)."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))

import build_db  # noqa: E402
import data_fingerprint as fp  # noqa: E402

CARDS = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"
RULES = ROOT / "tests" / "fixtures" / "MagicCompRules.sample.txt"


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fp.main(list(args))
    return code, out.getvalue()


class FingerprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.db = cls.dir / "en.sqlite"
        build_db.build(build_db.load_json(CARDS), ["English"], cls.db)
        cls.base = fp.fingerprint(cls.db, RULES)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, name: str, data: dict) -> Path:
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_fingerprint_contents(self):
        self.assertEqual(self.base["languages"], "English")
        self.assertTrue(self.base["sets"])
        self.assertTrue(all("printings" in s for s in self.base["sets"].values()))
        # Fixture has Banned and Restricted entries; Legal ones are left out.
        statuses = {s for f in self.base["banlists"].values() for s in f}
        self.assertEqual(statuses, {"Banned", "Restricted"})
        self.assertTrue(self.base["rules"]["effective"])
        self.assertEqual(len(self.base["rules"]["sha256"]), 64)

    def test_write_then_compare_same_build(self):
        a, b = self.dir / "a.json", self.dir / "b.json"
        self.assertEqual(run("write", "--db", str(self.db), "--rules", str(RULES), "--out", str(a))[0], 0)
        run("write", "--db", str(self.db), "--rules", str(RULES), "--out", str(b))
        code, out = run("compare", str(a), str(b))
        self.assertEqual(code, 0)
        self.assertIn("No changes", out)

    def test_mtgjson_version_alone_is_not_a_change(self):
        new = copy.deepcopy(self.base)
        new["mtgjson_version"] = "9.9.9+20991231"
        self.assertEqual(fp.describe_changes(self.base, new), [])

    def test_missing_previous_fingerprint_counts_as_changed(self):
        new = self.write("new.json", self.base)
        code, out = run("compare", str(self.dir / "does-not-exist.json"), str(new))
        self.assertEqual(code, 1)
        self.assertIn("No fingerprint", out)

    def test_banlist_change(self):
        new = copy.deepcopy(self.base)
        new["banlists"].setdefault("modern", {}).setdefault("Banned", []).append("Some New Ban")
        lines = fp.describe_changes(self.base, new)
        self.assertEqual(lines, ["modern: newly banned: Some New Ban"])
        lines = fp.describe_changes(new, self.base)
        self.assertEqual(lines, ["modern: no longer banned: Some New Ban"])

    def test_new_set_and_spoilers(self):
        new = copy.deepcopy(self.base)
        new["sets"]["ZZZ"] = {"name": "Brand New Set", "release_date": "2099-01-01", "printings": 3}
        code = next(iter(self.base["sets"]))
        new["sets"][code]["printings"] += 2
        text = "\n".join(fp.describe_changes(self.base, new))
        self.assertIn("New sets: Brand New Set (ZZZ)", text)
        self.assertIn(f"({code}): ", text)
        self.assertIn("printings", text)

    def test_rules_change(self):
        new = copy.deepcopy(self.base)
        new["rules"] = {"effective": "January 1, 2099", "sha256": "0" * 64}
        lines = fp.describe_changes(self.base, new)
        self.assertEqual(len(lines), 1)
        self.assertIn("Comprehensive Rules updated", lines[0])
        self.assertIn("January 1, 2099", lines[0])

    def test_long_name_lists_are_capped(self):
        new = copy.deepcopy(self.base)
        new["banlists"]["modern"] = {"Banned": [f"Card {i:02d}" for i in range(fp.MAX_NAMES + 5)]}
        line = fp.describe_changes(self.base, new)[0]
        self.assertIn("and 5 more", line)


if __name__ == "__main__":
    unittest.main()
