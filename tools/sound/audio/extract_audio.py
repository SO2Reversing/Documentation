"""Extract PS1 SPU-ADPCM samples from decompressed SO2 files into WAVs.
Finds runs of valid ADPCM blocks, splits them at end-flag blocks, keeps audio-like samples."""
import sys, os, json, wave, struct
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from adpcm import decode, audio_score

OKF = np.array([(b >> 4) <= 4 and (b & 15) <= 12 for b in range(256)])
OKFL = np.zeros(256, bool); OKFL[[0, 1, 2, 3, 4, 6, 7]] = True

def samples_in(d):
    n = len(d) // 16
    b = np.frombuffer(d[:n * 16], np.uint8).reshape(n, 16)
    valid = OKF[b[:, 0]] & OKFL[b[:, 1]]
    out = []; i = 0
    while i < n:
        if not valid[i]: i += 1; continue
        j = i
        while j < n and valid[j]:
            if b[j, 1] & 1:          # end flag: sample finishes after this block
                out.append((i, j + 1)); i = j + 1; break
            j += 1
        else:
            i = j + 1
    return [(a * 16, e * 16) for a, e in out]

def write_wav(path, x, rate):
    with wave.open(path, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(x.astype('<i2').tobytes())

if __name__ == '__main__':
    src, dst, rate = sys.argv[1], sys.argv[2], int(sys.argv[3])
    files = json.load(open(sys.argv[4]))
    os.makedirs(dst, exist_ok=True); report = []
    for fn in files:
        d = open(os.path.join(src, fn), 'rb').read()
        k = 0
        for a, e in samples_in(d):
            if e - a < 64: continue                     # ignore tiny fragments (< 4 blocks)
            x, loop, _ = decode(d[a:e])
            sm, cl = audio_score(x)
            if cl > 0.01 or np.abs(x).max() < 64: continue
            name = f"{fn.rsplit('.',1)[0]}_{k:02d}_at{a:06x}.wav"
            write_wav(os.path.join(dst, name), x, rate)
            report.append((name, len(x), loop)); k += 1
    json.dump(report, open(os.path.join(dst, '_samples.json'), 'w'))
    print(len(report), 'samples written')
