# Star Ocean 2 sound file formats (Disc 1, SCUS_944.21)

This page describes every sound file type on the disc, field by field.
`Sound Driver.md` describes how the game code loads and plays these files.

Confidence levels used below:

* **Code**: the driver code reading the field was disassembled.
* **Data**: checked against every file of that type on the disc (`tools/sound/verify_formats.py`).
* **Trace**: confirmed while the game's own driver played it (PSF engine with a register/call trace).
* **Tentative**: seen in the data, not yet confirmed in code.

All audio is PS1 SPU-ADPCM. No Sony containers (VAB, SEQ, VAG) are used.
VGMTrans' "TriAcePS1" reader handles the same family of formats. Its event table differs from the game's in a few places (listed at the end).

## Which files hold what

| Files | Type | Section |
|---|---|---|
| 8 | Resident instrument set, 38 instruments, loaded to SPU RAM once at startup | [Instrument set](#instrument-set) |
| 9 | Sound-effect script table, registered with the driver at startup | [File 9](#file-9-sound-effect-table) |
| 2436 | Alternative resident set (slot class 0): 9 instruments in banks 0, 19, 22 - 25 | [Instrument set](#instrument-set) |
| 2437, 2438 | Extra sets (slot class 2): bank 26 (2 instruments) and banks 21, 22, 24, 27 - 29 (8 instruments). Song 2730 needs them | [Instrument set](#instrument-set) |
| 2637 - 2734 | **Songs**: compressed sequence + the song's own instrument set | [Song file](#song-file) |
| 1969 - 1977 | Battle songs (same data as songs in the 2600s, stored next to the battle files) | [Song file](#song-file) |
| 4190, 4327, 4331 | Copies of songs 2698 (4190) and 2697 (4327, 4331), each in a group of four files with 4188 - 4191, 4325 - 4328, 4329 - 4332 | [Song file](#song-file) |
| 22 - 2636 (1354 files) | One-note sound effects and voices: a tiny event script + a one-instrument set, about 11 kHz | [Sound-effect files](#one-note-sound-effect-files-22---2636) |
| 262 - 533 | Sound-effect / voice sets with a trigger table | [SFX sets](#sound-effect-sets-262---533) |
| 4504, 4508, 4509 | Larger files that contain a one-note sound-effect block (as in 22 - 2636) with one very long sample (bank 9, about 22 kHz) | [Sound-effect files](#one-note-sound-effect-files-22---2636) |

There are 98 unique songs. `song_list.csv` maps file numbers to titles (from the PSF rip) and lists the duplicates.

## Song file

Example: 2706, "Come on Bunny".

```
+0x000  u32  offset of the instrument set from the start of the file      (Code: 0x8004b2b4)
+0x004  SLZ  compressed sequence (header "SLZ", mode 1/2, sizes, data)     (Code: DecompressSLZ(…, file+4, …))
+ofs    instrument set (see below), runs to the end of the file
```

For 2706: offset = 0x644, and the SLZ data (16-byte header + 0x62E bytes) sits between +4 and the set.
In many songs the SLZ header's "next part" field is non-zero, but it only points at or next to the instrument set; the whole sequence is always in the first part (Data: all 98 decompress to exactly the size in the sequence header). Use the first word to find the set, not the SLZ sizes.
The game decompresses the sequence into a 0x4800-byte buffer, so no song sequence is larger than 18 KB.

Four songs (2646, 2649, 2656, 2678) need the zero-filled SLZ window (see `SLZ/SLZ Compression.md`).

### Sequence header (decompressed)

| Offset | Type | Contents | Confidence |
|---|---|---|---|
| 0x00 | u16 | FFFF. A track whose pattern-list offset is 0 therefore reads an empty list: offset 0 points at this FFFF | Code + Data |
| 0x02 | u16 | Sequence length − 2 (all 98 songs) | Data |
| 0x04 | u16 | ID, usually the bank number − 1 | Data, not read by the driver as far as traced |
| 0x06 | u16 | ID, usually equal to the instrument set's bank number (+8 of the set). Exceptions: 2694, 2731 - 2734 | Data |
| 0x08 | u16 | Offset of the track table (always 0x16) | Code (0x80018560) |
| 0x0A | u8 | 100 in every song | Data, use unknown |
| 0x0B | 4 bytes | Label, usually the lead instrument: ASCII ("Harp", "Trum", "EP 1") or 2 Shift-JIS characters, otherwise spaces | Data, not used by the driver |
| 0x0F | u8 | Tempo in BPM (scaled by event 82). Stored to ctx+0x53 | Code |
| 0x10 | u8, u8 | Time signature (4/4 in 90 songs, also 3/4, 6/4, 5/8, 8/8) | Data |
| 0x12 | u8 | 0 | Data |
| 0x13 | u8 | Reverb type (SPU reverb mode; 4 in 61 songs, 5 in 31, also 1, 2, 3) | Code: passed to SpuSetReverbModeParam |
| 0x14, 0x15 | u8, u8 | Reverb parameters (0 in every song) | Code |
| 0x16 | 32 × 6 bytes | Track table | Code + Data |

### Track table entry (6 bytes, 32 entries)

Entries 0 - 23 are the music channels. Entries 24 - 31 (the sound-effect channels) are always `01 FF 00 xx 0000`, which is empty.

| Offset | Contents | Driver field | Confidence |
|---|---|---|---|
| 0 | Flags, see below | ch+0x98 | Code + Data |
| 1 | Priority for voice stealing (lower = more important; 15 on drum tracks, 16 and up on others) | ch+0xE3 | Code (0x80017e58) |
| 2 | Transpose in semitones (s8; 0, −1 or −2 in the data). Added to the key for both region choice and pitch, so it acts exactly like playing a different key | ch+0xBC | Code (0x8001727c, 0x800174d4) + Trace |
| 3 | Start delay in ticks (0 - 4) | ch+0xBA (stored +1) | Code |
| 4 | u16 offset of the pattern list (0 = no data) | ch+0x9C | Code |

Track flags:

| Bit | Channel flag | Meaning | Confidence |
|---|---|---|---|
| 0x01 | 0x2 | Note-on is skipped (the track never keys a voice). In the data it only appears on empty tracks | Code |
| 0x02 | 0x40000 | Pan follows the key: pan = (key − 32) × 2, clamped to 0 - 127 | Code (0x80017b00) |
| 0x40 | 0x1000 | "Drum map" mode: the region chosen for a note replaces the key, gate and pan with region bytes 15, 16, 17, and same-key notes never tie | Code (0x8001727c, 0x80017e58); no song uses it with data |
| 0x80 | 0x4 | Ignore transpose (used on the drum tracks) | Code (0x800174d4) |

### Pattern list

A list of u16 pattern offsets (from the start of the sequence), ending with FFFF.
Patterns are shared and reused: 2706 track 0 has 29 entries using 13 different patterns.
Most patterns are one bar long (192 ticks in 4/4).

### Events

Every pattern is a stream of events ending with 0x80.
A tick is 1/48 of a quarter note.
Almost every event carries a **delta** as its second byte: the number of ticks to wait before reading the next event of this channel.
A delta of 0 means the next event runs in the same tick.

All 98 songs parse from start to end with the lengths below. Each 0x8D has a matching 0x8E (678 each).

#### Notes (first byte 0x00 - 0x7F)

```
key, delta, [gate], [velocity]
```

* `key`: MIDI-style note number.
* `gate`: how many ticks the note is held before key-off. It is omitted when event 9E has set a fixed gate. A gate of 0 would never expire (no song uses it).
* `velocity`: 1 - 127. It is omitted when 9E has set a fixed velocity.

The gate byte comes **before** the velocity byte (Code: 0x80015ec4 stores byte 2 → voice gate, byte 3 → voice velocity).

**Ties.** A note does not always start a new voice. The note is tied when both of these hold:
* the channel already has a keyed voice on the same key that is not being held by the sustain pedal;
* the channel had at least one keyed voice before this tick (ch+0xAC, which counts the channel's keyed voices, is updated at the end of each tick).

Then only that voice's gate is reset to the new note's gate. There is no new key-on, and the velocity stays the old one (Code: 0x80017e58).
So a run of same-key notes whose gates overlap the next note sounds as one long note.
Two identical notes in the same tick on a channel that was silent both sound.

#### Commands (0x80 - 0x9E)

Lengths include the command byte.
"d" is the delta byte.
Commands 0x9F - 0xFF are not handled (the driver's jump table only covers 0x80 - 0x9E) and do not occur.

| Op | Len | Bytes | Meaning | Channel field written |
|---|---|---|---|---|
| 80 | 1 | | End of pattern. Moves to the next pattern in the list; at FFFF the channel stops. When all 24 music channels have stopped, the song ends. Also resets the fixed gate/velocity of 9E | +0xB4 index, +0xEB = 4 |
| 81 | 3 | d, p | Set priority (same meaning as track entry byte 1) | +0xE3 |
| 82 | 3 | d, s | Tempo scale (global): BPM = base + base × s / 64 for s ≥ 0, or base + base × s / 128 for s < 0 (rounded down), at most 240. The timer is reprogrammed at once. Used in 21 songs, mostly s = −2 … −16 for slow-downs | ctx+0x5A |
| 83 | 4 | d, prog, bank | Program change: finds the instrument whose first two bytes are (prog, bank) and loads its ADSR | +0xB8, +0xA4, +0xCC, +0xCE |
| 84 | 3 | d, s8 | Pitch bend (× bend range, in 1/64 semitone units after scaling) | +0xD0 |
| 85 | 3 | d, v | Volume | +0xD8 |
| 86 | 3 | d, v | Expression (the most used command, for swells) | +0xD9 |
| 87 | 3 | d, v | Pan (64 = centre). Copied into a voice at key-on, so it only affects **following** notes; sounding notes keep their pan | +0xDF |
| 88 | 3 | d, v | Depth of the channel LFO (rate is set by 94). Resets the LFO phase when it was 0 | +0xD2 |
| 89 | 3 | d, v | Sustain pedal: non-zero holds notes past their gate; 0 releases the held voices | flag 0x100 |
| 8A | 3 | d, v | Reverb depth (v << 8 to both sides), global | ctx+0x78, +0x7A |
| 8B, 8C | 1 | | No operation | |
| 8D | 1 | | Loop start. Saves the position and pattern index (loops can span patterns) | +0xA8, +0xC0, +0xC2 = 0xFF |
| 8E | 2 | n | Loop end. n = number of passes; **0 = loop forever** (the song loop: 662 of 678 loops use 0) | +0xC2 |
| 8F | 2 | d | Rest | |
| 90 | 3 | d, v | Reverb on/off for this channel's voices | flag 0x20 |
| 91 | 3 | d, v | Reverb phase: bit 0 inverts the left reverb depth, bit 1 the right (ctx+0x7C/0x7D, applied in 0x800150c8). Not used by any song | ctx+0x7C, +0x7D |
| 92 | 3 | d, v | Phase inversion: v = 1 negates the left volume, 2 the right, 3 both, 0 neither (the PS1 SPU plays negative volume phase-inverted, a pseudo-surround trick). Ignored in mono mode. Used in 58 songs | flags 0x80, 0x40 |
| 93 | 3 | d, v | Vibrato on/off | flag 0x10 |
| 94 | 5 | d, delay, depth, rate | Vibrato/LFO parameters | +0xDC, +0xDD, +0xDE |
| 95 | 3 | d, s8 | Detune in 1/64 semitones | +0xD4 |
| 96 | 3 | d, v | Pitch-bend range in semitones (default 12) | +0xD3 |
| 97 | 6 | d, u16, u16 | Override ADSR1 and ADSR2 | +0xCC, +0xCE |
| 98, 9C, 9D | 1 | | No operation | |
| 99 | 3 | d, v | Random detune on: every note gets a random fine-pitch offset of −3 … +3 / 64 semitone (ch+0xD7, from the driver's random generator 0x800182c0). The offset applies to the whole channel, like the detune event | flag 0x4000 |
| 9A | 3 | d, v | Echo on: copies the whole channel to the lowest free channel (0x80016b28). The copy starts at this event and plays the same events with its own delay, transpose, detune, volume and pan from 9B. When a copy meets 9A with v = 0 it stops; the original ignores it. Used in 67 songs | flag 0x8000 on the copy |
| 9B | 7 | d, delay, transpose, detune, volume, pan | Echo parameters. Delay is added to the copy's first wait (so the copy runs delay − 1 ticks behind, or level with the original when delta + delay = 0). Transpose is added to the copy's transpose (often 0 or 12), detune is in 1/64 semitones (e.g. −4), and volume and pan replace the copy's own | +0xE4 - +0xE8 |
| 9E | 3 | gate, vel | Fixed gate and velocity for the following notes; 0 means "read it from each note". **No delta byte** | +0xEF, +0xEE, +0xEB |

Event 9E changes the note length.

| 9E gate | 9E vel | Note bytes |
|---|---|---|
| 0 | 0 | key, delta, gate, velocity (4 bytes; this is the state at every pattern start) |
| 0 | ≠0 | key, delta, gate (3) |
| ≠0 | 0 | key, delta, velocity (3) |
| ≠0 | ≠0 | key, delta (2) |

Example, the start of 2706 track 0 (`tools/sound/seqdump.py`):

```
pattern 0: 8A reverb_depth 100, 90 reverb on, 83 program 1 bank 0, 85 volume 100, 87 pan 70, 86 expression 127, 80
pattern 1: 8F rest 192, 80                                   (one bar of silence)
pattern 2: 8D loop start
           note 64 delta 24 gate 12 vel 120
           note 67 delta 24 gate 12 vel 118
           note 72 delta 24 gate 12 vel 118 …                 80 at t = 192
```

## Instrument set

Used by song files (at the offset in their first word), files 8 and 2436 - 2438 (at 0), and the one-note sound-effect files (at 0x1C).

```
+0x00  u32  size of the whole set (header + instruments + samples)
+0x04  u16  size of the header + instrument section; samples start here
+0x06  u8   0x14 (the region size, 20)
+0x07  u8   SPU RAM slot class: 0 = resident (files 8, 2436), 1 = song bank, 2 = extra bank (2437, 2438)
+0x08  u32  set number (2706: 0x47 = 71; file 8: 1; 2436 - 2438: 95 - 97). Not the instruments' bank byte
+0x0C  instruments …
       FF FF FF FF
+isz   ADPCM sample data, starting with 16 zero bytes (a silent block)
```

The driver uses size − isz as the number of sample bytes to send to SPU RAM, and byte 7 to choose the SPU RAM area (Code: 0x80018ff4, see `Sound Driver.md`).
All 98 song sets have byte 7 = 1, and their instrument sections end exactly at isz − 4 with FFFFFFFF (Data).
Song instruments mostly use instrument bank 0 (so the same (program, bank) numbers occur in many songs); file 8 uses banks 0, 1, 2 and 8.
When file 8 and a song set both define a (program, bank), file 8's is used, because its slot is searched first.

### Instrument (8 bytes + 20 per region)

| Offset | Contents | Confidence |
|---|---|---|
| 0 | Program number | Code: u16 at +0 is compared with (prog \| bank << 8) from event 83 |
| 1 | Bank number | Code |
| 2 | u16 ADSR1 (SPU register format, see [Envelope](#envelope-adsr)) | Code + Trace (0x053E written to voice register +8) |
| 4 | u16 ADSR2 | Code + Trace (0x5003 written to +0xA) |
| 6 | 0 in every set | Data |
| 7 | Number of regions | Code (0x80017498) |

### Region (20 bytes)

| Offset | Contents | Confidence |
|---|---|---|
| 0, 1 | Key range low, high | Code (0x8001727c) |
| 2, 3 | Velocity range low, high | Code |
| 4 | u32 sample start, from the start of the sample data | Code + Trace (SPU address = slot base + this) |
| 8 | u32 loop start, from the start of the sample data. The driver does not write the SPU loop-address register; the loop point comes from the loop-start flag in the ADPCM data, which is at exactly this offset in all 486 looping regions | Code + Data |
| 0x0C | Volume, linear: 127 = unity. Some regions are louder (52 of 736 regions are above 127, up to 192) | Code (0x80017884) + Data |
| 0x0D | s8 coarse tune. Pitch-table index = key + transpose + this | Code |
| 0x0E | s8 fine tune, 1/64 semitone | Code |
| 0x0F | Drum-map key (used only with track flag 0x40) | Code; 0 in all song data |
| 0x10 | Drum-map gate | Code; 0 in all song data |
| 0x11 | Drum-map pan (used only with track flag 0x40; otherwise the voice pan is the channel pan at key-on) | Code (0x800173a0); 64 in all song data |
| 0x12, 0x13 | 0 | Data |

The old note "u8 at 15, u32 0x4000 at 16" read the same bytes `00 00 40 00 00` with different field boundaries.

When loaded, each region's sample and loop offsets have the SPU base address of the slot added to them (Code: 0x800196f8).
No two regions of an instrument overlap in both key and velocity range (Data), so "the first region that matches" is also "the only one".

#### Samples

The sample of a region runs from its start offset to the first ADPCM block with the end flag (bit 0).
If that block also has the repeat flag (bit 1), the sample loops back to the block with the loop-start flag (bit 2); otherwise it plays once.
Of the 736 regions in files 8, 2436 - 2438 and the 98 songs, 486 loop and 250 play once (Data).
At SPU pitch 0x1000 a sample plays at 44100 Hz.

#### Pitch

The driver has an 84-entry pitch table at **0x8002A9B4** in SCUS_944.21.
It holds SPU pitch values (0x1000 = 44100 Hz) one semitone apart, from 0x0085 (index 0) to 0x3F34 (index 83).

* The region is chosen with key + transpose (Code: 0x8001727c), then index = key + transpose + region coarse tune.
* The index is folded into 0 - 83 by whole octaves, so very low and very high keys wrap around by an octave.
* Near the top (index 83 plus a fine offset) the driver interpolates with the word after the table, which is not part of it. This is probably why one note in song 1973 (track 12, key 88) plays at SPU pitch 0x215D instead of about 0x3F34 (Trace).
* Table[59] = 0x0FCD, which is 0.988 × 0x1000 (−22 cents). The playing rate equals the recorded rate when key + coarse = 59, so **root key = 59 − coarse tune, 22 cents flat**. This is where VGMTrans' unexplained −22 cent correction comes from.
* Fine tune, detune (95) and pitch bend (84 × 96) are in 1/64 semitone units. They are interpolated linearly between neighbouring table entries.
* If the result is 0x4000 or more, it is halved until it fits (SPU limit).

Example (Trace): the first note of 2706 on voice 3 sends pitch 0x09F4 = table[47] to SPU register 0x1C34.

#### Volume

All factors are linear:

* Voice volume = velocity × region volume × channel volume × 96 / 128. The last factor is a 32-entry table at ctx+0x150C indexed by key / 4, which start-up fills with 96 for every key.
* Channel volume = volume (85) × expression (86) × two more 0 - 127 factors × the global music volume.

Left and right are then split linearly with the pan: right = pan, left = 127 − pan (see `Sound Driver.md`).

Vibrato (events 93/94) is per voice: after `delay` ticks the depth ramps up by 1 + depth/32 per tick, and the phase advances by `rate` per tick through a 64-step sine table (0x8002AA8C, peak 256). The pitch offset is sine × current depth / 32768 of a semitone, so depth 128 = ±1 semitone. Typical values (delay 48, depth 16 - 25, rate 4) give ±12 - 20 cents, one cycle every 16 ticks (about 6 Hz at 120 BPM).

#### Envelope (ADSR)

ADSR1 and ADSR2 are the SPU's own envelope registers. The driver copies them unchanged (event 97 can replace them per channel).
The hardware steps the level (0 - 0x7FFF) at 44100 Hz as described in psx-spx ("SPU Volume and ADSR Generator").

| Register | Bits | Field |
|---|---|---|
| ADSR1 | 15 | Attack mode (0 linear, 1 exponential) |
| | 14 - 10 | Attack shift (0 fastest - 31 slowest) |
| | 9 - 8 | Attack step (+7, +6, +5, +4) |
| | 7 - 4 | Decay shift (exponential, step −8) |
| | 3 - 0 | Sustain level: (n + 1) × 0x800 |
| ADSR2 | 15 | Sustain mode (0 linear, 1 exponential) |
| | 14 | Sustain direction (0 rise, 1 fall) |
| | 13 - 8 | Sustain shift |
| | 7 - 6 | Sustain step (+7 … +4, or −8 … −5) |
| | 5 | Release mode (0 linear, 1 exponential) |
| | 4 - 0 | Release shift (step −8) |

The most common pair, 0x053E / 0x5003, means:

* instant attack;
* fast decay to 0x7800 (−0.6 dB);
* then a linear fall to silence over about 3 seconds while the note is held;
* a release of about 0.4 ms.

So most notes end almost at once at key-off, and their length is set by the gate.

## File 9: sound-effect table

Registered with `drv_register` (0x80014508) at the title screen. The format is tentative.

```
+0x0000  u32  offset of part 2 (0x159C)
+0x0004  part 1: u16 table of offsets (from +4) to event scripts, then the scripts.
         The scripts use the same event language as songs, e.g. "83 00 47 00" (program 0x47) followed by notes
+0x159C  part 2: u16 offset table (0xC0 bytes), then 12-byte sound-effect entries:
         +2 volume?, +3 0x40 (pan?), +4 u16 script number in part 1, +7 3 (priority?)
```

The driver keeps `ctx+0x38 = file + 4` (part 1) and `ctx+0x3C = file + part-2 offset`.
Sound effects play on channels 24 - 31 with the same interpreter as music.
The sound-effect play function has not been traced in detail yet.

The PSF rip's driver stub registers file **10**, not 9. File 10's first part looks like image data, so this is probably a file-numbering difference in the rip; it does not affect music.

## One-note sound-effect files (22 - 2636)

1354 files (Data: all of them) have this layout:

```
+0x00  u32  0x1C, offset of the instrument set
+0x04  u32  0x80000004
+0x08  u32  0x14, length of the entry below
+0x0C  4 bytes  entry: id (0x4E in file 22, 0x4F in 23, …), 00, 01, 0x38
+0x10  event script in the song event language:
       83 00 prog bank      program change (always the set's only instrument)
       3C delta gate 7F     one note: key 60, velocity 127, delta = gate + 1 (gate is probably the sample length in ticks)
       80 00 00 00          end, padding
+0x1C  instrument set with one instrument (slot class 0)
```

All regions use coarse tune −24, so key 60 plays at pitch-table index 36 = 0x03F3, about 10.9 kHz.
The id byte and the 0x38 probably tie into the file 9 sound-effect table. Not confirmed.

Files 4504, 4508 and 4509 hold the same kind of block further in (at 0x24, 0x104 and 0xE4), each with one long sample in bank 9 (about 22 kHz). What the data before the block is has not been looked at.

## Sound-effect sets (262 - 533)

Tentative.

* At 0x18 there is a table of u16 offsets. Negative values such as 0xFFF6 and 0xFFF2 occur, and 0x8000 ends the table.
* Then come 20-byte trigger records (note 0x3C etc.).
* Then the ADPCM samples.

Every sound-effect and voice region uses coarse tune −24, which gives about 11 kHz playback.

## Differences from VGMTrans' TriAcePS1 reader

* Regions are 20 bytes (VGMTrans: 24).
* Note bytes are key, delta, **gate, velocity** (in that order).
* Command 80 resets the fixed gate/velocity of 9E (a pattern always starts with 4-byte notes).
* 89 is the sustain pedal (VGMTrans agrees). 8A is reverb depth, 90 is reverb on/off, 93/94 are vibrato on/parameters, 95 is detune, 9A/9B are echo, 92 is phase inversion, 99 is random detune, 82 is a tempo scale (not a BPM offset).
* 8E with n = 0 loops forever.
