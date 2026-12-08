/* Reconstruct the CS UI overlay from original resource ranges and small literals.
 * Only app-owned runtime files are written; imported game data stays read-only.
 * The same source reader supports folders and the launcher's mounted ZIPs. */
#include "host.h"
#include "zip_files.h"
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

static uint32_t delta_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint64_t delta_u64(const uint8_t *p)
{
    return delta_u32(p) | (uint64_t)delta_u32(p + 4) << 32;
}

static int delta_source_read(FILE *file, const zm_entry *zip, uint64_t at, void *buffer, size_t size)
{
    if (zip) return s2_zip_read(zip, buffer, size, at) == (long long)size;
    return !fseeko(file, (off_t)at, SEEK_SET) && fread(buffer, 1, size, file) == size;
}

static int delta_crc(FILE *file, const zm_entry *zip, uint64_t size, uint32_t expected)
{
    uint8_t buffer[65536];
    uLong crc = crc32(0, NULL, 0);
    for (uint64_t at = 0; at < size;) {
        size_t n = size - at < sizeof buffer ? (size_t)(size - at) : sizeof buffer;
        if (!delta_source_read(file, zip, at, buffer, n)) return 0;
        crc = crc32(crc, buffer, (uInt)n);
        at += n;
    }
    return (uint32_t)crc == expected;
}

/* Startup precedes the guest machine: void_path_to_host may release that
 * machine for FUSE I/O, so it cannot be used here. Resolve folder case using
 * host I/O only; mounted ZIP lookup already ignores ASCII case. */
static int delta_source_path(const char *game, char *host, size_t capacity)
{
    if (!game || !*game || snprintf(host, capacity, "%s", game) >= (int)capacity) return 0;
    static const char *parts[] = {"TSData", "Res", "UI", "ui.package"};
    for (size_t i = 0; i < sizeof parts / sizeof parts[0]; ++i) {
        char component[256];
        snprintf(component, sizeof component, "%s", parts[i]);
        DIR *directory = opendir(host);
        if (directory) {
            struct dirent *entry;
            while ((entry = readdir(directory))) {
                if (!strcasecmp(entry->d_name, parts[i])) {
                    snprintf(component, sizeof component, "%s", entry->d_name);
                    break;
                }
            }
            closedir(directory);
        }
        size_t used = strlen(host);
        if (snprintf(host + used, capacity - used, "/%s", component) >= (int)(capacity - used)) return 0;
    }
    return 1;
}

int s2_cs_overlay_prepare(const char *images, const char *game)
{
    char recipe[1200], target[1200], temporary[1200], host[1200];
    snprintf(recipe, sizeof recipe, "%s/castaway/TSData/Res/UI/.ui.package.delta", images);
    snprintf(target, sizeof target, "%s/castaway/TSData/Res/UI/ui.package", images);
    snprintf(temporary, sizeof temporary, "%s/castaway/TSData/Res/UI/.ui.package.new", images);
    FILE *patch = fopen(recipe, "rb");
    if (!patch) return errno == ENOENT; /* Older/Legacy-only resource archives. */
    FILE *source = NULL, *output = NULL;
    int ok = 0;
    uint8_t header[36], command[12], buffer[65536];
    struct stat st;
    if (fread(header, 1, sizeof header, patch) != sizeof header || memcmp(header, "S2DPF001", 8)) goto done;
    uint64_t source_size = delta_u64(header + 8), size = delta_u64(header + 20);
    uint32_t source_crc = delta_u32(header + 16), expected_crc = delta_u32(header + 28);
    uint32_t commands = delta_u32(header + 32);
    if (!source_size || source_size > INT32_MAX || !size || size > INT32_MAX || !commands || commands > 100000) goto done;
    output = fopen(target, "rb");
    if (output) {
        ok = !fstat(fileno(output), &st) && (uint64_t)st.st_size == size && delta_crc(output, NULL, size, expected_crc);
        fclose(output); output = NULL;
        if (ok) {
            void_log("[cs-overlay] cached UI package validated (%llu bytes)", (unsigned long long)size);
            goto done;
        }
    }
    if (!delta_source_path(game, host, sizeof host)) goto done;
    source = fopen(host, "rb");
    const zm_entry *zip = source ? NULL : s2_zip_find(host);
    if (source) {
        if (fstat(fileno(source), &st) || (uint64_t)st.st_size != source_size) goto done;
    } else if (!zip || zip->size != source_size) goto done;
    if (!delta_crc(source, zip, source_size, source_crc)) goto done;
    output = fopen(temporary, "wb");
    if (!output) goto done;
    uLong crc = crc32(0, NULL, 0);
    uint64_t written = 0;
    for (uint32_t i = 0; i < commands; ++i) {
        if (fread(command, 1, sizeof command, patch) != sizeof command) goto done;
        uint64_t at = delta_u64(command);
        uint32_t count = delta_u32(command + 8);
        if (!count || count > size - written ||
                (at != UINT64_MAX && (at > source_size || count > source_size - at))) goto done;
        for (uint32_t read = 0; read < count;) {
            size_t n = count - read < sizeof buffer ? count - read : sizeof buffer;
            if (at == UINT64_MAX) {
                if (fread(buffer, 1, n, patch) != n) goto done;
            } else if (!delta_source_read(source, zip, at + read, buffer, n)) goto done;
            if (fwrite(buffer, 1, n, output) != n) goto done;
            crc = crc32(crc, buffer, (uInt)n);
            read += (uint32_t)n;
        }
        written += count;
    }
    if (written != size || (uint32_t)crc != expected_crc || fgetc(patch) != EOF || ferror(patch)) goto done;
    if (fflush(output) || fsync(fileno(output))) goto done;
    int closed = fclose(output); output = NULL;
    if (closed || rename(temporary, target)) goto done;
    ok = 1;
    void_log("[cs-overlay] reconstructed UI package (%llu bytes) from %u original ranges/literals",
             (unsigned long long)size, commands);
done:
    if (output) fclose(output);
    if (source) fclose(source);
    fclose(patch);
    if (!ok) {
        unlink(temporary);
        void_log("[cs-overlay] UI reconstruction failed: missing, unsupported or damaged game data/recipe");
    }
    return ok;
}
