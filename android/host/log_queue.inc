/* Session log queue included by android/host/core.c (and by tools/check_log_queue.py).
 * Source: BioShock b97d093. A FUSE write inside void_log held that port's machine for 172 ms.
 *
 * The queue lock covers the ring only. Disk writes run under a separate I/O lock, after the
 * queue lock is released. A guest void_log therefore does not wait on a slow write while the
 * ring still has room. It does wait on I/O when the ring is full, on void_log_flush, on
 * void_log_open (rotation drains the old file first), and when the writer thread cannot be
 * started (that line is written on the caller).
 *
 * Cursors are published with a seqlock plus __atomic 64-bit loads (ldrexd on ARM32, not a
 * plain 64-bit load, which can tear). A host signal copies a snapshot only when both sequence
 * reads match. It does not take either mutex. If the seqlock does not settle in eight tries,
 * the queued copy is skipped and the signal still writes its own line. write() may interleave
 * with the writer, so a queued line can appear twice. That path is best-effort. */
#ifndef S2_LOG_QUEUE_INC
#define S2_LOG_QUEUE_INC
#ifndef LQ_SIZE
#define LQ_SIZE (1u << 20)
#endif
#ifndef LOG_WRITER_NS
#define LOG_WRITER_NS 20000000L
#endif
#ifndef LOG_IO_WRITE
#define LOG_IO_WRITE write
#endif
#ifndef LOG_PTHREAD_CREATE
#define LOG_PTHREAD_CREATE pthread_create
#endif

static char lq_ring[LQ_SIZE];
static uint64_t lq_head, lq_tail;
static uint32_t lq_seq; /* even: stable; odd: a cursor store is in progress. Queue lock held. */
static pthread_mutex_t log_q = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t log_io = PTHREAD_MUTEX_INITIALIZER;
static FILE *log_file;
static int log_fd = -1;
static int log_writer_state; /* 0 stopped, 1 running, 2 starting */

static void lq_seq_begin(void)
{
    uint32_t s = __atomic_load_n(&lq_seq, __ATOMIC_RELAXED);
    __atomic_store_n(&lq_seq, s + 1u, __ATOMIC_RELEASE);
}

static void lq_seq_end(void)
{
    uint32_t s = __atomic_load_n(&lq_seq, __ATOMIC_RELAXED);
    __atomic_store_n(&lq_seq, s + 1u, __ATOMIC_RELEASE);
}

static uint64_t lq_queued(void)
{
    return __atomic_load_n(&lq_head, __ATOMIC_ACQUIRE) - __atomic_load_n(&lq_tail, __ATOMIC_ACQUIRE);
}

/* 1 when head/tail are one stable pair. 0: gave up, caller must not use a torn pair. */
static int lq_snapshot(uint64_t *head, uint64_t *tail)
{
    for (int attempt = 0; attempt < 8; ++attempt) {
        uint32_t before = __atomic_load_n(&lq_seq, __ATOMIC_ACQUIRE);
        if (before & 1u) continue;
        uint64_t h = __atomic_load_n(&lq_head, __ATOMIC_ACQUIRE);
        uint64_t t = __atomic_load_n(&lq_tail, __ATOMIC_ACQUIRE);
        uint32_t after = __atomic_load_n(&lq_seq, __ATOMIC_ACQUIRE);
        if (before == after && !(after & 1u)) { *head = h; *tail = t; return 1; }
    }
    return 0;
}

static void lq_copy(char *dst, size_t n)
{
    uint64_t tail = __atomic_load_n(&lq_tail, __ATOMIC_RELAXED);
    for (size_t i = 0; i < n; ++i) dst[i] = lq_ring[(tail + i) % LQ_SIZE];
}

static void lq_advance(size_t n)
{
    lq_seq_begin();
    __atomic_store_n(&lq_tail, __atomic_load_n(&lq_tail, __ATOMIC_RELAXED) + n, __ATOMIC_RELEASE);
    lq_seq_end();
}

/* Queue lock held. 1: queued. 0: does not fit (caller drains). No I/O. */
static int lq_push_line(const char *line, size_t length)
{
    if (length + 1 > LQ_SIZE) return 0;
    uint64_t head = __atomic_load_n(&lq_head, __ATOMIC_RELAXED);
    uint64_t tail = __atomic_load_n(&lq_tail, __ATOMIC_ACQUIRE);
    if (head + length + 1 - tail > LQ_SIZE) return 0;
    for (size_t i = 0; i <= length; ++i)
        lq_ring[(head + i) % LQ_SIZE] = i < length ? line[i] : '\n';
    lq_seq_begin();
    __atomic_store_n(&lq_head, head + length + 1, __ATOMIC_RELEASE);
    lq_seq_end();
    return 1;
}

/* Bytes actually accepted. EINTR is retried. n == 0 or a hard error stops; no spin. */
static size_t log_write_some(int fd, const char *data, size_t length)
{
    size_t done = 0;
    while (done < length) {
        ssize_t n = LOG_IO_WRITE(fd, data + done, length - done);
        if (n < 0) { if (errno == EINTR) continue; break; }
        if (n == 0) break;
        done += (size_t)n;
    }
    return done;
}

/* I/O lock held. Queue lock is not held across write(). A no-progress write leaves the
 * bytes queued and returns so the caller cannot spin. */
static void log_drain_io(void)
{
    for (;;) {
        char chunk[4096];
        pthread_mutex_lock(&log_q);
        uint64_t queued = lq_queued();
        if (!queued) { pthread_mutex_unlock(&log_q); return; }
        size_t n = queued > sizeof chunk ? sizeof chunk : (size_t)queued;
        lq_copy(chunk, n);
        pthread_mutex_unlock(&log_q);
        int fd = __atomic_load_n(&log_fd, __ATOMIC_ACQUIRE);
        size_t done = fd >= 0 ? log_write_some(fd, chunk, n) : n;
        if (!done) return;
        pthread_mutex_lock(&log_q);
        lq_advance(done);
        pthread_mutex_unlock(&log_q);
        if (done < n) return;
    }
}

static void *log_writer(void *unused)
{
    (void)unused;
    for (;;) {
        struct timespec delay = { 0, LOG_WRITER_NS };
        nanosleep(&delay, NULL);
        pthread_mutex_lock(&log_io);
        log_drain_io();
        pthread_mutex_unlock(&log_io);
    }
    return NULL;
}

/* 1: a writer will drain. 0: create failed (retry next line); caller writes this line. */
static int log_ensure_writer(void)
{
    int state = __atomic_load_n(&log_writer_state, __ATOMIC_ACQUIRE);
    if (state == 1) return 1;
    if (state == 2) return 0;
    int expected = 0;
    if (!__atomic_compare_exchange_n(&log_writer_state, &expected, 2, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return __atomic_load_n(&log_writer_state, __ATOMIC_ACQUIRE) == 1;
    pthread_t thread;
    if (LOG_PTHREAD_CREATE(&thread, NULL, log_writer, NULL)) {
        __atomic_store_n(&log_writer_state, 0, __ATOMIC_RELEASE);
        return 0;
    }
    pthread_detach(thread);
    __atomic_store_n(&log_writer_state, 1, __ATOMIC_RELEASE);
    return 1;
}

static void log_write_line_io(const char *line, size_t length)
{
    int fd = __atomic_load_n(&log_fd, __ATOMIC_ACQUIRE);
    if (fd < 0) return;
    log_write_some(fd, line, length);
    log_write_some(fd, "\n", 1);
}

static void log_signal_span(int fd, uint64_t from, uint64_t to)
{
    while (from < to) {
        size_t at = (size_t)(from % LQ_SIZE), n = (size_t)(to - from);
        if (n > LQ_SIZE - at) n = LQ_SIZE - at;
        size_t done = log_write_some(fd, lq_ring + at, n);
        if (done < n) return;
        from += n;
    }
}

static void log_va(const char *fmt, va_list ap)
{
    char line[2048];
    vsnprintf(line, sizeof line, fmt, ap);
    size_t length = strlen(line);
    if (__atomic_load_n(&log_in_signal, __ATOMIC_RELAXED)) {
        ssize_t ignored = write(STDERR_FILENO, line, length);
        ignored += write(STDERR_FILENO, "\n", 1);
        int fd = __atomic_load_n(&log_fd, __ATOMIC_ACQUIRE);
        if (fd >= 0) {
            uint64_t head, tail;
            if (lq_snapshot(&head, &tail) && head - tail <= LQ_SIZE)
                log_signal_span(fd, tail, head);
            log_write_some(fd, line, length);
            log_write_some(fd, "\n", 1);
        }
        (void)ignored;
        return;
    }
#ifndef __ANDROID__
    fprintf(stderr, "%s\n", line);
#endif
    if (__atomic_load_n(&log_fd, __ATOMIC_ACQUIRE) >= 0) {
        if (!log_ensure_writer()) {
            pthread_mutex_lock(&log_io);
            log_write_line_io(line, length);
            pthread_mutex_unlock(&log_io);
        } else {
            pthread_mutex_lock(&log_q);
            int queued = lq_push_line(line, length);
            pthread_mutex_unlock(&log_q);
            if (!queued) {
                pthread_mutex_lock(&log_io);
                log_drain_io();
                pthread_mutex_lock(&log_q);
                queued = lq_push_line(line, length);
                pthread_mutex_unlock(&log_q);
                if (!queued) log_write_line_io(line, length);
                pthread_mutex_unlock(&log_io);
            }
        }
    }
#ifdef __ANDROID__
    __android_log_write(ANDROID_LOG_INFO, "Sims2", line);
#endif
}

void void_log_open(const char *path)
{
    pthread_mutex_lock(&log_io);
    log_drain_io();
    __atomic_store_n(&log_fd, -1, __ATOMIC_RELEASE);
    if (log_file) fclose(log_file);
#ifndef LOG_FOPEN_MODE
#ifdef VOID_ANDROID_APP
#define LOG_FOPEN_MODE "a"
#else
#define LOG_FOPEN_MODE "w"
#endif
#endif
    log_file = path ? fopen(path, LOG_FOPEN_MODE) : NULL;
    if (log_file) setvbuf(log_file, NULL, _IONBF, 0);
    __atomic_store_n(&log_fd, log_file ? fileno(log_file) : -1, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&log_io);
}

void void_log(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    log_va(fmt, ap);
    va_end(ap);
}

void void_log_flush(void)
{
    if (__atomic_load_n(&log_in_signal, __ATOMIC_RELAXED)) return;
    pthread_mutex_lock(&log_io);
    fflush(stderr);
    log_drain_io();
    pthread_mutex_unlock(&log_io);
}

#ifdef LOG_QUEUE_TEST
void log_queue_test_as_signal(const char *fmt, ...)
{
    __atomic_store_n(&log_in_signal, 1, __ATOMIC_RELAXED);
    va_list ap;
    va_start(ap, fmt);
    log_va(fmt, ap);
    va_end(ap);
    __atomic_store_n(&log_in_signal, 0, __ATOMIC_RELAXED);
}
#endif
#endif
