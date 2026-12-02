import json, subprocess, os, numpy as np, sys
m=json.load(open('/home/claude/psf/match.json'))
fix={'110 Mist Began to Form.psf':[2656],'120 Misty Rain.psf':[2646],'129 Ome of Hope.psf':[2678],'205 Hydrangea.psf':[2649]}
def secs(t):
    p=t.split(':'); return float(p[-1])+60*float(p[-2]) if len(p)>1 else float(p[0])
os.makedirs('psf_render',exist_ok=True)
for n,title,length,files in m:
    files=files or fix[n]; f=files[0]; L=secs(length); total=L+10
    raw=f'/tmp/psf_{f}.raw'
    subprocess.run(['/home/claude/psfrender/psfrender','/home/claude/psf/ex/'+n,raw,str(total)],capture_output=True,timeout=300,check=True)
    x=np.fromfile(raw,'<i2').reshape(-1,2).astype(np.float32); k=int(L*44100)
    if len(x)>k: x[k:]*=np.linspace(1,0,len(x)-k)[:,None]
    np.clip(x,-32768,32767).astype('<i2').tofile(raw)
    safe=''.join(c for c in title if c.isalnum() or c in " -'&().").strip()
    subprocess.run(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-f','s16le','-ar','44100','-ac','2','-i',raw,'-codec:a','libmp3lame','-q:a','5',f'psf_render/{f} - {safe}.mp3'],check=True)
    os.remove(raw); print(f, title, round(total,1), 'rms', int(np.sqrt((x**2).mean())), flush=True)
print('DONE', flush=True)
