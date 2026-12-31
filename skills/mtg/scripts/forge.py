"""Full games between decks, played by the Forge rules engine (`forge` and `simulate`).

Forge (https://github.com/Card-Forge/forge) is a free, open-source Magic rules
engine written in Java, with a computer player and a command-line "sim" mode that
needs no screen. This module does not contain any of it. It:

1. finds Forge, or downloads it when asked (`mtg.py forge setup`, about 300 MB),
2. writes the decks in Forge's .dck format,
3. runs `java -jar forge... sim` as a separate process, several at once if useful,
4. reads the game log it prints and adds up who won, how fast, and why.

Where Forge is looked for, first match wins:
  $FORGE_HOME      a Forge folder the user already has
  <cache>/forge/   what `forge setup` installed (~/.cache/mtg-skill/forge)

Forge is licensed under GPL-3.0. It is downloaded by the user from the Forge
project and run unmodified as its own program; nothing of it ships with the skill.

Standard library only, Python 3.9+. Needs Java 17+ to play games.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path, PurePosixPath

import dataset
import decklist

FORGE_SITE = "https://github.com/Card-Forge/forge"
LATEST_API = "https://api.github.com/repos/Card-Forge/forge/releases/latest"
MIN_JAVA = 17

# The version `forge setup` installs, with its checksum. When raising it, play a
# few games first: the parser below reads Forge's English log messages.
PINNED_VERSION = "2.0.16"
PINNED_SHA256 = "feb1338c2f4a8c62e9289b6270caa7fcc38f2441d5ec4d7cff237c2c1a3b15d0"
# Same file in both places; the checksum above decides whether it is accepted.
DOWNLOAD_URLS = (
    FORGE_SITE + "/releases/download/forge-{v}/forge-installer-{v}.tar.bz2",
    "https://sourceforge.net/projects/forge-engine.mirror/files/forge-{v}/forge-installer-{v}.tar.bz2/download",
)
DOWNLOAD_SIZE = "about 300 MB"
MAX_DOWNLOAD_BYTES = 1_000_000_000

JAR_GLOB = "forge-gui-desktop-*-jar-with-dependencies.jar"
MARKER = "mtg-skill-forge.json"  # written last, so its presence means a complete install
# Parts of Forge that simulations never read (adventure mode and music, ~155 MB).
SKIPPED_FOLDERS = ("res/adventure/", "res/music/")

# --format values -> Forge game type. Anything else is a normal two-player game.
COMMANDER_LIKE = {"commander", "paupercommander", "predh"}
UNSUPPORTED = {"brawl", "standardbrawl", "oathbreaker", "duel"}

MB_PER_GAME = 2048  # Java heap per process; measured use is about 0.9 GB


class ForgeError(Exception):
    """Forge can't be found, installed or run. The message is for the user."""


# ------------------------------------------------------------ finding Forge, Java

def install_root() -> Path:
    return dataset.cache_root() / "forge"


def find_jar(folder: Path):
    jars = sorted(folder.glob(JAR_GLOB)) if folder.is_dir() else []
    return jars[-1] if jars and (folder / "res").is_dir() else None


def _version_key(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def installed() -> list:
    """Folders that `forge setup` completed, newest version first."""
    roots = [install_root()]
    if not os.environ.get("MTG_CACHE_DIR"):
        # A sandboxed run may write only to the temp folder but can read the home cache.
        home = dataset.home_cache() / "forge"
        if home not in roots:
            roots.append(home)
    found = [f for root in roots if root.is_dir() for f in root.iterdir()
             if (f / MARKER).is_file() and find_jar(f)]
    return sorted(found, key=lambda f: _version_key(f.name), reverse=True)


def find_forge() -> Path:
    """The Forge folder to use, or ForgeError explaining how to get one."""
    explicit = os.environ.get("FORGE_HOME")
    if explicit:
        folder = Path(explicit).expanduser()
        if not find_jar(folder):
            raise ForgeError(f"FORGE_HOME is {folder}, but there is no {JAR_GLOB} next to a res folder there.")
        return folder.resolve()
    found = installed()
    if not found:
        raise ForgeError(
            f"Forge, the engine that plays the games, is not installed. `mtg.py forge setup` downloads it "
            f"from {FORGE_SITE} ({DOWNLOAD_SIZE}; ask the user first). If they already have Forge, set "
            f"FORGE_HOME to its folder.")
    return found[0]


def forge_version(folder: Path) -> str:
    match = re.search(r"desktop-(.+)-jar-with", find_jar(folder).name)
    return match.group(1) if match else "unknown"


def java_major(java: str):
    """Major version of a java executable, or None if it does not run."""
    try:
        run = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r'version "(\d+)(?:\.(\d+))?', run.stderr + run.stdout)
    if run.returncode or not match:
        return None
    major = int(match.group(1))
    return int(match.group(2) or 0) if major == 1 else major  # "1.8" means Java 8


def find_java() -> tuple:
    """(path, major version) of a new enough Java: $JAVA_HOME first, then the PATH."""
    candidates = []
    if os.environ.get("JAVA_HOME"):
        exe = "java.exe" if os.name == "nt" else "java"
        candidates.append(str(Path(os.environ["JAVA_HOME"]) / "bin" / exe))
    if shutil.which("java"):
        candidates.append(shutil.which("java"))
    seen = []
    for java in candidates:
        major = java_major(java)
        if major and major >= MIN_JAVA:
            return java, major
        if major:
            seen.append(str(major))
    have = f" (found only Java {', '.join(seen)})" if seen else ""
    raise ForgeError(f"Forge needs Java {MIN_JAVA} or newer{have}. The user can get it from "
                     f"https://adoptium.net or their package manager; JAVA_HOME can point to it.")


# --------------------------------------------------------------------- installing

def _urlopen(request, timeout):
    """Seam for tests: they replace this function to fake HTTP responses."""
    return urllib.request.urlopen(request, timeout=timeout)


def latest_release() -> dict:
    """{version, url, sha256} of Forge's newest stable release, from the GitHub API."""
    request = urllib.request.Request(LATEST_API, headers=dataset.HEADERS)
    try:
        with _urlopen(request, 30) as resp:
            release = json.loads(resp.read(5_000_000).decode("utf-8"))
    except (OSError, ValueError) as e:
        raise ForgeError(f"Could not look up the latest Forge release at {LATEST_API} ({e}). "
                         f"Without --latest, setup installs version {PINNED_VERSION}.")
    for asset in release.get("assets") or []:
        match = re.fullmatch(r"forge-installer-([\w.]+)\.tar\.bz2", asset.get("name") or "")
        digest = str(asset.get("digest") or "")
        if match and digest.startswith("sha256:"):
            return {"version": match.group(1), "url": asset["browser_download_url"], "sha256": digest[7:]}
    raise ForgeError(f"The latest Forge release has no download with a checksum; see {FORGE_SITE}/releases. "
                     f"Without --latest, setup installs version {PINNED_VERSION}.")


def _download(url: str, out: Path) -> str:
    """Save url to out and return its sha256."""
    request = urllib.request.Request(url, headers=dataset.HEADERS)
    digest, size, next_note = hashlib.sha256(), 0, 50
    with _urlopen(request, 60) as resp, open(out, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                return digest.hexdigest()
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise ForgeError(f"{url} is larger than expected; download stopped")
            digest.update(chunk)
            f.write(chunk)
            if size >> 20 >= next_note:
                print(f"  {size >> 20} MB", file=sys.stderr)
                next_note += 50


def _unpack(archive: Path, folder: Path) -> None:
    """Unpack what simulations need. Only plain files inside `folder` are written."""
    with tarfile.open(archive, "r:bz2") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts or not path.parts:
                continue
            name = str(path)
            top_level_jar = len(path.parts) == 1 and name.endswith(".jar")
            if top_level_jar and not path.match(JAR_GLOB):
                continue  # adventure mode, editors
            if name.startswith(SKIPPED_FOLDERS):
                continue
            target = folder.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, length=1 << 20)


def setup(latest: bool = False) -> Path:
    """Download, check and unpack Forge. Returns its folder (at once if already there)."""
    if latest:
        release = latest_release()
        version, sha256, urls = release["version"], release["sha256"], [release["url"]]
    else:
        version, sha256 = PINNED_VERSION, PINNED_SHA256
        urls = [u.format(v=version) for u in DOWNLOAD_URLS]
    for folder in installed():
        if folder.name == version:
            return folder
    root = install_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=root, prefix=".partial-"))
    except OSError as e:
        raise ForgeError(f"Could not write to {root} ({e}). {dataset.ALLOW_WRITE}, "
                         f"or set MTG_CACHE_DIR to a folder it can write to.")
    try:
        archive, errors = tmp / "forge.tar.bz2", []
        for url in urls:
            print(f"Downloading Forge {version} ({DOWNLOAD_SIZE}) from {url}", file=sys.stderr)
            try:
                got = _download(url, archive)
            except (urllib.error.URLError, OSError) as e:
                errors.append(f"{url}: {getattr(e, 'reason', e)}")
                continue
            if got == sha256.lower():
                break
            errors.append(f"{url}: checksum does not match, not installed")
        else:
            raise ForgeError("Could not download Forge.\n  " + "\n  ".join(errors)
                             + f"\nIf this command has no network: {dataset.ALLOW_NETWORK}")
        print("Unpacking...", file=sys.stderr)
        folder = tmp / "forge"
        try:
            _unpack(archive, folder)
        except (tarfile.TarError, EOFError, OSError) as e:
            raise ForgeError(f"Could not unpack Forge into {root} ({e}). It needs about 1 GB free while installing.")
        if not find_jar(folder):
            raise ForgeError("The Forge download does not have the files simulations need; "
                             "its layout may have changed. Try without --latest.")
        (folder / MARKER).write_text(json.dumps({"version": version, "sha256": sha256}), encoding="utf-8")
        final = root / version
        if final.exists():
            shutil.rmtree(final)  # incomplete: `installed()` did not list it
        os.replace(folder, final)
        return final
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# -------------------------------------------------------------------------- decks

def to_dck(deck: decklist.Deck, name: str, names: dict = None) -> str:
    """A decklist.Deck in Forge's .dck format. `names` maps card name -> name Forge uses.

    Set codes are left out: Forge then picks any printing, so a set it does not
    know never costs the deck a card.
    """
    names = names or {}
    lines = ["[metadata]", f"Name={name}"]
    for header, sections in (("Commander", ("commander",)), ("Main", ("main",)),
                             ("Sideboard", ("companion", "side"))):
        lines.append(f"[{header}]")
        lines += [f"{qty} {names.get(card, card)}" for card, qty in deck.counts(*sections).items()]
    return "\n".join(lines) + "\n"


def short_name(raw: str) -> str:
    """A deck name that is safe in a .dck file and in Forge's log lines."""
    return " ".join(re.sub(r"[^\w '-]", " ", raw).split())[:40] or "Deck"


# ------------------------------------------------------------ reading Forge's output

RESULT = re.compile(r"^Game Result: Game \d+ ended in (?:(?P<ms>\d+) ms\. Ai\((?P<winner>\d+)\)-.* has won!"
                    r"|a Draw! Took (?P<draw_ms>\d+) ms)")
TURN = re.compile(r"^Turn: Turn \d+ \(Ai\((\d+)\)-")
LOST = re.compile(r"^Game Outcome: Ai\((\d+)\)-.*? has lost (?:because |due to )?(.+?)\s*$")
MISSING_CARD = re.compile(r'^An unsupported card was requested: "(.+?)" from ')
STARTED = re.compile(r"^Ai\(1\)-.* - .+ of \w+")
CRASH = re.compile(r"^(?:Exception in thread .*|[a-z]\w*(?:\.\w+)+(?:Exception|Error)\b.*)")


class LogReader:
    """Turns the lines one Forge process prints into game results."""

    def __init__(self):
        self.missing = []      # cards Forge does not have, in order
        self.started = False   # decks are loaded and the first game begins
        self._reset()

    def _reset(self):
        self.first = None      # who took the first turn
        self.turns = Counter()  # turns each player took
        self.lost, self.log = {}, []
        self.problem = None

    def feed(self, line: str):
        """Returns a game dict when this line ends a game, else None."""
        line = line.rstrip("\r\n")
        match = MISSING_CARD.match(line)
        if match and match.group(1) not in self.missing:
            self.missing.append(match.group(1))
        if not self.started:
            self.started = bool(STARTED.match(line))
            return None
        if line.startswith("Stopping slow match"):
            self.problem = "timeout"
        elif CRASH.match(line):
            self.problem = self.problem or "error"
        elif TURN.match(line):
            player = int(TURN.match(line).group(1)) - 1
            self.first = player if self.first is None else self.first
            self.turns[player] += 1
        elif LOST.match(line):
            player, why = LOST.match(line).groups()
            self.lost[int(player) - 1] = why
        # Every step and mana payment is logged too; leaving those out keeps logs readable.
        if line and not line.startswith(("Phase: ", "Mana: ", "Warning: ")):
            self.log.append(line)
        match = RESULT.match(line)
        if not match:
            return None
        won = match.group("winner")
        game = {
            "winner": int(won) - 1 if won else None,
            "outcome": "win" if won else (self.problem or "draw"),
            "first": self.first, "lost": self.lost,
            "win_turn": self.turns[int(won) - 1] if won else None,  # the winner's own turn count
            "seconds": int(match.group("ms") or match.group("draw_ms")) / 1000, "log": self.log,
        }
        self._reset()
        return game


# ------------------------------------------------------------------ running games

def default_jobs(games: int) -> int:
    """Processes to run at once. Each needs ~15 s to start, so a few games stay in one."""
    jobs = min(4, (os.cpu_count() or 2) // 2, games // 4)
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            free_kb = int(re.search(r"MemAvailable:\s+(\d+)", f.read()).group(1))
        jobs = min(jobs, free_kb // 1024 // MB_PER_GAME)
    except (OSError, AttributeError):
        pass  # not Linux
    return max(1, jobs)


def _command(java: str, forge: Path, home: Path, deck_dir: Path, files: list, games: int, opts: dict) -> list:
    cmd = [java, f"-Xmx{MB_PER_GAME}m",
           f"-Duser.home={home}",         # keep the user's own Forge settings and decks out of it
           "-Dsentry.enabled=false",      # Forge starts a crash reporter by default; send nothing
           "-Djava.awt.headless=true", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
           "-Dio.netty.tryReflectionSetAccessible=true",
           "-jar", str(find_jar(forge)), "sim",
           "-D", str(deck_dir), "-d", *files,
           "-f", opts["type"], "-n", str(games), "-c", str(opts["game_timeout"])]
    if opts.get("ai"):
        cmd += ["-a"] + [opts["ai"]] * len(files)
    if opts.get("monte_carlo"):
        cmd += ["-mc", "on"]
    if opts.get("seed") is not None:
        cmd += ["-s", str(opts["seed"])]
    return cmd


def play(java: str, forge: Path, decks: list, games: int, **kwargs) -> dict:
    """Play `games` games between decks (list of .dck texts).

    Returns {"games": [...], "missing": [...], "stopped": bool}. Stops early,
    keeping the finished games, when max_seconds is up.
    """
    run = play_matches(java, forge, [(decks, games)], **kwargs)
    return {"games": run["matches"][0]["games"], "missing": run["missing"], "stopped": run["stopped"]}


def _chunks(matches: list, jobs: int) -> list:
    """[(match index, games)], one per Forge process: every match gets a fair share of the jobs."""
    out = []
    for i, (_, games) in enumerate(matches):
        parts = min(games, max(1, jobs // len(matches) + (1 if i < jobs % len(matches) else 0)))
        out.append([(i, games // parts + (1 if j < games % parts else 0)) for j in range(parts)])
    # Interleave, so that the first processes cover as many matches as possible.
    return [part[n] for n in range(max(map(len, out))) for part in out if n < len(part)]


def play_matches(java: str, forge: Path, matches: list, *, jobs: int, max_seconds: float,
                 allow_missing: bool = False, on_game=None, **opts) -> dict:
    """Play several matches, `jobs` Forge processes at a time. `matches` is [(list of .dck texts, games)].

    Returns {"matches": [{"games": [...], "missing": [...]}], "missing": [...], "stopped": bool}.
    Each game dict also has its "match" index. When processes have to wait for
    their turn, max_seconds is split between them so that no match goes unplayed.
    """
    results = [{"games": [], "missing": []} for _ in matches]
    missing, stopped, played = [], False, 0
    chunks = _chunks(matches, max(1, jobs))
    jobs = max(1, min(jobs, len(chunks)))
    waiting = list(enumerate(chunks))
    seconds_each = max_seconds / math.ceil(len(chunks) / jobs)
    running, lines = {}, queue.Queue()  # process number -> its state

    def on_sigterm(*_):
        # An agent's command timeout sends SIGTERM, sometimes twice. Exit normally, once, so
        # that `finally` below stops Forge and cleans up.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        sys.exit(143)

    old_handler = signal.signal(signal.SIGTERM, on_sigterm)
    tmp = Path(tempfile.mkdtemp(prefix="mtg-sim-"))
    files = []
    for m, (decks, _) in enumerate(matches):
        folder = tmp / f"match{m}"
        folder.mkdir()
        files.append([f"deck{i}.dck" for i in range(1, len(decks) + 1)])
        for name, text in zip(files[m], decks):
            (folder / name).write_text(text, encoding="utf-8")

    def pump(index, stream):
        for line in stream:
            lines.put((index, line))
        lines.put((index, None))

    def start(index, match, share):
        home = tmp / f"home{index}"
        home.mkdir()
        job_opts = dict(opts)
        if opts.get("seed") is not None:
            job_opts["seed"] = opts["seed"] + index
        # On Windows Forge uses these two folders instead of user.home.
        env = dict(os.environ, APPDATA=str(home), LOCALAPPDATA=str(home))
        proc = subprocess.Popen(
            _command(java, forge, home, tmp / f"match{match}", files[match], share, job_opts),
            cwd=forge, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        running[index] = {"proc": proc, "match": match, "reader": LogReader(),
                          "deadline": time.monotonic() + seconds_each}
        threading.Thread(target=pump, args=(index, proc.stdout), daemon=True).start()

    tail = []  # last lines, to explain a run that produced nothing
    try:
        while waiting or running:
            while waiting and len(running) < jobs:
                index, (match, share) = waiting.pop(0)
                start(index, match, share)
            now = time.monotonic()
            for index in [i for i, state in running.items() if now > state["deadline"]]:
                _stop(running.pop(index)["proc"])
                stopped = True
            if not running:
                continue
            try:
                wait = min(state["deadline"] for state in running.values()) - now
                index, line = lines.get(timeout=max(0.01, wait))
            except queue.Empty:
                continue
            state = running.get(index)
            if state is None:
                continue  # a late line from a process that was stopped
            if line is None:
                state["proc"].wait()
                del running[index]
                continue
            if line.strip():
                tail = (tail + [line.rstrip()])[-8:]
            reader, result = state["reader"], results[state["match"]]
            game = reader.feed(line)
            for card in reader.missing:
                if card not in result["missing"]:
                    result["missing"].append(card)
                if card not in missing:
                    missing.append(card)
            if reader.started and result["missing"] and not allow_missing:
                if not played:
                    return {"matches": results, "missing": missing, "stopped": False}
                # Keep what other matches have finished; this one is reported as not played.
                _stop(running.pop(index)["proc"])
                continue
            if game:
                played += 1
                game["match"] = state["match"]
                result["games"].append(game)
                if on_game:
                    on_game(played, game)
    except OSError as e:
        raise ForgeError(f"Could not run Forge with {java}: {e}")
    finally:
        for state in running.values():
            _stop(state["proc"])
        shutil.rmtree(tmp, ignore_errors=True)
        signal.signal(signal.SIGTERM, old_handler)
    if not played and not stopped:
        raise ForgeError("Forge stopped without finishing a game. Its last output was:\n  " + "\n  ".join(tail))
    return {"matches": results, "missing": missing, "stopped": stopped}


def _stop(proc) -> None:
    if proc.poll() is None:
        proc.kill()
    proc.wait()


# ------------------------------------------------------------------------ results

def wilson(wins: int, n: int, z: float = 1.96) -> tuple:
    """95% confidence interval for a win rate (Wilson score), as fractions."""
    if not n:
        return 0.0, 1.0
    p, z2 = wins / n, z * z
    mid = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def _mean(values: list):
    return round(sum(values) / len(values), 1) if values else None


def summarize(games: list, names: list) -> dict:
    """Totals per deck. Timed-out and crashed games are counted but not in win rates."""
    finished = [g for g in games if g["outcome"] in ("win", "draw")]
    decks = []
    for i, name in enumerate(names):
        won = [g for g in finished if g["winner"] == i]
        started = [g for g in finished if g["first"] == i]
        low, high = wilson(len(won), len(finished))
        decks.append({
            "deck": name, "wins": len(won),
            "win_rate": round(len(won) / len(finished), 3) if finished else None,
            "win_rate_95": [round(low, 3), round(high, 3)],
            "avg_win_turn": _mean([g["win_turn"] for g in won]),
            "games_going_first": len(started),
            "wins_going_first": sum(g["winner"] == i for g in started),
            "loss_reasons": dict(Counter(g["lost"][i] for g in finished if i in g["lost"]).most_common()),
        })
    return {
        "finished": len(finished),
        "draws": sum(g["outcome"] == "draw" for g in games),
        "timeouts": sum(g["outcome"] == "timeout" for g in games),
        "errors": sum(g["outcome"] == "error" for g in games),
        "avg_seconds_per_game": _mean([g["seconds"] for g in games]),
        "decks": decks,
    }


# ----------------------------------------------------------------------- commands

def register(sub, common, mtg) -> None:
    """Add the two commands. `mtg` is the mtg.py module (load_deck, emit, UsageError...)."""

    def guarded(func):
        def run(conn, args):
            try:
                func(conn, args, mtg)
            except ForgeError as e:
                raise mtg.UsageError(str(e))
        return run

    p = sub.add_parser("simulate", parents=[common], help="Play full AI-vs-AI games between decks (needs Forge)",
                       description="Plays full games between two or more decks with the Forge rules engine and "
                                   "reports win rates. Needs Java 17+ and `mtg.py forge setup` once.")
    p.add_argument("decks", nargs="+", metavar="DECK",
                   help="Decklist files (or '-', or Moxfield/Archidekt URLs), one per player")
    p.add_argument("--games", type=int, default=10, help="Games to play (default 10)")
    p.add_argument("--format", help="commander (default if a deck has a commander), or any 60- or 40-card format")
    p.add_argument("--commander", action="append", metavar="NAME",
                   help="Commander for a deck that doesn't list one; repeat in deck order ('' to skip a deck)")
    p.add_argument("--max-minutes", type=float, default=8,
                   help="Stop after this long and report the games finished so far (default 8)")
    p.add_argument("--game-timeout", type=int, help="Seconds before one game is given up "
                                                    "(default 120, commander 300)")
    p.add_argument("--jobs", type=int, help="Games to play at once (default: from CPU and memory; ~1-2 GB each)")
    p.add_argument("--ai", metavar="PROFILE", help="Forge AI profile, e.g. Default, Cautious, Reckless")
    p.add_argument("--monte-carlo", action="store_true", help="Forge's slower AI that tries out its plays first")
    p.add_argument("--seed", type=int, help="Random seed")
    p.add_argument("--logs", metavar="DIR", help="Save each game's play-by-play as a text file here")
    p.add_argument("--allow-missing", action="store_true", help="Play without the cards Forge doesn't have")
    p.set_defaults(func=guarded(cmd_simulate))

    p = sub.add_parser("forge", parents=[common], help="The Forge engine used by simulate: status, setup, remove",
                       description="status (default) shows whether Forge and Java are ready. setup downloads "
                                   f"Forge {PINNED_VERSION} ({DOWNLOAD_SIZE}). remove deletes what setup installed.")
    p.add_argument("action", nargs="?", choices=["status", "setup", "remove"], default="status")
    p.add_argument("--latest", action="store_true", help="setup: newest Forge release, for just-released cards")
    # manages_data skips the daily card data check, which has nothing to do with Forge.
    p.set_defaults(func=guarded(cmd_forge), needs_db=False, manages_data=True)


def cmd_forge(conn, args, mtg) -> None:
    if args.action == "setup":
        find_java()  # say so before a 300 MB download that could not be used
        folder = setup(args.latest)
        mtg.emit(args, {"version": forge_version(folder), "path": str(folder)},
                 f"Forge {forge_version(folder)} is ready in {folder}\nSource: {FORGE_SITE} (GPL-3.0)")
        return
    if args.action == "remove":
        folders = installed()
        try:
            for folder in folders:
                shutil.rmtree(folder)
        except OSError as e:
            raise ForgeError(f"Could not delete {folder} ({e}). {dataset.ALLOW_WRITE}.")
        mtg.emit(args, {"removed": [str(f) for f in folders]},
                 "\n".join(f"Removed {f}" for f in folders) or "Nothing to remove.")
        return
    status, lines = {"forge": None, "java": None}, []
    try:
        folder = find_forge()
        status["forge"] = {"version": forge_version(folder), "path": str(folder)}
        lines.append(f"Forge {forge_version(folder)}: {folder}")
    except ForgeError as e:
        lines.append(str(e))
    try:
        java, major = find_java()
        status["java"] = {"version": major, "path": java}
        lines.append(f"Java {major}: {java}")
    except ForgeError as e:
        lines.append(str(e))
    status["ready"] = bool(status["forge"] and status["java"])
    lines.append("Ready to simulate." if status["ready"] else "Not ready to simulate yet.")
    mtg.emit(args, status, "\n".join(lines))


def load_decks(conn, mtg, sources, fmt=None, commanders=None) -> tuple:
    """([(deck, name)], Forge game type) for decklist files or links."""
    fmt = fmt.lower() if fmt else None
    if fmt in UNSUPPORTED:
        raise mtg.UsageError(f"simulate can't play {fmt}; it supports commander and normal two-player formats.")
    commanders = list(commanders or [])
    loaded = []
    for i, source in enumerate(sources):
        extra = [commanders[i]] if i < len(commanders) and commanders[i] else ()
        deck, unknown = mtg.load_deck(conn, source, fmt or ("commander" if commanders else None), extra)
        for u in unknown:
            print(f"warning: {source}: {u}", file=sys.stderr)
        stem = source if decklist.is_url(source) or source == "-" else Path(source).stem
        loaded.append((deck, short_name(deck.name or stem)))
    has_commander = [bool(deck.sections["commander"]) for deck, _ in loaded]
    commander_game = fmt in COMMANDER_LIKE or (fmt is None and any(has_commander))
    for (deck, name), has in zip(loaded, has_commander):
        size = deck.total("main", "commander")
        if commander_game and not has:
            raise mtg.UsageError(f"{name} has no commander. Add a 'Commander' section, or pass --commander NAME "
                                 f"once per deck, in deck order.")
        if not commander_game and has:
            raise mtg.UsageError(f"{name} has a commander, but the format is {fmt}. Use --format commander.")
        if (commander_game and size != 100) or size < 40:
            print(f"warning: {name} has {size} cards; is the list complete?", file=sys.stderr)
    return loaded, "commander" if commander_game else "constructed"


def dck_texts(conn, mtg, loaded: list) -> list:
    return [to_dck(deck, name, mtg.front_face_names(conn, decklist.iter_names(deck))) for deck, name in loaded]


def missing_cards(forge: Path, names: list) -> ForgeError:
    return ForgeError(
        f"Forge {forge_version(forge)} doesn't have: {', '.join(names)}. Check the spelling. New cards "
        f"may be in a newer Forge (`forge setup --latest`). Or replace them, or use --allow-missing to play "
        f"without them.")


def cmd_simulate(conn, args, mtg) -> None:
    if not 2 <= len(args.decks) <= 6:
        raise mtg.UsageError("Give 2 to 6 decklists, one per player (the same file twice is a mirror match).")
    if args.games < 1 or args.max_minutes <= 0 or (args.jobs is not None and args.jobs < 1) \
            or (args.game_timeout is not None and args.game_timeout < 1):
        raise mtg.UsageError("--games, --jobs, --game-timeout and --max-minutes must be above zero.")
    forge = find_forge()
    java, _ = find_java()
    profiles = sorted(f.stem for f in (forge / "res" / "ai").glob("*.ai"))
    if args.ai and args.ai not in profiles:
        raise mtg.UsageError(f"Unknown AI profile {args.ai}. This Forge has: {', '.join(profiles)}")
    loaded, game_type = load_decks(conn, mtg, args.decks, args.format, args.commander)
    names = [name for _, name in loaded]
    texts = dck_texts(conn, mtg, loaded)
    logs = Path(args.logs) if args.logs else None
    if logs:
        try:
            logs.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise mtg.UsageError(f"Cannot write logs to {logs}: {e}")

    def on_game(count, game):
        who = f"{names[game['winner']]} (deck {game['winner'] + 1}) won" if game["winner"] is not None \
            else game["outcome"]
        print(f"Game {count}/{args.games}: {who} ({game['seconds']:.0f} s)", file=sys.stderr, flush=True)
        if logs:
            (logs / f"game-{count:03}.txt").write_text("\n".join(game["log"]) + "\n", encoding="utf-8")

    jobs = args.jobs or default_jobs(args.games)
    print(f"Playing {args.games} games with Forge {forge_version(forge)}, {jobs} at a time. "
          f"Loading the cards takes about 15 seconds...", file=sys.stderr, flush=True)
    timeout = args.game_timeout or (300 if game_type == "commander" else 120)
    run = play(java, forge, texts, args.games, jobs=jobs, max_seconds=args.max_minutes * 60,
               allow_missing=args.allow_missing, on_game=on_game, type=game_type, game_timeout=timeout,
               ai=args.ai, monte_carlo=args.monte_carlo, seed=args.seed)
    if run["missing"] and not args.allow_missing:
        raise missing_cards(forge, run["missing"])

    report = dict(format=game_type, engine=f"Forge {forge_version(forge)}", games_requested=args.games,
                  games_played=len(run["games"]), stopped_early=run["stopped"], missing_cards=run["missing"],
                  **summarize(run["games"], names))
    report["games"] = [{k: v for k, v in g.items() if k not in ("log", "lost")} for g in run["games"]]
    report["source"] = FORGE_SITE
    mtg.emit(args, report, format_report(report, logs))


def format_report(r: dict, logs=None) -> str:
    lines = [f"{r['finished']} finished {r['format']} games, AI against AI ({r['engine']})"]
    for i, d in enumerate(r["decks"], 1):
        if d["win_rate"] is None:
            continue
        low, high = d["win_rate_95"]
        lines.append(f"  {i}. {d['deck']}: {d['wins']} wins, {d['win_rate']:.0%} "
                     f"(95% range {low:.0%} to {high:.0%})"
                     + (f", wins on its turn {d['avg_win_turn']} on average" if d["avg_win_turn"] else ""))
        lines.append(f"     going first: won {d['wins_going_first']} of {d['games_going_first']}")
        if d["loss_reasons"]:
            lines.append("     lost by: " + "; ".join(f"{why} ({n})" for why, n in d["loss_reasons"].items()))
    if r["draws"]:
        lines.append(f"Draws: {r['draws']}")
    if r["timeouts"] or r["errors"]:
        lines.append(f"Not counted: {r['timeouts']} games over the time limit, {r['errors']} with an engine error")
    if r["stopped_early"]:
        lines.append(f"Stopped at --max-minutes after {r['games_played']} of {r['games_requested']} games.")
    if r["missing_cards"]:
        lines.append(f"Played WITHOUT these cards, which Forge doesn't have: {', '.join(r['missing_cards'])}")
    if logs and r["games_played"]:
        lines.append(f"Play-by-play: {logs}")
    lines.append("The AI plays simply and is weak with combo and control decks, so read this as a rough comparison.")
    lines.append(f"Source: {FORGE_SITE}")
    return "\n".join(lines)
