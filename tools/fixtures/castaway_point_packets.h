/* Exercises original packet production, the real two queues, and owner preflight.
 * Only guest objects/queries and host platform primitives are mocked. */
static queue_t *packet_queue;
static uint32_t button_state(unsigned vk)
{
    g_esp = STACK;
    MEM32(STACK + 4) = vk;
    return GetKeyState_impl();
}
static qmsg_t take_packet(unsigned msg)
{
    qmsg_t m;
    assert(queue_read(packet_queue, 0, 0, 0, 1, &m));
    assert(m.msg == msg && m.hwnd == main_window);
    return m;
}
static void no_packet(void)
{
    qmsg_t m;
    assert(!queue_read(packet_queue, 0, 0, 0, 1, &m));
}
static void point_barrier(void)
{
    void_input_pump();
    qmsg_t m = take_packet(VOID_TOUCH_QUERY_MESSAGE);
    assert(m.wparam == VOID_CS_POINT_COOKIE);
    g_ecx = 123; g_eax = 456; g_esp = STACK; g_flags = 0x245;
    s2_touch_cs_point_barrier(m.lparam);
    assert(g_ecx == 123 && g_eax == 456 && g_esp == STACK && g_flags == 0x245);
}
static int point_request(int detents)
{
    no_guest = 1;
    int accepted = s2_touch_cs_packet(11, 19, detents, s2_touch_layout_epoch());
    no_guest = 0;
    return accepted;
}
/* Quick taps in Build mode. The tap that waits for its answer is queued behind the click before it: the game's mouse
 * capture for that click must not end the wait, anything else must. */
static void quick_tap_tests(uint32_t owner, uint32_t object, uint32_t selection)
{
    enum { KEEP, MODE, TOOL, DIALOG, RELEASED, STRANGER, FOCUS, LIVE, CASES };
    const uint32_t entry = MEM32(selection);
    for (int change = KEEP; change < CASES; ++change) {
        unsigned mode = change == LIVE ? 2 : 4;
        MEM32(owner + 0x3C) = MEM32(owner + 0x40) = mode; MEM32(object) = change == LIVE ? 0x011ACBD8 : 0x011ACBE0;
        s2_touch_cs_observe();
        assert(cs_touch_query(11, 19, NULL) == 2 && s2_touch_cs_world_context() == (change == LIVE ? S2_TOUCH_LIVE : S2_TOUCH_BUILD));
        assert(point_request(0)); point_barrier();
        take_packet(0x200); s2_touch_cs_observe(); take_packet(0x201);
        unsigned epoch = s2_touch_layout_epoch();
        capture_window = main_window;
        /* The next finger is down: its question waits behind the up. */
        cs_touch.waiting = pick_pending = 1; pick_done = 0; pick_x = 11; pick_y = 19; pick_radius = 0;
        if (!++pick_serial) ++pick_serial;
        unsigned waiting = pick_serial;
        if (change == MODE) MEM32(owner + 0x3C) = MEM32(owner + 0x40) = 2;
        if (change == TOOL) MEM32(selection) = entry + 4;
        if (change == DIALOG) MEM32(MANAGER + 0x38) = MEM32(MANAGER + 0x17C) = 1;
        if (change == RELEASED) take_packet(0x202); /* the capture outlives the click */
        if (change == STRANGER) capture_window = 0x7777;
        if (change == FOCUS) focus_window = 0;
        s2_touch_cs_observe();
        if (change == KEEP) {
            assert(s2_touch_layout_epoch() == epoch && !pick_done && pick_pending && s2_touch_cs_world_context() == S2_TOUCH_BUILD);
            assert(!cs_packet.serial && cs_packet_world.scene && point_request(0)); /* one click each, in order */
            take_packet(0x202); capture_window = 0; s2_touch_cs_observe();
            assert(s2_touch_layout_epoch() == epoch && !pick_done);
            cs_touch_barrier(waiting);
            assert(pick_done == waiting && pick_result == 2 && s2_touch_layout_epoch() == epoch);
            cs_touch.waiting = 0;
            point_barrier(); take_packet(0x200); take_packet(0x201); take_packet(0x202); no_packet();
        } else {
            assert(s2_touch_layout_epoch() != epoch && pick_done == waiting && !pick_result && !cs_packet_world.scene);
            cs_touch.waiting = pick_pending = 0;
            MEM32(MANAGER + 0x38) = MEM32(MANAGER + 0x17C) = 0; MEM32(selection) = entry; focus_window = main_window;
            if (change != RELEASED) take_packet(0x202);
            capture_window = 0; no_packet();
        }
    }
    MEM32(owner + 0x3C) = MEM32(owner + 0x40) = 3; MEM32(object) = 0x011ACBF4;
    s2_touch_cs_observe();
}
static void packet_tests(void)
{
    enum { SCENE = 0x1000, OWNER = 0x1300, MODE = 0x1400, ROUTER = 0x1500,
        SERVICE = 0x1530, VIEW = 0x1600, BACKEND = 0x1680, ENTRIES = 0x16C0, CAF = 0x1800 };
    init(); chosen = SCENE;
    MEM32(SCENE) = CS_SCENE_VT; MEM32(SCENE + 4) = MANAGER;
    MEM32(SCENE + 0x58) = WINDOW; /* not a direct child of root */
    MEM32(SCENE + 0xD8) = 3; MEM32(SCENE + 0xF4) = SERVICE; MEM8(SCENE + 0x104) = 1;
    owner_cache = OWNER; MEM32(OWNER) = 0x011ACC80;
    MEM32(OWNER + 0x30) = 1; MEM32(OWNER + 0x54) = 1; /* ordinary paused Buy */
    MEM32(OWNER + 0x3C) = MEM32(OWNER + 0x40) = 3;
    MEM32(OWNER + 0x58) = MODE; MEM32(MODE) = 0x011ACBF4;
    MEM32(OWNER + 0x6C) = SCENE + 0xE8; MEM32(OWNER + 0x70) = ROUTER;
    MEM32(ROUTER) = 0x011BF478; MEM32(ROUTER + 0x1C) = SCENE;
    packet_service = SERVICE; MEM32(SERVICE) = 0x012A0000; MEM32(0x012A00D4) = 0x00F00001;
    packet_view = VIEW; MEM32(VIEW) = 0x0129D040;
    MEM32(VIEW + 0x10) = ENTRIES; MEM32(VIEW + 0x14) = ENTRIES + 4;
    MEM32(VIEW + 0x20) = BACKEND; MEM32(BACKEND) = 0x0119589C;
    MEM32(ENTRIES) = CAF; MEM32(CAF) = 0x011F7390;

    windows[0] = (window_t){.hwnd = 0x10010, .alive = 1, .visible = 1, .thread = thread_id,
        .w = 800, .h = 600, .x = 30, .y = 40, .wndproc = 0x0066FD40, .userdata = 0x99};
    window_count = 1; main_window = focus_window = windows[0].hwnd;
    packet_queue = queue_for(thread_id);
    quick_tap_tests(OWNER, MODE, ENTRIES);
    assert(cs_touch_query(11, 19, NULL) == 2 && s2_touch_cs_world_context() == S2_TOUCH_BUY);
    assert(point_request(-2) && !point_request(1));
    point_barrier();
    qmsg_t wheel = take_packet(0x20A);
    assert((int16_t)(wheel.wparam >> 16) == -240 && !(uint16_t)wheel.wparam);
    assert(wheel.lparam == (59u << 16 | 41u));
    no_packet();
    assert(point_request(1)); point_barrier(); assert(take_packet(0x20A).wparam == 120u << 16);
    no_packet();
    pending_count = 511;
    assert(!point_request(0));
    pending_count = 0;
    assert(point_request(0)); void_input_pump();
    qmsg_t marker_packet = take_packet(VOID_TOUCH_QUERY_MESSAGE);
    packet_queue->count = 1022; /* one regular slot, but a click needs two */
    int head = packet_queue->head;
    s2_touch_cs_point_barrier(marker_packet.lparam);
    assert(!cs_packet.serial && packet_queue->count == 1022 && packet_queue->head == head);
    packet_queue->count = 0;

    assert(point_request(0)); point_barrier();
    qmsg_t skip;
    assert(!queue_read(packet_queue, 0, 0x202, 0x202, 1, &skip));
    assert(!queue_read(packet_queue, 0, 0, 0, 0, &skip));
    assert(take_packet(0x201).lparam == (19u << 16 | 11u));
    assert(button_state(1) && !GetAsyncKeyState_impl());
    /* Release already has a slot. Invalidation and a full queue can't lose it. */
    s2_touch_cs_invalidate();
    packet_queue->count = 1023;
    assert(!void_cs_queue_point(55, 11, 19, 0));
    assert(take_packet(0x202).wparam == 0 && !button_state(1));
    packet_queue->count = 0;
    assert(cs_touch_query(11, 19, NULL) == 2);
    assert(point_request(0)); point_barrier(); s2_touch_cs_cancel_packet(); no_packet();
    assert(point_request(0)); point_barrier(); void_input_mouse_warp(4, 4); no_packet();
    void_input_pump(); take_packet(0x200);
    assert(point_request(1)); ns += 250000000; point_barrier(); no_packet();
    assert(point_request(1)); point_barrier(); host_context = S2_TOUCH_LOADING; no_packet(); host_context = 0;
    assert(point_request(0)); point_barrier(); MEM32(MANAGER + 0x38) = WINDOW; no_packet(); MEM32(MANAGER + 0x38) = 0;
    assert(point_request(0)); point_barrier(); MEM32(ROUTER + 0x1C) = 0; no_packet(); MEM32(ROUTER + 0x1C) = SCENE;
    assert(point_request(1)); point_barrier(); MEM32(OWNER + 0x40) = 4; no_packet(); MEM32(OWNER + 0x40) = 3;
    assert(point_request(1)); point_barrier(); MEM32(ENTRIES) = CAF + 4; s2_touch_cs_observe(); no_packet();
    assert(!s2_touch_cs_world_context()); MEM32(ENTRIES) = CAF;
    assert(cs_touch_query(11, 19, NULL) == 2);
    assert(point_request(1));
    memcpy(GPTR(VIEW + 0x40), GPTR(VIEW), 0x24); packet_view = VIEW + 0x40;
    point_barrier(); no_packet(); /* old view still live; current getter changed */
    assert(!s2_touch_cs_world_context() && cs_touch_query(11, 19, NULL) == 2);
    assert(point_request(0)); point_barrier(); change_root(); s2_touch_cs_observe(); no_packet();
    MEM32(MANAGER + 0x40) = ROOT; s2_touch_cs_observe();
    assert(cs_touch_query(11, 19, NULL) == 2);
    assert(point_request(0)); point_barrier();
    windows[0].hwnd = focus_window = main_window = 0x10020; s2_touch_cs_observe(); no_packet();
    assert(cs_touch_query(11, 19, NULL) == 2);
    assert(point_request(0)); point_barrier(); void_input_set_screen_size(800, 600); no_packet();
    assert(!point_request(0));

    /* Producer already released; each removed packet changes only this queue. */
    void_input_mouse_button(2, 1); void_input_mouse_move(20, 0); void_input_mouse_button(2, 0);
    void_input_pump();
    take_packet(0x207); assert(button_state(4) && !GetAsyncKeyState_impl());
    ++thread_id; assert(!button_state(4)); --thread_id;
    take_packet(0x200); assert(button_state(4));
    take_packet(0x208); assert(!button_state(4)); no_packet();

    /* The actual native SetCursorPos call site produces a move behind real
     * pending motion, not another DI event or backwards insertion. */
    capture_window = main_window;
    void_input_mouse_button(2, 1); void_input_mouse_move(6, 0);
    g_esp = STACK; MEM32(STACK) = 0xDEAD0000u; MEM32(STACK + 4) = 41; MEM32(STACK + 8) = 59;
    g_cur_func = 0x007073D5u;
    SetCursorPos_impl(); SetCursorPos_impl();
    void_input_pump();
    take_packet(0x207); take_packet(0x200);
    qmsg_t warp = take_packet(0x200);
    assert(warp.wparam == 0x10 && warp.lparam == (19u << 16 | 11u) && warp.x == 41 && warp.y == 59);
    no_packet();
    void_input_mouse_move(1, 0); void_input_mouse_button(2, 0);
    SetCursorPos_impl(); void_input_pump(); take_packet(0x200); take_packet(0x208); no_packet();
    /* A real-looking return word from an unrelated caller cannot authorize
     * feedback. The production lifted call above uses the sentinel instead. */
    void_input_mouse_button(2, 1); void_input_mouse_move(3, 0);
    g_cur_func = 0x00707449u; MEM32(STACK) = 0x00707442u;
    SetCursorPos_impl(); void_input_pump(); take_packet(0x207); take_packet(0x200); no_packet();
    void_input_mouse_button(2, 0); void_input_pump(); take_packet(0x208); no_packet();
    g_cur_func = 0x007073D5u; MEM32(STACK) = 0xDEAD0000u;
    castaway = 0;
    void_input_mouse_button(2, 1); void_input_mouse_move(3, 0); SetCursorPos_impl();
    void_input_pump(); take_packet(0x207); take_packet(0x200); no_packet();
    puts("CS original point packet fixture passed");
}
