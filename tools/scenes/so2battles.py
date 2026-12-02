#!/usr/bin/env python3
"""so2battles.py - list every way Star Ocean: The Second Story (PS1, US, Disc 1) can start a battle.

Reads the disc image and reports, with the enemy names of each party:

  * the random-encounter groups (tables in the field overlay, file 3100) and which scenes select them;
  * every story battle in the scene scripts, with the party it starts;
  * the two music specialty summons (The Evil Melody, Enter the Hero) and the Jack-in-the-box item;
  * the enemy parties that none of these can start.

Usage:
  python3 so2battles.py --disc SO2.BIN --filetable ../../FileTable/Disk1FileTable.csv --out OUTDIR

Writes OUTDIR/battles.md (readable) and OUTDIR/battles.json. The findings and formats are described in
EnemyParty/Battle Triggers.md and Scenes/Script VM.md.

Needs ../text/so2text.py (file access and SLZ) and so2_cmd_args.json (command argument counts).
"""
import argparse, bisect, collections, json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'text'))
from so2text import GameFiles, slz, unpack          # noqa: E402

PARTY_FILE0 = 1405            # party n is file 1405 + n
BATTLEFIELD_FILE0 = 1347      # battlefield n is file 1347 + n
FIELD_OVERLAY, FIELD_BASE = 3100, 0x8002F810
ITEM_OVERLAY, ITEM_BASE = 3001, 0x80088000
ENC_TABLE = 0x80074FE0        # u32 pointers to 0-terminated s16 party lists, index = encounter group
EXCLUDE_FLAG8, EXCLUDE_FLAG10 = 0x80074CF0, 0x80074D70
HERO_TABLE = 0x800717A0       # Enter the Hero party list
EVIL_ADD = 0x800320F8         # addiu a2, a0, 551   (The Evil Melody: party = 551 + music level)
EVIL_MIN = 0x800320E8         # slti  v0, a0, 2     (needs music level >= 2)
JACK_ADD = 0x8008BDEC         # addiu v0, zero, 551 (Jack-in-the-box, item overlay 3001)
SCENES = range(3207, 4334)

CMD_ARGS = json.load(open(os.path.join(HERE, 'so2_cmd_args.json')))['args']


# ----------------------------------------------------------------------------------------------
# Native data
# ----------------------------------------------------------------------------------------------
class Image:
    def __init__(self, data, base):
        self.d, self.base = data, base

    def u32(self, a):
        return struct.unpack_from('<I', self.d, a - self.base)[0]

    def s16(self, a):
        return struct.unpack_from('<h', self.d, a - self.base)[0]

    def imm(self, a):                       # signed 16-bit immediate of the instruction at a
        return struct.unpack_from('<h', self.d, a - self.base)[0]

    def s16_list(self, a, limit=200):
        out = []
        while len(out) < limit and self.s16(a):
            out.append(self.s16(a)); a += 2
        return out


def encounter_groups(ov):
    groups = {}
    for k in range(0, 64):
        p = ov.u32(ENC_TABLE + 4 * k)
        if p == 0:
            continue
        if not ov.base <= p < ov.base + len(ov.d):
            break
        groups[k] = ov.s16_list(p)
    return groups


def party_names(files, party):
    """Enemy names of a party file: the 0-terminated name sits 76 bytes into each 96-byte stat record."""
    d = files.get(PARTY_FILE0 + party)
    if not d:
        return []
    out = []
    for m in re.finditer(rb'[A-Z][A-Za-z0-9 \-\'.]{2,20}\x00', d):
        o = m.start() - 76
        if o < 0:
            continue
        hp, mp, exp, fol = struct.unpack_from('<4I', d, o)
        if 0 < hp < 100000000 and mp < 1000000 and exp < 100000000 and fol < 10000000:
            out.append(m.group()[:-1].decode())
    return out


# ----------------------------------------------------------------------------------------------
# Scene scripts
# ----------------------------------------------------------------------------------------------
def script_words(files, n):
    raw = files.get(n)
    if not raw or len(raw) < 12:
        return None
    count = struct.unpack_from('<I', raw)[0]
    if not 1 <= count <= 16:
        return None
    parts = dict(struct.unpack_from('<II', raw, 4 + 8 * i) for i in range(count))
    if 1 not in parts or raw[parts[1]:parts[1] + 3] != b'SLZ':
        return None
    s, _ = slz(raw, parts[1])
    code_size = struct.unpack_from('<I', s)[0]
    return list(struct.unpack_from(f'<{code_size // 4}I', s, 0x1C))


PUSH = {0x12, 0x13, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F}
POP1 = {1, 2, 3, 4, 5, 6, 7, 8, 0x22, 0x16, 0x4A, 0x4C} | set(range(0x24, 0x47, 2)) | set(range(0x4E, 0x5F, 2))
POP2 = {0x38, 0x3A}
TWO_WORDS = {0x10, 0x13, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x21} | set(range(0x23, 0x46, 2)) | set(range(0x4D, 0x60, 2))
STORES = {0x22, 0x1A, 0x21, 1, 2, 3, 4, 5, 6, 7, 8, 0x47, 0x48, 0x61, 0x62, 0x63}


def cmd_args(word):
    return CMD_ARGS.get(f'{word >> 24:02x}.{(word >> 16) & 0xFF:02x}', 0)


def length(ws, i):
    x = ws[i]; op = x >> 24
    if op >= 0x64:
        if x & 0x800000:
            return 1
        n = cmd_args(x)
        return 1 + n // 2 if n else 1          # arg 0 in the operand, the rest 2 per word
    if op in TWO_WORDS:
        return 2
    if op in (0x61, 0x62, 0x63):
        return 2 + ws[i + 1]
    return 1


class Script:
    """One scene script, decoded into instructions, with a small backward data-flow resolver."""
    def __init__(self, n, ws):
        self.n, self.ws = n, ws
        self.ins = []; i = 0
        while i < len(ws):
            L = length(ws, i); self.ins.append(i); i += L
        self.pos = {i: k for k, i in enumerate(self.ins)}
        self.funcs = [i for i in self.ins if ws[i] == 0x18000000]
        self.memo = {}

    def func(self, i):
        k = bisect.bisect_right(self.funcs, i) - 1
        a = self.funcs[k] if k >= 0 else 0
        b = self.funcs[k + 1] if k + 1 < len(self.funcs) else len(self.ws)
        return a, b

    def nparams(self, entry):
        k = entry + 2; c = 0
        while k < len(self.ws) and (self.ws[k] >> 24) in range(1, 9):
            c += 1; k += 1
        return c

    def effect(self, i):
        x = self.ws[i]; op = x >> 24
        if op in PUSH: return 1
        if op in POP1: return -1
        if op in POP2: return -2
        if op == 0x14: return -self.nparams(x & 0xFFFFFF)
        if op >= 0x64 and x & 0x800000: return -cmd_args(x)
        return 0

    # -- resolver: returns a set of ints, or tuples describing what could not be resolved
    def slot(self, at, d, depth=0):
        """value in stack slot d (0 = top) just before instruction `at`"""
        k = self.pos[at] - 1; a, _ = self.func(at)
        while k >= 0 and self.ins[k] >= a:
            i = self.ins[k]; op = self.ws[i] >> 24
            if op in PUSH:
                if d == 0:
                    return self.pushed(i, depth)
                d -= 1
            elif op in (0x15, 0x17):
                break
            else:
                d -= self.effect(i)
            k -= 1
        return {('unresolved', self.n, at)}

    def pushed(self, i, depth):
        x = self.ws[i]; op = x >> 24
        if op == 0x12: return {x & 0xFFFFFF}
        if op == 0x13: return {self.ws[i + 1]}
        if op == 0x0E: return {('flag', x & 0xFFFFFF)}
        if x & 0x800000: return self.local(i, x & 0xFFFF, depth)
        if x & 0xFFFF == 0: return self.acc(i, depth)
        return {('global', x & 0xFFFF)}

    def acc(self, i, depth):
        """value of the accumulator G[0] before instruction i"""
        k = self.pos[i] - 1; a, _ = self.func(i)
        while k >= 0 and self.ins[k] >= a:
            j = self.ins[k]; x = self.ws[j]; op = x >> 24
            if op == 0x14: return self.returns(x & 0xFFFFFF, depth + 1)
            if op in (0x1A, 0x21) and x & 0x80FFFF == 0: return {self.ws[j + 1]}
            if op in (0x22, 1, 2, 3, 4, 5, 6, 7, 8) and x & 0x80FFFF == 0: return self.slot(j, 0, depth + 1)
            if op >= 0x64: return {('command result', f'{op:02x}', self.n, j)}
            if op in (0x19, 0x1B, 0x1C, 0x1D, 0x38, 0x3A, 0x49, 0x4A, 0x4B, 0x4C) or 0x23 <= op <= 0x60:
                return {('computed', self.n, j)}
            if op in (0x15, 0x17): break
            k -= 1
        return {('unresolved', self.n, i)}

    def returns(self, entry, depth):
        key = ('ret', entry)
        if key in self.memo or depth > 6: return self.memo.get(key, {('depth',)})
        self.memo[key] = {('recursion',)}
        a, b = self.func(entry); out = set()
        for j in self.ins[self.pos.get(entry, 0):]:
            if j >= b: break
            if self.ws[j] >> 24 == 0x17: out |= self.acc(j, depth + 1)
        self.memo[key] = out or {('no return', self.n, entry)}
        return self.memo[key]

    def local(self, i, off, depth):
        if depth > 6: return {('depth',)}
        a, b = self.func(i); np_ = self.nparams(a); out = set()
        for j in self.ins[self.pos[a]:]:
            if j >= b: break
            x = self.ws[j]; op = x >> 24
            if not (x & 0x800000 and x & 0xFFFF == off and op in STORES): continue
            if op in range(1, 9) and a + 2 <= j < a + 2 + np_:
                out |= self.param(a, np_ - 1 - (j - a - 2), depth + 1)
            elif op in (0x22,) or op in range(1, 9): out |= self.slot(j, 0, depth + 1)
            elif op in (0x1A, 0x21): out.add(self.ws[j + 1])
            elif op in (0x61, 0x62, 0x63): out |= set(self.ws[j + 2:j + 2 + self.ws[j + 1]])
            else: out.add(('computed', self.n, j))
        return out or {('undefined local', self.n, i)}

    def param(self, entry, p, depth):
        key = ('par', entry, p)
        if key in self.memo or depth > 6: return self.memo.get(key, {('depth',)})
        self.memo[key] = {('recursion',)}
        np_ = self.nparams(entry); out = set()
        for j in self.ins:
            if self.ws[j] == 0x14000000 | entry:
                out |= self.slot(j, np_ - 1 - p, depth + 1)
        self.memo[key] = out or {('no caller', self.n, entry)}
        return self.memo[key]


def signed(v):
    return v - (1 << 32) if isinstance(v, int) and v >= 1 << 31 else v


def is_wrapper(ws, i):                    # enter; frame; 3 x pop-to-local; if (p0) b7(p0, p1, p2)
    return ws[i] == 0x18000000 and i + 10 < len(ws) and ws[i + 10] == 0xB7800000


def is_set_encounter(ws, i):              # enter; frame 0x10; ...; G[0x25] = p0; G[0x12] = p1; G[0x14] = p2
    return ws[i] == 0x18000000 and i + 8 < len(ws) and ws[i + 1] == 0x10 and ws[i + 6] == 0x22020025 \
        and ws[i + 8] == 0x22010012


# ----------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description='List every battle trigger of Star Ocean 2 (PS1, US, Disc 1).')
    ap.add_argument('--disc', required=True); ap.add_argument('--filetable', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    files = GameFiles(a.disc, a.filetable)
    os.makedirs(a.out, exist_ok=True)
    loc = {}
    textfile = os.path.join(a.out, 'text.jsonl')
    if os.path.exists(textfile):          # optional: location names from so2text.py output
        for line in open(textfile, encoding='utf-8'):
            r = json.loads(line)
            if r['source'] == 'scene': loc[r['file']] = r['location']

    ov = Image(unpack(files.get(FIELD_OVERLAY)), FIELD_BASE)
    item_ov = Image(unpack(files.get(ITEM_OVERLAY)), ITEM_BASE)
    groups = encounter_groups(ov)
    excl8, excl10 = ov.s16_list(EXCLUDE_FLAG8), ov.s16_list(EXCLUDE_FLAG10)
    hero = [ov.s16(HERO_TABLE + 2 * k) for k in range(8)]
    evil_add, evil_min, jack = ov.imm(EVIL_ADD), ov.imm(EVIL_MIN), item_ov.imm(JACK_ADD)
    evil = {lv: evil_add + lv for lv in range(evil_min, 11)}

    names = {}
    def nm(p):
        if p not in names: names[p] = party_names(files, p)
        return ', '.join(sorted(set(names[p]), key=names[p].index)) or '?'

    set_enc = {}; battles = []
    for n in SCENES:
        ws = script_words(files, n)
        if not ws: continue
        s = Script(n, ws)
        wrappers = {i for i in s.ins if is_wrapper(ws, i)}
        setters = {i for i in s.ins if is_set_encounter(ws, i)}
        for i in s.ins:
            x = ws[i]; op = x >> 24
            if op == 0x14 and x & 0xFFFFFF in setters:
                set_enc.setdefault(n, []).append(tuple(sorted(map(str, s.slot(i, d))) for d in (2, 1, 0)))
            elif op == 0x14 and x & 0xFFFFFF in wrappers:
                battles.append((n, i, 'b7', s.slot(i, 2), s.slot(i, 1)))
            elif op in (0xBC, 0xED) and x & 0x800000:
                k = 3 if op == 0xBC else 2
                battles.append((n, i, f'{op:02x}', s.slot(i, k - 1), s.slot(i, k - 2)))

    # parties each method can reach
    reach = collections.defaultdict(set)
    for g, lst in groups.items():
        for p in lst: reach[p].add(f'group {g}')
    for n, i, kind, party, bf in battles:
        for p in party:
            if isinstance(p, int): reach[signed(p)].add(f'script {n}')
    for lv, p in evil.items(): reach[p].add(f'Evil Melody level {lv}')
    for p in hero: reach[p].add('Enter the Hero')
    reach[jack].add('Jack-in-the-box')
    all_parties = [p for p in range(1, 1969 - PARTY_FILE0) if files.get(PARTY_FILE0 + p)]   # files 1406-1968

    # ---- report
    L = ['# Battle triggers — Star Ocean: The Second Story (PS1, US, Disc 1)', '',
         'Made by `tools/scenes/so2battles.py`. See `EnemyParty/Battle Triggers.md` for how each method works.', '',
         f'Party n = file {PARTY_FILE0} + n, battlefield n = file {BATTLEFIELD_FILE0} + n.', '',
         '## Random-encounter groups (field overlay, table at 0x80074fe0)', '',
         'Group 0 is treated as group 1. Duplicate entries weight the random pick.', '',
         '| Group | Parties | Enemies |', '|---|---|---|']
    for g, lst in groups.items():
        L.append(f'| {g} | {", ".join(map(str, lst))} | {"; ".join(dict.fromkeys(nm(p) for p in lst))} |')
    L += ['', f'Skipped while flag bit 0x08 is set: {", ".join(map(str, excl8))}.',
          f'Skipped while flag bit 0x10 is set: {", ".join(map(str, excl10))}.', '',
          '## Music specialty and items', '',
          f'* **The Evil Melody** (Trumpet 1, effect 7): party = {evil_add} + music level, only if the level is at '
          f'least {evil_min}.', '']
    L += ['  | Level | Party | Enemy |', '  |---|---|---|']
    for lv in range(0, 11):
        p = evil_add + lv
        L.append(f'  | {lv} | {p} | {nm(p)}{"" if lv in evil else " — *never summoned: level below " + str(evil_min) + "*"} |')
    L += ['', f'* **Enter the Hero** (Violin 1, effect 13): random from the first ⌊7(level−1)/9⌋+1 of '
          f'{", ".join(map(str, hero))} (level ≥ 2).',
          f'* **Jack-in-the-box** (item 41, effect 33): party {jack} ({nm(jack)}), 50% chance, only where '
          'random battles are possible.', '',
          '## Story battles in the scene scripts', '',
          '| Scene file | Location | Code | Party | Enemies | Battlefield |', '|---|---|---|---|---|---|']
    for n, i, kind, party, bf in battles:
        ps = sorted((signed(p) for p in party if isinstance(p, int)), key=int)
        other = [p for p in party if not isinstance(p, int)]
        bfs = sorted(signed(b) for b in bf if isinstance(b, int))
        L.append(f'| {n} | {loc.get(n, "")} | {i:#x} ({kind}) | {", ".join(map(str, ps))}'
                 f'{" + computed" if other else ""} | {"; ".join(dict.fromkeys(nm(p) for p in ps if p > 0))} | '
                 f'{", ".join(map(str, bfs))} |')
    L += ['', '## Scenes that set random encounters', '',
          'Arguments of the scene\'s set-encounter routine: rate, battlefield, group (0 = random group 1-8).', '',
          '| Scene file | Location | Calls |', '|---|---|---|']
    for n, calls in set_enc.items():
        L.append(f'| {n} | {loc.get(n, "")} | ' + '; '.join('(' + ', '.join('/'.join(v) for v in c) + ')'
                                                         for c in calls) + ' |')
    unreached = [p for p in all_parties if p not in reach]
    L += ['', '## Parties with no trigger found', '',
          'Not in any encounter group, not started by any script battle (literal or traced), and not a music or '
          'item summon. Arena battles (scene 3512) compute parties 268-361 from the chosen rank; those formulas '
          'are listed in Battle Triggers.md and are counted as reachable here.', '',
          '| Party | File | Enemies |', '|---|---|---|']
    arena = set(range(268, 306)) | set(range(312, 362))
    for p in unreached:
        if p in arena: continue
        L.append(f'| {p} | {PARTY_FILE0 + p} | {nm(p)} |')
    open(os.path.join(a.out, 'battles.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    json.dump({'groups': groups, 'exclude_flag8': excl8, 'exclude_flag10': excl10,
               'evil_melody': evil, 'enter_the_hero': hero, 'jack_in_the_box': jack,
               'story_battles': [{'file': n, 'at': i, 'command': k,
                                  'party': sorted(map(str, p)), 'battlefield': sorted(map(str, b))}
                                 for n, i, k, p, b in battles],
               'set_encounter': {n: c for n, c in set_enc.items()},
               'unreached': [p for p in unreached if p not in arena],
               'names': {p: names.get(p) or party_names(files, p) for p in all_parties}},
              open(os.path.join(a.out, 'battles.json'), 'w'), indent=1)
    print(f'{len(groups)} encounter groups, {len(battles)} story battles, {len(set_enc)} scenes set encounters, '
          f'{len([p for p in unreached if p not in arena])} parties without a trigger -> {a.out}')


if __name__ == '__main__':
    main()
