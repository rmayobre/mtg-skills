"""Checks that keep the skill usable by any agent, not only Claude.

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "personal-tutor"
sys.path.insert(0, str(ROOT / "build"))

import build_db  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"
SPEC_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


class FrontmatterTests(unittest.TestCase):
    """Limits from https://agentskills.io/specification; some agents skip skills that break them."""

    def setUp(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        block = re.match(r"---\n(.*?)\n---\n", text, re.S).group(1)
        # One `key: value` per line, so no YAML library is needed.
        self.fields = dict(line.split(": ", 1) for line in block.splitlines())

    def test_only_spec_fields_within_limits(self):
        self.assertLessEqual(set(self.fields), SPEC_FIELDS)
        self.assertEqual(self.fields["name"], SKILL.name)
        self.assertLessEqual(len(self.fields["description"]), 1024)
        self.assertLessEqual(len(self.fields["compatibility"]), 500)

    def test_values_are_plain_yaml(self):
        for key, value in self.fields.items():
            # Strict YAML parsers reject an unquoted ": " or " #" inside a value.
            self.assertNotIn(": ", value, key)
            self.assertNotIn(" #", value, key)


class RunAnywhereTests(unittest.TestCase):
    def test_from_another_directory_with_a_legacy_code_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "mtg.sqlite"
            build_db.main(["--input", str(FIXTURE), "--out", str(db)])
            # ascii stands in for a Windows code page: neither has every character cards use.
            env = dict(os.environ, MTG_DB=str(db), PYTHONIOENCODING="ascii", PYTHONUTF8="0")
            run = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "mtg.py"), "sql", "SELECT char(8722) AS minus"],
                cwd=tmp, env=env, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("\u2212", run.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
