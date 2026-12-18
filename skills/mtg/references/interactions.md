# Rules interaction walkthroughs

Use this when the user asks how specific cards interact ("what happens if I
Bolt my opponent's creature in response to Giant Growth?", "does Blood Moon
turn off Urborg?", "how many counters with Hardened Scales and Doubling
Season?"). The goal is a step-by-step walkthrough that cites the
Comprehensive Rules by number, so the user can check every step.

Rule numbers in this file were checked against the rules effective
November 6, 2026. Wizards renumbers rules now and then, so always read the
rules from the CLI before citing them; if a number below no longer says what
this file claims, trust the CLI.

## Procedure

1. **Get the cards and the reading list.**

   ```bash
   python3 scripts/mtg.py interaction "Blood Moon" "Urborg, Tomb of Yawgmoth" --rulings
   ```

   It prints each card's Oracle text and rulings, the rules its wording
   touches ("Rules hooks"), notes on where the cards meet (same layer,
   competing replacement effects, simultaneous triggers), and a reading list
   grouped in walkthrough order. `--why` shows which card pulled in each rule.
   The list comes from pattern matching on the text: it is a lead, not a
   ruling, and it can miss things (unusual wording, effects that only exist
   in rulings). A card with no hooks still needs reading.

2. **Check the rulings first.** Official rulings often answer the exact
   question (Urborg's rulings cover Blood Moon-style effects; Humility's cover
   Opalescence). If a ruling answers it, lead with that and use the rules to
   explain why.

3. **Read the rules in full.** The reading list shows only first lines.

   ```bash
   python3 scripts/mtg.py cite 613.8 616.1 --follow 1   # rules + the rules they point to
   python3 scripts/mtg.py rules 613                     # a whole section
   python3 scripts/mtg.py rules dependency              # keyword search
   ```

4. **Pin down the game state** the user has in mind: who controls what, whose
   turn, what is on the stack, which permanent entered first (timestamps).
   If the answer depends on something unstated, say so and answer each case
   (e.g. "if Humility entered first ... ; if Opalescence entered first ...").

5. **Walk through it** in the order below, skipping steps that don't apply,
   and write it up as described under "Writing the answer".

## Walkthrough order

### 1. Casting, activating, priority and the stack

- Casting a spell: 601.2 (steps 601.2a–i); total cost, cost increases and
  reductions: 601.2f; alternative costs: 118.9.
- Activated abilities: 602.1–602.2. Mana abilities don't use the stack:
  605.1a, 405.6. Special actions (playing a land, turning a face-down
  creature face up): 116.1.
- After a player casts or activates something, that player gets priority
  again (117.3c). A spell or ability resolves only when all players pass in
  succession (117.4), and the top of the stack resolves first (405.5).
- Before any player gets priority, state-based actions are checked, then
  triggered abilities go on the stack (117.5, 704.3, 603.3).
- Instants can be cast any time you have priority; other spells only in your
  main phase with an empty stack (117.1a, 304.1, 307.1).

### 2. Triggered abilities

- An ability triggers when its event happens (603.2) but waits to go on the
  stack until a player would next receive priority (603.3). Its controller is
  the player who controlled the source when it triggered (603.3a).
- Several triggers at once: the active player puts all of theirs on the stack
  in any order, then each other player in turn order (APNAP, 603.3b, 101.4).
  The last one put on the stack resolves first.
- "When/Whenever/At ..., if ..." (intervening if) checks the condition when it
  triggers and again on resolution (603.4).
- Enters triggers: 603.6a. "Dies" means put into a graveyard from the
  battlefield (700.4). Leaves-the-battlefield triggers "look back in time"
  and see the game as it was just before the event (603.10a), so creatures
  that die together see each other die.
- A replaced or prevented event never happened, so it triggers nothing
  (603.2g, 614.6). Abilities that trigger an additional time: 603.2d.
  Delayed triggers ("at the beginning of the next end step"): 603.7.
- "You may" triggers go on the stack anyway; the choice is made on
  resolution (603.5).

### 3. Resolving: targets, choices and information

- On resolution a spell or ability rechecks its targets. If every target is
  now illegal it doesn't resolve; otherwise it does as much as it can to the
  legal ones (608.2b).
- Information like "for each creature" is read once, as the effect is applied
  (608.2h). Impossible instructions do as much as possible (609.3).
- "Can't" beats "can" (101.2). Card text beats the rules where they conflict
  (101.1).
- A copy of a spell isn't cast (707.10); copies take copiable values (707.2).
- Each player choosing at once: APNAP order (101.4).

### 4. Replacement and prevention effects

- "Instead" (614.1a), "skip" (614.1b, 614.10), "enters with / as ... enters /
  enters tapped" (614.1c–d) are replacement effects. "Prevent" is a
  prevention effect (615.1a).
- They modify the event as it happens; the original event never happens
  (614.6). Each applies to an event at most once (614.5).
- Several apply to one event: the affected object's controller (or its owner,
  or the affected player) chooses one, applies it, then checks again which
  still apply (616.1, 616.1e–f). Some must be chosen first: self-replacement
  effects (616.1a, 614.15), then control-changing and copy effects on entering
  (616.1b–c), then entering back face up (616.1d).
- Effects that change how a permanent enters look at the permanent as it
  would exist on the battlefield (614.12).

### 5. Continuous effects and layers (613)

Apply effects to each object in this order (613.1):

| Layer | What applies | Rule |
|-------|--------------|------|
| 1a / 1b | copy effects / face-down | 613.2a–b |
| 2 | control-changing | 613.1b |
| 3 | text-changing | 613.1c |
| 4 | type, subtype, supertype | 613.1d |
| 5 | color | 613.1e |
| 6 | add or remove abilities | 613.1f |
| 7a | P/T from characteristic-defining abilities | 613.4a |
| 7b | effects that set base P/T | 613.4b |
| 7c | P/T modifications and +1/+1, -1/-1 counters | 613.4c |
| 7d | switching P/T | 613.4d |

- Inside a layer: characteristic-defining abilities first (613.3, 604.3), then
  timestamp order (613.7). A static ability's effect has its object's
  timestamp (613.7a); a resolved spell's effect gets one when created
  (613.7b); an object gets a new one when it enters a zone (613.7d), and an
  Aura or Equipment when it becomes attached (613.7e).
- Dependency overrides timestamps (613.8): effect A depends on B if they are
  in the same layer or sublayer and applying B would change whether A
  exists, what it applies to, or what it does (613.8a). Dependent effects
  wait until what they depend on has applied (613.8b). Dependency loops fall
  back to timestamps.
- An effect that starts applying in one layer keeps applying in later layers
  to the same objects, even if its ability was removed along the way (613.6).
- A resolved spell's effect locks in which objects it affects (611.2c); a
  static ability's effect is never locked in (611.3a). Durations: 611.2a–b;
  "until end of turn" effects end in the cleanup step together with damage
  removal (514.2).
- Setting a land's basic land type removes its other land types and the
  abilities from its rules text, and gives it the basic type's mana ability
  (305.7).

### 6. State-based actions (704)

Checked every time a player would get priority, all at once (704.3).
Common ones: 0 or less life (704.5a), drew from an empty library (704.5b),
ten poison counters (704.5c), tokens off the battlefield cease to exist
(704.5d), toughness 0 or less (704.5f), lethal damage (704.5g), damage from
deathtouch (704.5h), planeswalker with 0 loyalty (704.5i), legend rule
(704.5j), +1/+1 and -1/-1 counters cancel (704.5q). Indestructible
permanents ignore 704.5g and 704.5h but not 704.5f (702.12b).

### 7. Combat

Steps: 506.1. Attackers 508.1, blockers 509.1, damage 510.1–510.2 (all combat
damage is dealt at once and doesn't use the stack). First strike or double
strike adds a first damage step (510.4). Trample: 702.19b; with deathtouch,
1 damage counts as lethal (702.2c). A permanent that changes controller
leaves combat (506.4).

### 8. Keywords, keyword actions and card types

Keyword abilities are in 702, keyword actions (sacrifice, exile, create,
proliferate, ...) in 701. Card types are in 3xx (Auras 303.4, Equipment 301.5,
Vehicles 301.7, planeswalkers 306), special layouts in 709–722 (split,
double-faced, adventure, ...). A card that changes zones becomes a new object
(400.7).

## Writing the answer

- Lead with the outcome in one or two sentences.
- Then number the steps of what happens, in game order, each with the rule it
  rests on: "3. Blood Moon's effect applies first, because Urborg's effect
  depends on it (613.8a): Blood Moon removes Urborg's ability (305.7)."
- For layers, a small table of the object's characteristics after each layer
  helps.
- If it depends on timestamps, turn order or choices, give each case.
- Quote Oracle text from the CLI, not from memory. Mention the rules date
  (`rules` prints it) when the user's game may have used older rules.
- Rules questions about tournament procedure (penalties, judges) are in the
  Magic Tournament Rules, which aren't included; say so.

## Worked examples

These are summaries; rerun the commands to quote current text.

**Blood Moon + Urborg, Tomb of Yawgmoth.** Both are layer 4 effects
(613.1d). Blood Moon makes Urborg a Mountain, which removes Urborg's ability
(305.7), so Urborg's effect depends on Blood Moon's (613.8a) and applies
after it, by which time it no longer exists. No land becomes a Swamp, in
either timestamp order. Urborg's ruling about Magus of the Moon says the
same.

**Humility + Opalescence.** Opalescence makes Humility a 4/4 creature in
layer 4. In layer 6 Humility removes all creature abilities, its own
included, but its effect keeps applying in layer 7b because it started
earlier (613.6). In 7b both effects set base P/T, with no dependency
(neither changes whether the other applies in 7b), so timestamps decide
(613.7): if Humility entered first, Opalescence applies last and Humility is
a 4/4; if Opalescence entered first, Humility is 1/1. Other creatures are 1/1
with no abilities. The rulings on both cards agree.

**Hardened Scales + Doubling Season**, one +1/+1 counter on your creature.
Both replace the same event, so the creature's controller picks the order
(616.1, 616.1e–f; Hardened Scales' rulings say the same): Scales then Season
gives (1+1)×2 = 4 counters; Season then Scales gives 1×2+1 = 3.

**Leyline of the Void + an opponent's Wurmcoil Engine** that would die.
Leyline replaces "put into a graveyard" with exile (614.1a), so Wurmcoil
never dies (614.6) and its "When this creature dies" ability doesn't trigger
(603.2g). Leyline's rulings say the same.

**Lightning Bolt in response to Giant Growth.** Giant Growth targets a 2/2
and goes on the stack; the opponent responds with Lightning Bolt on the same
creature. Bolt is on top, so it resolves first (405.5): 3 damage, and the
2/2 dies to state-based actions before anyone gets priority (704.5g, 117.5).
Giant Growth then has no legal target and doesn't resolve (608.2b). If
instead Bolt was cast first and Giant Growth in response, Giant Growth
resolves first, the creature is 5/5 until end of turn (613.4c), Bolt's 3
damage isn't lethal, and the damage and the +3/+3 both go away in the cleanup
step (514.2).
