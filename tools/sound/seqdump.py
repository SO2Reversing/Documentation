"""Print a Star Ocean 2 song sequence as text, decoded the way the game's driver reads it.

usage: python3 seqdump.py <decompressed sequence> [track]
The decompressed sequence is the SLZ data that starts at +4 in a song file (2637-2734).
"""
import struct, sys

NAMES = {
    0x80: ('end_pattern', ''), 0x81: ('priority', 'd v'), 0x82: ('tempo_scale', 'd s'),
    0x83: ('program', 'd prog bank'), 0x84: ('pitch_bend', 'd s'), 0x85: ('volume', 'd v'),
    0x86: ('expression', 'd v'), 0x87: ('pan', 'd v'), 0x88: ('chan_lfo_depth', 'd v'),
    0x89: ('sustain', 'd v'), 0x8a: ('reverb_depth', 'd v'), 0x8b: ('nop', ''), 0x8c: ('nop', ''),
    0x8d: ('loop_start', ''), 0x8e: ('loop_end', 'count'), 0x8f: ('rest', 'd'),
    0x90: ('reverb_on', 'd v'), 0x91: ('reverb_phase', 'd v'), 0x92: ('phase_invert', 'd v'),
    0x93: ('vibrato_on', 'd v'), 0x94: ('vibrato_params', 'd delay depth rate'),
    0x95: ('detune', 'd s'), 0x96: ('bend_range', 'd v'), 0x97: ('adsr', 'd adsr1lo adsr1hi adsr2lo adsr2hi'),
    0x98: ('nop', ''), 0x99: ('random_detune', 'd v'), 0x9a: ('echo_on', 'd v'),
    0x9b: ('echo_params', 'd delay transpose detune volume pan'), 0x9c: ('nop', ''), 0x9d: ('nop', ''),
    0x9e: ('fixed_gate_vel', 'gate vel'),
}

def dump_pattern(s, p, out):
    fixed_gate = fixed_vel = 0          # 0x80 resets ch+0xeb, so every pattern starts with full notes
    t = 0
    while True:
        b = s[p]
        if b < 0x80:
            delta = s[p + 1]; q = p + 2
            gate = fixed_gate or s[q]; q += 0 if fixed_gate else 1
            vel = fixed_vel or s[q]; q += 0 if fixed_vel else 1
            out.append(f'  {p:05x} t={t:5d} note key={b:3d} delta={delta:3d} gate={gate:3d} vel={vel:3d}')
            t += delta; p = q; continue
        name, args = NAMES[b]
        n = len(args.split())
        vals = list(s[p + 1:p + 1 + n])
        if b == 0x9e:
            fixed_gate, fixed_vel = vals
        out.append(f'  {p:05x} t={t:5d} {b:02x} {name} ' +
                   ' '.join(f'{a}={v}' for a, v in zip(args.split(), vals)))
        if args.startswith('d'):
            t += vals[0]
        p += 1 + n
        if b == 0x80:
            return

def main():
    s = open(sys.argv[1], 'rb').read()
    only = int(sys.argv[2]) if len(sys.argv) > 2 else None
    print(f'tag={s[0x0b:0x0f]!r} bpm={s[0x0f]} time={s[0x10]}/{s[0x11]} reverb mode={s[0x13]} '
          f'params={s[0x14]},{s[0x15]} ids={struct.unpack_from("<HH", s, 4)}')
    for tr in range(24):
        fl, pr, tp, dl, lo = struct.unpack_from('<BBBBH', s, 0x16 + 6 * tr)
        if only is not None and tr != only:
            continue
        pats = []
        q = lo
        while struct.unpack_from('<H', s, q)[0] != 0xFFFF:
            pats.append(struct.unpack_from('<H', s, q)[0]); q += 2
        if not pats:
            continue
        print(f'track {tr}: flags={fl:02x} priority={pr} transpose={tp} start_delay={dl} patterns={[hex(x) for x in pats]}')
        done = set()
        for i, v in enumerate(pats):
            print(f' pattern {i} @ {v:#x}' + (' (repeat)' if v in done else ''))
            if v in done:
                continue
            done.add(v); out = []
            dump_pattern(s, v, out)
            print('\n'.join(out))

if __name__ == '__main__':
    main()
