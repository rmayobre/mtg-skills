---
name: mtg
description: Look up Magic the Gathering cards (Oracle text, types, mana costs, format legality, rulings, printings, sets), answer rules questions from the bundled Comprehensive Rules (rule numbers, keywords, glossary, Commander and other variants), and help build or check decks, using offline data. Use whenever the user asks about MTG cards, sets, formats, banlists, rules interactions, or deckbuilding.
---

# Magic: The Gathering card data

This skill ships an offline SQLite database built from [MTGJSON](https://mtgjson.com)
at `data/mtg.sqlite.xz`, plus a query CLI at `scripts/mtg.py`. The first command
unpacks the database to a temp folder (a few seconds, prints a note); later
commands reuse it. It needs no network
access and has no rate limits, so prefer it over web searches or card APIs for
card facts. Use only the Python standard library to run it.

All paths below are relative to this skill's folder.

## Always check, never recall

Card text, legality, and banlists change. Before stating a card's text, mana
cost, type, or legality, look it up with the CLI rather than answering from
memory. Run `python3 scripts/mtg.py info` to see the data's MTGJSON date; if the
user asks about something newer than that (a just-released set, a ban announced
after the build date), say the bundled data may be out of date.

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

`deck` reads Arena, MTGO, or plain lists (`4 Lightning Bolt`, `4x Lightning Bolt`,
`1 Sol Ring (C21) 263`). Use `Commander`, `Deck`, and `Sideboard` headers, or
pass `--commander NAME`. Use `-` as the file to read from stdin. With `--format` it
reports banned/not-legal cards, copy limits (basic lands and "any number" cards
are allowed), deck size, sideboard size, and commander color identity.

## Rules questions

The release also bundles the official Comprehensive Rules as `data/rules.txt`.
Answer rules questions from it, not from memory, and cite rule numbers.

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
4. Write the list to a file and run `deck FILE --format FORMAT` before
   presenting it. Fix every problem it reports.

## What the data does not have

- Prices and live market data (not bundled). Say so if asked.
- Card images. Give the Scryfall link instead:
  `https://scryfall.com/card/<scryfall_id>` using `printings --json`.
- Tokens are not included yet.
- Printings and translations only for the languages the database was built with
  (`info` shows them; the default release is English only).

For the table layout and SQL examples, read `references/schema.md`.
