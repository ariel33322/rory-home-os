#define _GNU_SOURCE
#include "fb.h"
#include "../engine/rory.h"
#include <errno.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
enum { PAGES = 3, BAND = 8 };
static struct { int fd, pw, ph, line, pages, page, swap, turned; size_t size; uint8_t *mem; struct fb_var_screeninfo v; uint32_t *shadow[PAGES]; int a[PAGES], b[PAGES]; } F = { .fd = -1 };

#ifdef RORY_TEST /* en las pruebas un archivo hace de framebuffer de 480x960 con dos páginas */
static int fb_ioctl(int fd, unsigned long rq, void *arg) {
    if (rq == FBIOGET_VSCREENINFO) { struct fb_var_screeninfo *v = arg; memset(v, 0, sizeof *v); v->xres = v->xres_virtual = 480; v->yres = 960; v->yres_virtual = 1920; v->bits_per_pixel = 32; v->red.offset = 16; v->green.offset = 8; v->transp.offset = 24; v->red.length = v->green.length = v->blue.length = v->transp.length = 8; }
    else if (rq == FBIOGET_FSCREENINFO) { struct fb_fix_screeninfo *f = arg; memset(f, 0, sizeof *f); f->line_length = 1920; f->smem_len = 1920 * 1920; }
    else if (rq == FBIOPAN_DISPLAY) { uint32_t y = ((struct fb_var_screeninfo *)arg)->yoffset; return pwrite(fd, &y, 4, 1920 * 1920) == 4 ? 0 : -1; }
    return 0;
}
#else
#define fb_ioctl ioctl
#endif

int fb_is_open(void) { return F.fd >= 0; }
void fb_close(void) {
    if (F.mem) munmap(F.mem, F.size);
    if (F.fd >= 0) close(F.fd);
    for (int i = 0; i < PAGES; i++) free(F.shadow[i]);
    memset(&F, 0, sizeof F); F.fd = -1;
}
int fb_open(const char *dev) {
    fb_close();
    struct fb_fix_screeninfo fx;
    if ((F.fd = open(dev, O_RDWR | O_CLOEXEC)) < 0) { fprintf(stderr, "pantalla: %s: %s\n", dev, strerror(errno)); return -1; }
    if (fb_ioctl(F.fd, FBIOGET_VSCREENINFO, &F.v) || fb_ioctl(F.fd, FBIOGET_FSCREENINFO, &fx)) { fprintf(stderr, "pantalla: no responde: %s\n", strerror(errno)); goto bad; }
    F.pw = F.v.xres; F.ph = F.v.yres; F.turned = F.pw == RORY_H && F.ph == RORY_W;
    F.swap = F.v.red.offset == 0 && F.v.blue.offset == 16;
    if (F.v.bits_per_pixel != 32 || F.v.green.offset != 8 || !(F.swap || (F.v.red.offset == 16 && F.v.blue.offset == 0)) || !(F.turned || (F.pw == RORY_W && F.ph == RORY_H))) {
        fprintf(stderr, "pantalla: formato no previsto %dx%d, %u bits, rojo en %u\n", F.pw, F.ph, F.v.bits_per_pixel, F.v.red.offset); goto bad;
    }
    F.line = fx.line_length ? (int)fx.line_length : F.pw * 4;
    size_t page = (size_t)F.line * F.ph;
    F.pages = (int)(F.v.yres_virtual / F.v.yres); if (F.pages < 1) F.pages = 1; if (F.pages > PAGES) F.pages = PAGES;
    if (fx.smem_len) while (F.pages > 1 && page * F.pages > fx.smem_len) F.pages--;
    for (;; F.pages--) {
        F.size = page * F.pages; F.mem = mmap(NULL, F.size, PROT_READ | PROT_WRITE, MAP_SHARED, F.fd, 0);
        if (F.mem != MAP_FAILED) break;
        F.mem = NULL; if (F.pages == 1) { fprintf(stderr, "pantalla: mmap: %s\n", strerror(errno)); goto bad; }
    }
    F.page = (int)(F.v.yoffset / F.ph) % F.pages;
    for (int i = 0; i < F.pages; i++) { if (!(F.shadow[i] = malloc(RORY_W * RORY_H * 4))) goto bad; F.a[i] = -1; } /* -1: hay que escribirla entera */
    fb_ioctl(F.fd, FBIOBLANK, NULL); /* los núcleos que no lo necesitan responden EINVAL */
    fprintf(stderr, "pantalla: %dx%d, %d páginas, %d bytes por línea\n", F.pw, F.ph, F.pages, F.line);
    return 0;
bad: fb_close(); return -1;
}
static inline uint32_t conv(uint32_t c, int swap) { return 0xff000000 | (swap ? (c & 0xff00) | (c >> 16 & 255) | (c & 255) << 16 : c & 0xffffff); }
/* La memoria de la pantalla es lenta: cada fila se prepara en RAM y solo se escribe si cambió, de una vez. */
static void paint(int page, const uint32_t *px, int y0, int y1, int all) {
    uint8_t *mem = F.mem + (size_t)F.line * F.ph * page; uint32_t *sh = F.shadow[page];
    if (!F.turned) {
        for (int y = y0; y < y1; y++) {
            uint32_t row[RORY_W]; for (int x = 0; x < RORY_W; x++) row[x] = conv(px[y * RORY_W + x], F.swap);
            if (all || memcmp(row, sh + y * RORY_W, sizeof row)) { memcpy(sh + y * RORY_W, row, sizeof row); memcpy(mem + y * F.line, row, sizeof row); }
        }
        return;
    }
    /* columna x de la imagen = fila x del panel; fila y = columna 479-y. Se giran 8 columnas a la vez por la caché. */
    int n = y1 - y0, off = RORY_H - y1;
    for (int x = 0; x < RORY_W; x += BAND) {
        uint32_t t[BAND][RORY_H];
        for (int i = 0; i < n; i++) { const uint32_t *s = px + (size_t)(y1 - 1 - i) * RORY_W + x; for (int k = 0; k < BAND; k++) t[k][i] = conv(s[k], F.swap); }
        for (int k = 0; k < BAND; k++) {
            uint32_t *q = sh + (size_t)(x + k) * RORY_H + off;
            if (all || memcmp(t[k], q, n * 4)) { memcpy(q, t[k], n * 4); memcpy(mem + (size_t)(x + k) * F.line + off * 4, t[k], n * 4); }
        }
    }
}
int fb_show(const uint32_t *px, int y0, int y1) {
    if (F.fd < 0) return -1;
    for (int i = 0; i < F.pages; i++) if (F.a[i] >= 0) { if (F.a[i] == F.b[i]) { F.a[i] = y0; F.b[i] = y1; } else { if (y0 < F.a[i]) F.a[i] = y0; if (y1 > F.b[i]) F.b[i] = y1; } }
    int p = (F.page + 1) % F.pages;
    if (F.a[p] < 0) paint(p, px, 0, RORY_H, 1); else if (F.b[p] > F.a[p]) paint(p, px, F.a[p], F.b[p], 0);
    F.a[p] = F.b[p] = 0;
    struct fb_var_screeninfo v = F.v; v.xoffset = 0; v.yoffset = (uint32_t)(p * F.ph);
    if (F.pages > 1 && fb_ioctl(F.fd, FBIOPAN_DISPLAY, &v)) { fprintf(stderr, "pantalla: cambio de página: %s\n", strerror(errno)); return -1; }
    F.page = p; return 0;
}
