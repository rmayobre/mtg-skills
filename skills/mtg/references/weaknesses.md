# Weakness report

`weaknesses` runs `goldfish` (solo games) and `simulate` (full games with
Forge) on one deck and compares the results. See `goldfish.md` and
`simulate.md` for how each plays and what it can't do.

## Options

| Option | Meaning |
|---|---|
| `--vs DECK` | An opponent's list or link; repeat for more. Each is a separate matchup. |
| `--precons N` | Add N preconstructed decks from the Forge folder. Default 3 when there is no `--vs`. |
| `--table` | Commander: everyone at one table (up to 5 opponents). Closer to a real pod, but in tests 90 seconds gave 2 four-player games against 20 one-on-one games in 60 seconds. One-on-one games understate board wipes and overstate single-target removal. |
| `--games N` | Full games in total, split over the opponents (default 40). |
| `--max-minutes N` | Time limit for the full games (default 8). With more matchups than processes, each gets a share of it. |
| `--goldfish-only` | Skip the full games. |
| `--treat` | Correct a card in the solo games, as in `goldfish`. |
| `--seed`, `--logs`, `--jobs`, `--game-timeout`, `--allow-missing`, `--commander`, `--format` | As in `simulate`. |

Several games run at once automatically. On a 4-core machine two processes
were faster than four, because each one first loads every card; raise `--jobs` only with
more cores and long runs. `--json` also has win rates for every card.

## Findings

- **weakness**: a solo problem rate in the worst tenth of published decks, a
  matchup whose whole 95% range is below an even share, or an early sign that
  separates losses from wins by more than luck explains.
- **possible**: the worst quarter, a low win rate that could still be luck, or
  a difference between losses and wins of 20 points or more that isn't proven.

Solo rates are compared with 179 Commander precons or 203 60-card decks run
through the same simulation. Other deck sizes, such as 40-card limited decks, have
no benchmark. A burn deck running out of plays, or a deck with a
seven-mana commander casting it late, may be fine: judge against the deck's plan.

## Won against lost games

- Turns are the deck's own turns. Games too short to show a sign are left out
  of its row, so totals differ between rows. It needs 5 wins and 5 losses.
- `clear` means a Fisher exact test, corrected for checking several signs at once,
  finds less than a 5% chance of a gap this big by luck. With 40 games only big gaps qualify;
  use `--games 100` or more for smaller ones.
- "Cast nothing in 2+ of its last 3 turns" describes how a game ended. A deck
  that is losing often can't act, so don't call it the cause.
- "Well behind on life" means at least a quarter of the starting life below the
  healthiest opponent. It points to missing early blockers or removal.

## Cards

- **Drawn but rarely cast**: compares casts with the copies a deck draws on
  average from its hand and draw steps. Causes: too expensive, wrong colors, situational,
  or the AI doesn't know how to use it. Read the card before cutting it.
- **Clearly wins more or less often when it casts**: only listed when it passes the same
  test over all cards. Expensive cards are cast in long games, so this isn't proof
  that the card is good or bad.
- **Most damage taken in losses**: what the deck failed to answer.
- **Longest in hand**: from the solo games; first candidates to cut.

## From finding to swap

| Finding | Usual fixes |
|---|---|
| Short on lands, mulligans a lot | More lands or cheap ramp; check with `mana` |
| Short on colors | Dual lands, fewer off-color double pips; `mana` names the color |
| Draws too many lands, runs out of plays | Card draw, lands with abilities, fewer lands |
| Commander late | Cheaper ramp |
| Loses when it starts slowly or falls behind | Cheaper spells, early blockers, cheap removal |
| Loses to one deck | Answers to the cards that did the damage |

A swap of one or two cards rarely changes the win rate by more than 40 games can
show. Check mana fixes with `goldfish --compare`, which can measure small changes.
