---
name: mtg
description: Look up Magic the Gathering cards (Oracle text, types, mana costs, format legality, rulings, printings, sets) and help build or check decks, using a bundled offline MTGJSON database, plus optional online lookups for card prices and images, Scryfall function tags (otag:ramp), and Commander Spellbook combos. Use whenever the user asks about MTG cards, sets, formats, banlists, prices, combos, or deckbuilding.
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

## Deckbuilding workflow

1. Pin down the format and, for Commander, the commander and its color identity
   (`card NAME`).
2. Find candidates with `search` using `--identity '<=XYZ' --format FORMAT`
   and `--text`/`--type` for the role you need (ramp, removal, draw, win
   conditions). `--order edhrec` surfaces popular staples first.
3. Read the actual Oracle text of anything you recommend with `card`.
4. Write the list to a file and run `deck FILE --format FORMAT` before
   presenting it. Fix every problem it reports.
5. For Commander, if the network works, run `combos --deck FILE` and mention
   combos the deck has or is one card away from. Note any infinite combo the
   user may not want at their table.

## Online lookups (optional, need network)

Three commands call free public APIs for what the offline data lacks. Use the
offline commands first whenever they can answer; go online only for:

| Need | Command |
|------|---------|
| Cards by role or synergy (ramp, sac outlets, tutors, removal) | `scryfall 'otag:ramp id<=bg f:commander'` |
| Today's price, card image, buy links | `price "Sol Ring"` (`--set C21` for one printing) |
| Combos with a card | `combos --card "Thassa's Oracle" --identity ub` |
| Combos a deck has or is one card from | `combos --deck decklist.txt` |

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
  command; it is authoritative for legality in the bundled data's date.
- Prices are Scryfall's daily market prices in USD/EUR/MTGO tix. Say they are
  approximate and from today.
- If a command exits with "online lookup failed", the sandbox has no network.
  Do not retry. Tell the user live data was unavailable and that they can turn
  on network access for code execution and allow `api.scryfall.com` and
  `backend.commanderspellbook.com`, then answer from the offline data.
- Do not fetch these APIs any other way (curl, web search) to get around a
  failure.

## What the data does not have

- Prices and card images (use `price` online). Offline, give the Scryfall link
  `https://scryfall.com/card/<scryfall_id>` from `printings --json`.
- Synergy tags and combos (use `scryfall` and `combos` online).
- Tokens are not included yet.
- Printings and translations only for the languages the database was built with
  (`info` shows them; the default release is English only).

For the table layout and SQL examples, read `references/schema.md`.
