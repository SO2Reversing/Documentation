# Star Ocean 2 sound driver: how a song is loaded and played

This page follows one song, 2706 "Come on Bunny", from the CD to the SPU registers.
The file formats are in `Sound File Formats.md`.
`tools/sound/so2midi.py` reproduces sections 4 - 9 step for step and was checked against the real driver (see `MIDI Export.md`): 161,401 of 161,407 key-ons match on time and voice number across 87 songs.

All addresses are in SCUS_944.21 (loaded at 0x80010000) unless an overlay is named.
"ctx" is the driver's work area. Its pointer is kept at 0x8002B6E0; the PSF rip puts it at 0x800C0000.
Labels marked * are new names (the July 2023 Ghidra database has none, or has a wrong one).

The sequence and voice handling was read from the disassembly.
Steps marked **(trace)** were also checked by running the unmodified game code in the Audacious PSF engine with a call/register trace (`tools/sound/psftrace`).

## Overview

```
CD file 2706 ──► RAM buffer ──► LoadInstrSet ──► SPU RAM 0x12000 (samples, DMA)
                     │                       └─► instrument table in ctx (RAM)
                     └─► DecompressSLZ ──► 0x4800-byte sequence buffer
                                                │
PlaySeq ─► 24 music channels (ctx+0x98, 0x58 bytes each) ◄── root counter 2 IRQ ≈ 0.81 × BPM per second
                │  one "tick" = 1/48 quarter note
                ▼
          event interpreter (notes, program, volume …)
                ▼
          24 SPU voices (ctx+0xB98, 0x38 bytes each)
                ▼
          SpuSetVoiceAttr (pitch, volume, start address, ADSR) ─► SpuSetKey (key on/off)
```

## 1. Driver start-up (once, at boot / title)

| Step | Address | What it does |
|---|---|---|
| 1 | 0x80014954 `drv_init(ctx)`* | `SpuInitMalloc`, `SsUtReverbOff`, SPU streaming init (0x8001454c), mute on, transfer mode 0 |
| 2 | 0x80014b94 | Sets up the 12 SPU RAM slots (table below) and the voice/channel structures |
| 3 | 0x80015000 | Reverb setup |
| 4 | 0x80014954 | Tick timer: `ResetRCnt(RCntCNT2)`, `OpenEvent(0xF2000002, 2, RCntMdINTR, 0x80014524)`, `EnableEvent`, timer rate (0x80015188), `StartRCnt`, mute off |
| 5 | 0x80015120 `drv_init2`* | `SpuSetCommonAttr` (master volume) |
| 6 | 0x80018ff4 `LoadInstrSet(ctx, file 8, cb, arg)`* | Uploads the resident instrument set, file 8, to SPU RAM 0x1010 (slot 6) |
| 7 | 0x80014508 `drv_register(ctx, data)`* | Registers file 9, the sound-effect table: ctx+0x38 = data + 4, ctx+0x3C = data + *(u32*)data |

The title screen overlay (OVR1, around 0x80041f90) does steps 6 and 7.
It reads files 8 and 9 into one buffer and calls `LoadInstrSet`.
It polls `drv_busy` (0x80018f04) until the upload has finished, then decompresses file 9 (found at buffer + size of file 8) and registers it.

**(trace)** File 8: 0xF980 bytes are written to SPU RAM 0x1010.

### SPU RAM slots

Each slot has a 0x30-byte record at ctx+0x12CC + slot × 0x30:

* +0: write pointer into the RAM instrument table
* +4: table start
* +8: next free SPU address
* +0xC: SPU base address

| Slot | SPU address | Used for |
|---|---|---|
| 6 | 0x01010 | Resident bank (instrument set byte 7 = 0: file 8, or 2436) |
| 7 | 0x12000 | Song bank (byte 7 = 1, every song). Sets with byte 7 = 2 (2437, 2438) also use slot 7 but are placed at 0x34000 |
| 4 | 0x28000 | Other banks / sound effects |
| 5 | 0x2D800 | Other banks / sound effects |
| 0 | 0x33000 | Other banks / sound effects |
| 1 | 0x42400 | Other banks / sound effects |
| 2 | 0x51800 | Other banks / sound effects |
| 3 | 0x60C00 | Other banks / sound effects |
| 8 - 11 | 0x70000 - 0x70300 | Small one-shot sets (an instrument found here is used once, then its entry is marked FFFF) |

`LoadInstrSet` picks slot = byte 7 + 6.
When the new data passes one of the bases 0x28000, 0x2D800, 0x33000, 0x42400, 0x51800 or 0x60C00, the "loaded" flag of the slot it overwrites is cleared (ctx+0x1574 - 0x157A).

## 2. Asking for a song (main game, OVR2)

| Step | Address (OVR2) | What it does |
|---|---|---|
| 1 | game code | e.g. the bunny scene: `0x80053a24(0xA92)` (0xA92 = 2706), then `fade(ctx, 0x3C)` (0x8001a7e4) |
| 2 | 0x80053a24 `RequestMusic(file)`* | Frees the previous song buffer and stores the file number at 0x800762EC. Allocates `GetFileSizeFromTable(file)` bytes (pointer at 0x800762E8). Starts an asynchronous CD read (0x8004310c); 0x800762E4 is the done flag |
| 3 | 0x80053c34, every frame | When the read is done: `StopMusic` on the current song (0x8001a650: sets ctx+0x0C = 1). Stores the buffer in 0x80075738, then calls 0x8004b2b4 |
| 4 | 0x8004b2b4 `PrepareSong`* | `StopMusic` again, then `LoadInstrSet(ctx, file + *(u32*)file, 0, 0)` and `DecompressSLZ(…, file + 4, seqbuf, 0)`. The sequence buffer is 0x4800 bytes, allocated at 0x80048f48 |
| 5 | 0x80053cb4, every frame | When `drv_busy(ctx)` = 0: `PlaySeq(ctx, seqbuf)` (0x8001a5d8). Then it stores the song number at *(0x80075710)+0x1C, sets 0x80075744 = 1, and frees the CD buffer (the sequence and samples are no longer needed in main RAM) |

The bunny call sites (0x8004e334, 0x8004fa30, 0x80055b7c in OVR2) run only when bit 6 of byte +1 of the structure at *(0x80075704) is set.
Whether that bit means "bunny race" or "riding a bunny" is not confirmed.

The PSF rip's stub (at 0x800E0038, replacing the jump to `main` at 0x800100A8) does the same with fixed addresses:

1. `drv_init(0x800C0000)`, then `drv_init2`.
2. File 8 → `LoadInstrSet`.
3. `drv_register`.
4. The song's set → `LoadInstrSet`.
5. `DecompressSLZ` to 0x800C8000.
6. `fade(ctx, 0xF0)`, then `PlaySeq`.

## 3. LoadInstrSet: instruments into the RAM table, samples into SPU RAM

`LoadInstrSet(ctx, set, callback, arg)` (0x80018ff4):

1. Saves the callback (0x8002B6D8) and its argument (0x8002B6DC).
2. Sample bytes = *(u32)set − *(u16)(set + 4). Slot = set[7] + 6 (see the table above).
3. 0x800196f8 copies the instruments into the slot's RAM table:
   * the 8-byte instrument header (2 words) is copied as is;
   * each 20-byte region (5 words) is copied with the slot's current SPU address added to its sample and loop offsets.
   The table ends with −1.
4. Sets busy (ctx+0x10DC = 1) and calls `SpuSetTransferStartAddr(slot address)`.
5. Calls `SpuWrite(set + isz, sample bytes)` (0x8001d990). Ghidra calls this "SpuRead", but it is the write: SPUCNT is set to DMA-write mode, 0x8020. The DMA runs in the background.
6. When the transfer is done, the busy flag is cleared and the callback is called (the PSF stub's callback just sets a flag it waits on).
   The tick handler also clears the flag after 192 slow steps, as a time-out.
   `drv_busy` (0x80018f04) reports ctx+0x10DC / 0x10DD / 0x10DE.

**(trace)** For 2706 the set at file + 0x644 sends 0xD680 bytes to SPU 0x12000.

## 4. PlaySeq: starting the song

`PlaySeq(ctx, seq)` (0x8001a5d8):

1. `DisableEvent` (the timer IRQ cannot run while the song is set up).
2. Resets all channels (0x80018328) and keys all voices off.
3. ctx+0x30 = ctx+0x34 = seq.
4. Song start, 0x80018560:
   * Reverb type and parameters from seq[0x13 - 0x15] → `SpuSetReverbModeParam` / `SpuSetReverb` (0x80015040); reverb depth (0x800150c8).
   * Tempo seq[0x0F] → ctx+0x53. Music volumes ctx+0x62, 0x6A, 0x72 = 0x7F.
   * Timer reprogrammed for the tempo (0x80015188, section 5).
   * For each of the 24 track entries at seq + u16 seq[8]: flags → channel flags, priority, transpose, start delay + 1 → wait counter.
     The pattern-list pointer is set and the first pattern loaded (0x80018258). If the list is empty, the channel is inactive.
   * Channel defaults (0x80018780): volume and expression 0x7F, pan 0x40, note length mode 4 (gate and velocity in every note), bend range 12.
5. ctx+0x40 |= 1 (playing), `EnableEvent`.

## 5. The timer: when a tick happens

Root counter 2 counts the system clock / 8 = 4.2336 MHz and raises an IRQ when it reaches the target.

`set_tempo_timer` (0x80015188):

* BPM = seq tempo (ctx+0x53), scaled by event 82's value s (ctx+0x5A): + BPM × s / 64 if s ≥ 0, + BPM × s / 128 if s < 0.
* Then scaled the same way by a game-side value (ctx+0x12, 0 in the PSF), and capped at 240.
* If BPM < 80 it is doubled (twice if needed). The music then advances only on every 2nd or 4th IRQ, so the tempo is unchanged.
* Target = 125,000,000 / (24 × BPM) → `SetRCnt(RCntCNT2, target, RCntMdINTR)`.

**(trace)** At 126 BPM the target is 0xA177. The IRQ rate is 102.6 per second, which is 0.8129 × BPM.
Exactly 48 ticks per quarter note would be 0.8 × BPM, so the game plays about **1.6 % faster than the written tempo**.
The formula appears to assume a 33.3 MHz clock, but the counter runs at 33.8688 MHz / 8.

## 6. One tick: 0x80014524 → 0x800152d4

Every IRQ:

1. Skip everything if paused (ctx+0x87). Count IRQs (ctx+0x2C). Clear the key-on mask (ctx+0x33A0) and key-off mask (ctx+0x33A4).
2. `tick_control` (0x8001567c): handles stop (ctx+0x0C), fade and tempo-change requests.
3. A fixed-rate accumulator: ctx+0x54 += target; each time it passes 0xFE50 the "slow step" bit is set.
   This gives about 65 steps per second whatever the tempo. It drives sound effects, fades and the upload time-out.
4. The music step bit is set on every IRQ while a song plays, or every 2nd/4th IRQ for slow songs.
5. On a slow step: upload time-out, 0x80018850, and fades (0x80016ebc) for the sound-effect channels and both music fade levels.
6. On a music step: ctx+0x82++ (tick counter within the current pattern of channel 0).
7. Gate countdown (0x80015b98): for each voice that is playing with a gate other than 0, gate − 1. At 0 the voice is released (0x8001847c), unless the channel's sustain pedal (89) is down; then the gate is set back to 1 and the voice's hold counter (+0xBBC) goes up, so the note is held until the pedal is released.
8. **Sequencer** (0x80015530), section 7.
9. `SpuSetKey(SPU_OFF, key-off mask)`.
10. **Voice update** (0x80017098), section 9.
11. Streaming update (0x80014830, `SpuStTransfer`).
12. `SpuSetKey(SPU_ON, key-on mask)`.

Key-off goes out before the new voice settings, and key-on after them, so a re-used voice is fully set up before it starts.

## 7. Sequencer: 0x80015530

Which channels run depends on the step: music step → channels 0 - 23; slow step → sound-effect channels 24 - 31; both → all 32.

For each active channel:

1. Channel LFO phase += rate, modulo 0x40 (ch+0xBB, rate ch+0xDE from event 94).
2. Wait counter (ch+0xBA) − 1. When it reaches 0, the interpreter runs (0x80015c94).
   It keeps running while the new wait is 0, so all events with delta 0 happen in the same tick.
3. Bookkeeping: ch+0xAC (keyed voices of the channel) += ch+0xB0 (notes started this tick); the "changed" flags of this tick (ch+0xE9) move to ch+0xEA for the voice update.

## 8. Interpreter: 0x80015c94 (one event)

The event pointer is ch+0xA0.

**Command (≥ 0x80).** Jump table at 0x8002A914 (31 handlers for 0x80 - 0x9E; table in `Sound File Formats.md`).
Each handler stores its value in the channel and sets a "changed" bit (1 = pitch, 2 = volume, 0x10/0x20 = pan) so the voice is updated this tick.
It then stores the delta as the new wait and advances the pointer.

* **80**: next pattern (0x80018258). If the list ends, the channel goes inactive; if all 24 are inactive (0x80018228), the song is reset (0x80018328).
* **8D / 8E**: loops save and restore both the pointer and the pattern index. On channel 0 they also save/restore ctx+0x82. Every loop-back on channel 0 does ctx+0x7E++, a "song has looped" counter the game can read.

**Note (< 0x80):**

1. Key → ch+0xBD. Delta → wait.
2. **Voice allocation** (0x80017e58):
   * Tie: if the channel had keyed voices before this tick (ch+0xAC, a count that note-on raises at the end of the tick and `release_voice` lowers), and one of them is on the same key, then:
     * if that voice is not held by the sustain pedal, it is reused: only the gate is updated, with no new key-on and no new velocity;
     * if it is held, it is released and a new voice is taken.

     Drum-map channels (flag 0x1000) never tie.
   * A channel with flag 0x20000 uses its fixed voice (ch+0xC3).
   * Otherwise the next voice is taken from the free-voice ring.
     * The ring is a 25-byte FIFO at ctx+0x1530, with read pointer ctx+0x44 and write pointer ctx+0x48. It is filled with voices 0 - 23 at start-up.
     * `release_voice` (0x8001847c) appends the voice to the ring (0x8001a0e4), so voices are reused oldest-released first.
     * If the voice at the head is in use by SPU streaming (`SpuStGetVoiceStatus`), the note gets no voice.
   * If the ring is empty, the voice with the largest priority number is found (the first one, counting from voice 0). If this channel's priority (ch+0xE3) is smaller, that voice is released and taken; otherwise the note is dropped (the pointer still advances).

     A few songs hit this limit: for example 2697 drops 17 notes and steals 15 voices per pass.
3. Random values (0x800182c0, x(n+1) = x(n) + x(n−1) + 0x3711, 16 bits, result mod n), drawn only for notes that get a voice:
   * with channel flag 0x4000 (event 99), the channel fine-pitch byte ch+0xD7 = random(7) − 3;
   * a random ±2 semitone shift exists for a debug flag (ctx+0x40 bit 3) or a per-channel chance (ch+0xB7); no song sets either.

   The generator is shared with nothing else, but its state carries over between songs, so the detune values differ between plays.
4. Into the voice (ctx+0xB98 + voice × 0x38):
   * key (+0xBC3), owner channel (+0xBBF);
   * gate (+0xBC1) and velocity (+0xBC0), from the note bytes or the fixed values of event 9E;
   * a copy of the channel flags (+0xB98) and the vibrato parameters (+0xBC4 - 0xBC8).
5. The channel's "changed" bits are set to 0xF (everything). Unless the channel has the "no key-on" flag (2), the voice's bit is added to the key-on mask (ctx+0x33A0).

**Echo (event 9A, 0x80016b28).** The channel is copied, all 0x58 bytes, to the lowest inactive channel: 0 - 23 for music, 24 - 31 for sound effects. If none is free, nothing happens. The copy differs from the original in these ways:

* its pointer is still on the 9A event;
* it has flag 0x8000;
* its wait is the delta + the 9B delay;
* its transpose is += the 9B transpose;
* its detune, volume and pan are set from 9B.

If the copy has a lower number than the original, it is run for this tick at once, because the sequencer has already passed it.

The copy executes 9A again, but does not copy itself (flag 0x8000). After that it plays every following event of the original, loops included, delay − 1 ticks later. When it reaches 9A with v = 0 it switches off.

## 9. Voice update: 0x80017098 → SPU registers

For each of the 24 voices whose channel ran this step and whose "changed" bits are set:

| Bit | Function | What it computes |
|---|---|---|
| 8 | 0x8001727c, region select | Looks through the current instrument's regions (set by event 83: instrument found by (prog, bank) in the slot tables, search order 8 9 10 11 4 5 6 7 0 1 2 3). The first region with key low ≤ key + transpose ≤ key high and velocity low ≤ velocity ≤ velocity high is stored at voice+0xB9C. Drum-map channels (flag 0x1000) also take key, gate and pan from the region. If the program is not loaded, the voice is still used but stays silent |
| 1 | 0x800174d4, pitch | Index = key + transpose (unless flag 4) + region coarse tune, folded into 0 - 83. Pitch = table[index] (0x8002A9B4). Pitch bend (84 × bend range 96), detune (95) and region fine tune are added in 1/64 semitones by linear interpolation. A further multiplier is applied (ch+0xEC). The result is halved until it is below 0x4000 |
| 2 | 0x80017884 → 0x800179c4, 0x80017b00, volume and pan | Channel level = vol (+0xD8) × expr (+0xD9) × two more 0 - 127 channel factors (+0xDA, +0xDB) × music master × music levels (ctx+0x50, 0x62, 0x72). Voice level = velocity × region volume × channel level × ctx+0x150C[key/4] (a table that start-up fills with 96 for all keys). Pan is the voice pan, copied from the channel pan (event 87) at key-on, or (key − 32) × 2 with track flag 2. It is scaled around the channel's pan centre ch+0xD6 (normally 64), and split linearly: right = pan, left = 127 − pan. If ctx+0x52 = 2 (mono), pan is forced to the centre. Event 92 negates the left and/or right level (phase inversion) |
| ch+0xD2 ≠ 0 | 0x80017c10 | Channel LFO (event 88), applied to the pitch |
| voice flag 0x10 | 0x80017cf0 | Vibrato (events 93/94), per voice from key-on, every tick while keyed. A delay counter (+0xBC4) runs first; then the phase (+0xBCD) advances by the rate (+0xBC6) modulo 0x40. The current depth (+0xBCC) rises by 1 + depth/32 per tick up to the target (+0xBC5). Pitch offset = sine[phase] × current depth / 32768 semitone, interpolated between pitch-table entries |

The results go out in one `SpuSetVoiceAttr` call per voice with mask 0x60093 (VOLL | VOLR | PITCH | WDSA | ADSR1 | ADSR2):

* left/right volume (voice+0xBB0);
* pitch (voice+0xBB8);
* start address (region sample offset + slot base). The loop address register is not written: the SPU takes the loop point from the loop-start flag in the ADPCM data;
* ADSR1/ADSR2 (from the instrument, or from event 97).

After the loop, `SpuSetReverbVoice` (0x8001d600) turns reverb on for voices whose channel has event 90 on, and off for the rest.

**(trace)** First notes of 2706, IRQ step at sample 4410 (0.1 s): channels 2, 9, 10 and 11 start notes and get voices 0 - 3.

```
voice 3: SpuSetVoiceAttr mask 0x60093 → 0x1C34 pitch 0x09F4 (= table[47])
                                        0x1C30/32 volume L 0x0F4B / R 0x0708
                                        0x1C36 start 0x3AA6 (× 8 = SPU 0x1D530, inside the song bank at 0x12000)
                                        0x1C38/3A ADSR 0x053E / 0x5683
voice 0: …                              0x1C0A ADSR2 0x5003 (instrument 1 of the song set: ADSR 0x053E / 0x5003)
SpuSetKey(ON, 0x000F)                 → 0x1D88 = 0x000F, 0x1D8A = 0x0000   (voices 0 - 3 keyed on together)
```

## Useful addresses

| Address | Name | Notes |
|---|---|---|
| 0x8002B6E0 | ctx pointer | |
| 0x80014954 | drv_init* | |
| 0x80014a7c | drv_shutdown* | Stops slots 1 - 8, keys all off, stops the counter |
| 0x80015120 | drv_init2* | |
| 0x80014508 | drv_register* | File 9 |
| 0x80018ff4 | LoadInstrSet* | Ghidra: "?PlayMusic?" |
| 0x80018f04 | drv_busy* | |
| 0x8001a5d8 | PlaySeq* | Ghidra: "?PlayMusicAsync?" |
| 0x8001a650 | StopMusic* | |
| 0x8001a65c | Switch song with fade | |
| 0x8001a7e4 | fade(ctx, n)* | Fade step = 0x7800 / n |
| 0x80015188 | set_tempo_timer* | |
| 0x800152d4 | tick* | |
| 0x80015530 | sequencer* | |
| 0x80015c94 | interpret_event* | |
| 0x8002A914 | Event jump table | 0x80 - 0x9E |
| 0x80017e58 | alloc_voice* | |
| 0x8001847c | release_voice* | |
| 0x800173f8 | find_instrument* | |
| 0x80017098 | update_voices* | |
| 0x800174d4 | calc_pitch* | |
| 0x8002A9B4 | Pitch table | 84 × u16 |
| 0x8002AA8C | Sine table | 64 × s16, peak 256 (vibrato, channel LFO) |
| 0x8001727c | select_region* | key + transpose, velocity |
| 0x80017cf0 | vibrato* | |
| 0x80017c10 | channel_lfo* | |
| 0x80015b98 | gate_countdown* | |
| 0x80016b28 | echo_copy* | Event 9A |
| 0x80018804 | find_free_channel* | Lowest inactive channel in a range |
| 0x80018258 / 0x80018228 | next_pattern* / all_channels_done* | |
| 0x800180bc | release_held* | Sustain pedal up |
| 0x8001a0e4 | free_ring_push* | |
| 0x800182c0 | random* | x(n+1) = x(n) + x(n−1) + 0x3711 |
| 0x8001d990 | SpuWrite | Ghidra: "SpuRead", wrong |
| ctx+0x7E | Loop counter | +1 each time the song loops |
| ctx+0x80 / +0x82 | Pattern index / tick within it, channel 0 | Usable to sync game events to the music |

## Still open

* What bit 6 of byte +1 of *(0x80075704) means (bunny race or bunny riding).
* The sound-effect play function (it reads ctx+0x3C) and the exact file 9 entry layout.
* Whether anything changes the per-key volume table at ctx+0x150C after start-up (it is filled with 96 at 0x80014f70).
* Which slot sets with byte 7 = 2 (2437, 2438) really end up in when both are loaded, and whether loading one replaces the song's instruments in slot 7.
* 0x8001814c, called from `tick_control`, re-keys long voices whose ADSR2 sustain rate is high. When it is used has not been traced.
