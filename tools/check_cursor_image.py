"""Bounded installed CUR/ANI parsing, alpha, masks, hotspots and animation timing."""
from pathlib import Path
import struct
import audio_probe

ROOT=Path(__file__).resolve().parents[1]

def cur(bits=32):
    palette=b'' if bits>=24 else bytes((0,0,0,0,255,255,255,0))
    row={32:bytes((4,8,16,128,20,40,60,255)),24:bytes((4,8,16,20,40,60,0,0)),
         8:bytes((0,1,0,0)),4:bytes((1,0,0,0)),1:bytes((0x40,0,0,0))}[bits]
    dib=struct.pack('<IiiHHIIiiII',40,2,2,1,bits,0,0,0,0,2 if bits in (4,8) else 0,0)+palette+row+bytes((0x80,0,0,0))
    return struct.pack('<HHHBBBBHHII',0,2,1,2,1,0,0,1,0,len(dib),22)+dib

def chunk(tag,data):
    return tag+struct.pack('<I',len(data))+data+(b'\0' if len(data)%2 else b'')

def ani():
    header=struct.pack('<9I',36,2,3,0,0,0,0,6,3)
    data=b'ACON'+chunk(b'anih',header)+chunk(b'seq ',struct.pack('<3I',1,0,1))+chunk(b'rate',struct.pack('<3I',3,6,9))
    data+=chunk(b'LIST',b'fram'+chunk(b'icon',cur())+chunk(b'icon',cur(1)))
    return b'RIFF'+struct.pack('<I',len(data))+data

arrays='\n'.join('static const unsigned char '+name+'[]={'+','.join(map(str,value))+'};'
                 for name,value in [('rgba',cur()),('mono',cur(1)),('four',cur(4)),('eight',cur(8)),('rgb',cur(24)),('anim',ani())])
source='''#include <assert.h>
#include <stdio.h>
'''+f'#include "{(ROOT/"android/host/cursor_image.h").as_posix()}"\n'+arrays+'''
int main(int argc,char **argv){
 s2_cursor_image *c=cursor_image_decode(rgba,sizeof rgba);assert(c&&c->frames==1&&c->steps==1);
 assert(c->frame[0].w==2&&c->frame[0].h==1&&c->frame[0].x==1&&c->frame[0].y==0);
 assert(c->frame[0].pixels[0]==0x80100804u&&c->frame[0].pixels[1]==0xFF3C2814u);cursor_image_free(c);
 c=cursor_image_decode(mono,sizeof mono);assert(c&&c->frame[0].pixels[0]==0&&c->frame[0].pixels[1]==0xFFFFFFFFu);cursor_image_free(c);
 c=cursor_image_decode(four,sizeof four);assert(c&&c->frame[0].pixels[0]==0&&c->frame[0].pixels[1]==0xFFFFFFFFu);cursor_image_free(c);
 c=cursor_image_decode(eight,sizeof eight);assert(c&&c->frame[0].pixels[0]==0&&c->frame[0].pixels[1]==0xFFFFFFFFu);cursor_image_free(c);
 c=cursor_image_decode(rgb,sizeof rgb);assert(c&&c->frame[0].pixels[0]==0x00100804u&&c->frame[0].pixels[1]==0xFF3C2814u);cursor_image_free(c);
 unsigned char invert[sizeof mono];memcpy(invert,mono,sizeof mono);invert[70]=0xC0;
 c=cursor_image_decode(invert,sizeof invert);assert(c&&c->frame[0].pixels[0]==0xFFFFFFFFu);cursor_image_free(c);
 c=cursor_image_decode(anim,sizeof anim);assert(c&&c->frames==2&&c->steps==3);
 assert(c->sequence[0]==1&&c->sequence[1]==0&&c->rate[2]==9);
 assert(cursor_image_step(c,0)==0&&cursor_image_step(c,50000000)==1&&cursor_image_step(c,150000000)==2&&cursor_image_step(c,300000000)==0);cursor_image_free(c);
 for(size_t n=0;n<sizeof rgba;n++)assert(!cursor_image_decode(rgba,n));
 for(size_t n=0;n<sizeof anim;n++)assert(!cursor_image_decode(anim,n));
 unsigned char corrupt[sizeof anim];memcpy(corrupt,anim,sizeof anim);
 memset(corrupt+4,255,4);assert(!cursor_image_decode(corrupt,sizeof corrupt));
 memcpy(corrupt,anim,sizeof anim);memset(corrupt+80,255,4);c=cursor_image_decode(corrupt,sizeof corrupt);if(c)cursor_image_free(c);
 /* Each header byte damaged in turn: decode or reject, never read beyond a bound. */
 for(unsigned i=0;i<sizeof rgba;i++){unsigned char b[sizeof rgba];memcpy(b,rgba,sizeof b);b[i]^=255;c=cursor_image_decode(b,sizeof b);cursor_image_free(c);}
 for(int i=1;i<argc;i++){
  FILE *f=fopen(argv[i],"rb");assert(f);fseek(f,0,SEEK_END);long n=ftell(f);rewind(f);
  unsigned char *b=malloc(n);assert(b&&fread(b,1,n,f)==(size_t)n);fclose(f);
  c=cursor_image_decode(b,n);if(!c){fprintf(stderr,"rejected: %s\\n",argv[i]);return 2;}
  free(b);cursor_image_free(c);
 }
 puts("CUR palettes/alpha/masks/hotspots, ANI sequence/rate, malformed/truncated bounds: PASS");return 0;
}
'''
audio_probe.compile_probe('cursor-image',source,{},compiler_override=audio_probe.CLANG,
                          extra_flags=['/clang:--target=x86_64-pc-windows-msvc'])
