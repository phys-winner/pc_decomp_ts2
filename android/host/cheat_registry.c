/* Original registry transaction shared by all editions; guest calls stay on the UI owner.
 * PS/LS proof: build/gen114/parityport/cheat-witnesses.json. */
#include "host.h"
#include <stdio.h>
#include <stdatomic.h>
#include "sims2_settings.h"
#include "cheat_registry.h"
static atomic_int registry_testing,registry_testing_override;
int s2_cheat_testing_enabled(void){return atomic_load(&registry_testing);}
static int testing_word(const char *p, const char *word, size_t n)
{
    for (size_t i = 0; i < n; ++i) {
        unsigned char a = (unsigned char)p[i], b = (unsigned char)word[i];
        if (a >= 'A' && a <= 'Z') a = (unsigned char)(a + 32);
        if (b >= 'A' && b <= 'Z') b = (unsigned char)(b + 32);
        if (a != b) return 0;
    }
    return 1;
}

static const char *testing_skip(const char *p)
{
    while (*p == ' ' || *p == '\t') ++p;
    return p;
}

/* boolProp testingCheatsEnabled true|false. The guest property is separate;
 * this only publishes it to the touch checkbox. */
int s2_cheat_testing_assignment(const char *command, int *enabled)
{
    if (!command) return 0;
    const char *p = testing_skip(command);
    if (*p == '#' || *p == ';' || !*p) return 0;
    if (!testing_word(p, "boolprop", 8)) return 0;
    p += 8;
    if (*p != ' ' && *p != '\t') return 0;
    p = testing_skip(p);
    if (!testing_word(p, "testingcheatsenabled", 20)) return 0;
    p = testing_skip(p + 20);
    if (testing_word(p, "true", 4)) { p += 4; *enabled = 1; }
    else if (testing_word(p, "false", 5)) { p += 5; *enabled = 0; }
    else return 0;
    p = testing_skip(p);
    return *p == 0 || *p == '#' || *p == ';';
}


static void registry_testing_note(const char *command)
{
    int enabled=0;if(!s2_cheat_testing_assignment(command,&enabled))return;
    atomic_store(&registry_testing_override,1);atomic_store(&registry_testing,enabled);
}
void s2_cheat_testing_sample(const char *path)
{
    static int once;if(once||atomic_load(&registry_testing_override)||!path||!*path)return;once=1;
    FILE *file=fopen(path,"rb");if(!file)return;
    char line[1024];while(fgets(line,sizeof line,file)){
        size_t length=strlen(line);while(length&&(line[length-1]=='\r'||line[length-1]=='\n'))line[--length]=0;
        int enabled=0;if(s2_cheat_testing_assignment(line,&enabled))atomic_store(&registry_testing,enabled);
    }
    fclose(file);
}
static const s2_cheat_binding cheat_editions[]={
    {0xA10C9378,0xA0EB8188,0xA0CBE460,0xA0CBE190,0xA0001000,0xA0D99800},
    {0x14339FC,0x129D700,0x1058E20,0x1058E00,0x401000,0x1195000},
    {0x13A80FC,0x1223310,0xFE9750,0xFE9730,0x401000,0x111F19E},
    {0x12DB87C,0x116D6E8,0xF52DA0,0xF52D80,0x401000,0x10766D6}
};
const s2_cheat_binding *s2_cheat_registry_binding(void)
{
    switch(s2_edition()->id){
    case S2_EDITION_BASE:return cheat_editions;
    case S2_EDITION_CS:return cheat_editions+1;
    case S2_EDITION_PS:return cheat_editions+2;
    case S2_EDITION_LS:return cheat_editions+3;
    default:return 0;
    }
}
static uint32_t cheat_method(const s2_cheat_binding *binding, uint32_t object, unsigned slot)
{
    if (!object || !void_vm_readable(object, 4) || !void_vm_readable(MEM32(object), slot + 4)) return 0;
    uint32_t method = MEM32(MEM32(object) + slot);
    return method >= binding->text_begin && method < binding->text_end && void_dispatch_find(method) ? method : 0;
}

static char *cheat_string(uint32_t address, unsigned limit)
{
    if (!address) return NULL;
    unsigned n = 0;
    while (n < limit && void_vm_readable(address + n, 1) && MEM8(address + n)) ++n;
    if (n == limit || !void_vm_readable(address + n, 1)) return NULL;
    char *text = malloc(n * 3 + 1);
    if (!text) return NULL;
    size_t used = 0;
    for (unsigned i = 0; i < n; ++i) {
        uint8_t c = MEM8(address + i);
        used += void_utf8_encode(void_cp1252_to_u16(c), text + used);
    }
    text[used] = 0;
    return text;
}

unsigned s2_cheat_registry_run(const s2_cheat_binding *binding, const char *command, char ***rows, unsigned *count, s2_cheat_guard guard, void *scope)
{
    if (!binding||!command||!rows||!count||!guard||strlen(command)>512||strpbrk(command,"\r\n\t")) return S2_SLIDER_REJECTED;
    if (!void_vm_readable(binding->service, 4)) return S2_SLIDER_REJECTED;
    uint32_t service = MEM32(binding->service), query = cheat_method(binding,service, 0x14);
    if (!query || !guard(scope)) return S2_SLIDER_REJECTED;
    uint32_t slot = void_galloc(517);
    if (!slot) return S2_SLIDER_FAILED;
    MEM32(slot) = 0;
    uint32_t args[3] = { 0x2A4915EAu, 0x4A490E00u, slot };
    uint32_t queried = void_call_guest_this(query, service, 3, args) & 255u;
    uint32_t iface = MEM32(slot), release = queried ? cheat_method(binding,iface, 8) : 0;
    unsigned result = S2_SLIDER_REJECTED;
    if (!queried || !release || !void_vm_readable(iface, 4) || MEM32(iface) != binding->interface_table || !guard(scope)) goto done;
    if (*command) {
        memcpy(GPTR(slot + 4), command, strlen(command) + 1);
        uint32_t text = slot + 4;
        /* The original console uses this exact Execute(const char*) entry at A0CAA70D. */
        result = void_call_guest_this(binding->execute, iface, 1, &text) & 255u ? S2_SLIDER_CHANGED : S2_SLIDER_REJECTED;
    } else {
        uint32_t parser = void_call_guest_this(binding->parser, iface, 0, NULL);
        uint32_t length_fn = cheat_method(binding,parser, 0xA0), item_fn = cheat_method(binding,parser, 0xA4);
        if (!length_fn || !item_fn || !guard(scope)) goto done;
        unsigned n = void_call_guest_this(length_fn, parser, 0, NULL);
        if (!n || n > 8192) goto done;
        *rows = calloc(n, sizeof **rows);
        if (!*rows) { result = S2_SLIDER_FAILED; goto done; }
        for (unsigned i = 0; i < n; ++i) {
            if (!guard(scope)) goto done;
            uint32_t item = void_call_guest_this(item_fn, parser, 1, &i);
            uint32_t name_fn = cheat_method(binding,item, 0x14), help_fn = cheat_method(binding,item, 0x18);
            if (!name_fn || !help_fn) goto done;
            char *name = cheat_string(void_call_guest_this(name_fn, item, 0, NULL), 129);
            uint32_t brief = 0;
            uint32_t help_address = void_call_guest_this(help_fn, item, 1, &brief);
            char *help = help_address ? cheat_string(help_address, 4096) : calloc(1, 1);
            if (!name || !*name || !help || strpbrk(name, " \r\n\t")) { free(name); free(help); goto done; }
            size_t size = strlen(name) + strlen(help) + 2;
            char *row = malloc(size);
            if (row) snprintf(row, size, "%s\t%s", name, help);
            free(name); free(help);
            if (!row) { result = S2_SLIDER_FAILED; goto done; }
            (*rows)[(*count)++] = row;
        }
        result = S2_SLIDER_CHANGED;
    }
done:
    if(result==S2_SLIDER_CHANGED&&*command)registry_testing_note(command);
    if(result==S2_SLIDER_CHANGED&&!guard(scope))result=S2_SLIDER_CANCELLED;
    if (release) void_call_guest_this(release, iface, 0, NULL);
    void_gfree(slot);
    return result;
}

