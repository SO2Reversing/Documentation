import numpy as np
F=[(0,0),(60,0),(115,-52),(98,-55),(122,-60)]
def decode(buf, stop_at_end=False):
    """Decode PS1 SPU-ADPCM bytes -> int16 numpy array, also returns (loop_start_sample, end_block)"""
    out=[]; s1=s2=0; loop=None
    for i in range(0,len(buf)-15,16):
        h=buf[i]; fl=buf[i+1]; f=min(h>>4,4); sh=h&15
        if sh>12: sh=9
        if fl&4 and loop is None: loop=len(out)
        f0,f1=F[f]
        for b in buf[i+2:i+16]:
            for nib in (b&15, b>>4):
                v=nib-16 if nib&8 else nib
                v=(v<<12)>>sh
                v=v+((s1*f0+s2*f1+32)>>6)
                v=max(-32768,min(32767,v)); out.append(v); s2=s1; s1=v
        if stop_at_end and fl&1: return np.array(out,np.int16),loop,i
    return np.array(out,np.int16),loop,None
def audio_score(x):
    x=x.astype(np.float64)
    if len(x)<200: return 0,1
    e=np.mean(x*x)+1e-9; d2=np.mean(np.diff(x,2)**2)
    clip=np.mean(np.abs(x)>=32767)
    return d2/e, clip   # real audio: smoothness ratio well below ~1, little clipping
