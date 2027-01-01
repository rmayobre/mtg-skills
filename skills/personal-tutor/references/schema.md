# Card database schema

Built by `build/build_db.py` from MTGJSON `AllPrintings`; shipped as
`mtg.sqlite` inside the dataset archive (`mtg-dataset-<lang>.tar.xz`), which
`scripts/mtg.py` unpacks or downloads (see `mtg.py data`). Query it with
`python3 scripts/mtg.py sql "..."`.

To keep the file small, the base tables use integer card ids. **Query the
views** `legalities`, `rulings`, `printings`, and `foreign_names`: they add the
card `name` column so you can filter and join by name. `cards.name` is the full
name (`Fire // Ice` for split/MDFC cards), and every view's `name` matches it.
`card_names` has one row per card (`id`, `name`); `cards.card_id` points to it.

## Tables

### `cards` — one row per face of each unique Oracle card
| column | notes |
|---|---|
| `name` | Full card name. |
| `face_name` | Face name for multi-face cards (`Fire`, `Ice`), else NULL. |
| `side` | `a`, `b`, ... for multi-face cards. |
| `layout` | `normal`, `split`, `transform`, `modal_dfc`, `adventure`, `flip`, `meld`, `saga`, ... |
| `mana_cost` | e.g. `{2}{U}{U}`. |
| `mana_value` | REAL. For multi-face cards, MTGJSON's value for the whole card. |
| `colors`, `color_identity`, `color_indicator` | Letters in WUBRG order, `''` when colorless. |
| `type_line`, `supertypes`, `types`, `subtypes` | Type line plus space-separated parts. |
| `text` | Oracle rules text (newline separated). |
| `power`, `toughness`, `loyalty`, `defense`, `hand`, `life` | TEXT (can be `*`, `1+*`). |
| `keywords` | Comma separated, e.g. `Flying,Vigilance`. |
| `is_reserved`, `is_funny` | 0/1. Funny = Un-sets, acorn, playtest. |
| `can_be_commander`, `can_be_brawl_commander` | 0/1 from MTGJSON leadership skills. |
| `edhrec_rank` | Lower is more popular on EDHREC; NULL if unranked. |
| `first_printing` | Set code. |
| `oracle_id` | Scryfall Oracle ID. |

### `legalities` view — (`name`, `format`, `status`)
`status` is `Legal`, `Banned`, or `Restricted`. A missing row means not legal.
Base tables: `card_legality` (`card_id`, `format_id`, `status` 1/2/3) and `formats`.

### `rulings` view — (`name`, `date`, `text`)
Base table: `card_ruling`.

### `printings` view — one row per printing, in the built languages
Multi-face cards have one row per printing (the front face). Columns: `name`,
`id`, `card_id`, `set_code`, `number`, `rarity`
(`common`, `uncommon`, `rare`, `mythic`, `special`, `bonus`), `artist`,
`flavor_text`, `language`, `finishes` (`nonfoil,foil,etched`), `availability`
(`paper,mtgo,arena`), `border_color`, `frame_version`, `is_promo`,
`is_online_only`, `scryfall_id`, `multiverse_id`.

### `sets`
`code`, `name`, `type` (`expansion`, `core`, `masters`, `commander`, `funny`,
`promo`, ...), `release_date` (YYYY-MM-DD), `block`, `parent_code`,
`base_set_size`, `total_set_size`, `is_online_only`.

### `foreign_names` view — translations for non-English built languages
`name`, `face_name`, `language`, `foreign_name`, `text`, `type_line`.
Empty in an English-only build. Base table: `card_foreign`.

### `meta` — key/value
`schema_version`, `languages`, `mtgjson_version`, `mtgjson_date`, `built_at`.

## Example queries

```sql
-- Cheapest green ramp legal in Commander
SELECT c.name, c.mana_cost FROM cards c
JOIN legalities l ON l.name = c.name AND l.format = 'commander' AND l.status = 'Legal'
WHERE c.color_identity = 'G' AND c.text LIKE '%search your library for%land%'
GROUP BY c.name ORDER BY c.mana_value, c.edhrec_rank LIMIT 20;

-- Everything banned in Modern
SELECT name FROM legalities WHERE format = 'modern' AND status = 'Banned' ORDER BY name;

-- Cards first printed in a set
SELECT DISTINCT name FROM cards WHERE first_printing = 'MH3';

-- Most reprinted cards
SELECT name, count(DISTINCT set_code) AS sets FROM printings
GROUP BY name ORDER BY sets DESC LIMIT 10;
```

Use `--json` with the `sql` command for structured results. Only read queries
are allowed; the database is opened read-only.
