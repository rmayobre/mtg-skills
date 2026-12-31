# Full game simulation with Forge

`simulate` writes the decks in [Forge](https://github.com/Card-Forge/forge)'s
format, runs Forge's command-line simulator (no window opens), and adds up the results. Forge
enforces the rules and plays every seat with its own AI. You don't make any of
the plays.

## Setup

- Java 17 or newer: `JAVA_HOME`, else `java` on the PATH.
- Forge: `forge setup` downloads a tested version, checks its sha256, and keeps
  it in the skill's cache (about 220 MB; 1 GB free while installing). Needs `github.com` and
  `release-assets.githubusercontent.com`, or `sourceforge.net` as a fallback.
  `forge setup --latest` gets the newest release instead (also needs
  `api.github.com`); use it when a just-released card is missing.
  `forge remove` deletes what setup installed.
- A Forge the user already has works too: set `FORGE_HOME` to the folder with
  `forge-gui-desktop-...-jar-with-dependencies.jar` in it.
- Runs use a temporary profile, so the user's own Forge decks and settings are
  not touched, and Forge's crash reporter is off. Playing needs no network.
- Each game process uses 1 to 2 GB of memory. Use `--jobs 1` on a small machine.

## Options

| Option | Meaning |
|--------|---------|
| `--games N` | Games to play (default 10). |
| `--format` | `commander` (automatic when a deck has a commander) or any 60- or 40-card format. It sets the rules, not legality: check that with `deck`. |
| `--commander NAME` | For lists that don't mark one. Repeat once per deck, in deck order; `''` skips a deck. |
| `--max-minutes N` | Stop then and report the finished games (default 8). |
| `--game-timeout S` | Give up on one game after S seconds (default 120, Commander 300). Such games are listed but not counted. |
| `--logs DIR` | One play-by-play text file per game. |
| `--ai PROFILE` | How all AIs play: `Default`, `Cautious`, `Reckless`, ... |
| `--monte-carlo` | An AI that tries its plays out first; games take longer. |
| `--seed N`, `--jobs N` | The same seed, jobs and decks repeat a run (unless games time out); `--jobs` sets how many run at once. |
| `--allow-missing` | Leave out cards Forge doesn't have. Without it the run stops and names them. |

Brawl, Oathbreaker and Duel Commander are not supported.

## Reading the results

- `95% range` is where the true win rate probably lies. If two decks' ranges
  overlap a lot, the run hasn't shown that either is better. Rough widths for an
  even matchup: 10 games, 24-76%; 50 games, 37-63%; 200 games, 43-57%.
- With N players, an average deck wins 1 in N, so 25% is par in a
  four-player game.
- `wins on its turn` counts the winner's own turns, not everyone's.
- `going first` splits out the play/draw advantage. Within a run, the loser of
  a game usually starts the next one, so the split is not a coin flip.
- `lost by` shows how: life total, commander damage ("damage from generals"),
  an empty library, and so on.
- The AI attacks and blocks reasonably but plays combo, control and
  politics badly. A combo deck that loses here may be fine in real hands. No sideboarding
  happens between games.

To find out why a deck loses, use `weaknesses` (`references/weaknesses.md`)
instead: it plays the games and compares the won ones with the lost ones.

## Comparing two versions of a deck

1. Run each version against the same opponent decks with the same number of
   games: `simulate v1.txt foe.txt --games 50`, then `simulate v2.txt foe.txt --games 50`.
2. Compare the ranges. A swap of one or two cards usually changes the win rate
   by less than 50 games can show; say so rather than calling noise a gain.
3. To explain a result, use `--logs`, read one or two losing games, and quote
   the turns that decided them.
