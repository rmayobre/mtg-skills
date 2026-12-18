---
name: mtg
description: Look up Magic the Gathering cards (Oracle text, types, mana costs, format legality, rulings, printings, sets), answer rules questions from the included Comprehensive Rules (rule numbers, keywords, glossary, Commander and other variants), and help build or check decks, using offline data, plus optional online lookups for card prices and images, Scryfall function tags (otag:ramp), Commander Spellbook combos, EDHREC Commander recommendations (popular and high-synergy cards for a commander), and 17Lands draft/sealed ratings (pick order, pack picks, sealed pool builds). Use whenever the user asks about MTG cards, sets, formats, banlists, rules interactions, prices, combos, deckbuilding, what to play with a commander, or drafting/sealed.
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
4. Write the list to a file and run `deck FILE --format FORMAT` before
   presenting it. Fix every problem it reports.
5. For Commander, if the network works, run `edhrec COMMANDER` early to see
   what real decks play (step 2), and `combos --deck FILE` at the end to
   mention combos the deck has or is one card away from. Note any infinite
   combo the user may not want at their table.

## Cite websites you used

Whenever an answer uses information from a website (Scryfall, Commander
Spellbook, EDHREC, 17Lands), link that site's homepage and the exact page the
information came from. Every online command ends with a line like
`Source: EDHREC (https://edhrec.com) — https://edhrec.com/commanders/...`
(`source` in `--json`); copy both links into your answer, e.g.
"Source: [EDHREC](https://edhrec.com) ([Atraxa page](https://edhrec.com/commanders/...))".
Per-card and per-combo links in the output are better still when you discuss
one card or combo. Offline answers need no website link; credit MTGJSON or the
Comprehensive Rules when asked where the data comes from.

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
  command; it is authoritative for legality as of the card data's date.
- Prices are Scryfall's daily market prices in USD/EUR/MTGO tix. Say they are
  approximate and from today.
- If a command exits with "online lookup failed", the sandbox has no network.
  Do not retry. Tell the user live data was unavailable and that they can turn
  on network access for code execution and allow `api.scryfall.com` and
  `backend.commanderspellbook.com`, then answer from the offline data.
- Do not fetch these APIs any other way (curl, web search) to get around a
  failure.

## Commander recommendations (EDHREC, online)

```bash
python3 scripts/mtg.py edhrec "Atraxa, Grand Unifier"              # high synergy, top, game changers, new
python3 scripts/mtg.py edhrec "Tymna the Weaver" --partner "Thrasios, Triton Hero"
python3 scripts/mtg.py edhrec "Atraxa, Grand Unifier" --theme proliferate --budget budget
python3 scripts/mtg.py edhrec "Atraxa, Grand Unifier" --deck decklist.txt --sort synergy  # upgrades
python3 scripts/mtg.py edhrec "Atraxa, Grand Unifier" --average > avg.txt   # EDHREC's average deck
```

- Inclusion = share of decks that could play the card that do. Synergy =
  how much more often it appears with this commander than in other decks of
  its colors. High synergy finds the commander's real theme; high inclusion
  finds staples. Say which you are showing.
- `--deck` leaves out cards the deck already has: use it for "what should I
  add". `--category creatures|lands|manaartifacts|...` or `--all` for more lists.
  The output lists the commander's themes; pass one with `--theme SLUG`.
- Cards flagged `not legal in Commander` must not be recommended.
- Read the Oracle text of anything you recommend with `card`, and run
  `deck FILE --format commander` on any list you hand over (`--average` too).

## Draft and sealed (17Lands, online)

```bash
python3 scripts/mtg.py limited ratings FDN --limit 40          # best cards by GIH WR, with grades
python3 scripts/mtg.py limited ratings FDN --rarity common --card-color R
python3 scripts/mtg.py limited colors FDN                      # archetype win rates
python3 scripts/mtg.py limited pick FDN "Card A" "Card B" "Card C" --pool picks.txt --pick 3
python3 scripts/mtg.py limited pool FDN pool.txt               # sealed: best colors + a 40-card build
```

- Set codes are 17Lands' (usually the set code). The default event is
  `PremierDraft`; pass `--format Sealed` or `TradDraft` when asked.
- `pick`: give every card in the pack. With `--pool` (cards already picked)
  or `--colors WU` it marks on-color cards; with `--pick N` it flags cards
  likely to wheel. Recommend the top card unless an on-color card is close.
- `pool`: reads a list like `deck` does. It ranks the color pairs and prints
  23 spells plus 17 basics; review it (creature count, curve, removal,
  splash candidates) before presenting, and check it with `deck`.
- Every answer ends with the 17Lands credit line (CC BY 4.0): keep it when
  you quote the numbers, e.g. "Data: 17Lands, CC BY 4.0".
- Grades are this skill's, from GIH WR relative to the set (A+ is about 2
  standard deviations above average); cards with few games get `?`. Early in
  a set the data is thin, so say so. See `references/limited.md` for the
  metrics.
- On "online lookup failed", say 17Lands/EDHREC data was unavailable and
  that the user can allow `www.17lands.com` / `json.edhrec.com` for code
  execution; then judge cards from their Oracle text.

## What the data does not have

- Prices and card images (use `price` online). Offline, give the Scryfall link
  `https://scryfall.com/card/<scryfall_id>` from `printings --json`.
- Synergy tags and combos (use `scryfall` and `combos` online).
- Tokens are not included yet.
- Printings and translations only for the languages the data was built with
  (`info` shows them; the default is English only). Other languages are separate
  downloads: `data update --language de` (holds English plus German).

For the table layout and SQL examples, read `references/schema.md`.
