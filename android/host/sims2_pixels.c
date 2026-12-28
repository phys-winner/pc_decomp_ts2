/* Native D3DX texture conversion kernels, bound only to the Legacy entrypoints.
 * Cold portrait CPU profiles identify the packed-color expanders and the MMX
 * convolution inlined into A07445B1. Keep their exact integer sums, saturation,
 * float-store rounding, guest scratch, register results and backedge counts.
 * Unsupported transforms, aliases, rounding modes and yields use the unchanged
 * lifted bodies. No guest rendering runs on a different thread. */
#include "host.h"
#include "edition_va.h"
#include <stdint.h>
#include <string.h>
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif

static int pixel_overlap(uint32_t a, uint32_t an, uint32_t b, uint32_t bn)
{
    return (uint64_t)a < (uint64_t)b + bn && (uint64_t)b < (uint64_t)a + an;
}

static int expand_row(int alpha)
{
    uint32_t self = g_ecx, sp = g_esp;
    if (((self | sp) & 3u) || sp < 12 || sp > UINT32_MAX - 16 || self > UINT32_MAX - 0x6C ||
        !void_vm_writable(sp - 12, 28) || !void_vm_readable(self, 0x6C)) return 0;
    uint32_t n = MEM32(self + 0x68), out = MEM32(sp + 12);
    if (!n || n > 16384 || MEM32(self + 0x10) || MEM32(self + 0x18) ||
        (g_fpu_cw & 0xC3Fu) != 0x3Fu || (g_fpu_cw & 0x300u) == 0x100u ||
        (void_host_fpcr() & UINT64_C(0x07C00000)) ||
        (recomp_yield_hook && (n >= RECOMP_YIELD_EVERY ||
         g_backedges >= RECOMP_YIELD_EVERY - n))) return 0;
    uintptr_t fp = (uintptr_t)g_stp;
    if ((fp & 7) || fp < (uintptr_t)(g_stbuf + 2) ||
        fp > (uintptr_t)(g_stbuf + X87_WINDOW - 10)) return 0;
    int depth = X87_DEPTH(g_stp);
    if (depth < 0 || depth > 6) return 0;
    uint64_t address = (uint64_t)MEM32(self + 0x20) +
        (uint64_t)MEM32(self + 0x60) * MEM32(sp + 4) +
        (uint64_t)MEM32(self + 0x64) * MEM32(sp + 8);
    if (address + n * 4u > UINT32_MAX || (uint64_t)out + n * 16u > UINT32_MAX) return 0;
    uint32_t in = (uint32_t)address;
    if ((in | out) & 3u) return 0;
    uint32_t at[] = {self, sp - 12, in, out, EDITION_VA(0xA0DB0994u)};
    uint32_t bytes[] = {0x6C, 28, n * 4u, n * 16u, 4};
    for (unsigned i = 0; i < 5; ++i)
        for (unsigned j = 0; j < i; ++j)
            if (pixel_overlap(at[i], bytes[i], at[j], bytes[j])) return 0;
    if (!void_vm_readable(in, n * 4u) || !void_vm_writable(out, n * 16u) ||
        MEM32(EDITION_VA(0xA0DB0994u)) != 0x3B808081u) return 0;
    uint32_t _flag_k, _flag_a, _flag_b, _cf;
    RECOMP_ENTER(alpha ? EDITION_VA(0xA003F972u) : EDITION_VA(0xA003FA24u));
    (void)_flag_k; (void)_flag_a; (void)_flag_b; (void)_cf;
    float inv;
    memcpy(&inv, GPTR(EDITION_VA(0xA0DB0994u)), 4);
#ifdef __ARM_NEON
    /* A byte times this float constant has at most 32 significant bits.
     * With nearest rounding, float multiplication gives the same single
     * rounded store as the original exact double product. The guard above
     * excludes other rounding modes and nonstandard control registers. */
    uint32_t mask=alpha?UINT32_MAX:0x00FFFFFFu;
    for (uint32_t i=0;i<n;++i) {
        uint32_t p=__builtin_bswap32(MEM32(in+4*i));
        p=((p>>8)|(p<<24))&mask; /* RGBA byte order; opaque alpha is exact zero here. */
        uint16x8_t bytes=vmovl_u8(vcreate_u8((uint64_t)p));
        float32x4_t color=vcvtq_f32_u32(vmovl_u16(vget_low_u16(bytes)));
        color=vmulq_n_f32(color,inv);
        if(!alpha)color=vsetq_lane_f32(1.0f,color,3);
        vst1q_f32((float *)GPTR(out+16*i),color);
    }
#else
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t p = MEM32(in + 4u * i);
        float rgba[4] = {(float)((double)((p >> 16) & 255) * inv),
                         (float)((double)((p >> 8) & 255) * inv),
                         (float)((double)(p & 255) * inv),
                         alpha ? (float)((double)(p >> 24) * inv) : 1.0f};
        memcpy(GPTR(out + 16u * i), rgba, 16);
    }
#endif
    MEM32(sp - 4) = g_ebp;
    MEM32(sp - 8) = g_esi;
    MEM32(sp - 12) = g_edi;
    uint32_t last = MEM32(in + n * 4u - 4u);
    MEM32(sp + 12) = alpha ? last >> 24 : last & 255u;
    g_stp[-1] = inv;
    g_stp[-2] = alpha ? (double)(last >> 24) * inv : 1.0;
    X87_SHADOW(g_stp)[-1] = X87_SHADOW(g_stp)[-2] = 0;
    g_eax = g_edx = in + n * 4u;
    g_esp = sp + 16;
    g_flag_k = FK_CMP; g_flag_a = g_flag_b = g_flag_cf = 0;
    g_backedges += n;
    return 1;
}

void sub_A003F972_lifted(void), sub_A003FA24_lifted(void);
static void __attribute__((no_profile_instrument_function)) sims2_bgra_expand(void)
{
    if (!expand_row(1)) { sub_A003F972_lifted(); return; }
    static int reported;
    if (!reported) { reported=1; void_log("[pixels] native D3DX BGRA expansion"); }
}
void sub_A003F972(void) __attribute__((alias("sims2_bgra_expand")));
static void __attribute__((no_profile_instrument_function)) sims2_bgrx_expand(void)
{
    if (!expand_row(0)) { sub_A003FA24_lifted(); return; }
    static int reported;
    if (!reported) { reported=1; void_log("[pixels] native D3DX BGRX expansion"); }
}
void sub_A003FA24(void) __attribute__((alias("sims2_bgrx_expand")));

/* Original fixed-point horizontal convolution, with native channel sums. */

static int convolution_overlap(uint32_t a,uint32_t an,uint32_t b,uint32_t bn)
{
    return (uint64_t)a<(uint64_t)b+bn && (uint64_t)b<(uint64_t)a+an;
}

static void convolution_pixel(uint32_t out,uint32_t in,uint32_t weights,uint32_t n)
{
    uint64_t initial=MEM64(0xA0DF63D8u),bg=initial,ra=initial,bg_product=0,ra_product=0,w=0;
#ifdef __ARM_NEON
    /* Each lane is an independent modulo-2^32 MMX channel sum. No
     * saturating or floating-point instruction is used by this loop. */
    uint32_t seed[4]={(uint32_t)initial,(uint32_t)(initial>>32),
                      (uint32_t)initial,(uint32_t)(initial>>32)};
    uint32x4_t sum=vld1q_u32(seed);
    int32x4_t product=vdupq_n_s32(0);
    uint32_t word=0;
    for(uint32_t i=0;i<n;i+=2){
        uint16x8_t pixels=vmovl_u8(vld1_u8((const uint8_t *)GPTR(in+4*i)));
        word=MEM32(weights+2*i);
        int16_t a=(int16_t)word,b=(int16_t)(word>>16);
        product=vmull_n_s16(vreinterpret_s16_u16(vget_low_u16(pixels)),a);
        product=vmlal_n_s16(product,vreinterpret_s16_u16(vget_high_u16(pixels)),b);
        sum=vaddq_u32(sum,vreinterpretq_u32_s32(product));
    }
    uint32x4_t last=vreinterpretq_u32_s32(product);
    bg=(uint64_t)vgetq_lane_u32(sum,0)|((uint64_t)vgetq_lane_u32(sum,1)<<32);
    ra=(uint64_t)vgetq_lane_u32(sum,2)|((uint64_t)vgetq_lane_u32(sum,3)<<32);
    bg_product=(uint64_t)vgetq_lane_u32(last,0)|((uint64_t)vgetq_lane_u32(last,1)<<32);
    ra_product=(uint64_t)vgetq_lane_u32(last,2)|((uint64_t)vgetq_lane_u32(last,3)<<32);
    w=(uint64_t)word|((uint64_t)word<<32);
#else
    for(uint32_t i=0;i<n;i+=2){
        uint32_t p=MEM32(in+4*i),q=MEM32(in+4*i+4),word=MEM32(weights+2*i);
        int32_t a=(int16_t)word,b=(int16_t)(word>>16);
        uint32_t blue=(uint32_t)((int32_t)(p&255u)*a+(int32_t)(q&255u)*b);
        uint32_t green=(uint32_t)((int32_t)((p>>8)&255u)*a+(int32_t)((q>>8)&255u)*b);
        uint32_t red=(uint32_t)((int32_t)((p>>16)&255u)*a+(int32_t)((q>>16)&255u)*b);
        uint32_t alpha=(uint32_t)((int32_t)(p>>24)*a+(int32_t)(q>>24)*b);
        bg_product=(uint64_t)blue|((uint64_t)green<<32);
        ra_product=(uint64_t)red|((uint64_t)alpha<<32);
        bg=mmx_paddd(bg,bg_product);ra=mmx_paddd(ra,ra_product);
        w=(uint64_t)word|((uint64_t)word<<32);
    }
#endif
    bg=mmx_psrad(bg,14);ra=mmx_psrad(ra,14);
    ra=mmx_packssdw(ra,bg);ra=mmx_packuswb(ra,ra);
    g_mm[0]=bg_product;g_mm[1]=ra_product;g_mm[2]=w;g_mm[3]=bg;g_mm[4]=ra;g_mm[6]=initial;g_mm[7]=0;
    MEM32(out)=(uint32_t)ra;
}

static int convolve_row(void)
{
    uint32_t sp=g_esp;
    if((sp&3u) || sp<48 || sp>UINT32_MAX-40 || !void_vm_writable(sp-48,88))return 0;
    uint32_t out=MEM32(sp+4),in=MEM32(sp+8),count=MEM32(sp+12),width=MEM32(sp+16);
    uint32_t table=MEM32(sp+20),n=MEM32(sp+24),position=MEM32(sp+28),step=MEM32(sp+32),scratch=MEM32(sp+36);
    if(!count || count>4096 || !width || width>65536 || !n || (n&1) || n>64)return 0;
    uint32_t budget=count*(n+n/2+1);
    if(recomp_yield_hook && (budget>=RECOMP_YIELD_EVERY || g_backedges>=RECOMP_YIELD_EVERY-budget))return 0;
    uint32_t addresses[]={sp-48,out,in,table,scratch,0xA0DF63D8u};
    uint32_t sizes[]={88,count*4,width*4+4,16*n*2,n*4+4,8};
    for(unsigned i=0;i<6;++i){
        if((addresses[i]&3u) || (uint64_t)addresses[i]+sizes[i]>UINT32_MAX || !void_vm_readable(addresses[i],sizes[i]))return 0;
        for(unsigned j=0;j<i;++j)
            if(convolution_overlap(addresses[i],sizes[i],addresses[j],sizes[j]))return 0;
    }
    if(!void_vm_writable(out,count*4) || !void_vm_writable(scratch,n*4))return 0;
    uint32_t _flag_k,_flag_a,_flag_b,_cf;
    RECOMP_ENTER(0xA07445B1u);
    (void)_flag_k;(void)_flag_a;(void)_flag_b;(void)_cf;
    uint32_t backedges=count*(n/2+1),last_coeff=0,last_samples=0,last_pointer=0,last_position=0;
    for(uint32_t i=0;i<count;++i){
        int32_t first=(int32_t)position>>16;
        uint32_t coeff=table+((position>>12)&15u)*n*2;
        uint32_t samples=in+(uint32_t)first*4,pointer=samples;
        if(first<0 || first>(int32_t)width-(int32_t)n){
            for(uint32_t j=0;j<n;++j){
                int32_t index=first+(int32_t)j;
                if(index<0)index=0;
                if(index>=(int32_t)width)index=(int32_t)width-1;
                MEM32(scratch+4*j)=MEM32(in+4*(uint32_t)index);
            }
            samples=scratch;pointer+=4*n;backedges+=n;
        }
        RECOMP_ENTER(0xA0742783u);
        convolution_pixel(out+4*i,samples,coeff,n);
        g_cur_func=0xA07445B1u;
        last_coeff=coeff;last_samples=samples;last_pointer=pointer;last_position=position;
        position+=step;
    }
    /* Exact original caller-argument updates and last guest call frame. */
    MEM32(sp-4)=last_coeff;MEM32(sp-8)=last_pointer;MEM32(sp-12)=g_esi;
    MEM32(sp-16)=g_ebx;MEM32(sp-20)=g_ebp;MEM32(sp-24)=g_edi;
    MEM32(sp-28)=n;MEM32(sp-32)=last_coeff;MEM32(sp-36)=last_samples;
    MEM32(sp-40)=out+4*(count-1);MEM32(sp-44)=RECOMP_RETADDR;MEM32(sp-48)=last_position;
    MEM32(sp+4)=out+4*count;MEM32(sp+12)=0;MEM32(sp+28)=position;
    g_eax=out+4*(count-1);g_ecx=last_coeff;g_edx=last_coeff+n*2;g_esp=sp+4;
    g_flag_k=FK_CMP;g_flag_a=g_flag_b=1;g_flag_cf=0;
    g_backedges+=backedges;
    return 1;
}
void sub_A07445B1_lifted(void);
static void __attribute__((no_profile_instrument_function)) sims2_convolution_row(void)
{
    if (!convolve_row()) { sub_A07445B1_lifted(); return; }
    static int reported;
    if (!reported) { reported=1; void_log("[pixels] native D3DX fixed-point convolution"); }
}
void sub_A07445B1(void) __attribute__((alias("sims2_convolution_row")));
