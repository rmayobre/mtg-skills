"""Tests for the Comprehensive Rules commands (rules, glossary) and build/fetch_rules.py.

Uses a small hand-made rules file, no download. Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import fetch_rules  # noqa: E402
import mtg  # noqa: E402
import rules as cr  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "MagicCompRules.sample.txt"


def run_cli(*args: str, rules_path: Path = FIXTURE) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        # No --db: the rules commands must work without the card database.
        code = mtg.main([*args, "--rules", str(rules_path)])
    return code, out.getvalue(), err.getvalue()


class ParseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = cr.load(FIXTURE)

    def test_effective_date(self):
        self.assertEqual(self.rules.effective, "November 6, 2026")

    def test_table_of_contents_is_skipped(self):
        # Each heading appears in the contents and in the body; only one entry each.
        numbers = [e["number"] for e in self.rules.entries]
        self.assertEqual(numbers.count("903"), 1)
        self.assertEqual(numbers[:3], ["1", "100", "100.1"])

    def test_example_lines_join_their_rule(self):
        text = self.rules.by_number["702.19b"]["text"]
        self.assertIn("\nExample: A 6/6 green creature", text)

    def test_lookup_rule_includes_subrules(self):
        self.assertEqual([e["number"] for e in self.rules.lookup("903.4")], ["903.4", "903.4a", "903.4b"])
        # 903.1 must not pick up 903.10's subrules
        self.assertEqual([e["number"] for e in self.rules.lookup("903.1")], ["903.1"])

    def test_lookup_number_forms(self):
        for q in ("903.4a", "CR 903.4a", "rule 903.4A", "903.4a."):
            self.assertEqual([e["number"] for e in self.rules.lookup(q)], ["903.4a"], q)
        self.assertEqual(self.rules.lookup("903")[0]["text"], "Commander")
        self.assertEqual([e["number"] for e in self.rules.lookup("9")], ["9", "903"])
        self.assertEqual(self.rules.lookup("999.9"), [])

    def test_search_ranks_phrase_first(self):
        found = [e["number"] for e in self.rules.search("commander damage")]
        self.assertEqual(found[0], "903.10a")
        self.assertIn("903.10", found)

    def test_search_matches_curly_apostrophes(self):
        found = [e["number"] for e in self.rules.search("doesn't change")]
        self.assertEqual(found, ["903.4a"])

    def test_glossary(self):
        self.assertEqual(len(self.rules.glossary), 4)
        ability = self.rules.find_terms("ability")[0]
        self.assertTrue(ability["text"].startswith("1. Text on an object"))
        self.assertIn("2. An activated", ability["text"])
        self.assertEqual([g["term"] for g in self.rules.find_terms("color identity")], ["Color Identity"])
        self.assertEqual([g["term"] for g in self.rules.find_terms("trampel")], ["Trample"])

    def test_numbered_glossary_lines_are_not_chapters(self):
        self.assertNotIn("2", self.rules.by_number)


class EncodingTests(unittest.TestCase):
    """The official TXT has come in several encodings; all should parse the same."""

    @classmethod
    def setUpClass(cls):
        cls.text = FIXTURE.read_text(encoding="utf-8")
        cls.expected = cr.Rules(cr.decode_rules_bytes(FIXTURE.read_bytes()))

    def check(self, raw: bytes):
        rules = cr.Rules(cr.decode_rules_bytes(raw))
        self.assertEqual(rules.entries, self.expected.entries)
        self.assertEqual(rules.glossary, self.expected.glossary)
        self.assertIn("’", rules.by_number["903.4a"]["text"])

    def test_utf8_bom_crlf(self):
        self.check(b"\xef\xbb\xbf" + self.text.replace("\n", "\r\n").encode("utf-8"))

    def test_stray_carriage_returns(self):
        self.check(self.text.replace("\n", "\r\r\n").encode("utf-8"))

    def test_utf16(self):
        self.check(self.text.replace("\n", "\r\n").encode("utf-16"))

    def test_windows_1252(self):
        self.check(self.text.encode("cp1252"))

    def test_mojibake(self):
        # UTF-8 bytes read as Windows-1252 and saved again as UTF-8.
        # Bytes Windows-1252 leaves undefined (0x9D in the closing quote) become U+009D.
        misread = "".join(bytes([b]).decode("cp1252", errors="ignore") or chr(b)
                          for b in self.text.encode("utf-8"))
        self.assertIn("\u00e2\u20ac\u2122", misread)  # what an apostrophe looks like now
        self.check(misread.encode("utf-8"))

    def test_odd_spaces_and_trailing_whitespace(self):
        raw = self.text.replace("Glossary\n", "Glossary  \n").replace("903.4a Color", "903.4a Color")
        self.check(raw.encode("utf-8"))


class CliTests(unittest.TestCase):
    def test_rules_by_number(self):
        code, out, _ = run_cli("rules", "903.4")
        self.assertEqual(code, 0)
        self.assertIn("effective November 6, 2026", out)
        self.assertIn("903.4. The Commander variant", out)
        self.assertIn("903.4b Reminder text", out)

    def test_rules_keyword_json(self):
        code, out, _ = run_cli("rules", "trample", "--json")
        data = json.loads(out)
        self.assertEqual([g["term"] for g in data["glossary"]], ["Trample"])
        # The keyword's heading first, then 702.19b, which says "trample" twice.
        self.assertEqual([r["number"] for r in data["rules"]], ["702.19", "702.19b", "702.19a"])

    def test_rules_keyword_skips_fuzzy_glossary(self):
        # A misspelling only matches the glossary by fuzzy match, which search skips.
        code, out, _ = run_cli("rules", "trampel", "--json")
        self.assertEqual(json.loads(out)["glossary"], [])

    def test_rules_contents(self):
        code, out, _ = run_cli("rules")
        self.assertIn("  903. Commander", out)

    def test_unknown_rule_suggests_nearby(self):
        code, _, err = run_cli("rules", "903.7")
        self.assertEqual(code, 2)
        self.assertIn("Nearby:", err)

    def test_glossary_command(self):
        code, out, _ = run_cli("glossary", "Commander")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Commander\n"))
        # Falls back to searching definitions.
        code, out, _ = run_cli("glossary", "scheme", "--json")
        self.assertEqual(code, 2)
        code, out, _ = run_cli("glossary", "mana symbols", "--json")
        self.assertEqual([g["term"] for g in json.loads(out)["glossary"]], ["Color Identity"])

    def test_missing_rules_file(self):
        code, _, err = run_cli("rules", "903.4", rules_path=Path("/nonexistent/rules.txt"))
        self.assertEqual(code, 2)
        self.assertIn("fetch_rules.py", err)


class FetchRulesTests(unittest.TestCase):
    def test_find_txt_url_from_page(self):
        page = """
          <a href="https://media.wizards.com/2026/downloads/MagicCompRules 20260601.txt">TXT</a>
          <a href="https://media.wizards.com/2026/downloads/MagicCompRules%2020261106.txt">TXT</a>
          <a href="https://media.wizards.com/2026/downloads/MagicCompRules 20261106.pdf">PDF</a>
        """
        self.assertEqual(fetch_rules.find_txt_url(page),
                         "https://media.wizards.com/2026/downloads/MagicCompRules%2020261106.txt")

    def test_find_txt_url_in_embedded_json(self):
        page = '{"url":"https:\\/\\/media.wizards.com\\/2026\\/downloads\\/MagicCompRules 20261106.txt"}'
        self.assertEqual(fetch_rules.find_txt_url(page),
                         "https://media.wizards.com/2026/downloads/MagicCompRules 20261106.txt")

    def test_find_txt_url_missing(self):
        with self.assertRaises(SystemExit):
            fetch_rules.find_txt_url("<html>no links</html>")

    def test_local_input_is_cleaned_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "MagicCompRules 20261106.txt"
            raw.write_bytes(b"\xef\xbb\xbf" + FIXTURE.read_bytes().replace(b"\n", b"\r\n"))
            out = Path(tmp) / "rules.txt"
            # The fixture is far smaller than the real rules, so the size check rejects it.
            with self.assertRaises(SystemExit):
                fetch_rules.main(["--input", str(raw), "--out", str(out)])
            self.assertFalse(out.exists())
            with contextlib.redirect_stdout(io.StringIO()):
                fetch_rules.main(["--input", str(raw), "--out", str(out), "--no-check"])
            cleaned = out.read_bytes()
            self.assertFalse(cleaned.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\r", cleaned)
            code, out_text, _ = run_cli("rules", "903.4a", rules_path=out)
            self.assertIn("903.4a Color identity", out_text)

    def test_html_error_page_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "page.txt"
            raw.write_text("<html><body>Access denied</body></html>", encoding="utf-8")
            with self.assertRaises(SystemExit):
                fetch_rules.main(["--input", str(raw), "--out", str(Path(tmp) / "rules.txt")])


if __name__ == "__main__":
    unittest.main()
