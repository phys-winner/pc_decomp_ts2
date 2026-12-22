/* Optional bounded diagnostic snapshot, never a guest callback replacement. */
#ifdef VOID_PETSTORIES
#include "host.h"
#include <unistd.h>
void void_files_trace_flush(void);
void petstories_snapshot_trace(uint32_t entry)
{
    const char *selected=getenv("PS_SNAPSHOT_ENTRY");
    if(!selected || (uint32_t)strtoul(selected,NULL,16)!=entry) return;
    static unsigned seen;
    const char *nth=getenv("PS_SNAPSHOT_NTH");
    if(++seen!=(unsigned)(nth?strtoul(nth,NULL,10):1u)) return;
    char name[1400];
    snprintf(name,sizeof name,"%s/ps-snapshot-%08X.bin",void_data_dir(),entry);
    FILE *memory=fopen(name,"wb");
    snprintf(name,sizeof name,"%s/ps-snapshot-%08X.json",void_data_dir(),entry);
    FILE *meta=fopen(name,"w");
    if(!memory || !meta) void_fatal("PS diagnostic snapshot open failed");
    fprintf(meta,"{\"entry\":%u,\"caller\":%u,\"regs\":[%u,%u,%u,%u,%u,%u,%u,%u],\"fs_base\":%u,\"flags\":%u,\"regions\":[",
        entry,g_cur_func,g_eax,g_ecx,g_edx,g_ebx,g_esp,g_ebp,g_esi,g_edi,g_fs_base,
        recomp_eflags(g_flag_k,g_flag_a,g_flag_b,g_flag_cf,1));
    uint64_t offset=0; unsigned regions=0;
    for(uint32_t address=0x10000u;address<0x80000000u;) {
        if(!void_vm_readable(address,4096u)) { address+=4096u; continue; }
        uint32_t first=address;
        do { address+=4096u; } while(address<0x80000000u && void_vm_readable(address,4096u));
        uint32_t length=address-first;
        if(fwrite(GPTR(first),1,length,memory)!=length) void_fatal("PS diagnostic snapshot write failed");
        fprintf(meta,"%s{\"base\":%u,\"size\":%u,\"offset\":%llu}",regions?",":"",first,length,(unsigned long long)offset);
        offset+=length; ++regions;
    }
    fprintf(meta,"]}\n"); fclose(memory); fclose(meta);
    void_log("[petstories] snapshot entry=%08X regions=%u bytes=%llu",entry,regions,(unsigned long long)offset);
    void_files_trace_flush(); void_log_flush();
    if(getenv("PS_SNAPSHOT_EXIT")) _exit(0);
}
#endif
