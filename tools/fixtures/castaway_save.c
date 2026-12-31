#include <assert.h>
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
    int fd, is_dir, lazy_flags, werr, wlen, gallery_write_failed;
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
typedef struct { const char *distribution,*neighborhoods; } test_edition;
static const test_edition *s2_edition(void) {
    static const test_edition values[]={
        {"legacy","/Documents/EA Games/The Sims 2 Legacy/Neighborhoods"},
        {"castaway","/Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods"}};
    return &values[s2_is_castaway()!=0];
}
static void void_regs_save(void_regs *r) { r->word = word; }
static void void_regs_load(const void_regs *r) { word = r->word; }
static void void_log(const char *format, ...) { (void)format; }
static int files_flush_writes(void) { ++flush_calls; word = 99; return flush_ok; }
static int neighborhood_mapping_count(void) { return mappings; }
static int sync_file_data(int fd, uint64_t *ns) { (void)fd; (void)ns; ++sync_calls; word = 88; return sync_error; }
static uint64_t neighborhood_millis(void) { return 1234; }
/* PRODUCTION */
static void hooked_result(unsigned hood, unsigned lot)
{
    uint32_t ebp = 64;
    MEM8(ebp - 0x28) = (unsigned char)hood;
    MEM8(ebp - 0x18) = (unsigned char)lot;
    /* HOOK */
}
static void reset(void)
{
    neighborhood_saved = 1; /* A failed new save must not inherit an old success. */
    neighborhood_last_save = 7; neighborhood_save_sequence = 8; neighborhood_sequence = 42;
    flush_ok = 1; mappings = neighborhood_inflight = sync_error = 0;
    flush_calls = sync_calls = out_calls = in_calls = 0; word = 17;
}
static void rejected(void)
{
    assert(!neighborhood_saved && neighborhood_last_save == 7 && neighborhood_save_sequence == 8);
    assert(word == 17);
}
int main(void)
{
    const char *paths[] = {
        "/qa/profile/Documents/EA Games/The Sims 2 Legacy/Neighborhoods/N001/Lots/Lot.package",
        "/qa/profile/Documents/Electronic Arts/The Sims Castaway Stories/Neighborhoods/00000000/N002/Lots/Lot.package"
    };
    unsigned values[] = {0, 1, 2, 255};
    for (castaway = 0; castaway != 2; ++castaway) {
        assert(neighborhood_path(paths[castaway]));
        assert(!neighborhood_path(paths[1 - castaway]));
        assert(!neighborhood_path(NULL) && !neighborhood_path("/qa/profile-other/Documents/EA Games/The Sims 2 Legacy/Neighborhoods"));
        char sibling[256]; strcpy(sibling, paths[castaway]);
        char *tail = strstr(sibling, "/Neighborhoods/"); assert(tail); strcpy(tail + 14, "-other");
        assert(!neighborhood_path(sibling));
        file_t second = {paths[1 - castaway], 8, 0, 2, 1, 1, 1, NULL};
        file_t file = {paths[castaway], 7, 0, 2, 0, 0, 0, &second}; live_files = &file;
        reset(); void_files_neighborhood_save_result(1);
        assert(neighborhood_saved && neighborhood_last_save == 1234 && neighborhood_save_sequence == 42);
        assert(word == 17 && flush_calls == 1 && sync_calls == 1);
        reset(); void_files_neighborhood_save_result(0); rejected(); assert(!flush_calls && !sync_calls);
        reset(); flush_ok = 0; void_files_neighborhood_save_result(1); rejected();
        reset(); mappings = 1; void_files_neighborhood_save_result(1); rejected();
        reset(); neighborhood_inflight = 1; void_files_neighborhood_save_result(1); rejected();
        reset(); sync_error = 5; void_files_neighborhood_save_result(1); rejected();
        reset(); file.werr = 5; void_files_neighborhood_save_result(1); rejected(); file.werr = 0;
        reset(); file.gallery_write_failed = 1; void_files_neighborhood_save_result(1); rejected(); file.gallery_write_failed = 0;
        reset(); file.wlen = 1; void_files_neighborhood_save_result(1); rejected(); file.wlen = 0;
        reset(); file.lazy_flags = O_RDONLY; void_files_neighborhood_save_result(1);
        assert(neighborhood_saved && !sync_calls); file.lazy_flags = 2;
        for (unsigned h = 0; h != 4; ++h) for (unsigned l = 0; l != 4; ++l) {
            reset(); hooked_result(values[h], values[l]);
            assert(neighborhood_saved == (values[h] == 1 && values[l] == 1));
            assert(out_calls == 1 && in_calls == 1 && word == 17);
        }
    }
    puts("PASS actual Save durability: both profile roots, failures, stale success, register preservation, 32 result-gate cases");
    return 0;
}
