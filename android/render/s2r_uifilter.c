/* The interface's texture filters (FSR 1 EASU, SGSR 1) as a variant of a pixel
 * shader: its plain 2D reads of sampler 0 go through them. A text transform
 * without any renderer state, so tools/shaderlib/s2_shaderc.c runs the same
 * code on the PC: the shader library carries the filtered SPIR-V of every game
 * pixel shader, and Vulkan compiles nothing on the device for it (s2r_vulkan.c
 * library_module). Only interface draws that s2r_draw.c ui_filter_of selected
 * use the variant. */
#include "../host/fsr1.h"
#include "sgsr1.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

char *s2r_ui_filter_source(const char *src);

static int ident_char(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_'; }

/* The reads the interface's pictures come from: sampler 0, of a game shader or the fixed function. */
static size_t stage0_read(const char *p, const char *start)
{
    static const char *const names[] = { "texture2D(ps_s0,", "texture(ps_s0,", "texture(ff_2d0," };
    if (p != start && ident_char(p[-1])) return 0;
    for (int i = 0; i < 3; ++i) if (!strncmp(p, names[i], strlen(names[i]))) return (size_t)(strchr(names[i], '(') - names[i]);
    return 0;
}

/* A pixel shader whose plain 2D reads of sampler 0 become vpTexture(): S2R_UI_MODE selects
 * EASU (3), SGSR 1 (5; +8: opaque, +16: premultiplied) or no filter (-1); port_fog holds the limits
 * of the coordinates (such a draw has no fog). Where the texture is not magnified in
 * both directions the read is the plain one. The functions go right after the port block, the first
 * thing every pixel shader declares before any function; textureLod, textureGrad, textureProj and
 * shadow reads keep their Direct3D meaning. A shader without such a read, or with more than four (a
 * scene shader), comes back unchanged. malloc'ed; NULL: no port block (the text is used as it is). */
enum { UI_MAX_READS = 4 };
char *s2r_ui_filter_source(const char *src)
{
    const char *block = strstr(src, "uniform S2R_PORT");
    const char *after = block ? strchr(block, '\n') : NULL;
    const char *signature = "vec4 FsrEasuH(highp vec2 src)";
    const char *at = strstr(fsr1_easu_glsl, signature);
    if (!after || !at) return NULL;
    ++after;
    int main_reads = 0;
    const char *body = strstr(after, "void main()");
    for (const char *p = body ? body : after; *p; ++p) main_reads += stage0_read(p, src) != 0;
    int reads = 0;
    for (const char *p = after; *p; ++p) reads += stage0_read(p, src) != 0;
    if (!reads || main_reads > UI_MAX_READS) {
        char *copy = (char *)malloc(strlen(src) + 1);
        return copy ? strcpy(copy, src) : NULL;
    }
    static const char head[] =
        /* Let the driver remove EASU and its register demand from SGSR, and all alpha
         * gathers from opaque draws. Zero retains the old uniform for older engines. */
        "#ifdef VULKAN\nlayout(constant_id = 22) const int S2R_UI_MODE = 0;\n#endif\n"
        "#define FSR_ALPHA 1\n"
        "#define FSR_EASU_BASE(fp) ivec2 vpBase=ivec2(fp);\n"
        "#define T(x,y) vpPremulTexel(image,vpBase+ivec2(x,y))\n"
        "vec4 vpPremulTexel(highp sampler2D image,ivec2 p){highp vec2 s=vec2(textureSize(image,0));vec4 c=texelFetch(image,ivec2(clamp(vec2(p),max(floor(port_fog.xy*s),vec2(0.0)),min(floor(port_fog.zw*s),s-1.0))),0);c.rgb*=c.a;return c;}\n";
    static const char replacement[] = "vec4 vpEasu(highp sampler2D image,highp vec2 src)";
    static const char tail[] =
        /* A window's picture has a hole with straight borders where the picture of another window lies.
         * Sampled smoothly, the pixels on such a border let the background through and draw a line around
         * the inner picture. Snap only across a straight boundary of the transparent hole. Along
         * it the shadow can vary in opacity, so retain interpolation in that direction. At a corner
         * require both edges to continue outside the 2x2 footprint before snapping both axes. */
        "bool vpCut(highp sampler2D image,highp vec2 uv,highp vec2 size,out vec4 c){\n"
        " highp vec2 src=uv*size-0.5,q=floor(src),at=(q+1.0)/size,px=1.0/size;c=vec4(0.0);\n"
        " highp vec2 first=floor(port_fog.xy*size),last=floor(port_fog.zw*size);\n"
        " if(any(lessThan(q,first))||any(greaterThan(q+1.0,last)))return false;\n"
        " bvec4 z=equal(textureGather(image,at,3),vec4(0.0));\n" /* x (0,1) y (1,1) z (1,0) w (0,0) */
        " if(!any(z)||all(z))return false;\n"
        " bool v=z.x==z.w&&z.y==z.z,h=z.x==z.y&&z.w==z.z;\n"
        " bool corner=dot(vec4(z),vec4(1.0))==1.0;\n"
        " if(!v&&!h&&!corner)return false;\n"
        " if(v||corner){highp vec2 o=vec2(0.0,px.y);\n"
        "  bvec4 e=equal(textureGather(image,at-o,3),vec4(0.0)),f=equal(textureGather(image,at+o,3),vec4(0.0));\n"
        "  if(!((q.y>first.y&&z.w!=z.z&&e.w==z.w&&e.z==z.z)||(q.y+1.0<last.y&&z.x!=z.y&&f.x==z.x&&f.y==z.y)))return false;}\n"
        " if(h||corner){highp vec2 o=vec2(px.x,0.0);\n"
        "  bvec4 e=equal(textureGather(image,at-o,3),vec4(0.0)),f=equal(textureGather(image,at+o,3),vec4(0.0));\n"
        "  if(!((q.x>first.x&&z.x!=z.w&&e.x==z.x&&e.w==z.w)||(q.x+1.0<last.x&&z.y!=z.z&&f.y==z.y&&f.z==z.z)))return false;}\n"
        /* A straight edge at exactly half a texel can wobble one pixel as
         * interpolated UVs round either way. Resolve near-ties consistently. */
        " highp vec2 nearUV=(q+step(vec2(0.5-1.0/1024.0),src-q)+0.5)/size;\n"
        " c=textureLod(image,clamp(mix(uv,nearUV,bvec2(!h,!v)),port_fog.xy,port_fog.zw),0.0);return true;}\n"
        "vec4 vpTexture(highp sampler2D image,highp vec2 uv){\n"
        " highp vec2 size=vec2(textureSize(image,0)),dx=abs(dFdx(uv)*size),dy=abs(dFdy(uv)*size);\n"
        " int mode=S2R_UI_MODE!=0?S2R_UI_MODE:int(port_vpos.w);\n"
        /* texels per pixel: the larger row and column sum bounds every direction, shear included */
        " bool one=mode<=0||max(max(dx.x+dx.y,dy.x+dy.y),max(dx.x+dy.x,dx.y+dy.y))>0.996;\n"
        /* the quad shows a cut of the texture: nothing outside of it blends in (s2r_draw.c ui_clamp_of) */
        " if(!one)uv=clamp(uv,port_fog.xy,port_fog.zw);\n"
        " vec4 plain=texture(image,uv);\n"
        " if(one)return plain;\n"
        " vec4 cut;if((mode&8)==0&&plain.a>0.0&&plain.a<1.0&&vpCut(image,uv,size,cut))return cut;\n"
        " bool premul=(mode&16)!=0;\n"
        " if(premul&&any(greaterThan(plain.rgb,vec3(plain.a))))return plain;\n"
        " if((mode&7)==5)return vpSgsr(image,uv,size,plain,(mode&8)!=0,premul);\n"
        " vec4 c=vpEasu(image,uv*size);c.rgb=c.a>0.00001?clamp(c.rgb/c.a,0.0,1.0):vec3(0.0);if(premul)c.rgb=min(c.rgb,vec3(c.a));return c;}\n"
        "vec4 vpTexture(highp sampler2D image,highp vec2 uv,float bias){return texture(image,uv,bias);}\n"
        "vec4 vpTexture(highp samplerCube image,highp vec3 uv){return texture(image,uv);}\n"
        "vec4 vpTexture(highp samplerCube image,highp vec3 uv,float bias){return texture(image,uv,bias);}\n"
        "vec4 vpTexture(highp sampler3D image,highp vec3 uv){return texture(image,uv);}\n"
        "vec4 vpTexture(highp sampler3D image,highp vec3 uv,float bias){return texture(image,uv,bias);}\n"
        "float vpTexture(highp sampler2DShadow image,highp vec3 uv){return texture(image,uv);}\n";
    static const char undef[] = "\n#undef T\n#undef FSR_EASU_BASE\n#undef FSR_ALPHA\n";
    size_t easu_head = (size_t)(at - fsr1_easu_glsl);
    size_t cap = strlen(src) + 16u * (size_t)reads + sizeof head + strlen(fsr1_easu_glsl) + sizeof replacement +
        sizeof undef + sizeof sgsr1_ui_glsl + sizeof tail + 16;
    char *out = (char *)malloc(cap), *w = out;
    if (!out) return NULL;
    /* the text up to the port block's end as it is, then the functions */
    size_t prefix = (size_t)(after - src);
    memcpy(w, src, prefix); w += prefix;
    w += sprintf(w, "%s%.*s%s%s%s%s%s", head, (int)easu_head, fsr1_easu_glsl, replacement, at + strlen(signature), undef,
        sgsr1_ui_glsl, tail);
    /* the rest with those reads renamed */
    for (const char *p = after; *p;) {
        size_t name = stage0_read(p, src);
        if (name) { memcpy(w, "vpTexture", 9); w += 9; p += name; }
        else *w++ = *p++;
    }
    *w = 0;
    return out;
}
