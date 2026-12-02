# Scene tools

Two tools for the scene scripts of Star Ocean: The Second Story (PS1, US, Disc 1). Both need Python 3.8+ and
nothing else, and read the disc image directly.

```sh
python3 so2script.py  --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --out report
python3 so2battles.py --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --out report
```

Both use `../text/so2text.py` for file access, SLZ and the message text. Both use `so2_cmd_args.json` for the
argument count of each script command.

## so2script.py — script listings and per-scene table

| Output | Contents |
|---|---|
| `scripts/<file> <location>.txt` | the event code of each scene, function by function |
| `scenes.md`, `scenes.csv` | per scene: location, encounter settings with the group's enemies, whether summons work, story battles, exits |

Each listing shows:
* every instruction decoded;
* **the dialog line inline** wherever a message is shown, whether by a message command (0x64 - 0x6F) or a helper
  function that passes its parameter on as a message number. Helpers are found automatically and named
  `Message_p<param>_<address>`;
* annotations for battles (party, enemy names, battlefield), encounter settings and scene exits.

Runs over all 964 scenes in about 30 seconds (about 140 MB of listings).

`--scene 3224 3502` limits the run to some scene files.

## so2battles.py — battle trigger report

Lists every way the game can start a battle, plus the parties nothing can start:
* the 56 random-encounter groups;
* all story battles, with traced party numbers;
* the music summons and the Jack-in-the-box.

Output: `battles.md` and `battles.json`. If `report/text.jsonl` from `so2text.py` is present, location names are
added.

## How the scripts are read

1. **Decoding.** A script is the type-1 block of a scene file. It is decoded with the instruction lengths in
   `Scenes/Script VM.md`. Every jump and call target in all 964 scripts lands on an instruction start.
2. **Tracing values.** Values are traced backwards: through the value stack, locals, function parameters
   (followed to every caller), function return values and globals. Values it cannot follow are reported as
   `computed`. The trace ignores control flow inside a function, so it can list every value a local is ever
   given; for example, the Field of Intelligence exit shows 3209 next to the real 3759 / 3760.
3. **Common helpers.** `SetEncounter(rate, battlefield, group)` and `Battle(party, battlefield, x)` are recognised
   by the shape of their code.
4. **Locations.** They come from the title cards (`so2text.py`). Scenes without one get the location of the scenes
   that lead into them. Untitled scenes with many exits are world map pieces.

See also [EnemyParty/Battle Triggers.md](../../EnemyParty/Battle%20Triggers.md) and
[EnemyParty/Death Saucer.md](../../EnemyParty/Death%20Saucer.md).
