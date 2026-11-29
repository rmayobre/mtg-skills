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

### Install

The card database only ships in the release zip. It is not committed to this repo.

#### Claude (claude.ai web, desktop, and mobile apps)

1. Open the [latest release](../../releases/latest) and download
   `mtg-skill-<version>-en.zip` from **Assets**. Don't unzip it.
2. In Claude, open **Settings > Capabilities** and turn on **Code execution and
   file creation**. Skills need it, because the skill runs a Python script.
3. In the same **Skills** section, choose **Upload skill** and pick the zip.
4. Make sure the `mtg` skill is toggled on.
5. Check it works: start a new chat and ask something like
   *"What does Lightning Bolt do, and is it legal in Pauper?"*. Claude should run
   the skill's script instead of answering from memory.

Skill settings move around in the app from time to time. If you can't find the
section above, search Claude's help center for "skills".

#### Claude Code

Unzip the release into your skills folder:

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
python3 build/build_db.py --out skills/mtg/data/mtg.sqlite          # English only (default)
python3 build/build_db.py --languages en,de --out skills/mtg/data/mtg.sqlite
python3 build/package_skill.py skills/mtg dist/mtg-skill-dev-en.zip
```

### Release

Push a `v*` tag; `.github/workflows/release.yml` builds and publishes the zip.

## Data and licensing

Card data comes from MTGJSON. Magic: The Gathering card text and names are
© Wizards of the Coast. This project is unofficial Fan Content and is not
approved or endorsed by Wizards of the Coast.
