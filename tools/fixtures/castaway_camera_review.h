/* Included by the host menu fixture after inserting the real owner barrier. */
enum { SCENE = 0x1000, SCENE_HANDLER = 0x1200, OWNER = 0x1300, MODE = 0x1400,
       ROUTER = 0x1500, SERVICE = 0x1530, VIEW = 0x1600, NEXT_VIEW = 0x1640,
       BACKEND = 0x1680, ENTRIES = 0x16C0, LEVELS = 0x1700, CAMERA = 0x2200,
       SERVICE_VT = 0x012A0000, FIXTURE_VIEW_GET = 0x00F00001 };
static uint32_t current_service = SERVICE, service_view = VIEW, selected_override, native_suppressed;
static unsigned setters, bases, rotations, view_gets, selects, suppressions;
static void (*in_basis)(void), (*in_setter)(void);
static uint32_t last_setter;
#ifdef FIXTURE_GRANT
static void camera_start_cinematic(void){MEM32(VIEW+0xC)=1;}
#endif

static int camera_dispatch(uint32_t address)
{
    switch (address) {
        case 0x0042CE9Fu: case FIXTURE_VIEW_GET: case 0x010538A0u: case 0x010538B0u:
        case 0x010540F0u: case 0x009DEEA0u: case 0x009DDE60u: case 0x009DD300u:
        case 0x00CD80D0u: case 0x00E45CC0u: return 1;
        default: return 0;
    }
}

static uint32_t camera_thiscall(uint32_t va, uint32_t self, int n, const uint32_t *args)
{
    g_ecx = 0x80;
    g_eax = 0x90;
    switch (va) {
        case FIXTURE_VIEW_GET:
            assert(self == SERVICE && !n && !args);
            ++view_gets;
            return service_view;
        case 0x010538B0u:
            assert(self == service_view && !n && !args);
            ++suppressions;
            return native_suppressed || MEM32(self + 0x0C) != 0;
        case 0x010538A0u:
            assert(self == service_view && !n && !args);
            ++selects;
            return selected_override ? selected_override : MEM32(MEM32(self + 0x10) + MEM32(self + 0x1C) * 4);
        case 0x00CD80D0u: {
            assert(self == CAMERA && n == 4 && args[0] == g_esp && args[1] == g_esp + 16 && args[3] == 1);
            float distance;
            memcpy(&distance, &args[2], 4);
            assert(isfinite(distance) && distance > 0);
            /* +90 degrees about Z: nontrivial transpose/sign test for pan. */
            const float q[4] = {0, 0, 0.707106781f, 0.707106781f};
            memcpy(GPTR(args[1]), q, sizeof q);
            ++bases;
            if (in_basis) in_basis();
            return 0;
        }
        case 0x009DEEA0u: case 0x009DDE60u: case 0x009DD300u:
            assert(self == CAMERA && n == 1 && args[0] == g_esp && MEM8(self + 0x180) == 0);
            memcpy(GPTR(self + 0x168), GPTR(args[0]), 12);
            memcpy(GPTR(self + 0x174), GPTR(args[0]), 12);
            MEM8(self + 0x180) = 1;
            ++setters;
            last_setter = va;
            if (in_setter) in_setter();
            return 0;
        default: assert(0); return 0;
    }
}

static uint32_t void_call_guest(uint32_t va, int n, const uint32_t *args, int pops)
{
    assert(!pick_lock && !no_guest && !pops);
    g_flags = 0x132;
    if (va == 0x0042CE9Fu) { assert(!n && !args); return current_service; }
    assert(va == 0x00E45CC0u && n == 2 && args[0] == g_esp && args[1] == g_esp + 16);
    const float *q = GPTR(args[1]);
    assert(q[0] == 0 && q[1] == 0 && fabsf(q[2] - 0.707106781f) < 1e-6f && q[2] == q[3]);
    float *v = GPTR(args[0]), x = v[0];
    v[0] = -v[1];
    v[1] = x;
    ++rotations;
    return 0;
}

static void camera_layout(unsigned type, unsigned mode)
{
    const uint32_t vt[] = {0x011F7418, 0x011F7180, 0x011F6F90};
    const uint32_t layout[] = {0x011F7458, 0x011F71B0, 0x011F6FC0};
    const uint32_t adjustment[] = {0x4BC, 0x468, 0x484};
    const uint32_t caf[] = {0x011F7390, 0x011F70E8, 0x011F6EF8};
    const uint32_t setter[] = {0x009DEEA0, 0x009DDE60, 0x009DD300};
    memset(GPTR(CAMERA), 0, 0x500);
    MEM32(CAMERA) = vt[type];
    MEM32(CAMERA + 4) = layout[type];
    MEM32(layout[type] + 8) = adjustment[type] - 4;
    MEM32(vt[type] + 0x0C) = setter[type];
    MEM32(vt[type] + 0x2C) = 0x00CD80D0u;
    MEM32(ENTRIES) = CAMERA + adjustment[type];
    MEM32(MEM32(ENTRIES)) = caf[type];
    MEM32(CAMERA + 0x6C) = LEVELS;
    MEM32(CAMERA + 0x70) = LEVELS + 8;
    const float levels[] = {100, 2}, pos[] = {12, 20, 6};
    const float distance = 40, angle = 0.4f, pitch = 0.5f, fov = 1.570796327f;
    memcpy(GPTR(LEVELS), levels, sizeof levels);
    memcpy(GPTR(CAMERA + 0x168), pos, sizeof pos);
    memcpy(GPTR(CAMERA + 0x68), &distance, 4);
    memcpy(GPTR(CAMERA + 0xDC), &distance, 4);
    memcpy(GPTR(CAMERA + 0xC0), &angle, 4);
    memcpy(GPTR(CAMERA + 0x14C), &pitch, 4);
    memcpy(GPTR(CAMERA + 0x130), &fov, 4);
    MEM32(OWNER + 0x3C) = mode;
    s2_cs_camera_review_scope(SCENE_HANDLER, SCENE, OWNER);
}

static int camera_pick(void)
{
    assert(!pick_lock);
    no_guest = 1; /* mock_wait transfers ownership before processing the marker */
    int kind = cs_touch_query(11, 19, NULL);
    no_guest = 0;
    return kind;
}

static int camera_queue(float dx, float dy, float yaw, float zoom, float pitch, const float *pose)
{
    ++thread_id;
    no_guest = 1;
    int accepted = cs_camera_queue(dx, dy, yaw, zoom, pitch, pose);
    no_guest = 0;
    --thread_id;
    return accepted;
}

#ifdef FIXTURE_GRANT
static int granted = 1;
static int fixture_route_grant(uint32_t scene) { assert(scene == SCENE); return granted; }

static void process(unsigned serial)
{
    g_ecx = 9; g_eax = 10; g_esp = STACK; g_flags = 0x245;
    cs_touch_barrier(serial);
    assert(!pick_lock && g_ecx == 9 && g_eax == 10 && g_esp == STACK && g_flags == 0x245);
}

static void no_apply(unsigned serial)
{
    uint8_t before[0x500];
    memcpy(before, GPTR(CAMERA), sizeof before);
    unsigned count = setters;
    process(serial);
    assert(count == setters && !memcmp(before, GPTR(CAMERA), sizeof before));
}

static unsigned camera_before_modal;
static void camera_during_modal(void)
{
    no_apply(camera_before_modal);
    assert(!camera_pick() && !camera_queue(0, 0, .2f, 0, 0, NULL));
}

static void near_field(unsigned offset, float value)
{
    assert(fabsf(touch_float(CAMERA + offset) - value) < 0.0001f);
}
#endif

static void camera_tests(void)
{
    in_shutdown = NULL;
    init();
    chosen = SCENE;
    MEM32(SCENE) = CS_SCENE_VT;
    MEM32(SCENE + 4) = MANAGER;
    MEM32(SCENE + 0x58) = ROOT;
    MEM32(SCENE + 0xD8) = 3;
    MEM32(SCENE + 0xF4) = SERVICE;
    MEM8(SCENE + 0x104) = 1;
    MEM32(SCENE_HANDLER) = 0x011B5F60;
    MEM32(SCENE_HANDLER + 0x1C) = SCENE;
    owner_cache = OWNER;
    MEM32(OWNER) = 0x011ACC80;
    MEM32(OWNER + 0x58) = MODE;
    MEM32(OWNER + 0x6C) = SCENE + 0xE8;
    MEM32(OWNER + 0x70) = ROUTER;
    MEM32(ROUTER) = 0x011BF478;
    MEM32(ROUTER + 0x1C) = SCENE;
    MEM32(SERVICE) = SERVICE_VT;
    MEM32(SERVICE_VT + 0xD4) = FIXTURE_VIEW_GET;
    MEM32(VIEW) = 0x0129D040;
    MEM32(VIEW + 0x10) = ENTRIES;
    MEM32(VIEW + 0x14) = ENTRIES + 8;
    MEM32(VIEW + 0x20) = BACKEND;
    MEM32(BACKEND) = 0x0119589C;
    MEM32(0x0129D040 + 0x90) = 0x010540F0;
    MEM32(0x0129D040 + 0x94) = 0x010538A0;
    MEM32(0x0129D040 + 0x9C) = 0x010538B0;
    memcpy(GPTR(NEXT_VIEW), GPTR(VIEW), 0x24);
    camera_layout(0, 2);
    assert(!camera_queue(0.1f, 0, 0, 0.5f, 0, NULL)); /* no published anchor */
#ifndef FIXTURE_GRANT
    assert(!camera_pick() && view_gets == 1 && selects == 1 && suppressions == 1);
    assert(!camera_queue(0.1f, 0, 0, 0.5f, 0, NULL) && !setters && !bases);
    puts("CS camera review: shipping authorization remains closed");
#else
    MEM32(OWNER + 0x30) = 2;
    MEM8(OWNER + 0x54) = 1; /* simulation pause is independent of the input route */
    for (unsigned m = 0; m < 6; ++m) {
        const unsigned modes[] = {2, 3, 4, 11, 8, 9};
        const unsigned contexts[] = {S2_TOUCH_LIVE, S2_TOUCH_BUY, S2_TOUCH_BUILD, S2_TOUCH_BUY, S2_TOUCH_TOWN, S2_TOUCH_TOWN};
        const unsigned layouts[] = {0, 0, 1, 1, 2, 2};
        const uint32_t addrs[] = {0x009DEEA0u, 0x009DDE60u, 0x009DD300u};
        camera_layout(layouts[m], modes[m]);
        MEM8(SCENE + 0x129) = m & 1; /* both native routing legs can be granted */
        assert(camera_pick() == 2 && cs_anchor.context == contexts[m]);
        unsigned old = marker;
        assert(camera_queue(.1f, .05f, .3f, .5f, .2f, NULL));
        const unsigned queued = marker;
        assert(!camera_queue(0, 0, .4f, 0, 0, NULL) && marker == queued);
        no_apply(old); /* older pick marker cannot consume the camera command */
        unsigned b = bases, r = rotations, s = setters;
        process(queued);
        assert(bases == b + 1 && rotations == r + 3 && setters == s + 1 && last_setter == addrs[layouts[m]]);
        float distance = 40 * expf(-.5f), span = 2 * distance;
        near_field(0x68, distance); near_field(0xDC, distance); near_field(0xE0, distance);
        assert(MEM32(CAMERA + 0x6C) == LEVELS && MEM32(CAMERA + 0x70) == LEVELS + 8);
        near_field(0xC0, .7f); near_field(0xC4, .7f); near_field(0x14C, .7f); near_field(0x150, .7f);
        near_field(0x168, 12 - span * .05f * 5 * height / width);
        near_field(0x16C, 20 - span * .1f); near_field(0x170, 6);
        assert(MEM8(CAMERA + 0x1F0) && MEM8(CAMERA + 0x1F1) && MEM8(CAMERA + 0xC8) && MEM8(CAMERA + 0x154));
        const float pose[] = {42, 54, 66, -.5f, 200, 2};
        assert(camera_queue(0, 0, 0, 0, 0, pose));
        no_apply(queued); /* cannot replay a completed command */
        process(marker);
        assert(setters == s + 2 && bases == b + 1);
        near_field(0x168, 42); near_field(0x174, 42); near_field(0x16C, 54); near_field(0x170, 66);
        near_field(0x68, 100); near_field(0xC0, 6.283185307f - .5f); near_field(0x14C, 1); near_field(0x150, 1);
        assert(camera_queue(0, 0, 0, 0, -1.570796327f, NULL));
        process(marker);
        near_field(0x14C, 0); near_field(0x150, 0);
        assert(MEM32(CAMERA + 0x6C) == LEVELS);
    }
    camera_layout(0, 2);
    MEM8(SCENE + 0x129) = 0;
    assert(camera_pick() == 2);
    pending_count = 0; /* earlier mock_wait calls already delivered those markers */
    mock_lock(&input_lock);
    pend(0x200, 0, 0); /* earlier mouse record */
    mock_unlock(&input_lock);
    assert(camera_queue(0, 0, .2f, .5f, 0, NULL));
    void_input_pump();
    assert(wire_count == 2 && wire[0].msg == 0x200 && wire[1].msg == VOID_TOUCH_QUERY_MESSAGE &&
           wire[1].wparam == VOID_TOUCH_QUERY_COOKIE && wire[1].lparam == marker);
    chosen = BUTTON; /* model earlier event making an overlay the current hit */
    no_apply(wire[1].lparam);
    chosen = SCENE;
    /* Mutate a single identity/blocker after queuing, without notifying the
     * adapter. The barrier must pull and validate rather than trust the cache. */
#define REJECT_CHANGED(lvalue, bad) do { \
    uint32_t previous = (lvalue); \
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, .5f, 0, NULL)); \
    (lvalue) = (bad); no_apply(marker); (lvalue) = previous; \
    assert(!camera_queue(0, 0, .2f, 0, 0, NULL)); \
} while (0)
    REJECT_CHANGED(MEM32(CAMERA), 0x011F7180);
    REJECT_CHANGED(MEM32(CAMERA + 4), 0);
    REJECT_CHANGED(MEM32(MEM32(ENTRIES)), 0x011F0000);
    REJECT_CHANGED(MEM32(VIEW + 0x1C), UINT32_MAX);
    REJECT_CHANGED(selected_override, NEXT_VIEW);
    REJECT_CHANGED(service_view, NEXT_VIEW);
    REJECT_CHANGED(current_service, 0);
    REJECT_CHANGED(MEM32(VIEW + 0x0C), 1);
    REJECT_CHANGED(native_suppressed, 1);
    REJECT_CHANGED(MEM32(OWNER + 0x58), 0);
    REJECT_CHANGED(MEM32(OWNER + 0x3C), 3);
    REJECT_CHANGED(MEM32(MANAGER + 0x40), ROOT + 4);
    REJECT_CHANGED(MEM32(MANAGER + 0x17C), 1);
    REJECT_CHANGED(MEM32(ROUTER + 0x1C), ROOT);
    REJECT_CHANGED(MEM32(OWNER + 0x6C), SCENE);
    REJECT_CHANGED(MEM32(SCENE), CS_ROOT_VT);
    REJECT_CHANGED(MEM8(SCENE + 0x104), 0);
    REJECT_CHANGED(MEM32(SCENE_HANDLER + 0x1C), 0);
    REJECT_CHANGED(host_context, S2_TOUCH_LOADING);
    REJECT_CHANGED(chosen, BUTTON); /* higher-priority hit */
    REJECT_CHANGED(granted, 0); /* input takeover with same player selection */
#undef REJECT_CHANGED
    camera_layout(0, 6); assert(!camera_pick());
    camera_layout(0, 8); assert(!camera_pick()); /* wrong camera group */
    camera_layout(0, 2);
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, 0, 0, NULL));
    ++thread_id; no_guest = 1;
    cs_touch_barrier(marker); /* wrong owner performs no guest access */
    no_guest = 0; --thread_id;
    no_apply(marker);
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, 0, 0, NULL));
    s2_touch_cs_invalidate(); no_apply(marker); /* surface epoch, same guest pointers */
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, 0, 0, NULL));
    s2_touch_cs_drop_marker(marker); no_apply(marker);
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, 0, 0, NULL));
    camera_before_modal = marker;
    in_modal = camera_during_modal; modal(WINDOW); in_modal = NULL;
    no_apply(camera_before_modal);
    assert(camera_pick() == 2 && camera_queue(.1f, 0, .2f, .5f, 0, NULL));
    in_basis = s2_touch_cs_invalidate; no_apply(marker); in_basis = NULL;
    assert(camera_pick() == 2 && camera_queue(.1f, 0, .2f, .5f, 0, NULL));
    in_setter = s2_touch_cs_invalidate; process(marker); in_setter = NULL;
    near_field(0xC0, .4f); near_field(0x68, 40); /* no host writes after setter invalidates */
    assert(camera_pick() == 2 && camera_queue(.1f, 0, .2f, .5f, 0, NULL));
    in_setter = camera_start_cinematic; process(marker); in_setter = NULL;
    near_field(0xC0, .4f); near_field(0x68, 40); /* native cinematic can start inside the original setter */
    MEM32(VIEW + 0xC) = 0;
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, 0, 0, NULL));
    s2_cs_camera_review_scope(0, 0, 0); no_apply(marker); assert(!camera_pick());
    camera_layout(0, 2);
    assert(camera_pick() == 2 && camera_queue(0, 0, .2f, 0, 0, NULL));
    shutdown(MANAGER); no_apply(marker); init(); assert(!camera_pick());
    puts("CS camera review: owner barrier, layouts, and cancellation passed (mock route grant)");
#endif
}
