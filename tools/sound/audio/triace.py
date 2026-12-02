import struct
def find_instrsets(d):
    """VGMTrans TriAcePS1Scanner::searchForInstrSet heuristics"""
    out=[]; n=len(d)
    for i in range(0, n-0x100, 4):
        if d[i+3]!=0: continue
        fs,isz=struct.unpack_from('<IH',d,i)
        if struct.unpack_from('<I',d,i+8)[0]>0xFF: continue
        if isz<=0x20 or isz>0x4000 or i+isz>n-0x10: continue
        if fs<0x1000 or fs<=isz: continue
        if d[i+isz:i+isz+16]!=b'\0'*16: continue
        if struct.unpack_from('<I',d,i+isz-4)[0]!=0xFFFFFFFF: continue
        out.append(i)
    return out
def parse_instrset(d,o):
    fs,isz=struct.unpack_from('<IH',d,o); p=o+12; instrs=[]
    while p<o+isz and struct.unpack_from('<I',d,p)[0]!=0xFFFFFFFF:
        prog,bank,a1,a2,u6,nr=struct.unpack_from('<BBHHBB',d,p); rg=[]
        for r in range(nr):
            kl,kh,vl,vh,so,lo,att,st,fi,u17,u18=struct.unpack_from('<BBBBIIBbbBI',d,p+8+20*r)
            rg.append(dict(kl=kl,kh=kh,vl=vl,vh=vh,samp=so,loop=lo,att=att,semi=st,fine=fi,u17=u17,u18=u18))
        instrs.append(dict(prog=prog,bank=bank,adsr1=a1,adsr2=a2,u6=u6,rgns=rg)); p+=8+20*nr
    return dict(offset=o,size=fs,instr_size=isz,bankno=struct.unpack_from('<I',d,o+8)[0],instrs=instrs,samples=d[o+isz:o+fs])

def seq_programs(s):
    """list of (prog, bank) program changes used by a tri-Ace sequence (VGMTrans event table)"""
    import struct
    L={0x81:2,0x82:2,0x84:2,0x85:2,0x86:2,0x87:2,0x88:2,0x89:2,0x8A:2,0x8E:1,0x8F:1,0x90:2,0x92:2,0x93:2,0x94:4,0x95:2,0x96:2,0x97:5,0x99:2,0x9A:2,0x9B:6,0x9E:2,0x8D:0}
    progs=set(); seen=set()
    for t in range(32):
        to=struct.unpack_from('<H',s,0x16+6*t+4)[0]
        if not to: continue
        p=to
        while p+1<len(s):
            pat=struct.unpack_from('<H',s,p)[0]
            if pat==0xFFFF: break
            p+=2
            if pat in seen: continue
            seen.add(pat); q=pat; idn=0; iv=0
            while q<len(s):
                b=s[q]; q+=1
                if b<0x80:
                    q+=1
                    if not idn: q+=1
                    if not iv: q+=1
                elif b==0x80: break
                elif b==0x83: progs.add((s[q+1],s[q+2])); q+=3
                elif b==0x9E: idn,iv=s[q],s[q+1]; q+=2
                elif b in L: q+=L[b]
                else: break
    return progs
