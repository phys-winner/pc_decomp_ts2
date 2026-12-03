/* Optional occupancy attribution. Included once, after memory.c's heap code.
 * VM metadata uses vm_lock; host-origin guest blocks use heap_lock. Never
 * take these two locks together. No guest stack reads on the reporter. */
#include <malloc.h>
#include <time.h>

/* memory.c also links into standalone heap probes without a renderer. */
void d3d_mem_diag_dump(void) __attribute__((weak));
void d3d_rt_mem_diag_dump(void) __attribute__((weak));
void s2r_gles_mem_diag_dump(void) __attribute__((weak));

#ifndef MD_SITES
#define MD_SITES 1024u
#define MD_BLOCKS 131072u
#define MD_BUCKETS 32768u
#endif
typedef struct {
    const char *file;
    uint32_t line, caller;
    uint64_t bytes, blocks, creates, releases;
} md_site;
typedef struct { uint32_t block, size, site, next; } md_block;
typedef struct {
    uint16_t page_site[PAGES];
    md_site vm[MD_SITES], guest[MD_SITES];
    md_block blocks[MD_BLOCKS + 1];
    uint32_t heads[MD_BUCKETS], used, recycled, vm_count, guest_count;
    uint64_t vm_site_drops, guest_site_drops, block_drops;
} md_table;
static md_table *md;
int void_mem_diag_enabled;
typedef struct { const char *file; uint32_t line, caller; } md_context;
static __thread md_context md_scope;

static uint32_t md_site_find(md_site *sites, uint32_t *count, uint64_t *drops,
    const char *file, uint32_t line, uint32_t caller)
{
    for (uint32_t i = 1; i < *count; ++i)
        if (sites[i].line == line && sites[i].caller == caller && !strcmp(sites[i].file, file)) return i;
    if (*count == MD_SITES) { ++*drops; return 0; }
    uint32_t i = (*count)++;
    sites[i].file = file; sites[i].line = line; sites[i].caller = caller;
    return i;
}

/* Called before page_state changes, only after the host mapping succeeded.
 * Recommit of an already committed page preserves its original owner. */
static void md_pages(uint32_t first, uint32_t count, uint8_t state)
{
    if (!void_mem_diag_enabled) return;
    uint32_t site = 0;
    if (state == ST_COMMIT)
        site = md_site_find(md->vm, &md->vm_count, &md->vm_site_drops,
            md_scope.file ? md_scope.file : "image-or-untagged", md_scope.line, md_scope.caller);
    for (uint32_t p = first; p < first + count; ++p) {
        if (page_state[p] == ST_COMMIT && state != ST_COMMIT) {
            md_site *s = &md->vm[md->page_site[p]];
            s->bytes -= GUEST_PAGE; --s->blocks; ++s->releases;
            md->page_site[p] = 0;
        } else if (page_state[p] != ST_COMMIT && state == ST_COMMIT) {
            md->page_site[p] = (uint16_t)site;
            md_site *s = &md->vm[site];
            s->bytes += GUEST_PAGE; ++s->blocks; ++s->creates;
        }
    }
}

uint32_t void_md_vm_alloc(uint32_t address, uint32_t size, uint32_t type, uint32_t protect,
    const char *file, unsigned line, uint32_t caller)
{
    md_context saved = md_scope;
    md_scope = (md_context){file, line, caller};
    uint32_t result = void_vm_alloc(address, size, type, protect);
    md_scope = saved;
    return result;
}

uint32_t void_md_vm_map_file(int fd, uint64_t offset, uint32_t size, int writable, int shared,
    const char *file, unsigned line, uint32_t caller)
{
    md_context saved = md_scope;
    md_scope = (md_context){file, line, caller};
    uint32_t result = void_vm_map_file(fd, offset, size, writable, shared);
    md_scope = saved;
    return result;
}

static uint32_t md_bucket(uint32_t block) { return ((block >> 3) * 2654435761u) % MD_BUCKETS; }
static uint32_t *md_link(uint32_t block)
{
    uint32_t *link = &md->heads[md_bucket(block)];
    while (*link && md->blocks[*link].block != block) link = &md->blocks[*link].next;
    return link;
}

static void md_guest_add(uint32_t block, uint32_t size, const char *file, uint32_t line)
{
    if (!md->recycled && md->used == MD_BLOCKS) { ++md->block_drops; return; }
    uint32_t site = md_site_find(md->guest, &md->guest_count, &md->guest_site_drops, file, line, 0);
    uint32_t i = md->recycled;
    if (i) md->recycled = md->blocks[i].next;
    else i = ++md->used;
    uint32_t *head = &md->heads[md_bucket(block)];
    md->blocks[i] = (md_block){block, size, site, *head};
    *head = i;
    md_site *s = &md->guest[site];
    s->bytes += size; ++s->blocks; ++s->creates;
}

static void md_guest_remove(uint32_t block)
{
    uint32_t *link = md_link(block), i = *link;
    if (!i) return;
    md_block *b = &md->blocks[i];
    md_site *s = &md->guest[b->site];
    s->bytes -= b->size; --s->blocks; ++s->releases;
    *link = b->next;
    b->block = 0; b->next = md->recycled; md->recycled = i;
}

static void md_guest_resize(uint32_t old, uint32_t block, uint32_t size)
{
    uint32_t *link = md_link(old), i = *link;
    if (!i) return; /* Guest-origin block, or a dropped host-origin record. */
    md_block *b = &md->blocks[i];
    md->guest[b->site].bytes = md->guest[b->site].bytes - b->size + size;
    b->size = size;
    if (old != block) {
        *link = b->next;
        uint32_t *head = &md->heads[md_bucket(block)];
        b->next = *head; *head = i; b->block = block;
    }
}

uint32_t void_md_galloc(uint32_t size, const char *file, unsigned line)
{
    if (!void_mem_diag_enabled) return void_galloc(size);
    uint32_t handle = void_process_heap();
    pthread_mutex_lock(&heap_lock);
    uint32_t block = heap_alloc_raw(handle, size, 1);
    if (block) {
        if (void_heaptrack_enabled) ht_add(handle, block, size, (ht_key){{0}});
        md_guest_add(block, size, file, line);
    }
    pthread_mutex_unlock(&heap_lock);
    return block;
}

uint32_t void_md_gstrdup(const char *s, const char *file, unsigned line)
{
    size_t size = strlen(s) + 1;
    uint32_t block = void_md_galloc((uint32_t)size, file, line);
    if (block) memcpy(GPTR(block), s, size);
    return block;
}

int void_md_heap_free(uint32_t handle, uint32_t block)
{
    if (!void_mem_diag_enabled) return void_heap_free(handle, block);
    pthread_mutex_lock(&heap_lock);
    int ok = heap_free_raw(handle, block);
    if (ok && block) {
        if (void_heaptrack_enabled) ht_remove(block);
        md_guest_remove(block);
    }
    pthread_mutex_unlock(&heap_lock);
    return ok;
}

uint32_t void_md_heap_realloc(uint32_t handle, uint32_t block, uint32_t size, int zero, int in_place)
{
    if (!void_mem_diag_enabled) return void_heap_realloc(handle, block, size, zero, in_place);
    pthread_mutex_lock(&heap_lock);
    uint32_t moved = heap_realloc_raw(handle, block, size, zero, in_place);
    if (moved) {
        if (void_heaptrack_enabled) ht_resize(block, moved, size);
        md_guest_resize(block, moved, size);
    }
    pthread_mutex_unlock(&heap_lock);
    return moved;
}

static void md_top(const char *kind, md_site *sites, uint32_t count, uint64_t site_drops, uint64_t block_drops)
{
    uint32_t top[10] = {0}, n = 0;
    uint64_t total = 0, blocks = 0;
    for (uint32_t i = 0; i < count; ++i) {
        total += sites[i].bytes; blocks += sites[i].blocks;
        if (!sites[i].bytes && !sites[i].blocks) continue;
        unsigned pos = n;
        if (pos == 10 && sites[i].bytes <= sites[top[9]].bytes) continue;
        if (pos == 10) --pos; else ++n;
        while (pos && sites[i].bytes > sites[top[pos-1]].bytes) { top[pos] = top[pos-1]; --pos; }
        top[pos] = i;
    }
    void_log("[memdiag] %s total_bytes=%llu blocks_or_pages=%llu site_drops=%llu block_drops=%llu sites=%u",
        kind, (unsigned long long)total, (unsigned long long)blocks,
        (unsigned long long)site_drops, (unsigned long long)block_drops, count - 1);
    for (uint32_t j = 0; j < n; ++j) {
        md_site *s = &sites[top[j]];
        void_log("[memdiag] %s host=%s:%u caller_func=%08X live_bytes=%llu blocks_or_pages=%llu creates=%llu releases=%llu",
            kind, s->file ? s->file : "overflow", s->line, s->caller,
            (unsigned long long)s->bytes, (unsigned long long)s->blocks,
            (unsigned long long)s->creates, (unsigned long long)s->releases);
    }
}

static void md_dump(void)
{
    pthread_mutex_lock(&vm_lock);
    md_top("vm", md->vm, md->vm_count, md->vm_site_drops, 0);
    pthread_mutex_unlock(&vm_lock);
    pthread_mutex_lock(&heap_lock);
    md_top("host_guest", md->guest, md->guest_count, md->guest_site_drops, md->block_drops);
    pthread_mutex_unlock(&heap_lock);
    struct mallinfo info = mallinfo();
    void_log("[memdiag] host subsystem=all_malloc allocated_bytes=%llu diag_table_bytes=%zu heaptrack_table_bytes=%zu",
        (unsigned long long)(size_t)info.uordblks, sizeof *md, ht ? sizeof *ht : (size_t)0);
    if (d3d_mem_diag_dump) d3d_mem_diag_dump();
    if (d3d_rt_mem_diag_dump) d3d_rt_mem_diag_dump();
    if (s2r_gles_mem_diag_dump) s2r_gles_mem_diag_dump();
}

static void *md_reporter(void *unused)
{
    (void)unused;
    struct timespec deadline;
    if (clock_gettime(CLOCK_MONOTONIC, &deadline)) return NULL;
    for (;;) {
        deadline.tv_sec += 60;
        int error;
        do { error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL); } while (error == EINTR);
        if (error) { void_log("[memdiag] timer error=%d", error); return NULL; }
        md_dump();
    }
}

static void md_init(void)
{
    const char *env = getenv("PORT_MEM_DIAG");
    if (!env || strcmp(env, "1") || md) return;
    md = calloc(1, sizeof *md);
    if (!md) { void_log("[memdiag] table allocation failed"); return; }
    md->vm_count = md->guest_count = 1;
    void_mem_diag_enabled = 1;
    pthread_t thread;
    if (!pthread_create(&thread, NULL, md_reporter, NULL)) pthread_detach(thread);
    else void_log("[memdiag] reporter creation failed");
    void_log("[memdiag] enabled bytes=%zu period_s=60 caller_va_kind=function_entry vm_units=pages host_guest_units=blocks", sizeof *md);
}
