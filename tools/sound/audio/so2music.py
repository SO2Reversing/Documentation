"""Star Ocean 2 (tri-Ace PS1) music: sequence -> MIDI, plus a simple sampler render to WAV.

Sequence format and instrument tuning follow VGMTrans' TriAcePS1 module (itself based on
"Sound Tester 774"'s so2mml write-up). SO2 regions are 20 bytes.

Usage: python3 so2music.py <decompressed dir> <out dir> <song file numbers, comma separated | all> [--render]
"""
import os, sys, struct, wave
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from triace import find_instrsets, parse_instrset
from adpcm import decode

PPQN = 48
ARGLEN = {0x81: 2, 0x82: 2, 0x84: 2, 0x85: 2, 0x86: 2, 0x87: 2, 0x88: 2, 0x89: 2, 0x8A: 2, 0x8D: 0, 0x8E: 1,
          0x8F: 1, 0x90: 2, 0x92: 2, 0x93: 2, 0x94: 4, 0x95: 2, 0x96: 2, 0x97: 5, 0x99: 2, 0x9A: 2, 0x9B: 6, 0x9E: 2}


def parse_seq(s):
    """Returns bpm and a list of tracks; each track is a list of (tick, kind, data) events."""
    bpm = s[0xF] or 120
    tracks = []
    for t in range(32):
        toff = struct.unpack_from('<H', s, 0x16 + 6 * t + 4)[0]
        if not toff:
            continue
        ev = []; tick = 0; p = toff
        while p + 1 < len(s):
            pat = struct.unpack_from('<H', s, p)[0]
            if pat == 0xFFFF:
                break
            p += 2
            q = pat; idur = ivel = 0
            while q < len(s):
                b = s[q]; q += 1
                if b < 0x80:                          # note: key, delta, [length], [velocity]
                    delta = s[q]; q += 1
                    if idur: ln = idur
                    else: ln = s[q]; q += 1
                    if ivel: vel = ivel
                    else: vel = s[q]; q += 1
                    ev.append((tick, 'note', (b, ln, vel)))
                    tick += delta
                    continue
                if b == 0x80:                          # end of score pattern
                    break
                if b == 0x9E:                          # implied note length / velocity
                    idur, ivel = s[q], s[q + 1]; q += 2; continue
                if b == 0x8F:                          # rest
                    tick += s[q]; q += 1; continue
                if b == 0x8D:
                    continue
                if b == 0x8E:
                    q += 1; continue
                if b not in ARGLEN:
                    break                              # unknown opcode: stop this pattern
                delta = s[q]; args = s[q + 1:q + ARGLEN[b]]; q += ARGLEN[b]
                if b == 0x83:                          # program change: delta, prog, bank
                    args = s[q - 1:q + 1]; q += 1
                    ev.append((tick, 'prog', (args[0], args[1])))
                elif b == 0x84: ev.append((tick, 'bend', struct.unpack('b', bytes([args[0]]))[0]))
                elif b == 0x85: ev.append((tick, 'vol', args[0]))
                elif b == 0x86: ev.append((tick, 'expr', args[0]))
                elif b == 0x87: ev.append((tick, 'pan', args[0]))
                elif b == 0x89: ev.append((tick, 'sustain', args[0]))
                elif b == 0x96: ev.append((tick, 'bendrange', args[0]))
                tick += delta
        tracks.append(ev)
    return bpm, tracks


ARGLEN[0x83] = 2   # delta + prog; bank read separately above


# ---------------------------------------------------------------- MIDI
def vlq(n):
    out = [n & 0x7F]; n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F)); n >>= 7
    return bytes(reversed(out))


def write_midi(path, bpm, tracks, title=''):
    chunks = []
    meta = vlq(0) + b'\xff\x51\x03' + struct.pack('>I', int(60_000_000 / bpm))[1:]
    if title:
        meta += vlq(0) + b'\xff\x03' + vlq(len(title)) + title.encode()
    meta += vlq(0) + b'\xff\x2f\x00'
    chunks.append(meta)
    for i, ev in enumerate(tracks):
        ch = i % 16
        msgs = []
        msgs.append((0, 0, bytes([0xB0 | ch, 101, 0, 0xB0 | ch, 100, 0, 0xB0 | ch, 6, 12])))  # bend range 12
        for tick, kind, d in ev:
            if kind == 'note':
                key, ln, vel = d
                msgs.append((tick, 1, bytes([0x90 | ch, key & 0x7F, max(1, min(127, vel))])))
                msgs.append((tick + max(1, ln), 0, bytes([0x80 | ch, key & 0x7F, 0])))
            elif kind == 'prog':
                prog, bank = d
                mbank = bank * 2 + (1 if prog > 0x7F else 0)
                msgs.append((tick, 1, bytes([0xB0 | ch, 0, mbank & 0x7F, 0xC0 | ch, prog & 0x7F])))
            elif kind == 'vol': msgs.append((tick, 1, bytes([0xB0 | ch, 7, d & 0x7F])))
            elif kind == 'expr': msgs.append((tick, 1, bytes([0xB0 | ch, 11, d & 0x7F])))
            elif kind == 'pan': msgs.append((tick, 1, bytes([0xB0 | ch, 10, d & 0x7F])))
            elif kind == 'sustain': msgs.append((tick, 1, bytes([0xB0 | ch, 64, 127 if d >= 64 else 0])))
            elif kind == 'bend':
                v = max(0, min(16383, 8192 + d * 128))
                msgs.append((tick, 1, bytes([0xE0 | ch, v & 0x7F, v >> 7])))
            elif kind == 'bendrange':
                msgs.append((tick, 1, bytes([0xB0 | ch, 101, 0, 0xB0 | ch, 100, 0, 0xB0 | ch, 6, d & 0x7F])))
        msgs.sort(key=lambda m: (m[0], m[1]))
        data = b''; last = 0
        for tick, _, m in msgs:
            # split multi-message blobs so each gets a delta time
            parts = [m[i:i + 3] if m[i] & 0xF0 not in (0xC0, 0xD0) else m[i:i + 2] for i in _msg_starts(m)]
            for k, part in enumerate(parts):
                data += vlq(tick - last if k == 0 else 0) + part
                last = tick
        data += vlq(0) + b'\xff\x2f\x00'
        chunks.append(data)
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 1, len(chunks), PPQN))
        for c in chunks:
            f.write(b'MTrk' + struct.pack('>I', len(c)) + c)


def _msg_starts(m):
    i = 0; out = []
    while i < len(m):
        out.append(i)
        i += 2 if (m[i] & 0xF0) in (0xC0, 0xD0) else 3
    return out


# ---------------------------------------------------------------- instruments
class Bank:
    def __init__(self, ddir):
        self.ddir = ddir
        self.cache = {}

    def sets_in(self, fname):
        if fname not in self.cache:
            p = os.path.join(self.ddir, fname)
            d = open(p, 'rb').read() if os.path.exists(p) else b''
            self.cache[fname] = [parse_instrset(d, o) for o in find_instrsets(d)]
        return self.cache[fname]

    def lookup(self, prog, bank, search):
        for fname in search:
            for st in self.sets_in(fname):
                for ins in st['instrs']:
                    if ins['prog'] == prog and ins['bank'] == bank:
                        return ins, st
        return None, None


_sample_cache = {}


def get_sample(st, rgn):
    key = (id(st), rgn['samp'])
    if key not in _sample_cache:
        data = st['samples']
        x, _, endblk = decode(data[rgn['samp']:], stop_at_end=True)
        loop = None
        if endblk is not None and data[rgn['samp'] + endblk + 1] & 2 and rgn['loop'] >= rgn['samp']:
            loop = (rgn['loop'] - rgn['samp']) // 16 * 28
            if loop >= len(x): loop = None
        _sample_cache[key] = (x.astype(np.float32) / 32768, loop)
    return _sample_cache[key]


def render(bpm, tracks, bank, search, rate=44100, max_seconds=240, release=0.12):
    spt = 60.0 / (bpm * PPQN)
    end_tick = max((e[0] + (e[2][1] if e[1] == 'note' else 0) for ev in tracks for e in ev), default=0)
    total = min(int((end_tick * spt + 2) * rate), max_seconds * rate)
    out = np.zeros((total, 2), np.float32)
    missing = set()
    for ev in tracks:
        prog = bank_no = None; vol = 100; expr = 127; pan = 64; bend = 0; brange = 12
        for tick, kind, d in ev:
            if kind == 'prog': prog, bank_no = d
            elif kind == 'vol': vol = d
            elif kind == 'expr': expr = d
            elif kind == 'pan': pan = d
            elif kind == 'bend': bend = d
            elif kind == 'bendrange': brange = d
            elif kind == 'note' and prog is not None:
                key, ln, vel = d
                ins, st = bank.lookup(prog, bank_no, search)
                if ins is None:
                    missing.add((prog, bank_no)); continue
                rg = [r for r in ins['rgns'] if (len(ins['rgns']) == 1 or r['kl'] <= key <= r['kh'])]
                if not rg: continue
                r = rg[0]
                x, loop = get_sample(st, r)
                if len(x) < 8: continue
                unity = 0x3B - r['semi']
                cents = (key - unity) * 100 + r['fine'] / 64 * 100 - 22 + bend / 128 * brange * 100
                step = 2 ** (cents / 1200) * 44100 / rate
                start = int(tick * spt * rate)
                if start >= total: continue
                n_on = int(max(1, ln) * spt * rate); n = min(n_on + int(release * rate), total - start)
                pos = np.arange(n) * step
                if loop is not None:
                    L = len(x) - loop
                    pos = np.where(pos >= len(x) - 1, loop + np.mod(pos - loop, max(1, L - 1)), pos)
                else:
                    n = min(n, int((len(x) - 1) / step)); pos = pos[:n]
                if n <= 0: continue
                i = pos.astype(np.int64); fr = (pos - i).astype(np.float32)
                y = x[i] * (1 - fr) + x[np.minimum(i + 1, len(x) - 1)] * fr
                env = np.ones(n, np.float32)
                if n > n_on:
                    env[n_on:] = np.linspace(1, 0, n - n_on, dtype=np.float32)
                env[:min(n, 32)] *= np.linspace(0, 1, min(n, 32), dtype=np.float32)
                amp = (vel / 127) * (vol / 127) * (expr / 127) * 0.35
                pl = np.cos((pan / 127) * np.pi / 2); pr = np.sin((pan / 127) * np.pi / 2)
                out[start:start + n, 0] += y * env * amp * pl
                out[start:start + n, 1] += y * env * amp * pr
    peak = np.abs(out).max() or 1
    out = out / max(peak, 1.0) * 0.95 if peak > 1 else out
    return out, missing


def write_wav(path, x, rate=44100):
    with wave.open(path, 'wb') as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())


if __name__ == '__main__':
    ddir, odir, which = sys.argv[1], sys.argv[2], sys.argv[3]
    do_render = '--render' in sys.argv
    os.makedirs(odir, exist_ok=True)
    songs = [f for f in range(1, 4609) if os.path.exists(os.path.join(ddir, f'{f}_4.raw'))
             and open(os.path.join(ddir, f'{f}_4.raw'), 'rb').read(2) == b'\xff\xff'] if which == 'all' \
        else [int(x) for x in which.split(',')]
    bank = Bank(ddir)
    resident = ['8_plain.bin', '2436_plain.bin', '2437_plain.bin', '2438_plain.bin']
    for f in songs:
        s = open(os.path.join(ddir, f'{f}_4.raw'), 'rb').read()
        bpm, tracks = parse_seq(s)
        write_midi(os.path.join(odir, f'{f}.mid'), bpm, tracks, f'SO2 file {f}')
        msg = f'{f}: {len(tracks)} tracks, {sum(1 for t in tracks for e in t if e[1] == "note")} notes, {bpm} bpm'
        if do_render:
            audio, missing = render(bpm, tracks, bank, [f'{f}_plain.bin'] + resident + [f'{f - k}_plain.bin' for k in range(1, 9)])
            write_wav(os.path.join(odir, f'{f}.wav'), audio)
            msg += f', {len(audio) / 44100:.0f}s rendered' + (f', missing instruments {sorted(missing)}' if missing else '')
        print(msg)
