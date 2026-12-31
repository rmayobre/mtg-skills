"""Tests for full game simulation (forge.py): the simulate and forge commands.

Forge itself is never downloaded or run here: HTTP is faked, and a small Python
script stands in for `java`, printing log lines copied from real Forge 2.0.16 runs.

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "personal-tutor" / "scripts"
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(SCRIPTS))

import build_db  # noqa: E402
import decklist  # noqa: E402
import forge  # noqa: E402
import mtg  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"
JAR = "forge-gui-desktop-9.9.9-jar-with-dependencies.jar"

GAME_1 = """Mulligan: Ai(1)-red has kept a hand of 7 cards
Turn: Turn 1 (Ai(2)-green)
Phase: Ai(2)-green's Untap step
Land: Ai(2)-green played Forest (101)
Turn: Turn 2 (Ai(1)-red)
Mana: Mountain (12) - {T}: Add {R}.
Turn: Turn 3 (Ai(2)-green)
Life: Life: Ai(1)-red 3 > -3
Game Outcome: Match Duration 0m : 05s
Game Outcome: Turn 2
Game Outcome: Ai(1)-red has lost because life total reached 0
Game Outcome: Ai(2)-green has won because all opponents have lost
Match Result: Ai(1)-red: 0 Ai(2)-green: 1

Game Result: Game 1 ended in 6394 ms. Ai(2)-green has won!
"""
GAME_TIMEOUT = """Turn: Turn 1 (Ai(1)-red)
Stopping slow match as draw

Game Result: Game 2 ended in a Draw! Took 120002 ms.
"""
GAME_CRASH = """Turn: Turn 1 (Ai(1)-red)
java.lang.NullPointerException: Cannot invoke "x"
\tat forge.game.GameAction.startGame(GameAction.java:1)

Game Result: Game 3 ended in a Draw! Took 50 ms.
"""
HEADER = "Simulation mode\nAi(1)-red vs Ai(2)-green - three games of Constructed\n"

# Stands in for java. FAKE_FORGE picks what the "engine" does; the arguments are saved for checks.
FAKE_JAVA = '''#!{python}
import json, os, sys, time
if "-version" in sys.argv:
    print('openjdk version "' + os.environ.get("FAKE_JAVA_VERSION", "21.0.1") + '" 2026-01-01', file=sys.stderr)
    sys.exit(0)
args = sys.argv[1:]
deck_dir = args[args.index("-D") + 1]
with open(os.environ["FAKE_OUT"], "a") as f:
    decks = [open(os.path.join(deck_dir, d)).read() for d in ("deck1.dck", "deck2.dck")]
    f.write(json.dumps({{"args": args, "decks": decks, "dir": deck_dir}}) + "\\n")
mode = os.environ.get("FAKE_FORGE", "")
if mode == "broken":
    print("Error: Unable to access jarfile")
    sys.exit(1)
if mode == "missing":
    print('An unsupported card was requested: "Sol Ring" from "null". ')
print({header!r}, flush=True)
for i in range(int(args[args.index("-n") + 1])):
    print({game!r}, flush=True)
if mode == "hang":
    time.sleep(60)
'''


class ReaderTests(unittest.TestCase):
    def read(self, text):
        reader = forge.LogReader()
        return reader, [g for g in map(reader.feed, text.splitlines(True)) if g]

    def test_win_timeout_and_crash(self):
        _, games = self.read(HEADER + GAME_1 + GAME_TIMEOUT + GAME_CRASH)
        self.assertEqual([g["outcome"] for g in games], ["win", "timeout", "error"])
        win = games[0]
        self.assertEqual((win["winner"], win["first"], win["win_turn"]), (1, 1, 2))
        self.assertEqual(win["lost"], {0: "life total reached 0"})
        self.assertAlmostEqual(win["seconds"], 6.394)
        self.assertFalse([ln for ln in win["log"] if ln.startswith(("Phase:", "Mana:"))])
        self.assertIsNone(games[1]["winner"])

    def test_missing_cards_are_listed_once(self):
        reader, _ = self.read('An unsupported card was requested: "Zzz" from "null". \n' * 2 + HEADER)
        self.assertEqual(reader.missing, ["Zzz"])
        self.assertTrue(reader.started)

    def test_loss_reason_wordings(self):
        line = "Game Outcome: Ai(3)-C1 has lost due to accumulation of 21 damage from generals"
        self.assertEqual(forge.LOST.match(line).groups(), ("3", "accumulation of 21 damage from generals"))


class SummaryTests(unittest.TestCase):
    def test_only_finished_games_count(self):
        base = {"first": 0, "lost": {1: "life total reached 0"}, "seconds": 2.0, "log": []}
        games = [dict(base, winner=0, outcome="win", win_turn=4), dict(base, winner=0, outcome="win", win_turn=5),
                 dict(base, winner=None, outcome="draw", win_turn=None),
                 dict(base, winner=None, outcome="timeout", win_turn=None)]
        s = forge.summarize(games, ["a", "b"])
        self.assertEqual((s["finished"], s["draws"], s["timeouts"]), (3, 1, 1))
        self.assertEqual((s["decks"][0]["wins"], s["decks"][0]["avg_win_turn"]), (2, 4.5))
        self.assertAlmostEqual(s["decks"][0]["win_rate"], 0.667)
        self.assertEqual(s["decks"][1]["loss_reasons"], {"life total reached 0": 3})

    def test_wilson(self):
        low, high = forge.wilson(5, 10)
        self.assertAlmostEqual(low, 0.237, places=3)
        self.assertAlmostEqual(high, 0.763, places=3)
        self.assertEqual(forge.wilson(0, 0), (0.0, 1.0))


class DckTests(unittest.TestCase):
    def test_sections_and_names(self):
        deck = decklist.parse("Commander\n1 Atraxa, Grand Unifier\n\nDeck\n2 Sol Ring (C21) 263\n"
                              "1 A // B\n\nSideboard\n1 Black Lotus\n\nMaybeboard\n1 Forest\n")
        text = forge.to_dck(deck, "x", {"A // B": "A"})
        self.assertEqual(text, "[metadata]\nName=x\n[Commander]\n1 Atraxa, Grand Unifier\n"
                               "[Main]\n2 Sol Ring\n1 A\n[Sideboard]\n1 Black Lotus\n")
        self.assertEqual(forge.short_name("My [deck]\n=1"), "My deck 1")


@unittest.skipIf(os.name == "nt", "the fake java is a script with a #! line")
class CommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.db = Path(cls.tmp.name) / "mtg.sqlite"
        with contextlib.redirect_stdout(io.StringIO()):
            build_db.main(["--input", str(FIXTURE), "--out", str(cls.db)])

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(dir=self.tmp.name))
        self.out = self.dir / "calls.jsonl"
        home = self.dir / "Forge"
        (home / "res" / "ai").mkdir(parents=True)
        (home / "res" / "ai" / "Default.ai").write_text("")
        (home / JAR).write_text("")
        java = self.dir / "jdk" / "bin" / "java"
        java.parent.mkdir(parents=True)
        java.write_text(FAKE_JAVA.format(python=sys.executable, header=HEADER, game=GAME_1))
        java.chmod(java.stat().st_mode | stat.S_IXUSR)
        self.deck = self.dir / "red.txt"
        self.deck.write_text("20 Forest\n20 Lightning Bolt\n")
        self.env = {"FORGE_HOME": str(home), "JAVA_HOME": str(self.dir / "jdk"), "FAKE_OUT": str(self.out),
                    "FAKE_FORGE": "", "MTG_DB": str(self.db), "MTG_CACHE_DIR": str(self.dir / "cache")}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mtg.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        return [json.loads(line) for line in self.out.read_text().splitlines()]

    def test_simulate_reports_and_logs(self):
        logs = self.dir / "logs"
        code, out, err = self.run_cli("simulate", str(self.deck), str(self.deck), "--games", "5", "--jobs", "2",
                                      "--seed", "7", "--logs", str(logs), "--json")
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual((report["finished"], report["format"]), (5, "constructed"))
        self.assertEqual([d["wins"] for d in report["decks"]], [0, 5])
        self.assertEqual(len(list(logs.iterdir())), 5)
        calls = self.calls()
        shares = sorted(c["args"][c["args"].index("-n") + 1] for c in calls)
        seeds = sorted(c["args"][c["args"].index("-s") + 1] for c in calls)
        self.assertEqual((shares, seeds), (["2", "3"], ["7", "8"]))
        self.assertIn("-Dsentry.enabled=false", calls[0]["args"])
        self.assertIn("20 Lightning Bolt", calls[0]["decks"][0])
        self.assertFalse(Path(calls[0]["dir"]).exists(), "temporary folder is removed")

    def test_text_report(self):
        code, out, _ = self.run_cli("simulate", str(self.deck), str(self.deck), "--games", "2")
        self.assertEqual(code, 0)
        self.assertIn("2 wins, 100% (95% range 34% to 100%), wins on its turn 2.0", out)
        self.assertIn("Source: https://github.com/Card-Forge/forge", out)

    def test_commander(self):
        deck = self.dir / "cmd.txt"
        deck.write_text("Commander\n1 Atraxa, Grand Unifier\n\nDeck\n99 Forest\n")
        code, _, err = self.run_cli("simulate", str(deck), str(deck), "--games", "1")
        self.assertEqual(code, 0, err)
        args = self.calls()[0]["args"]
        self.assertEqual(args[args.index("-f") + 1], "commander")
        code, _, err = self.run_cli("simulate", str(deck), str(self.deck))
        self.assertEqual(code, 2)
        self.assertIn("red has no commander", err)
        self.assertEqual(self.run_cli("simulate", str(deck), str(deck), "--format", "modern")[0], 2)
        self.assertEqual(self.run_cli("simulate", str(deck), str(deck), "--format", "brawl")[0], 2)

    def test_missing_cards_stop_the_run_unless_allowed(self):
        os.environ["FAKE_FORGE"] = "missing"
        code, out, err = self.run_cli("simulate", str(self.deck), str(self.deck), "--games", "1")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("doesn't have: Sol Ring", err)
        code, out, _ = self.run_cli("simulate", str(self.deck), str(self.deck), "--games", "1", "--allow-missing")
        self.assertEqual(code, 0)
        self.assertIn("Played WITHOUT these cards", out)

    def test_time_limit_keeps_finished_games(self):
        os.environ["FAKE_FORGE"] = "hang"
        code, out, _ = self.run_cli("simulate", str(self.deck), str(self.deck), "--games", "1",
                                    "--max-minutes", "0.03", "--json")
        report = json.loads(out)
        self.assertEqual((code, report["stopped_early"], report["finished"]), (0, True, 1))

    def test_sigterm_cleans_up(self):
        proc = subprocess.Popen([sys.executable, str(SCRIPTS / "mtg.py"), "simulate", str(self.deck),
                                 str(self.deck), "--games", "1"], env=dict(os.environ, FAKE_FORGE="hang"),
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        for line in proc.stderr:
            if line.startswith("Game 1/1"):
                break
        proc.send_signal(signal.SIGTERM)
        proc.send_signal(signal.SIGTERM)
        proc.stderr.close()
        self.assertEqual(proc.wait(timeout=20), 143)
        self.assertFalse(Path(self.calls()[0]["dir"]).exists())

    def test_broken_engine_shows_its_output(self):
        os.environ["FAKE_FORGE"] = "broken"
        code, _, err = self.run_cli("simulate", str(self.deck), str(self.deck), "--games", "1")
        self.assertEqual(code, 2)
        self.assertIn("Unable to access jarfile", err)

    def test_bad_arguments(self):
        deck = str(self.deck)
        self.assertEqual(self.run_cli("simulate", deck)[0], 2)
        self.assertEqual(self.run_cli("simulate", deck, deck, "--games", "0")[0], 2)
        self.assertIn("This Forge has: Default", self.run_cli("simulate", deck, deck, "--ai", "Nope")[2])

    def test_status_and_old_java(self):
        code, out, _ = self.run_cli("forge")
        self.assertEqual(code, 0)
        self.assertIn("Forge 9.9.9", out)
        self.assertIn("Ready to simulate.", out)
        with mock.patch.dict(os.environ, FAKE_JAVA_VERSION="1.8.0_402", PATH=""):
            status = json.loads(self.run_cli("forge", "--json")[1])
            self.assertFalse(status["ready"])
            code, _, err = self.run_cli("simulate", str(self.deck), str(self.deck))
        self.assertEqual(code, 2)
        self.assertIn("found only Java 8", err)

    # ---- setup, with a tiny archive instead of the real 300 MB one

    def fake_archive(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:bz2") as tar:
            for name in (JAR, "forge-gui-mobile-dev-9.9.9-jar-with-dependencies.jar", "LICENSE.txt",
                         "res/ai/Default.ai", "res/adventure/big.png", "res/music/a.mp3", "../evil.txt"):
                info = tarfile.TarInfo(name)
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
        return buf.getvalue()

    def test_setup_falls_back_to_the_mirror_then_remove(self):
        del os.environ["FORGE_HOME"]
        data, urls = self.fake_archive(), []

        def fake(request, timeout):
            urls.append(request.full_url)
            if "github.com" in request.full_url:
                raise urllib.error.URLError("blocked")
            return contextlib.closing(io.BytesIO(data))

        with mock.patch.object(forge, "_urlopen", fake), \
                mock.patch.object(forge, "PINNED_SHA256", hashlib.sha256(data).hexdigest()):
            code, _, err = self.run_cli("forge", "setup")
            self.assertEqual(code, 0, err)
            self.assertEqual(self.run_cli("forge", "setup")[0], 0)  # already there: no download
        self.assertEqual(len(urls), 2)
        self.assertIn("sourceforge.net", urls[1])
        folder = forge.find_forge()
        self.assertEqual(sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()),
                         sorted([JAR, "LICENSE.txt", forge.MARKER, "res/ai/Default.ai"]))
        self.assertEqual([p.name for p in forge.install_root().iterdir()], [forge.PINNED_VERSION])
        self.assertFalse((forge.install_root() / "evil.txt").exists())
        self.assertEqual(self.run_cli("forge", "remove")[0], 0)
        self.assertEqual(forge.installed(), [])

    def test_setup_rejects_a_wrong_checksum(self):
        del os.environ["FORGE_HOME"]
        with mock.patch.object(forge, "_urlopen",
                               lambda r, timeout: contextlib.closing(io.BytesIO(self.fake_archive()))):
            code, _, err = self.run_cli("forge", "setup")
        self.assertEqual(code, 2)
        self.assertIn("checksum does not match", err)
        self.assertEqual(list(forge.install_root().iterdir()), [])

    def test_setup_latest_uses_the_release_digest(self):
        del os.environ["FORGE_HOME"]
        data = self.fake_archive()
        release = {"assets": [
            {"name": "forge-installer-9.9.9.jar", "digest": "sha256:00", "browser_download_url": "https://x/jar"},
            {"name": "forge-installer-9.9.9.tar.bz2", "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
             "browser_download_url": "https://github.com/x.tar.bz2"}]}

        def fake(request, timeout):
            body = json.dumps(release).encode() if request.full_url == forge.LATEST_API else data
            return contextlib.closing(io.BytesIO(body))

        with mock.patch.object(forge, "_urlopen", fake):
            code, _, err = self.run_cli("forge", "setup", "--latest")
        self.assertEqual(code, 0, err)
        self.assertEqual(forge.find_forge().name, "9.9.9")


if __name__ == "__main__":
    unittest.main()
