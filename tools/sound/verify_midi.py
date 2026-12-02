#!/usr/bin/env python3
"""Compare so2midi.py's emulated key-ons with what the game's driver really did.

usage: verify_midi.py SONGFILE_plain.bin SEQ.raw FILE8_plain.bin TRACE.txt
TRACE.txt comes from psftrace (tools/sound/psftrace) playing the PSF of the same song.
For every key-on the trace gives the time, the SPU voice and the pitch register; the emulator
gives tick, voice, key, instrument and channel pitch offset. Both lists are put on one time
axis (the first key-on is the anchor) and compared one by one: time (in ticks), voice number,
and the SPU pitch computed from the instrument region (tolerance 0.5 %).
"""
import struct, sys, types, collections
sys.path.insert(0, __file__.rsplit('/', 1)[0])
import so2midi

def instruments(raw, base_off):
    """(prog, bank) -> list of regions from an instrument set at base_off."""
    out = {}
    p = base_off + 12
    while struct.unpack_from('<I', raw, p)[0] != 0xFFFFFFFF:
        prog, bank = raw[p], raw[p + 1]; nr = raw[p + 7]
        rg = []
        for r in range(nr):
            q = p + 8 + 20 * r
            rg.append(dict(kl=raw[q], kh=raw[q + 1], vl=raw[q + 2], vh=raw[q + 3],
                           coarse=so2midi.s8(raw[q + 0xd]), fine=so2midi.s8(raw[q + 0xe])))
        out.setdefault((prog, bank), rg)
        p += 8 + 20 * nr
    return out

def spu_pitch(key, transpose, coarse, p64):
    """Approximation of 0x800174d4: semitone index plus 1/64 steps, linear between table entries."""
    total64 = (key + transpose + coarse) * 64 + p64
    idx, frac = divmod(total64, 64); idx = int(idx)
    while idx < 0: idx += 12
    while idx >= 84: idx -= 12
    t = so2midi.PITCH_TABLE
    v = t[idx] + ((t[idx + 1] if idx < 83 else 2 * t[71]) - t[idx]) * frac / 64
    while v >= 0x4000: v /= 2
    return v

def main():
    song, seqf, f8, trace = sys.argv[1:5]
    raw = open(song, 'rb').read(); r8 = open(f8, 'rb').read()
    ins = instruments(r8, 0)                       # slot 6 is searched before slot 7
    for k, v in instruments(raw, struct.unpack_from('<I', raw)[0]).items():
        ins.setdefault(k, v)
    opt = types.SimpleNamespace(loops=40, hw_tempo=True, vibrato='bend', title='')
    d, end_tick, _ = so2midi.run(open(seqf, 'rb').read(), opt)
    # trace key-ons
    pitch = {}; kons = []
    for line in open(trace):
        w = line.split()
        if len(w) < 6 or w[1] != 'SPU':
            continue
        reg = int(w[4][4:], 16); val = int(w[5][4:], 16); t = int(w[0]) / 44100
        if 0x1c00 <= reg < 0x1d80 and reg & 0xF == 4:
            pitch[(reg - 0x1c00) >> 4] = val
        elif reg in (0x1d88, 0x1d8a):
            base = 0 if reg == 0x1d88 else 16
            for b in range(16):
                if val >> b & 1:
                    kons.append((t, base + b, pitch.get(base + b)))
    # the driver keys every voice on once at start-up (silence); drop that group
    first_t = kons[0][0]
    if sum(1 for k in kons if k[0] == first_t) >= so2midi.NMUS:
        kons = [k for k in kons if k[0] != first_t]
    emu = []
    for tick, v, ch, key, vel, prog, bank, tp, p64 in d.keyon_log:
        if (prog, bank) not in ins:                # instrument not loaded by the PSF: driver stays silent
            continue
        k2 = key + tp                              # region select uses key + transpose (0x8001727c)
        rg = next((r for r in ins.get((prog, bank), []) if r['kl'] <= k2 <= r['kh'] and r['vl'] <= vel <= r['vh']), None)
        pp = spu_pitch(key, tp, rg['coarse'], p64 + rg['fine']) if rg else None
        emu.append((tick, v, pp, ch, key))
    t0 = kons[0][0] - d.times[emu[0][0]]
    last_t = kons[-1][0] - 1.0          # the PSF engine misbehaves in its very last moments
    kons = [k for k in kons if k[0] <= last_t]
    emu = [e for e in emu if d.times[e[0]] + t0 <= last_t - 0.05]
    # re-centre the anchor on the median offset of a rough match (game timing jitters by < 1 tick)
    offs = []
    gv = collections.defaultdict(list)
    for t, v, p in kons:
        gv[v].append(t)
    for tick, v, pp, ch, key in emu[:400]:
        te = d.times[tick] + t0
        c = min(gv[v], key=lambda t: abs(t - te), default=None)
        if c is not None and abs(c - te) < 3 * d.period:
            offs.append(c - te)
    offs.sort(); t0 += offs[len(offs) // 2]
    # match every emulated key-on to a game key-on on the same voice within 1.2 ticks
    byvoice = collections.defaultdict(list)
    for t, v, p in kons:
        byvoice[v].append([t, p, False])
    stats = collections.Counter(); shown = 0
    for tick, v, pp, ch, key in emu:
        te = d.times[tick] + t0; tol = 735 / 44100 + 0.6 * d.period   # engine runs the CPU in 1/60 s frames
        m = next((k for k in byvoice[v] if not k[2] and abs(k[0] - te) <= tol), None)
        if m is None:
            stats['emulator key-on not found in game'] += 1
            if shown < 10:
                shown += 1; print(f'  no game key-on: tick {tick} voice {v} ch {ch} key {key}')
            continue
        m[2] = True; stats['matched'] += 1
        if m[1] is not None and pp is not None and abs(m[1] - pp) <= max(2, pp * 0.005):
            stats['pitch match'] += 1
        elif shown < 10:
            shown += 1; print(f'  pitch differs: tick {tick} voice {v} ch {ch} key {key}: game {m[1]} emulator {pp}')
    extra = [(t, v) for v in byvoice for t, p, used in byvoice[v] if not used and t <= last_t - 0.05]
    stats['game key-on not in emulator'] = len(extra)
    for t, v in sorted(extra)[:5]:
        print(f'  extra game key-on at {(t - t0):.3f} s (tick ~{(t - t0) / d.period:.1f}) voice {v}')
    print(f'{seqf}: game {len(kons)}, emulator {len(emu)} key-ons up to {last_t:.1f} s', dict(stats))

if __name__ == '__main__':
    main()
