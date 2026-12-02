# Overview

Star ocean 2 makes use of overlays.

## Overlay list (Disc 1)

[Disk1_Overlays.csv](Disk1_Overlays.csv) lists the 36 code overlays found on Disc 1. For each it gives the file,
other copies on the disc, the decompressed size, the load address, when it runs, its role, how certain that role
is, and the evidence.

The main ones:

| File | Load address | Role |
|---|---|---|
| 1 | 0x8002f810 | title / continue menu |
| 3100 | 0x8002f810 | main game (field): scene loader, script VM, text renderer, encounters and battle start (see `Scenes/Script VM.md`, `EnemyParty/Battle Triggers.md`) |
| 2129 | 0x8002f810 | battle |
| 3107 | 0x8002f810 | full-screen movie player |
| 3103 | 0x801e9000 | in-game movie player (embedded in movie scenes) |
| 2982 - 3022 | 0x8007e000 | camp menu screens; 2986 = debug menu. 3004 is listed as the Killer Moves menu but also holds the music performance call (0x80031ca0 with a song's effect and the performer's Music level), so its role needs confirming |
| 3001 | 0x80088000 | inventory item viewer and item use (e.g. the Jack-in-the-box battle) |
| 2981 | 0x800d1b28 | status / equipment screen |

The two copies of the main overlay (3100 and 2576) are identical.
