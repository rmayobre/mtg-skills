# mtg plugin for Claude Code

Magic: The Gathering for Claude Code. The `mtg` skill looks up cards (Oracle
text, mana costs, types, format legality, rulings, printings, and sets) from an
offline database built from [MTGJSON](https://mtgjson.com), answers rules
questions from the bundled Comprehensive Rules, and checks decklists against a
format. When the session has network access it can also fetch Scryfall prices,
images, and function tags (`otag:ramp`), and combos from Commander Spellbook.

Install:

```
/plugin marketplace add rmayobre/mtg-skills
/plugin install mtg@mtg-skills
```

Then ask something like *"Is Lightning Bolt legal in Pauper?"*. The skill needs
`python3` (standard library only). The first command unpacks the card database
to a temp folder, which takes a few seconds.

Source, releases, and the claude.ai skill zip: https://github.com/rmayobre/mtg-skills

Card data comes from MTGJSON and the rules from Wizards of the Coast. This is
unofficial Fan Content, not approved or endorsed by Wizards of the Coast.
