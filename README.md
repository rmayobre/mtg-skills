# Personal Tutor

A Magic: The Gathering skill for Claude: card lookup, rules answers, and deckbuilding help.

Personal Tutor is the project's name. The repository is still `mtg-skills`, and the skill and
plugin are still called `mtg`, so existing installs and download links keep working.

## `mtg` skill

Card lookup and deckbuilding help backed by an offline database built from
[MTGJSON](https://mtgjson.com). Because the data is a local file, Claude
can look up Oracle text, legality, rulings, printings, and sets without hitting
any API rate limits. The data is published separately from the skill and
refreshed weekly, so the skill picks up new cards and banlists without being
reinstalled.

What it can do (see [`skills/mtg/SKILL.md`](skills/mtg/SKILL.md)):

- Look up a card by exact, partial, misspelled, or face name
- Search by text, type, colors, color identity, mana value, P/T, keyword, format, rarity, set
- List printings, rulings, sets
- Check a decklist against a format (bans, copy limits, deck size, commander color identity) and show its curve
- Import and export decklists: Arena, MTGO (.txt and .dek), Moxfield, Archidekt and CSV, with card
  names fixed against the database
- Deck math: opening hand and draw odds, a recommended land count and colored-source check
  (Frank Karsten's method), mana curve and land-drop odds
- Track your collection: import a ManaBox, Deckbox, Moxfield, Archidekt (or any CSV with a
  name column) export or a plain list, search only cards you own, find commanders you can
  build around, and list what a decklist still needs
- Answer rules questions from the bundled Comprehensive Rules: look up a rule by number (`903.4`),
  search by keyword (`commander damage`), or read a glossary term
- Walk through how specific cards interact (stack and priority, triggers, replacement effects,
  layers and dependency, state-based actions), citing rule numbers: `interaction` lists the
  rules each card's text touches, and `cite` reads a rule with the rules it refers to
- Online, when the sandbox has network access:
  - Scryfall search with function tags (`otag:ramp`, `otag:sacrifice-outlet`) to find cards by role
  - Today's prices, card images, and buy links from Scryfall
  - What the missing cards for a deck cost, and budget swaps: cheaper cards with the same
    role (Scryfall function tags + prices) for one card or a deck's most expensive cards
  - Combos from [Commander Spellbook](https://commanderspellbook.com): combos using a card, and the combos a decklist has or is one card away from
  - Import a public deck from a Moxfield or Archidekt link
  - Commander recommendations from [EDHREC](https://edhrec.com): the most played and highest-synergy cards
    for a commander (or partner pair, theme, or budget), what a deck is missing, and EDHREC's average deck
  - Draft and sealed help from [17Lands](https://www.17lands.com): card ratings and grades for a set,
    archetype win rates, ranking the cards in a pack, and the best colors and a 40-card build for a pool

The offline commands always work. The online ones call Scryfall, Commander
Spellbook, EDHREC and 17Lands, cache answers for a day, and space out requests. If
the sandbox has no network, they say so and Claude answers from the offline data.

### Install

Card data is not committed to this repo. Each GitHub release attaches it, under
file names that never change, so `releases/latest/download/<name>` is always the newest:

| Asset | What it is | Use it for |
|-------|------------|------------|
| `mtg-skill-bundle-en.zip` | Skill + English card data and rules | claude.ai uploads (works without network) |
| `mtg-skill.zip` | Skill only, no data | Anywhere with network: downloads data on first use |
| `mtg-plugin.zip` | Claude Code plugin (skill only) | Installed by the marketplace below |
| `mtg-dataset-en.tar.xz` | Card database + Comprehensive Rules | Data only; what the skill downloads |
| `mtg-dataset-en.json` | That dataset's version, schema and sha256 | What the skill checks for updates |
| `data-fingerprint.json` | Banlists, sets and rules summary | What the weekly refresh compares against |

Other languages get their own `mtg-dataset-<lang>.*` and `mtg-skill-bundle-<lang>.zip`
(each holds English plus that language).

#### Claude (claude.ai and the desktop app)

1. Download [`mtg-skill-bundle-en.zip`](../../releases/latest/download/mtg-skill-bundle-en.zip)
   from the latest release. Don't unzip it.
2. In Claude, open **Settings > Capabilities** and turn on **Code execution and
   file creation**. Skills need it, because the skill runs a Python script.
3. Open **Customize > Skills** ([claude.ai/customize/skills](https://claude.ai/customize/skills)),
   upload the zip, and make sure the `mtg` skill is toggled on.
4. Optional: allow network access for code execution. With `github.com`,
   `objects.githubusercontent.com` and `release-assets.githubusercontent.com`
   allowed, the skill fetches newer card data by itself (once a day at most).
   Add `api.scryfall.com` and `backend.commanderspellbook.com` for prices,
   Scryfall tags, and combos, `json.edhrec.com` for Commander recommendations,
   `www.17lands.com` for draft ratings, and `api2.moxfield.com` / `archidekt.com`
   to import decks from links.
5. Check it works: start a new chat and ask something like
   *"What does Lightning Bolt do, and is it legal in Pauper?"*. Claude should run
   the skill's script instead of answering from memory.

#### Claude Code (plugin)

This repo is a Claude Code plugin marketplace. In a Claude Code session, run:

```
/plugin marketplace add rmayobre/mtg-skills
/plugin install mtg@mtg-skills
```

Then run `/reload-plugins` (or start a new session). The skill shows up as
`mtg:mtg`. The plugin holds only the skill; the first command downloads the
card data (about 10 MB) into `~/.cache/mtg-skill/` and checks for newer data
once a day after that. Plugin updates are only needed for skill changes.

If you have no GitHub SSH key and `/plugin marketplace add` fails, set
`CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` before starting Claude Code.

#### Claude Code (plain skill)

Or unzip a release zip into your skills folder (the bundle works offline,
`mtg-skill.zip` downloads data on first use):

```bash
unzip mtg-skill-bundle-en.zip -d ~/.claude/skills/   # every project
unzip mtg-skill-bundle-en.zip -d .claude/skills/     # one project
```

You should end up with `~/.claude/skills/mtg/SKILL.md`. Restart Claude Code to pick it up.

#### Card data updates

The skill finds its data in this order:

1. `--db` / `MTG_DB` and `--rules` / `MTG_RULES`
2. `data/mtg.sqlite` and `data/rules.txt` in the skill folder (local builds)
3. The newest of the bundled dataset (`data/mtg-dataset-<lang>.tar.xz`) and any
   downloaded one, unpacked into `~/.cache/mtg-skill/` (or `MTG_CACHE_DIR`)

At most once a day, a command asks the latest release for `mtg-dataset-<lang>.json`.
If the release's data is newer, uses the same database schema, and its sha256
matches, it is downloaded and used. Without network the check fails quietly and
the local data is used. A dataset that needs a newer skill (a schema change) is
never installed; the skill says to update instead.

```bash
python3 scripts/mtg.py data                  # what is in use, last check, latest release
python3 scripts/mtg.py data update           # check and download now
python3 scripts/mtg.py data update --language de   # switch to the German dataset
```

Settings: `MTG_AUTO_UPDATE=0` turns the daily check off, `MTG_UPDATE_HOURS`
changes its interval, `MTG_DATASET_LANG` picks the language, and
`MTG_DATASET_URL` downloads from another place (a fork's releases, or a local
`file://` folder).

### Versions

Releases are `vX.Y.Z`:

- **X** major changes.
- **Y** skill or code changes (scripts, `SKILL.md`, references, the build).
- **Z** data refreshes: the same code as `vX.Y.0` with newer card data and rules.

Every Monday the release workflow rebuilds the data with the code of the latest
release's tag and, only if banlists, sets, or rules changed, publishes
`vX.Y.(Z+1)` on that same commit. So a patch release never ships unreleased code,
and an installed skill keeps getting fresh data without being reinstalled.

v2.0.0 is the first release with separate data downloads (v1.x bundled the
data inside the skill zip). Weekly refreshes start from it: v2.0.1, v2.0.2, ...

To release skill or code changes, merge them, then run **Actions > Build and
release skill > Run workflow** with `release` = `minor` (or `major`). That
builds the branch and publishes `vX.(Y+1).0`. Pushing a `vX.Y.Z` tag yourself
also works. Pull requests that touch the build or the skill run the whole build
as a dry run and upload the assets as a workflow artifact.

### Build it yourself

Requires Python 3.9+ and nothing else.

```bash
# Database and rules for local testing; mtg.py reads data/ directly
python3 build/build_db.py --out skills/mtg/data/mtg.sqlite              # English only (default)
python3 build/build_db.py --languages en,de --out skills/mtg/data/mtg.sqlite
python3 build/fetch_rules.py --out skills/mtg/data/rules.txt

# Release-style files
python3 build/make_dataset.py --db skills/mtg/data/mtg.sqlite --rules skills/mtg/data/rules.txt \
    --language en --version dev --out-dir dist
python3 build/package_skill.py skills/mtg dist/mtg-skill.zip --max-mb 29
python3 build/package_skill.py skills/mtg dist/mtg-skill-bundle-en.zip --max-mb 29 \
    --dataset dist/mtg-dataset-en.tar.xz
```

`package_skill.py` never packs what is in `data/`; card data goes in only with
`--dataset`. Claude limits a skill to 30 MB uncompressed, so the bundle carries
the xz-compressed dataset and the script unpacks it on first run (a few
seconds). Packaging fails if the skill is over 29 MB.

The Comprehensive Rules come from Wizards' [rules page](https://magic.wizards.com/en/rules).
The file name changes with each rules update, so `build/fetch_rules.py` reads the
page for the current TXT link, cleans up its encoding, and writes `rules.txt`:

```bash
python3 build/fetch_rules.py --url "https://media.wizards.com/.../MagicCompRules 20261106.txt" --out skills/mtg/data/rules.txt
python3 build/fetch_rules.py --input "MagicCompRules 20261106.txt" --out skills/mtg/data/rules.txt  # already downloaded
```

If the rules link can't be found during a release, run the workflow manually and set `rules_url`.

## Credits

This project stands on the work of others. Thank you to:

- **[MTGJSON](https://mtgjson.com)** ([GitHub](https://github.com/mtgjson/mtgjson)),
  by Zach Halpern and the MTGJSON team and contributors, for every bit of card
  data: Oracle text, legalities, rulings, printings, and sets. MTGJSON data is
  MIT licensed (Copyright © 2018 – Present, Zach Halpern); its license notice
  ships in every skill zip and dataset as
  [`NOTICE.md`](skills/mtg/NOTICE.md). If MTGJSON helps you too, consider
  supporting it through the links on their site.
- **[Scryfall](https://scryfall.com)** and its community taggers, for the
  [API](https://scryfall.com/docs/api) behind prices, images, and function tags.
- **[Commander Spellbook](https://commanderspellbook.com)** and its contributors,
  for the combo database.
- **[EDHREC](https://edhrec.com)**, for Commander deck statistics (inclusion and
  synergy). This project is not affiliated with EDHREC.
- **[17Lands](https://www.17lands.com)** and the players who share their game
  data, for draft and sealed card ratings, published under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). This project is not affiliated with 17Lands.
- **Wizards of the Coast**, for the [Comprehensive Rules](https://magic.wizards.com/en/rules).

Magic: The Gathering, its card names, text, mana symbols, and rules are
© Wizards of the Coast LLC. This project is unofficial Fan Content permitted
under the [Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy).
Not approved/endorsed by Wizards. Portions of the materials used are property
of Wizards of the Coast. ©Wizards of the Coast LLC.

This repository's own code is under the BSD 3-Clause License ([LICENSE](LICENSE)).
Full third-party license texts are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
