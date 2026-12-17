# Decklists and deck math

Details behind the `deck`, `export`, `mana` and `odds` commands. SKILL.md has
the commands; read this when the user asks how a number was worked out or a
list did not import as expected.

## Formats read

Detected from the text, so any of these can be passed as a file or on stdin:

| Format | Looks like | Sections |
|---|---|---|
| Arena | `4 Lightning Bolt (STA) 42` | `Commander`, `Companion`, `Deck`, `Sideboard` headers; `About` / `Name ...` gives the deck name |
| MTGO .txt | `4 Lightning Bolt` | a blank line starts the sideboard (not in Commander formats); `SB: 2 Duress` lines |
| MTGO .dek | XML `<Cards Quantity="4" Sideboard="false" Name="..."/>` | `Sideboard` attribute |
| Moxfield | `1 Sol Ring (C21) 263 *F*` (`*E*` etched) | `SIDEBOARD:` header |
| Archidekt | `1x Sol Ring (c21) 263 [Ramp] ^Have,#37d67a^` | categories `Commander`, `Sideboard`, `Maybeboard` (or `{noDeck}`); other categories are kept as tags |
| CSV | header with `Count`/`Quantity` and `Name` (+ `Edition`, `Collector Number`, `Foil`, `Board`) | `Board`/`Section` column |
| JSON | `export --to json` output | as written |

Lines starting with `//` or `#` are comments, except `// Sideboard` style
section names. Names may be partial or misspelled; they are matched like the
`card` command does. A pasted list without headers in a Commander format:
pass `--format commander --commander NAME`.

## Links

`deck`, `mana` and `export` accept `https://moxfield.com/decks/<id>` and
`https://archidekt.com/decks/<id>` for public decks. They call
`api2.moxfield.com` and `archidekt.com` (cached for a day). The deck's own
format is used when `--format` is not given. Moxfield sometimes refuses
automated requests; then ask the user to use Moxfield's Export > Copy as text
and paste it. Private decks return "no public deck".

## Exports

- `arena`: Arena headers. Double-faced, adventure and flip cards use the front
  face name. Arena may lack paper set codes; use `--no-printings` if the
  import complains about a printing.
- `mtgo`: main deck, blank line, sideboard. Commanders and companions go in
  the sideboard, which is how MTGO marks them.
- `moxfield`: commanders first, then the deck, `SIDEBOARD:`, `MAYBEBOARD:`.
  Tell the user to choose the commander in Moxfield's import dialog.
- `archidekt`: `1x Name (set) number [Category]` with `Commander{top}`,
  `Sideboard` and `Maybeboard{noDeck}{noPrice}`.
- `text`: every section with headers. `json`: the full structure.

## Land count

`mana` uses the regression from Frank Karsten, "How Many Lands Do You Need in
Your Deck? An Updated Analysis" (TCGplayer, 2022):

- 60 cards: 19.59 + 1.90 x average MV - 0.28 x cheap draw/ramp + 0.27 x companion
- 99-card Commander: 31.42 + 3.13 x average MV - 0.28 x cheap draw/ramp
- Other sizes scale the 60-card formula (Karsten calls this a rough guide; Limited decks often play a land more for colors).

Average MV is over nonland cards (X = 0; the commander is excluded).
"Cheap draw/ramp" is mana value 2 or less with text that draws cards, adds
mana, fetches a land or makes a Treasure. Spell/land MDFCs count as 0.38 land
(0.74 for mythics, which usually have untapped land faces).

## Colored sources

For each color, every spell with pips of that color is checked: how many
sources are needed to cast it on the turn equal to its mana value. The hardest
one is reported. The answer is exact (hypergeometric), not simulated:

> the fewest sources S such that, in games where you have at least T lands
> among your first 7 + T - 1 cards (on the play), at least P of those lands
> make the color, with probability 90% for T = 1, plus one point per turn.

This is the question Karsten's 2022 tables answer ("How Many Sources Do You
Need to Consistently Cast Your Spells? A 2022 Update"). For 60-card decks with
24 lands it gives his numbers (1C 13, CC 21, 1CC 18, CCC 23, 3C 10).
Mulligans are not modeled, so one-drops come out about one source higher, and
Commander decks (where the first player also draws on turn 1 but the free
mulligan is ignored) come out a few sources higher than his table.

Sources are lands only: basic land types, "Add {X}" text, "any color",
fetches of named basic types, and "basic land" fetches (all colors). Mana
rocks and creatures are not counted, as in Karsten's tables; mention them
when the deck relies on them. Hybrid and Phyrexian pips are ignored.

## Draw odds

`odds` is the hypergeometric chance of at least N successes among the cards
seen: 7 in the opening hand, plus one per turn (minus the first draw on the
play, unless `--multiplayer`). Turn rows are "by your draw step that turn".
For "any of several cards", add their copies (`--card A --card B`).
