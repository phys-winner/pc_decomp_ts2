/* Included by memory.c after the heap mutex. All aggregate and block operations
 * run under that mutex, including the underlying mspace operation. */
#include <stdlib.h>
#include <time.h>

#ifndef HT_BLOCKS
#define HT_BLOCKS (1u << 22)
#define HT_BUCKETS (1u << 20)
#define HT_SITES (1u << 16)
#endif
typedef struct { uint32_t pc[3]; } ht_key;
typedef struct { uint32_t block, size, heap, site, next; } ht_block;
typedef struct {
    ht_key key;
    uint32_t next;
    int64_t bytes, blocks, prev_bytes, prev_blocks;
    uint64_t allocs, frees;
} ht_site;
typedef struct {
    uint32_t buckets[HT_BUCKETS], site_heads[HT_SITES];
    ht_block nodes[HT_BLOCKS + 1];
    ht_site sites[HT_SITES + 1];
    uint32_t used, recycled, site_count;
    uint64_t block_drops, site_drops;
} ht_table;
static ht_table *ht;
int void_heaptrack_enabled;

/* The regular x86 lift requires a synthetic return marker. Remember the
 * actual E8 fall-through in a bounded thread-local shadow of those slots. */
typedef struct { uint32_t slot, pc; } ht_hint;
static __thread ht_hint ht_frames[3];
void void_heaptrack_call(void (*target)(void), uint32_t pc)
{
    ht_hint saved[3];
    memcpy(saved, ht_frames, sizeof saved);
    ht_frames[2] = ht_frames[1];
    ht_frames[1] = ht_frames[0];
    ht_frames[0] = (ht_hint){g_esp, pc};
    target();
    memcpy(ht_frames, saved, sizeof saved);
}

/* A native longjmp can skip the restoration above. Discard hints before
 * resuming a guest handler; its surviving real stack remains authoritative. */
void void_heaptrack_unwind(void)
{
    if (void_heaptrack_enabled) memset(ht_frames, 0, sizeof ht_frames);
}

static uint32_t ht_return(uint32_t slot)
{
    uint32_t pc = MEM32(slot);
    if (pc == RECOMP_RETADDR) {
        for (unsigned i = 0; i < 3; ++i)
            if (ht_frames[i].slot == slot) return ht_frames[i].pc;
    }
    /* Original PE .text ranges, excluding data, import thunks and marker. */
    if ((pc >= 0xA0001000 && pc < 0xA0D9A000) ||
        (pc >= 0x00401000 && pc < 0x01195000) ||
        (pc >= 0x60001000 && pc < 0x6004C50A)) return pc;
    return 0;
}

static ht_key ht_caller(void)
{
    ht_key key = {{0}};
    uint32_t sp = g_esp, tib = g_fs_base;
    if (!tib || (tib & 3) || !void_vm_readable(tib, 12)) return key;
    uint32_t hi = MEM32(tib + 4), lo = MEM32(tib + 8);
    if ((sp & 3) || sp < lo || sp >= hi || hi-sp < 4 || !void_vm_readable(sp, 4)) return key;
    key.pc[0] = ht_return(sp);
    unsigned depth = 1;
    /* The frameless cases have the import return, three arguments, and
     * optionally saved registers between ESP and the wrapper return slot. */
    unsigned offset = 0;
    switch (key.pc[0]) {
    case 0xA00CF730: case 0xA01BE434: case 0x0040E799: case 0x00DE49B3:
    case 0x00D0DFBC: case 0x600494E2:
        offset = 16;
        break;
    case 0x00D0E39A: case 0x60047287: case 0x60049BCE:
        offset = 24;
        break;
    case 0x6004A3B0:
        offset = 28;
        break;
    case 0xA084622A: case 0xA0849A47: case 0x00D0265E: case 0x00D044D7:
    case 0x00D04C99:
        break;
    default:
        return key;
    }
    if (offset) {
        if (hi - sp < offset + 4 || !void_vm_readable(sp + offset, 4)) return key;
        sp += offset;
        key.pc[depth++] = ht_return(sp);
        if (!key.pc[1]) return key;
    }
    for (uint32_t bp = g_ebp; depth < 3; ++depth) {
        if ((bp & 3) || bp <= sp || bp >= hi || hi-bp < 8 || !void_vm_readable(bp, 8)) break;
        key.pc[depth] = ht_return(bp+4);
        if (!key.pc[depth]) break;
        /* CS malloc retry wrapper D02670 calls D025F5 with one argument
         * and no EBP frame. Recover its return before following older EBP. */
        if (depth == 1 && key.pc[1] == 0x00D02680) {
            if (hi - bp >= 16 && void_vm_readable(bp + 12, 4)) key.pc[2] = ht_return(bp + 12);
            break;
        }
        sp = bp;
        bp = MEM32(bp);
    }
    return key;
}

static uint32_t ht_mix(uint32_t x)
{
    x ^= x >> 16;
    x *= 0x7feb352du;
    return x ^ (x >> 15);
}

static uint32_t ht_site_id(ht_key key)
{
    uint32_t bucket = ht_mix(key.pc[0] ^ ht_mix(key.pc[1] ^ ht_mix(key.pc[2]))) % HT_SITES;
    for (uint32_t i = ht->site_heads[bucket]; i; i = ht->sites[i].next)
        if (!memcmp(&key, &ht->sites[i].key, sizeof key)) return i;
    if (ht->site_count == HT_SITES) { ++ht->site_drops; return 0; }
    uint32_t id = ++ht->site_count;
    ht->sites[id].key = key;
    ht->sites[id].next = ht->site_heads[bucket];
    ht->site_heads[bucket] = id;
    return id;
}

static uint32_t *ht_link(uint32_t block)
{
    uint32_t *link = &ht->buckets[ht_mix(block >> 3) % HT_BUCKETS];
    while (*link && ht->nodes[*link].block != block) link = &ht->nodes[*link].next;
    return link;
}

static void ht_add(uint32_t heap, uint32_t block, uint32_t size, ht_key key)
{
    if (!ht->recycled && ht->used == HT_BLOCKS) { ++ht->block_drops; return; }
    uint32_t site = ht_site_id(key);
    if (!site) return;
    uint32_t i = ht->recycled;
    if (i) ht->recycled = ht->nodes[i].next;
    else i = ++ht->used;
    uint32_t *head = &ht->buckets[ht_mix(block >> 3) % HT_BUCKETS];
    ht->nodes[i] = (ht_block){block, size, heap, site, *head};
    *head = i;
    ht_site *s = &ht->sites[site];
    s->bytes += size;
    ++s->blocks;
    ++s->allocs;
}

static void ht_remove(uint32_t block)
{
    uint32_t *link = ht_link(block), i = *link;
    if (!i) return;
    ht_block *n = &ht->nodes[i];
    ht_site *s = &ht->sites[n->site];
    s->bytes -= n->size;
    --s->blocks;
    ++s->frees;
    *link = n->next;
    n->block = 0;
    n->next = ht->recycled;
    ht->recycled = i;
}

static void ht_resize(uint32_t old, uint32_t block, uint32_t size)
{
    uint32_t *link = ht_link(old), i = *link;
    if (!i) return; /* Originally dropped. */
    ht_block *n = &ht->nodes[i];
    ht->sites[n->site].bytes += (int64_t)size - n->size;
    n->size = size;
    if (old != block) {
        *link = n->next;
        uint32_t *head = &ht->buckets[ht_mix(block >> 3) % HT_BUCKETS];
        n->next = *head;
        *head = i;
        n->block = block;
    }
}

static void ht_destroy(uint32_t handle)
{
    for (uint32_t i = 1; i <= ht->used; ++i)
        if (ht->nodes[i].block && ht->nodes[i].heap == handle) ht_remove(ht->nodes[i].block);
}

#define HT_TOP 30
static int64_t ht_score(uint32_t id, int growth)
{
    ht_site *s = &ht->sites[id];
    return growth ? s->bytes - s->prev_bytes : s->bytes;
}

void void_heaptrack_dump(void)
{
    if (!void_heaptrack_enabled) return;
    pthread_mutex_lock(&heap_lock);
    int64_t bytes = 0, blocks = 0;
    for (uint32_t i = 1; i <= ht->site_count; ++i) {
        bytes += ht->sites[i].bytes;
        blocks += ht->sites[i].blocks;
    }
    void_log("[heaptrack] sites=%u tracked_bytes=%lld tracked_blocks=%lld block_drops=%llu site_drops=%llu",
             ht->site_count, (long long)bytes, (long long)blocks,
             (unsigned long long)ht->block_drops, (unsigned long long)ht->site_drops);
    for (int growth = 0; growth <= 1; ++growth) {
        uint32_t top[HT_TOP] = {0};
        unsigned count = 0;
        for (uint32_t id = 1; id <= ht->site_count; ++id) {
            unsigned pos = count;
            int64_t score = ht_score(id, growth);
            if (pos == HT_TOP && score <= ht_score(top[pos-1], growth)) continue;
            if (pos == HT_TOP) --pos;
            else ++count;
            while (pos && score > ht_score(top[pos-1], growth)) {
                top[pos] = top[pos-1];
                --pos;
            }
            top[pos] = id;
        }
        void_log("[heaptrack] top=%s", growth ? "growth" : "live");
        for (unsigned j = 0; j < count; ++j) {
            ht_site *s = &ht->sites[top[j]];
            void_log("[heaptrack] site=%08X/%08X/%08X live=%.3fKB blocks=%lld d_live=%.3fKB d_blocks=%lld allocs=%llu frees=%llu",
                     s->key.pc[0], s->key.pc[1], s->key.pc[2], s->bytes/1024.0, (long long)s->blocks,
                     (s->bytes-s->prev_bytes)/1024.0, (long long)(s->blocks-s->prev_blocks),
                     (unsigned long long)s->allocs, (unsigned long long)s->frees);
        }
    }
    for (uint32_t i = 1; i <= ht->site_count; ++i) {
        ht->sites[i].prev_bytes = ht->sites[i].bytes;
        ht->sites[i].prev_blocks = ht->sites[i].blocks;
    }
    pthread_mutex_unlock(&heap_lock);
}

static void *ht_reporter(void *unused)
{
    (void)unused;
    struct timespec deadline;
    if (clock_gettime(CLOCK_MONOTONIC, &deadline)) return NULL;
    for (;;) {
        deadline.tv_sec += 300;
        int error;
        do {
            error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL);
        } while (error == EINTR);
        if (error) { void_log("[heaptrack] reporter timer error=%d", error); break; }
        void_heaptrack_dump();
    }
    return NULL;
}

static void ht_init(void)
{
    const char *env = getenv("PORT_HEAP_TRACK");
    if (!env || strcmp(env, "1") || ht) return;
    ht = calloc(1, sizeof *ht);
    if (!ht) { void_log("[heaptrack] table allocation failed"); return; }
    void_heaptrack_enabled = 1;
    pthread_t thread;
    if (!pthread_create(&thread, NULL, ht_reporter, NULL)) pthread_detach(thread);
    else void_log("[heaptrack] periodic reporter creation failed");
    void_log("[heaptrack] enabled capacity=%u bytes=%zu", HT_BLOCKS, sizeof *ht);
}
