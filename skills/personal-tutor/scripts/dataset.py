"""Find, unpack, and update the card data (the "dataset") that mtg.py queries.

A dataset is one file, ``mtg-dataset-<lang>.tar.xz``, holding:

  dataset.json   what it is: language, version, schema, build date
  mtg.sqlite     the card database built from MTGJSON (build/build_db.py)
  rules.txt      the Comprehensive Rules (build/fetch_rules.py)
  NOTICE.md      credits, and MTGJSON's MIT license notice that must travel with its data

Every GitHub release attaches one per language, plus a small
``mtg-dataset-<lang>.json`` next to it with the archive's sha256. The names
never change, so ``releases/latest/download/<name>`` always means "newest".

Where mtg.py gets its data, first match wins:

  1. ``--db`` / ``$MTG_DB`` and ``--rules`` / ``$MTG_RULES`` (explicit paths)
  2. ``data/mtg.sqlite`` and ``data/rules.txt`` in the skill (local dev builds)
  3. the newest dataset for the chosen language, either
       - bundled: ``data/mtg-dataset-<lang>.tar.xz`` inside the skill
         (the claude.ai "bundle" zip), unpacked once into the cache folder, or
       - downloaded: fetched from the latest release into the cache folder

Updates: at most once a day (``$MTG_UPDATE_HOURS``), mtg.py asks the latest
release for ``mtg-dataset-<lang>.json``. If that dataset is newer than what is
installed, uses the same database schema as this copy of the skill, and its
checksum matches, it is downloaded and used from then on. Anything going wrong
(most often: the sandbox has no network) is ignored and the local data is used.
``$MTG_AUTO_UPDATE=0`` turns this off; ``mtg.py data update`` runs it by hand.

Standard library only (tarfile + lzma + urllib), Python 3.9+.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# The database layout this copy of the skill understands. Must equal
# SCHEMA_VERSION in build/build_db.py (a test checks). A newer dataset with a
# different schema is never installed: the skill itself has to be updated.
SCHEMA_VERSION = 2
# Layout of the archive itself (which files, what dataset.json holds).
DATASET_FORMAT = 1

RELEASES_URL = "https://github.com/rmayobre/personal-tutor/releases"
DEFAULT_BASE_URL = RELEASES_URL + "/latest/download"
DEFAULT_LANGUAGE = "en"
MEMBERS = ("dataset.json", "mtg.sqlite", "rules.txt", "NOTICE.md")

CHECK_TIMEOUT_SECONDS = 5       # the daily check must not hold up a query for long
DOWNLOAD_TIMEOUT_SECONDS = 60   # per network read, not for the whole download
DEFAULT_UPDATE_HOURS = 24
MAX_DOWNLOAD_BYTES = 200_000_000

# Generic client name on purpose: no user details leave the sandbox.
HEADERS = {"User-Agent": "mtg-skill/1.0 (agent skill)"}

# Hosts a download touches: github.com redirects release assets to one of these.
DOWNLOAD_HOSTS = "github.com, objects.githubusercontent.com and release-assets.githubusercontent.com"

# This skill runs in many agents, each with its own way to give a command more
# access. Error messages use these sentences (online.py shares the first one).
ALLOW_NETWORK = (
    "In an agent that sandboxes commands (Codex, for example), ask the user to approve "
    "running this command with network access. In the Claude app, they can turn it on under "
    "Settings > Capabilities."
)
ALLOW_WRITE = (
    "If commands are sandboxed here, ask the user to approve running this one outside the "
    "sandbox"
)


class DatasetError(Exception):
    """Something about finding, downloading, or unpacking data failed. Message is for the user."""


def archive_name(lang: str) -> str:
    return f"mtg-dataset-{lang}.tar.xz"


def manifest_name(lang: str) -> str:
    return f"mtg-dataset-{lang}.json"


# ---------------------------------------------------------------- local layout

def home_cache() -> Path:
    """~/.cache/mtg-skill: kept between sessions on a normal computer."""
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "mtg-skill"


def _can_write(folder: Path) -> bool:
    """Try a real write: some sandboxes block it even though os.access() says yes."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def cache_root() -> Path:
    """Folder where datasets are unpacked and downloaded to.

    $MTG_CACHE_DIR if set, else ~/.cache/mtg-skill, else the temp folder when
    the home folder is read-only (as in Codex's default sandbox).
    """
    explicit = os.environ.get("MTG_CACHE_DIR")
    if explicit:
        return Path(explicit)
    home = home_cache()
    if _can_write(home):
        return home
    try:
        return Path(tempfile.gettempdir()) / "mtg-skill"
    except OSError:
        return home  # nothing is writable, but data from an earlier run can still be read


def datasets_dir() -> Path:
    return cache_root() / "datasets"


def search_dirs() -> list:
    """Folders to look for installed datasets in, the writable one first.

    A sandboxed command may only be able to write to the temp folder, yet still
    read data that an earlier, unsandboxed run saved in the home cache.
    """
    dirs = [datasets_dir()]
    if not os.environ.get("MTG_CACHE_DIR"):
        home = home_cache() / "datasets"
        if home not in dirs:
            dirs.append(home)
    return dirs


class Dataset:
    """One unpacked dataset folder."""

    def __init__(self, path: Path, info: dict):
        self.path = path
        self.info = info

    @property
    def db(self) -> Path:
        return self.path / "mtg.sqlite"

    @property
    def rules(self) -> Path:
        return self.path / "rules.txt"

    @property
    def source(self) -> str:
        # Folder names start with "bundled-" or "download-" (see install_archive).
        return self.path.name.split("-", 1)[0].replace("download", "downloaded")

    def summary(self) -> dict:
        return {
            "language": self.info.get("language"),
            "version": self.info.get("version"),
            "built_at": self.info.get("built_at"),
            "mtgjson_date": self.info.get("mtgjson_date"),
            "rules_effective": self.info.get("rules_effective"),
            "source": self.source,
            "path": str(self.path),
        }


def read_info(folder: Path):
    try:
        with open(folder / "dataset.json", encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


def installed(lang: str) -> list:
    """Usable datasets in the cache for this language, newest build first."""
    found = []
    folders = [f for root in search_dirs() if root.is_dir() for f in root.iterdir()]
    for folder in folders:
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        info = read_info(folder)
        if (info and info.get("language") == lang
                and str(info.get("schema_version")) == str(SCHEMA_VERSION)
                and (folder / "mtg.sqlite").is_file()):
            found.append(Dataset(folder, info))
    found.sort(key=lambda d: str(d.info.get("built_at") or ""), reverse=True)
    return found


def bundled_archives(data_dir: Path) -> dict:
    """{lang: path} for datasets shipped inside the skill (the bundle zip)."""
    result = {}
    for path in sorted(data_dir.glob("mtg-dataset-*.tar.xz")):
        lang = path.name[len("mtg-dataset-"):-len(".tar.xz")]
        result[lang] = path
    return result


def chosen_language(data_dir: Path) -> str:
    """$MTG_DATASET_LANG, else the language last picked with `data update --language`,
    else the bundled dataset's language, else English."""
    env = os.environ.get("MTG_DATASET_LANG")
    if env:
        return env.strip().lower()
    for folder in search_dirs():
        try:
            saved = (folder / "language").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if saved:
            return saved
    bundled = bundled_archives(data_dir)
    if DEFAULT_LANGUAGE in bundled or not bundled:
        return DEFAULT_LANGUAGE
    return next(iter(bundled))


def save_language(lang: str) -> None:
    try:
        datasets_dir().mkdir(parents=True, exist_ok=True)
        (datasets_dir() / "language").write_text(lang + "\n", encoding="utf-8")
    except OSError as e:
        raise _write_error(e)


def _write_error(err: OSError) -> DatasetError:
    return DatasetError(f"Could not save card data in {datasets_dir()} ({err}). {ALLOW_WRITE}, "
                        f"or set MTG_CACHE_DIR to a folder it can write to.")


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def install_archive(archive: Path, folder_name: str) -> Dataset:
    """Unpack a dataset archive into datasets_dir()/folder_name and return it.

    Only the expected file names are read from the archive (never paths or
    links), so a damaged or hostile archive can't write anywhere else. It is
    unpacked into a temporary folder and renamed at the end, so an interrupted
    run never leaves a half-written dataset behind.
    """
    root = datasets_dir()
    final = root / folder_name
    if (final / "dataset.json").is_file():
        return Dataset(final, read_info(final) or {})
    try:
        root.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=root, prefix=".partial-"))
    except OSError as e:
        raise _write_error(e)
    try:
        try:
            with tarfile.open(archive, "r:xz") as tar:
                for member in tar.getmembers():
                    if member.name not in MEMBERS or not member.isfile():
                        continue
                    src = tar.extractfile(member)
                    with src, open(tmp / member.name, "wb") as out:
                        shutil.copyfileobj(src, out, length=1 << 20)
        except (tarfile.TarError, EOFError, OSError) as e:
            raise DatasetError(f"{archive.name} is not a readable dataset archive ({e})")
        info = read_info(tmp)
        if info is None or not (tmp / "mtg.sqlite").is_file():
            raise DatasetError(f"{archive.name} is missing dataset.json or mtg.sqlite")
        if int(info.get("format", 0)) > DATASET_FORMAT:
            raise DatasetError(f"{archive.name} needs a newer version of the skill ({RELEASES_URL})")
        try:
            os.replace(tmp, final)
        except OSError:
            # Another process unpacked the same dataset at the same moment; use theirs.
            if not (final / "dataset.json").is_file():
                raise
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return Dataset(final, read_info(final) or {})


def ensure_bundled(data_dir: Path, lang: str):
    """Unpack the skill's bundled dataset for `lang` (first run only). Returns it or None."""
    archive = bundled_archives(data_dir).get(lang)
    if archive is None:
        return None
    st = archive.stat()
    # Size and mtime in the folder name: a newer bundle unpacks again.
    name = f"bundled-{lang}-{st.st_size}-{int(st.st_mtime)}"
    for folder in search_dirs():
        info = read_info(folder / name)
        if info and (folder / name / "mtg.sqlite").is_file():
            return Dataset(folder / name, info)
    print("Unpacking card data (first run only)...", file=sys.stderr)
    return install_archive(archive, name)


def best(data_dir: Path, lang: str):
    """The dataset to use: newest of the bundled and downloaded copies, or None."""
    error = None
    try:
        ensure_bundled(data_dir, lang)
    except DatasetError as e:
        error = e  # e.g. nowhere to unpack to; data from an earlier run may still do
    found = installed(lang)
    if error and not found:
        raise error
    return found[0] if found else None


# --------------------------------------------------------------------- updates

def base_url() -> str:
    return (os.environ.get("MTG_DATASET_URL") or DEFAULT_BASE_URL).rstrip("/")


def auto_update_enabled() -> bool:
    return os.environ.get("MTG_AUTO_UPDATE", "1").strip().lower() not in ("0", "false", "no", "off")


def update_interval_seconds() -> float:
    raw = os.environ.get("MTG_UPDATE_HOURS", "")
    try:
        return float(raw) * 3600
    except ValueError:
        return DEFAULT_UPDATE_HOURS * 3600


def _state_path(lang: str) -> Path:
    return datasets_dir() / f"state-{lang}.json"


def read_state(lang: str) -> dict:
    try:
        with open(_state_path(lang), encoding="utf-8") as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(lang: str, state: dict) -> None:
    try:
        datasets_dir().mkdir(parents=True, exist_ok=True)
        tmp = _state_path(lang).with_suffix(".partial")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, _state_path(lang))
    except OSError:
        pass  # best effort: worst case we check again next run


def update_due(lang: str) -> bool:
    checked = read_state(lang).get("checked_at", 0)
    return time.time() - float(checked or 0) >= update_interval_seconds()


def _urlopen(request: urllib.request.Request, timeout: float):
    """Seam for tests: they replace this function to fake HTTP responses."""
    return urllib.request.urlopen(request, timeout=timeout)


def _network_error(url: str, err: Exception) -> DatasetError:
    if isinstance(err, urllib.error.HTTPError):
        if err.code == 404:
            return DatasetError(f"{url} was not found (HTTP 404). The latest release may not "
                                f"have a dataset for this language; see {RELEASES_URL}.")
        if err.code not in (403, 407):
            return DatasetError(f"{url} returned HTTP {err.code}.")
    reason = getattr(err, "reason", err)
    return DatasetError(
        f"Could not download card data from {url} ({reason}). This command probably has no "
        f"network access. {ALLOW_NETWORK} It needs {DOWNLOAD_HOSTS}. Or install the skill zip "
        f"that includes data (mtg-skill-bundle-<lang>.zip from {RELEASES_URL})."
    )


def fetch_manifest(lang: str) -> dict:
    url = f"{base_url()}/{manifest_name(lang)}"
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        with _urlopen(request, CHECK_TIMEOUT_SECONDS) as resp:
            manifest = json.loads(resp.read(1_000_000).decode("utf-8"))
    except (urllib.error.URLError, OSError) as e:
        raise _network_error(url, e)
    except ValueError:
        raise DatasetError(f"{url} is not valid JSON")
    if not isinstance(manifest, dict) or not manifest.get("sha256"):
        raise DatasetError(f"{url} does not describe a dataset")
    return manifest


def download_archive(lang: str, manifest: dict) -> Path:
    """Download the archive to a temp file in the cache and check its size and sha256."""
    url = f"{base_url()}/{manifest.get('archive') or archive_name(lang)}"
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        datasets_dir().mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=datasets_dir(), prefix=".download-", suffix=".tar.xz")
    except OSError as e:
        raise _write_error(e)
    tmp = Path(tmp_name)
    h = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(fd, "wb") as out, _urlopen(request, DOWNLOAD_TIMEOUT_SECONDS) as resp:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_DOWNLOAD_BYTES:
                    raise DatasetError(f"{url} is larger than expected; download stopped")
                h.update(chunk)
                out.write(chunk)
    except (urllib.error.URLError, OSError) as e:
        tmp.unlink(missing_ok=True)
        raise _network_error(url, e)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if h.hexdigest() != str(manifest["sha256"]).lower():
        tmp.unlink(missing_ok=True)
        raise DatasetError(f"{url} failed its checksum check (expected {manifest['sha256']}); "
                           "not installed. Try again later.")
    return tmp


def _remove_old_downloads(lang: str, keep: Path) -> None:
    for d in installed(lang):
        # Only next to the new one: another cache folder may be read-only.
        if d.source == "downloaded" and d.path != keep and d.path.parent == keep.parent:
            shutil.rmtree(d.path, ignore_errors=True)


def check_for_update(data_dir: Path, lang: str, force: bool = False) -> dict:
    """Install the latest release's dataset for `lang` if it is newer than ours.

    Returns {"status": ..., ...} where status is one of:
      skipped         not due yet (checked within $MTG_UPDATE_HOURS) and not forced
      up_to_date      the newest local dataset is at least as new as the release's
      updated         a newer dataset was downloaded and installed ("dataset" has it)
      needs_new_skill the release's dataset uses another database schema; update the skill
    Raises DatasetError when the check or download fails (for example, no network).
    """
    if not force and not update_due(lang):
        return {"status": "skipped"}
    state = {"checked_at": time.time(), "language": lang}
    try:
        manifest = fetch_manifest(lang)
    except DatasetError as e:
        state["error"] = str(e)
        _write_state(lang, state)
        raise
    state["latest"] = manifest
    current = best(data_dir, lang)
    try:
        if str(manifest.get("schema_version")) != str(SCHEMA_VERSION):
            result = {"status": "needs_new_skill", "latest": manifest}
        elif current and str(current.info.get("built_at") or "") >= str(manifest.get("built_at") or ""):
            result = {"status": "up_to_date", "dataset": current}
        else:
            tmp = download_archive(lang, manifest)
            try:
                ds = install_archive(tmp, f"download-{lang}-{str(manifest['sha256'])[:16]}")
            finally:
                tmp.unlink(missing_ok=True)
            _remove_old_downloads(lang, keep=ds.path)
            result = {"status": "updated", "dataset": ds}
    except DatasetError as e:
        state["error"] = str(e)
        _write_state(lang, state)
        raise
    _write_state(lang, state)
    return result


def describe(ds) -> str:
    """One line for messages: 'v1.2.3 (en, MTGJSON 2026-12-14)'."""
    if ds is None:
        return "none"
    info = ds.info
    return (f"{info.get('version') or 'unversioned'} ({info.get('language')}, "
            f"MTGJSON {info.get('mtgjson_date') or '?'}, {ds.source})")


def age_days(ds) -> float:
    """Days since the dataset was built, or -1 if unknown."""
    try:
        built = dt.datetime.fromisoformat(str(ds.info.get("built_at")))
    except (TypeError, ValueError):
        return -1
    if built.tzinfo is None:
        built = built.replace(tzinfo=dt.timezone.utc)
    return (dt.datetime.now(dt.timezone.utc) - built).total_seconds() / 86400
