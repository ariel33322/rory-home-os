/* rory-shell: Rory Home como interfaz del aparato. Corre sin privilegios, en un solo hilo, con la pantalla y el táctil que
 * rory-hw le entrega ya abiertos. Sincronización con Studio y enlace con las laptops: los mismos del complemento 0.3.0.
 * Parte de device/host.c del complemento, sin la API de TECHO5. */
#define _GNU_SOURCE
#include "engine/json.h"
#include "engine/rory.h"
#include "device/fb.h"
#include "device/sync.h"
#include "device/enlace.h"
#include "tactil.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
enum { MAX_MSG = 64 * 1024, PORT = 32650, HW = 3, FB = 4, TACTO = 5 };
static Rory *R;
static int volume = 40, brillo = 60, fase, despertar, pronto, puerto = PORT;
static char state[400], key[20], addr[40], peer[24], lap_luces[17], lap_tuya[17]; /* lap_luces: la laptop que maneja los aparatos si el Echo no tiene los suyos; lap_tuya: la que le está pasando la lista */
static int propios; /* aparatos que maneja el propio Echo (rory-tuya): mandan sobre los de cualquier laptop */
static double now, save_at, addr_at, reloj_at, cod_hasta, cod_otra; static char cod[9]; /* cod: código del panel web, a la vista mientras vale */
static char reloj_ult[6100]; /* último estado de rory-reloj, para la app del teléfono */
static struct { int n; double sum, max, show, desde; } perf;
static volatile sig_atomic_t quit;

static double ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
static void on_term(int s) { (void)s; quit = 1; }

/* ---------- archivos propios ---------- */
static int save(const char *name, const void *p, size_t n) { /* entero o nada, aunque se vaya la luz */
    char a[480], b[480]; snprintf(a, sizeof a, "%s/%s", state, name); snprintf(b, sizeof b, "%s/.%s.tmp", state, name);
    int fd = open(b, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600), ok = fd >= 0; const char *q = p;
    while (ok && n) { ssize_t w = write(fd, q, n); if (w < 0 && errno == EINTR) continue; if (w <= 0) ok = 0; else { q += w; n -= (size_t)w; } }
    if (fd >= 0) { if (ok && fsync(fd)) ok = 0; if (close(fd)) ok = 0; }
    if (ok && rename(b, a)) ok = 0;
    if (!ok) { fprintf(stderr, "no se pudo guardar %s: %s\n", name, strerror(errno)); unlink(b); }
    return ok ? 0 : -1;
}
static char *load(const char *name, size_t max, size_t *len) {
    char a[480]; snprintf(a, sizeof a, "%s/%s", state, name); FILE *f = fopen(a, "re"); if (!f) return NULL;
    char *p = malloc(max + 1); size_t n = p ? fread(p, 1, max + 1, f) : 0; fclose(f);
    if (!p || n > max) { free(p); return NULL; }
    p[n] = 0; if (len) *len = n;
    return p;
}
static void save_config(void) { const char *c = rory_config(R); save("diseno.json", c, strlen(c)); save_at = 0; }

/* ---------- rory-hw ---------- */
static void pide(const char *f, int n) { char b[64]; snprintf(b, sizeof b, f, n); if (send(HW, b, strlen(b), MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) quit = 2; }
static void aparato(void) { char b[96]; snprintf(b, sizeof b, "{\"aparato\":{\"visible\":true,\"volumen\":%.2f}}", volume / 100.); rory_data(R, b); }
static void find_address(void) {
    struct ifaddrs *l, *i; char ip[16] = ""; addr_at = now + 30000;
    if (getifaddrs(&l)) return;
    for (i = l; i; i = i->ifa_next) if (i->ifa_addr && i->ifa_addr->sa_family == AF_INET && (i->ifa_flags & IFF_UP) && !(i->ifa_flags & IFF_LOOPBACK) && (!*ip || !strcmp(i->ifa_name, "wlan0"))) inet_ntop(AF_INET, &((struct sockaddr_in *)i->ifa_addr)->sin_addr, ip, sizeof ip);
    freeifaddrs(l); if (*ip) snprintf(addr, sizeof addr, "%s:%d", ip, puerto); else *addr = 0;
}
static void system_data(void) {
    static char last[320]; Buf b = { 0 }; buf_f(&b, "{\"system\":{\"code\":"); buf_q(&b, key); buf_f(&b, ",\"address\":"); buf_q(&b, addr); buf_f(&b, ",\"peer\":"); buf_q(&b, peer); buf_f(&b, ",\"wifi\":%s,\"volume\":%d,\"brillo\":%d,\"fase\":%d,\"despertar\":%d}}", *addr ? "true" : "false", volume, brillo, fase, despertar);
    if (strcmp(last, b.p)) { snprintf(last, sizeof last, "%s", b.p); rory_data(R, b.p); }
    free(b.p);
}
/* ---------- aparatos de la casa (los maneja rory-tuya o, si no tiene ninguno, una laptop; aquí solo nombres y estados) ---------- */
static void a_hw(const char *antes, Buf *b) { /* un mensaje largo para rory-hw */
    char *m = malloc(b->n + 32); if (m) { int n = snprintf(m, b->n + 32, "%s %s", antes, b->p); if (n < 6000 && send(HW, m, (size_t)n, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) quit = 2; } free(m); free(b->p);
}
static void aparatos(const Json *l) { /* la lista, para rory-voz */
    Buf b = { 0 }; const Json *a = json_get(l, "items"); int n = 0; buf_f(&b, "{\"a\":[");
    for (const Json *k = a && a->t == 'a' ? a->kid : NULL; k && n < 32 && b.n < 5600; k = k->next, n++) {
        buf_f(&b, "%s{\"id\":", n ? "," : ""); buf_q(&b, json_str(k, "id", "")); buf_f(&b, ",\"n\":"); buf_q(&b, json_str(k, "name", "")); buf_f(&b, ",\"c\":"); buf_q(&b, json_str(k, "room", ""));
        buf_f(&b, ",\"luz\":%d,\"on\":%d,\"ok\":%d,\"b\":%d,\"cb\":%d,\"cc\":%d", strcmp(json_str(k, "kind", ""), "plug") != 0, json_bool(k, "on", 0), json_bool(k, "ok", 0), (int)json_num(k, "bri", 0), json_bool(k, "can_bri", 0), json_bool(k, "can_color", 0));
        int vs = (int)json_num(k, "vels", 0); if (vs > 0) buf_f(&b, ",\"v\":%d,\"vs\":%d", (int)json_num(k, "vel", 0), vs);
        buf_f(&b, "}");
    }
    buf_f(&b, "]}"); a_hw("aparatos", &b);
}
static void resultado(int n, int ok, const char *texto) { Buf b = { 0 }; buf_f(&b, "{\"n\":%d,\"ok\":%s,\"texto\":", n, ok ? "true" : "false"); buf_q(&b, texto); buf_f(&b, "}"); a_hw("resultado", &b); }
static void pide_luz(const Json *j, int voz) { /* del dedo o de la voz a quien los maneja, solo con los campos conocidos */
    int n = (int)json_num(j, "n", 0); if (!propios && !*lap_luces) { if (voz) resultado(n, 0, "los aparatos no están conectados"); return; }
    Buf b = { 0 }; buf_f(&b, "{\"m\":\"luz\",\"id\":"); buf_q(&b, json_str(j, "id", "")); if (voz) buf_f(&b, ",\"n\":%d", n); else buf_f(&b, ",\"toque\":1");
    int on = json_bool(j, "on", -1), bri = (int)json_num(j, "bri", -1), vel = (int)json_num(j, "vel", -1); const char *c = json_str(j, "color", "");
    if (on >= 0) buf_f(&b, ",\"on\":%s", on ? "true" : "false"); if (bri >= 0) buf_f(&b, ",\"bri\":%d", bri); if (vel >= 0) buf_f(&b, ",\"vel\":%d", vel); if (*c) { buf_f(&b, ",\"color\":"); buf_q(&b, c); }
    buf_f(&b, "}"); if (propios) a_hw("tuya", &b); else { enl_enviar(lap_luces, b.p); free(b.p); }
}
static void luces_propias(const Json *j, const char *json) { /* de rory-tuya */
    int antes = propios; propios = (int)json_num(j, "propios", 0); enl_propias(propios > 0);
    if (propios) { if (*lap_luces) { enl_enviar(lap_luces, "{\"m\":\"luces_propias\"}"); *lap_luces = 0; } rory_data(R, json); aparatos(json_get(j, "lights")); }
    else if (antes) { rory_data(R, "{\"lights\":{\"ok\":false}}"); aparatos(NULL); }
}
static void tuya_guardado(const Json *j) { /* a la laptop, si ya está bien guardado */
    char b[96]; snprintf(b, sizeof b, "{\"m\":\"tuya_res\",\"i\":%d,\"ok\":%s,\"fin\":%s}", (int)json_num(j, "i", 0), json_bool(j, "ok", 0) ? "true" : "false", json_bool(j, "fin", 0) ? "true" : "false"); if (*lap_tuya) enl_enviar(lap_tuya, b);
}
static int de_laptop(const char *lap, const Json *j, const char *json) { /* 1 si era de los aparatos; -1 si no se entiende */
    const char *m = json_str(j, "m", "");
    if (!strcmp(m, "tuya")) { /* la lista con claves: de paso hacia rory-tuya, sin guardarla ni mirarla */
        size_t n = strlen(json); char *t = n < 5900 ? malloc(n + 8) : NULL; if (!t) return -1;
        int k = snprintf(t, n + 8, "tuya %s", json); snprintf(lap_tuya, sizeof lap_tuya, "%s", lap); if (send(HW, t, (size_t)k, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) quit = 2; explicit_bzero(t, (size_t)k); free(t); return 1;
    }
    if (!strcmp(m, "sinluces")) { if (!strcmp(lap, lap_luces)) { *lap_luces = 0; rory_data(R, "{\"lights\":{\"ok\":false}}"); aparatos(NULL); } return 1; }
    if (!strcmp(m, "luces")) {
        for (const Json *k = j->kid; k; k = k->next) if (strcmp(k->k, "m") && strcmp(k->k, "lights")) return -1; /* nada más puede llegar al motor por aquí */
        if (json_get(j, "lights") && propios) return 1; /* ya los maneja el Echo */
        if (!json_get(j, "lights") || (*lap_luces && strcmp(lap, lap_luces))) return json_get(j, "lights") ? 1 : -1; /* manda una sola laptop: la primera */
        snprintf(lap_luces, sizeof lap_luces, "%s", lap); rory_data(R, json); aparatos(json_get(j, "lights")); return 1;
    }
    if (!strcmp(m, "luz_res")) { if (!strcmp(lap, lap_luces)) resultado((int)json_num(j, "n", 0), json_bool(j, "ok", 0), json_str(j, "texto", "")); return 1; }
    return 0;
}
/* ---------- YouTube: la imagen de rory-nav, con el video en su hueco (ver navegador/) ---------- */
#include "nav.h"
enum { NV_NO, NV_ABRE, NV_VE };
static struct { int fase, aqui, dedo, borde, ty, vol; const uint32_t *px; const NavVideo *v; size_t largo; uint32_t n, pag, hueco[4], *sale; double hasta, activo, prox, abre; } N; /* activo: último fotograma o toque */
static void nv_cierra(void) { if (N.px) munmap((void *)((uintptr_t)N.px & ~(uintptr_t)4095), N.largo); if (N.v) munmap((void *)N.v, sizeof *N.v); N.px = NULL; N.v = NULL; }
static int nv_abre(void) { /* los archivos se comprueban enteros antes de usarlos */
    const char *d = getenv("NAV_RUN") ? getenv("NAV_RUN") : "/run/rory/nav"; char f[200]; struct stat s; nv_cierra();
    if (!N.sale && !(N.sale = malloc(RORY_W * RORY_H * 4))) return -1;
    snprintf(f, sizeof f, "%s/Xvfb_screen0", d); int fd = open(f, O_RDONLY | O_CLOEXEC | O_NOFOLLOW); unsigned char h[100]; if (fd < 0) return -1;
#define BE(i) ((uint32_t)h[4 * (i)] << 24 | (uint32_t)h[4 * (i) + 1] << 16 | (uint32_t)h[4 * (i) + 2] << 8 | h[4 * (i) + 3])
    int ok = pread(fd, h, sizeof h, 0) == sizeof h && !fstat(fd, &s) && BE(4) == RORY_W && BE(5) == RORY_H && BE(12) == RORY_W * 4 && BE(11) == 32 && BE(0) < 4096 && BE(19) <= 4096;
    size_t o = ok ? BE(0) + BE(19) * 12 : 0; N.largo = o + RORY_W * RORY_H * 4; if (ok && (o & 3 || o > 65536 || s.st_size < (off_t)N.largo)) ok = 0;
    unsigned char *p = ok ? mmap(NULL, N.largo, PROT_READ, MAP_SHARED, fd, 0) : MAP_FAILED; close(fd); if (p == MAP_FAILED) return -1;
    if (o > 4095) { size_t q = o & ~(size_t)4095; munmap(p, q); p += q; o -= q; N.largo -= q; }
    N.px = (const uint32_t *)(p + o);
    snprintf(f, sizeof f, "%s/video", d); fd = open(f, O_RDONLY | O_CLOEXEC | O_NOFOLLOW); if (fd < 0) { nv_cierra(); return -1; }
    void *v = !fstat(fd, &s) && s.st_size >= (off_t)sizeof *N.v ? mmap(NULL, sizeof *N.v, PROT_READ, MAP_SHARED, fd, 0) : MAP_FAILED; close(fd); if (v == MAP_FAILED) { nv_cierra(); return -1; }
    N.v = v; N.n = 0; return 0;
}
static inline int oct(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }
#ifdef __ARM_NEON
#include <arm_neon.h>
#endif
static void nv_fila(const NavFoto *f, int y, uint32_t *s, int w) { /* una fila del video, de YUV 709 a color */
    const uint8_t *Y = f->y + y * NAV_VW, *U = f->u + y / 2 * (NAV_VW / 2), *V = f->v + y / 2 * (NAV_VW / 2);
    int x = 0;
#ifdef __ARM_NEON
    const int16x8_t v16 = vdupq_n_s16(16), v128 = vdupq_n_s16(128);
    const int32x4_t c128 = vdupq_n_s32(128);
    const uint8x8_t cero = vdup_n_u8(0);
    for (; x + 8 <= w; x += 8) {
        uint8x8_t y8 = vld1_u8(Y + x);
        uint32_t u4, v4; memcpy(&u4, U + (x >> 1), 4); memcpy(&v4, V + (x >> 1), 4);
        uint8x8_t u8 = vzip_u8(vreinterpret_u8_u32(vdup_n_u32(u4)), vreinterpret_u8_u32(vdup_n_u32(u4))).val[0];
        uint8x8_t v8 = vzip_u8(vreinterpret_u8_u32(vdup_n_u32(v4)), vreinterpret_u8_u32(vdup_n_u32(v4))).val[0];
        int16x8_t y16 = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(y8)), v16);
        int16x8_t d16 = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(u8)), v128);
        int16x8_t e16 = vsubq_s16(vreinterpretq_s16_u16(vmovl_u8(v8)), v128);
        int16x4_t d0 = vget_low_s16(d16), d1 = vget_high_s16(d16), e0 = vget_low_s16(e16), e1 = vget_high_s16(e16);
        int32x4_t c0 = vmlal_n_s16(c128, vget_low_s16(y16), 298), c1 = vmlal_n_s16(c128, vget_high_s16(y16), 298);
        int32x4_t r0 = vshrq_n_s32(vmlal_n_s16(c0, e0, 459), 8), r1 = vshrq_n_s32(vmlal_n_s16(c1, e1, 459), 8);
        int32x4_t g0 = vshrq_n_s32(vmlal_n_s16(vmlal_n_s16(c0, d0, -55), e0, -136), 8), g1 = vshrq_n_s32(vmlal_n_s16(vmlal_n_s16(c1, d1, -55), e1, -136), 8);
        int32x4_t b0 = vshrq_n_s32(vmlal_n_s16(c0, d0, 541), 8), b1 = vshrq_n_s32(vmlal_n_s16(c1, d1, 541), 8);
        uint8x8x4_t out;
        out.val[0] = vqmovun_s16(vcombine_s16(vqmovn_s32(b0), vqmovn_s32(b1)));
        out.val[1] = vqmovun_s16(vcombine_s16(vqmovn_s32(g0), vqmovn_s32(g1)));
        out.val[2] = vqmovun_s16(vcombine_s16(vqmovn_s32(r0), vqmovn_s32(r1)));
        out.val[3] = cero;
        vst4_u8((uint8_t *)(s + x), out);
    }
#endif
    for (; x < w; x++) { int c = 298 * (Y[x] - 16) + 128, d = U[x / 2] - 128, e = V[x / 2] - 128; s[x] = (uint32_t)oct((c + 459 * e) >> 8) << 16 | (uint32_t)oct((c - 55 * d - 136 * e) >> 8) << 8 | (uint32_t)oct((c + 541 * d) >> 8); }
}
static void nv_compone(void) {
    N.pag = atomic_load(&N.v->pagina); uint32_t n = atomic_load(&N.v->n); N.n = n; for (int i = 0; i < 4; i++) N.hueco[i] = atomic_load(&N.v->sitio[i]);
    int X = (int)atomic_load(&N.v->sitio[0]), Y = (int)atomic_load(&N.v->sitio[1]), w = (int)atomic_load(&N.v->sitio[2]), h = (int)atomic_load(&N.v->sitio[3]);
    const NavFoto *f = &N.v->f[n % NAV_FOTOS]; int fw = f->w, fh = f->h; /* se copian: el otro lado puede cambiarlos */
    if (!n || w < 8 || h < 8 || w > 4000 || h > 4000 || X < -4000 || X > 4000 || Y < -4000 || Y > 4000 || fw < 8 || fh < 8 || fw > NAV_VW || fh > NAV_VH) goto pagina;
    int vw = w, vh = (int)((long)w * fh / fw); if (vh > h) { vh = h; vw = (int)((long)h * fw / fh); } if (vw < 1 || vh < 1) goto pagina; /* entero dentro del hueco, con franjas negras */
    int vx = X + (w - vw) / 2, vy = Y + (h - vh) / 2, x0 = X < 0 ? 0 : X, x1 = X + w > RORY_W ? RORY_W : X + w, y0 = Y < 0 ? 0 : Y, y1 = Y + h > RORY_H ? RORY_H : Y + h; if (x0 >= x1 || y0 >= y1) goto pagina;
    static uint32_t fila[NAV_VW + 1], linea[RORY_W]; static uint16_t mapa[RORY_W]; int hecha = -1;
    for (int x = x0; x < x1; x++) mapa[x] = x < vx || x >= vx + vw ? NAV_VW : (uint16_t)((long)(x - vx) * fw / vw);
    fila[NAV_VW] = 0;
    memcpy(N.sale, N.px, y0 * RORY_W * 4);
    memcpy(N.sale + y1 * RORY_W, N.px + y1 * RORY_W, (RORY_H - y1) * RORY_W * 4);
    for (int y = y0; y < y1; y++) {
        int q = y < vy || y >= vy + vh ? -2 : (int)((long)(y - vy) * fh / vh);
        if (q != hecha) { hecha = q; if (q >= 0) { nv_fila(f, q, fila, fw); for (int x = x0; x < x1; x++) linea[x] = fila[mapa[x]]; } else memset(linea + x0, 0, (size_t)(x1 - x0) * 4); }
        uint32_t *s = N.sale + (size_t)y * RORY_W;
        const uint32_t *src = N.px + y * RORY_W;
        memcpy(s, src, x0 * 4);
        memcpy(s + x1, src + x1, (RORY_W - x1) * 4);
        for (int x = x0; x < x1;) {
#ifdef __ARM_NEON
            /* Ocho píxeles sin controles: escribir el video directamente. */
            if (x + 8 <= x1) {
                uint32x4_t a = vorrq_u32(vld1q_u32(src+x), vld1q_u32(src+x+4));
                uint32x2_t b2 = vorr_u32(vget_low_u32(a), vget_high_u32(a));
                if (!((vget_lane_u32(b2,0) | vget_lane_u32(b2,1)) & 0xfefcfc)) {
                    memcpy(s+x, linea+x, 32);
                    x += 8;
                    continue;
                }
            }
#endif
            int fin = x + 8 < x1 ? x + 8 : x1;
            for (; x < fin; x++) { uint32_t p = src[x]; if (!(p & 0xfefcfc)) { s[x] = linea[x]; continue; } /* hueco, también bajo una sombra negra */
            uint32_t r = p >> 16 & 255, g = p >> 8 & 255, b = p & 255, m = r > g ? r : g, k = 255 - (m > b ? m : b), v = linea[x]; /* botones y letras: lo oscuro deja ver el video, así el borde no queda negro */
            if (!k) s[x] = p; else s[x] = (r + (v >> 16 & 255) * k / 255) << 16 | (g + (v >> 8 & 255) * k / 255) << 8 | (b + (v & 255) * k / 255); }
    }
    }
    return;
pagina:
    memcpy(N.sale, N.px, RORY_W * RORY_H * 4);
}
static void nv_barra(int x0, int y0, int x1, int y1, uint32_t c) { for (int y = y0; y < y1; y++) for (int x = x0; x < x1; x++) N.sale[y * RORY_W + x] = c; }
static int suena_alarma(void) { return strstr(reloj_ult, "\"suena\":{") != NULL; }
static int nv_nuevo(void) { if (atomic_load(&N.v->n) != N.n || atomic_load(&N.v->pagina) != N.pag) return 1; for (int i = 0; i < 4; i++) if (atomic_load(&N.v->sitio[i]) != N.hueco[i]) return 1; return 0; } /* un fotograma, la página o el sitio del video */
static int nv_delante(void) { return N.fase == NV_VE && !suena_alarma(); } /* con una alarma sonando manda la interfaz: ahí están «Detener» y «Posponer» */
static void nv_entra(void) { if (N.fase != NV_ABRE) return; if (nv_abre()) { fprintf(stderr, "YouTube: no se puede ver su imagen\n"); rory_command(R, "toast:YouTube no se pudo mostrar"); N.fase = NV_NO; pide("nav cierra", 0); return; } N.fase = NV_VE; N.activo = now; N.prox = 0; N.aqui = 0; }
static void nv_sale(void) { if (N.fase == NV_NO) return; N.fase = NV_NO; nv_cierra(); rory_command(R, "home"); }
static int nv_pinta(void) { /* ms hasta la próxima */
    int vol = now < N.hasta; nv_compone();
    if (vol) { nv_barra(300, 440, 660, 456, 0x303030); nv_barra(304, 444, 304 + 352 * volume / 100, 452, 0xffffff); }
    if (fase) nv_barra(0, 0, RORY_W, 6, fase == 1 ? 0x35d07f : fase == 2 ? 0xe9a23b : 0x4fa8ff); /* Armidel escucha, piensa o habla */
    if (N.borde) nv_barra(400, 470, 560, 474, 0xb0b0b0);
    if (fb_show(N.sale, 0, RORY_H)) return -1;
    return vol && N.hasta - now < 250 ? (int)(N.hasta - now) + 1 : 250; /* lo nuevo se pinta en cuanto llega (nv_nuevo); esto es solo por si acaso, y para quitar el volumen a su hora */
}
static void nv_toque(int t, float x, float y) { /* subir el dedo desde el borde de abajo vuelve al inicio, como en el resto de la interfaz */
    char b[48]; N.activo = now; if (N.borde || y > 462) N.prox = 0; /* la rayita de abajo; lo demás lo pinta la página */
    if (!t) { N.dedo = 1; N.borde = y > 462; N.ty = (int)y; if (N.borde) return; }
    if (N.borde) { if (t == 1 && N.ty - y > 90) { N.borde = N.dedo = 0; pide("nav cierra", 0); } else if (t >= 2) N.borde = N.dedo = 0; return; }
    if (!N.dedo) return;
    if (t >= 2) N.dedo = 0;
    snprintf(b, sizeof b, "nav toque %d %d %d", t, (int)x, (int)y); if (send(HW, b, strlen(b), MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) quit = 2;
}
static void de_hw(void) {
    static char b[6100]; ssize_t n; int v;
    while ((n = recv(HW, b, sizeof b - 1, MSG_DONTWAIT)) > 0) {
        b[n] = 0;
        if (*b == '{') { if (!strncmp(b, "{\"reloj\":", 9)) { memcpy(reloj_ult, b, (size_t)n + 1); reloj_at = ms(); } if (!strncmp(b, "{\"zona\":", 8)) { Json *j = json_parse(b); const char *z = json_str(json_get(j, "zona"), "n", ""); char t[80]; if (*z) { snprintf(t, sizeof t, ":%s", z); setenv("TZ", t, 1); tzset(); } json_free(j); } rory_data(R, b); if (!strncmp(b, "{\"redes\"", 8)) addr_at = 0; } /* estado de las alarmas, del clima o de las redes */
        else if (!strncmp(b, "luces {", 7)) { Json *j = json_parse(b + 6); if (j) luces_propias(j, b + 6); json_free(j); }
        else if (!strncmp(b, "guardado {", 10)) { Json *j = json_parse(b + 9); if (j) tuya_guardado(j); json_free(j); }
        else if (!strncmp(b, "aparato {", 9)) { Json *j = json_parse(b + 8); if (j) pide_luz(j, 1); json_free(j); } /* lo pidió la voz */
        else if (sscanf(b, "volumen %d", &v) == 1) { volume = v; system_data(); aparato(); if (strstr(b, " tecla")) { if (N.fase == NV_VE) { N.hasta = ms() + 1500; N.prox = 0; } else rory_command(R, "osd:volumen"); } } /* con un botón: indicador de volumen */
        else if (sscanf(b, "brillo %d", &v) == 1) { brillo = v; system_data(); }
        else if (sscanf(b, "fase %d", &v) == 1) { fase = v; N.prox = 0; system_data(); }
        else if (sscanf(b, "despertar %d", &v) == 1 && (v == 0 || v == 2)) { despertar = v; if (!v) fase = 0; system_data(); } /* 2: escucha «Armidel»; 0: rory-voz no está */
        else if (!strcmp(b, "nav abre")) { if (N.fase == NV_NO) { N.fase = NV_ABRE; N.abre = now; rory_command(R, "toast:Abriendo YouTube…"); } }
        else if (!strcmp(b, "nav listo")) nv_entra();
        else if (!strcmp(b, "nav fuera")) nv_sale();
        else if (!strncmp(b, "nav no ", 7)) { char q[200]; snprintf(q, sizeof q, "toast:%.180s", b + 7); rory_command(R, q); }
        else if (!strcmp(b, "codigo")) explicit_bzero(cod, sizeof cod);
        else if (!strncmp(b, "codigo ", 7) && n == 15) { memcpy(cod, b + 7, 9); explicit_bzero(b, (size_t)n); cod_hasta = ms() + 180000; cod_otra = 0; }
        else if (sscanf(b, "silencio %d", &v) == 1) { /* micrófonos: estado aparte del volumen del altavoz */
            rory_data(R, v ? "{\"osd\":{\"microfono\":true}}" : "{\"osd\":{\"microfono\":false}}");
            if (strstr(b, " ahora")) rory_command(R, v ? "toast:Micrófonos cortados con el botón" : "toast:Micrófonos sin cortar");
        }
        pronto = 1;
    }
    if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) quit = 2;
}
static void toque(int t, float x, float y) { if (nv_delante() && N.aqui) { nv_toque(t, x, y); return; } rory_touch(R, t, x, y, now); pronto = 1; }
static void events(void) {
    const char *s;
    while ((s = rory_event(R))) {
        Json *j = json_parse(s); const char *ev = j ? json_str(j, "ev", "") : "";
        if (!strcmp(ev, "config")) save_at = now + 2000;
        else if (!strcmp(ev, "volume")) { volume = (int)json_num(j, "value", volume); pide("volumen %d", volume); aparato(); }
        else if (!strcmp(ev, "activar")) pide("activar", 0);
        else if (!strcmp(ev, "nav")) pide("nav abre", 0);
        else if (!strcmp(ev, "brillo")) { brillo = (int)json_num(j, "value", brillo); pide("brillo %d", brillo); }
        else if (!strcmp(ev, "reloj") || !strcmp(ev, "clima")) { char q[720]; int k = snprintf(q, sizeof q, "%s %s", ev, s); if (k < (int)sizeof q && send(HW, q, (size_t)k, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) quit = 2; }
        else if (!strcmp(ev, "wifi")) { char q[720]; int k = snprintf(q, sizeof q, "wifi %s", s); if (k < (int)sizeof q && send(HW, q, (size_t)k, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) quit = 2; explicit_bzero(q, sizeof q); explicit_bzero((char *)s, strlen(s)); } /* puede llevar la contraseña */
        else if (!strcmp(ev, "light")) pide_luz(j, 0);
        else if (!strcmp(ev, "media")) { const char *q = json_str(j, "op", ""); pide(!strcmp(q, "prev") ? "media prev" : !strcmp(q, "next") ? "media next" : "media toggle", 0); }
        else if (!strcmp(ev, "exit")) pide("recuperacion", 0);
        else if (!strcmp(ev, "avisos_cfg")) { const char *c = rory_avisos(R); save("avisos.json", c, strlen(c)); }
        else if (!strcmp(ev, "aviso_sonido")) { const char *q = json_str(j, "nombre", "chime"); pide(!strcmp(q, "done") ? "sonido done" : !strcmp(q, "error") ? "sonido error" : "sonido chime", 0); }
        else if (!strcmp(ev, "registro")) enl_registro(json_str(j, "op", ""), now);
        else if (!strcmp(ev, "laptop_quitar")) enl_quitar(json_str(j, "id", ""));
        else if (!strcmp(ev, "aviso_leido") || !strcmp(ev, "avisos_leidos") || !strcmp(ev, "avisos_recibidos")) {
            char b[96]; int uno = !strcmp(ev, "aviso_leido"), todos = !strcmp(ev, "avisos_leidos");
            snprintf(b, sizeof b, uno ? "{\"m\":\"leido\",\"id\":%.0f}" : todos ? "{\"m\":\"leido\",\"hasta\":%.0f}" : "{\"m\":\"recibido\",\"rev\":%.0f}", json_num(j, uno ? "id" : todos ? "hasta" : "rev", 0)); enl_enviar(json_str(j, "lap", ""), b);
        }
        json_free(j); /* el asistente llegará con el puente de la laptop */
    }
}

/* ---------- sincronización ---------- */
static const char *cfg_get(void) { return rory_config(R); }
static int cfg_put(const char *json, const char *ip) {
    if (*json != '{' || rory_set_config(R, json)) return -1;
    (void)ip; time_t t = time(NULL); struct tm tm; localtime_r(&t, &tm); strftime(peer, sizeof peer, "%H:%M", &tm); system_data(); save_config(); return 0;
}
static int wall_put(const void *px) { if (save("fondo.raw", px, WALL_BYTES)) return -1; rory_wallpaper(R, px); return 0; }

static const char *av_get(void) { static Buf b; b.n = 0; buf_f(&b, "{\"cfg\":%s,\"laptops\":", rory_avisos(R)); enl_lista(&b); buf_f(&b, "}"); return b.p; }
static int av_put(const char *json) { if (*json != '{' || rory_set_avisos(R, json)) return -1; const char *c = rory_avisos(R); return save("avisos.json", c, strlen(c)); }

/* ---------- mando: lo que la app del teléfono puede ver y pedir ---------- */
static const char *ma_get(void) { /* «reloj» es la respuesta de rory-reloj tal cual; «hace», los segundos que tiene */
    static Buf b; size_t n = strlen(reloj_ult); b.n = 0;
    buf_f(&b, "{\"version\":\"%s\",\"volumen\":%d,\"brillo\":%d,\"voz\":%s,\"hace\":%.1f", RORY_VERSION, volume, brillo, despertar ? "true" : "false", n ? (ms() - reloj_at) / 1000 : 0);
    if (n > 2) buf_f(&b, ",%.*s", (int)n - 2, reloj_ult + 1); /* sin las llaves de fuera */
    buf_f(&b, "}"); return b.p;
}
static int ma_put(const char *json) { /* lista cerrada; los valores los ajusta quien los recibe */
    static const char *RELOJ[] = { "alarma", "alarma_on", "alarma_quitar", "temp", "temp_pausa", "temp_mas", "temp_quitar", "parar", "posponer", "ajustes", "vistas" };
    if (*json != '{') return -1;
    Json *j = json_parse(json); if (!j) return -1;
    const char *op = json_str(j, "op", ""); double v = json_num(j, "v", -1); int e = -1;
    if (!strcmp(op, "volumen") && v >= 0 && v <= 100) { volume = (int)v; pide("volumen %d", volume); aparato(); system_data(); e = 0; }
    else if (!strcmp(op, "brillo") && v >= 5 && v <= 100) { brillo = (int)v; pide("brillo %d", brillo); system_data(); e = 0; }
    else for (size_t i = 0; i < sizeof RELOJ / sizeof *RELOJ; i++) if (!strcmp(op, RELOJ[i])) {
        char q[720]; int k = snprintf(q, sizeof q, "reloj %s", json);
        if (k < (int)sizeof q) { if (send(HW, q, (size_t)k, MSG_DONTWAIT | MSG_NOSIGNAL) == k) e = 0; else if (errno != EAGAIN) quit = 2; }
        break;
    }
    json_free(j); pronto = 1; return e;
}

/* ---------- enlace con las laptops ---------- */
static void laptops(void) { Buf b = { 0 }; buf_f(&b, "{\"laptops\":"); enl_lista(&b); buf_f(&b, "}"); rory_data(R, b.p); free(b.p); }
static int enl_mensaje(const char *lap, const char *json) {
    pronto = 1; Json *j = json_parse(json); int e = j ? de_laptop(lap, j, json) : 0; json_free(j); return e ? e > 0 ? 0 : -1 : rory_avisos_mensaje(R, lap, json, now);
}
static void enl_estado(const char *e, const char *c, const char *n) {
#ifdef RORY_TEST /* solo en la variante de prueba: el código no se escribe nunca en el registro del Echo */
    if (*c) fprintf(stderr, "prueba: código %s\n", c); else fprintf(stderr, "prueba: registro %s\n", e);
#endif
    Buf b = { 0 }; buf_f(&b, "{\"registro\":{\"estado\":\"%s\",\"codigo\":\"%s\",\"nombre\":", e, c); buf_q(&b, n); buf_f(&b, "}}"); rory_data(R, b.p); free(b.p); pronto = 1; }
static int enl_guardar(const char *json, size_t n) { return save("laptops.json", json, n); }

int main(void) {
    const char *st = getenv("RORY_CASA"), *p = getenv("RORY_PORT"), *assets = getenv("RORY_ASSETS");
    setvbuf(stderr, NULL, _IOLBF, 0); if (!st) { fprintf(stderr, "rory-shell lo inicia rory-hw\n"); return 2; }
    snprintf(state, sizeof state, "%s", st); now = ms(); if (p) puerto = atoi(p);
    struct sigaction sa = { .sa_handler = on_term }; sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL); signal(SIGPIPE, SIG_IGN);
    if (!(R = rory_new(assets ? assets : "/usr/share/rory"))) { fprintf(stderr, "el motor no arrancó (¿faltan las fuentes?)\n"); return 1; }
    size_t n; char *f;
    if ((f = load("diseno.json", MAX_MSG, NULL))) { if (rory_set_config(R, f)) fprintf(stderr, "diseño guardado ilegible: se usa el original\n"); free(f); }
    if ((f = load("fondo.raw", WALL_BYTES, &n))) { if (n == WALL_BYTES) rory_wallpaper(R, (void *)f); free(f); }
    if ((f = load("clave", 19, NULL)) && key_ok(f)) snprintf(key, sizeof key, "%s", f); else { key_new(key); save("clave", key, strlen(key)); }
    free(f);
    if ((f = load("avisos.json", MAX_MSG, NULL))) { rory_set_avisos(R, f); free(f); }
    aparato(); f = load("laptops.json", MAX_MSG, &n); enl_iniciar(f, &(EnlOps){ laptops, enl_mensaje, enl_estado, enl_guardar, sync_fallo }); if (f) explicit_bzero(f, n); free(f); laptops();
    if (fb_open("fd:4")) return 1;
    close(FB); int tacto = !tactil_iniciar(TACTO); if (!tacto) fprintf(stderr, "sin táctil\n");
    if (sync_start(puerto, key, &(SyncOps){ cfg_get, cfg_put, wall_put, av_get, av_put, ma_get, ma_put, enl_acepta })) fprintf(stderr, "Rory Home sigue sin sincronización\n");
    aparatos(NULL); de_hw(); find_address(); system_data(); fprintf(stderr, "Rory Home en marcha\n");
    double next = 0, vivo = 0; int malas = 0; perf.desde = now;
    while (!quit) {
        struct pollfd pf[2 + SYNC_FDS + ENL_FDS] = { { HW, POLLIN, 0 }, { tacto ? TACTO : -1, POLLIN, 0 } }; int k = sync_fds(pf + 2), q = enl_fds(pf + 2 + k); double wait = next - ms();
        if (poll(pf, (nfds_t)(2 + k + q), wait < 0 ? 0 : (int)wait + 1) < 0 && errno != EINTR) break;
        now = ms();
        if (pf[0].revents) de_hw();
        if (pf[1].revents && tactil_leer(toque)) { fprintf(stderr, "táctil perdido\n"); tacto = 0; rory_touch(R, 3, 0, 0, now); }
        enl_run(pf + 2 + k, q, now); sync_run(pf + 2, k, now); if (pronto) next = pronto = 0;
        if (*cod && now >= cod_hasta) explicit_bzero(cod, sizeof cod);
        if (*cod && now >= cod_otra) { char q[60]; snprintf(q, sizeof q, "toast:Código del panel: %.4s %s", cod, cod + 4); rory_command(R, q); cod_otra = now + 1900; next = 0; }
        if (now >= next && !quit) {
            if (nv_delante()) {
                N.aqui = 1;
                int nuevo = nv_nuevo(); if (now >= N.prox || nuevo) {
                    if (nuevo) N.activo = now;
                    int w = nv_pinta(); if (w < 0) { if (++malas > 5) return 1; w = 100; } else malas = 0;
                    N.prox = now + w;
                }
                next = ms() + (now - N.activo < 1000 ? 8 : 30); /* se mira a menudo si hay fotograma nuevo; pintar, solo entonces */
            } else {
                int y0, y1, drew = rory_tick(R, now, (double)time(NULL), &y0, &y1); double t = ms();
                if (N.aqui) { N.aqui = 0; drew = 1; y0 = 0; y1 = RORY_H; } /* de vuelta: la interfaz entera */
                if (drew && fb_show(rory_pixels(R), y0, y1)) { if (++malas > 5) { fprintf(stderr, "la pantalla no acepta imágenes\n"); return 1; } } else if (drew) malas = 0;
                if (drew) { double e = ms(); perf.n++; perf.sum += e - now; perf.show += e - t; if (e - now > perf.max) perf.max = e - now; }
                int w = rory_wait(R); next = now + (w ? w : 16);
            }
        }
        events();
        if (now >= vivo) { pide("vivo", 0); vivo = now + 2000; } /* solo se llega aquí si el bucle entero funciona */
        if (save_at && now >= save_at) save_config();
        if (now >= addr_at) { find_address(); system_data(); }
        if (now - perf.desde > 600000) { if (perf.n) fprintf(stderr, "10 min: %d fotogramas, media %.1f ms (%.1f en mostrarlos), máximo %.1f ms\n", perf.n, perf.sum / perf.n, perf.show / perf.n, perf.max); memset(&perf, 0, sizeof perf); perf.desde = now; }
    }
    if (save_at) save_config();
    fb_close(); enl_cerrar(); rory_free(R); return quit == 1 ? 0 : 1;
}
