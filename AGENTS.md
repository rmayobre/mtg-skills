# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex, Copilot, etc.) working in this repo.

## What this repo is

Personal Tutor: agent skills for Magic: The Gathering. The repo is
`rmayobre/personal-tutor` (renamed from `mtg-skills`; never create a new repo with the old
name, because installed copies still reach this one through GitHub's redirect). The skill is
`personal-tutor` (`mtg` up to v2.2.x). The other identifiers stay as they are because installs,
saved data and downloads depend on them: marketplace `mtg-skills`, plugin `mtg`, the `mtg-*`
asset names, `scripts/mtg.py`, the `MTG_*` variables, `~/.mtg-skill` and `~/.cache/mtg-skill`.

Each skill lives in `skills/<name>/` and
follows the Claude Agent Skill layout:

```
skills/personal-tutor/
  SKILL.md          # frontmatter (name, description) + instructions for the model
  scripts/mtg.py    # query CLI the model runs inside its sandbox
  scripts/online.py # optional Scryfall / Commander Spellbook lookups (cached, urllib)
  scripts/rules.py  # Comprehensive Rules parser/search used by `mtg.py rules` and `glossary`
  scripts/interactions.py # `interaction` (cards -> rules reading list) and `cite` (rule + its references)
  scripts/collection.py # the user's collection: CSV/list import, stored outside the skill
                    # ($MTG_COLLECTION or ~/.mtg-skill/collection.json), owned/missing math
  scripts/budget.py # budget swaps: guesses a card's role from Oracle text, builds the Scryfall query
  scripts/edhrec.py # `edhrec` command: EDHREC commander recommendations (online, via online.py)
  scripts/forge.py  # `simulate` and `forge`: full AI games with the Forge engine (Java, GPL-3.0,
                    # downloaded on request, never shipped); parses Forge's log output
  scripts/limited.py # `limited` command: 17Lands draft ratings, pick order, sealed builds (online)
  scripts/dataset.py # finds, unpacks, and downloads card data (dataset archives); daily update check
  scripts/decklist.py # decklist parse/export (Arena, MTGO, Moxfield, Archidekt, CSV, .dek) and
                    # Moxfield/Archidekt links; no DB access, import it from other features
  scripts/deckmath.py # hypergeometric odds, Karsten land/color-source math, mana report (pure)
  scripts/goldfish.py # `goldfish` command: solo-play simulation, report, deck comparison (no DB access
                    # except through mtg.py's helpers); scripts/goldfish_cards.py reads Oracle text into its card model
  scripts/weaknesses.py # `weaknesses` command: runs goldfish and Forge, compares won and lost games
  LICENSE           # copy of the root LICENSE (GPL-3.0-only), so every zip carries it; a test checks
  NOTICE.md         # credits + MTGJSON's MIT notice; ships in every zip and dataset (keep it,
                    # and keep its MIT text in sync with THIRD_PARTY_LICENSES.md; a test checks)
  references/       # extra docs the model reads on demand
  data/             # gitignored. Local builds (mtg.sqlite, rules.txt); the bundle zip puts
                    # mtg-dataset-<lang>.tar.xz here. Never packaged except via --dataset.
plugins/mtg/
  .claude-plugin/plugin.json  # Claude Code plugin manifest (no version; the release stamps it)
  README.md                   # copied into the plugin zip
.claude-plugin/
  marketplace.json  # marketplace; the mtg entry is an `archive` source on the latest release asset
build/
  build_db.py       # downloads MTGJSON AllPrintings and builds the SQLite DB, trimmed by language
  fetch_rules.py    # finds and downloads the latest Comprehensive Rules TXT from Wizards
  make_dataset.py   # packs mtg.sqlite + rules.txt into mtg-dataset-<lang>.tar.xz + .json (sha256)
  package_skill.py  # zips a skill folder into the upload format (<name>/SKILL.md at zip root),
                    # a bundle with --dataset, or a plugin zip with --plugin-manifest
  data_fingerprint.py # banlists/sets/rules summary; the weekly refresh releases only when it changes
tests/
  fixtures/AllPrintings.sample.json   # tiny hand-made MTGJSON sample
  fixtures/MagicCompRules.sample.txt  # tiny hand-made Comprehensive Rules sample
  test_skill.py                       # builds from the fixture and exercises the CLI
  test_online.py                      # online commands against faked HTTP
  test_recs.py                        # edhrec and limited commands against faked HTTP
  test_rules.py                       # rules parsing, encodings, rules/glossary commands
  test_interactions.py                # interaction/cite commands (fixtures/MagicCompRules.interactions.sample.txt)
  test_fingerprint.py                 # data fingerprint and change detection
  test_dataset.py                     # dataset archives, bundled data, downloads with faked HTTP
  test_decklist.py                    # deck import/export, deck math, deck links with faked HTTP
  test_goldfish.py                    # card reading, mana payment, simulated games, goldfish command
  test_forge.py                       # simulate/forge commands with a fake java and faked HTTP
  test_weaknesses.py                  # weakness report: log reading, statistics, command with a fake java
  test_portability.py                 # Agent Skills spec limits, running outside the skill folder
  test_collection.py                  # collection import/missing/commanders, budget swaps (faked HTTP)
docs/images/        # README artwork; not part of any release zip, keep files small
.github/workflows/
  ci.yml            # unit tests on every PR/push
  release.yml       # builds datasets, skill, bundles, plugin; releases (see Releasing)
```

## Hard rules

- **Never commit card data.** `data/`, `*.sqlite`, MTGJSON downloads, and the
  Comprehensive Rules TXT are gitignored. The database and `rules.txt` are
  built only in `release.yml` and shipped only as release assets.
- **Standard library only** in `skills/*/scripts/` and `build/`. Skill scripts
  run in agents' sandboxes, which may have no network and no pip. Keep
  them compatible with Python 3.9 (CI checks this).
- **Offline first.** The point of bundling data is avoiding per-IP API rate
  limits (Scryfall etc.), so the offline commands never touch the network.
  Network calls live only in `scripts/online.py` (the opt-in `scryfall`,
  `price`, `combos`, and `budget` commands, and `collection missing --prices`,
  plus deck links (`decklist.fetch_url`), `edhrec.py` and `limited.py`, which
  fetch through `online.request_json`), `scripts/forge.py` (only `forge setup`,
  which the user must ask for) and `scripts/dataset.py` (data downloads:
  at most one small check a day, `MTG_AUTO_UPDATE=0` turns it off, failures are
  silent and fall back to local data). They must cache responses, space out
  requests, send a generic User-Agent (no user details), fail with a clear
  message when there is no network, and be tested with faked HTTP (never real
  requests in tests).
- Keep `SKILL.md` short and procedural; put detail in `references/`.
- **Size budget: 30 MB uncompressed** for the whole skill folder (Claude's
  limit). Only the bundle zip carries data (`data/mtg-dataset-<lang>.tar.xz`);
  `mtg.py` unpacks it into the cache on first use. `package_skill.py --max-mb 29`
  fails the English bundle if it grows past 29 MB (other languages' bundles are
  skipped with a warning; their datasets still publish). Check the job
  summary's sizes before adding columns or languages.
- If you change the database schema, bump `SCHEMA_VERSION` in `build/build_db.py`
  **and** `skills/personal-tutor/scripts/dataset.py` (a test checks they match), update
  `skills/personal-tutor/references/schema.md` and the tests, and release it as a minor
  version. Installed skills with the old schema refuse the new data and tell
  the user to update, so never change the schema in a data-only (patch) release.
- **Release asset names are an API.** Installed skills download
  `releases/latest/download/mtg-dataset-<lang>.json` and `.tar.xz`, and the
  marketplace downloads `mtg-plugin.zip`. Don't rename them, and keep them (and
  `data-fingerprint.json`) on every release.

## Claude Code plugin

The marketplace installs the plugin from
`releases/latest/download/mtg-plugin.zip`, built by `release.yml`. Keep that
asset name stable, and don't set `version` in `marketplace.json`: the release
writes its tag into the zip's `plugin.json`, which is how Claude Code detects
updates. The plugin has no card data; it downloads the dataset on first use.

To add another skill that shares the card data, put it in the plugin zip under
`skills/<name>/` and have it run
`python3 "${CLAUDE_PLUGIN_ROOT}/skills/personal-tutor/scripts/mtg.py"`; Claude Code fills in
`${CLAUDE_PLUGIN_ROOT}` in SKILL.md bodies. Skills uploaded to claude.ai can't
share files, so keep `skills/personal-tutor/` self-contained.

## Other agents

The skill follows the open [Agent Skills](https://agentskills.io/specification)
format and is used from Codex, Gemini CLI, Cursor, Copilot and others, not only
Claude. Keep it that way:

- Write `SKILL.md`, references and CLI messages for "you" or "the agent". Name a
  product only for a step that differs there. Frontmatter uses only spec fields
  (`description` up to 1024 characters, `compatibility` up to 500; a test checks).
- Don't rely on one agent's tools, variables (`${CLAUDE_...}`) or paths in
  `skills/personal-tutor/`. The working directory is the user's project, not the skill.
- Expect sandboxes. Codex blocks the network and writes outside the project and
  temp folder. Anything that writes must fail with a clear message, and reading
  data saved by an earlier run must still work (`dataset.search_dirs`).

## Decklists

Read decks with `mtg.load_deck(conn, source, fmt, commanders)`: it parses any
supported format (or a Moxfield/Archidekt URL) with `decklist.py` and resolves
names against the database. New deck features (collections, budget swaps,
recommendations) should build on it and on `decklist.Deck` (sections
`commander`, `companion`, `main`, `side`, `maybe`) rather than parse text
again. Keep `decklist.py` and `deckmath.py` free of database access.

## Goldfish simulator

`goldfish_cards.read_card` pattern-matches Oracle text; `goldfish.Game` plays it.
Text it doesn't understand must do nothing and be reported in `notes`, never
guessed silently. After changing a pattern, read every card in the real
database (not just the fixture) and look at the outliers.

## Full game simulation

`forge.py` runs [Forge](https://github.com/Card-Forge/forge) as a separate process and never
imports, bundles or modifies it. Both projects are GPL-3.0, but keep them separate: shipping Forge
would add its source and notice obligations (and its size) to every release.
To move to a newer Forge, change `PINNED_VERSION` and `PINNED_SHA256` together, then run
`forge setup` and real `simulate` games (60-card and Commander): the tests use a fake `java`, so
they can't notice when Forge changes its log wording.

`weaknesses.py` reads the same log for more detail (casts, land plays, life, damage), so check its
report against the raw `--logs` too when moving to a newer Forge. Its `BENCHMARKS` were measured with
`goldfish` on real decks; if you change how `goldfish` plays or defines a problem, measure them again.

## User data

The collection is the only thing the skill writes that belongs to the user.
Never store it inside the skill folder (read-only on claude.ai, replaced on
update) and never send it anywhere except the card names Scryfall needs for
prices. Tests point `MTG_COLLECTION` at a temp file.

## Languages

`build_db.py --languages en` (the default) keeps English printings and drops
all translations. Oracle text is always English. To add a language, pass more
codes (`en,de,ja`) — see the `LANGUAGES` map in `build/build_db.py`.

Releases publish one dataset per code in `SUPPORTED_LANGUAGES` in
`release.yml` (or its `languages` input). The `de` dataset is built with
`--languages en,de`, and so on: English is always included.

## Common tasks

```bash
# Run tests (uses the fixtures, no download)
python3 -m unittest discover -s tests

# Build from the fixture for quick manual testing (data/ files win over datasets)
python3 build/build_db.py --input tests/fixtures/AllPrintings.sample.json --out skills/personal-tutor/data/mtg.sqlite
python3 skills/personal-tutor/scripts/mtg.py card "Lightning Bolt"

# Build the real database locally (~100 MB download, needs a few GB of RAM)
python3 build/build_db.py --out skills/personal-tutor/data/mtg.sqlite

# Add the Comprehensive Rules (finds the current TXT link on magic.wizards.com/en/rules)
python3 build/fetch_rules.py --out skills/personal-tutor/data/rules.txt
python3 skills/personal-tutor/scripts/mtg.py rules 903.4

# Release-style dataset, skill-only zip, and bundle (fails above 29 MB uncompressed)
python3 build/make_dataset.py --db skills/personal-tutor/data/mtg.sqlite --rules skills/personal-tutor/data/rules.txt \
    --language en --version dev --out-dir dist
python3 build/package_skill.py skills/personal-tutor dist/mtg-skill.zip --max-mb 29
python3 build/package_skill.py skills/personal-tutor dist/mtg-skill-bundle-en.zip --max-mb 29 --dataset dist/mtg-dataset-en.tar.xz
```

## Releasing

Versions are `vX.Y.Z`: X major, Y skill/code changes, Z data refreshes.
v2.0.0 is the first release with separate data assets; the refresh skips (with
a warning) while the latest release is a v1.x one, because v1.x code can't build them.

- **Data (Z):** every Monday `release.yml` checks out the latest release's tag,
  rebuilds the data from the latest MTGJSON and Comprehensive Rules, writes
  `data-fingerprint.json` (banned/restricted per format, each set's
  name/date/printing count, the rules' date and hash), and compares it with the
  latest release's copy. Only if it differs does it publish `vX.Y.(Z+1)` on that
  same commit. MTGJSON's own version is not compared because it changes daily.
  Run it by hand with Run workflow > release = `data`.
- **Skill/code (Y) and major (X):** Run workflow > release = `minor` / `major`
  builds the chosen branch and publishes `vX.(Y+1).0` / `v(X+1).0.0`. Pushing a
  tag `vX.Y.Z` also builds and publishes that tag.
- Pull requests that touch `build/`, `skills/` or `plugins/` run the whole build
  as a dry run and upload the assets as a workflow artifact; the job summary
  shows sizes.

Every release attaches all the assets listed in README.md, under fixed names.
