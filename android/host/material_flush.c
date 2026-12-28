/* A changed graphics option or UI scale makes the material manager rebuild every
 * cached shader permutation of every material at once (manager slot +60h), and an
 * option change does it twice in a row: from the settings handler and again from
 * the per-frame "reparseShaders" handler. Minutes of script interpretation on a
 * phone. The manager's own flush (slot +64h, same receiver and arguments) drops
 * the same entries; its lookup (slot +58h) then builds a missing one with the same
 * builder when a draw asks for it, as it does after a lot was loaded.
 * A rebuild of one named material keeps the original code.
 *
 * One difference: the game itself flushes everything only with flag 1, while the
 * settings handler asks for a rebuild with flag 0, so flush(0, 0) is a call the
 * original never makes. With flag 0 the rebuild leaves the manager's two shader
 * registries (+38h, +4Ch; Legacy +30h, +50h) alone and the following flag 1 pass
 * unloads every shader still in them; the flush empties them without telling the
 * shaders. A shader that something other than the material cache still held would
 * therefore keep its old look. No such holder is known: the registries own no
 * references, removing a missing entry is harmless, and draws ask the lookup again
 * for each entry. */
#include "host.h"
#include "edition_binding.h"
#include "material_flush.h"
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif
/* definitions: vector of definition pointers in the manager; entries: number of cached
 * permutations in one definition. Legacy has the same class from a newer compiler, whose
 * containers are smaller. */
typedef struct {uint32_t vtable,rebuild,flush;uint8_t definitions,entries;} material_binding;
static const material_binding material_bindings[]={
    [S2_EDITION_BASE]={0xA0E78514,0xA0ACCFB0,0xA0ACB260,0x10,0x24},
    [S2_EDITION_CS]={0x0128BA40,0x00F43FB0,0x00F42ED0,0x14,0x2C},
    [S2_EDITION_PS]={0x01211618,0x00ED6E70,0x00ED5E70,0x14,0x2C},
    [S2_EDITION_LS]={0x0115CB20,0x00E63E70,0x00E62E70,0x14,0x2C},
};
static const material_binding *material_current;
static void_fn material_rebuild,material_flush;

/* Development switch: debug.s2.materials=rebuild keeps the original walk. */
static int material_original(void)
{
#ifdef __ANDROID__
    char value[92]="";
    __system_property_get("debug.s2.materials",value);
    return !strcmp(value,"rebuild");
#else
    return 0;
#endif
}
/* The lookup itself (slot +58h) is a second source of permutations nobody draws.
 * After it built a missing one for a draw it queues the neighbours, the same
 * material under other counts of lights, and the manager's per-frame step (slot
 * +44h) builds queued ones for up to 25 ms in every frame. In a running night club
 * that went on for as long as Sims kept arriving, and 36 of 2829 queued
 * permutations were ever asked for by a draw. The third argument of the lookup asks
 * for the neighbours; without it the lookup returns the same entry, and a neighbour
 * that a draw does need is built then, by the same builder.
 * debug.s2.materials=prebuild keeps the queue. */
static const uint32_t material_lookups[]={
    [S2_EDITION_BASE]=0xA0ACD2D0,[S2_EDITION_CS]=0x00F43640,[S2_EDITION_PS]=0x00ED6640,[S2_EDITION_LS]=0x00E63640,
};
static void_fn material_lookup;
static void material_lookup_hook(void)
{
    MEM32(g_esp+12)&=~0xFFu;
    material_lookup();
}
static void material_prebuild_init(unsigned ed)
{
#ifdef __ANDROID__
    char value[92]="";
    __system_property_get("debug.s2.materials",value);
    if(!strcmp(value,"prebuild")){void_log("[materials] unused permutations are built ahead");return;}
#endif
    if(material_lookup||ed>=sizeof material_lookups/sizeof *material_lookups||!material_lookups[ed])return;
    material_lookup=void_dispatch_find(material_lookups[ed]);
    if(material_lookup)void_dispatch_add(material_lookups[ed],material_lookup_hook);
    else void_log("[materials] permutations are built ahead: missing dispatch");
}
static void material_count(uint32_t manager,uint32_t *materials,uint32_t *entries)
{
    const material_binding *b=material_current;
    uint32_t first=MEM32(manager+b->definitions),last=MEM32(manager+b->definitions+4);
    if(last<=first||last-first>0x400000u||!void_vm_readable(first,last-first))return;
    for(uint32_t p=first;p<last;p+=4){
        uint32_t definition=MEM32(p);
        if(!definition||!void_vm_readable(definition,0x30))continue;
        ++*materials;*entries+=MEM32(definition+b->entries);
    }
}
static void material_rebuild_hook(void)
{
    const material_binding *b=material_current;uint32_t manager=g_ecx,sp=g_esp;
    if(!void_vm_readable(sp,12)||MEM32(sp+4)||!void_vm_readable(manager,0x1C)||MEM32(manager)!=b->vtable||
       MEM32(b->vtable+0x60)!=b->rebuild||MEM32(b->vtable+0x64)!=b->flush||material_original()){
        material_rebuild();return;
    }
    uint32_t materials=0,entries=0,flags=MEM32(sp+8);
    material_count(manager,&materials,&entries);
    void_log("[materials] rebuild request (flags %X): dropped %u entries of %u materials, built again on use",
             flags,entries,materials);
    material_flush();
}
void s2_material_flush_init(void)
{
    unsigned ed=s2_edition()->id;
    material_prebuild_init(ed);
    if(material_current||ed>=sizeof material_bindings/sizeof *material_bindings)return;
    const material_binding *b=&material_bindings[ed];
    material_rebuild=void_dispatch_find(b->rebuild);material_flush=void_dispatch_find(b->flush);
    if(!material_rebuild||!material_flush){void_log("[materials] original rebuild kept: missing dispatch");return;}
    material_current=b;void_dispatch_add(b->rebuild,material_rebuild_hook);
}
