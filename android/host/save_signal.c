/* Original whole-Save publication, not intermediate DBPF/rename notifications.
 * Operand/ABI witnesses: parityport/save-witnesses.json. No guest calls here. */
#include "host.h"
#include "save_signal.h"
typedef struct {
    enum s2_edition_id edition;
    uint32_t server_global,caller;
    uint8_t hood_result,lot_result,publication_state;
} save_binding;
static const save_binding bindings[]={
    {S2_EDITION_PS,0x013DB008u,0x00E10276u,0x28,0x1C,0x71},
    {S2_EDITION_LS,0x0130F050u,0x00D9F40Cu,0x24,0x18,0x71},
};
static const save_binding *save_edition(void)
{
    for(unsigned i=0;i<sizeof bindings/sizeof *bindings;++i)
        if(bindings[i].edition==s2_edition()->id)return &bindings[i];
    return 0;
}
uint32_t s2_save_signal_server_global(void)
{ const save_binding *b=save_edition();return b?b->server_global:0; }
int s2_save_signal_result(uint32_t caller,uint32_t service,uint32_t frame,uint32_t message)
{
    const save_binding *b=save_edition();
    if(!b||caller!=b->caller||!service||!message||frame<0x2C||
       !void_vm_readable(b->server_global,4)||MEM32(b->server_global)!=service||
       !void_vm_readable(frame-0x2C,0x2C)||!void_vm_readable(message,0x10)||
       MEM8(frame-4)!=b->publication_state||MEM32(message+0xC)!=0x6CCE5438u)return -1;
    unsigned hood=MEM8(frame-b->hood_result),lot=MEM8(frame-b->lot_result);
    if(hood>1||lot>1)return -1;
    return hood==1&&lot==1;
}
