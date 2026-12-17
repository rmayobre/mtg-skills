# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex, Copilot, etc.) working in this repo.

## What this repo is

Agent skills for Magic: The Gathering. Each skill lives in `skills/<name>/` and
follows the Claude Agent Skill layout:

```
skills/mtg/
  SKILL.md          # frontmatter (name, description) + instructions for the model
  scripts/mtg.py    # query CLI the model runs inside its sandbox
  scripts/online.py # optional Scryfall / Commander Spellbook lookups (cached, urllib)
  scripts/rules.py  # Comprehensive Rules parser/search used by `mtg.py rules` and `glossary`
  references/       # extra docs the model reads on demand
  data/             # mtg.sqlite.xz and rules.txt in releases (gitignored, release-only)
plugins/mtg/
  .claude-plugin/plugin.json  # Claude Code plugin manifest (no version; the release stamps it)
  README.md                   # copied into the plugin zip
.claude-plugin/
  marketplace.json  # marketplace; the mtg entry is an `archive` source on the latest release asset
build/
  build_db.py       # downloads MTGJSON AllPrintings and builds the SQLite DB, trimmed by language
  fetch_rules.py    # finds and downloads the latest Comprehensive Rules TXT from Wizards
  package_skill.py  # zips a skill folder into the upload format (<name>/SKILL.md at zip root),
                    # or a plugin zip with --plugin-manifest
  data_fingerprint.py # banlists/sets/rules summary; the weekly refresh releases only when it changes
tests/
  fixtures/AllPrintings.sample.json   # tiny hand-made MTGJSON sample
  fixtures/MagicCompRules.sample.txt  # tiny hand-made Comprehensive Rules sample
  test_skill.py                       # builds from the fixture and exercises the CLI
  test_online.py                      # online commands against faked HTTP
  test_rules.py                       # rules parsing, encodings, rules/glossary commands
  test_fingerprint.py                 # data fingerprint and change detection
.github/workflows/
  ci.yml            # unit tests on every PR/push
  release.yml       # full build + zip; publishes a GitHub release on v* tags and weekly when data changes
```

## Hard rules

- **Never commit card data.** `data/`, `*.sqlite`, MTGJSON downloads, and the
  Comprehensive Rules TXT are gitignored. The database and `rules.txt` are
  built only in `release.yml` and shipped only in release zips.
- **Standard library only** in `skills/*/scripts/` and `build/`. Skill scripts
  run in Claude's code sandbox, which may have no network and no pip. Keep
  them compatible with Python 3.9 (CI checks this).
- **Offline first.** The point of bundling data is avoiding per-IP API rate
  limits (Scryfall etc.), so the offline commands never touch the network.
  Network calls live only in `scripts/online.py` and the opt-in `scryfall`,
  `price`, and `combos` commands. They must cache responses, space out
  requests, send a generic User-Agent (no user details), fail with a clear
  message when there is no network, and be tested with faked HTTP (never real
  requests in tests).
- Keep `SKILL.md` short and procedural; put detail in `references/`.
- **Size budget: 30 MB uncompressed** for the whole skill folder (Claude's
  limit). The release ships `data/mtg.sqlite.xz`; `mtg.py` unpacks it to a temp
  folder on first use. `package_skill.py --max-mb 29` fails the release build
  if the skill grows past 29 MB. Check the job summary's table sizes before
  adding columns or languages.
- If you change the database schema, bump `SCHEMA_VERSION` in `build/build_db.py`
  and update `skills/mtg/references/schema.md` and the tests together.

## Claude Code plugin

The marketplace installs the plugin from
`releases/latest/download/mtg-plugin-en.zip`, built by `release.yml`. Keep that
asset name stable, and don't set `version` in `marketplace.json`: the release
writes its tag into the zip's `plugin.json`, which is how Claude Code detects
updates. Card data still never goes into git.

To add another skill that shares the card data, put it in the plugin zip under
`skills/<name>/` and have it run
`python3 "${CLAUDE_PLUGIN_ROOT}/skills/mtg/scripts/mtg.py"`; Claude Code fills in
`${CLAUDE_PLUGIN_ROOT}` in SKILL.md bodies. Skills uploaded to claude.ai can't
share files, so keep `skills/mtg/` self-contained.

## Languages

`build_db.py --languages en` (the default) keeps English printings and drops
all translations. Oracle text is always English. To add a language, pass more
codes (`en,de,ja`) — see the `LANGUAGES` map in `build/build_db.py`. The
release workflow takes the same list as its `languages` input.

## Common tasks

```bash
# Run tests (uses the fixture, no download)
python3 -m unittest discover -s tests

# Build the real database locally (~100 MB download, needs a few GB of RAM)
python3 build/build_db.py --out dist/mtg.sqlite --xz skills/mtg/data/mtg.sqlite.xz

# Build from the fixture for quick manual testing
python3 build/build_db.py --input tests/fixtures/AllPrintings.sample.json --out skills/mtg/data/mtg.sqlite
python3 skills/mtg/scripts/mtg.py card "Lightning Bolt"

# Add the Comprehensive Rules (finds the current TXT link on magic.wizards.com/en/rules)
python3 build/fetch_rules.py --out skills/mtg/data/rules.txt
python3 skills/mtg/scripts/mtg.py rules 903.4

# Package (fails above 29 MB uncompressed)
python3 build/package_skill.py skills/mtg dist/mtg-skill-dev-en.zip --max-mb 29
```

## Releasing

Push a tag `vX.Y.Z`. `release.yml` runs tests, downloads MTGJSON, builds the
English database, zips the skill, and attaches the zip to a GitHub release.
Pull requests that touch `build/` or `skills/` run the same build as a dry run
and upload the zip as a workflow artifact; the job summary shows the sizes.

Every Monday `release.yml` also runs a refresh: it rebuilds from the latest
MTGJSON data and Comprehensive Rules, writes `data-fingerprint.json` (banned and
restricted cards per format, each set's name/date/printing count, the rules'
effective date and hash), and compares it with the copy attached to the latest
release. If anything differs it publishes the next patch version (`v1.0.4` ->
`v1.0.5`) with the changes in the release notes; otherwise it publishes nothing.
MTGJSON's own version is not compared because it changes every day. Run it by
hand with Actions > Build and release skill > Run workflow > "refresh". Every
release attaches `data-fingerprint.json`, so keep that asset on releases.
