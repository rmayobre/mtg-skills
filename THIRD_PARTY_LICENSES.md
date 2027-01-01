# Third-party licenses

This repository's own code is under the GNU GPL, version 3 only ([LICENSE](LICENSE)).
The release downloads also contain or use material from the projects below. The
same notices ship inside every release download as `NOTICE.md` (in each skill,
bundle and plugin zip, and in each `mtg-dataset-<lang>.tar.xz`); the source copy
is [skills/personal-tutor/NOTICE.md](skills/personal-tutor/NOTICE.md).

## MTGJSON

- Project: https://mtgjson.com ([GitHub](https://github.com/mtgjson/mtgjson))
- Used for: all card data in the release datasets (built by `build/build_db.py`
  from MTGJSON `AllPrintings`).
- License: MIT License

```
MIT License

Copyright © 2018 – Present, Zach Halpern

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Forge (not included in any download)

- Project: https://github.com/Card-Forge/forge
- Used for: the optional `simulate` command, which runs Forge as a separate program.
- License: GNU General Public License v3.0
  ([text](https://github.com/Card-Forge/forge/blob/master/LICENSE)). No Forge code or data is in
  this repository or its releases; `forge setup` downloads Forge's own release to the user's computer.

## Wizards of the Coast: Comprehensive Rules and card text

- Source: https://magic.wizards.com/en/rules
- Used for: `rules.txt` in the release datasets; card names and text inside the
  MTGJSON data.
- Terms: [Wizards of the Coast Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy).
  Magic: The Gathering, its card names, text, mana symbols and rules are
  © Wizards of the Coast LLC. This project is unofficial Fan Content permitted
  under the Fan Content Policy. Not approved/endorsed by Wizards. Portions of the
  materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC.

## Scryfall

- Service: https://scryfall.com ([API docs](https://scryfall.com/docs/api))
- Used for: the optional online `scryfall` and `price` commands. No Scryfall data
  is redistributed in the releases; answers are fetched at run time and cached
  locally for a day.

## 17Lands

- Service: https://www.17lands.com ([public datasets](https://www.17lands.com/public_datasets))
- Used for: the optional online `limited` command (card ratings, color ratings).
  Answers are fetched at run time from 17Lands' rating endpoints and cached
  locally for a day; no 17Lands data is redistributed in the releases.
- License: 17Lands' public data is under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Attribution:
  "Card and color ratings by 17Lands (https://www.17lands.com), CC BY 4.0."
  The skill's letter grades, pick rankings and sealed builds are derived from
  that data (changes are described in `NOTICE.md`). Not affiliated with or
  endorsed by 17Lands.

## EDHREC

- Service: https://edhrec.com
- Used for: the optional online `edhrec` command. EDHREC's public JSON pages are
  fetched at run time (one page per question), cached locally for a day, and
  linked back to; no EDHREC data is redistributed in the releases. EDHREC
  publishes no data license or API terms; its Terms of Service apply.
  Not affiliated with EDHREC.

## Commander Spellbook

- Service: https://commanderspellbook.com
- Used for: the optional online `combos` command. No Commander Spellbook data is
  redistributed in the releases; answers are fetched at run time and cached
  locally for a day.
