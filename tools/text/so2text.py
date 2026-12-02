#!/usr/bin/env python3
"""so2text.py - extract and catalogue all text of Star Ocean: The Second Story (PS1, US, Disc 1).

Reads the game files straight from the disc image (or from a folder of extracted files),
decodes every text source the game has, and writes:

  text.jsonl      one JSON record per message (machine readable, lossless: includes the raw bytes)
  text.csv        the same records for spreadsheets
  index.md        what is where, ID scheme, categories, statistics
  locations/      one Markdown file per location, scenes in file order, shared messages left out
  common.md       messages shared by many scenes (money, "X acquired.", ...), each listed once
  items.md        item names, one-line help and full descriptions, by item number
  spells.md       spell one-line help (file 2271)
  menus.md        camp / shop / system menu strings (files 2983 - 3025, 3000)
  catalogs.md     the name table of file 4034 and the system messages of file 14
  report.txt      checks: undecodable glyphs, unknown codes, round-trip test results

Usage:
  python3 so2text.py --disc SO2.BIN --filetable Disk1FileTable.csv --out OUTDIR
  python3 so2text.py --files DIR --out OUTDIR        (DIR holds files named N, N.bin or N_plain.bin)
  python3 so2text.py --disc ... --filetable ... --scene 3502   (print one scene to the terminal)

The formats are documented in Text/Text Formats.md in the SO2Reversing documentation.
Glyph bitmaps are turned into characters with so2text_glyphs.json (kept next to this script).
"""
import argparse, collections, csv, hashlib, json, os, re, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------------
SCENE_FIRST, SCENE_LAST = 3207, 4333     # scene files (the game loads file 3207 + scene number)
MENU_FILES = [2983, 2987, 2991, 2995, 2999, 3005, 3007, 3009, 3011, 3013, 3015, 3017, 3019, 3025]
ITEM_NAME_FILE, ITEM_DESC_FILE = 3000, 4489
HELP_FILES = {2271: 'spell', 2272: 'item'}
NAME_TABLE_FILE, SYSTEM_FILE = 4034, 14
DEBUG_SCENES = {3207, 3208, 3209, 3210, 4033}   # debug rooms (Japanese debug text, 'Fanzine...' title)

# Party order used by the name codes (scene code 12 counts from 0, menu code 6 from 1).
NAMES = ['Claude', 'Rena', 'Celine', 'Bowman', 'Dias', 'Precis', 'Ashton', 'Leon', 'Opera', 'Ernest',
         'Noel', 'Chisato']

# The system font: every scene font holds these glyphs in this order (276 of them; the debug
# scenes 3207 - 3210 hold all 400). Slots 0x106 and up are replaced by custom glyphs in some scenes,
# so they are only trusted when the bitmap matches (see glyph_map).
SYSTEM_FONT = (
    '「、。をぁぃぅぇぉゃゅょっゎあいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわんが'
    'ぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽヲァィゥェォャュョッーアイウエオカキクケコサシスセソタチツテトナニヌネノ'
    'ハヒフヘホマミムメモヤユヨラリルレロワンヴガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポヵヶヮ0123456789-.'
    'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz・・??!!))]]>>』(([[<<『 =:;、,/ \''
    '逃通常選択戦闘勝負本来処理入恋愛度友情最高値＋４３２１一低泥靴盗賊手設定一覧金誰聖杯全員外人数体力魔回復取得曲不安暗森後塔城'
    '追跡三味線声系恐怖方近時使予前仕様荘厳絵津軽音源付属ＰＳ用多分緑弾思広他小上聴仲間決感変更準備○Ｋ告白角」半「」♥終新日部以'
    '約専再開始了実行未置×：何済')
assert len(SYSTEM_FONT) == 400
SHARED_SLOTS = 0x106          # system-font slots that are the same in every scene font

# Control codes: value - 0x4000. (tag, number of parameter bytes)
SCENE_CODES = {   # scene / catalogue text, renderer 0x8005d1c8 (file 3100), jump table 0x80073274
    0: ('\n', 0), 1: ('wait', 0), 2: ('page', 0), 3: ('color', 1), 4: ('c4', 1), 5: ('c5', 0),
    6: ('c6', 2), 7: ('party', 1), 8: ('c8', 0), 9: ('c9', 0), 10: ('c10', 0), 11: ('c11', 0),
    12: ('name', 1), 13: ('c13', 1), 14: ('num', 1), 15: ('c15', 1)}
MENU_CODES = {    # menu files, item descriptions and help lines
    0: ('\n', 0),        # new line
    6: ('name1', 1),     # character name, counting from 1 (1 Claude ... 12 Chisato)
    9: ('insert', 0),    # a string filled in by the game: item, skill or character name, a number
    12: ('button', 1)}   # controller button icon, parameter = button number

# --------------------------------------------------------------------------------------------
# File access
# --------------------------------------------------------------------------------------------
class GameFiles:
    """Gives the bytes of game file N, from the disc image or from a folder of extracted files."""
    def __init__(self, disc=None, filetable=None, folder=None):
        self.folder = folder
        self.disc = open(disc, 'rb') if disc else None
        self.table = {}
        if filetable:
            for line in open(filetable, encoding='utf-8-sig'):
                if line.lower().startswith('index:'):     # "index: 0, Loc: .., Loc(File Offset): N, ..."
                    vals = dict(kv.split(':', 1) for kv in (c.strip() for c in line.split(',')) if ':' in kv)
                    vals = {k.strip(): v.strip() for k, v in vals.items()}
                    self.table[int(vals['index'])] = (int(vals['Loc(File Offset)']), int(vals['len(bytes)']))
                elif line[:1].isdigit():                  # plain CSV: index, Loc, sectors, offset, len(sectors), len(bytes)
                    cols = [c.strip() for c in line.split(',')]
                    self.table[int(cols[0])] = (int(cols[3]), int(cols[5]))

    def get(self, n):
        if self.disc is not None and n in self.table:
            off, ln = self.table[n]
            self.disc.seek(off)
            return self.disc.read(ln)
        for name in (f'{n}', f'{n}.bin', f'{n}_plain.bin'):
            p = os.path.join(self.folder or '.', name)
            if os.path.exists(p):
                return open(p, 'rb').read()
        return None


# --------------------------------------------------------------------------------------------
# SLZ decompression (see SLZ/SLZ Compression.md)
# --------------------------------------------------------------------------------------------
def slz(buf, off=0):
    """Decompress the SLZ block at off. Returns (data, offset of the next 4-byte aligned block)."""
    if buf[off:off + 3] != b'SLZ':
        raise ValueError(f'no SLZ block at {off:#x}')
    mode = buf[off + 3]
    comp, size, _ = struct.unpack_from('<III', buf, off + 4)
    s = buf[off + 16:off + 16 + comp]
    nxt = (off + 16 + comp + 3) & ~3
    if mode == 0:
        return bytes(s[:size]), nxt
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
        else:                                           # back-reference, window starts zero-filled
            pos |= (ln & 0xF) << 8; n = (ln >> 4) + 3
            if pos == 0:
                pos = 0x1000
            for _ in range(n):
                if len(o) >= size:
                    break
                o.append(0 if pos > len(o) else o[-pos])
    return bytes(o), nxt


def unpack(buf):
    """A file that starts with an SLZ block -> its decompressed contents; otherwise unchanged."""
    return slz(buf, 0)[0] if buf[:3] == b'SLZ' else buf


# --------------------------------------------------------------------------------------------
# Glyphs
# --------------------------------------------------------------------------------------------
GLYPHS = {bytes.fromhex(k): v['char'] for k, v in
          json.load(open(os.path.join(HERE, 'so2text_glyphs.json'), encoding='utf-8'))['glyphs'].items()}


class Font:
    """A glyph set: u32 count, u32 rows (12), count width bytes, count x rows x u16 bitmaps."""
    def __init__(self, buf, off=0, system_order=False):
        self.count, self.rows = struct.unpack_from('<II', buf, off)
        n = self.count
        self.widths = buf[off + 8:off + 8 + n]
        size = self.rows * 2
        bm = buf[off + 8 + n:off + 8 + n + n * size]
        self.bitmaps = [bm[i * size:(i + 1) * size] for i in range(n)]
        self.chars = []
        self.unknown = []
        for i, b in enumerate(self.bitmaps):
            ch = GLYPHS.get(b)
            if ch is None and system_order and i < SHARED_SLOTS:
                ch = SYSTEM_FONT[i]                     # same slot, other drawing style (file 4034, 4320)
            if ch is None:
                ch = f'{{g{i:x}}}'
                self.unknown.append(i)
            self.chars.append(ch)

    def char(self, i):
        return self.chars[i] if 0 <= i < len(self.chars) else f'{{g{i:x}}}'


# --------------------------------------------------------------------------------------------
# Text decoding
# --------------------------------------------------------------------------------------------
def tokens(data, codes):
    """Bytes -> list of tokens: ('g', glyph), ('c', code, params...), ('end',).
    One byte if < 0x80, else two bytes: (b0 & 0x7F) | (b1 << 7). Values >= 0x4000 are codes."""
    out = []; j = 0
    while j < len(data):
        v = data[j]; j += 1
        if v >= 0x80:
            if j >= len(data):
                out.append(('bad', v)); break
            v = (v & 0x7F) | (data[j] << 7); j += 1
        if v == 0:
            out.append(('end',)); continue
        if v < 0x4000:
            out.append(('g', v - 1))
        else:
            code = v - 0x4000
            npar = codes.get(code, ('', 0))[1]
            out.append(('c', code) + tuple(data[j:j + npar])); j += npar
    return out


def encode(toks):
    """Inverse of tokens(); used to prove the decoding is lossless."""
    out = bytearray()
    def val(v):
        out.extend([v] if v < 0x80 else [0x80 | (v & 0x7F), v >> 7])
    for t in toks:
        if t[0] == 'end':
            out.append(0)
        elif t[0] == 'g':
            val(t[1] + 1)
        elif t[0] == 'c':
            val(0x4000 + t[1]); out.extend(t[2:])
        else:
            out.append(t[1])
    return bytes(out)


def render(toks, font, codes, *, readable):
    """Tokens -> text. raw form keeps every code as {tag:params}; readable form fills in names,
    marks highlighted text with *, and drops box/end codes."""
    s = []
    for t in toks:
        if t[0] == 'g':
            s.append(font.char(t[1]))
        elif t[0] == 'end':
            if not readable:
                s.append('{end}')
        elif t[0] == 'bad':
            s.append(f'{{bad:{t[1]:02x}}}')
        else:
            code, par = t[1], t[2:]
            tag = codes.get(code, (f'x{code:x}', 0))[0]
            if tag == '\n':
                s.append('\n'); continue
            if readable:
                if tag == 'name' and par[0] < len(NAMES):
                    s.append(NAMES[par[0]]); continue
                if tag == 'name1' and 1 <= par[0] <= len(NAMES):
                    s.append(NAMES[par[0] - 1]); continue
                if tag == 'color' and par[0] in (0, 1):
                    s.append('*'); continue
                if tag in ('page', 'c5', 'c11'):
                    continue
                if tag == 'wait':
                    s.append(' [wait] '); continue
            s.append('{' + tag + (':' + ','.join(map(str, par)) if par else '') + '}')
    return ''.join(s).rstrip() if readable else ''.join(s)


# --------------------------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------------------------
class Msg:
    __slots__ = ('id', 'source', 'file', 'group', 'index', 'data', 'toks', 'font', 'codes', 'extra')

    def __init__(self, source, file, group, index, data, font, codes, **extra):
        self.source, self.file, self.group, self.index = source, file, group, index
        self.id = f'{file}:{index}' if group is None else f'{file}:{group}.{index}'
        self.data, self.font, self.codes, self.extra = data, font, codes, extra
        self.toks = tokens(data, codes)

    def text(self, readable=True):
        return render(self.toks, self.font, self.codes, readable=readable)


def scene_messages(files, n):
    """Scene file: u32 count, count x (u32 type, u32 offset). Type 1 = script SLZ, then the font SLZ.
    Script: 0x1C-byte header (u32 code size, u32, u32, u32 message count, ...), event code,
    count x u16 message offsets (from the end of the table), the messages."""
    raw = files.get(n)
    if raw is None or len(raw) < 12:
        return None
    count = struct.unpack_from('<I', raw)[0]
    if not 1 <= count <= 16:
        return None
    parts = dict(struct.unpack_from('<II', raw, 4 + 8 * i) for i in range(count))
    if 1 not in parts or raw[parts[1]:parts[1] + 3] != b'SLZ':
        return None
    script, nxt = slz(raw, parts[1])
    fontdata, _ = slz(raw, nxt)
    font = Font(fontdata, system_order=True)
    code_size, _, _, nmsg = struct.unpack_from('<4I', script)
    table = 0x1C + code_size
    offs = struct.unpack_from(f'<{nmsg}H', script, table)
    base = table + 2 * nmsg
    ends = list(offs[1:]) + [len(script) - base]
    msgs = [Msg('scene', n, None, i, script[base + a:base + b], font, SCENE_CODES)
            for i, (a, b) in enumerate(zip(offs, ends))]
    return msgs, font


def menu_messages(files, n, source='menu'):
    """Menu file (SLZ): u32 table offset T, u32 font offset, ...; u32 group offsets from T
    (count = first offset / 4); each group is a run of 0-terminated strings."""
    d = unpack(files.get(n))
    T, F = struct.unpack_from('<II', d)
    font = Font(d, F)
    first = struct.unpack_from('<I', d, T)[0]
    groups = [T + o for o in struct.unpack_from(f'<{first // 4}I', d, T)]
    msgs = []
    for g, start in enumerate(groups):
        end = groups[g + 1] if g + 1 < len(groups) else F
        blob = d[start:end]
        k = 0; i = 0; p = 0
        # split into 0-terminated strings, but a 0 that is a parameter byte must not split
        while p < len(blob):
            q = p
            while q < len(blob):
                v = blob[q]
                if v == 0:
                    break
                if v >= 0x80:
                    v = (v & 0x7F) | (blob[q + 1] << 7); q += 2
                else:
                    q += 1
                if v >= 0x4000:
                    q += MENU_CODES.get(v - 0x4000, ('', 0))[1]
            if q >= len(blob):
                if any(blob[p:]):
                    msgs.append(Msg(source, n, g, k, blob[p:], font, MENU_CODES)); k += 1
                break
            msgs.append(Msg(source, n, g, k, blob[p:q + 1], font, MENU_CODES)); k += 1
            p = q + 1
            # the padding at the end of a group is zeros: stop when only zeros remain
            if not any(blob[p:]):
                break
    return msgs, font, d


def help_messages(files, n):
    """2048-byte records: 0-terminated text at +0, font at +0x80. Record k = item / spell k + 1."""
    d = files.get(n)
    msgs = []
    for k in range(len(d) // 2048):
        rec = d[k * 2048:(k + 1) * 2048]
        if struct.unpack_from('<I', rec, 0x84)[0] != 12:
            continue
        font = Font(rec, 0x80)
        text = rec[:rec.index(0) + 1] if 0 in rec[:0x80] else rec[:0x80]
        msgs.append(Msg('help', n, None, k + 1, text, font, MENU_CODES, kind=HELP_FILES[n]))
    return msgs


def item_messages(files, names):
    """Item descriptions: file 3000 holds 1024 x (u16 sector, u16 sectors) into file 4489 at 0x38B8.
    Each item starts with an SLZ block: u32 0x10, u32 text offset, u32 font offset, u32 size,
    u16 width, u16 height (title image, 4 bpp). Text = u32 (always 4), 0-terminated bytes."""
    d3000 = unpack(files.get(ITEM_NAME_FILE))
    big = files.get(ITEM_DESC_FILE)
    msgs = []
    for k in range(1024):
        sec, nsec = struct.unpack_from('<HH', d3000, 0x38B8 + 4 * k)
        off = sec * 2048
        if off >= len(big) or big[off:off + 3] != b'SLZ':
            continue
        d, _ = slz(big, off)
        hdr, toff, foff = struct.unpack_from('<III', d)
        if hdr != 0x10:
            continue
        font = Font(d, foff)
        body = d[toff + 4:foff]
        body = body[:body.index(0) + 1] if 0 in body else body
        msgs.append(Msg('item_desc', ITEM_DESC_FILE, None, k + 1, body, font, MENU_CODES,
                        name=names.get(k + 1, ''), lead=struct.unpack_from('<I', d, toff)[0]))
    return msgs


def name_table_messages(files):
    """File 4034: u32 offset of SLZ 1, u32 offset of SLZ 2 (font). SLZ 1 = (u16 id, u16 offset) pairs
    ending with id 0xFFFF, more data (not text), then 0-terminated texts. Ids 3000+ are items."""
    raw = files.get(NAME_TABLE_FILE)
    o1, o2 = struct.unpack_from('<II', raw)
    d, _ = slz(raw, o1)
    fd, _ = slz(raw, o2)
    font = Font(fd, system_order=True)
    ents = []
    while True:                                         # ends with id 0xFFFF
        ident, off = struct.unpack_from('<HH', d, 4 * len(ents))
        if ident == 0xFFFF:
            break
        ents.append((ident, off))
    msgs = []
    for i, (ident, off) in enumerate(ents):
        end = d.index(0, off) + 1
        msgs.append(Msg('name_table', NAME_TABLE_FILE, None, i, d[off:end], font, SCENE_CODES, table_id=ident))
    return msgs


class AsciiFont:
    """File 14's 96-glyph font is printable ASCII from the space (glyph = ASCII - 0x20)."""
    count = 96; unknown = []
    def char(self, i):
        return chr(i + 0x20) if 0 <= i < 96 else f'{{g{i:x}}}'


def system_messages(files):
    """File 14 (SLZ): (u16 id, u16 offset) pairs, then 0-terminated texts in the ASCII font."""
    d = unpack(files.get(SYSTEM_FILE))
    first = struct.unpack_from('<HH', d, 0)[1]
    msgs = []
    for i in range(first // 4):
        ident, off = struct.unpack_from('<HH', d, 4 * i)
        if off >= len(d):
            break
        end = d.index(0, off) + 1
        msgs.append(Msg('system', SYSTEM_FILE, None, i, d[off:end], AsciiFont(), MENU_CODES, table_id=ident))
    return msgs


# --------------------------------------------------------------------------------------------
# Cataloguing
# --------------------------------------------------------------------------------------------
CJK = re.compile(r'[぀-ヿ一-鿿]')


def banner(m):
    """Location title card: a scene message starting with colour 15 (e.g. 『Arlia Village』)."""
    t = m.toks
    if not (t and t[0][0] == 'c' and t[0][1] == 3 and len(t[0]) > 2 and t[0][2] == 15):
        return None
    s = re.sub(r'\{[^}]*\}', '', m.text(readable=True)).replace('*', '').strip()
    pre, sep, rest = s.partition('『')
    if sep:
        inner = rest.replace('』', '').strip()
        s = f'{pre.strip()} {inner}'.strip() if pre.strip() and not pre.strip().endswith("'s") else (pre + inner).strip()
    return s or None


def classify(text, source, is_banner=False):
    """Category and speaker of a readable message."""
    if is_banner:
        return 'title', ''
    if source != 'scene':
        return {'menu': 'menu', 'help': 'help', 'item_desc': 'description',
                'name_table': 'name', 'system': 'system'}[source], ''
    if not text:
        return 'empty', ''
    letters = len(re.findall(r'[A-Za-z]', text)); cjk = len(CJK.findall(text))
    if cjk > letters:
        return 'japanese', ''
    first, sep, rest = text.partition('「')
    speaker = ''
    if sep and '\n' not in first and 0 < len(first) <= 60 and not first.startswith(' '):
        speaker = first.strip()
    if re.search(r'^\s*・', text, re.M):
        return 'choice', speaker
    if speaker:
        return 'dialog', speaker
    if re.search(r'acquired\.?\*?$|^MONEY|FOL$|Fol acquired|Pickpocket', text.strip(), re.M) or \
            re.fullmatch(r'[\s\d\-\{\}a-z:,]*\S.*', text) and text.startswith('{num'):
        return 'system', ''
    return 'narration', ''


def scene_order_locations(scenes):
    """Location of each scene: its own banner, else the last banner seen in file order (inferred)."""
    loc = {}; last = None
    for n in sorted(scenes):
        msgs = scenes[n]
        b = None
        for m in msgs:
            b = banner(m) or b
        if b:
            loc[n] = (b, 'banner')
            last = None if n in DEBUG_SCENES else b      # debug rooms do not name the scenes after them
        elif last:
            loc[n] = (last, 'inferred')
        else:
            loc[n] = ('(unknown)', 'none')
    return loc


def md_escape(s):
    return s.replace('|', '\\|')


def md_message(mid, text, speaker):
    body = text[len(speaker) + 1:] if speaker and text.startswith(speaker + '「') else text
    lines = body.split('\n')
    head = f'`{mid}` ' + (f'**{speaker}:** ' if speaker else '')
    out = [head + lines[0]]
    out += ['    ' + l if l.strip() else '' for l in lines[1:]]
    return '  \n'.join(out)


def safe_name(s):
    return re.sub(r'[^A-Za-z0-9 \-\'&.,()]+', '', s).strip()[:60] or 'unnamed'


# --------------------------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description='Extract and catalogue the text of Star Ocean 2 (PS1, US, Disc 1).')
    ap.add_argument('--disc', help='SO2.BIN (the game data file of Disc 1)')
    ap.add_argument('--filetable', help='file table CSV (FileTable/Disk1FileTable.csv)')
    ap.add_argument('--files', help='folder with extracted files named N, N.bin or N_plain.bin')
    ap.add_argument('--out', help='output folder')
    ap.add_argument('--scene', type=int, help='only print one scene file to the terminal')
    ap.add_argument('--raw', action='store_true', help='with --scene: keep every control code')
    ap.add_argument('--common', type=int, default=10,
                    help='a scene message used by at least this many scenes goes to common.md (default 10)')
    a = ap.parse_args()
    if not (a.disc and a.filetable) and not a.files:
        ap.error('give --disc and --filetable, or --files')
    files = GameFiles(a.disc, a.filetable, a.files)

    if a.scene:
        res = scene_messages(files, a.scene)
        if not res:
            sys.exit(f'file {a.scene} has no scene text')
        for m in res[0]:
            print(f'--- {m.id}\n{m.text(readable=not a.raw)}')
        return
    if not a.out:
        ap.error('--out is needed')
    os.makedirs(os.path.join(a.out, 'locations'), exist_ok=True)

    # ---- read everything
    report = collections.Counter(); unknown_glyphs = collections.Counter(); unknown_codes = collections.Counter()
    scenes = {}
    for n in range(SCENE_FIRST, SCENE_LAST + 1):
        try:
            res = scene_messages(files, n)
        except Exception as e:                       # noqa: keep going, but report
            report[f'scene {n} failed: {e}'] += 1
            continue
        if res:
            scenes[n] = res[0]
            for i in res[1].unknown:
                unknown_glyphs[f'scene {n} glyph {i:#x}'] += 1
    menus = {}
    for n in MENU_FILES + [ITEM_NAME_FILE]:
        menus[n] = menu_messages(files, n)
    item_names = {}
    names_group = menus[ITEM_NAME_FILE][0]
    for m in names_group:
        if m.group == 3:
            item_names[m.index] = m.text()
    helps = {n: help_messages(files, n) for n in HELP_FILES}
    items = item_messages(files, item_names)
    table = name_table_messages(files)
    system = system_messages(files)

    every = [m for ms in scenes.values() for m in ms] + [m for v in menus.values() for m in v[0]] + \
            [m for v in helps.values() for m in v] + items + table + system

    # ---- checks: lossless round trip, unknown codes, undecodable glyphs
    for m in every:
        report['messages'] += 1
        if encode(m.toks) != m.data:
            report['round-trip FAILED'] += 1
        for t in m.toks:
            if t[0] == 'c' and t[1] not in m.codes:
                unknown_codes[f'{m.source} code {t[1]}'] += 1
            if t[0] == 'g' and m.font.char(t[1]).startswith('{g'):
                unknown_glyphs[f'{m.source} {m.id} glyph {t[1]:#x}'] += 1
            if t[0] == 'bad':
                report['truncated two-byte value'] += 1

    # ---- catalogue scenes
    loc = scene_order_locations(scenes)
    raw_count = collections.Counter(m.text(readable=False) for ms in scenes.values() for m in ms)
    shared_scenes = collections.defaultdict(set)
    for n, ms in scenes.items():
        for m in ms:
            shared_scenes[m.text(readable=False)].add(n)
    common_ids = {}
    for k, (raw, sc) in enumerate(sorted(((r, s) for r, s in shared_scenes.items() if len(s) >= a.common),
                                         key=lambda x: (-len(x[1]), x[0]))):
        common_ids[raw] = f'C{k + 1:04d}'

    records = []
    def rec(m, **kw):
        text = m.text(readable=True)
        cat, speaker = classify(text, m.source, m.source == 'scene' and banner(m) is not None)
        r = {'id': m.id, 'source': m.source, 'file': m.file, 'group': m.group, 'index': m.index,
             'scene': m.file - SCENE_FIRST if m.source == 'scene' else None,
             'location': '', 'location_source': '', 'category': cat, 'speaker': speaker,
             'text': text, 'raw': m.text(readable=False), 'bytes': m.data.hex(),
             'common_id': None, 'shared_by_scenes': None}
        r.update(m.extra); r.update(kw)
        records.append(r)
        return r

    for n in sorted(scenes):
        for m in scenes[n]:
            raw = m.text(readable=False)
            rec(m, location=loc[n][0], location_source=loc[n][1], common_id=common_ids.get(raw),
                shared_by_scenes=len(shared_scenes[raw]))
    for n in sorted(menus):
        for m in menus[n][0]:
            rec(m)
    for n in sorted(helps):
        for m in helps[n]:
            rec(m, name=item_names.get(m.index, '') if n == 2272 else '')
    for m in items:
        rec(m)
    for m in table:
        rec(m)
    for m in system:
        rec(m)

    # ---- machine readable
    with open(os.path.join(a.out, 'text.jsonl'), 'w', encoding='utf-8') as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    cols = ['id', 'source', 'file', 'group', 'index', 'scene', 'location', 'location_source', 'category',
            'speaker', 'text', 'raw', 'bytes', 'common_id', 'shared_by_scenes', 'name', 'kind', 'table_id', 'lead']
    with open(os.path.join(a.out, 'text.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
        w.writeheader()
        for r in records:
            w.writerow(r)

    # ---- locations/*.md: one file per run of consecutive scene files with the same location
    # (generic titles such as "House" or "Inn" recur in different towns, so runs are not merged)
    by_loc = []
    for n in sorted(scenes):
        if by_loc and by_loc[-1][0] == loc[n][0]:
            by_loc[-1][1].append(n)
        else:
            by_loc.append((loc[n][0], [n]))
    scene_recs = collections.defaultdict(list)
    for r in records:
        if r['source'] == 'scene':
            scene_recs[r['file']].append(r)
    loc_files = []
    for place, ns in by_loc:
        fname = f'{ns[0]} {safe_name(place)}.md'
        loc_files.append((fname, place, ns))
        out = [f'# {place}', '',
               f'Scene files: {", ".join(map(str, ns))}. Messages are in stored order (`file:message`).',
               f'Messages shared by {a.common}+ scenes are in `../common.md` and are left out here.', '']
        for n in ns:
            src = loc[n][1]
            rs = scene_recs[n]
            kept = [r for r in rs if not r['common_id'] and r['category'] != 'empty']
            out.append(f'## Scene file {n} (scene {n - SCENE_FIRST})' +
                       (' — location inferred from an earlier scene' if src == 'inferred' else ''))
            out.append(f'{len(rs)} messages, {len(rs) - len(kept)} shared or empty not shown.')
            out.append('')
            for r in kept:
                tag = '' if r['category'] in ('dialog', 'narration') else f' _[{r["category"]}]_'
                out.append(md_message(r['id'], r['text'], r['speaker']) + tag)
                out.append('')
        open(os.path.join(a.out, 'locations', fname), 'w', encoding='utf-8').write('\n'.join(out))

    # ---- common.md
    out = ['# Messages shared by many scenes', '',
           f'Each message here is stored in {a.common} or more scene files. `text.jsonl` links every copy '
           'to its entry through `common_id`.', '', '| Id | Scenes | Text |', '|---|---|---|']
    first_rec = {}
    for r in records:
        if r['common_id'] and r['common_id'] not in first_rec:
            first_rec[r['common_id']] = r
    for cid in sorted(first_rec):
        r = first_rec[cid]
        out.append(f'| {cid} | {r["shared_by_scenes"]} | {md_escape(r["text"]).replace(chr(10), "<br>")} |')
    open(os.path.join(a.out, 'common.md'), 'w', encoding='utf-8').write('\n'.join(out) + '\n')

    # ---- items.md
    help_item = {m.index: m.text() for m in helps[2272]}
    desc = {m.index: m.text() for m in items}
    out = ['# Items', '', 'Name from file 3000 (group 3), one-line help from file 2272 (record = item number), '
           'full description from file 4489 (located through the index in file 3000).', '']
    for k in sorted(set(item_names) | set(help_item) | set(desc)):
        if k == 0:
            continue
        out.append(f'## {k}. {item_names.get(k, "")}')
        if help_item.get(k):
            out.append(f'_{help_item[k]}_  `2272:{k}`')
        if desc.get(k):
            out.append('')
            out.append('  \n'.join(desc[k].split('\n')) + f'  `4489:{k}`')
        out.append('')
    open(os.path.join(a.out, 'items.md'), 'w', encoding='utf-8').write('\n'.join(out))

    # ---- spells.md
    out = ['# Spell help lines (file 2271)', '', '| Record | Text |', '|---|---|']
    for m in helps[2271]:
        out.append(f'| {m.index} | {md_escape(m.text())} |')
    open(os.path.join(a.out, 'spells.md'), 'w', encoding='utf-8').write('\n'.join(out) + '\n')

    # ---- menus.md
    digests = {}
    out = ['# Menu text (files 2983 - 3025 and 3000)', '',
           'Each file holds groups of strings. Ids are `file:group.string`.', '']
    for n in sorted(menus):
        msgs, font, d = menus[n]
        h = hashlib.md5(d).hexdigest()
        out.append(f'## File {n}')
        if h in digests:
            out.append(f'Identical to file {digests[h]}.'); out.append(''); continue
        digests[h] = n
        if n == ITEM_NAME_FILE:
            out.append('Group 3 is the item names (see `items.md`).')
        cur = None
        for m in msgs:
            if n == ITEM_NAME_FILE and m.group == 3:
                continue
            if m.group != cur:
                cur = m.group; out.append(''); out.append(f'### Group {cur}'); out.append('')
            t = m.text()
            out.append(f'- `{m.id}` ' + (t.replace('\n', ' / ') if t.strip() else '_(empty)_'))
        out.append('')
    open(os.path.join(a.out, 'menus.md'), 'w', encoding='utf-8').write('\n'.join(out))

    # ---- catalogs.md
    out = ['# Other text tables', '', '## Name table (file 4034)', '',
           'Pairs of (id, text). Every id is an item: item number = id − 2999 (3000 = item 1, Magic Canvas; 2999 = "(None)").',
           '', '| Entry | Id | Text |', '|---|---|---|']
    for m in table:
        out.append(f'| {m.index} | {m.extra["table_id"]} | {md_escape(m.text()).replace(chr(10), "<br>")} |')
    out += ['', '## System messages (file 14)', '', 'Sound and new-game settings, in a 96-glyph ASCII font.', '',
            '| Entry | Id | Text |', '|---|---|---|']
    for m in system:
        out.append(f'| {m.index} | {m.extra["table_id"]} | {md_escape(m.text()).replace(chr(10), "<br>")} |')
    open(os.path.join(a.out, 'catalogs.md'), 'w', encoding='utf-8').write('\n'.join(out) + '\n')

    # ---- index.md
    cats = collections.Counter(r['category'] for r in records if r['source'] == 'scene')
    srcs = collections.Counter(r['source'] for r in records)
    out = ['# Star Ocean: The Second Story (PS1, US, Disc 1) — all text', '',
           'Made by `tools/text/so2text.py`. The formats are described in `Text/Text Formats.md`.', '',
           '## How to find things', '',
           '* Every message has an id `file:message` (menus: `file:group.string`). The file is the game file '
           'number on the disc; the message number is its place in that file\'s table, which is what the game '
           'uses to refer to it.',
           '* `text.jsonl` / `text.csv` hold every message with all fields, including the raw bytes.',
           '* `locations/` holds the scene text, one file per location, scenes in file order.',
           '* Scene locations come from the title card shown on entering ("banner"). Scenes without one get the '
           'last title before them in file order ("inferred"), so check those.',
           '* Messages stored in many scenes are in `common.md` once.', '',
           '## Fields', '',
           '| Field | Meaning |', '|---|---|',
           '| id | `file:message` (menus `file:group.string`, items `4489:item`, help lines `2271:record`, `2272:item`) |',
           '| source | scene, menu, help, item_desc, name_table, system |',
           '| file / group / index | where it is stored |',
           '| scene | scene number = file − 3207 (the number the game\'s loader uses) |',
           '| location, location_source | title card of the scene (banner), the last one before it (inferred), or none |',
           '| category | scene messages: dialog, narration, choice, system, title, japanese, empty |',
           '| speaker | the name before 「 in dialog (party names filled in) |',
           '| text | readable: names filled in, *highlight*, [wait], other codes as {tag:params} |',
           '| raw | every glyph and control code, codes as {tag:params}, {end} for the terminator |',
           '| bytes | the stored bytes, hex (exact; raw text cannot tell twin glyphs such as the two "?" apart) |',
           '| common_id, shared_by_scenes | the common.md entry and how many scenes store this message |',
           '| name / kind / table_id / lead | item name (help lines, descriptions), help kind, table id (4034, 14), '
           'item description lead word |', '',
           '## Contents', '', '| Source | Messages |', '|---|---|']
    for s, c in srcs.most_common():
        out.append(f'| {s} | {c} |')
    out += ['', '| Scene category | Messages |', '|---|---|']
    for s, c in cats.most_common():
        out.append(f'| {s} | {c} |')
    out += ['', f'{len(scenes)} scene files, {len(by_loc)} locations, {len(common_ids)} shared messages.', '',
            '## Locations', '', '| File | Location | Scene files | How named |', '|---|---|---|---|']
    for fname, place, ns in loc_files:
        how = 'banner' if any(loc[n][1] == 'banner' for n in ns) else loc[ns[0]][1]
        rng = f'{ns[0]}' if len(ns) == 1 else f'{ns[0]} – {ns[-1]} ({len(ns)})'
        out.append(f'| [{fname}](locations/{fname.replace(" ", "%20")}) | {md_escape(place)} | {rng} | {how} |')
    open(os.path.join(a.out, 'index.md'), 'w', encoding='utf-8').write('\n'.join(out) + '\n')

    # ---- report
    lines = [f'messages: {report["messages"]}', f'round-trip failures: {report["round-trip FAILED"]}',
             f'truncated values: {report["truncated two-byte value"]}', '',
             'scene files that could not be read:'] + [k for k in report if k.startswith('scene ')] + \
            ['', f'unknown control codes ({sum(unknown_codes.values())}):'] + \
            [f'  {k}: {v}' for k, v in unknown_codes.most_common()] + \
            ['', f'glyphs with no character ({len(unknown_glyphs)} places):'] + \
            [f'  {k}' for k in sorted(unknown_glyphs)]
    open(os.path.join(a.out, 'report.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print(f'{report["messages"]} messages, {len(scenes)} scenes, {len(by_loc)} locations; '
          f'round-trip failures {report["round-trip FAILED"]}; unknown codes {sum(unknown_codes.values())}; '
          f'glyphs without character {len(unknown_glyphs)} -> {a.out}')


if __name__ == '__main__':
    main()
