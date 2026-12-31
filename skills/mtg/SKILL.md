---
name: mtg
description: Look up Magic the Gathering cards (Oracle text, types, mana costs, format legality, rulings, printings, sets), answer rules questions from the included Comprehensive Rules (rule numbers, keywords, glossary, Commander, variants), help build or check decks, import and export decklists (Arena, MTGO, Moxfield, Archidekt), do deck math (draw odds, land counts, colored sources), goldfish decks (solo games), simulate full games (Forge engine) and find a deck's weaknesses, track the user's card collection (import CSVs; what can I build, what am I missing), using offline data, plus optional online lookups for card prices and images, budget swaps, Scryfall function tags (otag:ramp), Commander Spellbook combos, EDHREC Commander recommendations, and 17Lands draft/sealed ratings. Use whenever the user asks about MTG cards, sets, formats, banlists, rules interactions, prices, combos, budget decks, their collection, decklists, mana bases, deckbuilding, deck matchups, what to play with a commander, or drafting/sealed.
license: GPL-3.0-only for the code (see LICENSE); NOTICE.md has the card data licenses
compatibility: Needs Python 3.9+ (standard library only) and an agent that can run commands. Works offline when the skill includes its data; otherwise the first run downloads it from GitHub. Prices, combos, recommendations and draft ratings need network access. Full game simulation also needs Java 17+ and a 300 MB download.
---

# Personal Tutor: Magic: The Gathering card data

This skill, `mtg`, is part of the Personal Tutor project. It queries a local SQLite database built from [MTGJSON](https://mtgjson.com)
plus the Comprehensive Rules, through a CLI at `scripts/mtg.py`. Local queries
have no rate limits, so prefer them over web searches or card APIs for card
facts. Use only the Python standard library to run it.

## Running the script

- Paths below are relative to the folder that holds this `SKILL.md`, which is
  usually not your working directory. Run the script by its full path (e.g.
  `python3 /path/to/mtg/scripts/mtg.py card "Sol Ring"`) and stay in the
  user's directory, so their deck and collection files resolve. On Windows use
  `python` or `py` if `python3` is missing.
- The script writes only outside the skill: card data in `~/.cache/mtg-skill/`
  (or the temp folder) and the collection in `~/.mtg-skill/`. Don't write
  files into the skill folder.
- If you run commands in a sandbox that blocks network access or writing to
  the home folder (Codex does by default), card and rules lookups still work
  once data is present. When a command fails because of the sandbox, ask for
  approval to run that same command outside it, if you have a way to ask.
  Good cases: the first data download, `data update`, online lookups, and
  `collection import`.
- If you can't run commands at all, say that you can't look cards up here.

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
network. Don't retry, except once with approval as described above. Tell the
user that card lookups need either network access for the commands you run
(allowing `github.com`,
`objects.githubusercontent.com` and `release-assets.githubusercontent.com`) or
the skill zip that includes data, `mtg-skill-bundle-en.zip` from
https://github.com/rmayobre/personal-tutor/releases. Then answer from general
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
python3 scripts/mtg.py goldfish decklist.txt --format modern # simulate solo games: mana, curve, clock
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

`deck`, `mana`, `goldfish`, `export` and `odds --deck` read Arena, MTGO (.txt or .dek),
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

### Goldfishing (solo simulation)

When the user wants to test, playtest or goldfish a deck, or asks how often it
stumbles, when the commander comes down, or whether a change helps, simulate
it. It plays thousands of games against nobody in a few seconds, offline.

```bash
python3 scripts/mtg.py goldfish deck.txt --format commander               # full report
python3 scripts/mtg.py goldfish deck.txt --format modern --card "Murktide Regent" --draw
python3 scripts/mtg.py goldfish old.txt --compare new.txt --format commander  # did the change help?
python3 scripts/mtg.py goldfish deck.txt --format commander --show 1      # one game, turn by turn
```

1. Run it, then read the "Held" and "Simplified" lists: the simulator reads
   mana, ramp, fixed card draw, burn, tokens and attacks from Oracle text and
   ignores most other text. `--explain` shows how every card was read.
2. If an important card was misread (an engine, a cost reducer), check its
   text with `card` and rerun with a correction, e.g.
   `--treat "Rhystic Study=drawturn:1"`. Tell the user what you assumed.
3. To test a change, write both lists and use `--compare`. Don't present
   differences marked "within noise" as real.
4. Lead with two or three findings and what to change, not the whole table.
   Say that it is a solo simulation: mana and commander timing are its strong
   side, and the clock ignores blockers and removal. It can't say how a deck
   does against another deck.

How it plays, its limits, and every `--treat` setting: `references/goldfish.md`.

## Full game simulation (needs Forge and Java)

`simulate` plays whole AI-against-AI games between decks with
[Forge](https://github.com/Card-Forge/forge), an open-source rules engine, and
reports win rates. Use it for "which deck wins?" or "did this change help?".

```bash
python3 scripts/mtg.py forge                                  # are Forge and Java 17+ ready?
python3 scripts/mtg.py forge setup                            # download Forge (about 300 MB, once)
python3 scripts/mtg.py simulate mine.txt theirs.txt --games 20
python3 scripts/mtg.py simulate a.txt b.txt c.txt d.txt --format commander --games 5 --logs logs/
```

- Run `forge` first. If Forge is missing, ask the user before `forge setup`,
  since it is a big download. If Java is missing, tell them; don't install it
  yourself. If either can't be had here, say that full games need an agent
  running on their own computer, and offer `mana`, `odds` and matchup advice from the card texts.
- Every deck needs an opponent. If the user gives only one, ask what they play
  against, or build a typical opposing list and say that you did.
- Loading takes about 15 seconds; then 60-card games take a few seconds and
  four-player Commander games one to two minutes. It stops at `--max-minutes`
  (default 8) and reports the finished games, so give your command a longer
  timeout than that, or lower it.
- Report the 95% range, not only the win rate: 10 games can't separate close
  decks. Say that both sides were played by Forge's AI, which is weak with
  combo and control decks. Link the `Source:` page.
- For the details, options and how to compare two versions of a deck, read
  `references/simulate.md`.

## Finding a deck's weaknesses

When the user asks what is wrong with a deck, why it loses, or how to improve
it from simulated games, run `weaknesses`. It goldfishes the deck, plays it
against opponents with Forge, compares won and lost games, and lists findings
with their evidence. Run it once and reason from the report.

```bash
python3 scripts/mtg.py weaknesses deck.txt --vs foe1.txt --vs foe2.txt --logs logs/
python3 scripts/mtg.py weaknesses deck.txt --format commander --games 60       # one-on-one games against Forge's precons
python3 scripts/mtg.py weaknesses deck.txt --goldfish-only                     # no Forge or Java needed
```

1. Check `forge` first, as above. Without Forge the command still gives the
   solo half. Say that win rates are missing and why.
2. Ask who they play against only if it matters to them; without `--vs`,
   opponents are preconstructed decks from Forge, so call the win rate "against precons".
   Commander games are one-on-one, which is fast enough for many games; `--table` seats
   everyone together but gives only a few games in the same time. Say which you used.
3. It stops after `--max-minutes` (default 8): give your command a longer
   timeout, or lower it.
4. Look up the cards named in the report (`card`), and read one typical loss from
   `--logs` if the cause isn't clear. Drop findings that come from the AI
   misplaying a card, and say so.
5. Lead with the win rate and its 95% range, then the two or three main
   weaknesses, each with its number. Keep "possible" findings worded as possible.
6. Suggest a few swaps, each tied to a finding, and check legality and color
   identity. Offer to rerun with the new list, same opponents and `--seed`.

What every line means and its limits: `references/weaknesses.md`.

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

1. Find the governing rules with a keyword search, then read them in full by
   number. Follow "See rule ..." references the text points to
   (`cite NUMBER` prints a rule plus the rules it refers to).
2. Answer with the rule numbers you relied on (e.g. "per 702.19b"). Say which
   rules version you used if timing matters (`rules` prints the effective date).

### How cards interact

When the user asks what happens when specific cards meet (responses on the
stack, triggers, "instead" effects, layers, timestamps and dependency,
state-based actions), read `references/interactions.md` and follow its
procedure. Start with:

```bash
python3 scripts/mtg.py interaction "Blood Moon" "Urborg, Tomb of Yawgmoth" --rulings
python3 scripts/mtg.py cite 613.8 616.1 --follow 1   # rules + the rules they point to
```

`interaction` prints each card's Oracle text and rulings, the rules its
wording touches, where the cards meet (same layer, competing replacement
effects, simultaneous triggers), and a reading list in walkthrough order.
It is a pattern-matched lead, not a ruling: check the rulings, read the
rules in full, then answer as numbered steps in game order, each citing the
rule it rests on. If the outcome depends on timestamps or choices, give
each case.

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
   `goldfish FILE --format FORMAT` shows whether the finished list runs smoothly.
5. Offer the list in the user's app format with `export --to ...`.
6. For Commander, if the network works, run `edhrec COMMANDER` early to see
   what real decks play (step 2), and `combos --deck FILE` at the end to
   mention combos the deck has or is one card away from. Note any infinite
   combo the user may not want at their table.

## The user's collection

When the user shares a collection export (ManaBox, Deckbox, Moxfield,
Archidekt, Dragon Shield, TCGplayer, any CSV with a card name column) or a
plain list of cards they own, import it, then answer from it:

```bash
python3 scripts/mtg.py collection import collection.csv      # adds; --replace starts over
python3 scripts/mtg.py collection                            # summary and where it is stored
python3 scripts/mtg.py collection have "Sol Ring" "Cyclonic Rift"
python3 scripts/mtg.py collection commanders                 # owned commanders, ranked by owned cards that fit
python3 scripts/mtg.py search --owned --identity '<=BG' --format commander --text "draw a card"
python3 scripts/mtg.py collection missing decklist.txt --prices   # what to buy and what it costs (online)
```

- **"What can I build?"** Run `collection commanders`, pick a few with the
  most owned cards, then build with `search --owned --identity ... --format ...`
  (the deckbuilding workflow below) and fill gaps from unowned cards only when
  needed. Say which cards they'd have to get.
- **"What am I missing for this deck?"** Write the list to a file and run
  `collection missing FILE` (add `--prices` when the network works). Basic
  lands count as owned.
- Import reports names it couldn't match (kept as unresolved, not guessed);
  mention them so the user can fix the spelling.
- The collection is stored outside the skill (`collection` shows the path). A
  new conversation may start without it: if a command says no collection was
  imported, ask the user to upload their export again.
- Details, column names, and the stored format: `references/collection.md`.

## Online lookups (optional, need network)

These commands call free public APIs for what the offline data lacks. Use the
offline commands first whenever they can answer; go online only for:

| Need | Command |
|------|---------|
| Cards by role or synergy (ramp, sac outlets, tutors, removal) | `scryfall 'otag:ramp id<=bg f:commander'` |
| Today's price, card image, buy links | `price "Sol Ring"` (`--set C21` for one printing) |
| Combos with a card | `combos --card "Thassa's Oracle" --identity ub` |
| Combos a deck has or is one card from | `combos --deck decklist.txt` |
| Cheaper card that does the same job | `budget "Smothering Tithe" --format commander --identity wb` |
| Make a deck cheaper | `budget --deck decklist.txt --over 5` |
| Cost of cards the user doesn't own | `collection missing decklist.txt --prices` |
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
- `budget` guesses the card's role (mana rock, removal, card draw, ...) from
  its Oracle text and searches Scryfall function tags for cheaper cards within
  the color identity, format, and mana value (+1). Pass `--tag TAG` when the
  guess is wrong or missing, `--max-price` for a hard budget, `--same-type` to
  keep the card type. Swaps the user owns are marked. Read each swap's text
  before recommending it: same tag doesn't always mean an equal replacement.
- Online commands end with a `Source:` line (site homepage plus the exact
  search or card page) and list each card's Scryfall page. When you use their
  results, link the homepage and the specific page in your answer.
- Keep it to a few calls per question. Responses are cached for a day and calls
  are spaced out, but each new query is a real request. Prefer one broad query
  with `--limit` over many narrow ones.
- Still read the Oracle text of anything you recommend with the offline `card`
  command; it is authoritative for legality as of the card data's date.
- Prices are Scryfall's daily market prices in USD/EUR/MTGO tix. Say they are
  approximate and from today.
- If a command exits with "online lookup failed", your commands have no network.
  Don't retry, except once with approval (see Running the script). Otherwise
  tell the user live data was unavailable and that they can turn on network
  access for your commands and allow `api.scryfall.com` and
  `backend.commanderspellbook.com` (and `api2.moxfield.com` or `archidekt.com`
  for deck links; or ask the user to paste the list), then answer from the
  offline data.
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
- The output ends with a `Source:` line (EDHREC homepage plus the exact
  commander page). Link both in your answer, e.g. "Source:
  [EDHREC](https://edhrec.com) ([Atraxa page](https://edhrec.com/commanders/...))".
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
- Every answer ends with a `Source:` line (17Lands homepage plus the exact
  ratings page for the same filters) and the 17Lands credit (CC BY 4.0). Link
  both pages and keep the credit when you quote the numbers, e.g. "Data:
  [17Lands](https://www.17lands.com), CC BY 4.0 ([FDN ratings](https://www.17lands.com/card_ratings?...))".
- Grades are this skill's, from GIH WR relative to the set (A+ is about 2
  standard deviations above average); cards with few games get `?`. Early in
  a set the data is thin, so say so. See `references/limited.md` for the
  metrics.
- On "online lookup failed", say 17Lands/EDHREC data was unavailable and
  that the user can allow network access to `www.17lands.com` /
  `json.edhrec.com`; then judge cards from their Oracle text.

## What the data does not have

- Prices and card images (use `price` online). Offline, give the Scryfall link
  `https://scryfall.com/card/<scryfall_id>` from `printings --json`.
- Synergy tags and combos (use `scryfall` and `combos` online).
- Tokens are not included yet.
- Printings and translations only for the languages the data was built with
  (`info` shows them; the default is English only). Other languages are separate
  downloads: `data update --language de` (holds English plus German).

For the table layout and SQL examples, read `references/schema.md`.
