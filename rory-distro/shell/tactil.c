#include "tactil.h"
#include <errno.h>
#include <linux/input.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
enum { DEDOS = 16 };
static struct { int fd, w, h, ox, oy, n, cual, id[DEDOS], x[DEDOS], y[DEDOS], no[DEDOS], perdido; float lx, ly; } T = { .fd = -1 };

static void resincroniza(void) { /* tras SYN_DROPPED o al empezar: lo que dice el núcleo, no lo que creíamos */
    struct { __u32 c; __s32 v[DEDOS]; } q; struct input_absinfo a;
    int *d[3] = { T.id, T.x, T.y }, c[3] = { ABS_MT_TRACKING_ID, ABS_MT_POSITION_X, ABS_MT_POSITION_Y };
    for (int k = 0; k < 3; k++) { memset(&q, 0xff, sizeof q); q.c = (__u32)c[k]; if (ioctl(T.fd, EVIOCGMTSLOTS(sizeof q), &q) >= 0) memcpy(d[k], q.v, sizeof q.v); }
    if (!ioctl(T.fd, EVIOCGABS(ABS_MT_SLOT), &a) && a.value >= 0 && a.value < DEDOS) T.n = a.value;
}
int tactil_iniciar(int fd) {
    struct input_absinfo x, y; memset(T.id, 0xff, sizeof T.id); T.fd = fd; T.cual = -1;
    if (ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &x) || ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &y)) { T.fd = -1; return -1; }
    T.ox = x.minimum; T.oy = y.minimum; T.w = x.maximum - x.minimum; T.h = y.maximum - y.minimum;
    if (T.w <= 1) T.w = 480;
    if (T.h <= 1) T.h = 960;
    resincroniza(); for (int i = 0; i < DEDOS; i++) T.id[i] = -1; /* un dedo que ya estaba puesto no cuenta */
    return 0;
}
static void marco(int i) {
    float u = (float)(T.x[i] - T.ox) / (float)T.w, v = (float)(T.y[i] - T.oy) / (float)T.h;
    if (T.w > T.h) { T.lx = u * 960; T.ly = v * 480; } else { T.lx = v * 960; T.ly = (1 - u) * 480; } /* vertical: un cuarto de vuelta */
    T.lx = T.lx < 0 ? 0 : T.lx > 959 ? 959 : T.lx; T.ly = T.ly < 0 ? 0 : T.ly > 479 ? 479 : T.ly;
}
int tactil_leer(void (*f)(int, float, float)) {
    struct input_event e[64]; ssize_t n;
    while ((n = read(T.fd, e, sizeof e)) > 0) for (int i = 0; i < (int)(n / (ssize_t)sizeof *e); i++) {
        int c = e[i].code, v = e[i].value;
        if (e[i].type == EV_SYN && c == SYN_DROPPED) T.perdido = 1;
        else if (e[i].type == EV_SYN && c == SYN_REPORT) {
            if (T.perdido) { T.perdido = 0; resincroniza(); if (T.cual >= 0) { T.cual = -1; f(3, T.lx, T.ly); } for (int k = 0; k < DEDOS; k++) T.id[k] = -1; continue; }
            if (T.cual >= 0) {
                if (T.id[T.cual] < 0) { T.cual = -1; f(2, T.lx, T.ly); } else { float x = T.lx, y = T.ly; marco(T.cual); if (x != T.lx || y != T.ly) f(1, T.lx, T.ly); }
            }
            if (T.cual < 0) for (int k = 0; k < DEDOS; k++) if (T.id[k] >= 0 && !T.no[k]) { T.cual = k; marco(k); f(0, T.lx, T.ly); break; }
        } else if (e[i].type == EV_ABS && !T.perdido) {
            if (c == ABS_MT_SLOT) T.n = v; else if (T.n >= 0 && T.n < DEDOS) { if (c == ABS_MT_TRACKING_ID) { T.id[T.n] = v; T.no[T.n] = v >= 0 && T.cual >= 0; /* un segundo dedo se ignora hasta que se levanta */ } else if (c == ABS_MT_POSITION_X) T.x[T.n] = v; else if (c == ABS_MT_POSITION_Y) T.y[T.n] = v; }
        }
    }
    return n < 0 && (errno == EAGAIN || errno == EINTR) ? 0 : -1;
}
