/* Create-A-Family mirrors under the shifted frame of caf_frame.h, for CS, PS and LS. */
#include "host.h"
#include "stories_caf.h"
/* Mirrors. A reflected pass negates x in its view matrix to keep the winding, then uses
 * the projection of the draw context it is drawn from; the mirror's surface reads that
 * picture at the negated x. With the frame moved off the centre (caf_frame.h) the two
 * only match when the pass gets the opposite offset. The method is virtual only:
 * this=ecx, draw context=[esp+4], its row-major projection at +144. Camera space has the
 * depth on y, so the offset is element 1 of the x row; all but the x scale are negated. */
static void_fn mirror_original;
static const s2_caf_binding *mirror_binding;
static uint32_t (*mirror_framed)(void);
static void mirror_pass(void)
{
    uint32_t self=g_ecx,flags=self+mirror_binding->projector_flags,row=0,kept[3];
    if(void_vm_readable(g_esp+4,4)&&void_vm_readable(flags,4)&&(MEM32(flags)&1)&&mirror_framed())
        row=MEM32(g_esp+4)+0x144;
    if(row&&!void_vm_writable(row,16))row=0;
    if(row)for(unsigned i=0;i<3;++i){kept[i]=MEM32(row+4+4*i);MEM32(row+4+4*i)=kept[i]^0x80000000u;}
    mirror_original();
    if(row)for(unsigned i=0;i<3;++i)MEM32(row+4+4*i)=kept[i];
}
void s2_caf_mirror_init(enum s2_edition_id edition,uint32_t (*framed)(void))
{
    static int done;
    if(done)return;
    done=1;mirror_binding=s2_caf_binding_for(edition);mirror_framed=framed;
    mirror_original=mirror_binding?void_dispatch_find(mirror_binding->projector):0;
    if(mirror_original)void_dispatch_add(mirror_binding->projector,mirror_pass);
    void_log("[caf-mirror] reflected pass %s",mirror_original?"follows the moved frame":"hook missing");
}
