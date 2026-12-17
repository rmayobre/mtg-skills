---
name: mtg
description: Look up Magic the Gathering cards (Oracle text, types, mana costs, format legality, rulings, printings, sets), answer rules questions from the included Comprehensive Rules (rule numbers, keywords, glossary, Commander and other variants), help build or check decks, import and export decklists (Arena, MTGO, Moxfield, Archidekt), and do deck math (draw odds, land counts, colored sources), using offline data, plus optional online lookups for card prices and images, Scryfall function tags (otag:ramp), and Commander Spellbook combos. Use whenever the user asks about MTG cards, sets, formats, banlists, rules interactions, prices, combos, decklists, mana bases, or deckbuilding.
---

# Magic: The Gathering card data

This skill queries a local SQLite database built from [MTGJSON](https://mtgjson.com)
plus the Comprehensive Rules, through a CLI at `scripts/mtg.py`. Local queries
have no rate limits, so prefer them over web searches or card APIs for card
facts. Use only the Python standard library to run it.

All paths below are relative to this skill's folder.

## Card data

The data is a separate download that refreshes weekly; the CLI manages it:

- If the skill bundles data (`data/mtg-dataset-<lang>.tar.xz`), the first
  command unpacks it (a few seconds, prints a note). This works offline.
- At most once a day a command checks for newer data and downloads it
  (about 10 MB) when the network allows. It prints `Updated card data to ...`
  when it does; mention that to the user. Failed checks are silent and the
  local data is used.
- Without any local data, the first command tries to download it.

When asked where the data comes from, credit MTGJSON (card data) and Wizards
of the Coast (rules); `NOTICE.md` has the full credits.

`python3 scripts/mtg.py data` shows which data is in use and its age;
`data update` checks right now (use it when the user asks for the newest data
or the data looks out of date). Don't download the data any other way.

If a command fails with `No card data found`, there is no local data and no
network. Do not retry. Tell the user that card lookups need either network
access for code execution (allowing `github.com`,
`objects.githubusercontent.com` and `release-assets.githubusercontent.com`) or
the skill zip that includes data, `mtg-skill-bundle-en.zip` from
https://github.com/rmayobre/mtg-skills/releases. Then answer from general
knowledge, clearly saying it is unverified and may be out of date.

If a note says the latest data `needs a newer version of this skill`, keep
using the installed data and tell the user to update the skill from the same
releases page.

## Always check, never recall

Card text, legality, and banlists change. Before stating a card's text, mana
cost, type, or legality, look it up with the CLI rather than answering from
memory. Run `python3 scripts/mtg.py info` to see the data's MTGJSON date; if the
user asks about something newer than that (a just-released set, a ban announced
after the build date), run `data update` once, and if that fails or finds
nothing newer, say the data may be out of date.

## Commands

```bash
python3 scripts/mtg.py card "Lightning Bolt"                # Oracle text, legality, sets
python3 scripts/mtg.py card "fire // ice" --rulings          # add official rulings
python3 scripts/mtg.py card Ice --printings                  # face names and fuzzy names work
python3 scripts/mtg.py search --type "Legendary Creature" --identity '<=BG' --format commander --order edhrec
python3 scripts/mtg.py search --text "draw a card" --colors U --mv '<=2' --format pauper --show-text
python3 scripts/mtg.py search --keyword Flying --type=-Creature  # '-' excludes a type
python3 scripts/mtg.py printings "Sol Ring"
python3 scripts/mtg.py rulings "Black Lotus"
python3 scripts/mtg.py set MH3                               # set info + card list
python3 scripts/mtg.py sets --query horizons
python3 scripts/mtg.py deck decklist.txt --format modern     # counts, curve, legality problems
python3 scripts/mtg.py mana decklist.txt --format modern     # land count, colored sources, curve
python3 scripts/mtg.py odds --deck-size 60 --copies 4 --turns 3  # draw odds by turn
python3 scripts/mtg.py export decklist.txt --to arena        # convert for Arena/MTGO/Moxfield/Archidekt
python3 scripts/mtg.py sql "SELECT name, edhrec_rank FROM cards WHERE text LIKE '%proliferate%' ORDER BY edhrec_rank LIMIT 10"
```

Add `--json` to any command for structured output. Every command has `--help`.

### Search filters (all combine with AND)

| Flag | Meaning |
|------|---------|
| `--name`, `--text`, `--type` | Substring match (case-insensitive). Repeatable. Exclude a type with `--type=-Creature` (the `=` is required). |
| `--keyword` | Keyword ability, e.g. `Flying`, `Ward`. |
| `--colors`, `--identity` | `UR` exactly U+R; `>=UR` at least; `<=UR` within (use this for commander color identity); `C` colorless. |
| `--mv`, `--power`, `--toughness` | Number with optional `<`, `<=`, `>`, `>=`, `=`, `!=`. |
| `--format` | Legal in a format: `standard`, `pioneer`, `modern`, `legacy`, `vintage`, `pauper`, `commander`, `brawl`, `historic`, `timeless`, `oathbreaker`, ... |
| `--rarity`, `--set` | Has a printing at that rarity / in that set. |
| `--commander` | Can be a commander. |
| `--order` | `edhrec` (popularity, default), `name`, `mv`, `power`. |

Un-set (silver border / acorn) cards are hidden unless `--include-funny`.

### Decklists

`deck`, `mana`, `export` and `odds --deck` read Arena, MTGO (.txt or .dek),
Moxfield, Archidekt and CSV lists (`4 Lightning Bolt`, `4x Lightning Bolt`,
`1 Sol Ring (C21) 263 *F*`, `1x Sol Ring (c21) 263 [Ramp]`). Use `Commander`,
`Companion`, `Deck`, `Sideboard` and `Maybeboard` headers, or pass
`--commander NAME`. Use `-` as the file to read from stdin. When the user
pastes a list, write it to a file first. Card names are fixed against the
data; unrecognized ones are listed, so ask the user about those.

- `deck FILE --format F` reports banned/not-legal cards, copy limits (basic
  lands and "any number" cards are allowed), deck and sideboard size, and
  commander color identity. The maybeboard is not checked.
- `export FILE --to arena|mtgo|moxfield|archidekt|text|json [--out PATH]`
  converts a list for another app (front-face names for Arena and MTGO; MTGO
  puts commanders in the sideboard). Give the user the result in a code block
  or as a file. `--no-printings` drops set codes, e.g. when Arena does not have
  that printing.
- A public Moxfield or Archidekt link works in place of FILE (needs network;
  see Online lookups). Other sites: ask the user to paste the exported text.

### Deck math

Use these instead of estimating odds or land counts yourself.

```bash
python3 scripts/mtg.py mana deck.txt --format commander      # lands, sources, curve, land-drop odds
python3 scripts/mtg.py odds --deck-size 99 --copies 10 --multiplayer   # Commander: draw on turn 1
python3 scripts/mtg.py odds --deck deck.txt --card "Sol Ring" --card "Arcane Signet"  # any of these
python3 scripts/mtg.py odds --deck-size 40 --copies 17 --at-least 3 --turns 4         # 3+ lands
```

- `mana` gives a recommended land count from Frank Karsten's 2022 formula
  (average mana value of nonland cards, minus cheap card draw/ramp), then for
  each color the sources the deck has versus those needed for its hardest
  card to cast on curve. `SHORT by N` means the mana base needs N more sources
  of that color (or a lower curve in it). Cheap draw/ramp is detected from card
  text; check the list it prints and correct it with `--ramp N` if needed.
- `odds` gives the chance to see at least N copies (`--at-least`) in the
  opening hand and by each turn, on the play and on the draw. `--hand 6` after a
  mulligan; `--seen N` for any number of cards seen.
- Say the numbers are probabilities without mulligans, and for Commander that
  the source counts are a bit conservative. For the method, read
  `references/decks.md`.

## Rules questions

The card data includes the official Comprehensive Rules. Answer rules
questions from them, not from memory, and cite rule numbers.

```bash
python3 scripts/mtg.py rules 903.4          # a rule and its subrules (903.4a, 903.4b, ...)
python3 scripts/mtg.py rules 702.19b        # one subrule
python3 scripts/mtg.py rules 903            # a whole section (Commander); 9 lists chapter 9's sections
python3 scripts/mtg.py rules commander damage   # rules containing all the words, plus glossary matches
python3 scripts/mtg.py rules                # table of contents with the effective date
python3 scripts/mtg.py glossary "first strike"  # glossary definition
```

1. For a card interaction, read each card's Oracle text and rulings first
   (`card NAME --rulings`). Card rulings often answer the question directly.
2. Find the governing rules with a keyword search, then read them in full by
   number. Follow "See rule ..." references the text points to.
3. Answer with the rule numbers you relied on (e.g. "per 702.19b"). Say which
   rules version you used if timing matters (`rules` prints the effective date).

Useful sections: 1xx game concepts, 3xx card types, 5xx turn structure,
6xx spells/abilities/effects (601 casting, 603 triggers, 613 layers, 614-616
replacement effects), 702 keyword abilities, 704 state-based actions, 8xx
multiplayer, 903 Commander, 9xx other casual variants. Tournament policy
(deck registration, penalties) is in the Magic Tournament Rules, which are not
bundled.

## Deckbuilding workflow

1. Pin down the format and, for Commander, the commander and its color identity
   (`card NAME`).
2. Find candidates with `search` using `--identity '<=XYZ' --format FORMAT`
   and `--text`/`--type` for the role you need (ramp, removal, draw, win
   conditions). `--order edhrec` surfaces popular staples first.
3. Read the actual Oracle text of anything you recommend with `card`.
4. Write the list to a file and run `deck FILE --format FORMAT` and
   `mana FILE --format FORMAT` before presenting it. Fix every legality
   problem, and fix the land count or color sources if `mana` flags them.
5. Offer the list in the user's app format with `export --to ...`.
6. For Commander, if the network works, run `combos --deck FILE` and mention
   combos the deck has or is one card away from. Note any infinite combo the
   user may not want at their table.

## Online lookups (optional, need network)

These commands call free public APIs for what the offline data lacks. Use the
offline commands first whenever they can answer; go online only for:

| Need | Command |
|------|---------|
| Cards by role or synergy (ramp, sac outlets, tutors, removal) | `scryfall 'otag:ramp id<=bg f:commander'` |
| Today's price, card image, buy links | `price "Sol Ring"` (`--set C21` for one printing) |
| Combos with a card | `combos --card "Thassa's Oracle" --identity ub` |
| Combos a deck has or is one card from | `combos --deck decklist.txt` |
| A deck from a Moxfield or Archidekt link | `deck URL`, `mana URL`, `export URL --to arena` |

```bash
python3 scripts/mtg.py scryfall 'otag:sacrifice-outlet id<=br f:commander usd<2' --show-text
python3 scripts/mtg.py scryfall 'otag:removal t:instant f:pauper' --order usd --limit 15
python3 scripts/mtg.py combos --query 'result:"Infinite mana" coloridentity<=g'
```

- `scryfall` takes full Scryfall syntax. Function tags (`otag:`) are community
  labels for what a card does; they find synergy pieces that a `--text` search
  misses. Common tags: `ramp`, `mana-rock`, `card-draw`, `removal`,
  `board-wipe`, `counterspell`, `tutor`, `sacrifice-outlet`, `recursion`,
  `token-generator`, `lifegain`. Art tags are `atag:`.
- Keep it to a few calls per question. Responses are cached for a day and calls
  are spaced out, but each new query is a real request. Prefer one broad query
  with `--limit` over many narrow ones.
- Still read the Oracle text of anything you recommend with the offline `card`
  command; it is authoritative for legality as of the card data's date.
- Prices are Scryfall's daily market prices in USD/EUR/MTGO tix. Say they are
  approximate and from today.
- If a command exits with "online lookup failed", the sandbox has no network.
  Do not retry. Tell the user live data was unavailable and that they can turn
  on network access for code execution and allow `api.scryfall.com` and
  `backend.commanderspellbook.com` (and `api2.moxfield.com` or `archidekt.com`
  for deck links; or ask the user to paste the list), then answer from the
  offline data.
- Do not fetch these APIs any other way (curl, web search) to get around a
  failure.

## What the data does not have

- Prices and card images (use `price` online). Offline, give the Scryfall link
  `https://scryfall.com/card/<scryfall_id>` from `printings --json`.
- Synergy tags and combos (use `scryfall` and `combos` online).
- Tokens are not included yet.
- Printings and translations only for the languages the data was built with
  (`info` shows them; the default is English only). Other languages are separate
  downloads: `data update --language de` (holds English plus German).

For the table layout and SQL examples, read `references/schema.md`.
