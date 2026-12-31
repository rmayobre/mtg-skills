# Draft and sealed metrics (17Lands)

`limited` reads 17Lands' public card and color ratings. Every number except
the grade is 17Lands'. Read this when explaining the numbers or when a pick is close.

| Column | 17Lands field | Meaning |
|--------|---------------|---------|
| GIH WR | `ever_drawn_win_rate` | Win rate of games where the card was in hand (opening hand or drawn). The main measure of card quality. |
| OH WR | `opening_hand_win_rate` | Win rate when in the opening hand. High for cheap, early cards. |
| GD WR | `drawn_win_rate` | Win rate when drawn after the opening hand. |
| GP WR | `win_rate` | Win rate of decks that played the card at all. |
| IWD | `drawn_improvement_win_rate` | GIH WR minus the win rate when not drawn, in percentage points. How much drawing it helps. |
| ALSA | `avg_seen` | Average pick at which the card was last seen. High ALSA = it goes late (others pass it). |
| ATA | `avg_pick` | Average pick at which it was taken. Low ATA = drafters take it early. |

## Reading them

- Compare GIH WR within one set and format, not across sets: averages differ.
  The output prints the set average.
- Win rates come from 17Lands users, who win more than average, so even weak
  cards can look near 50%. Gaps between cards matter more than the absolute value.
- A card with fewer than 200 "in hand" games gets no grade (`?`): the sample is
  too small. Early in a set, say the data is thin.
- Color-specific ratings (`--colors WU`) show how a card does in that archetype;
  a gold card or build-around can be much better in its own pair.
- ALSA much higher than ATA, or a high GIH WR with a high ALSA, means the card
  is underrated by drafters and can be taken later.
- With 8 drafters and 14-card packs, a card seen at pick N comes back at pick
  N+8. `--pick N` flags cards whose ALSA says they often last that long.

## Grades

The skill grades each card by how many standard deviations its GIH WR is above
the set average (cards with enough games only):

| z | Grade | | z | Grade |
|---|-------|-|---|-------|
| ≥ 2.0 | A+ | | ≥ 0.0 | C+ |
| ≥ 1.67 | A | | ≥ -0.33 | C |
| ≥ 1.33 | A- | | ≥ -0.67 | C- |
| ≥ 1.0 | B+ | | ≥ -1.0 | D+ |
| ≥ 0.67 | B | | ≥ -1.33 | D |
| ≥ 0.33 | B- | | ≥ -1.67 | D- |
| | | | below | F |

These are close to, but not the same as, the grades on the 17Lands site.

## Sealed pool builder

`limited pool SET FILE` scores each of the 10 color pairs by the average GIH WR
of its best 23 non-land cards (colorless cards fit every pair; cards 17Lands
has no data for count one standard deviation below average). It prints the top
three pairs and a build for the best one: 23 spells and 17 basics split by the
colored mana symbols in the spells' costs. Splash candidates are off-color
cards graded B+ or better that need only one mana of the extra color.

It does not weigh removal, curve, or creature count. Check those before
presenting the deck: about 15-17 creatures, a curve centered on 2-3 mana, and
removal or tricks where the pool has them. Pool nonbasic lands and fixing are
listed for you to place by hand.
