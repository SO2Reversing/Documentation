# Text and Dialog

How Star Ocean: The Second Story (PS1, US, Disc 1, SCUS_944.21) stores its text, and how
`tools/text/so2text.py` turns all of it into a catalogue.

The game has no text font in the usual sense. Every text source ships **its own small set of
1-bit glyph bitmaps**, and the text is a list of indexes into that set. Some sets are the full
system font in a fixed order; others hold only the glyphs that one block of text uses, in the order
they are first used. So the same byte means a different letter in different files, and the only
reliable way to read a glyph is to look at its bitmap.

## Contents

* [Text values](#text-values)
* [Control codes](#control-codes)
* [Glyph sets (fonts)](#glyph-sets-fonts)
* [Where the text is](#where-the-text-is)
  * [Scene files 3207 - 4333](#scene-files-3207---4333)
  * [Menu files 2983 - 3025](#menu-files-2983---3025)
  * [Item names and the item index, file 3000](#item-names-and-the-item-index-file-3000)
  * [Item descriptions, file 4489](#item-descriptions-file-4489)
  * [Help lines, files 2271 and 2272](#help-lines-files-2271-and-2272)
  * [Name table, file 4034](#name-table-file-4034)
  * [System messages, file 14](#system-messages-file-14)
  * [File 0](#file-0)
* [Characters](#characters)
* [Statistics](#statistics)
* [Debug and Japanese text](#debug-and-japanese-text)
* [The extraction tool](#the-extraction-tool)
* [Open questions](#open-questions)

## Text values

A string is a run of **values**, 1 or 2 bytes each:

| First byte | Value |
|---|---|
| `00` - `7F` | the byte itself |
| `80` - `FF` | `(b0 & 0x7F) \| (b1 << 7)`, using the next byte too |

| Value | Meaning |
|---|---|
| 0 | end of string |
| 1 - 0x3FFF | glyph `value − 1` of the active glyph set |
| 0x4000 + n | control code n (see below), followed by its parameter bytes |

So glyph 0 is written `01`, glyph 0x7E is `7F`, glyph 0x7F is `80 01`, and glyph 0x1C0 is `C1 03`.
The new line (code 0 = value 0x4000) is `80 80`, which is the "0x8080 new line" already noted in
[Items/4489.md](../Items/4489.md).

Example (scene file 3224, message 1, `Rena「Welcome to Arlia.`):

```
8C 80 01    value 0x400C = code 12 (character name), parameter 01 = Rena
01          value 1 = glyph 0 = 「
CC 01       value 0xCC = glyph 0xCB = W   (system font order, below)
D4 01       value 0xD4 = glyph 0xD3 = e
DB 01 ...   l ...
```

Parameter bytes are plain bytes, not values, so a `00` parameter does not end the string.

The renderer is at **0x8005d1c8** in overlay file 3100 (loaded at 0x8002f810). The active glyph set
is the pointer at 0x80075714; widths are read from `font + 8 + glyph`. Control codes go through the
jump table at **0x80073274** (16 entries); the width-measuring routine uses the table at 0x80073234.

## Control codes

### In scene text (and the 4034 name table)

| Code | Value bytes | Params | Tag in the output | Meaning |
|---|---|---|---|---|
| 0 | `80 80` | 0 | new line | line break |
| 1 | `81 80` | 0 | `{wait}` | wait for the button, then continue in the same box |
| 2 | `82 80` | 0 | `{page}` | end of the box / next box |
| 3 | `83 80` | 1 | `{color:n}` | colour: 0 normal, 1 highlight (names, items). 15 then 6 starts a location title card |
| 4 | `84 80` | 1 | `{c4:n}` | calls 0x8005c21c(n × 2 + 3); used around numbers and in debug menus, probably colour/palette |
| 5 | `85 80` | 0 | `{c5}` | ignored by the renderer (11,298 uses) |
| 6 | `86 80` | 2 | `{c6:a,b}` | ends many messages, e.g. `{c6:120,0}` after titles, `{c6:144,1}`; looks like a timed close (a = frames?) |
| 7 | `87 80` | 1 | `{party:n}` | name of the character in party slot n (from the renderer; not used in the US text) |
| 8 | `88 80` | ? | `{c8}` | switches to the second glyph set at 0x800762f0. Parameters not decoded (never used in the US scenes) |
| 9 | `89 80` | 0 | `{c9}` | unknown, used 5 times |
| 10 | `8A 80` | ? | `{c10}` | parsed by 0x8005dfb0; not decoded (not used in the US scenes) |
| 11 | `8B 80` | 0 | `{c11}` | ignored; not used |
| 12 | `8C 80` | 1 | `{name:n}` | character name, n counted from 0 (see [Characters](#characters)) |
| 13 | `8D 80` | 1 | `{c13:n}` | unknown, used 6 times |
| 14 | `8E 80` | 1 | `{num:n}` | number variable n (money, counts) |
| 15 | `8F 80` | 1 | `{c15:n}` | unknown; used with `{num}` in debug screens, probably an x position |

Every scene message in the game decodes with these parameter counts and re-encodes to the same
bytes, so the counts are right even where the meaning is not known.

### In menu text, help lines and item descriptions

| Code | Params | Tag | Meaning |
|---|---|---|---|
| 0 | 0 | new line | line break |
| 6 | 1 | `{name1:n}` | character name, **n counted from 1** (`86 80 02` = Rena) |
| 9 | 0 | `{insert}` | a string the game fills in: item, skill or character name, a number ("{insert} acquired") |
| 12 | 1 | `{button:n}` | controller button icon n ("press {button:4}", "{button:0} to calibrate") |

## Glyph sets (fonts)

Every glyph set has the same layout:

| Offset | Size | Contents |
|---|---|---|
| 0 | u32 | glyph count n |
| 4 | u32 | rows per glyph, always 12 |
| 8 | n bytes | width of each glyph in pixels |
| 8 + n | n × 24 bytes | the bitmaps: 12 rows of u16 (little endian); **bit 15 is the leftmost pixel** |

There are two kinds:

**System-order sets.** The scene glyph sets (one per scene file), the 4034 set and the debug sets all
hold the system font in the same order. Sizes found: 276 glyphs (888 scenes), 280 (68), 400 (debug
scenes 3207 - 3210, the full font), 492 (the Japanese scenes 4320 / 4321), 288 (1 scene). The first
276 glyphs of the 400-glyph font are the same as every 276-glyph scene font. The order:

| Glyphs | Contents |
|---|---|
| 0x00 - 0xA8 | 「 、 。 を, hiragana, katakana (ぁ ... ヮ) |
| 0xA9 - 0xB2 | 0 - 9 |
| 0xB3, 0xB4 | `-` `.` |
| 0xB5 - 0xCE | A - Z |
| 0xCF - 0xE8 | a - z |
| 0xE9 - 0xFC | ・ ・ ? ? ! ! ) ) ] ] > > 』 ( ( [ [ < < 『 — most come in pairs, the same character in two drawings |
| 0xFD - 0x105 | space, `=` `:` `;` 、 `,` `/` space, `'` |
| 0x106 - 0x18F | kanji and symbols of the debug text (逃 通 常 選 択 戦 闘 ...) |

From glyph **0x106** on, a scene's set may hold **custom glyphs** for that scene instead of the
kanji. 26 have been found: ↑ ↓ → ← ♪ % “ ” & … ♀ ★ ☆ ♂ ■ * # | ~ { @ } ‘ 【 】 /
(e.g. the `&` of Tavern 『Rough & Tumble』). So glyphs below 0x106 can be read by position, and
glyphs from 0x106 on only by bitmap.

**Packed sets.** Menu files, help records and item descriptions hold only the glyphs they use, in
order of first use, so they must be read by bitmap. The menu files start with a fixed block of 0x5E
glyphs (digits, + − × / : ○ ● ☆ ★ ♪ %, A - Z, 0 - 9, punctuation, a - z) and then the packed ones.

`tools/text/so2text_glyphs.json` is a dictionary of **493 bitmaps → characters**, built from the
400-glyph system font, the menu font of file 3007, the 26 custom scene glyphs and 7 rare glyphs
(欠 番 from 3000, α 3005, □ 3017, ’ item 12, β item 591, γ item 592). With it every glyph in the
game is identified except the kanji of the untranslated scenes 4320 / 4321 (178 glyphs each).

The 4034 set and the 4320 set are drawn in another style, so their bitmaps do not match the
dictionary; for those the position rule (below 0x106) is used.

## Where the text is

### Scene files 3207 - 4333

The game loads scene *n* from file **3207 + n** (loader called from 0x80063aa0; the scene number is
written to 0x80043540, the scene is loaded to 0x80075770).

```
u32 count
count × (u32 type, u32 offset)
```

The part with **type 1** is the script, an SLZ block; the next SLZ block (each block starts on a
4-byte boundary) is the scene's glyph set. The loader (around 0x8004af2c - 0x8004b060 in 3100) puts
the glyph set pointer in 0x80075714 and the sprites in 0x800756f8. Type lists seen: (0, 1, 2) in 803
files, (3, 1) in 137 files (4116 - 4321), and variants with types 5 - 12. 964 files have text.

Files in the range without text: 4052 - 4115 (images), 4188, 4325, 4329 (groups of other data),
4034 (the name table, below), 4322 - 4324, 4333, 4334 (a 784-glyph font).

The decompressed script:

| Offset | Size | Contents |
|---|---|---|
| 0x00 | u32 | size of the event code |
| 0x04 | u32 | 0 |
| 0x08 | u32 | ? |
| 0x0C | u32 | message count m |
| 0x10, 0x14 | u32 | ? |
| 0x18 | u32 | 0x170 |
| 0x1C | code size | event code |
| 0x1C + code size | m × u16 | message offsets, from the end of this table |
| ... | | the messages, each ending with `00` |

The message number (its place in the table) is how the event code refers to it, and it is the second
half of the message ids in the catalogue (`3224:1` = file 3224, message 1).

**Title cards.** On entering a place a scene shows its name: a message starting `{color:15}{color:6}`
and ending `{c6:120,0}`, with the name in 『』, e.g. `Tavern 『Rough & Tumble』`,
`『{name:1}'s House』`. 230 scene files have one (195 different titles); they are the only place
names stored with the scenes, so the catalogue uses them to name locations.

**Shared messages.** Every scene carries the same block of system messages: the money display in
all its widths, "Pickpocket attempt failed.", "X acquired." for about a thousand items, Yes/No
choices, and Japanese debug messages. Of 108,247 scene messages, about 86,000 are such copies.

**Dialog.** `Speaker「text`. The name before 「 is part of the message (party members through
`{name:n}`); there is no closing 」 in the English text. A line that continues a speaker's box has no
name.

### Menu files 2983 - 3025

Files 2983, 2987, 2991, 2995, 2999, 3000, 3005, 3007, 3009, 3011, 3013, 3015, 3017, 3019 and 3025.
Most start with an SLZ block: decompress the whole file first.

| Offset | Size | Contents |
|---|---|---|
| 0 | u32 | T, offset of the group table |
| 4 | u32 | offset of the glyph set |
| T | u32 × k | group offsets from T; k = first offset / 4 |

Each group is a run of 0-terminated strings, padded with zeros. File 3007 is the camp menu (skills,
specialties, super specialties such as Come on Bunny, precious items).

### Item names and the item index, file 3000

A menu file whose **group 3** is the item names: string k is the name of item k (string 0 is empty,
string 1 is Magic Canvas). At **0x38b8** it also holds 1024 × (u16 sector, u16 sector count),
the place of each item in file 4489 (entry k is item k + 1). See [Items/3000.md](../Items/3000.md).

### Item descriptions, file 4489

See [Items/4489.md](../Items/4489.md). The first SLZ block of each item holds:

| Offset | Contents |
|---|---|
| 0x00 | u32 0x10 |
| 0x04 | u32 offset of the text |
| 0x08 | u32 offset of the glyph set |
| 0x0C | u32 size |
| 0x10 | u16 width, u16 height of the title image (4 bpp) |

At the text offset: a u32 that is **4 in all 1024 items**, then the text (packed glyph set, menu codes).

### Help lines, files 2271 and 2272

Records of 2048 bytes: the 0-terminated text at +0 (at most 0x80 bytes), the glyph set at +0x80.
2271 has 63 records (spell help), 2272 has 1024 (item help); record k is spell / item k + 1.

### Name table, file 4034

```
u32 offset of SLZ 1, u32 offset of SLZ 2 (glyph set: 268 glyphs, system order, another drawing style)
```

SLZ 1 starts with (u16 id, u16 offset) pairs ending with id 0xFFFF (1024 entries), then other data,
then the 0-terminated names (scene encoding). The ids run from 2999 "(None)" and 3000 "Magic Canvas":
**item number = id − 2999**.

### System messages, file 14

An SLZ file with two parts: a table of (u16 id, u16 offset) pairs (103 entries, text from 0x19E) and
a 96-glyph font. The font is printable ASCII: glyph = ASCII − 0x20 (so the byte is ASCII − 0x1F).
The messages are the sound and new-game settings ("Surround", "You can experience Surround sound ...").

### File 0

A 27 MB container whose 1,763 parts are byte-for-byte copies of other files. It has no text of its
own and is skipped.

## Characters

The name codes count the party in this order (scene `{name:n}` from 0, menu `{name1:n}` from 1):

| n (scene) | Name |
|---|---|
| 0 | Claude |
| 1 | Rena |
| 2 | Celine |
| 3 | Bowman |
| 4 | Dias |
| 5 | Precis |
| 6 | Ashton |
| 7 | Leon |
| 8 | Opera |
| 9 | Ernest |
| 10 | Noel |
| 11 | Chisato |

Checked against dialog (11 is the reporter, 10 talks about animals and Expel, 9 the archaeologist from
an outlying planet, 8 the crashed spaceship, 6 Gyoro and Ururun, 4 the Flac family, 3 Nineh,
5 inventions).

## Statistics

| Source | Messages |
|---|---|
| Scene files (964) | 108,247 |
| Menu files (15) | 4,520 |
| Help lines (2271, 2272) | 1,087 |
| Item descriptions (4489) | 1,024 |
| Name table (4034) | 1,024 |
| System messages (14) | 103 |
| **Total** | **116,005** |

Scene messages: 19,321 different texts; 198 texts are stored in 10 or more scenes and account for
most of the copies. Roughly 18,900 dialog lines, 1,700 choice lists, 280 title cards.

## Debug and Japanese text

* Scenes 3207 - 3210 are debug rooms with Japanese text and the full 400-glyph font
  (title 『Fanzine and Amateur Comic Book Exhibition and Sale』).
* Scene 4033 holds the same debug text from message 89 on (the debug room reached through Lacour, see TCRF): affection/friendship editors, a special-item list, ±999999 FOL, a variable menu with internal names (`gcPrivateActionType`, `cPaWork[EventCnt]`, `gucEncountRate`, `gnPlaceMaster`, `gnPartyMaster`, `AshCnt`, `OperaCnt`), a music test of 13 tracks with developer comments, ending and confession checks, and a revision line `0.99.999`, `最終更新日 99/04/27`.
* The random-looking text in 3473:97 is not a test string: it is the password screen of the Nede library terminal.
* Japanese debug messages ("本来はゲームオーバー処理が入ります。リセットしてください。" — "the game over
  routine goes here, please reset"; the battle-result test menu) are in every scene.
* Some scenes keep a few untranslated Japanese lines (e.g. 3502 messages 39 - 41).
* 4320 and 4321 are untranslated Japanese scenes with a 492-glyph font; their kana decode, their kanji
  are left as `{gNNN}`.

The catalogue marks these with the category `japanese`.

## The extraction tool

`tools/text/so2text.py` (Python 3, no other packages) reads the disc image or extracted files and
writes the catalogue. See [tools/text/README.md](../tools/text/README.md) for use and output.

What it checks on every run (written to `report.txt`):

* every message is decoded to tokens and **encoded back to the same bytes** (0 failures over all 116,005);
* no control code outside the tables above (0);
* glyphs with no character (only the kanji of 4320 / 4321).

## Open questions

* Codes 8 and 10 take parameters that are not decoded; neither appears in US text.
* Meaning of codes 4, 6, 13 and 15 (parameter counts are certain).
* The u32 4 before each item description, and the script header words 0x08, 0x10, 0x14.
* **Order:** the catalogue is in stored order (file, then message number). Play order follows the event code:
  `tools/scenes/so2script.py` lists each scene's code with every displayed line inline (see
  `Scenes/Script VM.md`, "Message commands").
* **Locations:** title cards name 230 scenes. Locations without a title card are "inferred" from the last title
  before them in file order and should be checked. The debug rooms (3207 - 3210, 4033) do not pass their title
  on. `so2script.py` adds two more rules:
  * a scene is named after the scenes whose exits lead into it;
  * untitled scenes with many exits are the world maps (4116 - 4187 Expel, 4255 - 4317 Nede).
* Second disc: not looked at.
