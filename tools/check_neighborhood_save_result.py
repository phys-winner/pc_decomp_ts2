"""Exercise the production Legacy Save post wrapper without either edition's assets."""
from audio_probe import CLANG, compile_probe
from build_android import ROOT

def c_function(text, signature):
    start = text.index(signature + "\n{")
    end = text.index("\n}", start) + 2
    return text[start:end]


def main():
    source = (ROOT / 'android/host/files.c').read_text(encoding='utf-8')
    bodies = '\n'.join(c_function(source, signature) for signature in (
        'static int neighborhood_path(const char *path)',
        'static int neighborhood_scratch(const char *path)',
        'static int file_can_sync(const file_t *f)',
        'static void neighborhood_save_post(void)',
        'void void_files_neighborhood_save_result(int success)',
    ))
    # Share the durability dependencies, but replace the CS hook and main entirely.
    fixture = r"""#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define strncasecmp _strnicmp
#ifndef O_ACCMODE
#define O_ACCMODE 3
#endif
typedef struct file_t {
    const char *host_path;
    int fd, is_dir, lazy_flags, werr, wlen;
    struct file_t *file_next;
} file_t;
typedef struct { unsigned word; } void_regs;
static const char *data_root = "/qa/profile";
static file_t *live_files;
static int castaway, neighborhood_saved, neighborhood_inflight;
static uint64_t neighborhood_last_save, neighborhood_save_sequence, neighborhood_sequence;
static unsigned word, flush_calls, sync_calls, out_calls, in_calls;
static int flush_ok, mappings, sync_error;
static unsigned char bytes[128];
#define MEM8(p) bytes[(uint32_t)(p)]
#define RECOMP_REGS_OUT() (++out_calls)
#define RECOMP_REGS_IN() (++in_calls)
static int s2_is_castaway(void) { return castaway; }
static void void_regs_save(void_regs *r) { r->word = word; }
static void void_regs_load(const void_regs *r) { word = r->word; }
static void void_log(const char *format, ...) { (void)format; }
static int files_flush_writes(void) { ++flush_calls; word = 99; return flush_ok; }
static int neighborhood_mapping_count(void) { return mappings; }
static int sync_file_data(int fd, uint64_t *ns) { (void)fd; (void)ns; ++sync_calls; word = 88; return sync_error; }
static uint64_t neighborhood_millis(void) { return 1234; }
"""
    prefix = fixture.split('/* PRODUCTION */')[0]
    prefix = prefix.replace('typedef struct { unsigned word; } void_regs;',
                            'typedef struct { unsigned word; uint32_t guest[32]; } void_regs;\n'
                            'static uint32_t guest[32];')
    prefix = prefix.replace('r->word = word;', 'r->word = word; memcpy(r->guest, guest, sizeof guest);')
    prefix = prefix.replace('word = r->word;', 'word = r->word; memcpy(guest, r->guest, sizeof guest);')
    prefix = prefix.replace('word = 99;', 'word = 99; memset(guest, 99, sizeof guest);')
    prefix = prefix.replace('word = 88;', 'word = 88; memset(guest, 88, sizeof guest);')
    # This fixture does not inject a CS hook; its macros/byte array are unused.
    prefix = prefix.replace('static unsigned char bytes[128];', '')
    prefix = prefix.replace(', out_calls, in_calls;', ';')
    prefix = prefix.replace('#include <assert.h>', '#include <assert.h>\n#include <stdarg.h>')
    prefix = prefix.replace('static void void_log(const char *format, ...) { (void)format; }', r'''
static unsigned result_logs;
static char result_log[512];
static void void_log(const char *format, ...)
{
    if (!strstr(format, "normal Save result: caller=")) return;
    ++result_logs;
    va_list args; va_start(args, format);
    vsnprintf(result_log, sizeof result_log, format, args);
    va_end(args);
}
''')
    harness = prefix + r'''
static uint32_t memory[1024], unreadable;
static unsigned posts, cases;
static uint32_t expected_guest[32];
#define g_cur_func guest[0]
#define g_ebp guest[1]
#define g_edi guest[2]
#define ARG(n) memory[(guest[3] + 4u + 4u * (n)) / 4u]
#define MEM32(p) memory[(uint32_t)(p) / 4u]
static int void_vm_readable(uint32_t p, uint32_t size)
{
    return p && p < sizeof memory && size <= sizeof memory - p
        && !(unreadable && p <= unreadable && unreadable - p < size);
}
void void_files_neighborhood_save_result(int success);
static void original_post(void)
{
    ++posts;
    assert(!memcmp(expected_guest, guest, sizeof guest));
    // Model the original post's ABI-visible return values, which must survive
    // the host completion's flush/sync calls.
    guest[4] = 0x12345678; guest[5] = 0x87654321;
    memcpy(expected_guest, guest, sizeof guest);
}
static void (*neighborhood_original_post)(void) = original_post;
/* PRODUCTION */
enum { MESSAGE = 0x100, HOOD = 0x200, LOT = 0x300, MANAGER = 0x400, FRAME = 0x500, STACK = 0x600 };
static void reset(uint32_t mode)
{
    memset(memory, 0, sizeof memory);
    for (unsigned i = 0; i < 32; ++i) guest[i] = 0x70000000u + i;
    g_cur_func = 0xA0C31A9Eu; g_ebp = FRAME; g_edi = MANAGER + 4; guest[3] = STACK;
    ARG(0) = MESSAGE;
    MEM32(MESSAGE) = MEM32(HOOD) = MEM32(LOT) = 0xA0DA4064u;
    MEM32(MESSAGE + 0xc) = 0x6CCE5438u;
    MEM32(HOOD + 0xc) = 0xED51D9B3u; MEM32(LOT + 0xc) = 0x2D0D20ADu;
    MEM32(FRAME + 0x70) = HOOD; MEM32(FRAME + 0x44) = LOT;
    MEM32(HOOD + 0x24) = LOT;
    MEM32(HOOD + 0x14) = MEM32(LOT + 0x14) = MEM32(LOT + 0x18) = 1;
    MEM32(MANAGER + 0x14) = mode;
    unreadable = 0; posts = result_logs = 0; word = 17;
    neighborhood_saved = 1; neighborhood_last_save = 7; neighborhood_save_sequence = 8;
    neighborhood_sequence = 42; flush_ok = 1; mappings = neighborhood_inflight = sync_error = 0;
    flush_calls = sync_calls = 0;
}
static void check(int recognized, int success)
{
    memcpy(expected_guest, guest, sizeof guest);
    neighborhood_save_post();
    ++cases;
    assert(posts == 1 && word == 17 && !memcmp(expected_guest, guest, sizeof guest));
    assert(result_logs == (unsigned)recognized);
    if (recognized) {
        assert(strstr(result_log, "hood14=") && strstr(result_log, "lot14=")
            && strstr(result_log, "lot18=") && strstr(result_log, "manager_mode="));
        if (success) {
            assert(strstr(result_log, "success=1") && strstr(result_log, "hood14=00000001")
                && strstr(result_log, "lot14=00000001") && strstr(result_log, "lot18=00000001"));
        } else assert(strstr(result_log, "success=0"));
        if (unreadable == MANAGER || g_edi == 0 || g_edi == 4)
            assert(strstr(result_log, "manager_mode=ffffffff"));
        else if (MEM32(MANAGER + 0x14) == 0xCC181346u)
            assert(strstr(result_log, "manager_mode=cc181346"));
        else assert(strstr(result_log, "manager_mode=0bea28c2"));
    }
    assert(neighborhood_saved == (recognized ? success : 1));
    assert(flush_calls == (unsigned)(recognized && success));
    if (recognized && success) {
        assert(neighborhood_last_save == 1234 && neighborhood_save_sequence == 42);
        assert(sync_calls == 1);
    } else assert(neighborhood_last_save == 7 && neighborhood_save_sequence == 8);
}
int main(void)
{
    const uint32_t modes[] = {0x0BEA28C2u, 0xCC181346u};
    const uint32_t results[] = {0, 1, 2, 255, 0xffffffffu};
    file_t file = {"/qa/profile/Documents/EA Games/The Sims 2 Legacy/Neighborhoods/N001/Lots/Lot.package", 7, 0, 2, 0, 0, NULL};
    live_files = &file;
    for (unsigned m = 0; m < 2; ++m) {
        for (unsigned h = 0; h < 5; ++h) for (unsigned l = 0; l < 5; ++l) for (unsigned b = 0; b < 5; ++b) {
            reset(modes[m]);
            MEM32(HOOD + 0x14) = results[h]; MEM32(LOT + 0x14) = results[l]; MEM32(LOT + 0x18) = results[b];
            check(1, results[h] == 1 && results[l] == 1 && results[b] == 1);
        }
        reset(modes[m]); g_cur_func = 0xA0C31AA2u; check(1, 1);
        reset(modes[m]); unreadable = MANAGER; check(1, 1);
        reset(modes[m]); g_edi = 4; check(1, 1);
        reset(modes[m]); g_edi = 0; check(1, 1);
        const uint32_t invalid[] = {HOOD, LOT, HOOD + 0xc, LOT + 0xc, HOOD + 0x24};
        for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
            reset(modes[m]); MEM32(invalid[i]) = 0; check(1, 0);
        }
        const uint32_t pointers[] = {FRAME + 0x70, FRAME + 0x44};
        for (unsigned i = 0; i < 2; ++i) {
            reset(modes[m]); MEM32(pointers[i]) = 0; check(1, 0);
            reset(modes[m]); MEM32(pointers[i]) = 0xfffffff0u; check(1, 0);
        }
        reset(modes[m]); unreadable = HOOD; check(1, 0);
        reset(modes[m]); unreadable = LOT; check(1, 0);
        // Unrecognized notifications must leave any previous saved state alone.
        reset(modes[m]); MEM32(MESSAGE) = 0; check(0, 0);
        reset(modes[m]); MEM32(MESSAGE + 0xc) = 0; check(0, 0);
        reset(modes[m]); ARG(0) = 0; check(0, 0);
        reset(modes[m]); ARG(0) = 0xfffffff0u; check(0, 0);
        reset(modes[m]); unreadable = FRAME; check(0, 0);
        reset(modes[m]); g_cur_func = 0; check(0, 0);
    }
    printf("PASS actual Legacy Save wrapper: %u cases, ordinary/transition mode, strict results, identity/link/address rejection, original post once, guest registers preserved\n", cases);
    return 0;
}
'''
    compile_probe('neighborhood-save-result', harness.replace('/* PRODUCTION */', bodies), {},
                  compiler_override=CLANG, extra_flags=('/clang:--target=x86_64-pc-windows-msvc',))


if __name__ == '__main__':
    main()
