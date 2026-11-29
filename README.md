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

1. Download `mtg-skill-<version>-en.zip` from the [latest release](../../releases/latest).
2. In Claude, open **Settings > Capabilities > Skills** and upload the zip.

The card database is only in the release zip. It is not committed to this repo.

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
