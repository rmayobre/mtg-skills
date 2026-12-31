"""Tests for dataset archives: packing, bundled data, and downloads with faked HTTP.

No network is used. Downloads go through dataset._urlopen, which these tests
replace with a fake that serves files from a temp "release" folder (or fails
like a sandbox without network).

Run: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "skills" / "personal-tutor" / "scripts"))

import build_db  # noqa: E402
import dataset  # noqa: E402
import make_dataset  # noqa: E402
import mtg  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "AllPrintings.sample.json"
RULES = ROOT / "tests" / "fixtures" / "MagicCompRules.sample.txt"
BASE = "https://example.test/releases/latest/download"


class FakeRelease:
    """Serves <BASE>/<name> from a folder; records every URL asked for."""

    def __init__(self, folder: Path, offline: bool = False):
        self.folder = folder
        self.offline = offline
        self.urls = []

    def __call__(self, request, timeout):
        url = request.full_url
        self.urls.append(url)
        if self.offline:
            raise urllib.error.URLError("Temporary failure in name resolution")
        path = self.folder / url.rsplit("/", 1)[1]
        if not path.exists():
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return io.BytesIO(path.read_bytes())


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.db = root / "en.sqlite"
        build_db.build(build_db.load_json(FIXTURE), ["English"], cls.db)
        cls.release = root / "release"
        cls.manifest = make_dataset.make(cls.db, RULES, "en", "v2.0.0", cls.release)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        # A fresh cache, skill data folder, and environment for each test.
        self.work = Path(tempfile.mkdtemp(dir=self.tmp.name))
        self.data_dir = self.work / "skill-data"
        self.data_dir.mkdir()
        env = {"MTG_CACHE_DIR": str(self.work / "cache"), "MTG_DATASET_URL": BASE}
        for key in ("MTG_DB", "MTG_RULES", "MTG_DATASET_LANG", "MTG_AUTO_UPDATE", "MTG_UPDATE_HOURS"):
            env[key] = ""
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        for key in ("MTG_DB", "MTG_RULES", "MTG_DATASET_LANG", "MTG_AUTO_UPDATE", "MTG_UPDATE_HOURS"):
            del os.environ[key]
        # Point mtg.py at the empty test data folder instead of the repo's.
        self.paths = mock.patch.multiple(
            mtg, DATA_DIR=self.data_dir, DEFAULT_DB=self.data_dir / "mtg.sqlite",
            DEFAULT_RULES=self.data_dir / "rules.txt", DEFAULT_DB_XZ=self.data_dir / "mtg.sqlite.xz")
        self.paths.start()
        mtg._ACTIVE.clear()

    def tearDown(self):
        self.paths.stop()
        self.env.stop()
        mtg._ACTIVE.clear()

    def run_cli(self, *args, fake=None):
        fake = fake or FakeRelease(self.release, offline=True)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(dataset, "_urlopen", fake), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mtg.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def bundle(self):
        shutil.copy(self.release / "mtg-dataset-en.tar.xz", self.data_dir)

    # ---------------------------------------------------------------- packing

    def test_schema_versions_match(self):
        self.assertEqual(dataset.SCHEMA_VERSION, build_db.SCHEMA_VERSION)

    def test_archive_layout_and_manifest(self):
        with tarfile.open(self.release / "mtg-dataset-en.tar.xz") as tar:
            self.assertEqual(sorted(tar.getnames()), ["NOTICE.md", "dataset.json", "mtg.sqlite", "rules.txt"])
        m = json.loads((self.release / "mtg-dataset-en.json").read_text(encoding="utf-8"))
        self.assertEqual(m["version"], "v2.0.0")
        self.assertEqual(m["language"], "en")
        self.assertEqual(m["schema_version"], dataset.SCHEMA_VERSION)
        self.assertEqual(m["sha256"], dataset.file_sha256(self.release / "mtg-dataset-en.tar.xz"))
        self.assertTrue(m["rules_effective"])
        self.assertIn("MTGJSON", m["credits"]["card_data"])
        self.assertIn("MIT", m["credits"]["card_data"])

    def test_skill_ships_mtgjson_license_notice(self):
        notice = (ROOT / "skills" / "personal-tutor" / "NOTICE.md").read_text(encoding="utf-8")
        self.assertIn("Copyright © 2018 – Present, Zach Halpern", notice)
        self.assertIn("The above copyright notice and this permission notice shall be included", notice)

    def test_skill_ships_the_project_license(self):
        # The GPL must travel with every copy, so the skill folder holds the root LICENSE too.
        text = (ROOT / "LICENSE").read_bytes()
        self.assertIn(b"GNU GENERAL PUBLIC LICENSE", text)
        self.assertEqual((ROOT / "skills" / "personal-tutor" / "LICENSE").read_bytes(), text)

    def test_third_party_licenses_match_notice(self):
        # The repo-level file and the shipped NOTICE.md must carry the same MTGJSON MIT text.
        def words(text):
            return " ".join(text.replace(">", " ").split())
        notice = words((ROOT / "skills" / "personal-tutor" / "NOTICE.md").read_text(encoding="utf-8"))
        third = (ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
        mit = third[third.index("Copyright ©"):third.index("SOFTWARE.\n```") + len("SOFTWARE.")]
        self.assertIn(words(mit), notice)

    def test_unexpected_archive_members_are_ignored(self):
        evil = self.work / "mtg-dataset-en.tar.xz"
        with tarfile.open(evil, "w:xz") as tar:
            for name in ("dataset.json", "mtg.sqlite"):
                tar.add(self.release / "mtg-dataset-en.json" if name == "dataset.json" else self.db, arcname=name)
            data = b"pwned"
            info = tarfile.TarInfo("../../escape.txt")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        ds = dataset.install_archive(evil, "bundled-en-test")
        self.assertEqual(sorted(p.name for p in ds.path.iterdir()), ["dataset.json", "mtg.sqlite"])
        self.assertFalse((self.work / "escape.txt").exists())

    # ---------------------------------------------------------------- bundled

    def test_bundled_dataset_works_offline(self):
        self.bundle()
        fake = FakeRelease(self.release, offline=True)
        code, out, err = self.run_cli("card", "Sol Ring", "--json", fake=fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["name"], "Sol Ring")
        self.assertIn("first run only", err)
        code, out, err = self.run_cli("rules", "903.4", fake=fake)
        self.assertEqual(code, 0, err)
        self.assertIn("903.4", out)
        # The daily check ran once and failed quietly; it isn't retried within the day.
        self.assertEqual(len(fake.urls), 1)
        code, out, err = self.run_cli("info", "--json", fake=fake)
        self.assertEqual(json.loads(out)["data_version"], "v2.0.0")
        self.assertEqual(json.loads(out)["data_source"], "bundled")

    def test_auto_update_can_be_turned_off(self):
        self.bundle()
        os.environ["MTG_AUTO_UPDATE"] = "0"
        fake = FakeRelease(self.release)
        code, _, err = self.run_cli("card", "Sol Ring", fake=fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.urls, [])

    # --------------------------------------------------------------- download

    def test_skill_without_data_downloads_on_first_use(self):
        fake = FakeRelease(self.release)
        code, out, err = self.run_cli("card", "Sol Ring", "--json", fake=fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["name"], "Sol Ring")
        self.assertIn("Updated card data to v2.0.0", err)
        self.assertEqual([u.rsplit("/", 1)[1] for u in fake.urls],
                         ["mtg-dataset-en.json", "mtg-dataset-en.tar.xz"])
        code, out, err = self.run_cli("data", "--json", fake=fake)
        status = json.loads(out)
        self.assertEqual(status["in_use"]["source"], "downloaded")
        self.assertEqual(status["latest_release_data"], "v2.0.0")

    def test_no_data_and_no_network_explains(self):
        code, out, err = self.run_cli("card", "Sol Ring")
        self.assertEqual(code, 2)
        self.assertIn("No card data found", err)
        self.assertIn("no network access", err)

    def home_only_env(self):
        """No MTG_CACHE_DIR: use a fake home cache and temp folder, as on a user's computer."""
        home, temp = self.work / "home-cache", self.work / "tmp"
        temp.mkdir()
        del os.environ["MTG_CACHE_DIR"]
        os.environ["XDG_CACHE_HOME"] = str(home)
        patcher = mock.patch.object(tempfile, "tempdir", str(temp))
        patcher.start()
        self.addCleanup(patcher.stop)
        return home / "mtg-skill", temp / "mtg-skill"

    def test_sandbox_reads_data_saved_by_an_earlier_run(self):
        # Codex's default sandbox: the home folder is readable but not writable, no network.
        home, temp = self.home_only_env()
        code, _, err = self.run_cli("card", "Sol Ring", fake=FakeRelease(self.release))
        self.assertEqual(code, 0, err)
        with mock.patch.object(dataset, "_can_write", return_value=False):
            self.assertEqual(dataset.cache_root(), temp)
            code, out, err = self.run_cli("card", "Sol Ring", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["name"], "Sol Ring")

    def test_bundle_unpacks_to_temp_when_home_is_read_only(self):
        home, temp = self.home_only_env()
        self.bundle()
        with mock.patch.object(dataset, "_can_write", return_value=False):
            code, _, err = self.run_cli("card", "Sol Ring")
        self.assertEqual(code, 0, err)
        self.assertTrue(list((temp / "datasets").glob("bundled-en-*")))

    def test_nowhere_to_write_explains(self):
        self.bundle()
        with mock.patch.object(tempfile, "mkdtemp", side_effect=OSError(30, "Read-only file system")):
            code, _, err = self.run_cli("card", "Sol Ring")
        self.assertEqual(code, 2)
        self.assertIn("Could not save card data", err)
        self.assertIn("outside the sandbox", err)

    def test_newer_release_replaces_bundled_data(self):
        self.bundle()
        newer = self.work / "newer-release"
        db2 = self.work / "newer.sqlite"
        shutil.copy(self.db, db2)
        import sqlite3
        with sqlite3.connect(db2) as c:
            c.execute("UPDATE meta SET value = '2999-01-01T00:00:00+00:00' WHERE key = 'built_at'")
        make_dataset.make(db2, RULES, "en", "v2.0.1", newer)
        code, out, err = self.run_cli("data", "update", fake=FakeRelease(newer))
        self.assertEqual(code, 0, err)
        self.assertIn("Downloaded card data v2.0.1", out)
        code, out, _ = self.run_cli("info", "--json")
        self.assertEqual(json.loads(out)["data_version"], "v2.0.1")
        # Asking again finds nothing newer.
        code, out, _ = self.run_cli("data", "update", fake=FakeRelease(newer))
        self.assertIn("up to date", out)

    def test_same_release_is_not_downloaded_again(self):
        self.bundle()
        fake = FakeRelease(self.release)
        code, out, err = self.run_cli("data", "update", fake=fake)
        self.assertIn("up to date", out)
        self.assertEqual(len(fake.urls), 1)  # only the small manifest

    def test_checksum_mismatch_is_rejected(self):
        bad = self.work / "bad-release"
        shutil.copytree(self.release, bad)
        m = json.loads((bad / "mtg-dataset-en.json").read_text(encoding="utf-8"))
        m["sha256"] = "0" * 64
        (bad / "mtg-dataset-en.json").write_text(json.dumps(m), encoding="utf-8")
        code, _, err = self.run_cli("data", "update", fake=FakeRelease(bad))
        self.assertEqual(code, 3)
        self.assertIn("checksum", err)
        self.assertEqual(dataset.installed("en"), [])
        self.assertEqual([p.name for p in dataset.datasets_dir().iterdir() if p.name.startswith(".")], [])

    def test_newer_schema_is_not_installed(self):
        self.bundle()
        future = self.work / "future-release"
        shutil.copytree(self.release, future)
        m = json.loads((future / "mtg-dataset-en.json").read_text(encoding="utf-8"))
        m["schema_version"] = dataset.SCHEMA_VERSION + 1
        m["built_at"] = "2999-01-01T00:00:00+00:00"
        (future / "mtg-dataset-en.json").write_text(json.dumps(m), encoding="utf-8")
        fake = FakeRelease(future)
        code, out, err = self.run_cli("card", "Sol Ring", fake=fake)
        self.assertEqual(code, 0, err)
        self.assertIn("needs a newer version of this skill", err)
        self.assertEqual(len(fake.urls), 1)  # never downloaded the archive

    def test_daily_interval(self):
        self.bundle()
        fake = FakeRelease(self.release)
        self.run_cli("info", fake=fake)
        self.run_cli("info", fake=fake)
        self.assertEqual(len(fake.urls), 1)
        state = dataset.read_state("en")
        state["checked_at"] = time.time() - 25 * 3600
        dataset._write_state("en", state)
        self.run_cli("info", fake=fake)
        self.assertEqual(len(fake.urls), 2)

    def test_language_choice_is_remembered(self):
        fake = FakeRelease(self.release)
        code, _, err = self.run_cli("data", "update", "--language", "de", fake=fake)
        self.assertEqual(code, 3)
        self.assertIn("404", err)
        self.assertEqual(dataset.chosen_language(self.data_dir), "de")
        os.environ["MTG_DATASET_LANG"] = "en"
        self.assertEqual(dataset.chosen_language(self.data_dir), "en")

    def test_local_build_wins_and_skips_network(self):
        self.bundle()
        shutil.copy(self.db, self.data_dir / "mtg.sqlite")
        fake = FakeRelease(self.release)
        code, out, err = self.run_cli("card", "Sol Ring", fake=fake)
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.urls, [])


if __name__ == "__main__":
    unittest.main()
