/* Host-only seams for the production map_image body. No guest code runs. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../android/host/edition_binding.h"

#define GUEST_PAGE 0x1000u

typedef struct void_module void_module;
typedef unsigned int uInt;
static const uint8_t *input;
static size_t input_size;
static uint8_t *arena;
static uint32_t arena_base, arena_size, claim_size, dispatch_lo, dispatch_hi;
static const char *diagnostic;

static void *guest_ptr(uint32_t va)
{
    assert(va >= arena_base && va - arena_base < arena_size);
    return arena + (va - arena_base);
}
#define GPTR(va) guest_ptr(va)
#define MEM32(va) (*(uint32_t *)GPTR(va))

static int void_vm_claim(uint32_t base, uint32_t size, uint32_t protect)
{
    assert(!arena && protect == 0x04u && size <= 0x2000000u);
    claim_size = size;
    arena_base = base;
    arena_size = (size + GUEST_PAGE - 1) & ~(GUEST_PAGE - 1);
    arena = calloc(1, arena_size);
    return arena != NULL;
}

static void void_dispatch_image(uint32_t lo, uint32_t hi)
{
    assert(!dispatch_hi);
    dispatch_lo = lo;
    dispatch_hi = hi;
}

static void void_tls_static_add(uint32_t start, uint32_t end, uint32_t zero_fill, uint32_t index)
{
    (void)start; (void)end; (void)zero_fill; (void)index;
}

static void void_log(const char *format, ...) { diagnostic = format; }

static uint8_t *s2_read_file(const char *path, size_t *size)
{
    assert(!strcmp(path, "fixture"));
    *size = input_size;
    uint8_t *copy = malloc(*size);
    assert(copy);
    memcpy(copy, input, *size);
    return copy;
}

/* Use the same CRC-32 as zlib without adding a host linking dependency. The
 * real SimsCS fixture must pass the production size/CRC constants unchanged. */
static uint32_t crc32(uint32_t crc, const uint8_t *data, uInt size)
{
    static uint32_t table[256];
    if (!table[1]) {
        for (unsigned i = 0; i < 256; ++i) {
            uint32_t c = i;
            for (unsigned j = 0; j < 8; ++j) c = (c >> 1) ^ ((c & 1) ? 0xEDB88320u : 0);
            table[i] = c;
        }
    }
    crc = ~crc;
    while (size--) crc = table[(crc ^ *data++) & 255] ^ (crc >> 8);
    return ~crc;
}

#include "pe_mapping.inc"

static void reset(void)
{
    free(arena);
    arena = NULL;
    arena_size = claim_size = dispatch_lo = dispatch_hi = 0;
    diagnostic = NULL;
}

static void check_zero(uint32_t lo, uint32_t hi)
{
    while (lo < hi) assert(arena[lo++] == 0);
}

static void check_mapping(const lifted_spec *spec, uint32_t extent, uint32_t entry)
{
    void_module m = {0};
    assert(map_image(&m, "fixture", spec));
    assert(m.base == spec->base && m.size == extent && m.state == ST_MAPPED && m.entry == entry);
    assert(claim_size == extent && dispatch_lo == m.base && dispatch_hi == m.base + extent);
}

static void reject(const lifted_spec *spec, const char *reason)
{
    void_module m = {0};
    assert(!map_image(&m, "fixture", spec));
    assert(!claim_size && !dispatch_hi && m.state == ST_UNMAPPED);
    assert(diagnostic && strstr(diagnostic, reason));
    reset();
}

/* Mutated PEs below deliberately get fixture-specific pins, so they reach
 * the layout/page guards rather than simply failing the real-image pin. */
static void repin(lifted_spec *spec)
{
    spec->bytes = (uint32_t)input_size;
    spec->crc = crc32(0, input, spec->bytes);
}

static void check_synthetic(void)
{
    enum { NT = 0x80, SECTION = NT + 0xF8, HEADERS = 0x200,
           RVA = 0x2000, IMAGE = 0x2340, PAGE_END = 0x3000, TAIL = 102 };
    _Alignas(uint32_t) uint8_t bytes[PAGE_END + 1] = {0};
    input = bytes;
    input_size = IMAGE + TAIL;
    bytes[0] = 'M'; bytes[1] = 'Z';
    bytes[0x3C] = NT;
    memcpy(bytes + NT, "PE\0\0", 4);
#define PUT16(at, v) (*(uint16_t *)(bytes + (at)) = (uint16_t)(v))
#define PUT32(at, v) (*(uint32_t *)(bytes + (at)) = (uint32_t)(v))
    PUT16(NT + 4, 0x14C);
    PUT16(NT + 6, 1);
    PUT16(NT + 0x14, 0xE0);
    PUT16(NT + 0x18, 0x10B);
    PUT32(NT + 0x28, RVA);
    PUT32(NT + 0x50, IMAGE);
    PUT32(NT + 0x54, HEADERS);
    memcpy(bytes + SECTION, ".text", 5);
    PUT32(SECTION + 8, IMAGE - RVA);
    PUT32(SECTION + 12, RVA);
    PUT32(SECTION + 16, IMAGE - RVA);
    PUT32(SECTION + 20, RVA);
    PUT32(SECTION + 36, 0x60000020);
    memset(bytes + RVA, 0x42, IMAGE - RVA);
    memset(bytes + IMAGE, 0xA5, TAIL);

    /* Neither the Legacy EXE nor the DLL opts in, even for an overlay with
     * the compatible geometry. Both retain their preexisting image extent. */
    for (unsigned i = 0; i < 2; ++i) {
        lifted_spec spec = lifted[i];
        assert(!spec.mapped_file_tail_bytes);
        PUT32(NT + 0x34, spec.base);
        repin(&spec);
        check_mapping(&spec, IMAGE, spec.base + RVA);
        assert(!memcmp(arena, input, HEADERS));
        assert(!memcmp(arena + RVA, input + RVA, IMAGE - RVA));
        check_zero(HEADERS, RVA);
        check_zero(IMAGE, PAGE_END);
        reset();
    }

    lifted_spec spec = lifted[0];
    PUT32(NT + 0x34, spec.base);
    spec.mapped_file_tail_bytes = TAIL;
    repin(&spec);
    check_mapping(&spec, PAGE_END, spec.base + RVA);
    assert(!memcmp(arena + IMAGE, input + IMAGE, TAIL));
    check_zero(IMAGE + TAIL, PAGE_END);
    reset();

    bytes[IMAGE] ^= 1;
    reject(&spec, "unsupported image");
    bytes[IMAGE] ^= 1;
    --input_size;
    reject(&spec, "unsupported image");
    ++input_size;

    --spec.mapped_file_tail_bytes;
    reject(&spec, "invalid pinned mapped file tail");
    ++spec.mapped_file_tail_bytes;
    PUT32(SECTION + 20, RVA + 1);
    repin(&spec);
    reject(&spec, "invalid pinned mapped file tail");
    PUT32(SECTION + 20, RVA);
    PUT32(SECTION + 8, IMAGE - RVA - 1);
    repin(&spec);
    reject(&spec, "invalid pinned mapped file tail");
    PUT32(SECTION + 8, IMAGE - RVA);

    input_size = PAGE_END + 1;
    spec.mapped_file_tail_bytes = PAGE_END + 1 - IMAGE;
    repin(&spec);
    reject(&spec, "invalid pinned mapped file tail");
    input_size = IMAGE + TAIL;
    spec.mapped_file_tail_bytes = TAIL;
    spec.base = 0xFFFFE000;
    PUT32(NT + 0x34, spec.base);
    repin(&spec);
    reject(&spec, "invalid pinned mapped file tail");
#undef PUT16
#undef PUT32
}

#ifdef VOID_HAS_CASTAWAY
static void check_original(const char *path)
{
    enum { IMAGE = 0x1F9BABA, FILE_END = 0x1F9BB20, PAGE_END = 0x1F9C000,
           HELPER = 0x0239BB0D, ENTRY = 0x00CFF4DA };
    FILE *f = fopen(path, "rb");
    assert(f);
    uint8_t *bytes = malloc(FILE_END);
    assert(bytes && fread(bytes, 1, FILE_END, f) == FILE_END && fgetc(f) == EOF);
    fclose(f);
    input = bytes;
    input_size = FILE_END;
    lifted_spec spec = lifted[2];
    assert(!strcmp(spec.name, "SimsCS.exe") && spec.mapped_file_tail_bytes == FILE_END - IMAGE);
    assert(image_matches(&spec, input, input_size));
    check_mapping(&spec, PAGE_END, ENTRY);
    assert(dispatch_lo <= HELPER && HELPER < dispatch_hi);
    assert(MEM32(nt_header(spec.base) + 0x50) == IMAGE);
    /* The pinned file has RVA == raw offset across its headers and sections. */
    assert(!memcmp(arena, input, FILE_END));
    check_zero(FILE_END, PAGE_END);
    reset();

    spec.mapped_file_tail_bytes = 0;
    check_mapping(&spec, IMAGE, ENTRY);
    assert(HELPER >= dispatch_hi);
    assert(!memcmp(arena, input, IMAGE));
    check_zero(IMAGE, PAGE_END);
    reset();
    free(bytes);
}
#endif

int main(int argc, char **argv)
{
    check_synthetic();
#ifdef VOID_HAS_CASTAWAY
    if (argc == 2) check_original(argv[1]);
#else
    (void)argc; (void)argv;
#endif
    return 0;
}
