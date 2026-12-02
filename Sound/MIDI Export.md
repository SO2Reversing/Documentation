# Song → MIDI + SoundFont export

Two tools in `tools/sound` turn a song into files any MIDI player can use:

* `so2midi.py` writes the song as a Standard MIDI File.
* `so2sf2.py` writes the song's instruments as a SoundFont 2 bank (.sf2).

Played together (for example `fluidsynth song.sf2 song.mid`), they give the game's notes with the game's samples, tuning, levels and envelopes.

```
python3 so2midi.py SONG OUT.mid [--sf2 OUT.sf2 --resident 8.bin [--shared 2436.bin 2437.bin 2438.bin]]
                   [--loops N] [--hw-tempo] [--vibrato bend|cc|off] [--title T] [--all-programs]
python3 so2sf2.py OUT.sf2 SET [SET ...]
```

`so2midi.py` options:

* `SONG`: a song file as stored on disc (2637 - 2734, 1969 - 1977, …). The SLZ sequence is decompressed by the tool. An already decompressed sequence also works; then `--set SONGFILE` is needed for `--sf2`.
* `--sf2`: also write the soundbank for this song. It is built in the driver's search order:
  * `--resident` (file 8) first;
  * then the song's own set;
  * then `--shared` sets, but only if the song uses a program found nowhere else (only 2730 does: banks 21 - 29 in 2437 / 2438).

  By default the bank holds only the programs the song uses. `--all-programs` puts in every program of those sets.
* `--loops N`: number of passes through the endless song loop (default 1). `loopStart` / `loopEnd` markers are always written.
* `--hw-tempo`: tempo as the console plays it, about 1.6 % faster than written (see `Sound Driver.md`, section 5). Without it the written BPM is used.
* `--vibrato`:
  * `bend` (default) writes the driver's vibrato as pitch-bend events;
  * `cc` writes GM2 vibrato controllers instead (76 rate, 77 depth, 78 delay);
  * `off` leaves vibrato out.

`so2sf2.py` converts any instrument sets. A `SET` is one of:

* a song file (the set is found through its first word);
* a file that starts with a set (8, 2436 - 2438);
* `FILE@OFFSET`, for example `22_plain.bin@0x1C` for a one-note sound-effect file.

When sets define the same program, the first one given wins.

## MIDI: how the sequence is written

`so2midi.py` does not read the events as a flat list. It steps through the sequence one tick at a time the way the game's driver does (see `Sound Driver.md`, sections 4 - 9). It records what the driver does: key-ons, key-offs, controller changes and tempo changes.
So the features that change *which* notes sound and *when* come out as the game plays them.

| Sequence / driver feature | In the MIDI file |
|---|---|
| 48 ticks per quarter note | Division 48: one MIDI tick = one driver tick |
| Notes (key, delta, gate, velocity) | Note-on at the tick the driver keys the voice; note-off when the driver releases it (gate expiry, voice steal, sustain release, song end) |
| Tied notes (same key, gates overlapping) | One longer note, as in the game |
| 24-voice limit, voice stealing by priority | Emulated: dropped notes are left out, stolen notes end early |
| Pattern lists, loops 8D/8E with a count | Played out in full |
| Endless song loop (8E 00) | Played `--loops` times. `loopStart` / `loopEnd` markers on the conductor track. If tracks loop with lengths that never line up (2644, 2726, 2727), the longest track loop is used and a text event says the loop is approximate |
| Track start delay | Note timing |
| Tempo (header) and tempo scale (82) | Set Tempo events; formula as in the driver |
| Time signature (header) | Time Signature event |
| Track transpose and echo transpose | Added to the note number. The driver uses key + transpose both to choose the sample region and for pitch, so this is exactly equivalent. Drum tracks (flag 0x80) are not transposed |
| Program change (prog, bank) | CC 0 = bank × 2 + (prog >> 7), then Program Change = prog & 0x7F (programs go up to 255). The SoundFont uses the same numbers |
| Volume 85 / expression 86 | CC 7 / CC 11, at the event tick (the driver updates sounding voices at once) |
| Pan 87 | CC 10, written just before the next note-on. In the driver pan is fixed per voice at key-on, so a pan change does not move notes that are already sounding |
| Sustain 89 | CC 64 (127 / 0) |
| Pitch bend 84, bend range 96, detune 95, random detune 99, channel LFO 88 | Pitch bend. The bend range is set once to ±24 semitones (RPN 0), and each bend value is the exact sum of these offsets |
| Vibrato 93/94 | Pitch bend every tick from the newest vibrato voice on the channel (driver math: delay, depth ramp, 64-step sine), or GM2 CCs with `--vibrato cc` |
| Reverb on/off 90, reverb depth 8A | CC 91 = depth for channels with reverb on (written before the next note-on, because the driver also sets it per voice at key-on) |
| Reverb type (header byte 0x13) | GM2 Global Reverb Type SysEx (closest room/hall type) |
| Echo 9A/9B | The copy gets its own MIDI track and channel, named e.g. "Track 02 echo (delay 0, transpose 0, detune -4)", with its own transpose, detune, volume and pan |
| Driver channels 0 - 23 | One MIDI track per channel. MIDI channel 10 is skipped (it is the GM drum channel and these are not GM sounds), so channels 16 - 24 go to port 1 (MIDI Port meta event) |

Things MIDI cannot express are kept losslessly as sequencer-specific meta events (FF 7F, starting with "SO2"):

* on the conductor track: the header label and reverb bytes;
* on each track: the track entry (flags, priority, transpose, delay), with an "SO2T" prefix;
* the raw bytes of events 88, 91, 92, 97, 99, 9A and 9B, at the tick they ran.

That covers ADSR overrides (97), phase inversion (92) and reverb phase (91).

## SoundFont: how the instruments are written

| Instrument data | In the SF2 |
|---|---|
| Instrument (prog, bank) | One preset: bank = bank × 2 + (prog >> 7), preset = prog & 0x7F (same numbers as the MIDI) |
| Region | One instrument zone with its key range and velocity range. The data has no overlapping regions, so "first match" and "all matches" agree |
| Region sample | Decoded from SPU-ADPCM to 16-bit at 44100 Hz (SPU pitch 0x1000). Looping when the end block has the repeat flag, from the loop-start block; otherwise one-shot |
| Coarse / fine tune | Root key = 59 − coarse, fine tune = fine × 100 / 64 − 21.7 cents (the driver's pitch table is 21.7 cents flat at index 59) |
| Pitch-table octave fold | Keys whose index (key + coarse) is outside 0 - 83 get their own zone, one octave up or down, as the driver plays them |
| Region volume (linear, 127 = unity) | Initial attenuation 20 × log10(127 / volume) dB. Volumes above 127 (up to 192) are louder than unity, which SF2 cannot do, so such a bank is lowered as a whole by the same amount |
| ADSR1 / ADSR2 | Volume envelope (attack, decay, sustain, release), worked out by stepping the SPU envelope (psx-spx) — see the notes below |
| Velocity, CC 7, CC 11 | The driver scales volume linearly with each. The SF2 replaces the default 40 × log10 curves with 20 × log10 (instrument modulators, amount 480 instead of 960), so amplitude follows the values linearly |

Envelope notes:

* Exponential SPU stages fall at a constant dB rate, as SF2 envelopes do, and are matched exactly.
* Linear SPU stages fall slowly at first and then to zero. SF2 cannot do that, so:
  * a linear fall while the note is held is matched at −12 dB;
  * a linear release is matched at −20 dB.

  Held notes keep the right level for most of their length but fade a little sooner. After the SPU's version has reached silence, the SF2 one is still about 15 - 20 dB down.
* A rising sustain that reaches full level within 0.5 s is treated as full level.

## What still cannot be carried

* **Interpolation.** The PS1 SPU uses 4-point Gaussian interpolation, which softens high frequencies. SF2 synths interpolate differently, so noise-like percussion sounds a little brighter (about +0.5 - 2 dB in the note test below).
* **Reverb.** The game uses the SPU's reverb modes; the MIDI only names the closest GM2 type, and every synth has its own reverb.
* **Pan law.** The SPU pans linearly; most synths use constant power.
* **Per-voice behaviour.** The driver runs vibrato and pan per voice, from key-on. MIDI pitch bend and pan are per channel, so chords share the newest note's vibrato, and a pan change can move sounding notes on some synths.
* **Envelope overrides (97) and phase inversion (92)** have no MIDI or SF2 equivalent. They are kept only in the meta events.
* **Random detune (99)** uses the driver's generator from a zero state. In the game the state depends on what played before, so the exact values differ from play to play. Size and spread are the same (±3/64 semitone).
* **Pitch-table overrun.** The one note per song that reads past the pitch table (see `Sound File Formats.md`, Pitch) plays at its intended pitch.

## Verification

### Notes and timing

`tools/sound/verify_midi.py` compares the exporter with the game's own driver, running in the PSF engine (`tools/sound/psftrace`).

For every key-on the trace gives the time, the SPU voice and the pitch register. The emulator gives the tick, the voice and the expected pitch (worked out from the instrument region).

Result for the 87 songs that have a PSF, 90 seconds each:

* **161,401 of 161,407** emulated key-ons were found in the game on the **same voice number**, within the engine's timing resolution (it runs the CPU in 1/60 s frames, about 1.6 ticks).
* **161,213** have the same SPU pitch within 0.5 %. Nearly all of the rest are random detune (event 99: songs 2641, 2642, 2643, 2647, 2650, 2652, 2661).
* **67 songs** match completely. The other 20 differ by at most a few key-ons, mostly in the last second of the trace.

The same voice numbers mean the voice allocation, ties, stealing and echo copies are reproduced exactly, not just the note timings.

### Soundbank

`tools/sound/sf2_note_test.py` builds a test PSF from the 2706 rip.

* It replaces the song with a sequence of single held notes (gate 250 ticks, reverb off) on 16 instruments from file 8 and the 2706 set (14 of the notes are audible).
* It renders those notes through the game's driver, and the same notes through FluidSynth with the SF2.
* It then compares them note by note.

Results:

* **Waveform:** the SF2 plays the same waveform as the game. Correlation is 0.92 - 1.00 at a pitch ratio of exactly 1 for tonal instruments (one almost silent note aside), and 0.26 - 0.78 for noise-like percussion, still best at a ratio of 1.
* **Pitch:** within ±2 cents on every tonal instrument.
* **Level:** within 0.5 dB on 10 of the 14 audible notes. One region with volume 192 is 2.4 dB quieter, two noise-like percussion notes are about 2 dB louder (interpolation, see above), and one note at −59 dB is 3 dB off.
* **Envelope:** levels at 0.1 / 0.5 / 1 / 2 s follow the game's. The linear fades differ as described above: up to about 7 dB just before the game's note reaches silence, and the SF2 note is still 15 - 20 dB down when the game's has gone silent.

All 98 MIDI files play with their SF2 in FluidSynth without missing presets.

### Finding

Song 2730 ("We form in crystals") plays 337 notes with programs from the shared banks in files 2437 and 2438 (banks 21 - 29).

* The PSF rip does not load those files, so these notes are silent in the PSF and in MP3s made from it.
* The driver still gives them a voice, so voice numbers stay in step.
* The MIDI and its SF2 include them.
