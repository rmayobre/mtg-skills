# Collection tracking and budget swaps

## Where the collection is stored

`collection import` writes one JSON file outside the skill folder:
`$MTG_COLLECTION` if set, else `~/.mtg-skill/collection.json`. `collection`
(no action) prints the path. On claude.ai each conversation's sandbox is new,
so the file may be gone in a later chat: ask the user to upload the export
again. In a sandboxed agent such as Codex, saving there needs the user's
approval (or `MTG_COLLECTION` set to a writable file). Never copy the collection into the skill folder.

Imports **add** to what is stored (importing the same file twice doubles the
counts). Use `--replace` when the user uploads a fresh full export.

## Accepted input

CSV columns are matched by header name, case and spacing ignored. Only a name
column is required.

| Field | Headers recognized |
|---|---|
| name | Name, Card Name, Card |
| quantity | Quantity, Count, Qty, Amount (default 1) |
| set | Set code, Edition Code, Set, Edition, Set name |
| collector number | Collector number, Card Number, Number |
| foil | Foil, Finish, Printing (`foil`, `etched`, `yes`, `true`, `1` = foil) |

Comma, semicolon, and tab separators all work. Title lines above the header
(some Deckbox/TCGplayer exports) are skipped.

Plain lists work too: `4 Lightning Bolt`, `4x Lightning Bolt`,
`1 Sol Ring (C21) 263`, `Sol Ring`; `*F*` marks a foil; section headers
(`Deck`, `Sideboard`, ...) and `//` comments are ignored.

Names must match the card data exactly (case-insensitive), or be a face name
(`Ice` -> `Fire // Ice`), a translated name in the data's languages, or a split
name with other spacing (`Fire/Ice`). Anything else is kept under `unresolved`
and reported, never guessed.

## Commands

| Command | Does |
|---|---|
| `collection import FILE [--replace]` | Add a CSV export or list (`-` reads stdin). |
| `collection [status]` | Totals, sources, unresolved names, file path. |
| `collection list [TEXT] [--limit N]` | Owned cards, optionally filtered by name. |
| `collection have NAME ...` | Copies owned (foil count and sets). |
| `collection missing DECK [--prices] [--commander NAME]` | Cards the deck needs beyond what is owned; with `--prices`, each card's and the total USD cost (one Scryfall request per 75 cards). |
| `collection commanders [--format F] [--limit N]` | Owned cards that can be commanders, ranked by how many owned cards legal in the format fit their color identity (nonland and land counts). |
| `collection export` | The whole collection as a plain list (`qty name`), e.g. to paste into a deckbuilding site. |
| `collection clear` | Delete the stored collection (only when the user asks). |
| `search --owned ...` | Any `search` limited to owned cards. |

With SQL, there is no persistent owned table; use `search --owned` or
`collection list --json` instead.

## Budget swaps (`budget`, online)

1. The card's roles are guessed from its Oracle text (offline data):
   `mana-rock`, `mana-dork`, `ramp`, `board-wipe`, `counterspell`, `removal`,
   `tutor`, `recursion`, `card-draw`, `sacrifice-outlet`, `token-generator`,
   `lifegain`. The first (most specific) one is searched; the rest are listed.
2. One Scryfall search: `otag:<role> -!"<card>" id<=<identity> f:<format>
   usd<<price> mv<=<mv+1>`, most played first (EDHREC order).

Defaults and flags:

- Identity: the card's own identity; with `--deck`, the commander's (or all
  colors the deck uses). Override with `--identity`.
- Price ceiling: cheaper than the card's current price; `--max-price` sets a
  fixed budget.
- `--tag` replaces the guessed role with any Scryfall function tag (e.g.
  `burn`, `land-ramp`, `extra-turn`). Use it when the output says the role
  could not be guessed or the swaps are off.
- `--any-mv`, `--same-type`, `--limit` (swaps per card).
- `--deck FILE --top N --over USD`: prices the deck (basics and commander
  excluded), then finds swaps for its N most expensive cards (above USD).
  This costs one search per card swapped, so keep `--top` small.

Prices are Scryfall's daily USD for its default printing of each card, not
the cheapest printing; say they are approximate. Swaps the user owns are
marked `[you own N]`; suggest those first.
