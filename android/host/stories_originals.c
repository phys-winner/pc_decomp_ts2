/* Only the generated symbol veneers depend on the linked edition. All policy
 * and original ABI handling stay in the shared runtime modules. The module
 * builders rename original definitions, preserving BOTH direct and virtual
 * callers; the sharing census excludes these native targets automatically. */
#include "host.h"
#include "stories_originals.h"
#define S2_ORIGINAL_ENTRY(va) \
    extern void sub_##va##_lifted(void); \
    void sub_##va(void) { \
        s2_original_fn fn=void_dispatch_find(0x##va##u); \
        if(fn&&fn!=sub_##va)fn();else sub_##va##_lifted(); \
    }
#if defined(VOID_PETSTORIES)
S2_ORIGINAL_ENTRY(00DDE930)
S2_ORIGINAL_ENTRY(00DE6903)
S2_ORIGINAL_ENTRY(0040FB80)
S2_ORIGINAL_ENTRY(004C4DA8)
S2_ORIGINAL_ENTRY(004C066E)
S2_ORIGINAL_ENTRY(004C305F)
S2_ORIGINAL_ENTRY(0060C570)
#elif defined(VOID_LIFESTORIES)
S2_ORIGINAL_ENTRY(00D6D659)
S2_ORIGINAL_ENTRY(00D7623F)
S2_ORIGINAL_ENTRY(0040F7DB)
S2_ORIGINAL_ENTRY(004B822B)
S2_ORIGINAL_ENTRY(004B3D6B)
S2_ORIGINAL_ENTRY(004B6562)
S2_ORIGINAL_ENTRY(005DE998)
#elif defined(VOID_HAS_CASTAWAY)
S2_ORIGINAL_ENTRY(004CF42D)
S2_ORIGINAL_ENTRY(004CAA1E)
S2_ORIGINAL_ENTRY(004CD4F2)
#endif
#undef S2_ORIGINAL_ENTRY
s2_original_fn s2_original_find(uint32_t address)
{
#if defined(VOID_PETSTORIES)
    if(address==0x00DDE930u)return sub_00DDE930_lifted;
    if(address==0x00DE6903u)return sub_00DE6903_lifted;
    if(address==0x0040FB80u)return sub_0040FB80_lifted;
    if(address==0x004C4DA8u)return sub_004C4DA8_lifted;
    if(address==0x004C305Fu)return sub_004C305F_lifted;
    if(address==0x004C066Eu)return sub_004C066E_lifted;
    if(address==0x0060C570u)return sub_0060C570_lifted;
#elif defined(VOID_LIFESTORIES)
    if(address==0x00D6D659u)return sub_00D6D659_lifted;
    if(address==0x00D7623Fu)return sub_00D7623F_lifted;
    if(address==0x0040F7DBu)return sub_0040F7DB_lifted;
    if(address==0x004B822Bu)return sub_004B822B_lifted;
    if(address==0x004B6562u)return sub_004B6562_lifted;
    if(address==0x004B3D6Bu)return sub_004B3D6B_lifted;
    if(address==0x005DE998u)return sub_005DE998_lifted;
#elif defined(VOID_HAS_CASTAWAY)
    if(address==0x004CF42Du)return sub_004CF42D_lifted;
    if(address==0x004CD4F2u)return sub_004CD4F2_lifted;
    if(address==0x004CAA1Eu)return sub_004CAA1E_lifted;
#endif
    return void_dispatch_find(address);
}
