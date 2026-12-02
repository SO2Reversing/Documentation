"""Convert Star Ocean 2 inventory item models (file 4489) to glTF (.glb) and render previews.

Model block layout (offsets are header words 0-6):
  0 faces    : 32-byte records, u16[16]
               [0] flags  0x01 flat colour, 0x02 per-corner colour, 0x04 flat shading,
                          0x08 smooth shading, 0x10 textured, 0x20/0x40/0x80 unknown render flags
               [1..3] vertex idx  [4..6] normal idx  [7..9] shading/normal idx
               [10..12] colour idx (ffff = unused)  [13..15] UV idx (ffff = unused)
  1 vertices : s16 x, y, z, pad
  2 normals  : s16 x, y, z, pad (4096 = 1.0)
  3 ?        : 8-byte entries (face normals / lighting)
  4 colours  : u8 r, g, b, pad
  5 UVs      : u8 u, v
  6 texture  : Sony TIM (0 = untextured)
"""
import struct, json, os, sys
import numpy as np
from PIL import Image

OUT = sys.argv[1] if len(sys.argv) > 1 else 'models'


def c15(v):
    r, g, b = v & 31, (v >> 5) & 31, (v >> 10) & 31
    return (r << 3 | r >> 2, g << 3 | g >> 2, b << 3 | b >> 2, 0 if v == 0 else 255)


def read_tim(d, o):
    flags = struct.unpack_from('<I', d, o + 4)[0]
    bpp = {0: 4, 1: 8, 2: 16}[flags & 3]
    p = o + 8
    clut = None
    if flags & 8:
        ln, _, _, cw, ch = struct.unpack_from('<IHHHH', d, p)
        clut = struct.unpack_from(f'<{cw * ch}H', d, p + 12)
        p += ln
    ln, _, _, iw, ih = struct.unpack_from('<IHHHH', d, p)
    px = d[p + 12:p + 12 + iw * ih * 2]
    if bpp == 8:
        w, data = iw * 2, [c15(clut[b]) for b in px]
    elif bpp == 4:
        w, data = iw * 4, [c15(clut[(b >> s) & 15]) for b in px for s in (0, 4)]
    else:
        w, data = iw, [c15(v) for v in struct.unpack_from(f'<{iw * ih}H', px)]
    img = Image.new('RGBA', (w, ih))
    img.putdata(data)
    return img


def parse_model(d):
    h = struct.unpack_from('<11I', d, 0)
    tex_end = h[6] if h[6] else len(d)
    verts = np.array([struct.unpack_from('<3h', d, o) for o in range(h[1], h[2], 8)], dtype=np.float32)
    cols = [d[o:o + 3] for o in range(h[4], h[5], 4)]
    uvs = [(d[o], d[o + 1]) for o in range(h[5], tex_end - 1, 2)]
    tex = read_tim(d, h[6]) if h[6] else None
    tris = []  # (flags, [3 positions], [3 uv or None], [3 rgb])
    for o in range(h[0], h[1], 32):
        r = struct.unpack_from('<16H', d, o)
        f = r[0]
        if max(r[1:4]) >= len(verts):
            continue
        if r[11] != 0xFFFF:
            c = [cols[i] for i in r[10:13]]
        elif r[10] != 0xFFFF:
            c = [cols[r[10]]] * 3
        else:
            c = [b'\xff\xff\xff'] * 3
        uv = [uvs[i] for i in r[13:16]] if (f & 0x10 and r[13] != 0xFFFF and tex is not None) else None
        tris.append((f, verts[list(r[1:4])], uv, [tuple(x) for x in c]))
    return tris, tex


def to_glb(tris, tex, path, name):
    # PS1: y points down. Flip y, scale the +-500 cube to +-1.
    groups = {True: [], False: []}
    for t in tris:
        groups[t[2] is not None].append(t)
    bin_ = bytearray()
    accessors, views, prims, materials = [], [], [], []

    def add(arr, comp, typ, target=34962):
        nonlocal bin_
        while len(bin_) % 4:
            bin_ += b'\0'
        views.append({'buffer': 0, 'byteOffset': len(bin_), 'byteLength': arr.nbytes, 'target': target})
        bin_ += arr.tobytes()
        acc = {'bufferView': len(views) - 1, 'componentType': comp, 'count': len(arr), 'type': typ}
        if typ == 'VEC3' and comp == 5126:
            acc['min'] = arr.min(0).tolist()
            acc['max'] = arr.max(0).tolist()
        accessors.append(acc)
        return len(accessors) - 1

    images, textures = [], []
    if tex is not None:
        import io
        b = io.BytesIO()
        tex.save(b, 'PNG')
        png = b.getvalue()
        while len(bin_) % 4:
            bin_ += b'\0'
        views.append({'buffer': 0, 'byteOffset': len(bin_), 'byteLength': len(png)})
        bin_ += png
        images.append({'bufferView': len(views) - 1, 'mimeType': 'image/png'})
        textures.append({'source': 0, 'sampler': 0})
    for textured, ts in groups.items():
        if not ts:
            continue
        pos = np.array([p for t in ts for p in t[1]], dtype=np.float32) / 500.0
        pos[:, 1] *= -1
        # flipping y mirrors the model, so reverse winding to keep faces outward
        pos = pos.reshape(-1, 3, 3)[:, ::-1].reshape(-1, 3).copy()
        col = np.array([c for t in ts for c in t[3]], dtype=np.float32).reshape(-1, 3, 3)[:, ::-1].reshape(-1, 3) / 255.0
        attrs = {'POSITION': add(pos, 5126, 'VEC3'), 'COLOR_0': add(np.ascontiguousarray(col), 5126, 'VEC3')}
        mat = {'pbrMetallicRoughness': {'baseColorFactor': [1, 1, 1, 1], 'metallicFactor': 0, 'roughnessFactor': 1},
               'doubleSided': True}
        if textured:
            uv = np.array([(u / tex.width, v / tex.height) for t in ts for (u, v) in t[2]], dtype=np.float32)
            uv = uv.reshape(-1, 3, 2)[:, ::-1].reshape(-1, 2)
            attrs['TEXCOORD_0'] = add(np.ascontiguousarray(uv), 5126, 'VEC2')
            mat['pbrMetallicRoughness']['baseColorTexture'] = {'index': 0}
            mat['alphaMode'] = 'MASK'
        materials.append(mat)
        prims.append({'attributes': attrs, 'material': len(materials) - 1, 'mode': 4})
    while len(bin_) % 4:
        bin_ += b'\0'
    g = {'asset': {'version': '2.0', 'generator': 'SO2 item_to_gltf'},
         'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0, 'name': name}],
         'meshes': [{'name': name, 'primitives': prims}], 'materials': materials,
         'accessors': accessors, 'bufferViews': views, 'buffers': [{'byteLength': len(bin_)}]}
    if images:
        g.update(images=images, textures=textures,
                 samplers=[{'magFilter': 9728, 'minFilter': 9728, 'wrapS': 33071, 'wrapT': 33071}])
    js = json.dumps(g, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    with open(path, 'wb') as f:
        f.write(struct.pack('<III', 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(bin_)))
        f.write(struct.pack('<II', len(js), 0x4E4F534A) + js)
        f.write(struct.pack('<II', len(bin_), 0x004E4942) + bytes(bin_))


def render(tris, tex, size=320, yaw=-0.6, pitch=0.35):
    """Small software rasteriser: z-buffer, texture sampling, simple lighting."""
    cy, sy, cp, sp = np.cos(yaw), np.sin(yaw), np.cos(pitch), np.sin(pitch)
    R = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]) @ np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    img = np.zeros((size, size, 3), np.float32)
    img[:] = (0.16, 0.17, 0.2)
    zb = np.full((size, size), np.inf, np.float32)
    texa = np.asarray(tex, dtype=np.float32) / 255 if tex is not None else None
    light = np.array([0.4, -0.6, -0.7])
    light /= np.linalg.norm(light)
    for f, P, uv, C in tris:
        P = (P / 500.0) @ R.T
        n = np.cross(P[1] - P[0], P[2] - P[0])
        nl = np.linalg.norm(n)
        if nl == 0:
            continue
        shade = 0.45 + 0.55 * abs(np.dot(n / nl, light))
        sx = P[:, 0] * size * 0.42 + size / 2
        sy_ = P[:, 1] * size * 0.42 + size / 2
        x0, x1 = int(max(0, np.floor(sx.min()))), int(min(size - 1, np.ceil(sx.max())))
        y0, y1 = int(max(0, np.floor(sy_.min()))), int(min(size - 1, np.ceil(sy_.max())))
        if x0 > x1 or y0 > y1:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        den = (sy_[1] - sy_[2]) * (sx[0] - sx[2]) + (sx[2] - sx[1]) * (sy_[0] - sy_[2])
        if abs(den) < 1e-9:
            continue
        w0 = ((sy_[1] - sy_[2]) * (xs - sx[2]) + (sx[2] - sx[1]) * (ys - sy_[2])) / den
        w1 = ((sy_[2] - sy_[0]) * (xs - sx[2]) + (sx[0] - sx[2]) * (ys - sy_[2])) / den
        w2 = 1 - w0 - w1
        m = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        if not m.any():
            continue
        z = w0 * P[0, 2] + w1 * P[1, 2] + w2 * P[2, 2]
        yy, xx = np.nonzero(m)
        yy_, xx_ = yy + y0, xx + x0
        zz = z[m]
        vis = zz < zb[yy_, xx_]
        if not vis.any():
            continue
        yy_, xx_, zz = yy_[vis], xx_[vis], zz[vis]
        a, b, c = w0[m][vis], w1[m][vis], w2[m][vis]
        col = np.array(C, np.float32) / 255
        rgb = a[:, None] * col[0] + b[:, None] * col[1] + c[:, None] * col[2]
        if uv is not None and texa is not None:
            U = np.array(uv, np.float32)
            u = a * U[0, 0] + b * U[1, 0] + c * U[2, 0]
            v = a * U[0, 1] + b * U[1, 1] + c * U[2, 1]
            t = texa[np.clip(v.astype(int), 0, texa.shape[0] - 1), np.clip(u.astype(int), 0, texa.shape[1] - 1)]
            keep = t[:, 3] > 0
            yy_, xx_, zz, rgb, t = yy_[keep], xx_[keep], zz[keep], rgb[keep], t[keep]
            rgb = t[:, :3] * np.minimum(rgb / 0.5, 1.0) if (f & 3) else t[:, :3]
        zb[yy_, xx_] = zz
        img[yy_, xx_] = np.clip(rgb * shade, 0, 1)
    return Image.fromarray((img * 255).astype(np.uint8))


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    names = {}
    for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'itemlist'), encoding='utf-8', errors='replace'):
        if ' - ' in line:
            k, v = line.split(' - ', 1)
            try:
                names[int(k.strip(), 16)] = v.strip()
            except ValueError:
                pass
    t = open('out/3000_0.raw', 'rb').read()
    blocks = sorted(int(f.split('_')[1][:-4]) for f in os.listdir('out') if f.startswith('4489_') and f.endswith('.raw'))
    which = [int(x) for x in sys.argv[2].split(',')] if len(sys.argv) > 2 else range(1, 1025)
    n = 0
    for item in which:
        so, sl = struct.unpack_from('<HH', t, 0x38b8 + 4 * (item - 1))
        inside = [b for b in blocks if so * 2048 <= b < (so + sl) * 2048]
        if len(inside) < 2:
            continue
        d = open(f'out/4489_{inside[1]}.raw', 'rb').read()
        tris, tex = parse_model(d)
        nm = names.get(item, f'item{item}')
        safe = ''.join(ch if ch.isalnum() or ch in ' -_' else '' for ch in nm).strip().replace(' ', '_')
        to_glb(tris, tex, f'{OUT}/{item:04d}_{safe}.glb', nm)
        render(tris, tex).save(f'{OUT}/{item:04d}_{safe}.png')
        n += 1
    print(n, 'models written to', OUT)
