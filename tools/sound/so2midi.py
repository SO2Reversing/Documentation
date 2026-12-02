#!/usr/bin/env python3
"""Star Ocean: The Second Story (PS1) song sequence -> Standard MIDI File.

The sequence is not read as a flat list of events. Instead this program steps through it
the way the game's sound driver (SCUS_944.21, 0x800152d4 onwards) does, one tick at a time,
and records what the driver would do: key-ons, key-offs, controller changes and tempo changes.
That makes features that change the note stream come out as they sound in the game:
  * counted loops (8D/8E) are repeated; the endless song loop is marked with loopStart/loopEnd
  * per-track start delays and the tempo scale event (82)
  * the echo event (9A/9B), which copies a channel to a free channel with delay, transpose,
    detune, volume and pan of its own
  * notes tied by legato (same key on the same channel while the old note is still held)
  * the 24-voice limit and the driver's voice stealing by priority
  * vibrato (93/94) and the per-note random detune (99), baked into pitch bend
  * track and echo transpose are added to the note number: the driver uses key + transpose both
    to choose the sample region and for the pitch, so this is exactly what it plays
See Sound/Sound Driver.md and Sound/Sound File Formats.md for the driver details.

usage: so2midi.py SONG OUT.mid [--sf2 OUT.sf2 --resident FILE8 [--shared FILE ...]]
                  [--loops N] [--hw-tempo] [--vibrato bend|cc|off] [--title T] [--keyon-log FILE]
SONG is a song file as stored on disc (files 2637-2734, 1969-1977, ...), or an already
decompressed sequence. With --sf2 a SoundFont with the song's instruments is written as well
(so2sf2.py): the resident bank (file 8, given with --resident) first, then the song's own set,
then any --shared sets (2436, 2437, 2438) for programs not found in those. A raw sequence
needs --set SONGFILE to find the instruments.
"""
import argparse, math, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import so2sf2

PPQN = 48                       # one driver tick = 1/48 quarter note
BEND_RANGE = 24                 # semitones; all pitch offsets except transpose go into bend
PITCH_TABLE = [133, 141, 150, 159, 168, 178, 189, 200, 212, 225, 238, 252, 267, 283, 300, 318, 337,
               357, 378, 401, 425, 450, 477, 505, 535, 567, 601, 637, 674, 715, 757, 802, 850, 900, 954,
               1011, 1071, 1135, 1202, 1274, 1349, 1430, 1515, 1605, 1700, 1801, 1909, 2022, 2143, 2270,
               2405, 2548, 2699, 2860, 3030, 3210, 3401, 3603, 3818, 4045, 4286, 4540, 4810, 5096, 5399,
               5720, 6061, 6421, 6803, 7207, 7636, 8090, 8572, 9080, 9620, 10192, 10798, 11440, 12122,
               12842, 13606, 14414, 15272, 16180]           # 0x8002A9B4
SINE = [0, 25, 50, 74, 98, 121, 142, 162, 181, 198, 213, 226, 237, 245, 251, 255, 256, 255, 251, 245,
        237, 226, 213, 198, 181, 162, 142, 121, 98, 74, 50, 25]
SINE = SINE + [-x for x in SINE]                            # 0x8002AA8C, 64 entries
# command lengths including the command byte (driver jump table 0x8002A914)
OPLEN = {0x80: 1, 0x81: 3, 0x82: 3, 0x83: 4, 0x84: 3, 0x85: 3, 0x86: 3, 0x87: 3, 0x88: 3,
         0x89: 3, 0x8a: 3, 0x8b: 1, 0x8c: 1, 0x8d: 1, 0x8e: 2, 0x8f: 2, 0x90: 3, 0x91: 3,
         0x92: 3, 0x93: 3, 0x94: 5, 0x95: 3, 0x96: 3, 0x97: 6, 0x98: 1, 0x99: 3, 0x9a: 3,
         0x9b: 7, 0x9c: 1, 0x9d: 1, 0x9e: 3}
RAW_META = {0x88, 0x91, 0x92, 0x97, 0x99, 0x9a, 0x9b}     # also kept losslessly as FF 7F "SO2" events
NMUS = 24                                                   # music channels and voices
MIDI_CHANNELS = [c for c in range(16) if c != 9]            # keep off GM drum channel 10
GM2_REVERB = {1: 0, 2: 0, 3: 1, 4: 2, 5: 4, 6: 4, 7: 4, 8: 4, 9: 8}   # SPU mode -> GM2 reverb type

s8 = lambda v: v - 256 if v > 127 else v


class Chan:
    def __init__(self):
        self.active = False
        self.flags = 0          # ch+0x98
        self.ptr = 0            # ch+0xA0 event pointer
        self.plist = 0          # ch+0x9C pattern list
        self.pat = 0            # ch+0xB4 pattern index
        self.wait = 0           # ch+0xBA
        self.prio = 0           # ch+0xE3
        self.transpose = 0      # ch+0xBC
        self.loop_ptr = 0; self.loop_pat = 0; self.loop_cnt = 0xFF    # +0xA8 +0xC0 +0xC2
        self.mode = 4; self.fgate = 0; self.fvel = 0                # +0xEB +0xEF +0xEE
        self.prog = 0; self.bank = 0
        self.vol = 0x7F; self.expr = 0x7F; self.pan = 0x40           # +0xD8 +0xD9 +0xDF
        self.bend = 0; self.bend_range = 12                          # +0xD0 +0xD3
        self.detune = 0; self.jitter = 0                             # +0xD4 +0xD7
        self.vib = (0x30, 0x14, 0x04)                                # +0xDC delay, depth, rate
        self.lfo_depth = 0; self.lfo_phase = 0                       # +0xD2 +0xBB
        self.echo = (0, 0, 0, 0x7F, 0x40)                            # +0xE4..+0xE8
        self.notes = 0; self.notes_step = 0                          # +0xAC +0xB0
        self.src = None         # track number this channel plays (for names)
        self.echo_of = None

    def copy(self):
        c = Chan(); c.__dict__.update(self.__dict__); return c


class Voice:
    def __init__(self, n):
        self.n = n; self.keyed = False
        self.ch = 0; self.key = 0; self.vel = 0; self.gate = 0; self.hold = 0
        self.flags = 0; self.prio = 0
        self.vdelay = 0; self.vdepth = 0; self.vrate = 0; self.vcur = 0; self.vphase = 0
        self.midi_key = 0; self.midi_ch = 0


class Driver:
    def __init__(self, seq, opt):
        self.s = seq; self.opt = opt
        self.ch = [Chan() for _ in range(NMUS)]
        self.voice = [Voice(i) for i in range(NMUS)]
        self.free = list(range(NMUS))           # free-voice ring, ctx+0x1530
        self.rng = [0, 0]                        # ctx+0x4C, +0x4E
        self.tick = 0
        self.base_bpm = seq[0x0F]; self.tempo_scale = 0
        self.rev_depth = 0
        self.ev = [[] for _ in range(NMUS)]      # per channel: (tick, order, bytes)
        self.conductor = []                     # (tick, order, bytes)
        self.loops = [[] for _ in range(NMUS)]   # per channel: (loop start tick, jump tick, infinite)
        self.loop_start_tick = [None] * NMUS
        self.song_ended = False
        self.keyon_log = []
        self.last_cc = [dict() for _ in range(NMUS)]
        self.last_bend = [None] * NMUS
        self.dropped = 0; self.stolen = 0
        self.programs = set()
        self.init_song()

    # ---------------------------------------------------------------- helpers
    def rand(self, n):                           # 0x800182c0
        a, b = self.rng[1], self.rng[0]
        x = (a + b + 0x3711) & 0xFFFF
        self.rng = [a, x]
        return x % n

    def u16(self, o):
        return struct.unpack_from('<H', self.s, o)[0]

    def emit(self, c, order, data):
        self.ev[c].append((self.tick, order, bytes(data)))

    def cc(self, c, num, val, order=2, force=False):
        val = max(0, min(127, val))
        if force or self.last_cc[c].get(num) != val:
            self.last_cc[c][num] = val
            self.emit(c, order, [0xB0 | self.mch(c), num, val])

    def mch(self, c):
        return MIDI_CHANNELS[c % 15]

    def meta_raw(self, c, raw):
        self.emit(c, 2, b'\xff\x7f' + bytes([len(raw) + 3]) + b'SO2' + bytes(raw))

    def text(self, c, t, kind=1):
        b = t.encode('latin-1', 'replace')
        self.emit(c, 0, bytes([0xFF, kind]) + vlq(len(b)) + b)

    def rpn(self, c, num, msb, lsb=0):
        m = self.mch(c)
        self.emit(c, 1, [0xB0 | m, 101, 0, 0xB0 | m, 100, num, 0xB0 | m, 6, msb & 0x7F,
                         0xB0 | m, 38, lsb & 0x7F, 0xB0 | m, 101, 127, 0xB0 | m, 100, 127])

    # ---------------------------------------------------------------- tempo
    def tempo_event(self):
        """set_tempo_timer 0x80015188: scale, clamp, double below 80, program root counter 2."""
        bpm = self.base_bpm
        sc = s8(self.tempo_scale)
        bpm += (bpm * (sc * (512 if sc < 0 else 1024))) >> 16
        bpm = min(bpm, 240)
        eff = bpm
        mult = 1
        while bpm < 80 and bpm > 0:
            bpm *= 2; mult *= 2
        target = 125_000_000 // (24 * bpm)
        self.period = mult * target / 4_233_600          # seconds per tick on hardware
        if self.opt.hw_tempo:
            usq = round(PPQN * mult * target * 1e6 / 4_233_600)
        else:
            usq = round(60_000_000 / eff)
        self.conductor.append((self.tick, 1, b'\xff\x51\x03' + usq.to_bytes(3, 'big')))

    # ---------------------------------------------------------------- song start (0x80018560)
    def init_song(self):
        s = self.s
        tt = self.u16(8)
        self.tempo_event()
        num, den = s[0x10], s[0x11]
        dd = max(0, den.bit_length() - 1)
        self.conductor.append((0, 0, bytes([0xFF, 0x58, 4, num, dd, 24, 8])))
        if s[0x13] in GM2_REVERB:   # GM2 global reverb type
            self.conductor.append((0, 0, bytes([0xF0, 12, 0x7F, 0x7F, 0x04, 0x05, 1, 1, 1, 1, 1, 0,
                                                GM2_REVERB[s[0x13]], 0xF7])))
        self.conductor.append((0, 0, b'\xff\x7f\x0b' + b'SO2' + s[0x0b:0x0f] + s[0x13:0x16] + b'\0'))
        for i in range(NMUS):
            fl, pr, tp, dl, lo = struct.unpack_from('<BBBBH', s, tt + 6 * i)
            c = self.ch[i]
            c.flags = (4 if fl & 0x80 else 0) | (0x1000 if fl & 0x40 else 0) | \
                      (0x40000 if fl & 0x02 else 0) | (2 if fl & 0x01 else 0)
            c.prio = pr; c.transpose = s8(tp); c.wait = dl + 1; c.plist = lo; c.pat = 0
            c.src = i
            first = self.u16(lo)
            if first != 0xFFFF:
                c.active = True; c.ptr = first
                self.start_channel(i, f'Track {i:02d}', (fl, pr, tp, dl))
        self.will_loop = set()
        for i in range(NMUS):
            q = struct.unpack_from('<H', s, tt + 6 * i + 4)[0]
            while self.u16(q) != 0xFFFF:
                if self.pattern_has_endless_loop(self.u16(q)):
                    self.will_loop.add(i)
                q += 2

    def pattern_has_endless_loop(self, p):
        s = self.s; mode = 4
        while True:
            b = s[p]
            if b < 0x80:
                p += 2 + (mode in (4, 3)) + (mode in (4, 1)); continue
            if b == 0x9e:
                fg, fv = s[p + 1], s[p + 2]
                mode = (1 if not fv else 2) if fg else (3 if fv else 4)
            if b == 0x8e and s[p + 1] == 0:
                return True
            if b == 0x80:
                return False
            p += OPLEN[b]

    def start_channel(self, i, name, hdr=None):
        """MIDI set-up for a channel that starts sounding (song start or an echo copy)."""
        c = self.ch[i]
        self.text(i, name, 3)
        port = i // 15
        self.emit(i, 0, b'\xff\x21\x01' + bytes([port]))
        if hdr:
            self.emit(i, 0, b'\xff\x7f\x08SO2T' + bytes(hdr))
        self.last_cc[i] = {}; self.last_bend[i] = None
        self.rpn(i, 0, BEND_RANGE)
        self.cc(i, 7, c.vol, force=True); self.cc(i, 11, c.expr, force=True)
        self.cc(i, 64, 127 if c.flags & 0x100 else 0, force=True)
        if c.echo_of is not None:
            self.program(i)
        self.update_bend(i)

    def program(self, i):
        c = self.ch[i]; m = self.mch(i)
        self.programs.add((c.prog, c.bank))
        # SoundFont bank = bank*2 + (prog >> 7): programs go up to 255 (same rule as so2sf2.py)
        self.emit(i, 2, [0xB0 | m, 0, (c.bank * 2 + (c.prog >> 7)) & 0x7F, 0xC0 | m, c.prog & 0x7F])

    # ---------------------------------------------------------------- pitch bend
    def chan_pitch64(self, i):
        """Channel-wide pitch offset in 1/64 semitones (pitch calc 0x800174d4, minus transpose)."""
        c = self.ch[i]
        return s8(c.bend) * c.bend_range + c.detune + c.jitter

    def update_bend(self, i, extra=0.0):
        semis = self.chan_pitch64(i) / 64 + extra
        c = self.ch[i]
        if c.lfo_depth:                          # channel LFO (88), 0x80017c10
            semis += SINE[c.lfo_phase] * s8(c.lfo_depth) / 32768
        v = int(round(8192 + semis / BEND_RANGE * 8192))
        v = max(0, min(16383, v))
        if v != self.last_bend[i]:
            self.last_bend[i] = v
            self.emit(i, 2, [0xE0 | self.mch(i), v & 0x7F, v >> 7])

    # ---------------------------------------------------------------- voices
    def release(self, v):                        # 0x8001847c
        vo = self.voice[v]
        if not vo.keyed:
            return
        vo.keyed = False; vo.hold = 0
        self.ch[vo.ch].notes -= 1                # ch+0xAC counts the channel's keyed voices
        self.ev[vo.ch].append((self.tick, 0, bytes([0x80 | self.mch(vo.ch), vo.midi_key, 0])))
        self.free.append(v)

    def alloc(self, i, key):
        """0x80017e58. Returns (voice, tied)."""
        c = self.ch[i]
        if c.notes and not (c.flags & 0x1000):
            for vo in self.voice:
                if vo.keyed and vo.key == key and vo.ch == i:
                    if vo.hold == 0:
                        return vo.n, True
                    self.release(vo.n)
        if self.free:
            return self.free.pop(0), False
        best, bp = None, 0
        for vo in self.voice:
            if bp < vo.prio:
                bp, best = vo.prio, vo.n
        if best is not None and c.prio < bp:
            self.stolen += 1
            self.release(best)
            self.free.remove(best)
            return best, False
        return None, False

    # ---------------------------------------------------------------- interpreter (0x80015c94)
    def interpret(self, i):
        c = self.ch[i]; s = self.s; p = c.ptr; b = s[p]
        if b < 0x80:
            self.note(i, p)
            return
        op = b
        n = OPLEN.get(op)
        if n is None:
            raise ValueError(f'unknown command {op:02x} at {p:x}')
        a = s[p + 1:p + n]
        if op in RAW_META:
            self.meta_raw(i, s[p:p + n])
        if op not in (0x80, 0x8d, 0x8e, 0x9e) and n >= 2:
            c.wait = a[0]
        c.ptr = p + n
        if op == 0x80:                                       # end of pattern
            c.mode = 4
            c.pat += 1
            nxt = self.u16(c.plist + 2 * c.pat)
            if nxt == 0xFFFF:
                c.active = False
                if not any(ch.active for ch in self.ch):
                    self.song_ended = True
            else:
                c.ptr = nxt
        elif op == 0x81: c.prio = a[1]
        elif op == 0x82:
            self.tempo_scale = a[1]; self.tempo_event()
        elif op == 0x83:
            c.prog, c.bank = a[1], a[2]; self.program(i)
        elif op == 0x84: c.bend = a[1]; self.update_bend(i)
        elif op == 0x85: c.vol = a[1]; self.cc(i, 7, c.vol)
        elif op == 0x86: c.expr = a[1]; self.cc(i, 11, c.expr)
        elif op == 0x87: c.pan = a[1]                        # used by the next note only
        elif op == 0x88:
            if not c.lfo_depth: c.lfo_phase = 0
            c.lfo_depth = a[1]
        elif op == 0x89:
            if a[1]:
                c.flags |= 0x100; self.cc(i, 64, 127)
            else:
                c.flags &= ~0x100; self.cc(i, 64, 0)
                for vo in self.voice:                       # 0x800180bc: release held voices
                    if vo.keyed and vo.ch == i and vo.hold:
                        self.release(vo.n)
        elif op == 0x8a:
            self.rev_depth = a[1]
            for j, ch in enumerate(self.ch):
                if self.last_cc[j].get(91):
                    self.cc(j, 91, self.rev_depth)
        elif op == 0x8d:
            c.loop_ptr = p; c.loop_pat = c.pat; c.loop_cnt = 0xFF
            self.loop_start_tick[i] = self.tick
        elif op == 0x8e:
            if c.loop_cnt == 0xFF:
                c.loop_cnt = a[0]
            c.loop_cnt = (c.loop_cnt - 1) & 0xFF
            if c.loop_cnt:
                self.loops[i].append((self.loop_start_tick[i], self.tick, a[0] == 0))
                c.ptr = c.loop_ptr + 1; c.pat = c.loop_pat
        elif op == 0x90:
            c.flags = c.flags | 0x20 if a[1] else c.flags & ~0x20
        elif op == 0x91: pass                                # reverb phase, meta only
        elif op == 0x92:
            c.flags = (c.flags & ~0xC0) | {0: 0, 1: 0x80, 2: 0x40, 3: 0xC0}.get(a[1], 0)
        elif op == 0x93:
            c.flags = c.flags | 0x10 if a[1] else c.flags & ~0x10
        elif op == 0x94: c.vib = (a[1], a[2], a[3])
        elif op == 0x95: c.detune = s8(a[1]); self.update_bend(i)
        elif op == 0x96: c.bend_range = a[1]; self.update_bend(i)
        elif op == 0x97: pass                                # ADSR override, meta only
        elif op == 0x99:
            c.flags = c.flags | 0x4000 if a[1] else c.flags & ~0x4000
        elif op == 0x9a:
            if a[1]:
                if not (c.flags & 0x8000):
                    c.ptr = p                                # the copy starts at this event
                    self.spawn_echo(i)
                    c.ptr = p + n
            elif c.flags & 0x8000:
                c.flags &= ~0x8000; c.active = False
        elif op == 0x9b: c.echo = tuple(a[1:6])
        elif op == 0x9e:
            c.fgate, c.fvel = a[0], a[1]
            c.mode = (1 if not c.fvel else 2) if c.fgate else (3 if c.fvel else 4)

    def spawn_echo(self, i):                                 # 0x80016b28
        try:
            j = next(k for k in range(NMUS) if not self.ch[k].active)
        except StopIteration:
            return
        src = self.ch[i]
        e = src.copy()
        e.flags |= 0x8000
        e.wait = (e.wait + src.echo[0]) & 0xFF
        e.transpose = s8((src.transpose + src.echo[1]) & 0xFF)
        e.detune = s8(src.echo[2]); e.vol = src.echo[3]; e.pan = src.echo[4]
        e.echo_of = src.src if src.echo_of is None else src.echo_of
        self.ch[j] = e
        self.start_channel(j, f'Track {e.echo_of:02d} echo (delay {src.echo[0]}, '
                              f'transpose {s8(src.echo[1])}, detune {s8(src.echo[2])})')
        if j < i:                                            # already passed in this tick's loop
            e.notes_step = 0
            if e.wait:
                e.wait -= 1
            while e.wait == 0 and e.active:
                self.interpret(j)
            e.notes += e.notes_step

    def note(self, i, p):
        c = self.ch[i]; s = self.s
        key = s[p]; c.wait = s[p + 1]
        if c.mode == 4:   gate, vel, ln = s[p + 2], s[p + 3], 4
        elif c.mode == 3: gate, vel, ln = s[p + 2], c.fvel, 3
        elif c.mode == 1: gate, vel, ln = c.fgate, s[p + 2], 3
        else:             gate, vel, ln = c.fgate, c.fvel, 2
        c.ptr = p + ln
        v, tied = self.alloc(i, key)
        if v is None:
            self.dropped += 1
            return
        vo = self.voice[v]
        if tied:
            vo.gate = gate
            return
        c.notes_step += 1
        c.jitter = (self.rand(7) - 3) if c.flags & 0x4000 else 0
        vo.keyed = True; vo.ch = i; vo.key = key; vo.vel = vel; vo.gate = gate; vo.hold = 0
        vo.flags = c.flags; vo.prio = c.prio
        vo.vdelay, vo.vdepth, vo.vrate = c.vib; vo.vcur = 0; vo.vphase = 0
        if c.flags & 0x40000:                                # pan follows key
            pan = max(0, min(127, (key - 0x20) * 2))
        else:
            pan = c.pan
        self.cc(i, 10, pan)
        self.cc(i, 91, self.rev_depth if c.flags & 0x20 else 0)
        if self.opt.vibrato == 'cc':
            on = bool(c.flags & 0x10)
            self.cc(i, 78, min(127, vo.vdelay)); self.cc(i, 77, min(127, vo.vdepth if on else 0))
            self.cc(i, 76, min(127, vo.vrate * 8))
        self.vib_bend(i)
        if c.flags & 2:
            return                                           # "no key-on" track
        mkey = key if c.flags & 4 else max(0, min(127, key + c.transpose))
        vo.midi_key = mkey
        self.ev[i].append((self.tick, 3, bytes([0x90 | self.mch(i), mkey, max(1, min(127, vel))])))
        self.keyon_log.append((self.tick, v, i, key, vel, c.prog, c.bank,
                               0 if c.flags & 4 else c.transpose, self.chan_pitch64(i)))

    # ---------------------------------------------------------------- vibrato (0x80017cf0)
    def vib_step(self, vo):
        if vo.vdelay:
            vo.vdelay -= 1; return
        vo.vphase = (vo.vphase + vo.vrate) & 0xFF
        if vo.vphase >= 0x40: vo.vphase -= 0x40
        tgt = s8(vo.vdepth)
        if vo.vcur != tgt:
            vo.vcur = vo.vcur + 1 + (tgt >> 5)
            if tgt < vo.vcur:
                vo.vcur = tgt

    def vib_semis(self, vo):
        return SINE[vo.vphase & 0x3F] * vo.vcur / 32768

    def vib_bend(self, i):
        extra = 0.0
        if self.opt.vibrato == 'bend':
            newest = None
            for vo in self.voice:
                if vo.keyed and vo.ch == i and vo.flags & 0x10:
                    newest = vo
            if newest is not None:
                extra = self.vib_semis(newest)
        self.update_bend(i, extra)

    # ---------------------------------------------------------------- one tick (0x800152d4)
    def step(self):
        # gate countdown (0x80015b98)
        for vo in self.voice:
            if vo.keyed and vo.gate:
                vo.gate = (vo.gate - 1) & 0xFF
                if vo.gate == 0:
                    if self.ch[vo.ch].flags & 0x100:
                        vo.gate = 1; vo.hold += 1
                    else:
                        self.release(vo.n)
        # sequencer (0x80015530)
        for i in range(NMUS):
            c = self.ch[i]
            if not c.active:
                continue
            c.lfo_phase = (c.lfo_phase + c.vib[2]) & 0xFF
            if c.lfo_phase >= 0x40: c.lfo_phase -= 0x40
            c.notes_step = 0
            if c.wait:
                c.wait -= 1
                if c.wait:
                    c.notes += c.notes_step; continue
            while c.wait == 0 and self.ch[i].active:
                self.interpret(i)
                if self.ch[i] is not c:
                    break
            c.notes += c.notes_step
        # voice update: vibrato / channel LFO
        touched = set()
        for vo in self.voice:
            if vo.keyed and vo.flags & 0x10:
                self.vib_step(vo); touched.add(vo.ch)
        for i in range(NMUS):
            if i in touched or self.ch[i].lfo_depth:
                self.vib_bend(i)
        # the game writes the pitch after all of this tick's events: log the final value
        for k in range(len(self.keyon_log) - 1, -1, -1):
            r = self.keyon_log[k]
            if r[0] != self.tick:
                break
            vo = self.voice[r[1]]
            vib = self.vib_semis(vo) * 64 if vo.flags & 0x10 else 0
            self.keyon_log[k] = r[:8] + (self.chan_pitch64(r[2]) + vib,)
        if self.song_ended:                                  # 0x80018328: everything stops
            for vo in self.voice:
                self.release(vo.n)


def vlq(n):
    out = [n & 0x7F]; n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F)); n >>= 7
    return bytes(reversed(out))


def run(seq, opt):
    d = Driver(seq, opt)
    max_ticks = 48 * 4 * 2000
    loop_info = None
    end_tick = None
    d.times = []
    t = 0.0
    while d.tick < max_ticks:
        d.times.append(t)
        d.step()
        t += d.period
        d.tick += 1
        if d.song_ended:
            end_tick = d.tick; break
        # endless loop: wait until every channel that has one has jumped back once
        if loop_info is None and d.will_loop:
            jumped = {i: next(l for l in d.loops[i] if l[2]) for i in range(NMUS)
                      if any(l[2] for l in d.loops[i])}
            if d.will_loop <= set(jumped):
                st = max(l[0] for l in jumped.values())
                ln = 1
                for l in jumped.values():
                    ln = ln * (l[1] - l[0]) // math.gcd(ln, l[1] - l[0])
                longest = max(l[1] - l[0] for l in jumped.values())
                d.loop_exact = ln <= 4 * longest
                if not d.loop_exact:                 # free-running loops that never line up
                    ln = longest
                loop_info = (st, ln, jumped)
        if loop_info is not None:
            st, ln, _ = loop_info
            if d.tick >= st + opt.loops * ln:
                end_tick = st + opt.loops * ln; break
    if end_tick is None:
        end_tick = d.tick
    for vo in d.voice:                                       # close notes at the end
        d.release(vo.n)
    if loop_info is not None:
        st, ln, starts = loop_info
        d.conductor.append((st, 0, b'\xff\x06\x09loopStart'))
        d.conductor.append((st + ln, 0, b'\xff\x06\x07loopEnd'))
        lens = sorted({l[1] - l[0] for l in starts.values()})
        if len(lens) > 1:
            exact = 'exact' if d.loop_exact else 'approximate: these loops never line up'
            print(f'  note: tracks loop with lengths {lens}; song loop = {ln} ticks ({exact})', file=sys.stderr)
            if not d.loop_exact:
                d.conductor.append((0, 0, b'\xff\x01' + vlq(46) + b'tracks loop independently; loop is approximate'))
    return d, end_tick, loop_info


def write_midi(path, d, end_tick, title):
    tracks = []
    cond = list(d.conductor)
    if title:
        b = title.encode('latin-1', 'replace')
        cond.append((0, 0, b'\xff\x03' + vlq(len(b)) + b))
    tracks.append(cond)
    for i in range(NMUS):
        if any(e[2][0] in range(0x80, 0xF0) for e in d.ev[i]):
            tracks.append(d.ev[i])
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), PPQN))
        for evs in tracks:
            keep = []
            for t, o, m in evs:
                if t <= end_tick:
                    keep.append((t, o, m))
                elif m[0] & 0xF0 == 0x80:                    # notes released after the end
                    keep.append((end_tick, o, m))
            evs = sorted(keep, key=lambda e: (e[0], e[1]))
            data = bytearray(); last = 0
            for t, _, m in evs:
                for part in split_msgs(m):
                    data += vlq(t - last) + part; last = t
            data += vlq(end_tick - last) + b'\xff\x2f\x00'
            f.write(b'MTrk' + struct.pack('>I', len(data)) + data)


def split_msgs(m):
    if m[0] in (0xFF, 0xF0):
        return [m]
    out = []; i = 0
    while i < len(m):
        n = 2 if m[i] & 0xF0 in (0xC0, 0xD0) else 3
        out.append(m[i:i + n]); i += n
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('song'); ap.add_argument('out')
    ap.add_argument('--sf2', help='also write a SoundFont with the instruments this song uses')
    ap.add_argument('--resident', help='resident instrument set, file 8 (searched first, like the driver)')
    ap.add_argument('--shared', nargs='*', default=[], help='extra sets for missing programs (2436-2438)')
    ap.add_argument('--set', help='song file holding the instrument set, when SONG is a raw sequence')
    ap.add_argument('--all-programs', action='store_true',
                    help='put every program of the loaded sets in the SoundFont, not only the ones used')
    ap.add_argument('--loops', type=int, default=1, help='passes through the endless song loop (default 1)')
    ap.add_argument('--hw-tempo', action='store_true',
                    help='tempo as real hardware plays it (about 1.6%% faster than written)')
    ap.add_argument('--vibrato', choices=['bend', 'cc', 'off'], default='bend')
    ap.add_argument('--title', default='')
    ap.add_argument('--keyon-log')
    opt = ap.parse_args()
    raw = open(opt.song, 'rb').read()
    if raw[4:7] == b'SLZ':                                   # a song file: sequence at +4
        seq = so2sf2.song_sequence(raw)
        song_file = opt.song
    else:
        seq = raw
        song_file = opt.set
    if seq[:2] != b'\xff\xff':
        sys.exit(f'{opt.song}: not a song file or sequence')
    d, end_tick, loop_info = run(seq, opt)
    write_midi(opt.out, d, end_tick, opt.title)
    if opt.sf2:
        if not song_file:
            sys.exit('--sf2 needs the song file (give it as SONG, or with --set)')
        sets = ([so2sf2.load_set(opt.resident)] if opt.resident else []) + [so2sf2.load_set(song_file)]
        used = {(p, b) for p, b in d.programs}
        own = {(i['prog'], i['bank']) for st in sets for i in st['inst']}
        for extra in opt.shared:
            st = so2sf2.load_set(extra)
            if any((i['prog'], i['bank']) in used - own for i in st['inst']):
                sets.append(st)
        data, progs = so2sf2.build_sf2(sets, title=opt.title or opt.out, wanted=None if opt.all_programs else used)
        open(opt.sf2, 'wb').write(data)
        missing = sorted(used - set(progs))
        print(f'{opt.sf2}: {len(progs)} presets, {len(data) // 1024} KB'
              + (f'; programs not found: {missing}' if missing else ''))
    if opt.keyon_log:
        with open(opt.keyon_log, 'w') as f:
            for r in d.keyon_log:
                f.write(' '.join(map(str, r)) + '\n')
    notes = len(d.keyon_log)
    print(f'{opt.song}: {notes} key-ons, end tick {end_tick}, '
          f'loop {loop_info[:2] if loop_info else None}, dropped {d.dropped}, stolen {d.stolen}')


if __name__ == '__main__':
    main()
