/* Castaway main menu: the resource's native arrow buttons, never screen
 * fractions. Called only on the owning guest thread at the touch fence. */
#include "host.h"
#include "input.h"
#include "sims2_settings.h"
#include "stories_widgets.h"
#include <stdatomic.h>

#ifdef VOID_HAS_CASTAWAY
enum { CS_MENU_ID = 0xCDA360CEu, CS_THUMB_BUTTON_VT = 0x011CB600u };
static void controls_feedback_tick(uint32_t manager, uint32_t root);
static struct {
    uint32_t manager, root, id;
    unsigned epoch, index;
    uint64_t physical, expires;
} speed_feedback;
static _Atomic uint64_t cs_scroll_token;
static uint64_t cs_scroll_serial;
static struct {
    uint32_t manager,root,modal,depth,target,owner,release,path[32][7];
    int x,y;
    unsigned epoch,kind;
    uint64_t size,expires;
} cs_inertia;
static int cs_inertia_current(void *unused)
{
    (void)unused;
    int w,h;void_input_screen_size(&w,&h);
    if(!atomic_load(&cs_scroll_token)||!cs_inertia.owner||void_monotonic_ns()>=cs_inertia.expires||
       cs_inertia.epoch!=s2_touch_layout_epoch()||cs_inertia.size!=((uint64_t)(uint32_t)h<<32|(uint32_t)w)||
       !void_vm_readable(cs_inertia.manager,0x180)||MEM32(cs_inertia.manager+0x40)!=cs_inertia.root||
       MEM32(cs_inertia.manager+0x30)||MEM32(cs_inertia.manager+0x38)!=cs_inertia.modal||
       MEM32(cs_inertia.manager+0x17C)!=cs_inertia.depth||(void_audio_pause_state()&1u))return 0;
    uint32_t window=cs_inertia.owner;
    for(unsigned n=0;n<32;++n){
        uint32_t *saved=cs_inertia.path[n];
        unsigned mask=window==cs_inertia.root?1u:0x200003u,required=window==cs_inertia.root?1u:3u;
        if(!window||!void_vm_readable(window,0xDC)||MEM32(window+4)!=cs_inertia.manager||
           (MEM32(window+0xD8)&mask)!=required||saved[0]!=window||saved[1]!=MEM32(window)||
           saved[2]!=MEM32(window+0x58)||memcmp(saved+3,GPTR(window+0x24),16))return 0;
        if(window==cs_inertia.root)return 1;
        window=MEM32(window+0x58);
    }
    return 0;
}
void s2_cs_scroll_tick(void)
{
    if(!cs_inertia.owner||cs_inertia_current(0))return;
    uint32_t owner=cs_inertia.owner,release=cs_inertia.release;
    memset(&cs_inertia,0,sizeof cs_inertia);atomic_store(&cs_scroll_token,0);
    s2_widgets_drop(owner,release);
}
uint64_t s2_cs_scroll_owner(void) { return atomic_load(&cs_scroll_token); }
void s2_cs_scroll_cancel(void) { atomic_store(&cs_scroll_token,0); }
void s2_cs_scroll_offer(uint32_t hit,uint32_t manager,uint32_t root,uint32_t modal,int x,int y)
{
    s2_cs_scroll_cancel();s2_cs_scroll_tick();
    if(!void_vm_readable(manager,0x180)||MEM32(manager+0x30))return;
    const s2_widget_binding *b=s2_widgets_binding();int kind=0;
    uint32_t target=s2_widgets_target(b,hit,manager,root,modal,x,y,&kind);
    if(kind<1||kind>3)return;
    uint32_t owner=0,release=0;
    if(!s2_widgets_hold(b,target,kind,&owner,&release))return;
    cs_inertia.manager=manager;cs_inertia.root=root;cs_inertia.modal=modal;cs_inertia.depth=MEM32(manager+0x17C);
    cs_inertia.target=target;cs_inertia.owner=owner;cs_inertia.release=release;cs_inertia.kind=(unsigned)kind;
    cs_inertia.x=x;cs_inertia.y=y;
    cs_inertia.epoch=s2_touch_layout_epoch();cs_inertia.expires=void_monotonic_ns()+UINT64_C(2000000000);
    int w,h;void_input_screen_size(&w,&h);cs_inertia.size=(uint64_t)(uint32_t)h<<32|(uint32_t)w;
    uint32_t window=owner;
    for(unsigned n=0;window&&n<32;++n){
        if(!void_vm_readable(window,0xDC))break;
        uint32_t *saved=cs_inertia.path[n];saved[0]=window;saved[1]=MEM32(window);saved[2]=MEM32(window+0x58);
        memcpy(saved+3,GPTR(window+0x24),16);if(window==root)break;window=saved[2];
    }
    if(!++cs_scroll_serial)++cs_scroll_serial;atomic_store(&cs_scroll_token,cs_scroll_serial);
    s2_cs_scroll_tick();
}
int s2_touch_wheel_send(int x,int y,int amount);
int s2_cs_menu_fling(uint32_t manager,uint32_t root,int amount,uint64_t nonce)
{
    if(!amount||amount<-8||amount>8||!nonce||nonce!=atomic_load(&cs_scroll_token)||manager!=cs_inertia.manager||root!=cs_inertia.root||!cs_inertia_current(0))return 0;
    const s2_widget_binding *b=s2_widgets_binding();
    int result=0;
    if(cs_inertia.kind==1){
        uint32_t xy[]={(uint32_t)cs_inertia.x,(uint32_t)cs_inertia.y};int kind=0;
        uint32_t hit=void_call_guest_this(0x006CB8D4u,root,2,xy);
        uint32_t target=s2_widgets_target(b,hit,manager,root,cs_inertia.modal,cs_inertia.x,cs_inertia.y,&kind);
        if(kind==1&&target==cs_inertia.target&&cs_inertia_current(0))
            result=s2_touch_wheel_send(cs_inertia.x,cs_inertia.y,amount)!=0;
    }else if(cs_inertia.kind==2)result=s2_widgets_editor(b,cs_inertia.target,amount,cs_inertia_current,0);
    else result=s2_widgets_catalog(b,cs_inertia.target,amount,cs_inertia_current,0);
    if(result&&cs_inertia_current(0))cs_inertia.expires=void_monotonic_ns()+UINT64_C(2000000000);
    else {s2_cs_scroll_cancel();s2_cs_scroll_tick();}
    return result;
}
/* UI-only provenance: original mode commit00533473 records entry into
 * Options from a validated lot mode. Mode commits and the window manager
 * can run on different guest threads; the machine lock serializes this
 * owner-keyed state, which must not be host-thread-local.
 * These bits never grant a native point/drag packet permission. */
struct cs_options_origin { uint32_t owner, scene; unsigned context; };
static struct cs_options_origin options_origin;
/* Last mode commit for this owner (VT 0x011ACC80). 0 means not a play mode.
 * Written on the guest thread that commits the mode; read on the touch fence. */
static unsigned cs_track_seq, cs_track_mode;
static uint32_t cs_track_owner;
unsigned s2_cs_tracked_mode(uint32_t owner)
{
    unsigned seq, mode;
    uint32_t who;
    do {
        seq = cs_track_seq;
        if (seq & 1u) continue;
        who = cs_track_owner;
        mode = cs_track_mode;
    } while (seq != cs_track_seq);
    return owner && who == owner ? mode : 0;
}
void s2_cs_controls_mode_changed(uint32_t owner, uint32_t previous, uint32_t next)
{
    options_origin=(struct cs_options_origin){0};
    static __thread unsigned trace;
    if (trace++<24) void_log("[cs-controls] mode commit owner=%08X previous=%u next=%u vt=%08X scene=%08X",owner,previous,next,owner && void_vm_readable(owner,0x74)?MEM32(owner):0,owner && void_vm_readable(owner,0x74)?MEM32(owner+0x6C):0);
    {
        int owner_ok = owner && void_vm_readable(owner, 0x74) && MEM32(owner)==0x011ACC80u &&
            void_vm_readable(0x014440ECu, 4) && MEM32(0x014440ECu)==owner;
        unsigned play = owner_ok && (next==2 || next==3 || next==4 || next==8 || next==9 || next==11) ? next : 0;
        cs_track_seq++;
        cs_track_owner = play ? owner : 0;
        cs_track_mode = play;
        cs_track_seq++;
    }
    if (next!=6 || !owner || !void_vm_readable(owner,0x74) || MEM32(owner)!=0x011ACC80u ||
        !void_vm_readable(0x014440ECu,4) || MEM32(0x014440ECu)!=owner) return;
    /* The rewards panel (11) belongs to Live: its Live button is lit, and Back from Options must not end in Buy. */
    unsigned context=previous==2 || previous==11 ? S2_TOUCH_LIVE : previous==3 ? S2_TOUCH_BUY :
        previous==4 ? S2_TOUCH_BUILD : 0;
    uint32_t scene=MEM32(owner+0x6C);
    if (context && scene>=0xE8) options_origin=(struct cs_options_origin){owner,scene,context};
}

void s2_touch_swipe_publish(uint32_t id, unsigned family, unsigned position, unsigned count, unsigned epoch) __attribute__((weak));

static int menu_window(uint32_t window, uint32_t manager)
{
    if (!window || !void_vm_readable(window, 0xDC) || MEM32(window + 4) != manager) return 0;
    /* The original clock is visible but deliberately disabled. It may own
     * a swipe; actual target buttons still require enabled native windows. */
    int clock = MEM32(window + 0x10) == 0x37D82A93u;
    unsigned mask = clock ? 0x200001u : 0x200003u, required = clock ? 1u : 3u;
    if ((MEM32(window + 0xD8) & mask) != required) return 0;
    uint32_t vt = MEM32(window);
    return vt >= 0x01195000u && vt <= 0x0137A000u - 0x30 &&
        void_vm_readable(vt + 0x2C, 4) && MEM32(vt + 0x2C) == 0x005B335Cu;
}

static uint32_t menu_ancestor(uint32_t hit, uint32_t manager, uint32_t root)
{
    int thumbs = 0;
    uint32_t menu = 0;
    for (unsigned depth = 0; hit != root && depth < 32; ++depth) {
        if (!menu_window(hit, manager)) return 0;
        /* Live 60EB48 thumbnail notifications come from menu-button A2
         * below a dynamically attached concrete window (id 0..63), not
         * from the resource's unused 1006 placeholder. */
        if (MEM32(hit) == CS_THUMB_BUTTON_VT && MEM32(hit + 0x10) == 0xA2u) {
            uint32_t parent = MEM32(hit + 0x58);
            if (!menu_window(parent, manager) || MEM32(parent) != 0x011CC088u ||
                MEM32(parent + 0x10) >= 64) return 0;
            thumbs = 1;
        }
        if (MEM32(hit + 0x10) == CS_MENU_ID && thumbs) menu = hit;
        hit = MEM32(hit + 0x58);
        if (hit == root) return menu;
    }
    return 0;
}

/* Options can disable the scene before Java observes the transition.
 * Recover only its validated lot mode for settings visibility; this grants
 * no native input permission and never substitutes for cs_packet_same. */
static unsigned options_lot_context(uint32_t manager, uint32_t root)
{
    if (!void_vm_readable(0x014440ECu, 4)) return 0;
    uint32_t owner=MEM32(0x014440ECu);
    if (!owner || !void_vm_readable(owner, 0x74) || MEM32(owner)!=0x011ACC80u) return 0;
    uint32_t mode=MEM32(owner+0x3C),object=MEM32(owner+0x58),iface=MEM32(owner+0x6C),vt;
    unsigned context;
    switch(mode){
    case 2:vt=0x011ACBD8u;context=S2_TOUCH_LIVE;break;
    case 6:
        if (options_origin.owner!=owner || options_origin.scene!=iface || !options_origin.context) return 0;
        vt=0x011ACBE4u;context=options_origin.context;break;
    case 3:case 11:vt=mode==3 ? 0x011ACBF4u : 0x011ACBF8u;context=S2_TOUCH_BUY;break;
    case 4:vt=0x011ACBE0u;context=S2_TOUCH_BUILD;break;
    default:return 0;
    }
    if (MEM32(owner+0x40)!=mode || !object || !void_vm_readable(object,4) || MEM32(object)!=vt || iface<0xE8) return 0;
    uint32_t scene=iface-0xE8;
    if (!void_vm_readable(scene,0xDC) || MEM32(scene)!=0x011B6290u || MEM32(scene+4)!=manager ||
        (MEM32(scene+0xD8)&0x200001u)!=1) return 0;
    uint32_t window=MEM32(scene+0x58);
    for (unsigned depth=0;window!=root && depth<32;++depth){
        if(!menu_window(window,manager)) return 0;
        window=MEM32(window+0x58);
    }
    if (window!=root) return 0;
    return context;
}

/* Original BEEFF500 Options resource root; hidden cached panels do not qualify. */
unsigned s2_cs_controls_context(uint32_t manager, uint32_t root)
{
    controls_feedback_tick(manager, root);
    uint32_t id = 0x37D986AAu;
    uint32_t window = void_call_guest_this(0x006CB7EFu, root, 1, &id);
    if (!window || !menu_window(window, manager) || MEM32(window + 0x10) != id) return 0;
    for (unsigned depth = 0; window != root && depth < 32; ++depth) {
        if (!menu_window(window, manager)) return 0;
        window = MEM32(window + 0x58);
    }
    return window == root ? S2_TOUCH_OPTIONS | options_lot_context(manager, root) : 0;
}

static const uint32_t speed_ids[] = {0x27D7258Fu, 0x57E01CC1u, 0x37E01CC3u, 0x47E01CC5u};
int s2_touch_time_index(void) __attribute__((weak));
int s2_touch_wheel_send(int x, int y, int amount);
void s2_touch_cs_shift_clear(void);

/* Story intro text is the editor 011CDBD8 (live Mammamia hit id CD0A8EF7).
 * Byte +138 bit 8 is the vscrollbar property 0x402. The object at +1FC is
 * the scrollbar interface 011D18C8, not a window: the window is interface-134
 * (vtable 011D1950) and the position object is window+E8 (vtable 011D1918).
 * GetPos is 007058DA, SetPos is 00705900. SetPos notifies the editor
 * (message 887113A3); the editor stores the position at +190 and repaints.
 * 011CE1A8 is the wrapped paragraph some panels install at +108.
 * Base story fields use GZWinTextEdit +160 bit 8 and a wheel. This editor
 * does not handle WM_MOUSEWHEEL. CS calls SetPos when the bar interface is
 * present, and otherwise writes the line index at +190 (006E8206) and
 * calls vt+1A4. */
static int cs_scroll_inside(uint32_t hit, uint32_t root, uint32_t modal)
{
    uint32_t walk = hit;
    int inside = !modal;
    for (unsigned d = 0; walk != root && d < 32; ++d) {
        if (walk == modal) inside = 1;
        if (!void_vm_readable(walk, 0x5C)) return 0;
        walk = MEM32(walk + 0x58);
    }
    return walk == root && inside;
}

/* Visible cGZWin, including winflag_ignoremouse children the mouse pick skips. */
static int cs_ui_window(uint32_t window, uint32_t manager)
{
    if (!window || !void_vm_readable(window, 0xDC) || MEM32(window + 4) != manager) return 0;
    if ((MEM32(window + 0xD8) & 1u) == 0) return 0;
    uint32_t vt = MEM32(window);
    return vt >= 0x01195000u && vt <= 0x0137A000u - 0x30 &&
        void_vm_readable(vt + 0x2C, 4) && MEM32(vt + 0x2C) == 0x005B335Cu;
}

/* Interface 011D18C8: window = interface-134 (vtable 011D1950),
 * position object = window+E8 (vtable 011D1918). GetPos 007058DA, SetPos 00705900.
 * The created bar lives at editor+1FC. A dialog-linked bar uses the same
 * interface at editor+2B8 (sub_6E7FEE). */
static uint32_t cs_bar_from(uint32_t iface, uint32_t *window_out)
{
    if (window_out) *window_out = 0;
    if (iface < 0x134u || !void_vm_readable(iface, 0x10) || MEM32(iface) != 0x011D18C8u) return 0;
    uint32_t window = iface - 0x134u;
    uint32_t inner = window + 0xE8u;
    if (!void_vm_readable(window, 0x160) || MEM32(window) != 0x011D1950u) return 0;
    if (!void_vm_readable(inner, 0x14) || MEM32(inner) != 0x011D1918u) return 0;
    if (window_out) *window_out = window;
    return inner;
}

static uint32_t cs_bar_inner(uint32_t editor, uint32_t *window_out)
{
    if (window_out) *window_out = 0;
    if (!editor || !void_vm_readable(editor, 0x200)) return 0;
    uint32_t inner = cs_bar_from(MEM32(editor + 0x1FC), window_out);
    if (inner) return inner;
    if (!void_vm_readable(editor, 0x2BC)) return 0;
    return cs_bar_from(MEM32(editor + 0x2B8), window_out);
}

static int cs_rect_has(uint32_t window, int x, int y, int slop)
{
    if (!window || !void_vm_readable(window, 0x34)) return 0;
    int l = (int32_t)MEM32(window + 0x24) - slop, t = (int32_t)MEM32(window + 0x28) - slop;
    int r = (int32_t)MEM32(window + 0x2C) + slop, b = (int32_t)MEM32(window + 0x30) + slop;
    return r > l && b > t && x >= l && x < r && y >= t && y < b;
}

/* Narrow tall child on the editor's right edge: the vertical scrollbar. */
static uint32_t cs_editor_vbar(uint32_t editor, uint32_t manager)
{
    uint32_t resolved = 0;
    if (cs_bar_inner(editor, &resolved)) return resolved;
    if (!menu_window(editor, manager) || !void_vm_readable(editor, 0x260)) return 0;
    int el = (int32_t)MEM32(editor + 0x24), et = (int32_t)MEM32(editor + 0x28);
    int er = (int32_t)MEM32(editor + 0x2C), eb = (int32_t)MEM32(editor + 0x30);
    int ew = er - el, eh = eb - et;
    if (ew < 8 || eh < 8) return 0;
    uint32_t list = MEM32(editor + 0x54);
    if (!list || !void_vm_readable(list, 12)) return 0;
    uint32_t head = MEM32(list);
    uint32_t node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
    uint32_t best = 0;
    int best_w = ew;
    for (unsigned n = 0; node && node != head && n < 64 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        node = MEM32(node);
        if ((!menu_window(child, manager) && !cs_ui_window(child, manager)) || MEM32(child + 0x58) != editor) continue;
        int l = (int32_t)MEM32(child + 0x24), t = (int32_t)MEM32(child + 0x28);
        int r = (int32_t)MEM32(child + 0x2C), b = (int32_t)MEM32(child + 0x30);
        int w = r - l, h = b - t;
        if (w < 4 || h < eh / 2 || w > ew / 3 || l < el + ew / 2) continue;
        if (w < best_w) { best = child; best_w = w; }
    }
    return best;
}

int s2_cs_bar_hit(uint32_t hit, uint32_t manager, uint32_t root, uint32_t modal)
{ return s2_widgets_bar(s2_widgets_binding(), hit, manager, root, modal); }
int s2_cs_scroll_hit(uint32_t hit, uint32_t manager, uint32_t root, uint32_t modal)
{
    if (!hit || hit == root || !manager || !root) return 0;
    for (unsigned depth = 0; hit != root && depth < 32; ++depth) {
        if (!void_vm_readable(hit, 0x140) || MEM32(hit + 4) != manager) return 0;
        if ((MEM32(hit + 0xD8) & 0x200003u) != 3) return 0;
        uint32_t vt = MEM32(hit);
        if (vt < 0x01195000u || vt > 0x0137A000u - 0x30 || !void_vm_readable(vt + 0x2C, 4) ||
            MEM32(vt + 0x2C) != 0x005B335Cu) return 0;
        int paragraph = vt == 0x011CE1A8u && MEM32(hit + 0x108);
        int editor = vt == 0x011CDBD8u && ((MEM8(hit + 0x138) & 8) || cs_editor_vbar(hit, manager));
        if (paragraph || editor) return cs_scroll_inside(hit, root, modal) ? (editor ? 2 : 1) : 0;
        hit = MEM32(hit + 0x58);
    }
    return 0;
}

/* Paint (006E8611) reads the first visible line at +190 and the visible
 * count at +18C. Line starts are the dword vector at +118/+11C. The notify
 * handler (006E8206) is the only writer of +190: it stores the bar position
 * and calls vt+1A4. With no bar, do that store directly. */
static int cs_editor_scroll(uint32_t editor, uint32_t manager, int amount)
{
    (void)manager;
    return s2_widgets_editor(s2_widgets_binding(),editor,amount,NULL,NULL);
}

static uint32_t cs_editor_under(uint32_t window, uint32_t manager, uint32_t root, uint32_t modal,
    int x, int y, int depth, int *nodes)
{
    if (!window || window == root || depth > 10 || !nodes || *nodes > 96) return 0;
    if (!cs_ui_window(window, manager)) return 0;
    ++*nodes;
    if (MEM32(window) == 0x011CDBD8u && s2_cs_scroll_hit(window, manager, root, modal) == 2) {
        uint32_t bar = 0;
        cs_bar_inner(window, &bar);
        if (cs_rect_has(window, x, y, 0) || (bar && cs_rect_has(bar, x, y, 8))) return window;
        int t = (int32_t)MEM32(window + 0x28), r = (int32_t)MEM32(window + 0x2C), b = (int32_t)MEM32(window + 0x30);
        int gutter = 72;
        if (bar && void_vm_readable(bar, 0x34)) {
            int bw = (int32_t)MEM32(bar + 0x2C) - (int32_t)MEM32(bar + 0x24);
            if (bw > gutter) gutter = bw;
        }
        if (y >= t && y < b && x >= r && x < r + gutter) return window;
    }
    uint32_t list = MEM32(window + 0x54);
    if (!list || !void_vm_readable(list, 12)) return 0;
    uint32_t head = MEM32(list);
    uint32_t node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 48 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        node = MEM32(node);
        if (child == window) continue;
        uint32_t found = cs_editor_under(child, manager, root, modal, x, y, depth + 1, nodes);
        if (found) return found;
    }
    return 0;
}

/* Mouse pick skips the scrollbar (ignoremouse, or the track sits in the parent).
 * A point on that track still scrolls the editor under the hit window. */
int s2_cs_scroll_near(uint32_t hit, uint32_t manager, uint32_t root, uint32_t modal,
    int x, int y, uint32_t *editor_out)
{
    if (editor_out) *editor_out = 0;
    if (!hit || !manager || !root) return 0;
    int nodes = 0;
    for (unsigned depth = 0; hit && hit != root && depth < 8; ++depth) {
        uint32_t found = cs_editor_under(hit, manager, root, modal, x, y, 0, &nodes);
        if (found) {
            if (editor_out) *editor_out = found;
            return 2;
        }
        if (!void_vm_readable(hit, 0x5C)) break;
        uint32_t parent = MEM32(hit + 0x58);
        if (parent == hit) break;
        hit = parent;
    }
    return 0;
}

static void cs_sim_speed(unsigned *speed, unsigned *paused)
{
    *speed = 0;
    *paused = 0;
    uint32_t simulator = void_call_guest(0x00772D46u, 0, NULL, 0);
    if (!simulator || !void_vm_readable(simulator, 4)) return;
    uint32_t table = MEM32(simulator);
    if (!void_vm_readable(table, 0x6C)) return;
    uint32_t speed_fn = MEM32(table + 0x54), pause_fn = MEM32(table + 0x68);
    if (speed_fn < 0x00401000u || speed_fn >= 0x01195000u ||
        pause_fn < 0x00401000u || pause_fn >= 0x01195000u ||
        !void_dispatch_find(speed_fn) || !void_dispatch_find(pause_fn)) return;
    *speed = void_call_guest_this(speed_fn, simulator, 0, NULL);
    *paused = void_call_guest_this(pause_fn, simulator, 0, NULL) & 255u;
}

static void speed_reject(uint32_t manager, int index, int button_down)
{
    if (index < 0) {
        unsigned speed = 0, paused = 0;
        cs_sim_speed(&speed, &paused);
        uint32_t capture = manager && void_vm_readable(manager, 0x34) ? MEM32(manager + 0x30) : 0;
        void_log("[cs-speed] index=%d speed=%u paused=%u capture=%08X idle=%llu",
            index, speed, paused, capture, (unsigned long long)void_input_cs_idle_generation());
    }
    speed_feedback.expires = 0;
    if (button_down) void_input_mouse_button(0, 0);
    s2_touch_cs_shift_clear();
}

/* A queued native click is not an acknowledgement. Publish the shared
 * speed badge only after the original simulator reports the requested speed. */
static void controls_feedback_tick(uint32_t manager, uint32_t root)
{
    if (!speed_feedback.expires) return;
    if (!s2_touch_swipe_publish || !s2_touch_time_index || manager != speed_feedback.manager || root != speed_feedback.root ||
        speed_feedback.epoch != s2_touch_layout_epoch() || void_monotonic_ns() >= speed_feedback.expires ||
        void_input_cs_idle_generation() != speed_feedback.physical || !void_vm_readable(manager,0x180) ||
        MEM32(manager+0x40)!=root || MEM32(manager+0x30) || MEM32(manager+0x17C)) {
        speed_feedback.expires=0;return;
    }
    if (s2_touch_time_index() != (int)speed_feedback.index) return;
    uint32_t id=speed_feedback.id;unsigned position=speed_feedback.index+1,epoch=speed_feedback.epoch;
    speed_feedback.expires=0;
    s2_touch_swipe_publish(id,0,position,4,epoch);
}

/* Resource 49060004 uses GZWinScrollbar2 (011D1610, interface 011D15A8
 * at +E8), rather than the older editor bar. Its value/min/max/visible range
 * are +4/+8/+C/+10. 00702DC9(value, notify) clamps to max-visible and sends
 * 4B42DCC7 to the original catalog. Never write a product index or price. */
static uint32_t cs_catalog_bar_under(uint32_t window, uint32_t manager, unsigned depth, unsigned *nodes)
{
    if (depth > 8 || ++*nodes > 192 || !cs_ui_window(window, manager)) return 0;
    if (void_vm_readable(window, 0xFC) &&
        ((MEM32(window) == 0x011D1610u && MEM32(window + 0xE8) == 0x011D15A8u) ||
         (MEM32(window) == 0x011D1950u && MEM32(window + 0xE8) == 0x011D1918u)))
        return window + 0xE8;
    uint32_t list = MEM32(window + 0x54);
    uint32_t head = list && void_vm_readable(list, 12) ? MEM32(list) : 0;
    uint32_t node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 96 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        node = MEM32(node);
        if (child == window) continue;
        uint32_t found = cs_catalog_bar_under(child, manager, depth + 1, nodes);
        if (found) return found;
    }
    return 0;
}

/* Expanded bins insert twenty thumbnail subtrees before the resource
 * plates. Searching every icon first exhausts the generic 192-node budget.
 * Find the visible 1000/2000 plate directly, then search only that plate. */
static uint32_t cs_town_catalog_bar(uint32_t window, uint32_t manager)
{
    if (!cs_ui_window(window, manager)) return 0;
    uint32_t id = MEM32(window + 0x10);
    if (MEM32(window) == 0x011AAD78u && (id == 0x1000u || id == 0x2000u)) {
        unsigned nodes = 0;
        return cs_catalog_bar_under(window, manager, 0, &nodes);
    }
    uint32_t list = MEM32(window + 0x54);
    uint32_t head = list && void_vm_readable(list, 4) ? MEM32(list) : 0;
    uint32_t node = head && void_vm_readable(head, 12) ? MEM32(head) : 0;
    for (unsigned n = 0; node && node != head && n < 4096 && void_vm_readable(node, 12); ++n) {
        uint32_t child = MEM32(node + 8);
        node = MEM32(node);
        if (!cs_ui_window(child, manager) || MEM32(child + 0x58) != window || MEM32(child) != 0x011AAD78u) continue;
        uint32_t child_id = MEM32(child + 0x10);
        if (child_id != 0x1000u && child_id != 0x2000u) continue;
        unsigned nodes = 0;
        uint32_t bar = cs_catalog_bar_under(child, manager, 0, &nodes);
        if (bar) return bar;
    }
    return 0;
}

uint32_t s2_cs_catalog_scroll_hit(uint32_t hit, uint32_t manager, uint32_t root)
{
    if (!hit || !void_vm_readable(hit, 0xDC) || !void_vm_readable(0x014440ECu, 4)) return 0;
    uint32_t owner = MEM32(0x014440ECu);
    unsigned mode = s2_cs_tracked_mode(owner);
    if ((mode != 3 && mode != 4 && mode != 11 && mode != 8 && mode != 9) || !void_vm_readable(owner, 0x74) ||
        MEM32(owner) != 0x011ACC80u || MEM32(owner + 0x3C) != mode || MEM32(owner + 0x40) != mode ||
        !cs_scroll_inside(hit, root, 0)) return 0;
    /* Neighborhood resources 49001003 (buildings) and 49001004 (families)
     * use compact/expanded flat panels 1000/2000 and horizontal Scrollbar2
     * 1008/2008. Base drives these bins through the catalog SetStart method;
     * CS's bar notification drives its original catalog through the same
     * shared TouchLayer drag-scroll gesture. Do not select category buttons. */
    if (mode == 8 || mode == 9) {
        int thumbnail = MEM32(hit) == 0x011CB600u && MEM32(hit + 0x10) == 3u;
        for (unsigned depth = 0; hit && hit != root && depth < 16; ++depth) {
            if (!cs_ui_window(hit, manager)) return 0;
            uint32_t id = MEM32(hit + 0x10);
            uint32_t vt = MEM32(hit);
            /* Dynamic thumbnail windows are siblings of the resource's
             * 1000/2000 plate, under Families B, Lots C300 or Decorations
             * 2D51756D. They do not inherit the scrollbar's parent link. */
            int plate = vt == 0x011AAD78u && (id == 0x1000u || id == 0x2000u);
            int bin = vt == 0x011AB030u && (id == 0xBu || id == 0xC300u || id == 0x2D51756Du);
            if (plate || bin || thumbnail) {
                uint32_t bar = cs_town_catalog_bar(hit, manager);
                uint32_t bar_id = bar ? MEM32(bar - 0xE8u + 0x10) : 0;
                if (bar && (bar_id == 0x1008u || bar_id == 0x2008u) &&
                    MEM32(bar) == 0x011D15A8u) return bar;
            }
            hit = MEM32(hit + 0x58);
        }
        return 0;
    }
    uint32_t vt = MEM32(hit), id = MEM32(hit + 0x10);
    if (!((vt == 0x011CB600u && id == 3) || vt == 0x011D1610u || vt == 0x011D1950u || id == 0x1002u)) return 0;
    for (unsigned depth = 0; hit && hit != root && depth < 10; ++depth) {
        if (!cs_ui_window(hit, manager)) return 0;
        int height = (int32_t)MEM32(hit + 0x30) - (int32_t)MEM32(hit + 0x28);
        int root_height = (int32_t)MEM32(root + 0x30) - (int32_t)MEM32(root + 0x28);
        /* 898F42CD also owns the expanded 240-high catalog on a 460-high
         * story root. Keep its original scrollbar reachable when expanded. */
        if (MEM32(hit + 0x10) == 0x898F42CDu || (height > 0 && height <= root_height / 2)) {
            unsigned nodes = 0;
            uint32_t bar = cs_catalog_bar_under(hit, manager, 0, &nodes);
            if (bar) return bar;
        }
        hit = MEM32(hit + 0x58);
    }
    return 0;
}

static int cs_catalog_scroll(uint32_t inner, int amount)
{
    return s2_widgets_catalog(s2_widgets_binding(),inner,amount,NULL,NULL);
}

/* The original clock and speed buttons belong to HUD 77D986A1. */
static uint32_t speed_ancestor(uint32_t hit, uint32_t manager, uint32_t root)
{
    int speed = 0;
    uint32_t hud = 0;
    for (unsigned depth = 0; hit != root && depth < 32; ++depth) {
        if (!menu_window(hit, manager)) return 0;
        uint32_t id = MEM32(hit + 0x10);
        for (unsigned i = 0; i < 4; ++i) if (id == speed_ids[i]) speed = 1;
        if (id == 0x37D82A93u) speed = 1;
        if (id == 0x77D986A1u && speed) hud = hit;
        hit = MEM32(hit + 0x58);
        if (hit == root) return hud;
    }
    return 0;
}

int s2_cs_menu_kind(uint32_t hit, uint32_t manager, uint32_t root)
{
    if (menu_ancestor(hit, manager, root)) return 256;
    if (speed_ancestor(hit, manager, root)) return 256 | 1024;
    int more = 0;
    for (unsigned depth = 0; hit != root && depth < 32; ++depth) {
        if (!menu_window(hit, manager)) return 0;
        uint32_t id = MEM32(hit + 0x10);
        if ((MEM32(hit) == 0x011CA9E8u || MEM32(hit) == 0x011CB600u) &&
            (id == 0x2BF08BECu || id == 0xCCB70002u || id == 0x67D97B2Fu)) more = 128;
        hit = MEM32(hit + 0x58);
        if (hit == root) return more;
    }
    return 0;
}

int s2_cs_menu_scroll(uint32_t manager, uint32_t root, int x, int y, int amount)
{
    if (!amount || amount < -8 || amount > 8 || !manager || !root || !void_vm_readable(manager, 0x180) ||
        MEM32(manager + 0x40) != root) return 0;
    /* RunModal (the intro story) leaves a non-zero depth. Scroll still runs.
     * Menu and speed swipes stay blocked while that depth is set. */
    int modal_depth = MEM32(manager + 0x17C) != 0;
    uint32_t modal = MEM32(manager + 0x38);
    double factor = s2_ui_factor();
    if (factor < 1.0) factor = 1.0;
    uint32_t point[] = {(uint32_t)(int)(x / factor), (uint32_t)(int)(y / factor)};
    uint32_t hit = void_call_guest_this(0x006CB8D4u, root, 2, point);
    int scroll = hit ? s2_cs_scroll_hit(hit, manager, root, modal) : 0;
    uint32_t editor = scroll == 2 && hit && void_vm_readable(hit, 4) && MEM32(hit) == 0x011CDBD8u ? hit : 0;
    uint32_t catalog = !modal_depth ? s2_cs_catalog_scroll_hit(hit, manager, root) : 0;
    if (catalog && !MEM32(manager + 0x30)) return cs_catalog_scroll(catalog, amount);
    if (!scroll) {
        uint32_t found = 0;
        if (s2_cs_scroll_near(hit, manager, root, modal, (int)point[0], (int)point[1], &found)) {
            scroll = 2;
            editor = found;
        }
    }
    if (scroll) {
        if (MEM32(manager + 0x30)) {
            void_log("[cs-scroll] probe x=%d y=%d hit=%08X reason=capture", (int)point[0], (int)point[1], hit);
            return 0;
        }
        if (scroll == 2 && editor)
            return cs_editor_scroll(editor, manager, amount);
        int lx = (int)point[0], ly = (int)point[1];
        int wheel = s2_touch_wheel_send(lx, ly, amount);
        void_log("[cs-scroll] wheel=%d at %d,%d hit=%08X vt=%08X", wheel, lx, ly, hit,
            void_vm_readable(hit, 4) ? MEM32(hit) : 0);
        return 1;
    }
    if (modal_depth || MEM32(manager + 0x30) || !void_cs_input_window()) return 0;
    uint32_t menu = menu_ancestor(hit, manager, root);
    int speed = 0;
    if (!menu) { menu = speed_ancestor(hit, manager, root); speed = 1; }
    if (!menu) return 0;
    uint32_t id;
    int next=-1;
    if (speed) {
        int current = s2_touch_time_index ? s2_touch_time_index() : -1;
        if (current < 0 || current > 3) { speed_reject(manager, current, 0); return 0; }
        next = current + amount;
        if (next < 0) next = 0;
        if (next > 3) next = 3;
        if (next == current) return 1;
        id = speed_ids[next];
    } else id = amount > 0 ? 0x1004u : 0x1005u; /* right swipe = previous */
    uint32_t arrow = void_call_guest_this(0x006CB7EFu, menu, 1, &id);
    if (!menu_window(arrow, manager) || MEM32(arrow + 0x10) != id ||
        (speed ? speed_ancestor(hit, manager, root) : menu_ancestor(hit, manager, root)) != menu ||
        MEM32(manager + 0x40) != root ||
        MEM32(manager + 0x30) || MEM32(manager + 0x17C) || !void_cs_input_window()) {
        if (speed) speed_reject(manager, next, 0);
        return 0;
    }
    /* +24 is already global: 006C886B (mouse hit, vt+134) subtracts
     * it directly from the unchanged desktop point at each tree depth. */
    int ax = (int32_t)MEM32(arrow + 0x24) +
        ((int32_t)MEM32(arrow + 0x2C) - (int32_t)MEM32(arrow + 0x24)) / 2;
    int ay = (int32_t)MEM32(arrow + 0x28) +
        ((int32_t)MEM32(arrow + 0x30) - (int32_t)MEM32(arrow + 0x28)) / 2;
    uint32_t window = arrow;
    for (unsigned depth = 0; depth < 32; ++depth) {
        if (!menu_window(window, manager)) { if (speed) speed_reject(manager, next, 0); return 0; }
        if (window == root) break;
        window = MEM32(window + 0x58);
    }
    if (window != root) { if (speed) speed_reject(manager, next, 0); return 0; }
    int w, h;
    void_input_screen_size(&w, &h);
    ax = (int)(ax * factor); ay = (int)(ay * factor);
    if (ax < 0 || ay < 0 || ax >= w || ay >= h) { if (speed) speed_reject(manager, next, 0); return 0; }
    if (MEM32(manager + 0x30)) { if (speed) speed_reject(manager, next, 0); return 0; }
    void_input_mouse_warp(ax, ay);
    void_input_mouse_button(0, 1);
    void_input_mouse_button(0, 0);
    if (speed) {
        speed_feedback.manager=manager;speed_feedback.root=root;speed_feedback.id=id;
        speed_feedback.index=(unsigned)next;speed_feedback.epoch=s2_touch_layout_epoch();
        speed_feedback.physical=void_input_cs_idle_generation();speed_feedback.expires=void_monotonic_ns()+UINT64_C(1000000000);
        void_log("[cs-controls] speed swipe amount=%d button=%08X at %d,%d", amount, id, ax, ay);
    }
    else void_log("[cs-menu] swipe %s arrow=%08X at %d,%d", amount < 0 ? "next" : "previous", arrow, ax, ay);
    return 1;
}

/* 614D63-614D92 originally arms +218 only for a second selected-island
 * click within 250 ms. Prime that same stopwatch for a single selected
 * thumbnail click, then let all original type checks and idle cleanup run. */
void sub_00614B31_lifted(void);
void sub_00614B31(void)
{
    uint32_t owner = g_ecx;
    uint32_t event = void_vm_readable(g_esp, 12) ? MEM32(g_esp + 8) : 0;
    if (void_vm_readable(owner, 0x27C) && MEM32(owner) == 0x011C0610u &&
        event && void_vm_readable(event, 12) && MEM32(event + 4) == 0x2CABCDD1u &&
        !MEM8(owner + 0x260) && !MEM8(owner + 0x278) &&
        MEM32(event + 8) == MEM32(owner + 0x20C)) {
        uint32_t begin = MEM32(owner + 0x194), end = MEM32(owner + 0x198);
        uint32_t menu = MEM32(owner + 0x1AC), selected = MEM32(event + 8);
        if (end >= begin && selected < (end - begin) / 4 &&
            void_vm_readable(menu, 0xDC) && MEM32(menu + 0x10) == CS_MENU_ID &&
            menu_window(menu, MEM32(menu + 4)) && void_dispatch_find(0x00E42745u)) {
            void_regs saved;
            void_regs_save(&saved);
            void_call_guest_this(0x00E42745u, owner + 0x1C8, 0, NULL);
            void_regs_load(&saved);
            void_log("[cs-menu] single tap island=%u", selected);
        }
    }
    sub_00614B31_lifted();
}

#endif
