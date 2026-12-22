/* Test-only bounded frontier capture. Production bootstrap never registers a
 * replacement for any protected entry. No fixture frontier returns to guest. */
#ifdef VOID_PETSTORIES
#include "host.h"
#include <unistd.h>
static uint32_t root, frontier;
static void fixture_stdcall(void)
{
    if(MEM32(g_esp)!=0x01CD2464u || ARG(0)!=0x03002000u)
        void_fatal("PS dynamic-tail fixture frame mismatch");
    g_eax=0xA1B2C3D4u; g_esp+=8;
}
void petstories_cpuid_audit(void)
{
    void_cpuid(0,0);
    uint32_t b=g_ebx,c=g_ecx,d=g_edx;
    void_cpuid(0x80000001u,0);
    fprintf(stderr,"PS_CPUID {\"vendor\":[%u,%u,%u],\"extended_edx\":%u,\"3dnow\":%u}\n",b,d,c,g_edx,(g_edx>>30)&3u);
    fflush(stderr); _exit((g_edx&0xC0000000u)?1:0);
}
static void capture(void)
{
    fprintf(stderr, "PS_FIXTURE {\"root\":%u,\"frontier\":%u,\"regs\":[%u,%u,%u,%u,%u,%u,%u,%u],\"flags\":%u,\"stack\":\"",
        root, frontier, g_eax,g_ecx,g_edx,g_ebx,g_esp,g_ebp,g_esi,g_edi,
        recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1));
    for (uint32_t a=0x0300DF80u;a<0x0300E080u;++a) fprintf(stderr,"%02x",MEM8(a));
    fprintf(stderr,"\"}\n"); fflush(stderr); _exit(0);
}
void petstories_fixture_run(uint32_t entry)
{
    root = entry;
    if (!void_vm_alloc(0x03000000u,0x10000u,0x3000u,4u)) void_fatal("PS fixture allocation failed");
    memset(GPTR(0x03000000u),0,0x10000u);
    g_eax=0x11223344u; g_ecx=0x03001000u; g_edx=0x55667788u; g_ebx=0x1234u;
    g_esp=0x0300E000u; g_ebp=0x0300F000u; g_esi=0x24u; g_edi=0xCAFEBABEu;
    g_flag_k=FK_EFLAGS; g_flag_a=0x246u; g_flag_b=0; g_flag_cf=0;
    MEM32(g_ecx+8)=0x1000u; MEM32(g_esp)=root==0x0140D440u?0x004D5199u:RECOMP_RETADDR;
    MEM32(g_esp+4)=root==0x0199D000u?0x01CC95F2u:0x13572468u; MEM32(g_esp+8)=0x24681357u;
    if(root==0x01CD2452u) {
        g_eax=0x03001000u; MEM32(g_eax)=0x03002000u;
        MEM32(0x013A8874u)=void_thunk(fixture_stdcall,"PS fixture stdcall");
        frontier=0x01CD2464u;
    } else if(root==0x0199F518u) {
        /* Source PUSH [LeaveCriticalSection IAT]; RET must resume here.
         * The fixture exercises the real shared stdcall shim and captures
         * before the original continuation executes any further operation. */
        MEM32(g_esp+4)=0x03001000u;
        MEM32(0x03001018u)=1;
        frontier=0x0199F53Fu;
    } else if(root==0x0199D000u) {
        frontier=0;
        for(uint32_t p=0x0199D040u;p<0x0199E400u;p+=8) if(MEM32(p)==0x01CC95F2u) { frontier=MEM32(p+4); break; }
        if(!frontier) void_fatal("PS fixture key is absent from original gateway table");
    } else frontier=MEM32(root==0x01CE64F4u?0x01CC7324u:0x01A9EA04u);
    void_dispatch_add(frontier,capture);
    void_resolve(root)();
    void_fatal("PS fixture unexpectedly returned from %08X",root);
}
#endif
