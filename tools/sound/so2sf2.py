#!/usr/bin/env python3
"""Star Ocean: The Second Story (PS1) instrument sets -> SoundFont 2 (.sf2).

Each instrument (program, bank) becomes one SF2 preset: bank = bank*2 + (program >> 7),
preset = program & 0x7F, the same numbers so2midi.py writes as CC 0 + Program Change.
Each 20-byte region becomes one instrument zone with its key and velocity range, sample, loop,
tuning and volume, set up so a SoundFont synth plays it at the same pitch and level as the
game's driver (see Sound/Sound File Formats.md and Sound/Sound Driver.md):

  * samples are decoded from SPU-ADPCM at 44100 Hz (SPU pitch 0x1000); loops come from the
    ADPCM loop/repeat flags (they always agree with the region's loop offset)
  * root key = 59 - region coarse tune, fine tune = fine * 100/64 cents - 21.7 cents
    (the driver's pitch table is 21.7 cents flat at index 59)
  * keys whose pitch-table index (key + coarse) falls outside 0..83 are folded by octaves,
    as the driver does, using extra zones
  * region volume (linear, 127 = unity, values up to 255 occur) -> initial attenuation; if a bank
    has volumes above 127 the whole bank is lowered by the same amount so the balance is kept
  * the instrument's SPU ADSR1/ADSR2 -> SF2 volume envelope, by simulating the SPU envelope
  * velocity, CC7 and CC11 are made linear in amplitude like the driver (instrument modulators
    that replace the SF2 default 40*log10 curves with 20*log10)

usage: so2sf2.py OUT.sf2 SET [SET ...]
SET is a file holding an instrument set: a song file (the set offset is its first word),
or FILE@OFFSET (hex or decimal) for a set inside another file, or a file that starts with a set.
When two sets define the same (program, bank) the first one wins, like the driver's search order
(give the resident file 8 before the song file).
"""
import math, struct, sys

ADPCM_FILTERS = [(0, 0), (60, 0), (115, -52), (98, -55), (122, -60)]
TABLE59_CENTS = 1200 * math.log2(4045 / 4096)          # -21.7 cents


# ---------------------------------------------------------------- SLZ (see SLZ/SLZ Compression.md)
def slz_decompress(buf, off=0):
    if buf[off:off + 3] != b'SLZ':
        raise ValueError('no SLZ header')
    mode = buf[off + 3]
    comp, size, _next = struct.unpack_from('<III', buf, off + 4)
    s = buf[off + 16:]
    if mode == 0:
        return bytes(s[:size])
    o = bytearray(); si = 0; flags = 0
    while len(o) < size:
        flags >>= 1
        if flags <= 0xFFFF:
            flags = 0x00FF0000 | s[si]; si += 1
        if flags & 1:
            o.append(s[si]); si += 1
            continue
        pos, ln = s[si], s[si + 1]; si += 2
        if mode == 2 and ln >= 0xF0:                    # run of one byte value
            if ln > 0xF0:
                n = (ln & 0xF) + 3
            else:
                n = pos + 0x13; pos = s[si]; si += 1
            o.extend([pos] * min(n, size - len(o)))
        else:                                           # back-reference into a zero-filled window
            pos |= (ln & 0xF) << 8; n = (ln >> 4) + 3
            if pos == 0:
                pos = 0x1000
            for _ in range(n):
                if len(o) >= size:
                    break
                o.append(0 if pos > len(o) else o[-pos])
    return bytes(o)


def song_sequence(raw):
    """Decompressed sequence of a song file (SLZ data at +4)."""
    return slz_decompress(raw, 4)


# ---------------------------------------------------------------- instrument sets
def set_offset(raw):
    """Offset of the instrument set in a file: song files start with it, others start with the set."""
    if raw[4:7] == b'SLZ':
        return struct.unpack_from('<I', raw)[0]
    return 0


def parse_set(raw, off, label):
    tot, isz, rsize, slot, bank = struct.unpack_from('<IHBBI', raw, off)
    if rsize != 0x14:
        raise ValueError(f'{label}: not an instrument set at {off:#x}')
    p = off + 12; inst = []
    while struct.unpack_from('<I', raw, p)[0] != 0xFFFFFFFF:
        prog, bnk, adsr1, adsr2, _u, nr = struct.unpack_from('<BBHHBB', raw, p)
        rgs = []
        for r in range(nr):
            kl, kh, vl, vh, so, lo, vol, coarse, fine, dk, dg, dp = \
                struct.unpack_from('<BBBBIIBbbBBB', raw, p + 8 + 20 * r)
            rgs.append(dict(kl=kl, kh=kh, vl=vl, vh=vh, so=so, lo=lo, vol=vol, coarse=coarse, fine=fine))
        inst.append(dict(prog=prog, bank=bnk, adsr1=adsr1, adsr2=adsr2, regions=rgs))
        p += 8 + 20 * nr
    return dict(label=label, slot=slot, bank=bank, inst=inst, data=raw[off + isz:off + tot])


def decode_adpcm(data, start):
    """Decode from byte offset `start` until the block with the end flag.
    Returns (int16 samples, loop start sample or None if not looping)."""
    out = []; s1 = s2 = 0; loop = None; p = start
    while p + 16 <= len(data):
        h, fl = data[p], data[p + 1]
        f0, f1 = ADPCM_FILTERS[min(h >> 4, 4)]
        sh = h & 15
        if sh > 12:
            sh = 9
        if fl & 4:
            loop = len(out)
        for b in data[p + 2:p + 16]:
            for nib in (b & 15, b >> 4):
                v = (nib - 16 if nib & 8 else nib) << 12 >> sh
                v += (s1 * f0 + s2 * f1 + 32) >> 6
                v = -32768 if v < -32768 else 32767 if v > 32767 else v
                out.append(v); s2 = s1; s1 = v
        if fl & 1:
            return out, (loop if (fl & 2) else None)
        p += 16
    return out, None


# ---------------------------------------------------------------- SPU ADSR -> SF2 envelope
def _run(level, shift, stepval, exp, inc, stop, max_t=60.0):
    """Step the SPU envelope (psx-spx 'SPU Volume and ADSR Generator') until stop(level).
    Returns (seconds, level) or (None, level) if it never gets there."""
    t = 0.0
    while not stop(level):
        cycles = 1 << max(0, shift - 11)
        step = stepval << max(0, 11 - shift)
        if exp and inc and level > 0x6000:
            cycles *= 4
        if exp and not inc:
            step = int(step * level / 0x8000)
        if step == 0:
            return None, level
        level = max(0, min(0x7FFF, level + step))
        t += cycles / 44100
        if t > max_t:
            return None, level
    return t, level


def timecents(sec):
    if sec is None:
        return 8000
    return max(-12000, min(8000, round(1200 * math.log2(max(sec, 0.001)))))


_env_cache = {}
def adsr_to_sf2(adsr1, adsr2):
    """Returns SF2 generators (attack, decay, sustain cB, release) approximating the SPU envelope.
    SF2 decay/release times are for a full 100 dB fall at the same dB-per-second slope."""
    key = (adsr1, adsr2)
    if key in _env_cache:
        return _env_cache[key]
    a_exp, a_shift, a_step = adsr1 >> 15, (adsr1 >> 10) & 31, (adsr1 >> 8) & 3
    d_shift, sl = (adsr1 >> 4) & 15, ((adsr1 & 15) + 1) * 0x800
    s_exp, s_dec, s_shift, s_step = adsr2 >> 15, (adsr2 >> 14) & 1, (adsr2 >> 8) & 31, (adsr2 >> 6) & 3
    r_exp, r_shift = (adsr2 >> 5) & 1, adsr2 & 31
    sl = min(sl, 0x7FFF)
    t_att, _ = _run(0, a_shift, 7 - a_step, a_exp, True, lambda l: l >= 0x7FFF)
    t_dec, _ = _run(0x7FFF, d_shift, -8, 1, False, lambda l: l <= sl)
    sl_db = -20 * math.log10(sl / 0x7FFF)
    # Falling stages: SF2 falls at a constant dB rate. Exponential SPU stages do too (matched at 40 dB);
    # linear SPU stages fall slowly at first and then to zero, so they are matched where they
    # have dropped 12 dB (75 % of the way to zero; keeps held notes at the right level for most
    # of their length), or 20 dB for releases (90 %; keeps release tails from running on).
    def fall(level, shift, stepval, exp, linear_match=12.0):
        x = 40.0 if exp else linear_match
        t, _ = _run(level, shift, stepval, exp, False, lambda l: l <= level * 10 ** (-x / 20))
        return t, x
    # sustain phase: SF2 holds a fixed level, so a falling sustain becomes a fall to silence
    t_s, x_s = fall(sl, s_shift, -8 + s_step, s_exp) if s_dec else (None, 0)
    if s_dec and t_s is not None and t_s < 30:
        total = (t_dec or 0) + t_s
        decay = timecents(total * 100 / (sl_db + x_s))
        sustain = 1000                                  # 100 dB: the note fades out while held
    else:
        if not s_dec:
            t_up, _ = _run(sl, s_shift, 7 - s_step, s_exp, True, lambda l: l >= 0x7FFF)
            if t_up is not None and t_up < 0.5:
                sl_db = 0.0                             # quickly back to full level
        decay = timecents(t_dec * 100 / sl_db) if sl_db > 0.1 and t_dec else -12000
        sustain = round(sl_db * 10)
    start = sl if sustain < 1000 else 0x7FFF
    t_rel, x_r = fall(start, r_shift, -8, r_exp, 20.0)    # releases: closer to the real end
    release = timecents(t_rel * 100 / x_r) if t_rel is not None else 8000
    res = (timecents(t_att), decay, min(1440, sustain), release)
    _env_cache[key] = res
    return res


# ---------------------------------------------------------------- SF2 writer
G_KEYRANGE, G_VELRANGE, G_ATTEN, G_COARSE, G_FINE, G_SAMPLE, G_MODES, G_ROOT = 43, 44, 48, 51, 52, 53, 54, 58
G_ATTACK, G_HOLD, G_DECAY, G_SUSTAIN, G_RELEASE, G_INSTRUMENT = 34, 35, 36, 37, 38, 41
# replace the default 40*log10 curves (amount 960) with 20*log10: amplitude follows the value linearly
LINEAR_MODS = [(0x0502, G_ATTEN, 480, 0, 0),   # note-on velocity
               (0x0587, G_ATTEN, 480, 0, 0),   # CC 7 volume
               (0x058B, G_ATTEN, 480, 0, 0)]   # CC 11 expression


def fold(idx):
    """Octaves the driver adds to a pitch-table index outside 0..83 (0x800174d4)."""
    f = 0
    while idx < 0:
        idx += 12; f += 1
    while idx > 83:
        idx -= 12; f -= 1
    return f


def chunk(cid, data):
    if len(data) & 1:
        data += b'\0'
    return cid + struct.pack('<I', len(data)) + data


def name20(s):
    return s.encode('ascii', 'replace')[:19].ljust(20, b'\0')


def build_sf2(sets, title='Star Ocean 2', wanted=None):
    """sets: parsed sets in priority order. wanted: optional set of (prog, bank) to include."""
    chosen = {}                                         # (prog, bank) -> (set, instrument)
    for st in sets:
        for ins in st['inst']:
            k = (ins['prog'], ins['bank'])
            if k not in chosen and (wanted is None or k in wanted):
                chosen[k] = (st, ins)
    smpl = bytearray(); shdr = []; sample_ids = {}
    # region volumes above 127 make the driver louder than full scale; SF2 attenuation cannot go
    # below 0 dB, so the whole bank is lowered by the same headroom to keep the balance exact
    top = max([r['vol'] for _, ins in chosen.values() for r in ins['regions']] + [127])
    headroom = round(200 * math.log10(top / 127))

    def sample(st, so):
        k = (st['label'], so)
        if k in sample_ids:
            return sample_ids[k]
        pcm, loop = decode_adpcm(st['data'], so)
        start = len(smpl) // 2
        smpl.extend(struct.pack(f'<{len(pcm)}h', *pcm))
        end = start + len(pcm)
        smpl.extend(b'\0' * 2 * 46)
        ls, le = (start + loop, end) if loop is not None else (start, end)
        sample_ids[k] = (len(shdr), loop is not None)
        shdr.append(struct.pack('<20sIIIIIBbHH', name20(f'{st["label"][:10]} {so:x}'), start, end, ls, le,
                                44100, 60, 0, 0, 1))
        return sample_ids[k]

    inst_recs = []; ibag = []; igen = []; imod = []
    phdr = []; pbag = []; pgen = []
    for n, (k, (st, ins)) in enumerate(sorted(chosen.items(), key=lambda kv: (kv[0][1] * 2 + (kv[0][0] >> 7), kv[0][0] & 0x7F))):
        prog, bank = k
        nm = f'{st["label"][:8]} p{prog} b{bank}'
        inst_recs.append(struct.pack('<20sH', name20(nm), len(ibag)))
        att, dec, sus, rel = adsr_to_sf2(ins['adsr1'], ins['adsr2'])
        # global zone: envelope + linear modulators
        ibag.append(struct.pack('<HH', len(igen), len(imod)))
        for g, v in ((G_ATTACK, att), (G_HOLD, -12000), (G_DECAY, dec), (G_SUSTAIN, sus), (G_RELEASE, rel)):
            igen.append(struct.pack('<Hh', g, v))
        for m in LINEAR_MODS:
            imod.append(struct.pack('<HHhHH', *m))
        for r in ins['regions']:
            sid, looped = sample(st, r['so'])
            # split the key range where the driver folds the pitch-table index by octaves
            runs = []
            for key in range(r['kl'], r['kh'] + 1):
                f = fold(key + r['coarse'])
                if runs and runs[-1][2] == f:
                    runs[-1][1] = key
                else:
                    runs.append([key, key, f])
            for k0, k1, fold_oct in runs:
                fold_ = fold_oct
                cents = r['fine'] * 100 / 64 + TABLE59_CENTS
                root = 59 - r['coarse'] - 12 * fold_
                ct = round(cents)
                while ct < -99: ct += 100; root += 1
                while ct > 99: ct -= 100; root -= 1
                ibag.append(struct.pack('<HH', len(igen), len(imod)))
                igen.append(struct.pack('<HBB', G_KEYRANGE, k0, k1))
                igen.append(struct.pack('<HBB', G_VELRANGE, r['vl'], r['vh']))
                vol = r['vol']
                igen.append(struct.pack('<Hh', G_ATTEN, 1440 if vol == 0 else
                                        min(1440, headroom + round(200 * math.log10(127 / vol)))))
                igen.append(struct.pack('<HH', G_ROOT, max(0, min(127, root))))
                if not 0 <= root <= 127:                # out of MIDI range: shift with coarse tune
                    igen.append(struct.pack('<Hh', G_COARSE, -(root - max(0, min(127, root)))))
                igen.append(struct.pack('<Hh', G_FINE, ct))
                igen.append(struct.pack('<HH', G_MODES, 1 if looped else 0))
                igen.append(struct.pack('<HH', G_SAMPLE, sid))
        pbank = bank * 2 + (prog >> 7)
        phdr.append(struct.pack('<20sHHHIII', name20(nm), prog & 0x7F, pbank, len(pbag), 0, 0, 0))
        pbag.append(struct.pack('<HH', len(pgen), 0))
        pgen.append(struct.pack('<HH', G_INSTRUMENT, n))
    # terminal records
    phdr.append(struct.pack('<20sHHHIII', name20('EOP'), 0, 0, len(pbag), 0, 0, 0))
    pbag.append(struct.pack('<HH', len(pgen), 0)); pgen.append(b'\0' * 4)
    inst_recs.append(struct.pack('<20sH', name20('EOI'), len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod))); igen.append(b'\0' * 4); imod.append(b'\0' * 10)
    shdr.append(struct.pack('<20sIIIIIBbHH', name20('EOS'), 0, 0, 0, 0, 0, 0, 0, 0, 0))
    info = chunk(b'ifil', struct.pack('<HH', 2, 1)) + chunk(b'isng', b'EMU8000\0') + \
           chunk(b'INAM', title.encode('ascii', 'replace')[:250] + b'\0') + \
           chunk(b'ICMT', b'Converted from Star Ocean: The Second Story (PS1) instrument sets by so2sf2.py\0')
    pdta = b''.join([chunk(b'phdr', b''.join(phdr)), chunk(b'pbag', b''.join(pbag)), chunk(b'pmod', b'\0' * 10),
                     chunk(b'pgen', b''.join(pgen)), chunk(b'inst', b''.join(inst_recs)), chunk(b'ibag', b''.join(ibag)),
                     chunk(b'imod', b''.join(imod)), chunk(b'igen', b''.join(igen)), chunk(b'shdr', b''.join(shdr))])
    body = b'sfbk' + chunk(b'LIST', b'INFO' + info) + chunk(b'LIST', b'sdta' + chunk(b'smpl', bytes(smpl))) + \
           chunk(b'LIST', b'pdta' + pdta)
    build_sf2.headroom_db = headroom / 10
    return b'RIFF' + struct.pack('<I', len(body)) + body, sorted(chosen)


def load_set(spec):
    path, _, off = spec.partition('@')
    raw = open(path, 'rb').read()
    o = int(off, 0) if off else set_offset(raw)
    label = path.rsplit('/', 1)[-1].split('_')[0].split('.')[0]
    return parse_set(raw, o, label)


def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    sets = [load_set(a) for a in sys.argv[2:]]
    data, progs = build_sf2(sets, title=sys.argv[1].rsplit('/', 1)[-1])
    open(sys.argv[1], 'wb').write(data)
    print(f'{sys.argv[1]}: {len(progs)} presets, {len(data) // 1024} KB')


if __name__ == '__main__':
    main()
