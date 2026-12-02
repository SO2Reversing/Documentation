#!/usr/bin/env python3
"""so2script.py - disassemble the event scripts of Star Ocean: The Second Story (PS1, US, Disc 1).

For every scene file it writes a readable listing of the compiled event code, function by function, with:

  * every instruction decoded (stack operations, variables, jumps, calls, game commands with their arguments);
  * the dialog line shown inline wherever a message is displayed, directly or through a helper function;
  * battles (party, enemy names, battlefield), random-encounter settings (with the enemies of the group),
    scene changes (target scene file and its location) annotated.

It also writes a per-scene summary table (location, encounter settings, story battles, scene exits).

Usage:
  python3 so2script.py --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --out OUTDIR [--scene N ...]

Output:
  OUTDIR/scripts/<file> <location>.txt   one listing per scene
  OUTDIR/scenes.md, OUTDIR/scenes.csv    per-scene table
  OUTDIR/index.md                        list of listings

The instruction set is described in Scenes/Script VM.md, the battle logic in EnemyParty/Battle Triggers.md.
"""
import argparse, collections, csv, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'text'))
import so2battles as B                                  # noqa: E402
from so2text import GameFiles, scene_messages, scene_order_locations, unpack   # noqa: E402

FIRST_SCENE = 3207

# ---- message commands: opcode -> index of the message argument in the stack form
#      (inline form: one leading argument more, and the message takes two 16-bit halves)
MSG_ARG = {0x64: 4, 0x65: 4, 0x66: 0, 0x67: 0, 0x68: 4, 0x69: 4, 0x6A: 0, 0x6B: 0,
           0x6C: 4, 0x6D: 4, 0x6E: 0, 0x6F: 0}
CMD_NAMES = {
    0x64: 'msgbox', 0x65: 'msgbox2', 0x66: 'talk', 0x67: 'talk2', 0x68: 'choice', 0x69: 'msgbox3',
    0x6A: 'msg6a', 0x6B: 'msg6b', 0x6C: 'msgbox4', 0x6D: 'msgbox5', 0x6E: 'msg6e', 0x6F: 'msg6f',
    0xB7: 'BATTLE', 0xBC: 'BATTLE_bc', 0xED: 'BATTLE_ed', 0xDA: 'GOTO_SCENE', 0xDC: 'menu_dc', 0xE0: 'menu_e0'}
SUB_NAMES = {(0xFF, 0x0A): 'random'}

VAR_SIZE = {0x0B: 'w', 0x0F: 'w', 0x0C: 'h', 0x0D: 'b', 1: 'w', 2: 'w', 8: 'b', 3: 'h', 4: 'h', 5: 'b', 6: 'b', 7: 'bit'}
BINOP = {0x23: '+', 0x25: '-', 0x27: '*', 0x29: '/', 0x2B: '%', 0x2D: '&', 0x2F: '|', 0x31: '^', 0x33: '<<',
         0x35: '>>', 0x3B: '==', 0x3D: '!=', 0x3F: '>', 0x41: '<', 0x43: '>=', 0x45: '<='}
ASSIGNOP = {0x4D: '+=', 0x4F: '-=', 0x51: '*=', 0x53: '/=', 0x55: '%=', 0x57: '&=', 0x59: '|=', 0x5B: '^=',
            0x5D: '<<=', 0x5F: '>>='}
GLOBAL_NAMES = {0x0: 'acc', 0xA4: 'story', 0x10: 'controlled_char', 0x12: 'battlefield', 0x14: 'enc_group', 0x25: 'enc_rate',
                0x304: 'pending_battle'}


def var(x):
    off = x & 0xFFFF
    if x & 0x800000:
        return f'L[{off:#x}]'
    return GLOBAL_NAMES.get(off, f'G[{off:#x}]') if off in GLOBAL_NAMES else f'G[{off:#x}]'


def s16(v):
    return v - 0x10000 if v & 0x8000 else v


def s32(v):
    return v - (1 << 32) if v & 0x80000000 else v


def inline_args(ws, i, n):
    x = ws[i]; a = [s16(x & 0xFFFF)]
    for w in ws[i + 1:i + B.length(ws, i)]:
        a += [s16(w & 0xFFFF), s16(w >> 16)]
    return a[:n]


class Scene:
    def __init__(self, n, ws, msgs):
        self.n, self.ws = n, ws
        self.s = B.Script(n, ws)
        self.msgs = msgs
        self.wrappers = {i for i in self.s.ins if B.is_wrapper(ws, i)}
        self.setters = {i for i in self.s.ins if B.is_set_encounter(ws, i)}
        self.msgfunc = self.find_message_functions()

    def text(self, k):
        if isinstance(k, int) and 0 <= k < len(self.msgs):
            return self.msgs[k]
        return None

    def param_slots(self, entry):
        """local offset -> parameter index for a function"""
        np_ = self.s.nparams(entry); out = {}
        for j in range(np_):
            x = self.ws[entry + 2 + j]
            out[x & 0xFFFF] = np_ - 1 - j
        return out

    def find_message_functions(self):
        """functions that pass one of their parameters on as a message number: entry -> param index"""
        mf = {}
        for _ in range(4):
            changed = False
            for i in self.s.ins:
                x = self.ws[i]; op = x >> 24
                if op in MSG_ARG and x & 0x800000:
                    d = B.cmd_args(x) - 1 - MSG_ARG[op]
                elif op == 0x14 and (x & 0xFFFFFF) in mf:
                    d = self.s.nparams(x & 0xFFFFFF) - 1 - mf[x & 0xFFFFFF]
                else:
                    continue
                p = self.producer(i, d)
                if p is None or self.ws[p] >> 24 not in (0x0B, 0x0C, 0x0D, 0x0F) or not self.ws[p] & 0x800000:
                    continue
                a, _ = self.s.func(i)
                slots = self.param_slots(a)
                off = self.ws[p] & 0xFFFF
                if off in slots and mf.get(a) != slots[off]:
                    mf[a] = slots[off]; changed = True
            if not changed:
                break
        return mf

    def producer(self, at, d):
        s = self.s; k = s.pos[at] - 1; a, _ = s.func(at)
        while k >= 0 and s.ins[k] >= a:
            i = s.ins[k]; op = self.ws[i] >> 24
            if op in B.PUSH:
                if d == 0: return i
                d -= 1
            elif op in (0x15, 0x17):
                return None
            else:
                d -= s.effect(i)
            k -= 1
        return None

    def ints(self, at, d):
        try:
            return sorted({B.signed(v) for v in self.s.slot(at, d) if isinstance(v, int)})
        except RecursionError:
            return []

    def arg_values(self, i, d):
        """values of a stack argument, without following a parameter of a message helper back to its
        callers (those are shown at each call site instead)"""
        p = self.producer(i, d)
        if p is None:
            return []
        x = self.ws[p]
        if x >> 24 in (0x0B, 0x0C, 0x0D, 0x0F) and x & 0x800000:
            a, _ = self.s.func(i)
            if a in self.msgfunc and (x & 0xFFFF) in self.param_slots(a):
                return []
        try:
            return sorted({B.signed(v) for v in self.s.pushed(p, 0) if isinstance(v, int)})
        except RecursionError:
            return []

    def message_at(self, i):
        """message numbers displayed by the instruction at i (direct command or helper call)"""
        x = self.ws[i]; op = x >> 24
        if op in MSG_ARG:
            if x & 0x800000:
                return self.arg_values(i, B.cmd_args(x) - 1 - MSG_ARG[op])
            a = inline_args(self.ws, i, B.cmd_args(x))
            k = MSG_ARG[op] + 1
            return [a[k] & 0xFFFF | (a[k + 1] & 0xFFFF) << 16] if k + 1 < len(a) else []
        if op == 0x14 and (x & 0xFFFFFF) in self.msgfunc:
            e = x & 0xFFFFFF
            return self.arg_values(i, self.s.nparams(e) - 1 - self.msgfunc[e])
        return []


def fmt_instr(sc, i, ctx):
    ws = sc.ws; x = ws[i]; op = x >> 24; v = x & 0xFFFFFF; nxt = ws[i + 1] if i + 1 < len(ws) else 0
    if op == 0x12: return f'push {s32(v | (0xFF000000 if v & 0x800000 else 0))}'
    if op == 0x13: return f'push {s32(nxt)}'
    if op in (0x0B, 0x0C, 0x0D, 0x0F): return f'push {var(x)}.{VAR_SIZE[op]}'
    if op == 0x0E: return f'push flag[{v & 0x7FFFFF:#x}]' + (' (local)' if v & 0x800000 else '')
    if op in range(1, 9): return f'pop -> {var(x)}.{VAR_SIZE.get(op, "?")}'
    if op == 0x22: return f'pop -> {var(x)} (type {(v >> 16) & 0x7F})'
    if op in (0x1A, 0x21): return f'{var(x)} = {s32(nxt)}'
    if op in (0x19, 0x1B, 0x1C, 0x1D): return f'acc = ({var(x)} == {s32(nxt)})'
    if op in BINOP: return f'acc = {var(x)} {BINOP[op]} {s32(nxt)}'
    if op - 1 in BINOP: return f'acc = {var(x)} {BINOP[op - 1]} pop'
    if op in ASSIGNOP: return f'{var(x)} {ASSIGNOP[op]} {s32(nxt)}'
    if op - 1 in ASSIGNOP: return f'{var(x)} {ASSIGNOP[op - 1]} pop'
    if op == 0x47: return f'{var(x)} += 1'
    if op == 0x48: return f'{var(x)} -= 1'
    if op == 0x49: return f'acc = ~{var(x)}'
    if op == 0x4A: return 'acc = ~pop'
    if op == 0x4B: return f'acc = !{var(x)}'
    if op == 0x4C: return 'acc = !pop'
    if op == 0x38: return 'acc = pop && pop'
    if op == 0x3A: return 'acc = pop || pop'
    if op in (0x61, 0x62, 0x63): return f'{var(x)}[] = {", ".join(str(s32(w)) for w in ws[i + 2:i + 2 + nxt])}'
    if op in (0x09, 0x0A, 0x10, 0x11): return f'array{op:02x} {var(x)}' + (f', {s32(nxt)}' if op == 0x10 else '')
    if op == 0x14: return f'call {ctx.fname(v)}'
    if op == 0x15: return f'jump {ctx.label(v)}'
    if op == 0x16: return f'if !pop jump {ctx.label(v)}'
    if op == 0x17: return 'return'
    if op == 0x18: return f'enter frame={nxt:#x}'
    if op >= 0x64:
        sub = (v >> 16) & 0x7F if op >= 0xFE else None
        name = SUB_NAMES.get((op, sub)) or CMD_NAMES.get(op) or (f'cmd_{op:02x}' + (f'/{sub:02x}' if sub is not None else ''))
        n = B.cmd_args(x)
        if x & 0x800000:
            return f'{name}({n} from stack)' if n else name
        return f'{name}({", ".join(map(str, inline_args(ws, i, n)))})' if n else name
    return f'op_{op:02x} {v:#x}'


class Ctx:
    def __init__(self, sc, names):
        self.sc = sc; self.names = names
        self.targets = {ws & 0xFFFFFF for ws in (sc.ws[i] for i in sc.s.ins) if ws >> 24 in (0x15, 0x16)}

    def label(self, t):
        return f'L_{t:05x}'

    def fname(self, e):
        return self.names.get(e, f'func_{e:05x}')


def main():
    ap = argparse.ArgumentParser(description='Disassemble Star Ocean 2 scene scripts with dialog inline.')
    ap.add_argument('--disc', required=True); ap.add_argument('--filetable', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--scene', type=int, nargs='*', help='only these scene files')
    a = ap.parse_args()
    files = GameFiles(a.disc, a.filetable)
    os.makedirs(os.path.join(a.out, 'scripts'), exist_ok=True)

    # messages and locations of all scenes
    msgs = {}
    for n in B.SCENES:
        try:
            r = scene_messages(files, n)
        except Exception:
            r = None
        if r:
            msgs[n] = r[0]
    loc = scene_order_locations(msgs)
    texts = {n: [m.text().replace('\n', ' / ') for m in ms] for n, ms in msgs.items()}

    ov = B.Image(unpack(files.get(B.FIELD_OVERLAY)), B.FIELD_BASE)
    groups = B.encounter_groups(ov)
    names = {}
    def nm(p):
        if p not in names: names[p] = B.party_names(files, p)
        return ', '.join(dict.fromkeys(names[p])) or '?'
    def group_enemies(g):
        if g == 0: return 'random group 1-8'
        return '; '.join(dict.fromkeys(nm(p) for p in groups.get(g, []))) or 'empty group'
    def place(scene_no):
        f = FIRST_SCENE + scene_no
        return f'{f} {loc.get(f, ("?",))[0]}' if f in loc else f'{f}'

    rows = []
    todo = a.scene or sorted(msgs)
    for n in todo:
        ws = B.script_words(files, n)
        if not ws: continue
        sc = Scene(n, ws, texts.get(n, []))
        fnames = {e: ('Battle' if e in sc.wrappers else 'SetEncounter' if e in sc.setters else
                      (f'Message_p{sc.msgfunc[e]}' if e in sc.msgfunc else f'func_{e:05x}')) + f'_{e:05x}'
                  for e in sc.s.funcs}
        fnames = {e: n_ if not n_.startswith('func_') else n_[:10] for e, n_ in fnames.items()}
        ctx = Ctx(sc, fnames)
        enc, bat, exits, shown = [], [], [], 0
        out = []
        place_name, how = loc.get(n, ('?', ''))
        out.append(f'; Scene file {n} (scene {n - FIRST_SCENE}) — {place_name} [{how}]')
        out.append(f'; {len(ws)} code words, {len(sc.s.funcs)} functions, {len(sc.msgs)} messages')
        out.append('; message helpers: ' + (', '.join(f'{fnames[e]} (param {p})' for e, p in sc.msgfunc.items()) or 'none'))
        out.append('')
        for i in sc.s.ins:
            x = ws[i]; op = x >> 24
            if x == 0x18000000:
                np_ = sc.s.nparams(i)
                out.append('')
                out.append(f'{fnames[i]}:   ; {np_} parameter(s)')
            if i in ctx.targets:
                out.append(f'  {ctx.label(i)}:')
            line = f'    {i:05x}  {fmt_instr(sc, i, ctx)}'
            notes = []
            for k in sc.message_at(i):
                t = sc.text(k)
                if t is not None:
                    notes.append(f'«{k}» {t}'); shown += 1
            if op == 0x14 and (x & 0xFFFFFF) in sc.wrappers:
                party, bf = sc.ints(i, 2), sc.ints(i, 1)
                bat.append((party, bf)); notes.append('BATTLE party ' + ', '.join(f'{p} ({nm(p)})' for p in party if p > 0)
                                                     + f' battlefield {bf}')
            elif op in (0xBC, 0xED) and x & 0x800000:
                k = 3 if op == 0xBC else 2
                party, bf = sc.ints(i, k - 1), sc.ints(i, k - 2)
                bat.append((party, bf)); notes.append('BATTLE party ' + ', '.join(f'{p} ({nm(p)})' for p in party if p > 0)
                                                     + f' battlefield {bf}')
            elif op == 0x14 and (x & 0xFFFFFF) in sc.setters:
                rate, bf, grp = sc.ints(i, 2), sc.ints(i, 1), sc.ints(i, 0)
                enc.append((rate, bf, grp))
                notes.append(f'ENCOUNTERS rate {rate} battlefield {bf} group {grp}: '
                             + ' | '.join(group_enemies(g) for g in grp))
            elif op == 0xDA:
                if x & 0x800000:
                    tg = sc.ints(i, B.cmd_args(x) - 1)
                else:
                    tg = [inline_args(ws, i, 1)[0]]
                tg = [t for t in tg if 0 <= t < 1200]
                if tg:
                    exits.append(tg); notes.append('GO TO ' + ', '.join(place(t) for t in tg))
            out.append(line + ('   ; ' + ' ; '.join(notes) if notes else ''))
        targets = {t for ts in exits for t in ts}
        if how in ('none', '') and len(targets) >= 5:
            # no title card and exits to many places: a world map piece (Expel before scene 234, Nede after)
            expel = sum(1 for t in targets if t < 234)
            place_name, how = ('World map (Expel)' if expel * 2 >= len(targets) else 'World map (Nede)'), 'exits'
            out[0] = f'; Scene file {n} (scene {n - FIRST_SCENE}) — {place_name} [{how}]'
        place_file = re.sub(r'[^A-Za-z0-9 \-\'&.,()]+', '', place_name).strip()[:50]
        fname = f'{n} {place_file}.txt'
        open(os.path.join(a.out, 'scripts', fname), 'w', encoding='utf-8').write('\n'.join(out) + '\n')
        rows.append({'file': n, 'scene': n - FIRST_SCENE, 'location': place_name, 'location_source': how,
                     'listing': fname, 'messages': len(sc.msgs), 'messages_shown_inline': shown,
                     'encounters': '; '.join(f'rate {"/".join(map(str, r))} bf {"/".join(map(str, b))} group '
                                            f'{"/".join(map(str, g))} [{" | ".join(group_enemies(x) for x in g)}]'
                                            for r, b, g in enc if any(r)) or ('none' if enc else ''),
                     'story_battles': '; '.join(sorted({f'{p} {nm(p)} (bf {"/".join(map(str, b))})'
                                                       for ps, b in bat for p in ps if p > 0})),
                     'exits': '; '.join(sorted({place(t) for ts in exits for t in ts})), '_targets': targets})
        print(f'{n}: {len(sc.s.ins)} instructions, {shown} dialog lines inline', file=sys.stderr) if a.scene else None

    # ---- scenes still without a name: take the location of the scenes that lead into them, if they agree
    byfile = {r['file']: r for r in rows}
    incoming = collections.defaultdict(set)
    for r in rows:
        for t in r['_targets']:
            incoming[FIRST_SCENE + t].add(r['file'])
    for _ in range(5):
        for r in rows:
            if r['location'] != '(unknown)':
                continue
            src = {byfile[f]['location'] for f in incoming[r['file']] if f in byfile} - {'(unknown)'}
            if len(src) == 1:
                old = os.path.join(a.out, 'scripts', r['listing'])
                r['location'], r['location_source'] = src.pop(), 'entered from'
                r['listing'] = f'{r["file"]} {re.sub(r"[^A-Za-z0-9 \-\'&.,()]+", "", r["location"]).strip()[:50]}.txt'
                lines = open(old, encoding='utf-8').read().split('\n')
                lines[0] = f'; Scene file {r["file"]} (scene {r["scene"]}) — {r["location"]} [entered from]'
                os.remove(old)
                open(os.path.join(a.out, 'scripts', r['listing']), 'w', encoding='utf-8').write('\n'.join(lines))
    for r in rows:
        r['exits'] = '; '.join(sorted(f'{FIRST_SCENE + t} ' + (byfile[FIRST_SCENE + t]['location']
                                      if FIRST_SCENE + t in byfile else place(t).split(' ', 1)[-1])
                                      for t in r.pop('_targets')))

    for r in rows:
        if r['location'].startswith('World map') and not r['encounters']:
            r['encounters'] = 'world-map groups 32-58 (set by native code)'
        # The Evil Melody, Enter the Hero and the Jack-in-the-box only work where random battles are possible
        r['summons'] = 'yes' if r['encounters'] and r['encounters'] != 'none' else ''

    # ---- tables
    cols = ['file', 'scene', 'location', 'location_source', 'encounters', 'summons', 'story_battles', 'exits',
            'messages', 'messages_shown_inline', 'listing']
    with open(os.path.join(a.out, 'scenes.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    md = ['# Scenes — encounters, story battles and exits', '',
          'Made by `tools/scenes/so2script.py`. Encounters: arguments of the scene\'s `SetEncounter(rate, '
          'battlefield, group)` calls (rate 0 = no random battles; several values = set differently by story '
          'events). Group 0 picks a random group 1-8. World-map groups 32-58 are set by native code and are not '
          'shown here. See `EnemyParty/Battle Triggers.md`.', '',
          '"Summons" marks scenes where random battles are possible, i.e. where The Evil Melody, Enter the Hero '
          'and the Jack-in-the-box can start a fight (only in some of the story states when the rate changes).', '',
          '| File | Location | Encounters | Summons | Story battles | Exits to |', '|---|---|---|---|---|---|']
    for r in rows:
        md.append(f'| [{r["file"]}](scripts/{r["listing"].replace(" ", "%20")}) | {r["location"]} | '
                  f'{r["encounters"].replace("|", "/")} | {r["summons"]} | {r["story_battles"]} | {r["exits"]} |')
    open(os.path.join(a.out, 'scenes.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    total = sum(r['messages'] for r in rows); inl = sum(r['messages_shown_inline'] for r in rows)
    print(f'{len(rows)} scenes, {inl} inline dialog references ({total} messages stored) -> {a.out}')


if __name__ == '__main__':
    main()
