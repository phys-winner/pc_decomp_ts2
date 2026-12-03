"""Execute both production FF key builders against D3D9's missing-texture rule."""
from pathlib import Path
import re

from audio_probe import compile_probe

ROOT = Path(__file__).resolve().parents[1]


def function(source, name):
    start = re.search(r"^(?:static inline |static )?[^\n]*\b" + name + r"\([^\n]*\)\n\{", source, re.M).start()
    return source[start:source.index("\n}\n", start) + 3]


native = (ROOT / "android/render/s2r_ff.c").read_text(encoding="utf-8")
legacy = (ROOT / "android/host/d3d9_ff.c").read_text(encoding="utf-8")
header = (ROOT / "android/host/d3d9_internal.h").read_text(encoding="utf-8")
types = native[native.index("typedef struct ff_pstage {"):native.index("_Static_assert")]
legacy_type = re.search(r"typedef struct\s*\{[^}]*\}\s*ff_fkey;", legacy).group()
host = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
enum { S2R_TEX_CUBE=1,S2R_TEX_3D=2,SAMPLER_2D=0,SAMPLER_CUBE=1,SAMPLER_3D=2,
       D3DRTYPE_CUBETEXTURE=5,D3DRTYPE_VOLUMETEXTURE=4 };
typedef struct { uint32_t rtype; } d3d_texture;
typedef struct { uint32_t rs[256],tss[8][33];void *textures[20]; } d3d_state;
typedef struct { d3d_state st; } d3d_device;
typedef struct { int kind; } s2r_image;
typedef struct { d3d_device *dev; } s2r_device;
static s2r_image image;
static int storage=1;
static s2r_image *s2r_stage_image(s2r_device *d,unsigned s) {
    return storage&&d->dev->st.textures[s]?&image:NULL;
}
'''
cases = r'''
static d3d_device device;
static s2r_device renderer={&device};
static d3d_texture texture;
static void reset(void) {
    memset(&device,0,sizeof device);
    storage=1;
    for(unsigned s=0;s<8;++s) device.st.tss[s][1]=1;
}
static int stages(unsigned expected) {
    ff_pkey n;ff_fkey l;
    native_pixel_key(&renderer,&n,0,0,0);
    legacy_pixel_key(&device,&l,3,0);
    if(!n.valid||n.stages!=expected||l.stage_count!=expected) {
        printf("FAIL expected %u stages, native %u legacy %u\n",expected,n.stages,l.stage_count);
        return 0;
    }
    return 1;
}
int main(void) {
    /* op, arg0, arg1, arg2, alpha arg1, bound, expected stages */
    const unsigned cases[][7]={
        {4,1,2,1,2,0,0},{4,1,2,1,2,1,1},
        {2,1,0,2,2,0,1},{2,1,2,0,0,0,0},
        {3,1,2,0,2,0,1},{3,1,0,2,0,0,0},
        {4,1,0,1,2,0,1},{4,2,0,1,2,0,1},
        {25,2,0,1,0,0,0},{26,2,0,1,0,0,0},
        {17,2,0,2,2,0,1},{17,1,2,0,0,0,0},
        {22,2,2,2,2,0,1},{23,2,2,2,2,0,1},
        {4,1,18,1,0,0,0},{4,1,34,1,0,0,0},{4,1,50,1,0,0,0},
        {1,1,0,1,2,1,0}
    };
    for(unsigned i=0;i<sizeof cases/sizeof cases[0];++i) {
        reset();const unsigned *c=cases[i];uint32_t *t=device.st.tss[0];
        t[1]=c[0];t[26]=c[1];t[2]=c[2];t[3]=c[3];t[4]=2;t[5]=c[4];
        device.st.textures[0]=c[5]?&texture:NULL;
        if(!stages(c[6])) { printf("case %u\n",i);return 1; }
    }
    reset();
    for(unsigned s=0;s<3;++s) {
        device.st.tss[s][1]=4;device.st.tss[s][2]=2;device.st.tss[s][3]=1;
        device.st.textures[s]=&texture;
    }
    for(unsigned i=0;i<100;++i) {
        device.st.textures[1]=NULL;if(!stages(1))return 2;
        device.st.textures[1]=&texture;if(!stages(3))return 3;
    }
    /* A bound resource without backend storage is not a D3D9 NULL binding. */
    storage=0;if(!stages(3))return 4;
    puts("PASS actual native/legacy FF keys: active color args, alpha-only, modifiers, third arg, cascade and rebinding");
    return 0;
}
'''
source = (host + types + legacy_type + function(header, "d3d_ff_stage_enabled") +
          "\n#define pixel_key native_pixel_key\n" + function(native, "pixel_key") +
          "\n#undef pixel_key\n#define pixel_key legacy_pixel_key\n" + function(legacy, "pixel_key") +
          "\n#undef pixel_key\n" + cases)
compile_probe("ff-missing-texture", source, {})
