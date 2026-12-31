/* The interface at the display's resolution over a scene of a lower render scale.
 *
 * With a render scale below 100% the back buffer is stored smaller than the
 * screen, and the interface, drawn into it last, would lose its text in too few
 * pixels. At the first interface draw of a frame the finished scene goes once
 * through the launcher's scene filters (or a linear resize, what the present
 * did) into an image of the size the back buffer has at 100%; from there on
 * that image stands for the back buffer (s2r_surface_image), so every
 * interface draw, copy and read keeps its Direct3D coordinates and only the
 * stored pixels per Direct3D pixel (s2r_image.scale) differ. The present shows
 * it without another filter pass.
 *
 * The 3D pictures inside the interface (the head of the pie menu) clear and use
 * depth: they get a depth image of the same size, made when first needed.
 *
 * The order is checked, not assumed. A clear or copy of the whole back buffer
 * starts the next scene and drops the image. Anything else of the scene after
 * the interface, or interface depth that was never cleared, copies the picture
 * back into the small image and goes on there; the next frames stay combined until
 * the interface has demonstrably come last for several frames. A failed
 * allocation leaves the combined way for the session. */
#include "s2r_internal.h"
#include "../host/sims2_settings.h"
#include <stdio.h>

enum { UI_CLEAN_FRAMES = 4, UI_RETRY_FRAMES = 120 };
typedef struct { int32_t x, y, right, bottom; } ui_rect;
static struct {
    s2r_image color, depth;
    int split;                        /* the image stands for the back buffer */
    const d3d_surface *ds;            /* private contents belong to this binding only */
    ui_rect cleared[2];               /* depth and stencil, in stored UI pixels */
    ui_rect bounds;
    float scale;
    int filtered, returned;           /* scene filters applied to the UI image / returned pixels */
    int failed, cooldown;
    uint32_t split_frame;
    int observing, candidate, contaminated, clean;
    uint32_t log_w, log_h, log_out_w, log_out_h;
    int log_state;
} U;

int s2r_ui_split(void) { return U.split; }
int s2r_ui_filtered(void) { return U.split || U.returned; }
s2r_image *s2r_ui_target(void) { return U.split ? &U.color : NULL; }
void s2r_ui_forget_depth(const d3d_surface *s)
{
    if (s == U.ds) U.ds = NULL;
}

s2r_image *s2r_ui_depth(const s2r_device *d)
{
    return U.split && U.ds && U.ds == d->dev->ds && U.depth.backend ? &U.depth : NULL;
}

static s2r_image *stored(s2r_device *d)
{
    d3d_surface *s = d->dev ? d->dev->backbuffer : NULL;
    s2r_image *img = s ? (s2r_image *)s->s2r : NULL;
    return img && img->backend ? img : NULL;
}

static void release(s2r_device *d, s2r_image *img)
{
    if (img->backend) d->be->image_destroy(d, img);
    memset(img, 0, sizeof *img);
}

static int create(s2r_device *d, s2r_image *img, uint32_t w, uint32_t h, uint32_t format, uint32_t usage, const s2r_image *like)
{
    if (img->backend && img->width == w && img->height == h && img->d3dfmt == format &&
        img->d3d_width == like->d3d_width && img->d3d_height == like->d3d_height) return 1;
    d->be->backbuffer(d);                    /* no pass may hold the old image */
    release(d, img);
    if (!s2r_image_describe(img, S2R_TEX_2D, w, h, 1, 1, format, usage, 0)) return 0;
    img->d3d_width = like->d3d_width; img->d3d_height = like->d3d_height;
    img->scale = (float)w / (float)like->d3d_width;
    img->is_backbuffer = usage == D3DUSAGE_RENDERTARGET;   /* its layout between passes; never screen_sized: no scene MSAA */
    if (d->be->image_create(d, img)) return 1;
    memset(img, 0, sizeof *img);
    return 0;
}

/* One line per change of the state or the sizes. */
static void report(const s2r_image *bb, int state, const char *text)
{
    uint32_t out_w = U.color.backend ? U.color.width : bb->width, out_h = U.color.backend ? U.color.height : bb->height;
    if (U.log_state == state && U.log_w == bb->width && U.log_h == bb->height && U.log_out_w == out_w && U.log_out_h == out_h) return;
    U.log_state = state; U.log_w = bb->width; U.log_h = bb->height; U.log_out_w = out_w; U.log_out_h = out_h;
    S2R_LOG("interface %s: scene %ux%u, interface %ux%u (render scale %d%%, upscaler %d, FXAA %d)", text, bb->width, bb->height,
        state == 1 ? out_w : bb->width, state == 1 ? out_h : bb->height, s2_render_scale(), s2_render_upscaler(), s2_render_aa());
}

void s2r_ui_drop(s2r_device *d)
{
    (void)d;
    U.split = U.candidate = U.returned = 0;
    U.ds = NULL;
}

void s2r_ui_release(s2r_device *d)
{
    /* Releasing private storage need not replace the small picture (resize). */
    U.split = U.candidate = U.observing = 0;
    U.ds = NULL;
    if (!U.color.backend && !U.depth.backend) return;
    d->be->backbuffer(d);
    release(d, &U.color);
    release(d, &U.depth);
}

/* The picture goes back into the small image: the scene continues there. */
void s2r_ui_return(s2r_device *d, const char *why)
{
    s2r_image *bb = stored(d);
    if (!U.split) return;
    s2r_target src = { .img = &U.color }, dst = { .img = bb };
    if (!bb) s2r_renderer_failed("Missing scene image on interface return", 0);
    uint32_t rect[4] = { 0, 0, bb->d3d_width, bb->d3d_height };
    if (!d->be->blit(d, &src, rect, &dst, rect, 1) && !d->be->blit(d, &src, rect, &dst, rect, 0))
        s2r_renderer_failed("Cannot copy composed interface back to scene", 0);
    s2r_ui_drop(d);
    U.returned = U.filtered;
    if (!why) return;
    U.observing = U.contaminated = 1;
    U.candidate = U.clean = 0;
    char text[120];
    snprintf(text, sizeof text, "in the scene's image (%s)", why);
    report(bb, 2, text);
}

/* Do not periodically switch back into a known bad order. Observe the same
 * boundary in the combined path without making any extra copies. */
void s2r_ui_presented(void)
{
    U.ds = NULL;
    if (U.cooldown) --U.cooldown;
    if (!U.observing) return;
    if (U.contaminated || !U.candidate) U.clean = 0;
    else if (++U.clean >= UI_CLEAN_FRAMES) U.observing = 0;
    U.contaminated = U.candidate = 0;
}

static int split(s2r_device *d)
{
    s2r_image *bb = stored(d);
    if (!bb || U.failed || U.cooldown) return 0;
    /* The requested scale may already belong to the next frame. */
    float k = d3d_screen_scale_at(bb->d3d_width, 100);
    uint32_t w = d3d_scaled_size(bb->d3d_width, k), h = d3d_scaled_size(bb->d3d_height, k);
    if (w <= bb->width || h <= bb->height) return 0;
    /* Observation uses the same dimensions and width-derived scale as create(). */
    U.bounds = (ui_rect){ 0, 0, (int32_t)w, (int32_t)h };
    U.scale = (float)w / (float)bb->d3d_width;
    if (U.observing) { U.candidate = 1; return 1; }
    U.failed = !create(d, &U.color, w, h, bb->d3dfmt, D3DUSAGE_RENDERTARGET, bb);
    if (U.failed || !d->be->upscale(d, bb, &U.color)) {
        if (!U.failed) U.cooldown = UI_RETRY_FRAMES;
        report(bb, 3, U.failed ? "in the scene's image (no image of the display's size)" :
            "in the scene's image (upscale failed, retry later)");
        s2r_ui_release(d);
        return 0;
    }
    U.filtered = U.returned || s2_render_upscaler() || s2_render_aa();
    U.split = 1; U.ds = NULL; U.split_frame = d->frame;
    report(bb, 1, "at the display's resolution");
    return 1;
}

static int on_backbuffer(const s2r_device *d)
{
    int back = d->dev->rt[0] && d->dev->rt[0] == d->dev->backbuffer;
    /* An offscreen pass may write the actual DS behind the private copy. */
    if (!back || U.ds != d->dev->ds) U.ds = NULL;
    return back;
}

static ui_rect intersect(ui_rect a, ui_rect b)
{
    if (a.x < b.x) a.x = b.x;
    if (a.y < b.y) a.y = b.y;
    if (a.right > b.right) a.right = b.right;
    if (a.bottom > b.bottom) a.bottom = b.bottom;
    return a;
}

static ui_rect window_rect(const uint32_t *p)
{
    return (ui_rect){ (int32_t)p[0], (int32_t)p[1], (int32_t)(p[0] + p[2]), (int32_t)(p[1] + p[3]) };
}

static ui_rect scaled_rect(ui_rect r, float k)
{
    return (ui_rect){ s2r_scaled(r.x, k), s2r_scaled(r.y, k), s2r_scaled(r.right, k), s2r_scaled(r.bottom, k) };
}

static ui_rect window_area(const d3d_device *dev)
{
    ui_rect r = window_rect(dev->st.viewport);
    if (dev->st.rs[174]) r = intersect(r, window_rect(dev->st.scissor));
    return r;
}

static int covers(ui_rect a, ui_rect b)
{
    return a.x <= b.x && a.y <= b.y && a.right >= b.right && a.bottom >= b.bottom;
}

/* Follow the same boundary while observing, including a depth-only start. */
static int begin_ui(s2r_device *d, int ui, int start)
{
    if (d->dev->rt[1] || d->dev->rt[2] || d->dev->rt[3]) {
        if (U.candidate) U.contaminated = 1;
        s2r_ui_return(d, "several render targets");
        return 0;
    }
    if (U.split || U.candidate) return 1;
    return ui && start && split(d);
}

static void combined(s2r_device *d, const char *why)
{
    if (U.candidate) U.contaminated = 1;
    s2r_ui_return(d, why);
}

void s2r_ui_before_draw(s2r_device *d, int ui)
{
    if (!on_backbuffer(d)) return;
    const uint32_t *rs = d->dev->st.rs;
    int z = d->dev->ds && rs[7] && (rs[14] || rs[23] != 8);
    int stencil = d->dev->ds && rs[52];
    if (!begin_ui(d, ui, !z && !stencil)) return;
    if (!ui) {
        combined(d, U.split_frame == d->frame ? "the scene goes on after the interface" : NULL);
        return;
    }
    if (z || stencil) {
        /* Draw scales once, including ui_scale. run_clear has already rounded
         * each UI edge before the backend applies the target scale alone. */
        float k = U.scale * (d->dev->ui_scale > 0.0f ? d->dev->ui_scale : 1.0f);
        ui_rect area = intersect(scaled_rect(window_area(d->dev), k), U.bounds);
        if (!U.ds || (z && !covers(U.cleared[0], area)) || (stencil && !covers(U.cleared[1], area))) {
            combined(d, "interface depth was not cleared");
            return;
        }
    }
    U.split_frame = d->frame;
}

void s2r_ui_before_clear(s2r_device *d, int ui, uint32_t flags, uint32_t count, const int32_t *rects)
{
    if (!on_backbuffer(d)) return;
    ui_rect area = window_area(d->dev), cleared = area;
    /* Keep one proven rectangle. Never infer coverage between disjoint clears. */
    if (count) {
        cleared = (ui_rect){0};
        for (uint32_t i = 0; i < count; ++i, rects += 4) {
            ui_rect r = intersect(area, (ui_rect){rects[0], rects[1], rects[2], rects[3]});
            if (r.right <= 0 || r.bottom <= 0) continue;
            if (r.x < r.right && r.y < r.bottom && (cleared.right == 0 || covers(r, cleared))) cleared = r;
        }
    }
    if (cleared.x >= cleared.right || cleared.y >= cleared.bottom || cleared.right <= 0 || cleared.bottom <= 0) return;
    int depth = (flags & 6u) && d->dev->ds;
    if ((flags & 1u) && (!ui || (!U.split && !U.candidate))) {
        s2r_image *bb = stored(d);
        if (bb && covers(scaled_rect(cleared, bb->scale), (ui_rect){0, 0, (int32_t)bb->width, (int32_t)bb->height})) {
            s2r_ui_drop(d);
            return;
        }
    }
    if (!begin_ui(d, ui, depth && !(flags & 1u))) return;
    if (!ui) {
        combined(d, U.split_frame == d->frame ? "a clear of the scene after the interface" : NULL);
        return;
    }
    if (!depth) return;
    s2r_target z;
    if (!s2r_surface_target(d->dev->ds, &z)) {
        combined(d, "missing depth surface");
        return;
    }
    if (U.split && !create(d, &U.depth, U.color.width, U.color.height, z.img->d3dfmt, D3DUSAGE_DEPTHSTENCIL, &U.color)) {
        U.failed = 1;
        combined(d, "no depth for the interface");
        return;
    }
    cleared = intersect(scaled_rect(cleared, U.scale), U.bounds);
    if (!U.ds) memset(U.cleared, 0, sizeof U.cleared);
    U.ds = d->dev->ds;
    if (flags & 2u) U.cleared[0] = cleared;
    if ((flags & 4u) && z.img->has_stencil) U.cleared[1] = cleared;
    U.split_frame = d->frame;
}

/* The next command may use the original DS, even in an offscreen pass.
 * Keep its contents current from the first private clear. Replay only DS
 * writes at scene resolution: neither backend can scale-blit packed Z/S
 * into an arbitrary (possibly multisampled) scene attachment. */
void s2r_ui_mirror_clear(s2r_device *d, uint32_t count, const int32_t *rects, uint32_t flags, float z, uint32_t stencil)
{
    if (!U.split || !d->dev->ds || d->dev->rt[0] != d->dev->backbuffer) return;
    U.split = 0;
    d->be->clear(d, count, rects, flags & 6u, 0, z, stencil);
    U.split = 1;
}

void s2r_ui_mirror_draw(s2r_device *d, const s2r_draw *draw)
{
    uint32_t *rs = d->dev->st.rs;
    if (!s2r_ui_depth(d) || !((rs[7] && rs[14]) || (rs[52] && rs[59]))) return;
    uint32_t mask = rs[168];
    U.split = 0;
    rs[168] = 0;
    d->be->draw(d, draw);
    rs[168] = mask;
    U.split = 1;
}

/* Resolve a replacement into the small image without relinquishing the composed one. */
int s2r_ui_overwrite(s2r_device *d, const d3d_surface *dst, const uint32_t *rect)
{
    return (U.split || U.candidate || U.returned) && d->dev && dst == d->dev->backbuffer &&
        !rect[0] && !rect[1] && rect[2] == dst->width && rect[3] == dst->height;
}
