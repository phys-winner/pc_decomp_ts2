"""Execute the production session-log writer (android/host/log_queue.inc, included by core.c)."""
from pathlib import Path

from audio_probe import CLANG, compile_probe

ROOT = Path(__file__).resolve().parents[1]

SOURCE = r'''
#define LOG_QUEUE_TEST 1
#define LOG_FOPEN_MODE "wb"
#define LQ_SIZE 256u
#define LOG_WRITER_NS 2000000L
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <io.h>
#define write _write
#define fileno _fileno
#ifndef STDERR_FILENO
#define STDERR_FILENO 2
#endif
#include <windows.h>
typedef intptr_t ssize_t;
typedef SRWLOCK pthread_mutex_t;
typedef HANDLE pthread_t;
#define PTHREAD_MUTEX_INITIALIZER SRWLOCK_INIT
static int pthread_mutex_lock(pthread_mutex_t *m) { AcquireSRWLockExclusive(m); return 0; }
static int pthread_mutex_unlock(pthread_mutex_t *m) { ReleaseSRWLockExclusive(m); return 0; }
static int nanosleep(const struct timespec *req, struct timespec *rem)
{
    (void)rem;
    DWORD ms = (DWORD)(req->tv_sec * 1000 + req->tv_nsec / 1000000);
    if (!ms && req->tv_nsec) ms = 1;
    Sleep(ms);
    return 0;
}
static int fail_creates;
struct pack { void *(*fn)(void *); void *arg; };
static DWORD WINAPI thread_main(LPVOID p)
{
    struct pack *j = p;
    void *(*fn)(void *) = j->fn;
    void *arg = j->arg;
    free(j);
    fn(arg);
    return 0;
}
static int log_test_create(pthread_t *out, const void *attr, void *(*fn)(void *), void *arg)
{
    (void)attr;
    if (fail_creates) { errno = EAGAIN; return EAGAIN; }
    struct pack *j = malloc(sizeof *j);
    if (!j) return EAGAIN;
    j->fn = fn; j->arg = arg;
    HANDLE handle = CreateThread(NULL, 0, thread_main, j, 0, NULL);
    if (!handle) { free(j); errno = EAGAIN; return EAGAIN; }
    *out = handle;
    return 0;
}
static int pthread_detach(pthread_t thread) { CloseHandle(thread); return 0; }
static volatile LONG in_write;
static HANDLE gate;
static DWORD block_tid;
static int block_writes, eintr_left, zero_left, short_writes;
static ssize_t log_test_write(int fd, const void *buf, size_t n)
{
    /* Only the writer thread waits. The producer and the signal path must keep running. */
    if (block_writes && GetCurrentThreadId() == block_tid) {
        InterlockedIncrement(&in_write);
        WaitForSingleObject(gate, INFINITE);
    } else if (block_writes && !block_tid) {
        block_tid = GetCurrentThreadId();
        InterlockedIncrement(&in_write);
        WaitForSingleObject(gate, INFINITE);
    }
    if (eintr_left) { --eintr_left; errno = EINTR; return -1; }
    if (zero_left) { --zero_left; return 0; }
    if (short_writes && n > 1) n = 1;
    return _write(fd, buf, (unsigned)n);
}
#define LOG_IO_WRITE log_test_write
#define LOG_PTHREAD_CREATE log_test_create
static int log_in_signal;
#include "log_queue.inc"
static char *slurp(const char *path)
{
    FILE *f = fopen(path, "rb");
    assert(f);
    assert(!fseek(f, 0, SEEK_END));
    long n = ftell(f);
    assert(n >= 0);
    rewind(f);
    char *b = malloc((size_t)n + 1);
    assert(fread(b, 1, (size_t)n, f) == (size_t)n);
    b[n] = 0;
    fclose(f);
    return b;
}
static DWORD WINAPI second_log(LPVOID unused)
{
    (void)unused;
    void_log("two");
    return 0;
}
int main(void)
{
    char dir[MAX_PATH];
    GetTempPathA(MAX_PATH, dir);
    char path_a[MAX_PATH], path_b[MAX_PATH];
    snprintf(path_a, sizeof path_a, "%ss2log-%lu-a.txt", dir, GetCurrentProcessId());
    snprintf(path_b, sizeof path_b, "%ss2log-%lu-b.txt", dir, GetCurrentProcessId());
    gate = CreateEventA(NULL, 1, 0, NULL);
    fail_creates = 1;
    void_log_open(path_a);
    void_log("sync-line");
    char *text = slurp(path_a);
    assert(strcmp(text, "sync-line\n") == 0); /* create failed: the caller wrote it */
    free(text);
    fail_creates = 0;
    void_log("later");
    Sleep(50);
    void_log_flush();
    text = slurp(path_a);
    assert(strstr(text, "sync-line\n") && strstr(text, "later\n"));
    free(text);
    /* Rotation drains the old file before the new descriptor is published. */
    void_log("old-file");
    void_log_open(path_b);
    text = slurp(path_a);
    assert(strstr(text, "old-file\n"));
    free(text);
    void_log("new-file");
    void_log_flush();
    text = slurp(path_b);
    assert(strcmp(text, "new-file\n") == 0);
    free(text);
    /* A blocked write holds the I/O lock only. A second void_log still queues. */
    block_writes = 1;
    block_tid = 0;
    InterlockedExchange(&in_write, 0);
    ResetEvent(gate);
    void_log("one");
    while (!in_write) Sleep(1);
    HANDLE worker = CreateThread(NULL, 0, second_log, NULL, 0, NULL);
    assert(WaitForSingleObject(worker, 500) == WAIT_OBJECT_0);
    CloseHandle(worker);
    SetEvent(gate);
    block_writes = 0;
    void_log_flush();
    text = slurp(path_b);
    assert(strstr(text, "one\n") && strstr(text, "two\n"));
    free(text);
    eintr_left = 1;
    short_writes = 1;
    void_log("short-line");
    void_log_flush();
    short_writes = 0;
    zero_left = 1;
    void_log("after-zero");
    void_log_flush(); /* a 0-byte write returns; the line stays queued */
    zero_left = 0;
    void_log_flush();
    text = slurp(path_b);
    assert(strstr(text, "short-line\n") && strstr(text, "after-zero\n"));
    free(text);
    zero_left = 1000;
    void_log("dropped");
    void_log_flush(); /* no-progress writes return instead of spinning */
    zero_left = 0;
    void_log_flush();
    block_writes = 1;
    block_tid = 0;
    InterlockedExchange(&in_write, 0);
    ResetEvent(gate);
    void_log("HOLD");
    while (!in_write) Sleep(1);
    log_queue_test_as_signal("SIG");
    SetEvent(gate);
    block_writes = 0;
    void_log_flush();
    text = slurp(path_b);
    assert(strstr(text, "HOLD") && strstr(text, "SIG"));
    free(text);
    DeleteFileA(path_a);
    DeleteFileA(path_b);
    printf("PASS log writer: sync fallback, rotation, blocked sink, EINTR/short/zero, signal snapshot\n");
    return 0;
}
'''

def main():
    inc = (ROOT / "android/host/log_queue.inc").read_text(encoding="utf-8")
    compile_probe("log-queue", SOURCE, {"log_queue.inc": inc}, compiler_override=CLANG, extra_flags=(
        "/clang:--target=x86_64-pc-windows-msvc", "/clang:-Wno-unused-function",
        "/clang:-Wno-unused-variable"))

if __name__ == "__main__":
    main()
