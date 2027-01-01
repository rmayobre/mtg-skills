<p align="center">
  <img src="docs/images/personal-tutor.webp" width="300"
       alt="Personal Tutor: a robed scholar in a library looks at a phone, with Magic cards, a scroll and a magnifying glass floating out of it. The banner reads Card &amp; Rule Search.">
</p>

# Personal Tutor

Personal Tutor is a free Magic: The Gathering skill for [Claude](https://claude.ai) and other AI
agents that support [Agent Skills](https://agentskills.io), such as Codex, Gemini CLI, Cursor and
GitHub Copilot. Once it is installed, you ask Magic questions in plain English, and your agent looks
up the real cards and rules instead of answering from memory. It can:

- look up cards, legality and rulings
- answer rules questions, with rule numbers
- build, check, convert and goldfish decks
- track the cards you own
- help you draft
- play full games between your decks and find a deck's weaknesses (needs an extra download)

There are no commands to learn. The card data and the Comprehensive Rules come with the skill or
download on first use, so most of it works offline.

**Contents:** [Install](#install) · [Your first questions](#your-first-questions) ·
[What you can do](#what-you-can-do) · [Live data](#live-data-prices-combos-and-recommendations) ·
[Updating](#updating) · [Troubleshooting](#troubleshooting) ·
[How it works](#how-it-works) · [Development](#development) · [Credits](#credits)

> Your agent lists the skill as `personal-tutor`. Up to version 2.2 it was called `mtg`; if you have
> that one, see [Updating](#updating). The Claude Code plugin (`mtg`), its marketplace (`mtg-skills`)
> and the download file names keep their old names, so existing installs still get updates.
> This page says "Claude" in most places; the rest works the same in other agents.

## Install

| You use | Follow |
|---------|--------|
| Claude in the browser or the desktop app's chat | [Claude app](#claude-app) |
| Claude Code | [Claude Code](#claude-code) |
| Codex, Gemini CLI, Cursor, GitHub Copilot or another agent | [Other agents](#other-agents) |

### Claude app

Skills work on Free, Pro, Max, Team and Enterprise plans.

1. Download [`mtg-skill-bundle-en.zip`](../../releases/latest/download/mtg-skill-bundle-en.zip)
   (about 11 MB). Keep it zipped. If your browser unzips downloads by itself, turn that off or
   download it with another browser.
2. In Claude, open **Settings > Capabilities** and turn on **Code execution and file creation**
   (some versions call it **Create and edit files**). The skill runs a small Python script, so it needs this.
3. Open [**Customize > Skills**](https://claude.ai/customize/skills), click **+**, then
   **Create skill > Upload a skill**, and choose the zip.
4. Check that the `personal-tutor` skill is switched on.

On Team and Enterprise plans, an owner may need to allow code execution and skills for the
organization first. Claude's help center has more on
[using skills](https://support.claude.com/en/articles/12512180-use-skills-in-claude).

### Claude Code

You need `python3` (3.9 or newer) and nothing else. In a Claude Code session, run:

```
/plugin marketplace add rmayobre/personal-tutor
/plugin install mtg@mtg-skills
```

If Claude Code says a reload is needed, run `/reload-plugins`. The skill is listed as `mtg:personal-tutor`.
The first question downloads the card data (about 11 MB), so be online for that one.

If you have no GitHub SSH key and adding the marketplace fails, set
`CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` before starting Claude Code.

<details>
<summary>Install as a plain skill instead of a plugin</summary>

Download the [bundle zip](../../releases/latest/download/mtg-skill-bundle-en.zip) and unzip it
into a skills folder:

```bash
unzip mtg-skill-bundle-en.zip -d ~/.claude/skills/   # every project
unzip mtg-skill-bundle-en.zip -d .claude/skills/     # one project
```

You should end up with `~/.claude/skills/personal-tutor/SKILL.md` (or `.claude/skills/personal-tutor/SKILL.md`).
Restart Claude Code to pick it up.

</details>

### Other agents

Any agent that reads `SKILL.md` skills and can run commands should work. You need `python3` (3.9 or
newer). Codex, Gemini CLI, Cursor and GitHub Copilot all read skills from `~/.agents/skills/`
(every project) and `.agents/skills/` (one project).

Download the [bundle zip](../../releases/latest/download/mtg-skill-bundle-en.zip), which includes the
card data, and unzip it there:

```bash
mkdir -p ~/.agents/skills
unzip mtg-skill-bundle-en.zip -d ~/.agents/skills
```

You should end up with `~/.agents/skills/personal-tutor/SKILL.md`. Restart the agent, then ask a question. To
call the skill by name, type `$personal-tutor` in Codex or `/personal-tutor` in Cursor and Copilot.

<details>
<summary>Install with a command instead</summary>

These install the skill without card data, so the first question downloads it (about 11 MB).

```bash
# Gemini CLI
gemini skills install https://github.com/rmayobre/personal-tutor --path skills/personal-tutor

# Codex, Cursor, Copilot, Gemini CLI and many others, using the "skills" tool (needs Node.js)
npx skills add rmayobre/personal-tutor --skill personal-tutor -g
```

</details>

**Codex** blocks network access and writing outside your project by default. Card and rules lookups
work with the bundle zip. For prices and other live data, updating the card data, or saving your
collection, Codex needs your approval to run the command outside its sandbox. You can also turn the
network on in `~/.codex/config.toml`:

```toml
[sandbox_workspace_write]
network_access = true
```

## Your first questions

Start a new chat and ask:

> What does Lightning Bolt do, and is it legal in Pauper?

Claude should run the skill's script and answer from the card data. The first answer can take a few
seconds longer while the data unpacks. If Claude answers without using the skill, name it:
*"Use the personal-tutor skill to..."*.

Then try something bigger:

> Build me a budget Golgari Commander deck about sacrificing creatures, and explain the main plan.

You can keep going in the same chat: *"swap out the expensive cards"*, *"is the land count right?"*,
*"give me the list for Moxfield"*.

## What you can do

Items marked 🌐 need [live data](#live-data-prices-combos-and-recommendations). Everything else works offline.

### Look up cards

- *"Show me the rulings for Blood Moon."*
- *"Which sets has Sol Ring been printed in?"*
- *"Find blue instants that draw cards for two mana or less and are legal in Pauper."*

Misspelled and partial names work too.

### Ask rules questions

- *"How does commander damage work?"*
- *"What happens with Blood Moon and Urborg, Tomb of Yawgmoth on the battlefield?"*
- *"If I have trample and deathtouch, how much damage do I need to assign to a blocker?"*

Claude cites rule numbers from the Comprehensive Rules, so you can check the answer. It isn't a
judge: at a tournament, ask one.

### Build and check decks

Paste a decklist or attach a file from Arena, MTGO, Moxfield or Archidekt, or a CSV.

- *"Is this deck legal in Modern?"* checks bans, copy limits, deck size and color identity.
- *"Do I have enough lands and blue sources?"* uses Frank Karsten's method.
- *"What are the odds of having a one-drop in my opening hand?"*
- *"Goldfish this deck. How often do I get stuck on lands, and when does my commander come down?"*
- *"I cut two lands for two mana rocks. Is the new list better?"*
- *"Convert this list for Arena."*
- *"Check this deck: `https://moxfield.com/decks/...`"* 🌐 (public Moxfield and Archidekt links)
- *"What combos are in this deck, or one card away?"* 🌐
- *"What do most people play with Atraxa, and what is my list missing?"* 🌐
- *"Find cheaper replacements for the cards over $5."* 🌐

Goldfishing plays your deck alone over thousands of simulated games. It handles lands, mana, ramp,
simple card draw and attacks, and skips most other card text, so it's best for mana problems and for
comparing two versions of a deck. It doesn't play against an opponent.

### Play decks against each other

- *"Play my deck against this one 20 times. Who wins?"*
- *"Does my Commander deck do better with these five swaps?"*

Claude plays full AI-against-AI games with [Forge](https://github.com/Card-Forge/forge), a free
open-source Magic rules engine, and tells you the win rates and how games ended. Forge is not
included because of its size:

- It needs [Java 17 or newer](https://adoptium.net) and a one-time 300 MB download (about 220 MB on
  disk). Say *"set up Forge"* and Claude downloads it. If you already have Forge, set `FORGE_HOME` to its folder.
- It is meant for agents on your own computer, such as Claude Code or Codex. The Claude app runs skills in a
  temporary sandbox that may lack Java and would need the download again each time, so don't count on it there.
- Two-player 60- and 40-card decks and Commander tables work. Brawl, Oathbreaker and Duel Commander don't.
- Forge's AI plays simple, aggressive decks best and combo or control decks poorly. Treat the results as a
  rough comparison.

### Find a deck's weaknesses

- *"Simulate my deck and tell me what its weaknesses are."*
- *"Why does this deck keep losing to that one? What should I swap?"*

Claude goldfishes the deck, plays it against your opponents' lists (or preconstructed decks) with Forge,
and compares the games it won with the games it lost. You get win rates, the problems that stand out,
the evidence for each, and suggested swaps. On a 4-core computer, 40 two-player games took under a minute;
20 one-on-one Commander games took about a minute. Four-player tables work too but are many times slower.
Without Forge you still get the goldfishing half.

### Use the cards you own

Attach a collection export from ManaBox, Deckbox, Moxfield or Archidekt, any CSV with a card name
column, or a plain list.

- *"Import my collection. Which commanders could I build around?"*
- *"Build a deck using only cards I own."*
- *"What am I missing for this deck, and what would it cost?"* (the cost needs 🌐)

In the Claude app, each new chat may start without your collection, so attach the export again. In
Claude Code and other agents on your computer it stays in `~/.mtg-skill/collection.json`.

### Draft and sealed 🌐

- *"What are the best commons in FDN?"*
- *"Pick 3, I'm blue-white so far. Which of these cards should I take?"*
- *"Here's my sealed pool. Build me a 40-card deck."*

## Live data: prices, combos and recommendations

Prices, combos, Commander recommendations, draft ratings and deck links come from other sites, so
Claude needs network access for them. In Claude Code this normally works already, and Codex needs
[your approval](#other-agents). In the Claude app,
turn on **Allow network egress** under **Settings > Capabilities**. On Team and Enterprise plans an owner controls it.

If your settings limit which domains Claude can reach, allow the ones you want:

| For | Domains |
|-----|---------|
| Newer card data | `github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com` |
| Prices, images, searches by card role, budget swaps ([Scryfall](https://scryfall.com)) | `api.scryfall.com` |
| Combos ([Commander Spellbook](https://commanderspellbook.com)) | `backend.commanderspellbook.com` |
| Commander recommendations ([EDHREC](https://edhrec.com)) | `json.edhrec.com` |
| Draft and sealed ratings ([17Lands](https://www.17lands.com)) | `www.17lands.com` |
| Deck links | `api2.moxfield.com`, `archidekt.com` |

Answers are cached for a day. Without network access, Claude says the live data is unavailable and
uses the offline data.

## Updating

**Card data** updates itself. New data is published when sets, banlists or rules change (checked
every Monday), and the skill looks for it at most once a day when it has network access. You can also
say *"update the card data"*. In the Claude app without network access, download the newest zip and upload it again.

**The skill itself** changes less often:

- **Claude app:** delete the old skill (`personal-tutor`, or `mtg` up to version 2.2) under
  **Customize > Skills**, then upload the
  [newest zip](../../releases/latest/download/mtg-skill-bundle-en.zip).
- **Claude Code:** run `/plugin`, open the **Marketplaces** tab, select `mtg-skills` and choose
  **Update marketplace**. You can turn on auto-update in the same menu; it is off by default.
- **Other agents:** delete the old `personal-tutor` (or `mtg`) folder and unzip the newest zip in its
  place, or run your install command again.

If you are moving from `mtg`, don't skip deleting it: the new name means it isn't replaced, and with
both installed your agent may pick the old one. Your card collection and downloaded card data are
stored outside the skill, so they carry over.

## Troubleshooting

| Problem | Try this |
|---------|----------|
| Claude answers from memory | Check that the `personal-tutor` skill and code execution are both on, start a new chat, and say "use the personal-tutor skill". |
| "No card data found" | The skill has no data and no network. Use `mtg-skill-bundle-en.zip`, which includes the data, or allow the GitHub domains above. |
| Forge or Java is missing | Full games need both. See [Play decks against each other](#play-decks-against-each-other). |
| "Online lookup failed" | Allow the domain for that feature in the table above. |
| A new card or ban is missing | Say "update the card data". Very recent changes may not be published yet. |
| The data "needs a newer version of this skill" | [Update the skill](#updating). It keeps working with the data it has. |

Something else? [Open an issue](https://github.com/rmayobre/personal-tutor/issues).

## How it works

The agent reads the instructions in [`skills/personal-tutor/SKILL.md`](skills/personal-tutor/SKILL.md) and runs a Python script
that queries a local database built from [MTGJSON](https://mtgjson.com). Because the data is a local
file, card lookups never hit an API rate limit.

### Release files

Card data is not committed to this repo. Each GitHub release attaches it, under
file names that never change, so `releases/latest/download/<name>` is always the newest:

| Asset | What it is | Use it for |
|-------|------------|------------|
| `mtg-skill-bundle-en.zip` | Skill + English card data and rules | Claude app uploads and other agents (works without network) |
| `mtg-skill.zip` | Skill only, no data | Anywhere with network: downloads data on first use |
| `mtg-plugin.zip` | Claude Code plugin (skill only) | Installed by the marketplace |
| `mtg-dataset-en.tar.xz` | Card database + Comprehensive Rules | Data only; what the skill downloads |
| `mtg-dataset-en.json` | That dataset's version, schema and sha256 | What the skill checks for updates |
| `data-fingerprint.json` | Banlists, sets and rules summary | What the weekly refresh compares against |

Releases are English only for now. The build supports other languages, which would add
`mtg-dataset-<lang>.*` and `mtg-skill-bundle-<lang>.zip` (English plus that language).

### Card data updates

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
```

Settings: `MTG_AUTO_UPDATE=0` turns the daily check off, `MTG_UPDATE_HOURS`
changes its interval, `MTG_DATASET_LANG` picks the language (if a release has it), and
`MTG_DATASET_URL` downloads from another place (a fork's releases, or a local
`file://` folder).

## Development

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
python3 build/build_db.py --out skills/personal-tutor/data/mtg.sqlite              # English only (default)
python3 build/build_db.py --languages en,de --out skills/personal-tutor/data/mtg.sqlite
python3 build/fetch_rules.py --out skills/personal-tutor/data/rules.txt

# Release-style files
python3 build/make_dataset.py --db skills/personal-tutor/data/mtg.sqlite --rules skills/personal-tutor/data/rules.txt \
    --language en --version dev --out-dir dist
python3 build/package_skill.py skills/personal-tutor dist/mtg-skill.zip --max-mb 29
python3 build/package_skill.py skills/personal-tutor dist/mtg-skill-bundle-en.zip --max-mb 29 \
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
python3 build/fetch_rules.py --url "https://media.wizards.com/.../MagicCompRules 20261106.txt" --out skills/personal-tutor/data/rules.txt
python3 build/fetch_rules.py --input "MagicCompRules 20261106.txt" --out skills/personal-tutor/data/rules.txt  # already downloaded
```

If the rules link can't be found during a release, run the workflow manually and set `rules_url`.

## Credits

This project stands on the work of others. Thank you to:

- **[MTGJSON](https://mtgjson.com)** ([GitHub](https://github.com/mtgjson/mtgjson)),
  by Zach Halpern and the MTGJSON team and contributors, for every bit of card
  data: Oracle text, legalities, rulings, printings, and sets. MTGJSON data is
  MIT licensed (Copyright © 2018 – Present, Zach Halpern); its license notice
  ships in every skill zip and dataset as
  [`NOTICE.md`](skills/personal-tutor/NOTICE.md). If MTGJSON helps you too, consider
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
- **[Forge](https://github.com/Card-Forge/forge)** and its contributors, for the rules engine and AI
  behind full game simulation. Forge is licensed under GPL-3.0, is downloaded separately and
  is not part of this project. This project is not affiliated with Forge.
- **Wizards of the Coast**, for the [Comprehensive Rules](https://magic.wizards.com/en/rules).

Magic: The Gathering, its card names, text, mana symbols, and rules are
© Wizards of the Coast LLC. This project is unofficial Fan Content permitted
under the [Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy).
Not approved/endorsed by Wizards. Portions of the materials used are property
of Wizards of the Coast. ©Wizards of the Coast LLC.

## License

Copyright (C) 2026 Ryan Bishop Mayobre

Personal Tutor's own code is free software under the GNU General Public License,
version 3 only ([LICENSE](LICENSE)). You may use, change and share it; if you distribute
it or a modified version, you must pass on the same freedoms and the source code. It
comes with no warranty. Releases up to v2.1.0, and data refreshes of them (v2.1.x), are
under the BSD 3-Clause License they shipped with.

The license covers the code, not the card data or rules, which keep their owners' terms.
Full third-party license texts are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
