/* Renaming a household. The original asks for the name once, when a family is created, and shows it afterwards as plain
 * text next to the description, which is an editable field. A tap on that text opens the port's text editor; the new name
 * goes into the family itself, as cTSFamily::SetName does (the string, then the "changed" flag that saves the family with
 * the neighbourhood), and into the label. The card ignores the mouse, so a press there would go on to the town and close
 * it: such a tap must not press at all (S2_FAMILY_NAME_KIND; TouchLayer.TEXT_LABEL). The last names of the Sims are their own data and stay as they are. */
#include "host.h"
#include "input.h"
#include "edition_binding.h"
#include "sims2_settings.h"
#include "stories_text.h"
#include "family_name.h"
typedef struct {
    uint32_t card,dialog;             /* cTSWinProcFamilyDescription and cTSWinProcLotInfoDialog, window procedure tables */
    uint32_t family,string;           /* cTSFamily and cRZString tables */
    uint32_t assign;                  /* cRZString::operator=(const char *) */
    uint16_t pick;                    /* root pick slot: any visible window, also one the mouse ignores as the card */
    uint16_t proc,procs,flags;        /* window: its own procedure, list of added ones, flags */
    uint16_t name,dirty;              /* family: the name string, the changed flag */
} family_binding;
static const family_binding family_bindings[]={
    [S2_EDITION_BASE]={0xA0DDB07Cu,0xA0DFF968u,0xA0DCB774u,0xA0D9B470u,0xA01ACF84u,0xBC,0x12C,0xA0,0xE8,0x14,0x74},
    [S2_EDITION_CS]={0x011B4078u,0x011BAA20u,0x011E0D18u,0x012B53A0u,0x0040DEFFu,0xBC,0x11C,0x98,0xD8,0x10,0x68},
    [S2_EDITION_PS]={0x0113DCE8u,0x011442B8u,0x01169EA0u,0x01238E70u,0x0040DFA2u,0xBC,0x11C,0x98,0xD8,0x10,0x58},
    [S2_EDITION_LS]={0x01090D98u,0x01095BA0u,0x010B8F48u,0x01183048u,0x0040DDF7u,0x98,0x11C,0x98,0xD8,0x14,0x5C},
};
enum { CARD_NAME=0xA1u, DIALOG_NAME=0xA006u, WIN_TEXT=0x212CDC1Fu /* IGZWinText */ };
typedef struct { uint32_t window,label,family; } name_target;
static struct { name_target target; int x,y; unsigned length; uint8_t value[S2_TEXT_BYTES+1]; } session;

static uint32_t name_child(const family_binding *b,uint32_t window,uint32_t id)
{
    uint32_t list=MEM32(window+0x54),head=list&&void_vm_readable(list,4)?MEM32(list):0;
    uint32_t node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;node&&node!=head&&n<256&&void_vm_readable(node,12);++n){
        uint32_t child=MEM32(node+8);node=MEM32(node);
        if(child&&void_vm_readable(child,0xEC)&&MEM32(child+0x10)==id&&MEM32(child+0x58)==window&&(MEM32(child+b->flags)&1))return child;
    }
    return 0;
}
static uint32_t name_primary(uint32_t proc,uint32_t vtable)
{
    for(unsigned offset=0;proc>8&&offset<=8;offset+=8)
        if(void_vm_readable(proc-offset,0x98)&&MEM32(proc-offset)==vtable)return proc-offset;
    return 0;
}
/* The window procedure of this class on the window: its own one, or one in the list of added procedures. */
static uint32_t name_proc(const family_binding *b,uint32_t window,uint32_t vtable)
{
    uint32_t proc=void_vm_readable(window,b->proc+4u)?name_primary(MEM32(window+b->proc),vtable):0;
    uint32_t head=MEM32(window+b->procs),node=head&&void_vm_readable(head,12)?MEM32(head):0;
    for(unsigned n=0;!proc&&node&&node!=head&&n<64&&void_vm_readable(node,12);++n){
        proc=name_primary(MEM32(node+8),vtable);node=MEM32(node);
    }
    return proc;
}
/* The family shown by this window, and which of its texts is the name. */
static uint32_t name_family(const family_binding *b,uint32_t window,uint32_t *id)
{
    uint32_t family=0,proc;
    if((proc=name_proc(b,window,b->card))){family=MEM32(proc+0x94);*id=CARD_NAME;}
    else if((proc=name_proc(b,window,b->dialog))){
        /* Legacy: one family per page of the dialog (an apartment house has several). */
        uint32_t page=s2_edition()->id==S2_EDITION_BASE?MEM32(proc+0x6C):0;
        if(page<16&&void_vm_readable(proc+0x1C+page*4,4))family=MEM32(proc+0x1C+page*4);
        *id=DIALOG_NAME;
    }
    return family&&void_vm_readable(family,0x80)&&MEM32(family)==b->family&&MEM32(family+b->name)==b->string?family:0;
}
static int name_find(uint32_t manager,uint32_t root,int x,int y,name_target *out)
{
    const family_binding *b=family_bindings+s2_edition()->id;
    if(!manager||!root||x<0||y<0||!void_vm_readable(root,0xEC)||!void_vm_readable(MEM32(root),b->pick+4u))return 0;
    double factor=s2_ui_factor();
    int px=(int)(x/factor),py=(int)(y/factor);
    uint32_t point[]={(uint32_t)px,(uint32_t)py};
    uint32_t window=void_call_guest_this(MEM32(MEM32(root)+b->pick),root,2,point);
    uint32_t card=0,dialog=0; /* the text windows met on the way up: the procedure may sit some levels above */
    for(unsigned depth=0;window&&window!=root&&depth<8;++depth){
        if(!void_vm_readable(window,0xEC)||MEM32(window+4)!=manager||!(MEM32(window+b->flags)&1))return 0;
        if(!card)card=name_child(b,window,CARD_NAME);
        if(!dialog)dialog=name_child(b,window,DIALOG_NAME);
        uint32_t id=0,family=card||dialog?name_family(b,window,&id):0,label=id==CARD_NAME?card:dialog;
        if(family&&label){
            if(px<(int)MEM32(label+0x24)||py<(int)MEM32(label+0x28)||
               px>=(int)MEM32(label+0x2C)||py>=(int)MEM32(label+0x30))return 0;
            *out=(name_target){window,label,family};return 1;
        }
        window=MEM32(window+0x58);
    }
    return 0;
}
static int name_get(const family_binding *b,uint32_t family,uint8_t *value,unsigned *length)
{
    uint32_t string=family+b->name;
    if(!void_vm_readable(MEM32(string),0x20))return 0;
    uint32_t data=void_call_guest_this(MEM32(MEM32(string)+0x18),string,0,NULL);
    uint32_t n=void_call_guest_this(MEM32(MEM32(string)+0x1C),string,0,NULL);
    if(n>S2_TEXT_BYTES||(n&&(!data||!void_vm_readable(data,n+1)||MEM8(data+n))))return 0;
    if(n)memcpy(value,GPTR(data),n);
    value[n]=0;*length=n;
    return s2_text_valid_utf8(value,n);
}
int s2_family_name_hit(uint32_t manager,uint32_t root,int x,int y)
{
    name_target target;void_regs saved;void_regs_save(&saved);
    int found=name_find(manager,root,x,y,&target);
    void_regs_load(&saved);
    return found;
}
int s2_family_name_active(void) { return session.target.window!=0; }
int s2_family_name_read(uint32_t manager,uint32_t root,int x,int y,uint8_t *value,unsigned *length)
{
    memset(&session.target,0,sizeof session.target);
    name_target target;void_regs saved;void_regs_save(&saved);
    int ok=name_find(manager,root,x,y,&target)&&
        name_get(family_bindings+s2_edition()->id,target.family,session.value,&session.length);
    void_regs_load(&saved);
    if(!ok)return 0;
    session.target=target;session.x=x;session.y=y;
    memcpy(value,session.value,session.length+1);*length=session.length;
    return 1;
}
/* IGZWinText::SetText of the label, as the card's own refresh does. */
static void name_show(const family_binding *b,const name_target *t)
{
    uint32_t slot=void_galloc(4);if(!slot)return;
    MEM32(slot)=0;
    uint32_t query[]={WIN_TEXT,slot};
    unsigned ok=void_call_guest_this(MEM32(MEM32(t->label)),t->label,2,query)&255;
    uint32_t text=MEM32(slot);void_gfree(slot);
    if(!ok||!text)return;
    uint32_t string=t->family+b->name;
    void_call_guest_this(MEM32(MEM32(text)+0x10),text,1,&string);
    void_call_guest_this(MEM32(MEM32(text)+8),text,0,NULL);
}
unsigned s2_family_name_write(uint32_t manager,uint32_t root,const uint8_t *value,unsigned length)
{
    const family_binding *b=family_bindings+s2_edition()->id;
    name_target before=session.target,now;
    memset(&session.target,0,sizeof session.target);
    uint8_t old[S2_TEXT_BYTES+1];unsigned old_length=0,result=S2_SLIDER_REJECTED;
    void_regs saved;void_regs_save(&saved);
    if(before.window&&length<=S2_TEXT_BYTES&&s2_text_valid_utf8(value,length)&&void_dispatch_find(b->assign)&&
       name_find(manager,root,session.x,session.y,&now)&&!memcmp(&before,&now,sizeof now)&&
       name_get(b,now.family,old,&old_length)&&old_length==session.length&&!memcmp(old,session.value,old_length)){
        uint32_t bytes=0;
        if(!length||(length==old_length&&!memcmp(old,value,length)))result=S2_SLIDER_LIMIT; /* a household keeps a name */
        else if(!(bytes=void_galloc(length+1)))result=S2_SLIDER_FAILED;
        else {
            memcpy(GPTR(bytes),value,length);MEM8(bytes+length)=0;
            void_call_guest_this(b->assign,now.family+b->name,1,&bytes);
            void_gfree(bytes);
            MEM8(now.family+b->dirty)=1;
            name_show(b,&now);
            result=name_get(b,now.family,old,&old_length)&&old_length==length&&!memcmp(old,value,length)?S2_SLIDER_CHANGED:S2_SLIDER_FAILED;
        }
    }
    void_regs_load(&saved);
    void_log("[family-name] write bytes=%u result=%u",length,result);
    return result;
}
