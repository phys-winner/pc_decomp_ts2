#include "host.h"
#include "lifecycle_policy.h"
#include "readcache.h"
void s2_lifecycle_low_memory(void)
{
    size_t bytes=void_readcache_trim_clean();
    void_log("[lifecycle] memory pressure: released %zu clean file-cache bytes; dirty blocks retained",bytes);
}
/* One worker and one pending pass even if pause/resume cycles overlap a sync. */
static pthread_mutex_t pause_flush_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t pause_flush_cond = PTHREAD_COND_INITIALIZER;
static int pause_flush_started, pause_flush_pending;

static void *pause_flush_main(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&pause_flush_lock);
    for (;;) {
        while (!pause_flush_pending) pthread_cond_wait(&pause_flush_cond, &pause_flush_lock);
        pause_flush_pending = 0;
        pthread_mutex_unlock(&pause_flush_lock);
        void_files_flush_for_pause();
        pthread_mutex_lock(&pause_flush_lock);
    }
    return NULL;
}

void s2_lifecycle_pause_flush(void)
{
    int error = 0;
    pthread_mutex_lock(&pause_flush_lock);
    if (!pause_flush_started) {
        pthread_t worker;
        error = pthread_create(&worker, NULL, pause_flush_main, NULL);
        if (!error) {
            pthread_detach(worker);
            pause_flush_started = 1;
        }
    }
    pause_flush_pending = 1;
    pthread_cond_signal(&pause_flush_cond);
    pthread_mutex_unlock(&pause_flush_lock);
    if (error) void_log("[files] cannot start pause flush worker: %s", strerror(error));
}

