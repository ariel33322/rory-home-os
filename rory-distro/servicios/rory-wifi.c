/* rory-wifi INTERFAZ CARPETA_WPA ARCHIVO: busca redes, une el aparato a una o la olvida. Lo lanza rory-hw, una petición cada vez.
 *
 * La petición llega por la entrada en JSON (la contraseña nunca va en los argumentos ni en el registro) y la respuesta sale en una
 * línea. Habla directamente con wpa_supplicant. Una red nueva solo se guarda cuando ya conectó; si no conecta, vuelve a la de antes. */
#define _GNU_SOURCE
#include "engine/json.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#define CAMBIO "/run/rory/wifi.cambio" /* lo mira «red»: hay que pedir la dirección otra vez */
enum { MAXR = 20, MAXG = 64, ARCH = 64 * 1024 };
typedef struct { unsigned char b[32]; int n; } Id;
typedef struct { Id id; int senal, seg, guardada, actual; } Red; /* seg: 0 abierta, 1 con contraseña, 2 no compatible */
static Red L[MAXR]; static int nl;
static Id G[MAXG]; static int ng; /* las guardadas en el archivo */
static int S = -1, escaneo, mala, sin_red, apreton; static char yo[64];
static const char *itf, *archivo;

static double ya(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static int igual(const Id *a, const Id *b) { return a->n == b->n && !memcmp(a->b, b->b, (size_t)a->n); }
static int hx(int c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 87 : c >= 'A' && c <= 'F' ? c - 55 : -1; }
static int de_hex(const char *s, size_t n, Id *o) { if (!n || n % 2 || n > 64) return 0; for (size_t i = 0; i < n; i += 2) { int a = hx(s[i]), b = hx(s[i + 1]); if (a < 0 || b < 0) return 0; o->b[i / 2] = (unsigned char)(a << 4 | b); } o->n = (int)n / 2; return 1; }
static void a_hex(const Id *d, char *o) { for (int i = 0; i < d->n; i++) sprintf(o + 2 * i, "%02x", d->b[i]); o[2 * d->n] = 0; }
static int de_texto(const char *s, size_t n, Id *o) { /* como escribe los nombres wpa_supplicant: \" \\ \e \n \r \t \xNN */
    o->n = 0;
    for (size_t i = 0; i < n; i++) {
        int c = (unsigned char)s[i];
        if (c == '\\' && i + 1 < n) {
            c = (unsigned char)s[++i];
            if (c == 'x' && i + 2 < n && hx(s[i + 1]) >= 0 && hx(s[i + 2]) >= 0) { c = hx(s[i + 1]) << 4 | hx(s[i + 2]); i += 2; }
            else c = c == 'n' ? '\n' : c == 'r' ? '\r' : c == 't' ? '\t' : c == 'e' ? 27 : c;
        }
        if (o->n == 32) return 0;
        o->b[o->n++] = (unsigned char)c;
    }
    return o->n > 0;
}
static int oculta(const Id *d) { for (int i = 0; i < d->n; i++) if (d->b[i]) return 0; return 1; }
static void nombre(const Id *d, char *o) { /* para la pantalla: UTF-8 válido y sin controles */
    int k = 0;
    for (int i = 0; i < d->n;) {
        unsigned c = d->b[i]; int m = c < 0x80 ? 1 : c >= 0xc2 && c < 0xe0 ? 2 : c >= 0xe0 && c < 0xf0 ? 3 : c >= 0xf0 && c < 0xf5 ? 4 : 0, bien = m && i + m <= d->n && c >= 32 && c != 127;
        for (int q = 1; bien && q < m; q++) if ((d->b[i + q] & 0xc0) != 0x80) bien = 0;
        if (bien && ((c == 0xe0 && d->b[i + 1] < 0xa0) || (c == 0xed && d->b[i + 1] > 0x9f) || (c == 0xf0 && d->b[i + 1] < 0x90) || (c == 0xf4 && d->b[i + 1] > 0x8f) || (c == 0xc2 && d->b[i + 1] < 0xa0))) bien = 0;
        if (bien) { memcpy(o + k, d->b + i, (size_t)m); k += m; i += m; } else { o[k++] = '?'; i++; }
    }
    o[k] = 0;
}

/* ---------- wpa_supplicant ---------- */
static void suceso(const char *m) {
    int id; const char *p;
    if (strstr(m, "CTRL-EVENT-SCAN-RESULTS")) escaneo = 1; else if (strstr(m, "CTRL-EVENT-SCAN-FAILED")) escaneo = -1;
    else if (strstr(m, "CTRL-EVENT-NETWORK-NOT-FOUND")) sin_red++;
    else if ((p = strstr(m, "CTRL-EVENT-SSID-TEMP-DISABLED id=")) && sscanf(p + 33, "%d", &id) == 1 && (p = strrchr(m, '=')) && !strncmp(p, "=WRONG_KEY", 10)) mala = id;
}
static int recibe(char *o, size_t n, int ms) { /* 1 respuesta, 0 suceso, -1 nada */
    struct pollfd p = { S, POLLIN, 0 }; if (poll(&p, 1, ms) <= 0) return -1;
    ssize_t k = recv(S, o, n - 1, 0); if (k < 0) return -1;
    o[k] = 0; if (*o == '<') { suceso(o); return 0; } return 1;
}
static int pide(char *o, size_t n, const char *c) {
    if (send(S, c, strlen(c), 0) < 0) return 0;
    for (double fin = ya() + 6; ya() < fin;) if (recibe(o, n, 500) == 1) return 1;
    *o = 0; return 0;
}
static int manda(const char *f, ...) __attribute__((format(printf, 1, 2)));
static int manda(const char *f, ...) {
    char c[256], o[4200]; va_list a; va_start(a, f); int k = vsnprintf(c, sizeof c, f, a); va_end(a);
    int r = k < (int)sizeof c && pide(o, sizeof o, c) && !strncmp(o, "OK", 2); explicit_bzero(c, sizeof c); return r;
}
static void escucha(double s) { char o[4200]; for (double fin = ya() + s, d; (d = fin - ya()) > 0;) recibe(o, sizeof o, (int)(d * 1000) + 1); }
static int conecta(const char *carpeta) {
    struct sockaddr_un a = { .sun_family = AF_UNIX }, b = { .sun_family = AF_UNIX }; char o[4200];
    snprintf(yo, sizeof yo, "/run/rory/wifi-%d.s", (int)getpid()); snprintf(a.sun_path, sizeof a.sun_path, "%s", yo);
    if ((size_t)snprintf(b.sun_path, sizeof b.sun_path, "%s/%s", carpeta, itf) >= sizeof b.sun_path) return 0;
    unlink(yo); S = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0); if (S < 0 || bind(S, (void *)&a, sizeof a)) return 0;
    for (double fin = ya() + 8; ya() < fin; usleep(300000)) if (!connect(S, (void *)&b, sizeof b) && pide(o, sizeof o, "PING") && !strncmp(o, "PONG", 4)) return manda("ATTACH");
    return 0;
}
static int estado(int *id, Id *red) { /* 1 si está unido a una red */
    char o[4200], *g; int si = 0; *id = -1; if (red) red->n = 0; if (!pide(o, sizeof o, "STATUS")) return 0;
    for (char *l = strtok_r(o, "\n", &g); l; l = strtok_r(NULL, "\n", &g)) {
        if (!strncmp(l, "id=", 3)) *id = atoi(l + 3); else if (!strcmp(l, "wpa_state=COMPLETED")) si = 1; else if (!strcmp(l, "wpa_state=4WAY_HANDSHAKE")) apreton++; /* ya se está comprobando la contraseña */ else if (red && !strncmp(l, "ssid=", 5)) de_texto(l + 5, strlen(l + 5), red);
    }
    if (!si && red) red->n = 0;
    return si;
}
static int numeros(const Id *q, int *v, int max) { /* los números de las redes que conoce wpa_supplicant; con q, solo las de ese nombre */
    char o[4200], *g; int n = 0; if (!pide(o, sizeof o, "LIST_NETWORKS")) return 0;
    char *l = strtok_r(o, "\n", &g); while ((l = strtok_r(NULL, "\n", &g)) && n < max) { char *t = strchr(l, '\t'), *e = t ? strchr(t + 1, '\t') : NULL; Id d; if (!e) continue; if (!q || (de_texto(t + 1, (size_t)(e - t - 1), &d) && igual(&d, q))) v[n++] = atoi(l); }
    return n;
}

/* ---------- archivo de redes ---------- */
static char *lee(size_t *n) { char *p = calloc(1, ARCH + 1); int f = open(archivo, O_RDONLY | O_CLOEXEC); ssize_t k; *n = 0; while (p && f >= 0 && *n < ARCH && (k = read(f, p + *n, ARCH - *n)) > 0) *n += (size_t)k; if (f >= 0) close(f); return p; }
static int es(const char *l, size_t n, const char *q) { while (n && (*l == ' ' || *l == '\t')) { l++; n--; } while (n && (l[n - 1] == '\r' || l[n - 1] == ' ' || l[n - 1] == '\t')) n--; return n == strlen(q) && !memcmp(l, q, n); }
static const char *campo(const char *l, size_t n, const char *k, size_t *vn) { while (n && (*l == ' ' || *l == '\t')) { l++; n--; } size_t m = strlen(k); if (n < m || memcmp(l, k, m)) return NULL; *vn = n - m; while (*vn && (l[m + *vn - 1] == '\r' || l[m + *vn - 1] == ' ')) --*vn; return l + m; }
static int ssid_de(const char *v, size_t n, Id *o) {
    if (n > 2 && *v == '"' && v[n - 1] == '"') { if (n - 2 > 32) return 0; o->n = (int)n - 2; memcpy(o->b, v + 1, n - 2); return 1; }
    if (n > 3 && !strncmp(v, "P\"", 2) && v[n - 1] == '"') return de_texto(v + 2, n - 3, o);
    return de_hex(v, n, o);
}
/* Recorre el archivo. Sin «sal» solo apunta los nombres en G. Con «sal» lo copia sin la red «fuera» y, si hay «prefiere», con esa por delante. */
static void recorre(const char *p, FILE *sal, const Id *fuera, const Id *prefiere) {
    ng = 0;
    while (*p) {
        const char *e = strchrnul(p, '\n'), *fin = *e ? e + 1 : e, *v; size_t vn;
        if (!es(p, (size_t)(e - p), "network={")) { if (sal && e > p) fprintf(sal, "%.*s\n", (int)(e - p), p); p = fin; continue; }
        const char *q = fin, *cierre = NULL; Id d = { .n = 0 };
        while (*q) { const char *f = strchrnul(q, '\n'); if (es(q, (size_t)(f - q), "}")) { cierre = q; q = *f ? f + 1 : f; break; } if ((v = campo(q, (size_t)(f - q), "ssid=", &vn))) ssid_de(v, vn, &d); q = *f ? f + 1 : f; }
        if (!cierre) return; /* bloque a medias: no vale */
        if (d.n && ng < MAXG) G[ng++] = d;
        if (sal && !(fuera && igual(&d, fuera))) {
            fputs("network={\n", sal);
            for (const char *l = fin; l < cierre;) { const char *f = strchrnul(l, '\n'); if (!(prefiere && campo(l, (size_t)(f - l), "priority=", &vn))) fprintf(sal, "%.*s\n", (int)(f - l), l); l = f + 1; }
            if (prefiere && igual(&d, prefiere)) fputs("\tpriority=1\n", sal);
            fputs("}\n", sal);
        }
        p = q;
    }
}
static int guarda(const char *carpeta, const Id *fuera, const Id *prefiere, const char *bloque) { /* entero o nada, aunque se vaya la luz */
    size_t n; char *p = lee(&n), t[300], dir[300]; snprintf(t, sizeof t, "%s.nuevo", archivo); if (!p) return 0;
    int f = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600); FILE *s = f >= 0 ? fdopen(f, "w") : NULL; if (!s) { if (f >= 0) close(f); free(p); return 0; }
    if (!strstr(p, "ctrl_interface=")) fprintf(s, "ctrl_interface=%s\n", carpeta);
    recorre(p, s, fuera, prefiere); if (bloque) fputs(bloque, s);
    int ok = !fflush(s) && !ferror(s) && !fsync(f); if (fclose(s)) ok = 0;
    if (ok && rename(t, archivo)) ok = 0;
    if (!ok) unlink(t);
    snprintf(dir, sizeof dir, "%s", archivo); char *b = strrchr(dir, '/'); if (ok && b) { *b = 0; if ((f = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC)) >= 0) { fsync(f); close(f); } }
    explicit_bzero(p, n); free(p); return ok;
}
static void guardadas(void) { size_t n; char *p = lee(&n); if (p) { recorre(p, NULL, NULL, NULL); explicit_bzero(p, n); } free(p); }

/* ---------- lo que se puede pedir ---------- */
static int seguridad(const char *f) {
    if (strstr(f, "PSK-CCMP") || strstr(f, "PSK-TKIP") || strstr(f, "PSK+")) return 1;
    return strstr(f, "WPA") || strstr(f, "RSN") || strstr(f, "WEP") || strstr(f, "SAE") || (strstr(f, "OWE") && !strstr(f, "OWE-TRANS")) || strstr(f, "IBSS") ? 2 : 0;
}
static void lista(void) {
    char o[4200], *g; Id act; int id; estado(&id, &act); guardadas(); nl = 0;
    if (pide(o, sizeof o, "SCAN_RESULTS")) {
        char *l = strtok_r(o, "\n", &g); /* cabecera */
        while ((l = strtok_r(NULL, "\n", &g))) { /* bssid, frecuencia, señal, marcas, nombre */
            char *c[5] = { l }; int k = 1; for (char *q = l; *q && k < 5; q++) if (*q == '\t') { *q = 0; c[k++] = q + 1; }
            Red r = { 0 }; if (k < 5 || !de_texto(c[4], strlen(c[4]), &r.id) || oculta(&r.id)) continue;
            int db = atoi(c[2]); r.senal = db >= -55 ? 4 : db >= -67 ? 3 : db >= -78 ? 2 : 1; r.seg = seguridad(c[3]);
            int i = 0; while (i < nl && !igual(&L[i].id, &r.id)) i++;
            if (i < nl) { if (r.senal > L[i].senal) L[i].senal = r.senal; if (r.seg == 1) L[i].seg = 1; } /* varios puntos de acceso con el mismo nombre */
            else if (nl < MAXR) L[nl++] = r;
        }
    }
    for (int i = 0; i < ng; i++) { int k = 0; while (k < nl && !igual(&L[k].id, &G[i])) k++; if (k == nl) { if (nl == MAXR) continue; L[nl++] = (Red){ .id = G[i], .seg = 1 }; } L[k].guardada = 1; }
    for (int i = 0; i < nl; i++) L[i].actual = act.n && igual(&L[i].id, &act);
    for (int i = 1; i < nl; i++) for (int k = i; k; k--) { /* la conectada, las guardadas que se ven y después por señal */
        #define PESO(x) ((x).actual * 100 + ((x).guardada && (x).senal) * 50 + (x).senal)
        if (PESO(L[k]) <= PESO(L[k - 1])) break;
        Red t = L[k]; L[k] = L[k - 1]; L[k - 1] = t; }
}
static void responde(const char *op, const char *motivo, const Id *de) {
    Buf b = { 0 }; char h[65], n[100]; buf_f(&b, "{\"redes\":{\"op\":\"%s\",\"motivo\":\"%s\"", op, motivo); if (de) { a_hex(de, h); buf_f(&b, ",\"id\":\"%s\"", h); }
    buf_f(&b, ",\"lista\":[");
    for (int i = 0; i < nl && b.n < 5500; i++) { a_hex(&L[i].id, h); nombre(&L[i].id, n); buf_f(&b, "%s{\"id\":\"%s\",\"nombre\":", i ? "," : "", h); buf_q(&b, n); buf_f(&b, ",\"senal\":%d,\"seg\":%d,\"guardada\":%s,\"actual\":%s}", L[i].senal, L[i].seg, L[i].guardada ? "true" : "false", L[i].actual ? "true" : "false"); }
    buf_f(&b, "]}}\n"); for (size_t k = 0; k < b.n;) { ssize_t w = write(1, b.p + k, b.n - k); if (w < 0 && errno == EINTR) continue; if (w <= 0) break; k += (size_t)w; } free(b.p);
}
static int direccion(void) { struct ifreq q = { 0 }; int f = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0); snprintf(q.ifr_name, sizeof q.ifr_name, "%s", itf); int si = f >= 0 && !ioctl(f, SIOCGIFADDR, &q) && ((struct sockaddr_in *)&q.ifr_addr)->sin_addr.s_addr; if (f >= 0) close(f); return si; }
static void avisa_red(void) { int f = open(CAMBIO, O_WRONLY | O_CREAT | O_CLOEXEC, 0600); if (f >= 0) close(f); }
static const char *busca(void) {
    char o[4200]; escaneo = 0; if (!pide(o, sizeof o, "SCAN") || (strncmp(o, "OK", 2) && strncmp(o, "FAIL-BUSY", 9))) return "busqueda";
    for (double fin = ya() + 20; !escaneo && ya() < fin;) recibe(o, sizeof o, 500);
    return escaneo > 0 ? "" : "busqueda";
}
static int clave_vale(const char *c) { size_t n = strlen(c); if (n == 64) { for (size_t i = 0; i < n; i++) if (hx(c[i]) < 0) return 0; return 1; } if (n < 8 || n > 63) return 0; for (; *c; c++) if (*c < 32 || *c > 126) return 0; return 1; }

/* PBKDF2-HMAC-SHA1 (IEEE 802.11i, 4096 vueltas): evita guardar contraseñas en claro y caracteres especiales en wifi.conf. */
static uint32_t rol32(uint32_t v, unsigned s) { return (v << s) | (v >> (32 - s)); }
static void sha1_blk(uint32_t st[5], const unsigned char b[64]) {
    uint32_t w[80], a = st[0], c = st[1], d = st[2], e = st[3], f = st[4];
    for (int i = 0; i < 16; i++) w[i] = ((uint32_t)b[4 * i] << 24) | ((uint32_t)b[4 * i + 1] << 16) | ((uint32_t)b[4 * i + 2] << 8) | b[4 * i + 3];
    for (int i = 16; i < 80; i++) w[i] = rol32(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
    for (int i = 0; i < 80; i++) {
        uint32_t g = i < 20 ? ((c & d) | (~c & e)) + 0x5a827999u : i < 40 ? (c ^ d ^ e) + 0x6ed9eba1u : i < 60 ? ((c & d) | (c & e) | (d & e)) + 0x8f1bbcdcu : (c ^ d ^ e) + 0xca62c1d6u;
        uint32_t t = rol32(a, 5) + g + f + w[i]; f = e; e = d; d = rol32(c, 30); c = a; a = t;
    }
    st[0] += a; st[1] += c; st[2] += d; st[3] += e; st[4] += f; explicit_bzero(w, sizeof w);
}
static void sha1(const unsigned char *m, size_t n, unsigned char o[20]) {
    uint32_t st[5] = { 0x67452301u, 0xefcdab89u, 0x98badcfeu, 0x10325476u, 0xc3d2e1f0u }; unsigned char b[64]; size_t i = 0;
    for (; i + 64 <= n; i += 64) sha1_blk(st, m + i);
    size_t r = n - i; memcpy(b, m + i, r); b[r++] = 0x80;
    if (r > 56) { memset(b + r, 0, 64 - r); sha1_blk(st, b); r = 0; }
    memset(b + r, 0, 56 - r); uint64_t bits = (uint64_t)n * 8;
    for (int k = 0; k < 8; k++) b[56 + k] = (unsigned char)(bits >> (56 - 8 * k));
    sha1_blk(st, b);
    for (int k = 0; k < 5; k++) { o[4 * k] = (unsigned char)(st[k] >> 24); o[4 * k + 1] = (unsigned char)(st[k] >> 16); o[4 * k + 2] = (unsigned char)(st[k] >> 8); o[4 * k + 3] = (unsigned char)st[k]; }
    explicit_bzero(b, sizeof b); explicit_bzero(st, sizeof st);
}
static void hmac_sha1(const unsigned char *k, size_t kn, const unsigned char *m, size_t mn, unsigned char o[20]) {
    unsigned char kh[64] = {0}, in[64 + 64], ex[64 + 20];
    if (kn > 64) { sha1(k, kn, kh); kn = 20; } else memcpy(kh, k, kn);
    for (int i = 0; i < 64; i++) { in[i] = kh[i] ^ 0x36; ex[i] = kh[i] ^ 0x5c; }
    memcpy(in + 64, m, mn); sha1(in, 64 + mn, ex + 64); sha1(ex, sizeof ex, o);
    explicit_bzero(kh, sizeof kh); explicit_bzero(in, sizeof in); explicit_bzero(ex, sizeof ex);
}
static void psk_deriva(const Id *d, const char *clave, char out[65]) {
    unsigned char sal[36], u[20], f[20], psk[32]; size_t kn = strlen(clave); memcpy(sal, d->b, (size_t)d->n);
    for (int blk = 1; blk <= 2; blk++) {
        sal[d->n] = 0; sal[d->n + 1] = 0; sal[d->n + 2] = 0; sal[d->n + 3] = (unsigned char)blk;
        hmac_sha1((const unsigned char *)clave, kn, sal, (size_t)d->n + 4, u); memcpy(f, u, 20);
        for (int i = 1; i < 4096; i++) { hmac_sha1((const unsigned char *)clave, kn, u, 20, u); for (int j = 0; j < 20; j++) f[j] ^= u[j]; }
        memcpy(psk + (blk == 1 ? 0 : 20), f, blk == 1 ? 20 : 12);
    }
    for (int i = 0; i < 32; i++) sprintf(out + 2 * i, "%02x", psk[i]);
    out[64] = 0; explicit_bzero(u, sizeof u); explicit_bzero(f, sizeof f); explicit_bzero(psk, sizeof psk);
}

static const char *une(const char *carpeta, const Id *d, const char *clave, int abierta) {
    int viejas[MAXG], nv = numeros(d, viejas, MAXG), nueva = clave || abierta, n; char h[65], o[4200], psk[65] = "", bloque[300] = ""; a_hex(d, h);
    if (nueva) {
        if (clave) {
            if (!clave_vale(clave)) return "clave";
            if (strlen(clave) == 64) memcpy(psk, clave, 65); else psk_deriva(d, clave, psk);
        }
        if (!pide(o, sizeof o, "ADD_NETWORK") || sscanf(o, "%d", &n) != 1) { explicit_bzero(psk, sizeof psk); return "fallo"; }
        if (!manda("SET_NETWORK %d ssid %s", n, h) || !manda("SET_NETWORK %d key_mgmt %s", n, clave ? "WPA-PSK" : "NONE") || (clave && !manda("SET_NETWORK %d psk %s", n, psk))) { manda("REMOVE_NETWORK %d", n); explicit_bzero(psk, sizeof psk); return "fallo"; }
    } else { if (!nv) return "sinclave"; n = viejas[0]; }
    const char *mal = "tiempo"; int id; mala = -1; sin_red = apreton = 0;
    if (!manda("SELECT_NETWORK %d", n)) mal = "fallo";
    else for (double fin = ya() + 45; ya() < fin; escucha(.5)) {
        if (mala == n) { mal = "clave"; break; }
        if (estado(&id, NULL) && id == n) { mal = NULL; break; }
        if (sin_red >= 3) { mal = "lejos"; break; }
    }
    if (mal && *mal == 't' && apreton) mal = "rechazo";
    if (mal) { explicit_bzero(psk, sizeof psk); if (nueva) manda("REMOVE_NETWORK %d", n); manda("ENABLE_NETWORK all"); manda("REASSOCIATE"); return mal; } /* de vuelta a lo que había */
    if (nueva) for (int i = 0; i < nv; i++) manda("REMOVE_NETWORK %d", viejas[i]);
    int todas[MAXG], nt = numeros(NULL, todas, MAXG); for (int i = 0; i < nt; i++) manda("SET_NETWORK %d priority %d", todas[i], todas[i] == n);
    manda("ENABLE_NETWORK all"); /* las otras quedan de reserva, por si esta desaparece */
    if (nueva) { if (clave) snprintf(bloque, sizeof bloque, "network={\n\tssid=%s\n\tkey_mgmt=WPA-PSK\n\t%s=%s\n\tpriority=1\n}\n", h, "psk", psk); else snprintf(bloque, sizeof bloque, "network={\n\tssid=%s\n\tkey_mgmt=NONE\n\tpriority=1\n}\n", h); }
    explicit_bzero(psk, sizeof psk);
    avisa_red(); /* antes de guardar: con el archivo ya escrito, «red» pediría una dirección y al ver el aviso la tiraría para pedir otra */
    int ok = guarda(carpeta, nueva ? d : NULL, d, nueva ? bloque : NULL); explicit_bzero(bloque, sizeof bloque);
    double fin = ya() + 45; while (ya() < fin && (!access(CAMBIO, F_OK) || !direccion())) escucha(.5);
    return !ok ? "guardar" : ya() < fin ? "" : "direccion";
}
static const char *olvida(const char *carpeta, const Id *d) {
    int v[MAXG], id, n; Id act; estado(&id, &act); if (!guarda(carpeta, d, NULL, NULL)) return "guardar";
    n = numeros(d, v, MAXG); for (int i = 0; i < n; i++) manda("REMOVE_NETWORK %d", v[i]);
    if (igual(&act, d)) { avisa_red(); manda("REASSOCIATE"); escucha(2); }
    return "";
}

int main(int c, char **v) {
    static char p[1024]; size_t n = 0; ssize_t k; if (c != 4) return 2;
    itf = v[1]; archivo = v[3]; umask(077); signal(SIGPIPE, SIG_IGN);
    while (n < sizeof p - 1 && (k = read(0, p + n, sizeof p - 1 - n)) > 0) n += (size_t)k;
    Json *j = json_parse(p); explicit_bzero(p, sizeof p); const char *op = json_str(j, "op", ""), *h = json_str(j, "id", ""), *m; Id d = { .n = 0 };
    int bu = !strcmp(op, "busca"), un = !strcmp(op, "une"), ol = !strcmp(op, "olvida"); if (!bu && !un && !ol) return 2;
    if (!bu && !de_hex(h, strlen(h), &d)) return 2;
    const char *q = json_str(j, "clave", "");
    if (!conecta(v[2])) { guardadas(); for (nl = 0; nl < ng && nl < MAXR; nl++) L[nl] = (Red){ .id = G[nl], .seg = 1, .guardada = 1 }; m = "sinwifi"; }
    else { m = bu ? busca() : un ? une(v[2], &d, *q ? q : NULL, json_bool(j, "abierta", 0)) : olvida(v[2], &d); lista(); manda("DETACH"); }
    if (S >= 0) { close(S); S = -1; }
    if (*yo) unlink(yo);
    if (*q) explicit_bzero((char *)q, strlen(q));
    responde(op, m, bu ? NULL : &d); json_free(j); return 0;
}
