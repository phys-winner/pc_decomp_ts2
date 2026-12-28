/* Typed whole-field editing shared by CS/PS/LS. text-witnesses.json pins the ABI. */
#include "host.h"
#include "controls_binding.h"
#include "stories_text.h"
const s2_text_binding *s2_text_binding_current(void)
{ const s2_control_binding *b=s2_controls_binding();return b?b->text:0; }
static uint32_t text_type(uint32_t object)
{ return object&&void_vm_readable(object,4)?MEM32(object):0; }
static int text_slot(uint32_t vt,unsigned offset,uint32_t target)
{ return void_vm_readable(vt+offset,4)&&MEM32(vt+offset)==target&&void_dispatch_find(target); }
const s2_editor_api *s2_text_editor_api(const s2_text_binding *b,uint32_t primary)
{
    if(b)for(unsigned i=0;i<3;++i)if(b->editors[i].primary==primary)return b->editors+i;
    return 0;
}
int s2_text_interface(const s2_text_binding *b,uint32_t iface,const s2_editor_api *api)
{
    if(!b||!api||text_type(iface)!=api->secondary)return 0;
    if(api==b->editors)return text_slot(api->secondary,0xC0,api->get)&&
        text_slot(api->secondary,0xC4,api->length)&&text_slot(api->secondary,0xCC,api->set);
    uint32_t string=api==b->editors+1?iface+0x18:void_vm_readable(iface+4,4)?MEM32(iface+4):0;
    if(api==b->editors+2&&!string)return void_vm_readable(iface+4,4);
    return text_type(string)==b->string&&text_slot(b->string,0x18,api->get)&&text_slot(b->string,0x1C,api->length)&&
        (api==b->editors+1?text_slot(api->secondary,0x58,api->set):text_slot(b->string,b->string_set_slot,api->set));
}
int s2_text_editable(const s2_text_binding *b,uint32_t window)
{
    if(!b||!window||!void_vm_readable(window,0x150))return 0;
    const s2_editor_api *api=s2_text_editor_api(b,text_type(window));if(!api)return 0;
    unsigned flags=MEM32(window+0xD8);
    if(api==b->editors){
        if((flags&0x208003u)!=0x8003u||!void_vm_writable(window,0x150)||
           !(MEM8(window+0x138)&1)||(MEM8(window+0x139)&0x20))return 0;
    }else if(api==b->editors+1){
        if((flags&0x208003u)!=0x8003u||!void_vm_writable(window,0x160)||!MEM8(window+0x149)||
           !void_vm_readable(MEM32(window+0x118),4))return 0;
    }else if(!(flags&1u)||(flags&0x200000u))return 0;
    return text_slot(api->primary,0,api->qi)&&void_vm_readable(api->primary,12)&&
        void_dispatch_find(MEM32(api->primary+4))&&void_dispatch_find(MEM32(api->primary+8))&&
        s2_text_interface(b,window+0xE8,api);
}
int s2_text_get_shared(const s2_text_binding *b,uint32_t iface,uint32_t primary,uint8_t value[S2_TEXT_BYTES+1],unsigned *length)
{
    const s2_editor_api *api=s2_text_editor_api(b,primary);
    if(!s2_text_interface(b,iface,api))return 0;
    uint32_t object=api==b->editors?iface:api==b->editors+1?iface+0x18:MEM32(iface+4);
    if(!object){value[0]=0;*length=0;return 1;}
    unsigned n=void_call_guest_this(api->length,object,0,0);if(n>S2_TEXT_BYTES)return 0;
    uint32_t bytes=void_call_guest_this(api->get,object,0,0);
    if(n&&(!bytes||bytes>UINT32_MAX-n||!void_vm_readable(bytes,n)))return 0;
    if(n)memcpy(value,GPTR(bytes),n);value[n]=0;
    if(!s2_text_valid_utf8(value,n))return 0;*length=n;return 1;
}
unsigned s2_text_limit(uint32_t flags,uint32_t max_glyphs)
{
    unsigned limit=max_glyphs>=1&&max_glyphs<=S2_TEXT_UNITS?max_glyphs:S2_TEXT_DEFAULT_LIMIT;
    return flags&0x200u?limit:limit|S2_TEXT_MULTILINE; /* 0x200: singleline */
}
unsigned s2_text_limit_shared(const s2_text_binding *b,uint32_t iface,uint32_t primary)
{
    if(!b||s2_text_editor_api(b,primary)!=b->editors||!b->max_glyphs||!void_vm_readable(iface+b->max_glyphs,4))return S2_TEXT_DEFAULT_LIMIT;
    return s2_text_limit(MEM32(iface+0x50),MEM32(iface+b->max_glyphs));
}
int s2_text_set_shared(const s2_text_binding *b,uint32_t window,uint32_t iface,uint32_t bytes,unsigned length)
{
    const s2_editor_api *api=s2_text_editor_api(b,text_type(window));
    if(!s2_text_editable(b,window)||iface!=window+0xE8||!s2_text_interface(b,iface,api)||
       length>S2_TEXT_BYTES||!void_vm_readable(bytes,length+1)||MEM8(bytes+length)||!s2_text_valid_utf8(GPTR(bytes),length))return 0;
    uint32_t args[]={bytes,length,1};
    if(api==b->editors)void_call_guest_this(api->set,iface,3,args);
    else if(api==b->editors+1)void_call_guest_this(api->set,iface,1,args);
    else{
        uint32_t string=MEM32(iface+4);if(!string)return 0;
        void_call_guest_this(api->set,string,1,args); /* cRZString::operator=(const char *), slot +10 */
        if(text_type(window)==api->primary&&void_vm_readable(api->primary+b->refresh_slot,4)){
            uint32_t refresh=MEM32(api->primary+b->refresh_slot);
            if(void_dispatch_find(refresh))void_call_guest_this(refresh,window,0,0);
        }
    }
    return 1;
}

int s2_text_valid_utf8(const uint8_t *s, unsigned n)
{
    unsigned units = 0;
    for (unsigned i = 0; i < n;) {
        unsigned c = s[i++], count, minimum;
        if (!c) return 0;
        if (c < 0x80) { if (++units > S2_TEXT_UNITS) return 0; continue; }
        if (c >= 0xC2 && c <= 0xDF) { c &= 31; count = 1; minimum = 0x80; }
        else if (c >= 0xE0 && c <= 0xEF) { c &= 15; count = 2; minimum = 0x800; }
        else if (c >= 0xF0 && c <= 0xF4) { c &= 7; count = 3; minimum = 0x10000; }
        else return 0;
        if (count > n - i) return 0;
        while (count--) {
            unsigned b = s[i++];
            if ((b & 0xC0) != 0x80) return 0;
            c = (c << 6) | (b & 63);
        }
        if (c < minimum || c > 0x10FFFF || (c >= 0xD800 && c <= 0xDFFF)) return 0;
        units += c > 0xFFFF ? 2 : 1;
        if (units > S2_TEXT_UNITS) return 0;
    }
    return 1;
}

