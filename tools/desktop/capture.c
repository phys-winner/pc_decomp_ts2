#define _GNU_SOURCE
#include <EGL/egl.h>
#include <GLES3/gl3.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static EGLBoolean (*real_swap)(EGLDisplay, EGLSurface);
static pthread_once_t once_ctl = PTHREAD_ONCE_INIT;

static void resolve_swap(void) {
    real_swap = (EGLBoolean (*)(EGLDisplay, EGLSurface))dlsym(RTLD_NEXT, "eglSwapBuffers");
}

static void log_gl(const char *what, int *bad) {
    GLenum e;
    int n = 0;
    while (n < 32 && (e = glGetError()) != GL_NO_ERROR) {
        fprintf(stderr, "[desktop-shot] error: %s GL 0x%x\n", what, (unsigned)e);
        *bad = 1;
        n++;
    }
}

static int temp_path(const char *out, char *tmp, size_t ntmp) {
    const char *slash = strrchr(out, '/');
    size_t dlen = slash ? (size_t)(slash - out) : 0;
    int n;
    if (!out[0] || strlen(out) >= PATH_MAX || dlen >= PATH_MAX - 64)
        return -1;
    if (!slash)
        n = snprintf(tmp, ntmp, ".s2shot-%ld-XXXXXX", (long)getpid());
    else if (dlen == 0)
        n = snprintf(tmp, ntmp, "/.s2shot-%ld-XXXXXX", (long)getpid());
    else
        n = snprintf(tmp, ntmp, "%.*s/.s2shot-%ld-XXXXXX", (int)dlen, out, (long)getpid());
    return (n < 0 || (size_t)n >= ntmp) ? -1 : 0;
}

static int write_ppm(const char *out, const unsigned char *rgba, int w, int h) {
    char tmp[PATH_MAX];
    FILE *fp;
    unsigned char *line;
    int y, x;
    if (temp_path(out, tmp, sizeof tmp) != 0) {
        fprintf(stderr, "[desktop-shot] error: path length\n");
        return -1;
    }
    int fd = mkstemp(tmp);
    if (fd < 0) { fprintf(stderr, "[desktop-shot] error: mkstemp: %s\n", strerror(errno)); return -1; }
    fp = fdopen(fd, "wb");
    if (!fp) {
        fprintf(stderr, "[desktop-shot] error: fopen %s: %s\n", tmp, strerror(errno));
        close(fd); unlink(tmp);
        return -1;
    }
    line = (unsigned char *)malloc((size_t)w * 3u);
    if (!line || fprintf(fp, "P6\n%d %d\n255\n", w, h) < 0) {
        fprintf(stderr, "[desktop-shot] error: %s\n", line ? "header" : "malloc line");
        free(line);
        fclose(fp);
        unlink(tmp);
        return -1;
    }
    for (y = h - 1; y >= 0; y--) {
        const unsigned char *src = rgba + (size_t)y * (size_t)w * 4u;
        for (x = 0; x < w; x++) {
            line[x * 3 + 0] = src[x * 4 + 0];
            line[x * 3 + 1] = src[x * 4 + 1];
            line[x * 3 + 2] = src[x * 4 + 2];
        }
        if (fwrite(line, 3, (size_t)w, fp) != (size_t)w) {
            fprintf(stderr, "[desktop-shot] error: write %s: %s\n", tmp, strerror(errno));
            free(line);
            fclose(fp);
            unlink(tmp);
            return -1;
        }
    }
    free(line);
    if (fclose(fp) != 0) {
        fprintf(stderr, "[desktop-shot] error: fclose: %s\n", strerror(errno));
        unlink(tmp);
        return -1;
    }
    if (rename(tmp, out) != 0) {
        fprintf(stderr, "[desktop-shot] error: rename: %s\n", strerror(errno));
        unlink(tmp);
        return -1;
    }
    fprintf(stderr, "[desktop-shot] wrote %s %dx%d\n", out, w, h);
    return 0;
}

static void capture(EGLDisplay dpy, EGLSurface surface, const char *out) {
    EGLint w = 0, h = 0;
    GLint fbo = 0, rbuf = 0, default_rbuf = GL_BACK, pbo = 0, align = 4, row = 0, skip_x = 0, skip_y = 0;
    unsigned char *rgba;
    int bad = 0;
    size_t nbytes;
    if (!eglQuerySurface(dpy, surface, EGL_WIDTH, &w) ||
        !eglQuerySurface(dpy, surface, EGL_HEIGHT, &h)) {
        fprintf(stderr, "[desktop-shot] error: eglQuerySurface\n");
        return;
    }
    if (w < 1 || h < 1 || w > 8192 || h > 8192 ||
        (size_t)w > (SIZE_MAX / 4u) / (size_t)h) {
        fprintf(stderr, "[desktop-shot] error: size %dx%d\n", (int)w, (int)h);
        return;
    }
    nbytes = (size_t)w * (size_t)h * 4u;
    rgba = (unsigned char *)malloc(nbytes);
    if (!rgba) {
        fprintf(stderr, "[desktop-shot] error: malloc %zu\n", nbytes);
        return;
    }
    log_gl("pending", &bad);
    if (bad) { free(rgba); return; }
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &fbo);
    glGetIntegerv(GL_READ_BUFFER, &rbuf);
    glGetIntegerv(GL_PIXEL_PACK_BUFFER_BINDING, &pbo);
    glGetIntegerv(GL_PACK_ALIGNMENT, &align);
    glGetIntegerv(GL_PACK_ROW_LENGTH, &row);
    glGetIntegerv(GL_PACK_SKIP_PIXELS, &skip_x);
    glGetIntegerv(GL_PACK_SKIP_ROWS, &skip_y);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, 0);
    glGetIntegerv(GL_READ_BUFFER, &default_rbuf);
    glReadBuffer(GL_BACK);
    glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
    glPixelStorei(GL_PACK_ALIGNMENT, 1);
    glPixelStorei(GL_PACK_ROW_LENGTH, 0);
    glPixelStorei(GL_PACK_SKIP_PIXELS, 0);
    glPixelStorei(GL_PACK_SKIP_ROWS, 0);
    glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    glReadBuffer((GLenum)default_rbuf);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, (GLuint)fbo);
    glReadBuffer((GLenum)rbuf);
    glBindBuffer(GL_PIXEL_PACK_BUFFER, (GLuint)pbo);
    glPixelStorei(GL_PACK_ALIGNMENT, align);
    glPixelStorei(GL_PACK_ROW_LENGTH, row);
    glPixelStorei(GL_PACK_SKIP_PIXELS, skip_x);
    glPixelStorei(GL_PACK_SKIP_ROWS, skip_y);
    log_gl("readback", &bad);
    if (!bad) write_ppm(out, rgba, (int)w, (int)h);
    free(rgba);
}

EGLBoolean eglSwapBuffers(EGLDisplay dpy, EGLSurface surface) {
    const char *out, *req;
    pthread_once(&once_ctl, resolve_swap);
    if (!real_swap) {
        fprintf(stderr, "[desktop-shot] error: dlsym eglSwapBuffers\n");
        return EGL_FALSE;
    }
    out = getenv("S2_DESKTOP_SHOT");
    req = getenv("S2_DESKTOP_SHOT_REQUEST");
    if (out && out[0] && req && req[0]) {
        if (unlink(req) == 0) capture(dpy, surface, out);
        else if (errno != ENOENT)
            fprintf(stderr, "[desktop-shot] error: request unlink: %s\n", strerror(errno));
    }
    return real_swap(dpy, surface);
}
