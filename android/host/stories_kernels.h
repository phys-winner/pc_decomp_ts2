/* Written by tools/map_stories_kernels.py: do not edit.
 * The native kernels' functions and addresses in Pet Stories and Life Stories. Every function is the
 * same instruction by instruction, up to absolute addresses. */
#pragma once
#include <stdint.h>

#ifdef VOID_PETSTORIES
/* sub_00CFF130 (memcpy, older copy): no counterpart */
#define sub_00D006B0 sub_00C8E0C0
#define sub_00D006B0_lifted sub_00C8E0C0_lifted  /* memcpy and memmove */
#define sub_00CFFC90 sub_00C8EC20
#define sub_00CFFC90_lifted sub_00C8EC20_lifted  /* memset */
#define sub_00CFF0A0 sub_00C8E030
#define sub_00CFF0A0_lifted sub_00C8E030_lifted  /* strlen */
#define sub_00D03730 sub_00C93F40
#define sub_00D03730_lifted sub_00C93F40_lifted  /* memchr */
#define sub_00D04A80 sub_00C93830
#define sub_00D04A80_lifted sub_00C93830_lifted  /* strchr */
#define sub_00D05190 sub_00C93FF0
#define sub_00D05190_lifted sub_00C93FF0_lifted  /* strcspn */
#define sub_00CFFD48 sub_00C8ECD8
#define sub_00CFFD48_lifted sub_00C8ECD8_lifted  /* float to 64-bit integer (_ftol2) */
#define sub_00E2DB74 sub_00DC14B6
#define sub_00E2DB74_lifted sub_00DC14B6_lifted  /* Type 1 font encoding search */
#define sub_00CAF050 sub_00C441B0
#define sub_00CAF050_lifted sub_00C441B0_lifted  /* material variable lookup */
#define sub_00CEC210 sub_00C7B3D0
#define sub_00CEC210_lifted sub_00C7B3D0_lifted  /* material tokens */
#define sub_00D069A6 sub_00C95806
#define sub_00D069A6_lifted sub_00C95806_lifted  /* CRT thread data */
#define sub_00D00BFA sub_00C8FB9A
#define sub_00D00BFA_lifted sub_00C8FB9A_lifted  /* ASCII folding */
#define sub_00D148B0 sub_00CA3680
#define sub_00D148B0_lifted sub_00CA3680_lifted  /* ASCII compare without case */
#define sub_00E50BFE sub_00DE43DF
#define sub_00E50BFE_lifted sub_00DE43DF_lifted  /* compression prefix */
#define sub_00E50A21 sub_00DE4202
#define sub_00E50A21_lifted sub_00DE4202_lifted  /* QFS decoder */
#define sub_00779080 sub_0075D8F0
#define sub_00779080_lifted sub_0075D8F0_lifted  /* DBPF resource index */
#define sub_00692ED0 sub_00677940
#define sub_00692ED0_lifted sub_00677940_lifted  /* pipeline application */
#define sub_00D89BE1 sub_00D1D645
#define sub_00D89BE1_lifted sub_00D1D645_lifted  /* RGBX row quantizer */
#define sub_00D8AF2E sub_00D1E992
#define sub_00D8AF2E_lifted sub_00D1E992_lifted  /* A8 row quantizer */
#define sub_00D89535 sub_00D1CF99
#define sub_00D89535_lifted sub_00D1CF99_lifted  /* R8G8B8 row quantizer */
#define sub_00DC36F2 sub_00D57142
#define sub_00DC36F2_lifted sub_00D57142_lifted  /* BC1 block encoder */
#define sub_A003F972 sub_00D23886
#define sub_A003F972_lifted sub_00D23886_lifted  /* BGRA expansion */
#define sub_A003FA24 sub_00D23938
#define sub_A003FA24_lifted sub_00D23938_lifted  /* BGRX expansion */
#define sub_A001E89E sub_00CC8F89
#define sub_A001E89E_lifted sub_00CC8F89_lifted  /* shader assembler cache */
/* Second copies of the same function: (kernel, copy). */
#define STORIES_KERNEL_COPIES(X) X(sub_00C8E0C0, sub_00C8F650)
/* D3DXComputeNormalMap: sub_00CD0DFE */
static inline uint32_t stories_va(uint32_t address)
{
    switch (address) {
    case 0x00692ED0u: return 0x00677940u;  /* 1 operands */
    case 0x00779080u: return 0x0075D8F0u;  /* 1 operands */
    case 0x00D00BFAu: return 0x00C8FB9Au;  /* 6 operands */
    case 0x00D069A6u: return 0x00C95806u;  /* 72 operands */
    case 0x00D89535u: return 0x00D1CF99u;  /* 1 operands */
    case 0x00D89BE1u: return 0x00D1D645u;  /* 1 operands */
    case 0x00D8AF2Eu: return 0x00D1E992u;  /* 1 operands */
    case 0x00DC36F2u: return 0x00D57142u;  /* 4 operands */
    case 0x00DCCD30u: return 0x00D60872u;  /* 2 operands */
    case 0x00DCFFC7u: return 0x00D6357Du;  /* 2 operands */
    case 0x011951A8u: return 0x01120194u;  /* 49 operands */
    case 0x011952DCu: return 0x011202A8u;  /* 22 operands */
    case 0x011989B8u: return 0x01123908u;  /* 955 operands */
    case 0x011993CCu: return 0x011242FCu;  /* 1055 operands */
    case 0x01199500u: return 0x01124430u;  /* 103 operands */
    case 0x011AB654u: return 0x01135184u;  /* 55 operands */
    case 0x011E2F5Cu: return 0x0116C23Cu;  /* 9 operands */
    case 0x01228A84u: return 0x01129418u;  /* 1377 operands */
    case 0x01234C0Cu: return 0x011BACA4u;  /* 6 operands */
    case 0x01234C10u: return 0x011BACA8u;  /* 6 operands */
    case 0x01234C14u: return 0x011BACACu;  /* 6 operands */
    case 0x01246180u: return 0x011CC210u;  /* 5 operands */
    case 0x012461B0u: return 0x011CC240u;  /* 5 operands */
    case 0x013FE020u: return 0x01373220u;  /* 12 operands */
    case 0x013FEC18u: return 0x01373E28u;  /* 2 operands */
    case 0x01405D98u: return 0x0137AFA8u;  /* 2 operands */
    case 0x01407AB0u: return 0x0137CCC0u;  /* 4 operands */
    case 0x01407AC0u: return 0x0137CCD0u;  /* 1 operands */
    case 0x01458940u: return 0x013CC2A8u;  /* 7 operands */
    case 0xA001E89Eu: return 0x00CC8F89u;  /* 1 operands */
    case 0xA002EAB9u: return 0x00CD7BD7u;  /* 5 operands */
    case 0xA003F972u: return 0x00D23886u;  /* 1 operands */
    case 0xA003FA24u: return 0x00D23938u;  /* 1 operands */
    case 0xA0DB0994u: return 0x0112ABA4u;  /* 32 operands */
    default: return 0;  /* no counterpart: a kernel must refuse it */
    }
}
#endif

#ifdef VOID_LIFESTORIES
#define sub_00CFF130 sub_00C22200
#define sub_00CFF130_lifted sub_00C22200_lifted  /* memcpy, older copy */
#define sub_00D006B0 sub_00C23780
#define sub_00D006B0_lifted sub_00C23780_lifted  /* memcpy and memmove */
#define sub_00CFFC90 sub_00C22D60
#define sub_00CFFC90_lifted sub_00C22D60_lifted  /* memset */
#define sub_00CFF0A0 sub_00C22170
#define sub_00CFF0A0_lifted sub_00C22170_lifted  /* strlen */
#define sub_00D03730 sub_00C267A0
#define sub_00D03730_lifted sub_00C267A0_lifted  /* memchr */
#define sub_00D04A80 sub_00C27AE0
#define sub_00D04A80_lifted sub_00C27AE0_lifted  /* strchr */
#define sub_00D05190 sub_00C281F0
#define sub_00D05190_lifted sub_00C281F0_lifted  /* strcspn */
#define sub_00CFFD48 sub_00C22E18
#define sub_00CFFD48_lifted sub_00C22E18_lifted  /* float to 64-bit integer (_ftol2) */
#define sub_00E2DB74 sub_00D50535
#define sub_00E2DB74_lifted sub_00D50535_lifted  /* Type 1 font encoding search */
#define sub_00CAF050 sub_00BD53D0
#define sub_00CAF050_lifted sub_00BD53D0_lifted  /* material variable lookup */
#define sub_00CEC210 sub_00C0F4B0
#define sub_00CEC210_lifted sub_00C0F4B0_lifted  /* material tokens */
#define sub_00D069A6 sub_00C299E1
#define sub_00D069A6_lifted sub_00C299E1_lifted  /* CRT thread data */
#define sub_00D00BFA sub_00C23CCA
#define sub_00D00BFA_lifted sub_00C23CCA_lifted  /* ASCII folding */
#define sub_00D148B0 sub_00C377F0
#define sub_00D148B0_lifted sub_00C377F0_lifted  /* ASCII compare without case */
#define sub_00E50BFE sub_00D73B85
#define sub_00E50BFE_lifted sub_00D73B85_lifted  /* compression prefix */
#define sub_00E50A21 sub_00D739A8
#define sub_00E50A21_lifted sub_00D739A8_lifted  /* QFS decoder */
#define sub_00779080 sub_007282E0
#define sub_00779080_lifted sub_007282E0_lifted  /* DBPF resource index */
#define sub_00692ED0 sub_00644900
#define sub_00692ED0_lifted sub_00644900_lifted  /* pipeline application */
#define sub_00D89BE1 sub_00CACB73
#define sub_00D89BE1_lifted sub_00CACB73_lifted  /* RGBX row quantizer */
#define sub_00D8AF2E sub_00CADEC0
#define sub_00D8AF2E_lifted sub_00CADEC0_lifted  /* A8 row quantizer */
#define sub_00D89535 sub_00CAC4C7
#define sub_00D89535_lifted sub_00CAC4C7_lifted  /* R8G8B8 row quantizer */
#define sub_00DC36F2 sub_00CE6612
#define sub_00DC36F2_lifted sub_00CE6612_lifted  /* BC1 block encoder */
#define sub_A003F972 sub_00CB2D93
#define sub_A003F972_lifted sub_00CB2D93_lifted  /* BGRA expansion */
#define sub_A003FA24 sub_00CB2E45
#define sub_A003FA24_lifted sub_00CB2E45_lifted  /* BGRX expansion */
#define sub_A001E89E sub_00C58431
#define sub_A001E89E_lifted sub_00C58431_lifted  /* shader assembler cache */
/* Second copies of the same function: (kernel, copy). */
#define STORIES_KERNEL_COPIES(X) 
/* D3DXComputeNormalMap: sub_00C602B5 */
static inline uint32_t stories_va(uint32_t address)
{
    switch (address) {
    case 0x00692ED0u: return 0x00644900u;  /* 1 operands */
    case 0x00779080u: return 0x007282E0u;  /* 1 operands */
    case 0x00D00BFAu: return 0x00C23CCAu;  /* 6 operands */
    case 0x00D069A6u: return 0x00C299E1u;  /* 72 operands */
    case 0x00D89535u: return 0x00CAC4C7u;  /* 1 operands */
    case 0x00D89BE1u: return 0x00CACB73u;  /* 1 operands */
    case 0x00D8AF2Eu: return 0x00CADEC0u;  /* 1 operands */
    case 0x00DC36F2u: return 0x00CE6612u;  /* 4 operands */
    case 0x00DCCD30u: return 0x00CEFBCAu;  /* 2 operands */
    case 0x00DCFFC7u: return 0x00CF2CE4u;  /* 2 operands */
    case 0x011951A8u: return 0x010771A0u;  /* 41 operands */
    case 0x011952DCu: return 0x010772D0u;  /* 22 operands */
    case 0x011989B8u: return 0x0107A81Cu;  /* 600 operands */
    case 0x011993CCu: return 0x0107B080u;  /* 546 operands */
    case 0x01199500u: return 0x0107B1A8u;  /* 64 operands */
    case 0x011AB654u: return 0x0108A444u;  /* 46 operands */
    case 0x011E2F5Cu: return 0x010BB74Cu;  /* 8 operands */
    case 0x01228A84u: return 0x010F9BD4u;  /* 873 operands */
    case 0x01234C0Cu: return 0x0110606Cu;  /* 6 operands */
    case 0x01234C10u: return 0x01106070u;  /* 6 operands */
    case 0x01234C14u: return 0x01106074u;  /* 6 operands */
    case 0x01246180u: return 0x01117600u;  /* 5 operands */
    case 0x012461B0u: return 0x01117630u;  /* 5 operands */
    case 0x013FE020u: return 0x012A7270u;  /* 12 operands */
    case 0x013FEC18u: return 0x012A7E68u;  /* 2 operands */
    case 0x01405D98u: return 0x012AEFE8u;  /* 2 operands */
    case 0x01407AB0u: return 0x012B0D00u;  /* 4 operands */
    case 0x01407AC0u: return 0x012B0D10u;  /* 1 operands */
    case 0x01458940u: return 0x013002F0u;  /* 7 operands */
    case 0xA001E89Eu: return 0x00C58431u;  /* 1 operands */
    case 0xA002EAB9u: return 0x00C670BDu;  /* 5 operands */
    case 0xA003F972u: return 0x00CB2D93u;  /* 1 operands */
    case 0xA003FA24u: return 0x00CB2E45u;  /* 1 operands */
    case 0xA0DB0994u: return 0x01080E54u;  /* 32 operands */
    default: return 0;  /* no counterpart: a kernel must refuse it */
    }
}
#endif
