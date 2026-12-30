#define _GNU_SOURCE
#include "sync.h"
#include "sha256.h"
#include <arpa/inet.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <unistd.h>
enum { CONNS = SYNC_FDS - 1, HEAD = 4096, MAX_JSON = 64 * 1024, MAX_FAIL = 10, CHALLENGES = 64 };
static const char AB[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
typedef struct { int fd, hn, have, need, route; char head[HEAD + 1], ch[33], sig[65], *body, *out; size_t on, oat; uint32_t ip; double until; } Conn;
enum { HELLO = 1, GET_CFG, PUT_CFG, PUT_WALL, GET_AV, PUT_AV };
static Conn C[CONNS];
static struct { uint32_t ip; double t[MAX_FAIL]; int n; } fails[32];
static struct { char c[33]; double t; } chal[CHALLENGES];
static int lfd = -1, chal_at, fail_at;
static uint8_t secret[32];
static SyncOps ops;

static void rnd(void *p, size_t n) { if (getrandom(p, n, 0) != (ssize_t)n) { perror("getrandom"); abort(); } }
void key_new(char out[20]) { uint8_t b[16]; rnd(b, 16); for (int i = 0, o = 0; i < 16; i++) { if (i && i % 4 == 0) out[o++] = '-'; out[o++] = AB[b[i] & 31]; out[o] = 0; } }
static int key_clean(const char *k, char out[17]) { int n = 0; for (; *k; k++) { if (*k == '-') continue; if (n == 16 || !strchr(AB, *k)) return 0; out[n++] = *k; } out[n] = 0; return n == 16; }
int key_ok(const char *k) { char t[17]; return key_clean(k, t); }

int sync_start(int port, const char *key, const SyncOps *o) {
    char k[17]; if (!key_clean(key, k)) return -1;
    hmac("rory-home-sync v1", 17, k, 16, secret); ops = *o;
    for (int i = 0; i < CONNS; i++) C[i].fd = -1;
    lfd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    int one = 1; setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons((uint16_t)port), .sin_addr.s_addr = htonl(INADDR_ANY) };
    if (lfd < 0 || bind(lfd, (void *)&a, sizeof a) || listen(lfd, 8)) { fprintf(stderr, "sincronización: puerto %d: %s\n", port, strerror(errno)); if (lfd >= 0) close(lfd); lfd = -1; return -1; }
    return 0;
}
static void drop(Conn *c) { if (c->fd >= 0) close(c->fd); free(c->body); free(c->out); memset(c, 0, sizeof *c); c->fd = -1; }
int sync_fds(struct pollfd *p) {
    int n = 0; if (lfd < 0) return 0;
    p[n++] = (struct pollfd){ lfd, POLLIN, 0 };
    for (int i = 0; i < CONNS; i++) if (C[i].fd >= 0) p[n++] = (struct pollfd){ C[i].fd, C[i].out ? POLLOUT : POLLIN, 0 };
    return n;
}
static int blocked(uint32_t ip, double now) { for (int i = 0; i < 32; i++) if (fails[i].ip == ip) { int k = 0; for (int j = 0; j < MAX_FAIL; j++) k += fails[i].t[j] > 0 && now - fails[i].t[j] < 60000; return k >= MAX_FAIL; } return 0; }
static void failed(uint32_t ip, double now) {
    int i = 0; while (i < 32 && fails[i].ip != ip) i++;
    if (i == 32) { i = fail_at; fail_at = (fail_at + 1) % 32; memset(&fails[i], 0, sizeof fails[i]); fails[i].ip = ip; }
    fails[i].t[fails[i].n++ % MAX_FAIL] = now;
}
void sync_fallo(uint32_t ip, double now) { failed(ip, now); }
static void sign(char out[65], const char *a, const char *b, const char *c, const char *d) {
    char m[256]; uint8_t h[32]; int n = snprintf(m, sizeof m, "%s\n%s\n%s\n%s", a, b, c, d); hmac(secret, 32, m, (size_t)n, h); to_hex(h, 32, out);
}
static int same(const char *a, const char *b) { if (strlen(a) != 64 || strlen(b) != 64) return 0; unsigned d = 0; for (int i = 0; i < 64; i++) d |= (unsigned char)a[i] ^ (unsigned char)b[i]; return !d; }
static void reply(Conn *c, int code, const char *body, int signed_) {
    char sig[65] = "", dig[65], cs[8], head[400]; size_t n = strlen(body);
    if (signed_) { sha_hex(body, n, dig); snprintf(cs, sizeof cs, "%d", code); sign(sig, "reply", c->ch, cs, dig); }
    int hn = snprintf(head, sizeof head, "HTTP/1.0 %d %s\r\nContent-Type: application/json\r\nContent-Length: %zu\r\nConnection: close\r\n%s%s%s\r\n", code, code == 200 ? "OK" : "Error", n, signed_ ? "X-Rory-Sign: " : "", sig, signed_ ? "\r\n" : "");
    if (!(c->out = malloc(hn + n + 1))) { drop(c); return; }
    memcpy(c->out, head, hn); memcpy(c->out + hn, body, n); c->on = hn + n; c->oat = 0;
}
static const char *paths[] = { 0, "/v1/hello", "/v1/config", "/v1/config", "/v1/wallpaper", "/v1/avisos", "/v1/avisos" };
static void finish(Conn *c, double now) {
    char dig[65], want[65]; int known = 0;
    for (int i = 0; i < CHALLENGES; i++) if (*c->ch && !strcmp(chal[i].c, c->ch)) { known = now - chal[i].t < 60000; *chal[i].c = 0; } /* vale una sola vez */
    sha_hex(c->body ? c->body : "", c->have, dig); sign(want, c->route == GET_CFG || c->route == GET_AV ? "GET" : "PUT", paths[c->route], c->ch, dig);
    if (!(same(want, c->sig) && known)) { failed(c->ip, now); reply(c, 401, "{\"error\":\"clave incorrecta\"}", 0); return; }
    if (c->route == PUT_WALL) {
        if (c->have != WALL_BYTES) reply(c, 400, "{\"error\":\"el fondo debe medir 960x480\"}", 1);
        else if (ops.put_wallpaper(c->body)) reply(c, 500, "{\"error\":\"no se pudo guardar el fondo\"}", 1);
        else reply(c, 200, "{\"ok\":true}", 1);
        return;
    }
    if (c->route == PUT_CFG) {
        char ip[16]; inet_ntop(AF_INET, &c->ip, ip, sizeof ip);
        if (!c->have || memchr(c->body, 0, c->have) || ops.put_config(c->body, ip)) { reply(c, 400, "{\"error\":\"diseño ilegible\"}", 1); return; }
    }
    if (c->route == PUT_AV && (!c->have || memchr(c->body, 0, c->have) || ops.put_notices(c->body))) { reply(c, 400, "{\"error\":\"ajustes ilegibles\"}", 1); return; }
    reply(c, 200, c->route >= GET_AV ? ops.notices() : ops.config(), 1);
}
static int field(const char *head, const char *name, char *out, size_t n) { /* 1 si está y cabe */
    size_t k = strlen(name);
    for (const char *l = strstr(head, "\r\n"); l && l[2] && l[2] != '\r'; l = strstr(l + 2, "\r\n")) if (!strncasecmp(l + 2, name, k) && l[2 + k] == ':') {
        const char *v = l + 3 + k; while (*v == ' ' || *v == '\t') v++;
        size_t m = strcspn(v, "\r\n"); while (m && (v[m - 1] == ' ' || v[m - 1] == '\t')) m--;
        if (m >= n) return -1;
        memcpy(out, v, m); out[m] = 0; return 1;
    }
    return 0;
}
static void headers(Conn *c, double now) {
    char m[8], p[64], len[16] = "0", b[160]; int k = 0;
    if (blocked(c->ip, now)) { reply(c, 429, "{\"error\":\"demasiados intentos; espera un minuto\"}", 0); return; }
    if (sscanf(c->head, "%7s %63s", m, p) != 2) { drop(c); return; }
    if (!strcmp(m, "GET")) k = !strcmp(p, "/v1/hello") ? HELLO : !strcmp(p, "/v1/config") ? GET_CFG : !strcmp(p, "/v1/avisos") ? GET_AV : 0;
    else if (!strcmp(m, "PUT")) k = !strcmp(p, "/v1/config") ? PUT_CFG : !strcmp(p, "/v1/wallpaper") ? PUT_WALL : !strcmp(p, "/v1/avisos") ? PUT_AV : 0;
    if (!k) { reply(c, 404, "{\"error\":\"no existe\"}", 0); return; }
    c->route = k;
    if (k == HELLO) {
        uint8_t r[16]; rnd(r, 16); to_hex(r, 16, chal[chal_at].c); chal[chal_at].t = now;
        snprintf(b, sizeof b, "{\"name\":\"Rory Home\",\"version\":1,\"challenge\":\"%s\"}", chal[chal_at].c); chal_at = (chal_at + 1) % CHALLENGES; reply(c, 200, b, 0); return;
    }
    int f = field(c->head, "Content-Length", len, sizeof len); long n = strspn(len, "0123456789") == strlen(len) && *len ? strtol(len, NULL, 10) : -1;
    if (f < 0 || n < 0 || n > (k == PUT_CFG || k == PUT_AV ? MAX_JSON : k == PUT_WALL ? WALL_BYTES : 0)) { reply(c, 413, "{\"error\":\"demasiado grande\"}", 0); return; }
    if (field(c->head, "X-Rory-Challenge", c->ch, sizeof c->ch) != 1) *c->ch = 0;
    if (field(c->head, "X-Rory-Sign", c->sig, sizeof c->sig) != 1) *c->sig = 0;
    int live = 0; for (int i = 0; i < CHALLENGES; i++) live |= *c->ch && !strcmp(chal[i].c, c->ch) && now - chal[i].t < 60000;
    if (!live) { failed(c->ip, now); reply(c, 401, "{\"error\":\"clave incorrecta\"}", 0); return; } /* no se reserva memoria para quien no trae un reto vivo */
    c->need = (int)n;
    if (n && !(c->body = malloc(n + 1))) { drop(c); return; }
}
static void feed(Conn *c, double now) {
    if (!c->route) {
        if (!c->hn) { /* el primer byte separa una laptop con TLS del protocolo de Studio */
            uint8_t b; if (recv(c->fd, &b, 1, MSG_PEEK) == 1 && b == 0x16 && ops.tls) { int fd = c->fd; uint32_t ip = c->ip; c->fd = -1; drop(c); if (blocked(ip, now)) close(fd); else ops.tls(fd, ip, now); return; }
        }
        ssize_t n = recv(c->fd, c->head + c->hn, HEAD - c->hn, 0);
        if (n <= 0) { if (n == 0 || (errno != EAGAIN && errno != EINTR)) drop(c); return; }
        c->hn += (int)n; c->head[c->hn] = 0;
        char *e = memmem(c->head, c->hn, "\r\n\r\n", 4);
        if (!e) { if (c->hn == HEAD) drop(c); return; }
        int extra = c->hn - (int)(e + 4 - c->head); e[2] = 0; headers(c, now);
        if (c->fd < 0 || c->out) return;
        if (extra > c->need) extra = c->need;
        if (extra) memcpy(c->body, e + 4, extra);
        c->have = extra;
    } else {
        ssize_t n = recv(c->fd, c->body + c->have, c->need - c->have, 0);
        if (n <= 0) { if (n == 0 || (errno != EAGAIN && errno != EINTR)) drop(c); return; }
        c->have += (int)n; c->until = now + 10000;
    }
    if (c->have == c->need) { if (c->body) c->body[c->have] = 0; finish(c, now); }
}
void sync_run(const struct pollfd *p, int n, double now) {
    for (int k = 1; k < n; k++) if (p[k].revents) for (int i = 0; i < CONNS; i++) if (C[i].fd == p[k].fd) {
        Conn *c = &C[i];
        if (!c->out) { feed(c, now); break; }
        ssize_t w = send(c->fd, c->out + c->oat, c->on - c->oat, MSG_NOSIGNAL);
        if (w < 0 && (errno == EAGAIN || errno == EINTR)) break;
        if (w > 0) c->oat += (size_t)w;
        if (w <= 0) drop(c);
        else if (c->oat == c->on) { shutdown(c->fd, SHUT_WR); char junk[4096]; int z = 0; while (z < 64 && recv(c->fd, junk, sizeof junk, 0) > 0) z++; drop(c); }
        break;
    }
    for (int i = 0; i < CONNS; i++) if (C[i].fd >= 0 && now > C[i].until) drop(&C[i]);
    if (n && p[0].revents) for (;;) {
        struct sockaddr_in a; socklen_t l = sizeof a; int fd = accept4(lfd, (void *)&a, &l, SOCK_NONBLOCK | SOCK_CLOEXEC); if (fd < 0) break;
        int i = 0; while (i < CONNS && C[i].fd >= 0) i++;
        if (i == CONNS) { close(fd); continue; }
        C[i].fd = fd; C[i].ip = a.sin_addr.s_addr; C[i].until = now + 10000;
    }
}
