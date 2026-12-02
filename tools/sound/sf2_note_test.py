#!/usr/bin/env python3
"""Play single held notes through the game's own driver (a PSF built from the Come on Bunny rip)
and through FluidSynth with the SF2 from so2sf2.py, then compare pitch, level and envelope note
by note. Writes test.psf, test.mid, test.sf2, psf.wav, sf2.wav and report lines to stdout.

usage: PSFTRACE=/path/to/psftrace sf2_note_test.py WORKDIR PSF_OF_2706 SOSS_PSFLIB_DIR DIR
DIR holds 8_plain.bin, 2706_plain.bin and 2706_4.raw (the decompressed 2706 sequence).
Needs fluidsynth and numpy.
"""
import os, struct, subprocess, sys, zlib, types
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import so2sf2, so2midi

work, psf_path, libdir, out = sys.argv[1:5]
os.makedirs(work, exist_ok=True)
song = open(f'{out}/2706_plain.bin', 'rb').read()
io = struct.unpack_from('<I', song)[0]
iset = song[io:]
resident = so2sf2.load_set(f'{out}/8_plain.bin')
songset = so2sf2.parse_set(song, io, '2706')

# pick instruments with different envelopes, and test keys inside each region
tests = []      # (prog, bank, key)
seen_env = {}
for st in (songset, resident):
    for ins in st['inst']:
        env = (ins['adsr1'], ins['adsr2'])
        if seen_env.get(env, 0) >= 4:
            continue
        seen_env[env] = seen_env.get(env, 0) + 1
        for r in ins['regions'][:2]:
            key = (r['kl'] + r['kh']) // 2
            key = max(r['kl'], min(r['kh'], 72 if r['kh'] >= 72 >= r['kl'] else key))
            tests.append((ins['prog'], ins['bank'], key, st['label']))
tests = tests[:40]
GATE, REST = 250, 150                                # ticks; 120 BPM -> about 2.6 s + 1.5 s

# sequence: one track, program change before each note
seq = bytearray(open(f'{out}/2706_4.raw', 'rb').read()[:0x16])
seq[0x0F] = 120; seq[0x13] = 0; seq[0x14] = seq[0x15] = 0       # 120 BPM, reverb off
table = bytearray()
for t in range(32):
    table += bytes([1, 0xFF, 0, 0, 0, 0]) if t >= 24 else bytes([0, 0x10, 0, 0, 0, 0])
seq += table
plist_off = len(seq)
seq += b'\0\0\xff\xff'                              # pattern list: [pattern, FFFF]
pat_off = len(seq)
pat = bytearray([0x85, 0, 127, 0x86, 0, 127, 0x87, 0, 64])
for prog, bank, key, _ in tests:
    pat += bytes([0x83, 0, prog, bank, key, 0, GATE, 127, 0x8F, GATE, 0x8F, REST])
pat += b'\x80'
seq += pat
struct.pack_into('<H', seq, plist_off, pat_off)
struct.pack_into('<H', seq, 0x16 + 4, plist_off)     # track 0 -> pattern list
struct.pack_into('<H', seq, 2, len(seq) - 2)
seq = bytes(seq)
# song file: offset, stored SLZ (mode 0), instrument set
slz = b'SLZ\0' + struct.pack('<III', len(seq), len(seq), 0) + seq
while (4 + len(slz)) % 4:
    slz += b'\0'
newsong = struct.pack('<I', 4 + len(slz)) + slz + iset
open(f'{work}/testsong.bin', 'wb').write(newsong)

# patch the PSF
d = open(psf_path, 'rb').read()
rs, ps, _ = struct.unpack_from('<III', d, 4)
exe = bytearray(zlib.decompress(d[16 + rs:16 + rs + ps]))
base = struct.unpack_from('<I', exe, 0x18)[0]
o = 0x800 + 0x80100000 - base
exe[o:o + len(newsong)] = newsong
z = zlib.compress(bytes(exe), 9)
tags = d[16 + rs + ps:].replace(b'length=', b'length_old=')
open(f'{work}/test.psf', 'wb').write(b'PSF\x01' + struct.pack('<III', 0, len(z), zlib.crc32(z)) + z + tags)
if not os.path.exists(f'{work}/soss.psflib'):
    os.symlink(f'{libdir}/soss.psflib', f'{work}/soss.psflib')

# MIDI + SF2 from the same song file
total_ticks = len(tests) * (GATE + REST) + 50
subprocess.run(['python3', '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'so2midi.py'),
                f'{work}/testsong.bin', f'{work}/test.mid', '--hw-tempo', '--sf2', f'{work}/test.sf2',
                '--resident', f'{out}/8_plain.bin'], check=True, capture_output=True)
secs = total_ticks / 97.65 + 3
subprocess.run([os.environ.get('PSFTRACE', 'psftrace'), f'{work}/test.psf', f'{work}/psf.raw', str(int(secs)), '/dev/null'],
               check=True, capture_output=True)
subprocess.run(['fluidsynth', '-ni', '-q', '-R', '0', '-C', '0', '-g', '1', '-r', '44100', '-F', f'{work}/sf2.wav',
                f'{work}/test.sf2', f'{work}/test.mid'], check=True, capture_output=True)

def load_raw(p):
    return np.frombuffer(open(p, 'rb').read(), np.int16).reshape(-1, 2).astype(np.float64).mean(1) / 32768
def load_wav(p):
    import wave
    w = wave.open(p)
    return np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels()).astype(np.float64).mean(1) / 32768
a = load_raw(f'{work}/psf.raw'); b = load_wav(f'{work}/sf2.wav')
# note onsets: first sample above threshold, then the known schedule
def onset(x):
    return int(np.argmax(np.abs(x) > 1e-3))
oa, ob = onset(a), onset(b)
opt = types.SimpleNamespace(loops=1, hw_tempo=True, vibrato='bend', title='')
drv, _, _ = so2midi.run(seq, opt)
t_note = [drv.times[k[0]] for k in drv.keyon_log]
t_note = [t - t_note[0] for t in t_note]

def f0(x):
    """frequency of the strongest spectral peak (parabolic interpolation)"""
    w = x * np.hanning(len(x)); n = 1 << 18
    X = np.abs(np.fft.rfft(w, n)); k = int(np.argmax(X[20:])) + 20
    y0, y1, y2 = np.log(X[k - 1:k + 2] + 1e-12)
    return (k + 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)) * 44100 / n

rows = []
for i, (prog, bank, key, lab) in enumerate(tests):
    sa = oa + int(t_note[i] * 44100); sb = ob + int(t_note[i] * 44100)
    L = int(3.8 * 44100)
    xa, xb = a[sa:sa + L], b[sb:sb + L]
    if len(xa) < L or len(xb) < L:
        break
    def env(x):
        h = 2205; return 20 * np.log10(np.sqrt((x[:len(x) // h * h].reshape(-1, h) ** 2).mean(1)) + 1e-7)
    ea, eb = env(xa), env(xb)
    seg = slice(int(0.05 * 44100), int(0.45 * 44100))
    fa, fb = f0(xa[seg]), f0(xb[seg])
    cents = 1200 * np.log2(fb / fa) if fa > 0 and fb > 0 else float('nan')
    rows.append((prog, bank, key, lab, cents, ea, eb))
peak_off = np.median([r[6][1] - r[5][1] for r in rows])       # global gain offset (master volume)
print(f'{len(rows)} notes; global level offset SF2-PSF {peak_off:+.1f} dB (removed below)')
print('prog bank key set  | pitch diff cents | level dB at 0.1s, 0.5s, 1s, 2s, 2.5s, 3s (PSF / SF2)')
for prog, bank, key, lab, cents, ea, eb in rows:
    eb = eb - peak_off
    pts = [2, 10, 20, 40, 50, 60]
    lv = '  '.join(f'{ea[p]:6.1f}/{eb[p]:6.1f}' for p in pts)
    print(f'{prog:4d} {bank:3d} {key:3d} {lab:5s} | {cents:+7.1f} | {lv}')
np.save(f'{work}/env.npy', np.array([np.stack([r[5], r[6] - peak_off]) for r in rows]))
