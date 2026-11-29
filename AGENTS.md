# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex, Copilot, etc.) working in this repo.

## What this repo is

Agent skills for Magic: The Gathering. Each skill lives in `skills/<name>/` and
follows the Claude Agent Skill layout:

```
skills/mtg/
  SKILL.md          # frontmatter (name, description) + instructions for the model
  scripts/mtg.py    # query CLI the model runs inside its sandbox
  references/       # extra docs the model reads on demand
  data/             # built card database (gitignored, release-only)
build/
  build_db.py       # downloads MTGJSON AllPrintings and builds data/mtg.sqlite, trimmed by language
  package_skill.py  # zips a skill folder into the upload format (<name>/SKILL.md at zip root)
tests/
  fixtures/AllPrintings.sample.json   # tiny hand-made MTGJSON sample
  test_skill.py                       # builds from the fixture and exercises the CLI
.github/workflows/
  ci.yml            # unit tests on every PR/push
  release.yml       # full build + zip; publishes a GitHub release on v* tags
```

## Hard rules

- **Never commit card data.** `data/`, `*.sqlite`, and MTGJSON downloads are
  gitignored. The database is built only in `release.yml` and shipped only in
  release zips.
- **Standard library only** in `skills/*/scripts/` and `build/`. Skill scripts
  run in Claude's code sandbox, which may have no network and no pip. Keep
  them compatible with Python 3.9 (CI checks this).
- **No runtime network calls** from skill scripts. The point of bundling data is
  avoiding per-IP API rate limits (Scryfall etc.).
- Keep `SKILL.md` short and procedural; put detail in `references/`.
- If you change the database schema, bump `SCHEMA_VERSION` in `build/build_db.py`
  and update `skills/mtg/references/schema.md` and the tests together.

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
python3 build/build_db.py --out skills/mtg/data/mtg.sqlite

# Build from the fixture for quick manual testing
python3 build/build_db.py --input tests/fixtures/AllPrintings.sample.json --out skills/mtg/data/mtg.sqlite
python3 skills/mtg/scripts/mtg.py card "Lightning Bolt"

# Package
python3 build/package_skill.py skills/mtg dist/mtg-skill-dev-en.zip
```

## Releasing

Push a tag `vX.Y.Z`. `release.yml` runs tests, downloads MTGJSON, builds the
English database, zips the skill, and attaches the zip to a GitHub release.
Pull requests that touch `build/` or `skills/` run the same build as a dry run
and upload the zip as a workflow artifact; the job summary shows the sizes.
