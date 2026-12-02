"""Check the documented SO2 sound formats against every song file on disc 1.

usage: python3 verify_formats.py <dir with <file>_plain.bin and <file>_4.raw> <song_list.csv>
  <file>_plain.bin = the song file as stored on disc, <file>_4.raw = its sequence decompressed (slzx).

Event lengths below are the ones the driver's handlers actually consume
(SCUS_944.21 0x80015c94 and the jump table at 0x8002a914), not VGMTrans'.
"""
import csv, struct, sys, collections, os
OUT = sys.argv[1] if len(sys.argv) > 1 else '.'
# bytes consumed INCLUDING the opcode byte
OPLEN = {0x80: 1, 0x81: 3, 0x82: 3, 0x83: 4, 0x84: 3, 0x85: 3, 0x86: 3, 0x87: 3, 0x88: 3,
         0x89: 3, 0x8a: 3, 0x8b: 1, 0x8c: 1, 0x8d: 1, 0x8e: 2, 0x8f: 2, 0x90: 3, 0x91: 3,
         0x92: 3, 0x93: 3, 0x94: 5, 0x95: 3, 0x96: 3, 0x97: 6, 0x98: 1, 0x99: 3, 0x9a: 3,
         0x9b: 7, 0x9c: 1, 0x9d: 1, 0x9e: 3}

def walk_pattern(s, p, gate_fixed, vel_fixed, stats):
    while True:
        b = s[p]
        if b < 0x80:
            n = 2 + (0 if gate_fixed else 1) + (0 if vel_fixed else 1)
            stats['note'] += 1
            p += n; continue
        stats[b] += 1
        if b == 0x9e:
            gate_fixed, vel_fixed = s[p + 1], s[p + 2]
        if b not in OPLEN:
            raise ValueError(f'unknown op {b:02x} at {p:x}')
        p += OPLEN[b]
        if b == 0x80:
            return p, gate_fixed, vel_fixed

def check_song(f, stats, rep):
    raw = open(f'{OUT}/{f}_plain.bin', 'rb').read()
    s = open(f'{OUT}/{f}_4.raw', 'rb').read()
    io = struct.unpack_from('<I', raw)[0]
    assert raw[4:7] == b'SLZ', f
    assert s[0:2] == b'\xff\xff', f
    size, a, b, tt = struct.unpack_from('<HHHH', s, 2)
    rep["size_vs_len"][len(s) - size] += 1
    assert tt == 0x16
    bpm, ts1, ts2, z, rv, rp1, rp2 = s[0x0f:0x16]
    # instrument set
    tot, isz, b6, slot, bank = struct.unpack_from('<IHBBI', raw, io)
    assert io + tot == len(raw) or io + tot <= len(raw), (f, io, tot, len(raw))
    assert b6 == 0x14
    rep['slot'][slot] += 1
    rep['hdr4_vs_bank'][(a == bank - 1, b == bank)] += 1
    # walk regions
    p = io + 12
    while struct.unpack_from('<I', raw, p)[0] != 0xFFFFFFFF:
        nr = raw[p + 7]
        for r in range(nr):
            q = p + 8 + 20 * r
            rep['rgn_f_10_11'][tuple(raw[q + 0xf:q + 0x12])] += 1
            rep['rgn_12_13'][raw[q + 0x12:q + 0x14]] += 1
        p += 8 + 20 * nr
    assert p + 4 == io + isz, (f, hex(p), hex(io + isz))
    assert raw[io + isz:io + isz + 16] == b'\0' * 16
    # tracks: entries until the first pattern data (lowest list offset)
    ents = []
    for t in range(32):
        e = s[0x16 + 6 * t:0x16 + 6 * t + 6]
        ents.append((e[0], e[1], e[2], e[3], struct.unpack_from('<H', e, 4)[0]))
    first_list = min(e[4] for e in ents[:24] if e[4])
    assert first_list == 0x16 + 6 * 32 or first_list >= 0x16 + 6 * 24, (f, hex(first_list))
    rep['ntab'][(first_list - 0x16) // 6] += 1
    used = 0
    for t, (fl, pr, tr, dl, lo) in enumerate(ents[:24]):
        rep['flags'][fl] += 1
        if not lo:
            continue
        used += 1
        rep['prio'][pr] += 1; rep['transp'][tr] += 1; rep['delay'][dl] += 1
        q = lo; pats = []
        while True:
            v = struct.unpack_from('<H', s, q)[0]
            if v == 0xFFFF: break
            pats.append(v); q += 2
        rep['patterns_per_track'][len(pats)] += 1
        gf = vf = 0
        for v in pats:
            end, _, _ = walk_pattern(s, v, 0, 0, stats)  # 0x80 resets ch+0xeb to 4
    rep['tracks_used'][used] += 1
    rep['bpm'][bpm] += 1; rep['timesig'][(ts1, ts2)] += 1; rep['reverb'][(rv, rp1, rp2)] += 1
    rep['tag'][s[0x0b:0x0f]] += 1

songs = [r['file'] for r in csv.DictReader(open(sys.argv[2] if len(sys.argv) > 2 else 'song_list.csv'))]
stats = collections.Counter(); rep = collections.defaultdict(collections.Counter); bad = []
for f in songs:
    try:
        check_song(f, stats, rep)
    except Exception as e:
        bad.append((f, repr(e)))
print('songs', len(songs), 'failed', len(bad), bad[:10])
for k, v in rep.items():
    print(k, sorted(v.items(), key=lambda x: -x[1])[:14])
print('events', sorted(((hex(k) if isinstance(k, int) else k), v) for k, v in stats.items()))
