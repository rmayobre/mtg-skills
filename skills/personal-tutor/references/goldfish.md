# Goldfishing (solo simulation)

Details behind the `goldfish` command: how the simulated player decides, what
is and isn't modeled, and how to correct a card. SKILL.md has the commands.

## Which tool answers what

| Question | Use |
|---|---|
| Chance to have X by turn N, land count, color sources | `odds`, `mana` (exact, instant) |
| How often do I stumble, when does my commander land, which cards rot in hand, is version B smoother | `goldfish` |
| Who wins against a real deck, does my removal matter | not `goldfish`: nobody is on the other side |

## The simulated player

1. **Mulligans** (London): keeps a seven with 2-5 lands (`--keep`). Decks with
   a commander keep 3-5, or two lands plus a mana source costing 2 or less.
   In multiplayer and Brawl the first mulligan is free (rule 103.5c). It never
   goes below four cards. Spell // land cards count as lands when short.
2. **Draws** on turn 1 only on the draw (`--draw`) or in multiplayer (103.8c).
   Commander formats are multiplayer unless `--two-player`.
3. **Land**: plays the land that lets it spend the most mana now; if equal, a
   tapped land, then the colors the hand and deck want most.
4. **Spells**: free mana (Sol Ring), then the commander, then ramp while it
   has fewer than six mana, then the most expensive castable card. X spells
   go last with all the mana left. Rituals only when they enable a card.
   Treasure and other one-shot mana is spent only when needed.
5. **Attacks** with every creature that can, except those that tap for mana.
   Discards down to seven at end of turn.

## What is simulated

Read from Oracle text:

- Mana: basic land types, `{T}: Add` abilities, Signets, any-color sources,
  Lotus Petal style one-shots, land auras, Treasure, rituals.
- Lands: tapped, shock, fast, slow, check, reveal, battle and bond lands,
  fetch lands, bounce lands, Pathways, spell // land cards.
- Spells, "when this enters" and "at the beginning of your upkeep/end step"
  effects with fixed numbers: draw, discard, land ramp, land to hand, extra
  land plays, Treasure, burn to the face, creature tokens.
- A tutor that puts a card into your hand counts as drawing one card.
- Creature power, haste, double strike, defender. Commander damage in Commander.

Not simulated, and listed in the report so you can judge it:

- Removal, counterspells and other instants/sorceries with no solo effect stay
  in hand ("Held, never cast"). So hand sizes run high in decks full of them.
- Cast, attack, landfall, death and opponent-dependent triggers; activated
  abilities other than mana; planeswalker abilities; equipment and anthems;
  cycling, flashback, kicker; Saga chapters after the first.
- Effects with a condition ("if", "unless") or a variable amount ("for each").
- Alternative and reduced costs (evoke, affinity, delve, suspend, free spells).
- Phyrexian mana is always paid with life. Restrictions such as "spend this
  mana only on creature spells" are ignored, which is a little optimistic.
- Adventure, split and Room cards use the front (left) half only.

So the mana, land and commander numbers are the reliable part. The clock is
rough: combo, landfall, counters and anthem decks are really faster than it
says, and any deck is slower once an opponent blocks and removes things.

## Correcting a card with --treat

`--treat "NAME=SPEC"` (repeatable). SPEC is a comma list; parts you don't
mention keep their reading.

| Setting | Meaning |
|---|---|
| `cost:N` | Total mana normally paid (evoke, affinity, suspend). Keeps the first N colored pips |
| `mana:GG`, `once:AAA` | Mana each turn / one time. `WUBRGC`, `A` = any color |
| `draw:N`, `treasure:N`, `ramp:N`, `damage:N`, `tokens:N` | When cast (`tokens` is their total power) |
| `drawturn:N`, `treasureturn:N`, `damageturn:N`, `tokensturn:N` | At the start of each later turn |
| `power:N`, `haste`, `landdrop:N` | Attack power, attacks at once, extra land plays each turn |
| `hold`, `blank` | Never cast it / cast it with no effects |

Examples:

```bash
--treat "Rhystic Study=drawturn:1"        # a typical table feeds it a card a turn
--treat "Mulldrifter=cost:3,power:0"      # always evoked
--treat "Smothering Tithe=treasureturn:2"
--treat "Skullclamp=drawturn:1"
```

These are guesses about play, not facts from the card. Read the Oracle text,
pick a modest number, and tell the user what you assumed. Correct the same
cards when comparing two lists.

## Reading the numbers

- With 5000 games a percentage is within about 1.4 points; `--games 20000`
  halves that. `--compare` marks differences that are "within noise".
- Several rows are compared at once, so one small "clear" difference among
  many can still be luck. Trust a pattern across turns, or try another `--seed`.
- **Land screw**: two or fewer lands on turn 4. **Color screw**: on turns 2-5
  the mana was enough for a card in hand but the colors weren't. **Flood**: more
  than half the cards drawn by turn 6 were lands. **Out of plays**: by turn 6
  the hand has no spells and mana goes unused; normal for burn, a sign a slower
  deck needs card draw.
- `--card NAME` separates "drawn" from "castable" from "cast". A big gap
  between drawn and castable is a mana problem, between castable and cast a
  sign that better plays crowd it out.
