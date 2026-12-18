# Third-party licenses

This repository's own code is under the BSD 3-Clause License ([LICENSE](LICENSE)).
The release downloads also contain or use material from the projects below. The
same notices ship inside every release download as `NOTICE.md` (in each skill,
bundle and plugin zip, and in each `mtg-dataset-<lang>.tar.xz`); the source copy
is [skills/mtg/NOTICE.md](skills/mtg/NOTICE.md).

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

## Commander Spellbook

- Service: https://commanderspellbook.com
- Used for: the optional online `combos` command. No Commander Spellbook data is
  redistributed in the releases; answers are fetched at run time and cached
  locally for a day.
