/* Guest C++ exceptions: pcrecomp runtime/native32/eh32.c (MIT, revision
 * 904ac3129d0c9d05efbeec19a1dce6abbe7f5d26) ported to the guest window, plus
 * the project's RaiseException route for throws from the static MSVC CRT
 * (native/void_runtime.c void_raise_exception).
 *
 * The guest's fs:[0] chain describes its own frames; a C++ frame's handler is
 * `mov eax, FuncInfo; jmp __CxxFrameHandler`. A throw is matched against the
 * try blocks covering each frame's state, the frames above are unwound by
 * running their destructor funclets, the catch funclet runs as guest code,
 * and execution resumes in the lifted owner of the catching frame through its
 * RECOMP_EH_ENTER landing pad (_longjmp). Only C++ frames are considered,
 * exactly as on Windows. */
#include "host.h"
#include "guest_jmp.h"
#ifdef __ANDROID__
#include <sys/system_properties.h>
#endif

#define EH_MAGIC_VC6 0x19930520u
#define EH_MAGIC_VC7 0x19930521u
#define EH_MAGIC_VC8 0x19930522u
#define CXX_EXCEPTION 0xE06D7363u

VOID_HIDDEN recomp_ehframe_t *g_eh_frames;
VOID_HIDDEN uint32_t g_eh_obj, g_eh_info;

void recomp_eh_push(recomp_ehframe_t *f) { f->prev = g_eh_frames; g_eh_frames = f; }

void recomp_eh_pop(recomp_ehframe_t *f)
{
    /* A longjmp past this frame already dropped it. */
    for (recomp_ehframe_t *p = g_eh_frames; p; p = p->prev)
        if (p == f) { g_eh_frames = f->prev; return; }
}

void void_eh_reset_thread(void)
{
    g_eh_frames = NULL;
    g_eh_obj = g_eh_info = 0;
    void_guest_jmp_reset();
    void_castaway_reset_thread();
}

/* The FuncInfo a C++ frame's handler stub names, or 0 if it is not one.
 * VC6-era stubs are `mov eax, FuncInfo; jmp __CxxFrameHandler`; with /GS
 * (VS2005+, this game) the stub checks the frame's cookie first and the
 * `mov eax, FuncInfo; jmp` pair follows within a few dozen bytes
 * (tools/liftlib.py funcinfo, the lifter's side of the same rule). */
static uint32_t funcinfo(uint32_t handler)
{
    if (handler < 0x10000u || !void_vm_readable(handler, 0x40)) return 0;
    for (uint32_t at = 0; at < 0x40 - 10; ++at) {
        if (MEM8(handler + at) != 0xB8) continue;
        uint8_t op = MEM8(handler + at + 5), op2 = MEM8(handler + at + 6);
        if (op != 0xE9 && !(op == 0xFF && op2 == 0x25)) continue;
        uint32_t fi = MEM32(handler + at + 1);
        if (fi >= 0x10000u && void_vm_readable(fi, 20)) {
            uint32_t magic = MEM32(fi);
            if (magic == EH_MAGIC_VC6 || magic == EH_MAGIC_VC7 || magic == EH_MAGIC_VC8) return fi;
        }
        if (at == 0) return 0;
    }
    return 0;
}

/* Run guest code at va as MSVC's _CallSettingFrame does: ebp = the frame's,
 * on the current guest stack. Returns eax and keeps the caller's stack and
 * nonvolatile registers; ecx and edx may be clobbered by the funclet. */
static uint32_t call_funclet(uint32_t va, uint32_t frame_ebp)
{
    void_fn fn = void_resolve(va);
    if (!fn) {
        void_log("[eh] funclet %08X is not lifted", va);
        void_lift_trap(va, "C++ EH funclet is not lifted");
    }
    uint32_t esp = g_esp, ebp = g_ebp, ebx = g_ebx, esi = g_esi, edi = g_edi, cur = g_cur_func;
    g_ebp = frame_ebp;
    g_esp -= 4;
    MEM32(g_esp) = RECOMP_RETADDR;    /* synthetic return to the host caller */
    fn();
    uint32_t eax = g_eax;
    g_esp = esp; g_ebp = ebp; g_ebx = ebx; g_esi = esi; g_edi = edi; g_cur_func = cur;
    return eax;
}

/* Destroy a C++ frame's locals from its current state down to `to`. */
static void unwind_to(uint32_t rec, uint32_t fi, int to)
{
    int s = (int)MEM32(rec + 8);
    uint32_t map = MEM32(fi + 8);
    int max = (int)MEM32(fi + 4);
    while (s != to && s >= 0 && s < max) {
        int next = (int)MEM32(map + 8 * (uint32_t)s);
        uint32_t action = MEM32(map + 8 * (uint32_t)s + 4);
        MEM32(rec + 8) = (uint32_t)next;
        if (action) call_funclet(action, rec + 12);
        s = next;
    }
}

/* The ThrowInfo's CatchableType that a catch of `type` takes, or 0. */
static uint32_t catchable(uint32_t info, uint32_t type)
{
    uint32_t arr = MEM32(info + 12);
    int n = (int)MEM32(arr);
    for (int i = 0; i < n; i++) {
        uint32_t ct = MEM32(arr + 4 + 4 * (uint32_t)i);
        uint32_t td = MEM32(ct + 4);
        if (td == type || !strcmp((const char *)GPTR(td + 8), (const char *)GPTR(type + 8))) return ct;
    }
    return 0;
}

/* Store the thrown object into the catch's variable. */
static void bind_catch_object(uint32_t handler, uint32_t ct, uint32_t obj, uint32_t frame_ebp)
{
    uint32_t adj = MEM32(handler), disp = MEM32(handler + 8);
    if (!MEM32(handler + 4) || !disp || !ct) return;       /* catch(...) or no variable */
    uint32_t dst = frame_ebp + disp;
    uint32_t src = obj + MEM32(ct + 8);                     /* this-displacement (mdisp) */
    uint32_t size = MEM32(ct + 20), copy = MEM32(ct + 24);
    if (adj & 8) MEM32(dst) = src;                          /* by reference */
    else if ((MEM32(ct) & 1) || !copy) memmove(GPTR(dst), GPTR(src), size);
    else {                                                  /* copy constructor, thiscall */
        uint32_t ecx = g_ecx;
        g_ecx = dst;
        g_esp -= 4;
        MEM32(g_esp) = src;
        call_funclet(copy, g_ebp);   /* ret 4 pops the argument */
        g_ecx = ecx;
    }
}

/* Only on the Legacy SimAntics catch, before the original reset. Keep the
 * last few catches so the first Jobs failure can report its predecessor
 * even if another Sim threw in between. The guest machine serializes this. */
static void log_sim_error(uint32_t ebp)
{
    static int reported;
    static struct { uint32_t thread, sim; char detail[256]; } recent[16];
    static unsigned next;
#ifdef __ANDROID__
    char enabled[PROP_VALUE_MAX] = "";
    int trace = __system_property_get("debug.s2.simerror", enabled) == 1 && enabled[0] == '1';
#else
    int trace = void_verbose;
#endif
    if (reported && !trace) return;
    if (ebp < 0x1C || !void_vm_readable(ebp - 0x1C, 8)) return;
    uint32_t th = MEM32(ebp - 0x18);
    if (!void_vm_readable(th, 0x1CA) || MEM32(th) != 0xA0DCF30Cu) return;
    unsigned sim = MEM16(th + 0x1C8), error = MEM16(ebp - 0x1C);
    uint32_t first = MEM32(th + 0x1C), end = MEM32(th + 0x20);
    unsigned tree = 0, node = 0, jobs = 0;
    char stack[160] = "";
    size_t used = 0;
    for (unsigned i = 0; i < 8 && end > first && end - first >= 4; ++i) {
        end -= 4;
        if (!void_vm_readable(end, 4)) break;
        uint32_t frame = MEM32(end);
        if (!frame || !void_vm_readable(frame, 14)) break;
        unsigned id = MEM16(frame + 8), pc = MEM16(frame + 12);
        if (!i) { tree = id; node = pc; }
        if (id == 0x256C) jobs = 1;
        used += snprintf(stack + used, sizeof stack - used, " %04X:%u@%04X", id, pc, (unsigned)MEM16(frame + 10));
    }
    if (trace)
        void_log("[sim-error] sim=%04X thread=%08X error=%04X tree=%04X node=%u steps=%u",
                 sim, th, error, tree, node, MEM32(th + 0xC));
    if (reported) return;

    /* Sim thread = object + 4. A05304B0 indexes 12-byte vectors of shorts. */
    uint32_t arrays = MEM32(th + 0x194), limit = MEM32(th + 0x198);
    uint32_t cursors = MEM32(th + 0x1A0), cursors_end = MEM32(th + 0x1A4);
    int index = -1, count = -1, x = -1, y = -1;
    if (cursors && cursors_end >= cursors && cursors_end - cursors >= 10 && void_vm_readable(cursors, 10))
        index = (int16_t)MEM16(cursors + 8);
    if (arrays && limit >= arrays && limit - arrays >= 60 && void_vm_readable(arrays, 60)) {
        uint32_t begin = MEM32(arrays + 48), last = MEM32(arrays + 52), cap = MEM32(arrays + 56);
        if (last >= begin && cap >= last && !((last - begin) & 1)) {
            count = (int)((last - begin) / 2);
            if (count >= 2 && begin && void_vm_readable(begin, 4)) {
                x = MEM16(begin);
                y = MEM16(begin + 2);
            }
        }
    }
    char detail[256];
    snprintf(detail, sizeof detail, "error=%04X steps=%u array4=%d head=%d,%d index=%d top-first=%s",
             error, MEM32(th + 0xC), count, x, y, index, stack);
    if (jobs && error == 0x1C && tree == 0x21E5 && node == 1) {
        const char *prior = "none in last 16 catches";
        for (unsigned i = 1; i <= 16; ++i) {
            unsigned k = (next - i) & 15;
            if (recent[k].thread == th && recent[k].sim == sim) { prior = recent[k].detail; break; }
        }
        reported = 1;
        void_log("[sim-jobs] Legacy sim=%04X thread=%08X prior={%s} current={%s}", sim, th, prior, detail);
        void_log_flush();
    } else {
        unsigned k = next++ & 15;
        recent[k].thread = th;
        recent[k].sim = sim;
        strcpy(recent[k].detail, detail);
    }
}

static int dispatch(uint32_t obj, uint32_t info)
{
    uint32_t top = MEM32(g_fs_base);
    for (uint32_t rec = top; rec && rec != 0xFFFFFFFFu; rec = MEM32(rec)) {
        uint32_t fi = funcinfo(MEM32(rec + 4));
        if (!fi) continue;
        int state = (int)MEM32(rec + 8);
        uint32_t tries = MEM32(fi + 16);
        int ntry = (int)MEM32(fi + 12);
        for (int t = 0; t < ntry; t++) {
            uint32_t tb = tries + 20 * (uint32_t)t;
            int lo = (int)MEM32(tb), hi = (int)MEM32(tb + 4), ncatch = (int)MEM32(tb + 12);
            if (state < lo || state > hi) continue;
            for (int c = 0; c < ncatch; c++) {
                uint32_t h = MEM32(tb + 16) + 16 * (uint32_t)c;
                uint32_t type = MEM32(h + 4);
                uint32_t ct = type ? catchable(info, type) : 0;
                if (type && !ct) continue;
                /* Caught: unwind everything above, then this frame to the try. */
                for (uint32_t r = top; r != rec; r = MEM32(r)) {
                    uint32_t f = funcinfo(MEM32(r + 4));
                    if (f) unwind_to(r, f, -1);
                }
                unwind_to(rec, fi, lo);
                MEM32(g_fs_base) = rec;
                MEM32(rec + 8) = (uint32_t)(hi + 1);
                uint32_t ebp = rec + 12;
                bind_catch_object(h, ct, obj, ebp);
                uint32_t prev_obj = g_eh_obj, prev_info = g_eh_info;
                g_eh_obj = obj; g_eh_info = info;
                if (MEM32(h + 12) == 0xA0577951u) log_sim_error(ebp);
                uint32_t resume = call_funclet(MEM32(h + 12), ebp);
                g_eh_obj = prev_obj; g_eh_info = prev_info;
                /* The catch returned: continue in the frame's own function,
                 * on its stack as its prologue left it ([ebp-0x10]). */
                for (recomp_ehframe_t *f = g_eh_frames; f; f = f->prev) {
                    if (f->entry_esp != ebp + 4) continue;
                    g_eh_frames = f;
                    g_ebp = ebp;
                    g_esp = MEM32(ebp - 0x10);
                    g_eax = resume;
                    f->resume = resume;
                    void_guest_jmp_unwind(f->entry_esp);
                    void_castaway_reset_thread();
                    _longjmp(f->jb, 1);
                }
                void_log("[eh] frame %08X caught, but no lifted body owns it (resume %08X)", ebp, resume);
                return 0;
            }
        }
    }
    return 0;
}

static void throw_cxx(uint32_t obj, uint32_t info, uint32_t magic)
{
    if (!info) { obj = g_eh_obj; info = g_eh_info; }   /* bare `throw;` */
    if (!info || !void_vm_readable(info, 16)) void_lift_trap(g_cur_func, "missing MSVC C++ throw metadata");
    if (void_verbose) {
        uint32_t arr = MEM32(info + 12), ct = MEM32(arr + 4), td = MEM32(ct + 4);
        extern VOID_HIDDEN uint32_t g_enter_trace[1024];
        extern VOID_HIDDEN uint32_t g_enter_idx;
        char line[512];
        size_t n = 0;
        for (uint32_t i = g_enter_idx - 16; i != g_enter_idx; ++i)
            n += (size_t)snprintf(line + n, sizeof line - n, " %08X", g_enter_trace[i & 1023]);
        void_log("[eh] throw object=%08X info=%08X type=%s from %08X; entered:%s", obj, info, (const char *)GPTR(td + 8), g_cur_func, line);
        void_backtrace("throw");
        /* What the object says: the printable runs of its first 160 bytes. */
        char text[200];
        size_t t = 0;
        if (void_vm_readable(obj, 160)) {
            for (uint32_t i = 0; i < 160 && t < sizeof text - 2; ++i) {
                uint8_t c = MEM8(obj + i);
                text[t++] = (char)(c >= 32 && c < 127 ? c : '.');
            }
        }
        text[t] = 0;
        void_log("[eh] object bytes: %s", text);
        /* Every '$' on the guest stack above the throw, with its neighbours
         * (the script parser's 2 KiB line buffer lives in its frame). */
        int shown = 0;
        for (uint32_t at = g_esp; at < g_esp + 0x3000 && shown < 12 && void_vm_readable(at, 1); ++at) {
            if (MEM8(at) != '$') continue;
            char snippet[200];
            size_t q = 0;
            for (uint32_t k = at - 24; k < at + 40 && q < sizeof snippet - 4; ++k) {
                uint8_t c = MEM8(k);
                snippet[q++] = (char)(c >= 32 && c < 127 ? c : '.');
            }
            snippet[q] = 0;
            void_log("[eh] '$' at %08X: [%s] next %02X %02X %02X", at, snippet, MEM8(at + 1), MEM8(at + 2), MEM8(at + 3));
            ++shown;
        }
        /* MSVC std::string at +4 (inline below 16 characters, else a pointer):
         * the game's error classes keep their message there. */
        if (void_vm_readable(obj, 28)) {
            uint32_t cap = MEM32(obj + 24), str = cap > 15 ? MEM32(obj + 4) : obj + 4;
            if (cap < 0x10000u && void_vm_readable(str, 1)) {
                char *message = void_astr_utf8(str);
                void_log("[eh] object message: %s", message ? message : "");
                free(message);
            }
        }
    }
    dispatch(obj, info);
    uint32_t arr = MEM32(info + 12), ct = arr ? MEM32(arr + 4) : 0, td = ct ? MEM32(ct + 4) : 0;
    void_log("[eh] uncaught guest C++ exception object=%08X info=%08X magic=%08X type=%s",
        obj, info, magic, td ? (const char *)GPTR(td + 8) : "?");
    void_lift_trap(g_cur_func, "uncaught guest MSVC C++ exception");
}

/* RaiseException(code, flags, nargs, args): the static CRT's _CxxThrowException
 * raises 0xE06D7363 with {magic, object, ThrowInfo}. */
RAW_EXPORT("kernel32.dll", RaiseException)
{
    uint32_t code = ARG(0), flags = ARG(1), nargs = ARG(2), args = ARG(3);
    if (code == 0x406D1388u) {
        /* MSVC SetThreadName: only a debugger listens; the guest's empty
         * __except is exactly a return (native32 shim_RaiseException). */
        g_esp += 4 + 16;
        return;
    }
    if (code != CXX_EXCEPTION) {
        void_log("[eh] RaiseException code=%08X flags=%08X nargs=%u from %08X", code, flags, nargs, g_cur_func);
        void_lift_trap(g_cur_func, "non-C++ RaiseException is not supported");
    }
    if (flags != 1u || nargs != 3 || !args || !void_vm_readable(args, 12))
        void_lift_trap(g_cur_func, "unsupported MSVC C++ RaiseException record");
    uint32_t magic = MEM32(args), obj = MEM32(args + 4), info = MEM32(args + 8);
    if (magic != EH_MAGIC_VC6 && magic != EH_MAGIC_VC7 && magic != EH_MAGIC_VC8)
        void_lift_trap(g_cur_func, "unsupported MSVC C++ exception magic");
    g_esp += 4;   /* remove only the return word before dispatch */
    throw_cxx(obj, info, magic);
}

/* msvcrt.dll _CxxThrowException(object, ThrowInfo), for lifted libraries that
 * import the CRT instead of linking it statically. */
RAW_EXPORT("msvcrt.dll", _CxxThrowException)
{
    uint32_t obj = ARG(0), info = ARG(1);
    g_esp += 4;
    throw_cxx(obj, info, EH_MAGIC_VC8);
}

void void_eh_init(void) {}
