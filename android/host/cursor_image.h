/* Original cursor assets supplied by the player's installation. Independent
 * CUR/DIB and RIFF ACON decoder; no bundled game artwork. */
#ifndef S2_CURSOR_IMAGE_H
#define S2_CURSOR_IMAGE_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
enum { S2_CURSOR_SIDE=128, S2_CURSOR_FRAMES=64, S2_CURSOR_STEPS=256 };
typedef struct { unsigned w,h,x,y; uint32_t *pixels; } s2_cursor_frame;
typedef struct {
    unsigned frames,steps,sequence[S2_CURSOR_STEPS],rate[S2_CURSOR_STEPS];
    s2_cursor_frame frame[S2_CURSOR_FRAMES];
} s2_cursor_image;
static unsigned cursor_u16(const uint8_t *p) { return p[0]|(unsigned)p[1]<<8; }
static uint32_t cursor_u32(const uint8_t *p) { return cursor_u16(p)|(uint32_t)cursor_u16(p+2)<<16; }
static void cursor_image_free(s2_cursor_image *c)
{ if(c){for(unsigned n=0;n<c->frames;n++)free(c->frame[n].pixels);free(c);} }
static int cursor_dib(const uint8_t *p,size_t n,unsigned hx,unsigned hy,int icon,s2_cursor_frame *out)
{
    if(n<40)return 0;
    unsigned header=cursor_u32(p),w=cursor_u32(p+4),height=cursor_u32(p+8),bits=cursor_u16(p+14);
    if(header<40||header>n||!w||w>S2_CURSOR_SIDE||!height||(height&1)||height>2*S2_CURSOR_SIDE||
       cursor_u16(p+12)!=1||cursor_u32(p+16)||(bits!=1&&bits!=4&&bits!=8&&bits!=24&&bits!=32))return 0;
    unsigned h=height/2,colors=bits<=8?(1u<<bits):0;
    unsigned used=cursor_u32(p+32);if(used){if(used>colors)return 0;colors=used;}
    if(icon){hx=w/2;hy=h/2;}if(hx>=w||hy>=h)return 0;
    size_t start=(size_t)header+4*colors,row=((w*bits+31)/32)*4,mask=((w+31)/32)*4;
    if(start>n||row*h>n-start||mask*h>n-start-row*h)return 0;
    uint32_t *rgba=calloc(w*h,sizeof *rgba);
    uint8_t *inverse=bits==1?calloc(w*h,1):NULL;
    if(!rgba||(bits==1&&!inverse)){free(rgba);free(inverse);return 0;}
    int alpha=0,has_inverse=0;
    if(bits==32)for(unsigned y=0;y<h;y++)for(unsigned x=0;x<w;x++)alpha|=p[start+y*row+x*4+3];
    for(unsigned y=0;y<h;y++)for(unsigned x=0;x<w;x++){
        const uint8_t *src=p+start+(h-y-1)*row,*color;
        unsigned a=255;
        if(bits<=8){unsigned k=bits==8?src[x]:bits==4?(src[x/2]>>((1-x%2)*4))&15:(src[x/8]>>(7-x%8))&1;
            if(k>=colors){free(rgba);free(inverse);return 0;}color=p+header+4*k;
        }else color=src+x*(bits/8);
        int transparent=(p[start+row*h+(h-y-1)*mask+x/8]>>(7-x%8))&1;
        if(bits==32&&alpha)a=color[3];else if(transparent)a=0;
        /* Android's transparent overlay cannot invert a SurfaceView below it.
         * Preserve the invert cursor's shape with white ink and a black rim
         * (the shipped edit.cur), rather than making it disappear. */
        if(bits==1&&transparent&&color[0]==255&&color[1]==255&&color[2]==255){
            inverse[y*w+x]=1;has_inverse=1;a=255;
        }
        rgba[y*w+x]=(uint32_t)a<<24|(uint32_t)color[2]<<16|(uint32_t)color[1]<<8|color[0];
    }
    if(has_inverse)for(unsigned y=0;y<h;y++)for(unsigned x=0;x<w;x++)if(inverse[y*w+x]){
        for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++){
            int xx=(int)x+dx,yy=(int)y+dy;
            if(xx>=0&&yy>=0&&(unsigned)xx<w&&(unsigned)yy<h&&!(rgba[yy*w+xx]>>24))rgba[yy*w+xx]=0xFF000000u;
        }
    }
    free(inverse);*out=(s2_cursor_frame){w,h,hx,hy,rgba};return 1;
}
static int cursor_cur(const uint8_t *p,size_t n,s2_cursor_frame *out)
{
    if(n<6||cursor_u16(p)|| (cursor_u16(p+2)!=2&&cursor_u16(p+2)!=1))return 0;
    unsigned count=cursor_u16(p+4);if(!count||count>256||count>(n-6)/16)return 0;
    /* Prefer 32 pixels, retain a bounded fallback when that DIB is absent. */
    unsigned chosen=~0u,best=~0u;
    for(unsigned i=0;i<count;i++){
        const uint8_t *e=p+6+i*16;unsigned w=e[0]?e[0]:256,h=e[1]?e[1]:256;
        unsigned bytes=cursor_u32(e+8),offset=cursor_u32(e+12);
        if(!w||!h||w>S2_CURSOR_SIDE||h>S2_CURSOR_SIDE||offset<6+16*count||offset>n||bytes>n-offset||bytes<40)continue;
        unsigned score=(w>32?w-32:32-w)+(h>32?h-32:32-h);
        if(score<best){best=score;chosen=i;}
    }
    if(chosen==~0u)return 0;
    const uint8_t *e=p+6+chosen*16;
    return cursor_dib(p+cursor_u32(e+12),cursor_u32(e+8),cursor_u16(e+4),cursor_u16(e+6),cursor_u16(p+2)==1,out);
}
static int cursor_chunks(s2_cursor_image *c,const uint8_t *p,size_t n,int frames,
                         unsigned *declared,unsigned *steps,unsigned *rate,unsigned *flags,
                         unsigned *seq_count,unsigned *rate_count)
{
    size_t at=0;
    while(at<n){
        if(n-at<8)return 0;
        const uint8_t *tag=p+at;unsigned size=cursor_u32(tag+4);at+=8;
        if(size>n-at)return 0;
        const uint8_t *q=p+at;
        if(!memcmp(tag,"anih",4)){
            if(frames||size<36||cursor_u32(q)!=36)return 0;
            *declared=cursor_u32(q+4);*steps=cursor_u32(q+8);*rate=cursor_u32(q+28);*flags=cursor_u32(q+32);
        }else if(!memcmp(tag,"seq ",4)||!memcmp(tag,"rate",4)){
            if(frames||size%4||size/4>S2_CURSOR_STEPS)return 0;
            int seq=!memcmp(tag,"seq ",4);if(seq)*seq_count=size/4;else *rate_count=size/4;
            for(unsigned k=0;k<size/4;k++)(seq?c->sequence:c->rate)[k]=cursor_u32(q+k*4);
        }else if(!memcmp(tag,"LIST",4)){
            if(frames||size<4)return 0;
            if(!memcmp(q,"fram",4)&&!cursor_chunks(c,q+4,size-4,1,declared,steps,rate,flags,seq_count,rate_count))return 0;
        }else if(!memcmp(tag,"icon",4)&&frames){
            if(c->frames>=S2_CURSOR_FRAMES||!cursor_cur(q,size,&c->frame[c->frames]))return 0;
            ++c->frames;
        }
        at+=size;
        if(size&1){if(at==n)return 0;++at;}
    }
    return 1;
}
static s2_cursor_image *cursor_image_decode(const uint8_t *p,size_t n)
{
    if(!p||n<6||n>8*1024*1024)return NULL;
    s2_cursor_image *c=calloc(1,sizeof *c);if(!c)return NULL;
    if(n>=12&&!memcmp(p,"RIFF",4)&&!memcmp(p+8,"ACON",4)){
        unsigned declared=0,steps=0,rate=0,flags=0,seq=0,rates=0;
        /* Shipped Hourglass_8.ani records the total file size instead of n-8.
         * Accept only those two exact sizes, retaining every inner bound. */
        if((cursor_u32(p+4)!=n-8&&cursor_u32(p+4)!=n)||!cursor_chunks(c,p+12,n-12,0,&declared,&steps,&rate,&flags,&seq,&rates)||
           !declared||declared!=c->frames||!steps||steps>S2_CURSOR_STEPS||!(flags&1)||flags&~3u||
           ((flags&2)&&seq!=steps)||(rates&&rates!=steps))goto fail;
        c->steps=steps;
        for(unsigned k=0;k<steps;k++){
            if(!(flags&2))c->sequence[k]=k%c->frames;
            if(!rates)c->rate[k]=rate;
            if(c->sequence[k]>=c->frames||!c->rate[k]||c->rate[k]>3600)goto fail;
        }
    }else{
        if(!cursor_cur(p,n,&c->frame[0]))goto fail;
        c->frames=c->steps=1;c->rate[0]=6;
    }
    return c;
fail:cursor_image_free(c);return NULL;
}
/* ANI rates are 1/60 s, independent of display FPS. */
static unsigned cursor_image_step(const s2_cursor_image *c,uint64_t elapsed_ns)
{
    uint64_t ticks=(elapsed_ns/1000000)*60/1000,total=0;
    for(unsigned k=0;k<c->steps;k++)total+=c->rate[k];
    ticks%=total;
    for(unsigned k=0;k<c->steps;k++){if(ticks<c->rate[k])return k;ticks-=c->rate[k];}
    return 0;
}
#endif
