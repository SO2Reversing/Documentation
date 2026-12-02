# so2text — text extraction for Star Ocean: The Second Story (PS1, US)

Extracts every piece of text on Disc 1 — scene dialog, menus, item names, help lines and descriptions,
the name table and the system messages — and writes it as a catalogue that is easy to read and easy to
process. The formats are described in [Text/Text Formats.md](../../Text/Text%20Formats.md).

## Needs

* Python 3.8 or newer, no extra packages.
* `so2text_glyphs.json` next to the script (bitmap → character dictionary).
* Either the disc's `SO2.BIN` and the file table CSV (`FileTable/Disk1FileTable.csv`, or the
  `Disk1_FileTableFullData.csv` style), or a folder of extracted files named `N`, `N.bin` or `N_plain.bin`.

## Use

```sh
# everything (about 15 seconds)
python3 so2text.py --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --out so2_text

# from extracted files
python3 so2text.py --files extracted/ --out so2_text

# one scene to the terminal, readable or with every control code
python3 so2text.py --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --scene 3502
python3 so2text.py --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --scene 3502 --raw
```

`--common N` sets how many scenes must share a message before it goes to `common.md` (default 10).

## Output

| File | Contents |
|---|---|
| `index.md` | start here: the id scheme, fields, counts, and a table of all locations |
| `locations/<first file> <place>.md` | scene text, one file per run of scene files with the same place, messages in stored order, shared ones left out |
| `common.md` | messages stored in many scenes (money display, "X acquired.", Yes/No, debug), once each, ids `C0001`... |
| `items.md` | per item: name (3000), help line (2272), full description (4489) |
| `spells.md` | spell help lines (2271) |
| `menus.md` | menu strings by file and group |
| `catalogs.md` | the 4034 name table and the file 14 system messages |
| `text.jsonl` | one JSON object per message, all fields |
| `text.csv` | the same, for spreadsheets (UTF-8 with BOM) |
| `report.txt` | the checks: round trip, unknown codes, glyphs without a character |

### Ids

| Source | Id | Example |
|---|---|---|
| scene | `file:message` | `3224:1` (scene number = file − 3207) |
| menu | `file:group.string` | `3007:7.14` |
| item description | `4489:item` | `4489:1` (Magic Canvas) |
| help line | `2271:spell`, `2272:item` | `2272:1` |
| name table | `4034:entry` | `4034:1` (id 3000) |
| system message | `14:entry` | `14:0` |

An id says where a message is stored, so the same id always means the same message and can be
looked up in the game files.

### Record fields (`text.jsonl`, `text.csv`)

| Field | Meaning |
|---|---|
| `id`, `source`, `file`, `group`, `index` | where the message is stored |
| `scene` | scene number (file − 3207), scenes only |
| `location`, `location_source` | place name from the scene's title card (`banner`), or from the last title before it in file order (`inferred`) |
| `category` | scenes: `dialog`, `narration`, `choice`, `system`, `title`, `japanese`; others: `menu`, `help`, `description`, `name`, `system` |
| `speaker` | name before 「 in dialog |
| `text` | readable: names filled in, `*highlight*`, `[wait]`, box ends dropped, other codes as `{tag:params}` |
| `raw` | every glyph and code, `{end}` at the end |
| `bytes` | the stored bytes in hex |
| `common_id`, `shared_by_scenes` | the `common.md` entry, and in how many scenes the message is stored |
| `name` | item name (item help lines and descriptions) |
| `kind` | `spell` / `item` (help lines) |
| `table_id` | the id from the 4034 / file 14 tables |
| `lead` | the u32 before each item description (always 4) |

Reading the JSONL:

```python
import json
for line in open('so2_text/text.jsonl', encoding='utf-8'):
    r = json.loads(line)
    if r['category'] == 'dialog' and r['speaker'] == 'Rena':
        print(r['id'], r['location'], r['text'])
```

### Tags in `text` and `raw`

| Tag | Meaning |
|---|---|
| `{name:n}` | character name, scenes (0 Claude ... 11 Chisato); filled in in `text` |
| `{name1:n}` | character name, menus (1 Claude ... 12 Chisato); filled in in `text` |
| `{color:n}` | colour; 0/1 become `*` in `text` |
| `{num:n}` | number variable (money, counts) |
| `{wait}` / `[wait]` | wait for the button inside a box |
| `{page}` | end of a box (dropped in `text`) |
| `{insert}` | string filled in by the game (menus) |
| `{button:n}` | controller button icon (menus) |
| `{c4:n}`, `{c6:a,b}`, `{c13:n}`, `{c15:n}`, `{c5}`, `{c9}` | codes with unknown meaning, kept as found |
| `{gNNN}` | glyph NNN (hex) with no known character (only the kanji of scenes 4320 / 4321) |
| `{end}` | end of string (`raw` only) |

## How it works

1. **Files**: read file N from `SO2.BIN` using the file table, or from the folder. SLZ blocks are
   decompressed by the built-in `slz()` (modes 0, 1 and 2).
2. **Sources**: `scene_messages`, `menu_messages`, `help_messages`, `item_messages`,
   `name_table_messages` and `system_messages` each know one storage format and return `Msg` objects.
3. **Glyphs**: `Font` loads a glyph set and names each glyph by looking its 24-byte bitmap up in
   `so2text_glyphs.json`. For system-order sets (scenes, 4034) a glyph below 0x106 that is not in the
   dictionary is named by its position in the system font.
4. **Tokens**: `tokens()` splits the bytes into glyphs, control codes with their parameters, and ends;
   `encode()` turns them back into bytes. Every message is checked this way.
5. **Catalogue**: scene locations come from the title cards (`banner()`); `classify()` sets category
   and speaker; messages shared by `--common` or more scenes are listed once in `common.md`.

## Limits

* Stored order is not play order (that is in the event code, not decoded).
* `inferred` locations are a guess from file order.
* Categories are found from the text's shape (「 for dialog, ・ for choices, title colour, "acquired",
  "MONEY"), not from the event code. Continuation boxes of a speech have no speaker and count as narration.
* `raw` shows twin glyphs (the two drawings of `?`, `!`, `・` ...) as the same character; `bytes` keeps
  the difference.
