/* POSIX host. Interrupt the actual publisher after each storage operation,
 * including the first short write. The parent observes only disk state. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

static const char data_root[] = ".", dest[] = "N.package", payload[] = "complete template";
static int step, kill_at, inject, attempts, stop_at;
static int checkpoint(int result)
{
    if (++step == kill_at) raise(SIGKILL);
    if (step == stop_at) raise(SIGSTOP);
    return result;
}
static int copy_fd_contents(int in, int out, int direct)
{
    (void)in; (void)direct;
    /* Space for exactly one stage. */
    if (++attempts > 1) return ENOSPC;
    assert(write(out, payload, 3) == 3);
    checkpoint(0);
    if (inject == 1) return ENOSPC;
    assert(write(out, payload + 3, sizeof payload - 3) == sizeof payload - 3);
    return checkpoint(0);
}
static int sync_file_data(int fd, void *unused)
{
    (void)unused;
    assert(!fsync(fd));
    return checkpoint(inject == 2 ? ENOSPC : 0);
}
static int unsupported(int error)
{
    errno = error;
    return checkpoint(-1);
}
static int publish(const char *from, const char *to)
{
    if (inject == 3) return unsupported(ENOSPC);
    return checkpoint(rename(from, to));
}
#define open(...) checkpoint(open(__VA_ARGS__))
#define close(fd) checkpoint(close(fd))
#define flock(fd,op) checkpoint(flock(fd,op))
#define unlink(path) checkpoint(unlink(path))
#define lstat(p,s) checkpoint(lstat(p,s))
#define syscall(...) unsupported(ENOSYS)
#define link(a,b) unsupported(EPERM)
#define rename(a,b) publish(a,b)
/* PRODUCTION */
#undef open
#undef close
#undef flock
#undef unlink
#undef rename

static int attempt(void)
{
    attempts = step = 0;
    return neighborhood_copy(8, 1, dest, 1);
}
static int final_exists(void)
{
    int fd = open(dest, O_RDONLY);
    if (fd < 0) { assert(errno == ENOENT); return 0; }
    char data[64];
    assert(read(fd, data, sizeof data) == sizeof payload && !memcmp(data, payload, sizeof payload));
    close(fd);
    return 1;
}
int main(void)
{
    assert(!final_exists());
    for (inject = 1; inject <= 3; ++inject) assert(attempt() == ENOSPC && !final_exists());
    inject = 0;
    assert(!attempt() && attempts == 1 && final_exists());
    int steps = step;
    assert(unlink(dest) == 0);
    for (int n = 1; n <= steps; ++n) {
        pid_t pid = fork();
        assert(pid >= 0);
        if (!pid) { kill_at = n; attempt(); _exit(1); }
        int status;
        assert(waitpid(pid, &status, 0) == pid && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
        int published = final_exists();
        assert(attempt() == (published ? EEXIST : 0) && final_exists());
        assert(!unlink(dest));
    }
    /* Pause immediately after the final existence probe. The second writer
     * cannot reclaim the live stage, even when it also observed a cache miss. */
    pid_t writer = fork();
    assert(writer >= 0);
    if (!writer) { stop_at = steps - 2; _exit(attempt() != 0); }
    int status;
    assert(waitpid(writer, &status, WUNTRACED) == writer && WIFSTOPPED(status));
    int busy = attempt(), visible = final_exists();
    assert(!kill(writer, SIGCONT));
    assert(busy == EWOULDBLOCK && !visible);
    assert(waitpid(writer, &status, 0) == writer && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    assert(attempt() == EEXIST && final_exists() && !unlink(dest));
    for (int length = 0; length <= 3; ++length) {
        int fd = open(dest, O_WRONLY | O_CREAT | O_EXCL, 0600);
        assert(fd >= 0 && write(fd, "old", length) == length);
        close(fd);
        assert(attempt() == EEXIST);
        fd = open(dest, O_RDONLY);
        char data[64];
        assert(fd >= 0 && read(fd, data, sizeof data) == length && !memcmp(data, "old", length));
        close(fd);
        assert(!unlink(dest));
    }
    assert(!symlink("missing", dest) && attempt() == EEXIST && !unlink(dest));
    printf("PASS old storage: %d SIGKILL boundaries and retries, concurrent writer, ENOSPC, empty/nonempty files and dangling link\n", steps);
}
