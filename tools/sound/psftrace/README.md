# psftrace

A command-line build of Audacious' PSF engine (`src/psf`) that renders a PSF and logs what the game's sound driver does.
It was used to check `Sound/Sound Driver.md`, and it is what `verify_midi.py` and `sf2_note_test.py` run (set `PSFTRACE` to its path).

```
psftrace in.psf out.raw seconds trace.txt [watch addresses …]
```

* Every SPU register write: `<sample> SPU <pc> ra=<ra> reg=<register> val=<value>`.
* Every time the CPU reaches a watched address: `<sample> CALL <pc> a0= a1= a2= a3= ra=`.
* For 0x8001f480 (`SpuSetVoiceAttr`) the 64-byte attribute block is dumped as well.

Build:

1. Apply `trace_hooks.patch` to a copy of Audacious' `src/psf`.
2. Compile:

   ```
   g++ -O2 -w -fpermissive -I. -I$S -o psftrace main.cc $S/eng_psf.cc $S/eng_psf2.cc $S/eng_spx.cc \
       $S/corlett.cc $S/psx.cc $S/psx_hw.cc $S/peops/spu.cc $S/peops2/*.cc -lz
   ```

   Here `$S` is the patched `src/psf`. `libaudcore/` holds stub headers.

The PSF engine and the PeOPS SPU code are GPL.
