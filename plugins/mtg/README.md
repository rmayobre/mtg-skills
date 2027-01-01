# Personal Tutor for Claude Code

Personal Tutor is a Magic: The Gathering plugin for Claude Code. Its `personal-tutor` skill looks up cards (Oracle
text, mana costs, types, format legality, rulings, printings, and sets) from an
offline database built from [MTGJSON](https://mtgjson.com), answers rules
questions from the included Comprehensive Rules, and checks decklists against a
format. When the session has network access it can also fetch Scryfall prices,
images, and function tags (`otag:ramp`), combos from Commander Spellbook,
Commander recommendations from EDHREC, and draft ratings from 17Lands.

Install:

```
/plugin marketplace add rmayobre/personal-tutor
/plugin install mtg@mtg-skills
```

Then ask something like *"Is Lightning Bolt legal in Pauper?"*. The skill needs
`python3` (standard library only). The plugin holds only the skill: the first
command downloads the card data (about 11 MB, from this repo's GitHub releases)
into `~/.cache/mtg-skill/`, and later commands check for newer data at most once
a day. Set `MTG_AUTO_UPDATE=0` to turn the check off, or run
`python3 scripts/mtg.py data update` from the skill to update by hand.

Source, releases, and the claude.ai skill zip: https://github.com/rmayobre/personal-tutor

License: GPL-3.0-only for the code (`skills/personal-tutor/LICENSE`).

Credits: card data comes from [MTGJSON](https://mtgjson.com) by Zach Halpern and
the MTGJSON team (MIT License; the notice is in `skills/personal-tutor/NOTICE.md`), prices,
images and tags from [Scryfall](https://scryfall.com), combos from
[Commander Spellbook](https://commanderspellbook.com), Commander statistics from
[EDHREC](https://edhrec.com), draft ratings from [17Lands](https://www.17lands.com),
and the Comprehensive Rules
from Wizards of the Coast. This is unofficial Fan Content permitted under the
Fan Content Policy. Not approved/endorsed by Wizards.
