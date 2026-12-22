/* File blocks in memory for the game's small reads (readcache.c). */
#ifndef VOID_READCACHE_H
#define VOID_READCACHE_H

#include <stdint.h>
#include <sys/types.h>

/* Only these regenerable caches may use package write-back. Saved games,
 * arbitrary user packages and DBPF compaction files keep direct I/O. */
static inline int void_readcache_cas_path(const char *path, const char *root)
{
    if (!path || !root || !*root) return 0;
    while (*root && *path == *root) { ++path; ++root; }
    if (*root || *path != '/') return 0;
    ++path;
    static const char *const relative[] = {
        "Documents/EA Games/The Sims 2 Legacy/Thumbnails/CASThumbnails.package",
        "Documents/EA Games/The Sims 2/Thumbnails/CASThumbnails.package",
        "Documents/Electronic Arts/The Sims Castaway Stories/Thumbnails/CASThumbnails.package",
        "Documents/Electronic Arts/The Sims Pet Stories/Thumbnails/CASThumbnails.package",
        "Documents/Electronic Arts/The Sims Life Stories/Thumbnails/CASThumbnails.package"
    };
    for (unsigned n = 0; n < sizeof relative / sizeof relative[0]; ++n) {
        const char *a = path, *b = relative[n];
        for (;;) {
            unsigned x = (unsigned char)*a++, y = (unsigned char)*b++;
            if (x >= 'A' && x <= 'Z') x += 'a' - 'A';
            if (y >= 'A' && y <= 'Z') y += 'a' - 'A';
            if (x != y) break;
            if (!x) return 1;
        }
    }
    return 0;
}

/* The other four thumbnail caches of the profile: <root>/Documents/<publisher>/<game>/Thumbnails/<name>.
 * Like the CAS package they are rebuilt from TSData/Res/UserData/Thumbnails whenever the game
 * decides to (copied-shipped-data routine, e.g. sub_E1A042 in Pet Stories): one 2-8 KB
 * WriteFile plus one SetEndOfFile per shipped resource, 13,000 times, each a FUSE round
 * trip. They take the block write-back with the ordinary 64 KiB limit. A neighbourhood
 * (Documents/<publisher>/<game>/Neighborhoods/<N001>/...) is two levels deeper and has
 * other names, so no save can match. */
static inline int void_readcache_thumbnail_path(const char *path, const char *root)
{
    static const char *const names[] = {
        "CANHObjectsThumbnails.package", "BuildModeThumbnails.package", "ObjectThumbnails.package",
        "CASThumbnails.package", "DesignModeThumbnails.package"
    };
    if (!path || !root || !*root) return 0;
    while (*root && *path == *root) { ++path; ++root; }
    if (*root || *path != '/') return 0;
    ++path;
    const char *documents = "Documents/";
    while (*documents && *path == *documents) { ++path; ++documents; }
    if (*documents) return 0;
    const char *folder = path;                  /* <publisher>/<game>/: the third separator ends the game folder */
    for (unsigned slashes = 0; ; ++folder) {
        if (!*folder) return 0;
        if (*folder == '/' && ++slashes == 3) break;
    }
    static const char thumbnails[] = "/Thumbnails/";  /* 12 bytes ending with that separator */
    const char *t = folder - (sizeof thumbnails - 2);        /* it ends with that separator */
    if (t < path) return 0;
    for (unsigned i = 0; i < sizeof thumbnails - 1; ++i)
        if (t[i] != thumbnails[i]) return 0;
    const char *name = folder + 1;
    for (unsigned n = 0; n < sizeof names / sizeof names[0]; ++n) {
        const char *a = name, *b = names[n];
        for (;;) {
            unsigned x = (unsigned char)*a++, y = (unsigned char)*b++;
            if (x >= 'A' && x <= 'Z') x += 'a' - 'A';
            if (y >= 'A' && y <= 'Z') y += 'a' - 'A';
            if (x != y) break;
            if (!x) return 1;
        }
    }
    return 0;
}

uint64_t void_readcache_key(const char *host_path);
/* Bytes read at `offset`, -1 with errno, -2 when the cache does not take
 * this read (the caller reads the file itself), or -3 when `fd` is -1 (a
 * file not opened yet) and a block of the read is not in memory. */
ssize_t void_readcache_pread(int fd, uint64_t key, void *out, size_t size, off_t offset);
/* The file at the path (or with the key) changed: its cached blocks are stale. */
void void_readcache_changed(const char *host_path);
void void_readcache_changed_key(uint64_t key);
/* Forget every block (a rename can put another file under a cached path). */
void void_readcache_clear(void);
/* Memory pressure: free clean block storage; dirty bytes and writer descriptors
 * stay owned by the write-back cache. Safe without a guest or renderer lock. */
size_t void_readcache_trim_clean(void);
void void_readcache_stats(uint64_t *hits, uint64_t *misses);
void void_readcache_write_stats(uint64_t *writes, uint64_t *runs);

/* Write-back: small writes stay in the blocks until written back. */
int void_readcache_active(void);
/* `size` bytes written, -1 with errno, or -2 when the write is not cached
 * (the caller writes the file itself, after void_readcache_flush_key). */
ssize_t void_readcache_pwrite(int fd, uint64_t key, const char *host_path, const void *in, size_t size, off_t offset);
/* SetEndOfFile at `size`: 0 when the cache took it (a longer file, or the
 * same size), 1 when the caller changes the file itself (a shorter one,
 * after void_readcache_flush_key). */
int void_readcache_set_end(int fd, uint64_t key, const char *host_path, off_t size);
/* 1 and the file's size with its dirty blocks, or 0 when none are dirty. */
int void_readcache_size(uint64_t key, off_t *size);
/* Write the dirty blocks of a file, of the files in a folder, of all files. */
void void_readcache_flush_key(uint64_t key);
void void_readcache_flush_path(const char *host_path);
void void_readcache_flush_dir(const char *host_dir);
void void_readcache_flush_all(void);

#endif
