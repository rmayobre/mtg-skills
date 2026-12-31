# Credits and notices

Personal Tutor (the `mtg` skill) would not exist without the people behind these projects. Thank you.

## This skill's code

Copyright (C) 2026 Ryan Bishop Mayobre. The skill's code is free software under the
GNU General Public License, version 3 only, with no warranty. The full text is in the
skill's `LICENSE` file and at https://www.gnu.org/licenses/gpl-3.0.html. Source:
https://github.com/rmayobre/personal-tutor. The card data and rules below are not
covered by it; they keep their owners' terms.

## MTGJSON (card data)

All card data (Oracle text, types, legalities, rulings, printings, sets) comes
from [MTGJSON](https://mtgjson.com) ([GitHub](https://github.com/mtgjson/mtgjson)),
built and maintained by Zach Halpern and the MTGJSON team and contributors.
MTGJSON publishes its data under the MIT License:

> Copyright © 2018 – Present, Zach Halpern
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

If MTGJSON is useful to you too, consider supporting the project through the
links on [mtgjson.com](https://mtgjson.com).

## Scryfall (online prices, images, tags)

The optional `scryfall` and `price` commands use the free
[Scryfall API](https://scryfall.com/docs/api). Prices, images and function tags
(`otag:`) come from Scryfall and its community taggers. Answers are cached and
requests spaced out, as Scryfall asks.

## Commander Spellbook (online combos)

The optional `combos` command uses [Commander Spellbook](https://commanderspellbook.com),
a community-maintained database of Commander combos.

## EDHREC (online Commander recommendations)

The optional `edhrec` command reads the public JSON pages behind
[EDHREC](https://edhrec.com), which counts cards in public Commander decklists.
Inclusion and synergy numbers are EDHREC's. EDHREC offers no official API, so
the command fetches one page per question, caches it for a day, spaces requests
out, and links back to the EDHREC page. This project is not affiliated with
EDHREC; please support them at edhrec.com.

## 17Lands (online draft and sealed ratings)

The optional `limited` command uses card and color ratings from
[17Lands](https://www.17lands.com), built from game data that MTG Arena players
share through the 17Lands tracker. 17Lands publishes its public data under the
[Creative Commons Attribution 4.0 International license (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/)
([public datasets](https://www.17lands.com/public_datasets)).

- Attribution: card and color ratings by 17Lands (https://www.17lands.com), CC BY 4.0.
- Changes: the skill selects and rounds 17Lands' win rates, ALSA and ATA, and
  computes its own letter grades, pick rankings and sealed builds from them.
  Those derived results are the skill's, not 17Lands'.
- No warranty: 17Lands provides the data as is (see the license).

Every `limited` answer prints this credit. Requests are cached for a day and
spaced out. This project is not affiliated with or endorsed by 17Lands; please
support them at 17lands.com.

## Forge (full game simulation)

The optional `simulate` command plays games with [Forge](https://github.com/Card-Forge/forge),
an open-source Magic rules engine by the Forge team and contributors, licensed under the
[GNU General Public License v3.0](https://github.com/Card-Forge/forge/blob/master/LICENSE).
Forge is not part of this skill. `forge setup` downloads the Forge project's own
release to the user's computer, leaves out the adventure mode and music, and runs
it unmodified as a separate program. This project is not affiliated with Forge.

## Wizards of the Coast (Comprehensive Rules)

The Comprehensive Rules are published by Wizards of the Coast at
[magic.wizards.com/en/rules](https://magic.wizards.com/en/rules).

Magic: The Gathering, its card names, card text, mana symbols and rules are
© Wizards of the Coast LLC. This skill is unofficial Fan Content permitted under
the [Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy).
Not approved/endorsed by Wizards. Portions of the materials used are property
of Wizards of the Coast. ©Wizards of the Coast LLC.
