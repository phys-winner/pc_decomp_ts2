/* Resource occupancy, not reference-operation counts. Final Release and the
 * eventual render-thread destructor are distinct, exposing queued deletes.
 * Texture-level surfaces use type 0 and zero storage bytes (parent owns it).
 * Byte classes: <=4 KiB, <=64 KiB, <=1 MiB, >1 MiB, based on D3D layout.
 * Metadata is requested struct/array payload, excluding malloc overhead. */
#ifndef MD_D3D_ROWS
#define MD_D3D_ROWS 1024u
#endif
typedef struct {
    uint32_t type, pool, format, size_class;
    uint64_t creates, releases, destroys, live_bytes, host_bytes;
} md_d3d_row;
static md_d3d_row *md_d3d_rows;
static uint32_t md_d3d_used;
static uint64_t md_d3d_drops;
static int md_d3d_failed;
static pthread_mutex_t md_d3d_lock = PTHREAD_MUTEX_INITIALIZER;

static void md_d3d_event(uint32_t type, uint32_t pool, uint32_t format, uint64_t bytes, uint64_t host, int event)
{
    if (!void_mem_diag_enabled) return;
    uint32_t size_class = bytes <= 4096 ? 0 : bytes <= 65536 ? 1 : bytes <= 1048576 ? 2 : 3;
    pthread_mutex_lock(&md_d3d_lock);
    if (md_d3d_failed) { ++md_d3d_drops; pthread_mutex_unlock(&md_d3d_lock); return; }
    if (!md_d3d_rows) md_d3d_rows = calloc(MD_D3D_ROWS, sizeof *md_d3d_rows);
    if (!md_d3d_rows) { md_d3d_failed = 1; ++md_d3d_drops; pthread_mutex_unlock(&md_d3d_lock); return; }
    uint32_t i;
    for (i = 0; i < md_d3d_used; ++i) {
        md_d3d_row *r = &md_d3d_rows[i];
        if (r->type == type && r->pool == pool && r->format == format && r->size_class == size_class) break;
    }
    if (i == md_d3d_used) {
        if (event != 0 || i == MD_D3D_ROWS) { ++md_d3d_drops; pthread_mutex_unlock(&md_d3d_lock); return; }
        md_d3d_rows[i] = (md_d3d_row){.type=type, .pool=pool, .format=format, .size_class=size_class};
        ++md_d3d_used;
    }
    md_d3d_row *r = &md_d3d_rows[i];
    if (event == 0) { ++r->creates; r->live_bytes += bytes; r->host_bytes += host; }
    else if (event == 1) { ++r->releases; r->live_bytes -= bytes; }
    else { ++r->destroys; r->host_bytes -= host; }
    pthread_mutex_unlock(&md_d3d_lock);
}

static uint64_t md_d3d_bytes(const d3d_format *f, uint32_t w, uint32_t h, uint32_t d, uint32_t levels, uint32_t faces)
{
    uint64_t bytes = 0;
    if (!f) return 0;
    for (uint32_t l = 0; l < levels; ++l) {
        uint32_t lw = w >> l ? w >> l : 1, lh = h >> l ? h >> l : 1, ld = d >> l ? d >> l : 1;
        bytes += (uint64_t)d3d_format_pitch(f, lw) * d3d_format_rows(f, lh) * ld;
    }
    return bytes * faces;
}
static void md_surface_event(d3d_surface *s, int event)
{
    if (!void_mem_diag_enabled) return;
    md_d3d_event(s->container ? 0 : D3DRTYPE_SURFACE, s->pool, s->format,
        s->container ? 0 : md_d3d_bytes(s->fmt, s->width, s->height, 1, 1, 1), sizeof *s, event);
}
static void md_texture_event(d3d_texture *t, int event)
{
    if (!void_mem_diag_enabled) return;
    uint64_t host = sizeof *t + (uint64_t)t->faces * t->levels * sizeof *t->surfaces;
    if (t->pool == D3DPOOL_MANAGED || t->pool == D3DPOOL_SYSTEMMEM || t->pool == D3DPOOL_SCRATCH)
        host += (uint64_t)t->faces * t->levels * sizeof *t->sysmem;
    md_d3d_event(t->rtype, t->pool, t->format,
        md_d3d_bytes(t->fmt, t->width, t->height, t->depth, t->levels, (uint32_t)t->faces), host, event);
}
static void md_buffer_event(d3d_buffer *b, int event)
{
    if (!void_mem_diag_enabled) return;
    md_d3d_event(b->index ? D3DRTYPE_INDEXBUFFER : D3DRTYPE_VERTEXBUFFER,
        b->pool, b->format, b->size, sizeof *b, event);
}

void d3d_mem_diag_dump(void)
{
    if (!void_mem_diag_enabled) return;
    pthread_mutex_lock(&md_d3d_lock);
    uint64_t host = 0;
    void_log("[memdiag] d3d rows=%u event_drops=%llu type0=texture_level_view classes=4KiB,64KiB,1MiB,larger bytes=D3D_logical",
        md_d3d_used, (unsigned long long)md_d3d_drops);
    for (uint32_t i = 0; i < md_d3d_used; ++i) {
        md_d3d_row *r = &md_d3d_rows[i]; host += r->host_bytes;
        /* Keep dead rows: create/release balance is part of the evidence. */
        void_log("[memdiag] d3d type=%u pool=%u format=%u class=%u live=%llu live_bytes=%llu creates=%llu releases=%llu destroys=%llu pending=%llu",
            r->type, r->pool, r->format, r->size_class, (unsigned long long)(r->creates-r->releases),
            (unsigned long long)r->live_bytes, (unsigned long long)r->creates, (unsigned long long)r->releases,
            (unsigned long long)r->destroys, (unsigned long long)(r->releases-r->destroys));
    }
    void_log("[memdiag] host subsystem=d3d_metadata requested_bytes=%llu table_bytes=%zu pending_arrays_may_be_freed=1",
        (unsigned long long)host, md_d3d_rows ? MD_D3D_ROWS * sizeof *md_d3d_rows : (size_t)0);
    pthread_mutex_unlock(&md_d3d_lock);
}
