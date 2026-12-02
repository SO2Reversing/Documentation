import struct, os, sys, collections
from PIL import Image
OUT=sys.argv[1] if len(sys.argv)>1 else 'itemtex'; os.makedirs(OUT,exist_ok=True)
names={}
for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'itemlist'),encoding='utf-8',errors='replace'):
    if ' - ' in line:
        k,v=line.split(' - ',1); 
        try: names[int(k.strip(),16)]=v.strip()
        except: pass
t=open('out/3000_0.raw','rb').read()
# map sector offsets in 4489 -> decompressed blocks: slz_log gives byte offsets within 4489
blocks=sorted(int(f.split('_')[1][:-4]) for f in os.listdir('out') if f.startswith('4489_') and f.endswith('.raw'))
def c15(v):
    r=(v&31)<<3; g=((v>>5)&31)<<3; b=((v>>10)&31)<<3
    return (r|r>>5, g|g>>5, b|b>>5, 0 if v==0 else 255)   # 0x0000 = transparent on PS1
def tim(d,o):
    assert struct.unpack_from('<I',d,o)[0]==0x10
    flags=struct.unpack_from('<I',d,o+4)[0]; bpp={0:4,1:8,2:16,3:24}[flags&3]; p=o+8; clut=None
    if flags&8:
        ln,cx,cy,cw,ch=struct.unpack_from('<IHHHH',d,p); clut=struct.unpack_from(f'<{cw*ch}H',d,p+12); p+=ln
    ln,ix,iy,iw,ih=struct.unpack_from('<IHHHH',d,p); px=d[p+12:p+12+iw*ih*2]
    w=iw*2*({4:2,8:1,16:0.5}[bpp]) if bpp!=16 else iw; w=int(iw*4 if bpp==4 else iw*2 if bpp==8 else iw)
    img=Image.new('RGBA',(w,ih))
    if bpp==8: img.putdata([c15(clut[b]) for b in px])
    elif bpp==4: img.putdata([c15(clut[(b>>s)&15]) for b in px for s in (0,4)])
    else: img.putdata([c15(v) for v in struct.unpack_from(f'<{iw*ih}H',px)])
    return img,bpp,(len(clut) if clut else 0),(ix,iy),(cx,cy) if clut else None
stats=collections.Counter(); rows=[]
n_items=0
for i in range(1024):
    so,sl=struct.unpack_from('<HH',t,0x38b8+4*i)
    if sl==0: continue
    start=so*2048; end=start+sl*2048
    inside=[b for b in blocks if start<=b<end]
    if len(inside)<2: stats['missing_model']+=1; continue
    d=open(f'out/4489_{inside[1]}.raw','rb').read()
    hdr=struct.unpack_from('<11I',d,0); o=hdr[6]
    if o==0: stats['no_texture (vertex colours only)']+=1; continue
    try:
        img,bpp,nc,vram,cv=tim(d,o)
    except Exception as e:
        stats['tim_fail']+=1; rows.append((i+1,'FAIL',str(e))); continue
    nm=names.get(i+1,f'item{i+1}')
    safe=''.join(c if c.isalnum() or c in ' -_' else '' for c in nm).strip().replace(' ','_')
    img.save(f'{OUT}/{i+1:04d}_{safe}.png'); stats[f'{bpp}bpp {img.size[0]}x{img.size[1]}']+=1; n_items+=1
    rows.append((i+1,nm,bpp,img.size,vram,cv))
print(n_items,'textures',dict(stats))
for r in rows[:12]: print(r)
