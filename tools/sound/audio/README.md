# Audio extraction and rendering scripts

The scripts that produced the sample and audio exports (`outputs/sound/samples`, `audio_renders_*`). They are
kept as used; some paths are hard-coded to the working folders they ran in.

| File | Purpose |
|---|---|
| `extract_audio.py` | finds PS1 SPU-ADPCM sample runs in decompressed files, splits them at end flags and writes WAVs (432 SFX/voice samples at 11025 Hz, 151 music instruments at 44100 Hz, 5 long samples at 22050 Hz) |
| `adpcm.py` | SPU-ADPCM decoder and an "is this audio" score |
| `triace.py` | tri-Ace PS1 instrument-set parser (used by `so2music.py`) |
| `so2music.py` | first sequence → MIDI converter with a simple sampler render. **Superseded** by `../so2midi.py` and `../so2sf2.py` |
| `render_psfs.py` | renders the PSF rip through `psfrender` (the game's own driver) to WAV/MP3; paths hard-coded |
| `psfrender/` | small command-line front end for Audacious' PSF engine (headless render of a .psf to raw PCM) |

Needs Python 3 with numpy. `psfrender` builds against the open-source Audacious PSF plugin sources.
