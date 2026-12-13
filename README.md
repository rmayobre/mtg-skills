# mtg-skills

Claude Agent Skills for Magic: The Gathering.

## `mtg` skill

Card lookup and deckbuilding help backed by an offline database built from
[MTGJSON](https://mtgjson.com). Because the data ships inside the skill, Claude
can look up Oracle text, legality, rulings, printings, and sets without hitting
any API rate limits.

What it can do (see [`skills/mtg/SKILL.md`](skills/mtg/SKILL.md)):

- Look up a card by exact, partial, misspelled, or face name
- Search by text, type, colors, color identity, mana value, P/T, keyword, format, rarity, set
- List printings, rulings, sets
- Check a decklist against a format (bans, copy limits, deck size, commander color identity) and show its curve
- Answer rules questions from the bundled Comprehensive Rules: look up a rule by number (`903.4`),
  search by keyword (`commander damage`), or read a glossary term
- Online, when the sandbox has network access:
  - Scryfall search with function tags (`otag:ramp`, `otag:sacrifice-outlet`) to find cards by role
  - Today's prices, card images, and buy links from Scryfall
  - Combos from [Commander Spellbook](https://commanderspellbook.com): combos using a card, and the combos a decklist has or is one card away from

The offline commands always work. The online ones call the free Scryfall and
Commander Spellbook APIs, cache answers for a day, and space out requests. If
the sandbox has no network, they say so and Claude answers from the offline data.

### Install

The card database only ships in the release zip. It is not committed to this repo.

#### Claude (claude.ai and the desktop app)

1. Open the [latest release](../../releases/latest) and download
   `mtg-skill-<version>-en.zip` from **Assets**. Don't unzip it.
2. In Claude, open **Settings > Capabilities** and turn on **Code execution and
   file creation**. Skills need it, because the skill runs a Python script.
3. Open **Customize > Skills** ([claude.ai/customize/skills](https://claude.ai/customize/skills)),
   upload the zip, and make sure the `mtg` skill is toggled on.
4. Optional, for prices, Scryfall tags, and combos: allow network access for
   code execution, and add `api.scryfall.com` and `backend.commanderspellbook.com`
   if your settings use an allowlist.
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
`mtg:mtg`. Claude Code downloads `mtg-plugin-en.zip` from the latest release, so
the card data comes with it; nothing is committed to the repo.

To get new card data, run `/plugin marketplace update mtg-skills`, or turn on
auto-update for the marketplace under **Marketplaces** in `/plugin`. Each release
stamps its tag into the plugin's version, so a new release is picked up as an update.

If you have no GitHub SSH key and `/plugin marketplace add` fails, set
`CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` before starting Claude Code.

#### Claude Code (plain skill)

Or unzip the skill release into your skills folder:

```bash
# Personal skill, available in every project
unzip mtg-skill-<version>-en.zip -d ~/.claude/skills/

# Or for a single project
unzip mtg-skill-<version>-en.zip -d .claude/skills/
```

You should end up with `~/.claude/skills/mtg/SKILL.md`. Restart Claude Code to pick it up.

#### Updating

Each release is built from the newest MTGJSON data. To update, delete the old `mtg`
skill and install the new zip the same way. To see which data a build has, ask
Claude to run `python3 scripts/mtg.py info` from the skill.

### Build it yourself

Requires Python 3.9+ and nothing else.

```bash
python3 build/build_db.py --out dist/mtg.sqlite --xz skills/mtg/data/mtg.sqlite.xz   # English only (default)
python3 build/build_db.py --languages en,de --out dist/mtg.sqlite --xz skills/mtg/data/mtg.sqlite.xz
python3 build/package_skill.py skills/mtg dist/mtg-skill-dev-en.zip --max-mb 29
```

Claude limits a skill to 30 MB uncompressed, so the database ships
xz-compressed and the query script unpacks it to a temp folder the first time it
runs (a few seconds). The packaging step fails if the skill is over 29 MB.

```bash
# Local testing can skip compression: the script also reads data/mtg.sqlite directly
python3 build/build_db.py --out skills/mtg/data/mtg.sqlite
```

The Comprehensive Rules come from Wizards' [rules page](https://magic.wizards.com/en/rules).
The file name changes with each rules update, so `build/fetch_rules.py` reads the
page for the current TXT link, cleans up its encoding, and writes `data/rules.txt`:

```bash
python3 build/fetch_rules.py --out skills/mtg/data/rules.txt
python3 build/fetch_rules.py --url "https://media.wizards.com/.../MagicCompRules 20261106.txt" --out skills/mtg/data/rules.txt
python3 build/fetch_rules.py --input "MagicCompRules 20261106.txt" --out skills/mtg/data/rules.txt  # already downloaded
```

### Release

Push a `v*` tag; `.github/workflows/release.yml` builds and publishes the zip.
Each build downloads the newest MTGJSON data and the newest Comprehensive Rules.
If the rules link can't be found, run the workflow manually and set `rules_url`.

Each release also has `mtg-plugin-<languages>.zip`, the Claude Code plugin
(`mtg/.claude-plugin/plugin.json` plus `mtg/skills/mtg/`). Its name has no version
because `.claude-plugin/marketplace.json` points at
`releases/latest/download/mtg-plugin-en.zip`. The plugin manifest lives in
`plugins/mtg/` and `build/package_skill.py --plugin-manifest` builds the zip.

Release assets are named `mtg-skill-<version>-<languages>.zip`, with the language
codes at the end, for example `mtg-skill-v0.1.0-en.zip`. Tag pushes build English
only. To add another language build to an existing release, run the workflow
manually with `languages` set (for example `en,de`) and `tag` set to that release.
That attaches `mtg-skill-v0.1.0-en-de.zip` next to the English zip.

## Data and licensing

Card data comes from MTGJSON. The Comprehensive Rules come from Wizards of the
Coast. Online lookups use the [Scryfall API](https://scryfall.com/docs/api) and
[Commander Spellbook](https://commanderspellbook.com). Magic: The Gathering card
text, names, and rules are © Wizards of the Coast. This project is unofficial
Fan Content and is not approved or endorsed by Wizards of the Coast.
