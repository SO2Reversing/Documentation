# Scene script VM

The first block of a scene file's script part (type 1, see `Text/Text Formats.md`) is compiled event code. The
field overlay (file 3100) runs it on a small stack machine. This page records what is known: enough to decode every
script without errors, and to follow values through it.

## Interpreter

| Address (field overlay) | What |
|---|---|
| 0x8006c368 | fetch loop: `w = *pc++; op = w >> 24` |
| 0x800739a0 | handlers for op 0x01 - 0x63 |
| 0x8006241c | command dispatcher for op 0x64 - 0xFF, table 0x8007359c (156 entries) |
| 0x80064f30 | sub-commands of 0xFF (sub = bits 16-22) |
| 0x80067634 | sub-commands of 0xFE (sub = bits 16-22), table 0x8007380c |
| 0x80068db8 | fetches command arguments |

VM state (`s1` in the interpreter): `+0x10` pc, `+0x14` code base, `+0x18` local frame, `+0x1c` bit-flag base,
`+0x20` call stack, `+0x24` value stack.

## Instruction format

32-bit little-endian words. **Top byte = opcode**, low 24 bits = operand.

Variable operands: bit 23 set = **local** (`frame − offset`); clear = **global** (`*(0x80075708) + offset`).
Bits 16-22 give the size or type in some instructions. Global offset 0 is the **accumulator**: results and
return values go there, and `load G[0]` reads them.

| Op | Words | Meaning |
|---|---|---|
| 01 - 08 | 1 | pop → variable (01/02/08 word/half/byte, others other sizes). At the start of a function these move the arguments into locals, last argument first |
| 09, 0A, 10, 11 | 1 (10: 2) | array addressing (index × element size + base) |
| 0B, 0F / 0C / 0D | 1 | push variable (word / half / byte) |
| 0E | 1 | push bit flag |
| 12 | 1 | push 24-bit immediate |
| 13 | 2 | push the next word |
| 14 | 1 | call (operand = word index of the function) |
| 15 | 1 | jump |
| 16 | 1 | pop, jump if zero |
| 17 | 1 | return |
| 18 | 2 | function entry; next word = frame size |
| 19, 1B, 1C, 1D | 2 | accumulator = (variable == next word), word / half / byte / bit |
| 1A | 2 | variable = next word |
| 21 | 2 | variable = next word (typed) |
| 22 | 1 | pop → variable (typed) |
| 23 - 46 | odd 2, even 1 | accumulator = variable OP operand (odd: next word, even: popped value). 23 +, 25 −, 27 ×, 29 ÷, 2B mod, 2D and, 2F or, 31 xor, 33 shl, 35 shr, 3B ==, 3D !=, 3F >, 41 <, 43 >=, 45 <= (37/39 unused). Signed, or unsigned when type bit 0x08 is set |
| 38, 3A | 1 | pop 2 → accumulator (logical and / or) |
| 47 / 48 | 1 | variable += 1 / −= 1 |
| 49, 4B / 4A, 4C | 1 | not / is-zero of a variable / of a popped value → accumulator |
| 4D - 5E | odd 2, even 1 | variable op= operand (odd: next word, even: popped): 4D add, 4F sub, 51 mul, 53 div, 55 mod, 57 and, 59 or, 5B xor, 5D shl, 5F shr |
| 61 - 63 | 2 + n | variable ← n literal words (tables) |
| 64 - FF | see below | game commands |

### Commands (0x64 - 0xFF)

Each command takes a fixed number of arguments, read by 0x80068db8:

* **bit 23 set**: arguments come from the stack. Argument 0 is the value pushed first.
* **bit 23 clear**: argument 0 is the low 16 bits of the instruction (signed). The rest are signed 16-bit halves of
  the following words, two per word (low half first). The instruction is `1 + (n − 1 + 1) // 2` words long.

The count was found by running each handler symbolically up to its call of 0x80068db8. It is stored per
opcode, sub-command and form in `tools/scenes/so2_cmd_args.json`. With it, all 964 scripts decode so that **every
one of the 789,189 jump and call targets lands on an instruction start**; 42 words remain undecided (FF/50, FF/33).

Known commands:

| Command | Arguments | Meaning |
|---|---|---|
| 0x64 - 0x6F | see below | show a message (dialog box, talk, choice list) |
| 0xB7 | party, battlefield, x | start a fixed battle (`party` negated for the battle entry) |
| 0xED | party, battlefield | start a fixed battle (other variant) |
| 0xBC | party, battlefield, x | start a fixed battle (other variant) |
| 0xDA | scene, …, x, y, z, dir (7) | move to another scene (scene number = file − 3207) |
| 0xDC, 0xE0 | … | choice menu → accumulator = choice |
| 0xFF/0x0A | n | random number 0 … n−1 → accumulator |

### Message commands

The message number is the index into the scene's own message table (`Text/Text Formats.md`). The commands come in
pairs that differ in argument count:

* **Stack form**: the message number is one argument.
* **Inline form**: there is one extra leading argument, and the message number takes two 16-bit halves (low,
  high).

| Op | Stack args | Message argument (stack / inline) | Mostly shows |
|---|---|---|---|
| 0x64 | 5 | 4 / 5 | dialog box at a position (x, y, w, h, message) |
| 0x65 | 6 | 4 / 5 | the same with one more option |
| 0x66 | 1 | 0 / 1 | dialog (talk) |
| 0x67 | 2 | 0 / 1 | dialog with one option |
| 0x68 | 5 | 4 / 5 | **choice list** (returns the choice) |
| 0x69 | 6 | 4 / 5 | box variant (system lines, dialog) |
| 0x6C, 0x6D | 5, 6 | 4 / 5 | box variants |
| 0x6A, 0x6B, 0x6E, 0x6F | 1, 2 | 0 / 1 | variants (0x6E used only inside the common library) |

Most dialog is shown through **helper functions** in each script that take the message number as a parameter
and pass it on to one of these commands; `Talk(…, message)` with the message as the 5th argument is the most
common. `tools/scenes/so2script.py` finds these helpers automatically (a function whose parameter reaches a
message argument, followed through up to four call levels) and shows the text at every call.

## Common library

Every scene script carries the same set of helper functions. Two were identified:

* `SetEncounter(rate, battlefield, group)`: writes `G[0x25]`, `G[0x12]` and `G[0x14]` (see
  `EnemyParty/Battle Triggers.md`). Group 0 = random group 1 - 8 (0xFF/0x0A).
* `Battle(party, battlefield, x)`: `if (party) 0xB7(party, battlefield, x)`.

## Area globals

| Offset | Size | Meaning |
|---|---|---|
| 0x00 | word | accumulator / return value |
| 0x10 | half | controlled character (−1 = none, no random battles) |
| 0x12 | half | battlefield for random and pending battles |
| 0x14 | half | encounter group |
| 0x25 | byte | encounter rate (0 = none) |
| 0xA4 | word | **story progress** (0 - 23500 in steps; tested in 402 scenes to choose events, e.g. which Lacour tournament opponent comes next) |
| 0x218 | byte | general-purpose (e.g. Fun City arena rank) |
| 0xA0 + x | | field actor (`*(0x80075710)`); `0x304` = actor+0x264 = pending battle party |

## Disassembler

`tools/scenes/so2script.py` writes one listing per scene, for example:

```
Battle_013d2:   ; 3 parameter(s)
...
    0004c  call Message_p4_0210b   ; «1» Rena「Welcome to Arlia.
...
  L_019f4:
    019f4  acc = (story == 7000)
    019f6  if !pop jump L_019fc
    019f7  cmd_fe/15
    019f8  push 204
    019f9  push 22
    019fa  BATTLE_ed(2 from stack)   ; BATTLE party 204 (Dias) battlefield [22]
...
    01d3c  call SetEncounter_01577   ; ENCOUNTERS rate [40] battlefield [3] group [1]: Lizardaxe; FunnyThief; Gerel
    019b6  GOTO_SCENE(10, 0, 1098, 0, 1073, 264, 135)   ; GO TO 3217 Shingo Forest
```

It also writes a per-scene table (`scenes.md` / `scenes.csv`): location, encounter settings with the enemies of
the group, whether summons work there, story battles and exits.

The exits also name the scenes that have no title card:
* Scenes 4116 - 4187 are the **Expel world map**, and 4255 - 4317 the **Nede world map**. They have no title card
  and no `SetEncounter` call, and exit to many towns.
* Scenes 3211 - 3213 are named from the scene that leads into them (Planet Milocinia).

## Open questions

* Meaning of most commands (movement, camera, effects): their argument counts are known, their effect is not.
* 0xED / 0xBC versus 0xB7: all three start fixed battles; how they differ is not decoded.
* 42 words of FF/0x50 and FF/0x33 inline arguments do not decode cleanly.
