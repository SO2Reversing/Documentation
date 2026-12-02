# The Death Saucer (party 552)

A case study: an enemy that exists in the data but that nothing in the US release (Disc 1) can start a battle
with, and the evidence for what it was meant for.

## The enemy

| | |
|---|---|
| Party | 552, file 1957 (party *n* = file 1405 + *n*) |
| Enemies | one **Deathsaucer** |
| Stats | HP 10, MP 10, EXP 4, FOL 3, evasion 10000, all 10 elements nullified (`Enemies.csv`) |
| File | 8 KB, the smallest party file: one image block (sprite with animation data); the palette and AI-script sections are empty |

For comparison, its neighbour party 551 (five PADmasters) has image, palette and script sections.

## Every way a battle can start

`Battle Triggers.md` has the details. A scan of every file on the disc finds four callers of the battle entry
point 0x80050f64, all in the field overlay (file 3100):

1. **Random encounters**: the party comes from one of 56 encounter-group lists. None contains 552.
2. **Pending battle** (`actor+0x264`), set only by:
   * The Evil Melody: party = 551 + music level, level ≥ 2;
   * Enter the Hero: 9, 24, 70, 79, 103, 109, 237, 128;
   * the Jack-in-the-box: 551.
3. **Script command 0xB7** and 4. **0xBC / 0xED**: all 180 story battles were traced through the scripts.
   * Literal parties reach at most **540**.
   * The arena's computed parties are 268 - 361.

The value 552 does not occur in any code or table of the field, battle or menu overlays. In the scripts it occurs
four times, never as a party:
* In 3756 / 3757 (Field of Intelligence) it is a **scene number**: if any of six story flags is unset you are moved
  to scene 552 (file 3759), otherwise to scene 553 (file 3760).
* In 3228 and 3315 it is part of the inline data of command 0x74.

**Conclusion: no path in the shipped US game starts party 552.**

## What it was for

The Evil Melody (Silver Trumpet song 1, effect 7) summons `551 + level`, where level is the performer's *Music*
specialty level (0x800320b8 mode 1):

```
800320e0  lh    a0, 0x18(a0)     ; level
800320e8  slti  v0, a0, 2        ; level < 2 ?
800320ec  bnez  v0, -> no battle
800320f8  addiu a2, a0, 0x227    ; party = 551 + level
```

| Level | 0 | **1** | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Party | 551 | **552** | 553 | 554 | 555 | 556 | 557 | 558 | 559 | 560 | 561 |
| Enemy | PADmaster | **Deathsaucer** | Phoenix | Clubgunner | Hell-servant | M-eater | E-beast | Geo-guardian | D-tyrant | Wisesorcerer | Iselia-queen |

* The parties 551 - 561 form one block in music-level order. Party 552 is exactly where level 1 lands.
* The level check throws away levels 0 and 1, so slot 552 can never be used. Published guides for this song list
  level 1 as summoning nothing.
* Level 0 (551) is not wasted: the **Jack-in-the-box** hard-codes party 551, the base of the same block.
* Enter the Hero has the same level ≥ 2 check, but picks from its list with *level − 1*, so it loses nothing.
  Only The Evil Melody's level-1 entry is orphaned.
* The enemy itself is a gag or placeholder: 10 HP, almost no reward, nearly unhittable, no AI script. That fits a
  novelty summon for a beginner performer.

The most likely story: The Evil Melody was designed to summon one enemy per music level from 0 or 1 up. The
Death Saucer was the level-1 joke. The summon was later limited to level 2 and up, perhaps to stop low-level
farming or because the saucer was unfinished (no AI). The data stayed on the disc.

## Not checked

* The Japanese release: if its check allows level 1, the Death Saucer would be summonable there.
* Disc 2.

## How it was found

1. Searched the extracted files for the name: only the party file 1957.
2. Mapped every native caller of the battle entry and of the enemy-file loader (0x800788b0) by scanning all files
   for `jal` encodings.
3. Followed the pending-battle field `actor+0x264` to its writers:
   * music effects 7 and 13 in 3100;
   * the Jack-in-the-box in the item overlay 3001.
4. Decoded the scene script VM (`Scenes/Script VM.md`), with argument counts for all commands. Then traced the
   party argument of all 180 script battles through stack, locals, parameters, return values and globals.
5. Combined everything (`tools/scenes/so2battles.py`) and listed the parties nothing reaches.
