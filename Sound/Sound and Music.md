# Star Ocean 2 sound and music (Disc 1)

All audio is PS1 SPU-ADPCM (16-byte blocks: byte 0 = filter << 4 | shift, byte 1 = flags, 14 bytes of 4-bit samples).
Block flags: bit 0 = end of sample, bit 1 = repeat (loop), bit 2 = loop start.
No standard Sony containers (VAB / SEQ / VAG) are used; tri-Ace uses its own sequence and instrument-set formats.

The format is the one VGMTrans calls **TriAcePS1** (its code credits "Sound Tester 774"'s so2mml write-up).
SO2 differs in places, for example 20-byte regions and the note byte order; see the end of `Sound File Formats.md`.

## Pages

* `Sound File Formats.md`: every sound file type, field by field (song files, sequences and events, instrument sets, envelopes, sound-effect files, file 9).
* `Sound Driver.md`: step by step, how the game loads a song and plays it, down to the SPU registers.
* `MIDI Export.md`: the driver-accurate MIDI and SoundFont export, and how both were checked against the game.

## Where things are

| Files | Contents |
|---|---|
| 8 | Resident instrument set (38 instruments) used by most songs |
| 9 | Sound-effect script table, registered with the driver at the title screen |
| 2436 | Alternative resident set (9 instruments, banks 0, 19, 22 - 25) |
| 2437, 2438 | Extra sets (banks 21, 22, 24, 26 - 29), used by song 2730 |
| 22 - 2636 (1354 files) | One-note sound effects and voices: a tiny event script + a one-instrument set, about 11 kHz |
| 262 - 533 | Sound-effect / voice sets: a trigger table, then samples |
| 2637 - 2734 | **Songs**: SLZ-compressed sequence + the song's own instrument set |
| 1969 - 1977 | Battle themes (duplicates of 2657, 2683 - 2691, kept next to the battle data) |
| 4190, 4327, 4331 | Copies of 2698 (4190) and 2697 (4327, 4331), each in a group of four files with an overlay |
| 4504, 4508, 4509 | Contain a one-note sound-effect block with one very long sample (bank 9, about 22 kHz), probably for the ending / credits |

There are 98 unique songs (94 + 4 whose sequences use the zero-filled SLZ window, see below).

* 91 of them match the tracks of the PSF rip by Neill Corlett, CaitSith2 and Zoopd (soss-psf), which gives their official titles: see `song_list.csv`.
* The rip's notes say the long-standing "missing instruments" problem was missing sample data in **file 8**, which matches the resident set found here.
* Songs not in the rip: 2726, 2727, 2728, 2731, 2732, 2733, 2734.
  * 2728 is 2696 with the intro loop (four passes in 2696) changed to an endless loop: a vamp that plays until the game switches songs.

The PSF tracks load the song file at 0x80100000 (the PSF data starts at 0x800EF000). Their driver stub is described in `Sound Driver.md`.

## Main findings

* A song file starts with the **offset of its instrument set**; the SLZ-compressed sequence follows at +4.
* The sequence is 24 tracks of patterns in a byte-code event language, at 48 ticks per quarter note.
  Notes are key, delta, **gate, velocity**. Every event in `Sound File Formats.md` is identified, including:
  * echo (9A/9B): a delayed, transposed, detuned copy of a channel, used in 67 songs;
  * tempo scale (82);
  * phase inversion (92) and random detune (99).
* Same-key notes whose gates overlap are **tied** into one note.
* The track transpose changes which sample region is chosen as well as the pitch.
* The driver has 24 voices with priority-based stealing. A few songs hit the limit (2697 drops 17 notes per pass).
* The driver plays about **1.6 % faster** than its written tempo: its timer formula assumes a 33.3 MHz clock, but the counter runs at 33.8688 MHz / 8. This is the same on NTSC and PAL consoles.
* The pitch table is 21.7 cents flat at its centre, which explains the unexplained −22 cent correction in VGMTrans.
* Volume is linear throughout: velocity × region volume × volume × expression.
* Song 2730 uses programs from 2437 / 2438, which the PSF rip does not load. 337 of its notes are silent in the PSF and in renders made from it.

## Audio, MIDI and SoundFonts

* **Real-driver renders:** the 91 songs from the PSF rip, rendered with the game's own sound driver (the rip's driver stub plus Audacious' open-source PSF engine, which emulates the BIOS calls itself). Length from the rip's tags plus a 10 second fade. These are the reference versions (except for 2730, see above).
* **MIDI + SF2:** all 98 songs as MIDI files, each with a SoundFont of the instruments it uses, from `tools/sound/so2midi.py --sf2` (see `MIDI Export.md`). Any SoundFont player (FluidSynth, a DAW sampler, foobar2000 with a MIDI plug-in) plays them with the game's samples.
* **The 7 songs not in the rip** are rendered from MIDI + SF2 with FluidSynth (console tempo, two loop passes, 2728 with twelve). These replace the earlier rough previews.

`tools/sound/psftrace/main.cc` is the small command-line renderer and tracer. It is built against Audacious' `src/psf` sources (eng_psf.cc, corlett.cc, psx.cc, psx_hw.cc, peops/spu.cc, peops2/*.cc, eng_psf2.cc, eng_spx.cc) with zlib, using the stub headers in `libaudcore/`. The peops SPU code is GPL.

## Tools (`tools/sound`)

| Tool | What it does |
|---|---|
| `so2midi.py` | Song → MIDI, by emulating the driver tick by tick; `--sf2` also writes the soundbank |
| `so2sf2.py` | Instrument sets → SoundFont 2 (also works on its own, for example for sound-effect files) |
| `seqdump.py` | Prints a decompressed sequence as text, event by event |
| `verify_formats.py` | Checks the documented formats against all 98 songs |
| `verify_midi.py` | Compares `so2midi.py`'s key-ons with a `psftrace` trace of the game's driver |
| `sf2_note_test.py` | Plays single notes through the game's driver and through the SF2, and compares them |
| `psftrace/` | PSF renderer with SPU-register and call tracing (patch for Audacious' PSF engine) |
| `audio/` | the sample extractor, the PSF render scripts and the first (superseded) MIDI converter; see `tools/sound/audio/README.md` |

## Samples

`tools/sound/audio/extract_audio.py` exports every ADPCM sample, split at end flags:

* sfx_and_voices_11025Hz: 432 samples
* music_instruments_44100Hz: 151 samples (at their root key)
* long_samples_4504-4509_22050Hz: 5 samples

The SF2 files now carry the music samples with their loops, tuning and envelopes, so for music the SoundFonts are the better source.

## SLZ: back-references before the start

Four songs (2646, 2649, 2656, 2678) only decompress if the LZSS window starts zero-filled:
a back-reference that points before the start of the output produces 0x00 bytes, and a distance of 0 means 4096.
`tools/slz/slzx.c` and `so2sf2.py` do this. The decompressed sizes match the sizes in the PSF rip exactly.

In song files the SLZ header's "next part" field is often non-zero, but it only points at or next to the instrument set; the whole sequence is in the first part.

## Music in the code

The main game overlay (3100) loads song 2706 ("Come on Bunny") by file number in three places: 0x8004e334, 0x8004fa30 and 0x80055b7c.

* Two of them call 0x80053a24 (request song by file number) and then the fade function 0x8001a7e4.
* They run only when bit 6 of byte +1 of the structure pointed to by 0x80075704 is set.
* Whether that flag means the bunny race or riding a bunny is not confirmed yet.

For timing events to the music:

* ctx+0x7E counts loop-backs of the song;
* ctx+0x80 / +0x82 hold the current pattern and tick of channel 0.

The full load and play path is in `Sound Driver.md`.
