/* Shared by the Legacy/Pet/Life queue probe and the Castaway packet probe. */
static void cancel_pressure(queue_t *q, int spare)
{
    int src = 512 - spare, dst = 1024 - spare;
    qmsg_t m;
    /* A detached batch must preserve both slots even against posted traffic. */
    q->count = dst - 3;
    void_input_mouse_button(0, 1); void_input_pump();
    queue_post(q->thread, main_window, 123, 0, 0, 0, 0, 1);
    assert(q->count == dst - 2 && q->release_slots == 2);
    for (int i = 0; i < 520; ++i) void_input_mouse_warp(12, 13);
    void_input_mouse_button(0, 0);
    assert(pending_count == src - 1 && pending[src-2].msg == 0x202);
    void_input_pump();
    assert(q->count == dst - 1 && !q->release_slots && q->items[(q->head+dst-2)%1024].msg == 0x202);
    q->count = 0;
    for (int hop = 0; hop < 2; ++hop) {
        /* Two free slots cannot admit a split left press. */
        int limit = hop ? dst : src;
        {
            const int free_slots = 2;
            q->count = hop ? limit - free_slots : 0;
            pending_count = hop ? 0 : limit - free_slots;
            void_input_mouse_button(0, 1);
            if (hop) void_input_pump();
            void_input_mouse_button(0, 0);
            if (hop) void_input_pump();
            assert((hop ? q->count : pending_count) == limit - free_slots);
            assert(!q->release_slots && !release_slots());
            pending_count = q->count = 0;
        }
        for (int cancel = 0; cancel <= 1; ++cancel) {
            for (int room = 3; room <= 5; ++room) {
                q->head = 2;
                q->count = hop ? dst - room : 0;
                for (int i = 0; !hop && i < src - room; ++i) void_input_mouse_warp(12, 13);
                void_input_mouse_button(0, 1);
                if (hop) void_input_pump();
                for (int i = 0; i < 6; ++i) void_input_mouse_warp(14, 15);
                if (hop) void_input_pump();
                if (cancel) void_input_key(VOID_KEY_CANCEL_TOOL, 1);
                if (hop) void_input_pump();
                void_input_mouse_button(0, 0);
                if (!cancel) void_input_mouse_warp(16, 17); /* freed marker slot */
                if (!hop) {
                    assert(pending_count == src);
                    assert(pending[src-2].msg == (cancel ? VOID_TOUCH_QUERY_MESSAGE : 0x202u));
                    assert(pending[src-1].msg == (cancel ? 0x202u : 0x200u));
                }
                void_input_pump();
                assert(q->count == limit && !q->release_slots && !release_slots());
                q->head = (q->head + limit - 2) % 1024;
                q->count = 2;
                if (cancel) {
                    assert(!queue_read(q, 0, 0x202, 0x202, 1, &m));
                    assert(queue_read(q, 0, 0, 0, 1, &m));
                    assert(m.msg == VOID_TOUCH_QUERY_MESSAGE && m.wparam == VOID_TOOL_CANCEL_COOKIE);
                }
                assert(queue_read(q, 0, 0, 0, 1, &m) && m.msg == 0x202);
                if (!cancel) assert(queue_read(q, 0, 0, 0, 1, &m) && m.msg == 0x200);
                assert(!q->count);
            }
        }
    }
}
