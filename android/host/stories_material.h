/* Material command reader, common to the three Stories. The script runs
 * in guest code. In particular, never cache a variable across assignments. */
#pragma once

static int material_read(uint32_t p, uint32_t n)
{
    return cs_crt_span(p, n, 512) && void_vm_readable(p, n);
}

/* Scope::lookup(text, length). Only the case-sensitive table. Its hash
 * adds sign-extended bytes with end-around carry, then takes a remainder.
 * Walk the actual bucket chain, including collisions, on every call. */
void sub_00CAF050_lifted(void);
void sub_00CAF050(void)
{
    static unsigned hits;
    uint32_t scope = g_ecx, key = ARG(0), n = ARG(1);
    if (MEM32(g_esp) != RECOMP_RETADDR || !n || n >= 128 ||
        !material_read(scope, 0x30) || !MEM8(scope + 0x2c) || !material_read(key, n))
        goto original;
    uint32_t buckets = MEM32(scope + 0x14), end = MEM32(scope + 0x18);
    if (end <= buckets || (end - buckets) % 4 || end - buckets > (1u << 22))
        goto original;

    const signed char *s = GPTR(key);
    uint32_t sum = 0;
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t next = sum + (uint32_t)s[i];
        sum = next + (next < sum);
    }
    uint32_t slot = buckets + 4 * (sum % ((end - buckets) / 4));
    if (!material_read(slot, 4)) goto original;
    uint32_t node = MEM32(slot), links = 0;
    while (node) {
        if (++links > 32 || !material_read(node, 16)) goto original;
        if (MEM32(node + 8) == n) {
            uint32_t text = MEM32(node + 4);
            if (!material_read(text, n)) goto original;
            if (!memcmp(GPTR(text), s, n)) break;
        }
        node = MEM32(node);
    }
    if (cs_crt_may_yield(n + links + 1)) goto original;
    g_eax = node ? MEM32(node + 12) : 0;
    g_ecx = 0;
    g_edx = node ? 0 : 1;
    g_flag_k = node ? FK_NARROW(FK_TEST, 24) : FK_TEST;
    g_flag_a = 0; g_flag_b = node ? 1u << 24 : 0; g_flag_cf = 0;
    g_esp += 12;
    cs_native_active(&hits, "material lookup");
    return;
original:
    sub_00CAF050_lifted();
}

static int material_disjoint(uint32_t a, uint32_t n, uint32_t b, uint32_t m)
{
    return a < b ? b - a >= n : a - b >= m;
}

/* Parse ordinary tokens into the reader's existing guest vectors. Finish
 * validation before any store so growth, options, quotes, parentheses and
 * malformed inputs can all execute the complete original. */
void sub_00CEC210_lifted(void);
void sub_00CEC210(void)
{
    static unsigned hits;
    uint32_t r = g_ecx, input = ARG(0);
    uint8_t skip = (uint8_t)ARG(1), mode = (uint8_t)ARG(2);
    if (MEM32(g_esp) != RECOMP_RETADDR || !material_read(r, 48) ||
        !void_vm_writable(r, 48) || !material_read(input, 128) ||
        !void_vm_readable(g_fs_base, 4))
        goto original;
    uint32_t dst = MEM32(r + 4), limit = MEM32(r + 8);
    uint32_t vec = MEM32(r + 24), cap = MEM32(r + 32);
    uint32_t opt = MEM32(r + 36), opt_cap = MEM32(r + 44);
    if (!dst || !vec || !opt || limit <= dst || cap < vec || cap - vec < 40 ||
        opt_cap < opt || opt_cap - opt < 160 || MEM32(r + 40) != opt)
        goto original;

    const uint8_t *s = GPTR(input);
    uint8_t text[128], offsets[32];
    uint32_t i = 0, used = 0, count = 0;
    while (i < sizeof text) {
        /* The three readers classify only HT, LF, CR and space as blanks. */
        uint8_t c = s[i];
        if (!c) break;
        if (c == 9 || c == 10 || c == 13 || c == 32) { ++i; continue; }
        if (c == '-' || count == sizeof offsets) goto original;
        offsets[count++] = (uint8_t)used;
        do {
            if (c < 33 || c > 126 || c == '"' || c == '(' || c == ')') goto original;
            text[used++] = c;
            if (++i == sizeof text) goto original;
            c = s[i];
        } while (c && c != 9 && c != 10 && c != 13 && c != 32);
        text[used++] = 0;
    }
    uint32_t bytes = 4 * (count + 1);
    if (!count || i == sizeof text || limit - dst < i + 1 || cap - vec < bytes ||
        cs_crt_may_yield(3 * i + 16) ||
        !cs_crt_span(dst, used, 512) || !void_vm_writable(dst, used) ||
        !cs_crt_span(vec, bytes, 512) || !void_vm_writable(vec, bytes) ||
        !material_disjoint(dst, used, vec, bytes) ||
        !material_disjoint(dst, used, r, 48) || !material_disjoint(vec, bytes, r, 48) ||
        !material_disjoint(input, i + 1, r, 48) ||
        !material_disjoint(input, i + 1, dst, used) || !material_disjoint(input, i + 1, vec, bytes))
        goto original;

    memcpy(GPTR(dst), text, used);
    for (uint32_t j = 0; j < count; ++j) MEM32(vec + 4 * j) = dst + offsets[j];
    MEM32(vec + 4 * count) = dst + used;
    MEM32(r + 28) = vec + bytes;
    MEM8(r + 20) = skip;
    MEM8(r + 21) = mode;
    MEM32(r + 16) = count - (skip != 0);
    /* The original reuses its three argument slots and restores the
     * previous SEH chain into ECX before overwriting CL. */
    ARG(0) = dst + used; MEM8(g_esp + 8) = mode; ARG(2) = input + i;
    g_eax = count - (skip != 0);
    g_ecx = (MEM32(g_fs_base) & ~255u) | skip;
    g_edx = opt;
    g_flag_k = FK_ADD; /* final add esp, 0x24 */
    g_flag_a = g_esp - 0x24; g_flag_b = 0x24; g_flag_cf = 0;
    g_esp += 16;
    cs_native_active(&hits, "material tokens");
    return;
original:
    sub_00CEC210_lifted();
}
