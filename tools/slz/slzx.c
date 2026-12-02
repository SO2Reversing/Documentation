// Scan each file for SLZ blocks (4-byte aligned), decompress with bounds checks.
// Output: out/<id>_<off>.raw ; prints: id off mode comp decomp next status
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
static uint32_t rd32(const uint8_t*p){return p[0]|p[1]<<8|p[2]<<16|(uint32_t)p[3]<<24;}
static int dec(const uint8_t*s,size_t sl,int mode,uint8_t*o,size_t ol,size_t*used){
  size_t si=0,oi=0; uint32_t flags=0;
  if(mode==0){ if(ol>sl) return -1; memcpy(o,s,ol); *used=ol; return 0; }
  while(oi<ol){
    if((flags>>=1)<=0xFFFF){ if(si>=sl) return -2; flags=0x00FF0000|s[si++]; }
    if(flags&1){ if(si>=sl) return -2; o[oi++]=s[si++]; }
    else { if(si+1>=sl) return -2; uint32_t pos=s[si++],len=s[si++];
      if(mode==2 && len>=0xF0){
        if(len>0xF0){ len=(len&0xF)+3; } else { len=pos+0x13; if(si>=sl) return -2; pos=s[si++]; }
        while(len--&&oi<ol) o[oi++]=(uint8_t)pos;
      } else { pos|=(len&0xF)<<8; len=(len>>4)+3; if(pos==0) pos=0x1000;
        while(len--&&oi<ol){ o[oi]=(pos>oi)?0:o[oi-pos]; oi++; } }
    }
  }
  *used=si; return 0;
}
int main(int argc,char**argv){
  FILE*bin=fopen(argv[1],"rb"); FILE*idx=fopen(argv[2],"r"); const char*od=argv[3];
  long id,off,len; char path[512];
  while(fscanf(idx,"%ld %ld %ld",&id,&off,&len)==3){
    uint8_t*b=malloc(len); fseek(bin,off,SEEK_SET); if(fread(b,1,len,bin)!=(size_t)len){printf("%ld readfail\n",id);continue;}
    for(long p=0;p+16<=len;p+=4){
      if(!(b[p]=='S'&&b[p+1]=='L'&&b[p+2]=='Z'&&b[p+3]<=3)) continue;
      uint32_t comp=rd32(b+p+4), dl=rd32(b+p+8), nx=rd32(b+p+12); int mode=b[p+3];
      if(dl==0||dl>0x400000||comp>len) { printf("%ld %ld %d %u %u %u badhdr\n",id,p,mode,comp,dl,nx); continue; }
      uint8_t*o=calloc(dl,1); size_t used=0;
      int r=dec(b+p+16,len-p-16,mode,o,dl,&used);
      printf("%ld %ld %d %u %u %u %s %zu\n",id,p,mode,comp,dl,nx,r==0?"ok":(r==-2?"overrun":(r==-3?"badref":"err")),used);
      if(r==0){ snprintf(path,sizeof path,"%s/%ld_%ld.raw",od,id,p); FILE*f=fopen(path,"wb"); fwrite(o,1,dl,f); fclose(f);
        long skip=((long)(16+used)+3)&~3L; if(skip>4) p+=skip-4; }
      free(o);
    }
    if(!(len>=4&&b[0]=='S'&&b[1]=='L'&&b[2]=='Z')){ snprintf(path,sizeof path,"%s/%ld_plain.bin",od,id); FILE*f=fopen(path,"wb"); fwrite(b,1,len,f); fclose(f); }
    free(b);
  }
}
