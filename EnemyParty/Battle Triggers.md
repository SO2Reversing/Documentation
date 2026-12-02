# Battle triggers

Every way the US release (Disc 1) can start a battle, where the enemy party comes from in each case, and what
that means for parties nothing can start, such as the **Death Saucer** (party 552).

`tools/scenes/so2battles.py` regenerates all tables below from the disc image, and `tools/scenes/so2script.py`
writes a per-scene table (encounters, summons, story battles, exits) and annotated script listings. The Death
Saucer investigation is written up in [Death Saucer.md](Death%20Saucer.md).

## Files

| Thing | File |
|---|---|
| Enemy party *n* | **1405 + n** (1406 - 1968, parties 1 - 563). Format: `EnemyPartyFiles.md` |
| Battlefield *n* | **1347 + n** |

Both numbers are set up by 0x800788b0 in the field overlay (file 3100): `file = party + 0x57d`,
`battlefield file = n + 0x543`, plus fixed battle files 0x7b1 and up.

## The single entry point

All battles start in **0x80050f64** (field overlay) with *(group, battlefield)*:

* **group < 0**: fixed party, *party = −group*.
* **group ≥ 0**: random encounter. Group 0 is treated as 1. The party list is
  `*(0x80074fe0 + 4 × group)`, a 0-terminated list of s16 party numbers. One entry is picked with
  `rand(count)`. Duplicates act as weights. While global flag bit 0x08 is set, parties in the list at 0x80074cf0
  are re-rolled. While bit 0x10 is set, parties in the list at 0x80074d70 are re-rolled (flags at 0x80076190).

A scan of every file on the disc for calls to 0x80050f64, 0x80050f6c and 0x800788b0 finds only **four callers**,
all in the field overlay. These are the only ways to start a battle:

| # | Caller | Trigger | Party |
|---|---|---|---|
| 1 | 0x8004d934 | Random encounter while walking | from encounter group `G[0x14]`, battlefield `G[0x12]` |
| 2 | 0x80050d14 | "Pending battle" set on the field actor | `actor+0x264` (fixed party), battlefield `G[0x12]` |
| 3 | 0x800632b8 | Script command **0xB7** | fixed party from the script |
| 4 | 0x800633e4 | Script commands **0xBC / 0xED** | fixed party from the script |

`G[x]` is the scene script's global memory (see `Scenes/Script VM.md`). It is the area block at
`*(0x80075708)`, which also holds the encounter settings. The field actor (`*(0x80075710)`) is 0xA0 bytes further
on in the same block.

### 1. Random encounters

Each scene script sets the encounters through a common routine `SetEncounter(rate, battlefield, group)`. It writes
`G[0x25]` (byte, rate; 0 = no battles), `G[0x12]` (battlefield) and `G[0x14]` (group). The routine is present in
all 964 scene scripts; 825 scenes call it.

* **Group 0**: the routine picks a random group 1 - 8 (command 0xFF/0x0A = random number, + 1).
* Scripts write groups 0 - 28 and 30 directly.
* Groups 32 - 58 (world map regions, e.g. desert and snow) are not written by any script. The world map scenes
  (4116 - 4187 Expel, 4255 - 4317 Nede) never call `SetEncounter`. Native code at
  0x8003efd0 steps `G[0x14]` between a minimum and maximum read from a per-map table (`area+0x30c`); this was not
  decoded further.
* Wherever the group comes from, the party is taken from one of the group lists below. The world-map bounds are read
  as unsigned values, so in practice this path never produces a fixed (negative) party.

The table at 0x80074fe0 has **56 groups**: 1 - 28, 30, 32 - 58 (29 and 31 are empty). Examples:

| Group | Used by | Enemies |
|---|---|---|
| 1 | Shingo Forest (rate 40, battlefield 3) | Lizardaxe, FunnyThief, Gerel |
| 9 | Hoffmann Ruins (rate 80, battlefield 36) | Salamander, Doomaxe, Blackslime, … |
| 30 | Cave of Trials levels 1 and 12 | Soulmaster, Rock-demon, Hell-servant, Dreamshade |
| 36, 37, 48, 49 | from the map (desert) | Rolesher, Shadowflower, Sandworm |
| 52, 55, 58 | from the map (snow) | Saberbunny, Mountsnow, Snowman |

### 2. Pending battle: music and items

Three things set `actor+0x264` (s16). The field loop then starts the battle with the current area's battlefield
`G[0x12]`. That is also why TCRF's "unused battlefield" appears after reloading during a song.

**Music specialty** (camp menu overlay 3004 → 0x80031ca0 → effect switch 0x80031eb0). Each song has an effect
number equal to its place in the song list (`3005:26.n`). The performance level is the performer's *Music*
specialty level (0x80033cf8), made negative if the performer lacks the required talents.

| Effect | Song | Code | Party |
|---|---|---|---|
| 7 | **The Evil Melody** (Trumpet 1) | 0x800320b8 mode 1 | **551 + level**, only if level ≥ 2 |
| 13 | **Enter the Hero** (Violin 1) | 0x800320b8 mode 2 | random from the first ⌊7(level−1)/9⌋+1 entries of `9, 24, 70, 79, 103, 109, 237, 128` (0x800717a0), level ≥ 2 |

Both require `G[0x25]` ≠ 0, so the area must allow random battles.

The Evil Melody table, in party order:

| Level | Party | Enemy | |
|---|---|---|---|
| 0 | 551 | PADmaster ×5 | also the Jack-in-the-box party |
| **1** | **552** | **Deathsaucer** | **rejected by `slti a0, 2` at 0x800320e8** |
| 2 | 553 | Phoenix | |
| 3 | 554 | Clubgunner | |
| 4 | 555 | Hell-servant | |
| 5 | 556 | M-eater | |
| 6 | 557 | E-beast | |
| 7 | 558 | Geo-guardian | |
| 8 | 559 | D-tyrant | |
| 9 | 560 | Wisesorcerer | |
| 10 | 561 | Iselia-queen | |

This matches the published summon list for the song (level 1: none; level 2: Phoenix … level 10: Iselia Queen).

**Jack-in-the-box** (item 41, item effect byte 0x28 = 33; item overlay 3001 at 0x8008bd68). Needs `G[0x25]` ≠ 0
and global flags 12 and 14 clear. Then a 50% roll (0x80039f94(…, 50)) either shows a message or sets
`actor+0x264 = 551` (PADmaster ×5).

No other code writes `actor+0x264`. No script writes `G[0x304]` (the same address seen from the script).

### 3 and 4. Story battles in scripts

Every scene script carries a wrapper `Battle(party, battlefield, x)` that runs command 0xB7 when `party` ≠ 0.
Commands 0xED (2 arguments) and 0xBC (3 arguments) also start a battle with a fixed party and battlefield (their
handler calls the same entry point). Most events contain one of each with the same party; how the two differ is
not decoded.

All 180 sites (90 × 0xED, 1 × 0xBC, 89 wrapper calls) were traced back through the stack, locals, parameters,
function return values and globals. Results:

* Literal parties 190 - 211, 265, 503 - 533 and 535 - 540: the bosses and event fights.
* The Fun City arena (scenes 3504 / 3512) computes parties from the chosen rank `G[0x218]`, which is 0 - 5
  (5 or 6 menu options):
  * Duel: 268 + 4·rank + i (i = 0 - 3).
  * Second type: 288 + 3·rank + i (i = 0 - 2).
  * Team: fixed lists per rank, parties 274 - 357.
  * Survival: 312 + i (i = 0 - 49).
  * A 9-way random pick between 117, 132 - 134, 136, 143, 152, 160 and 171.
* The highest party any script can produce is **540**.

## Parties that nothing starts

With all four methods, **14 of the 563 parties** have no trigger:

| Party | Enemies | Note |
|---|---|---|
| 246 - 249 | FunnyThief, FunnyThief, Slime, Robberaxe | |
| 263 | Dias | a second Dias party; the Lacour tournament uses party 204 |
| 264 | Ogre | |
| 306 - 311 | arena-style mixed parties | just past the arena's highest rank (288 + 3·5 + 2 = 305) |
| 534 | FunnyThief | |
| **552** | **Deathsaucer** | |

## Death Saucer (party 552, file 1957)

**Conclusion.** In the US release nothing can start this battle:

* It is in none of the 56 encounter groups.
* No script battle produces 552. The literal maximum is 540 and the computed arena maximum is 361.
* The pending-battle path only ever gets 551 (Jack-in-the-box) or 553 - 561 (The Evil Melody), or the
  Enter the Hero list.
* The value 552 appears nowhere in the native code or tables.
* The four places it appears in scripts are scene numbers (Field of Intelligence moves you to scene 552 = file
  3759) or command data, not parties.

**Breadcrumbs: what it was probably for.**

1. **It is the level-1 slot of The Evil Melody.** The song summons `551 + music level`. The parties 551 - 561 are
   one contiguous block, ordered by music level, and 552 is exactly where level 1 lands. The code then refuses
   levels below 2 (`slti a0, 2; bnez → no battle`), so the slot can never be used. Enter the Hero has the same
   level ≥ 2 gate, but its table is indexed with *level − 1*, so it loses nothing. The Evil Melody indexes with
   *level* directly, and only its level-1 entry is orphaned.
2. **Level 0 is the Jack-in-the-box.** That item hard-codes party 551, the base of the same block, so the block was
   laid out as one "summon" table.
3. **Its data looks like a gag or placeholder**, unlike every other entry of the block:
   * HP 10, MP 10, EXP 4, FOL 3.
   * Evasion 10000.
   * All 10 elements nullified.
   * A single enemy whose file has a sprite with animation data, but empty palette and AI-script sections
     (compare PADmaster: image, palette and script sections all present).
   * At 8 KB it is the smallest party file.

   A level-1 performance would therefore have summoned a harmless, nearly unhittable joke enemy worth almost
   nothing. That fits a novelty result that was then switched off by the level gate.
4. Public guides for the song list level 1 as summoning nothing, which matches the gate.

**Not checked:** the Japanese release and Disc 2. If the Japanese build allowed level ≥ 1, the Death Saucer
would have been reachable there with a level-1 Music performer.

## Other findings

* Enter the Hero's formula allows 8 choices at level 10, and the eighth entry (party 128, Hellhound ×4) comes
  straight after the seven-entry list in memory. It reads like an intended 8-entry table.
* Story events usually contain both an 0xED/0xBC and an 0xB7 battle with the same party.
