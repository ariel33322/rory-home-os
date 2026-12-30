#define _GNU_SOURCE
#include "enlace.h"
#include "sha256.h"
#include "../engine/avisos.h"
#include "mbedtls/ssl.h"
#include "mbedtls/platform_util.h"
#include "psa/crypto.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
enum { SIN_CLAVE = 3, COLA = 8192, INTENTOS = 5 }; /* conexiones a medio identificar como mucho; cola de salida; fallos por código */
#define SALUDO_MS 10000.
#define VIVO_MS 90000.
#define CODIGO_MS 120000.
static const char AB[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
typedef struct { char id[17], nombre[48]; uint8_t k[32]; double ultima; } Lap;
typedef struct {
    int fd, abierta, reg, saludo, foto, quiere; uint32_t ip; double hasta; char lap[17]; mbedtls_ssl_context s; /* quiere: lo que espera TLS para seguir */
    uint8_t *in; size_t inn; uint8_t out[COLA]; size_t on;
} Con;
static Con C[ENL_FDS]; static Lap L[ENL_LAPS]; static int nl, listo; static mbedtls_ssl_config cfg; static EnlOps ops;
static struct { char estado[12], codigo[16], nombre[48]; uint8_t psk[32]; double hasta; int fallos, usado; Con *c; Lap nueva; } G;

static void azar(void *p, size_t n) { if (getrandom(p, n, 0) != (ssize_t)n) { perror("getrandom"); abort(); } }
static int tx(void *c, const unsigned char *b, size_t n) { ssize_t r = send(((Con *)c)->fd, b, n, MSG_NOSIGNAL); return r >= 0 ? (int)r : errno == EAGAIN || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_WRITE : MBEDTLS_ERR_SSL_CONN_EOF; }
static int rx(void *c, unsigned char *b, size_t n) { ssize_t r = recv(((Con *)c)->fd, b, n, 0); return r >= 0 ? (int)r : errno == EAGAIN || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_SSL_CONN_EOF; }
static Lap *busca(const char *id) { for (int i = 0; i < nl; i++) if (!strcmp(L[i].id, id)) return &L[i]; return NULL; }
static int psk(void *p, mbedtls_ssl_context *s, const unsigned char *id, size_t n) {
    (void)p; Con *c = NULL; for (int i = 0; i < ENL_FDS; i++) if (C[i].fd >= 0 && &C[i].s == s) c = &C[i];
    if (!c) return -1;
    if (n == 8 && !memcmp(id, "registro", 8)) { c->reg = 1; return !strcmp(G.estado, "codigo") && !G.usado ? mbedtls_ssl_set_hs_psk(s, G.psk, 32) : -1; }
    if (n != 16) return -1;
    memcpy(c->lap, id, 16); c->lap[16] = 0; Lap *l = busca(c->lap); return l ? mbedtls_ssl_set_hs_psk(s, l->k, 32) : -1;
}
static void estado(const char *e) {
    snprintf(G.estado, sizeof G.estado, "%s", e); if (!*e) { mbedtls_platform_zeroize(G.psk, 32); mbedtls_platform_zeroize(&G.nueva, sizeof G.nueva); *G.codigo = 0; *G.nombre = 0; G.c = NULL; }
    ops.registro(G.estado, strcmp(e, "codigo") ? "" : G.codigo, G.nombre);
}
static void corta(Con *c) {
    if (c->fd < 0) return;
    if (c->abierta) mbedtls_ssl_close_notify(&c->s);
    int estaba = c->foto; mbedtls_ssl_free(&c->s); close(c->fd); if (c->in) mbedtls_platform_zeroize(c->in, ENL_MSG + 4); free(c->in); mbedtls_platform_zeroize(c, sizeof *c); c->fd = -1;
    if (G.c == c) estado("");
    if (estaba) ops.laptops();
}
static int guarda(void) {
    Buf b = { 0 }; char k[65]; buf_f(&b, "{\"version\":1,\"laptops\":[");
    for (int i = 0; i < nl; i++) { to_hex(L[i].k, 32, k); buf_f(&b, "%s{\"id\":\"%s\",\"nombre\":", i ? "," : "", L[i].id); buf_q(&b, L[i].nombre); buf_f(&b, ",\"ultima\":%.0f,\"clave\":\"%s\"}", L[i].ultima, k); }
    buf_f(&b, "]}"); int e = ops.guardar(b.p, b.n); mbedtls_platform_zeroize(k, sizeof k); mbedtls_platform_zeroize(b.p, b.n); free(b.p); return e;
}
static int hexa(const char *s, uint8_t *o, size_t n) { if (strlen(s) != n * 2 || strspn(s, "0123456789abcdef") != n * 2) return 0; for (size_t i = 0; i < n; i++) { unsigned v; sscanf(s + i * 2, "%2x", &v); if (o) o[i] = (uint8_t)v; } return 1; }
int enl_iniciar(const char *json, const EnlOps *o) {
    ops = *o; nl = 0; for (int i = 0; i < ENL_FDS; i++) C[i].fd = -1;
    Json *j = json_parse(json); const Json *a = json_get(j, "laptops");
    for (const Json *k = a ? a->kid : NULL; k && nl < ENL_LAPS; k = k->next) {
        Lap l = { 0 }; const char *id = json_str(k, "id", ""); if (!hexa(id, NULL, 8) || busca(id) || !hexa(json_str(k, "clave", ""), l.k, 32)) continue;
        snprintf(l.id, sizeof l.id, "%s", id); snprintf(l.nombre, sizeof l.nombre, "%s", json_str(k, "nombre", "")); l.ultima = json_num(k, "ultima", 0); L[nl++] = l;
    }
    json_free(j);
    mbedtls_ssl_config_init(&cfg); listo = !psa_crypto_init() && !mbedtls_ssl_config_defaults(&cfg, MBEDTLS_SSL_IS_SERVER, MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT);
    if (!listo) { fprintf(stderr, "enlace: el cifrado no arrancó; no habrá avisos\n"); return -1; }
    mbedtls_ssl_conf_tls13_key_exchange_modes(&cfg, MBEDTLS_SSL_TLS1_3_KEY_EXCHANGE_MODE_PSK_EPHEMERAL); mbedtls_ssl_conf_psk_cb(&cfg, psk, NULL); return 0;
}
void enl_acepta(int fd, uint32_t ip, double now) {
    Con *c = NULL; int medias = 0; for (int i = 0; i < ENL_FDS; i++) if (C[i].fd < 0) { if (!c) c = &C[i]; } else medias += !C[i].abierta;
    if (!listo || !c || medias >= SIN_CLAVE) { close(fd); return; }
    memset(c, 0, sizeof *c); mbedtls_ssl_init(&c->s); c->fd = fd; c->ip = ip; c->hasta = now + SALUDO_MS; c->quiere = POLLIN;
    if (!(c->in = malloc(ENL_MSG + 4)) || mbedtls_ssl_setup(&c->s, &cfg)) { corta(c); return; }
    mbedtls_ssl_set_bio(&c->s, c, tx, rx, NULL);
}
static void manda(Con *c, const char *json) {
    size_t n = strlen(json); if (c->fd < 0) return;
    if (c->on + n + 4 > COLA) { fprintf(stderr, "enlace: la laptop no lee; se corta\n"); corta(c); return; }
    uint8_t h[4] = { 0, (uint8_t)(n >> 16), (uint8_t)(n >> 8), (uint8_t)n }; memcpy(c->out + c->on, h, 4); memcpy(c->out + c->on + 4, json, n); c->on += n + 4;
}
static int vacia(Con *c) { /* 0 si la conexión sigue viva */
    while (c->on) {
        int r = mbedtls_ssl_write(&c->s, c->out, c->on); if (r == MBEDTLS_ERR_SSL_WANT_WRITE) { c->quiere |= POLLOUT; return 0; } if (r == MBEDTLS_ERR_SSL_WANT_READ) return 0;
        if (r <= 0) return -1;
        c->on -= (size_t)r; memmove(c->out, c->out + r, c->on);
    }
    return 0;
}
static int recibe(Con *c, const char *s, double now) { /* -1: mensaje que no se entiende, se corta */
    Json *j = json_parse(s); const char *m = json_str(j, "m", ""); int e = -1;
    if (c->reg) {
        if (!strcmp(m, "registro") && !c->saludo && !strcmp(G.estado, "codigo") && !G.c) { c->saludo = 1; G.c = c; av_limpia(G.nombre, sizeof G.nombre, json_str(j, "nombre", "")); if (!*G.nombre) strcpy(G.nombre, "Laptop"); G.hasta = now + CODIGO_MS; estado("confirmar"); e = 0; }
        else if (!strcmp(m, "guardada") && G.c == c && !strcmp(G.estado, "guardando")) {
            if (nl < ENL_LAPS) { L[nl++] = G.nueva; if (guarda()) nl--; else { manda(c, "{\"m\":\"hecho\"}"); fprintf(stderr, "enlace: laptop registrada\n"); e = 0; } }
            estado(""); ops.laptops();
        }
    } else if (!strcmp(m, "hola") && !c->saludo) {
        if (json_num(j, "v", 0) == 1) { c->saludo = 1; Lap *l = busca(c->lap); double t = (double)time(NULL); if (l && (t - l->ultima > 3600 || t < l->ultima)) { l->ultima = t; guarda(); } else if (l) l->ultima = t; manda(c, "{\"m\":\"hola\",\"v\":1,\"rory\":\"0.3.0\"}"); e = 0; }
        else { manda(c, "{\"m\":\"error\",\"motivo\":\"version\"}"); vacia(c); }
    } else if (c->saludo && !strcmp(m, "latido")) { manda(c, "{\"m\":\"latido\"}"); e = 0; }
    else if (c->saludo && !strcmp(m, "monitor")) { if (c->foto) { c->foto = 0; ops.laptops(); } e = 0; } /* la laptop sigue ahí, pero ya no sabe qué pasa con los agentes */
    else if (c->saludo && (!strcmp(m, "instantanea") || (c->foto && (!strcmp(m, "aviso") || !strcmp(m, "quitar"))))) {
        e = ops.mensaje(c->lap, s); if (!e && !c->foto) { c->foto = 1; ops.laptops(); }
    }
    json_free(j); return e;
}
static int lee(Con *c, double now) {
    for (int vueltas = 0; vueltas < 400; vueltas++) { /* hasta vaciar lo que TLS ya tiene dentro: poll no avisa de eso */
        size_t falta = c->inn < 4 ? 4 - c->inn : 4 + ((size_t)c->in[0] << 24 | (size_t)c->in[1] << 16 | (size_t)c->in[2] << 8 | c->in[3]) - c->inn;
        int r = mbedtls_ssl_read(&c->s, c->in + c->inn, falta); if (r == MBEDTLS_ERR_SSL_WANT_READ) return 0; if (r == MBEDTLS_ERR_SSL_WANT_WRITE) { c->quiere |= POLLOUT; return 0; }
        if (r <= 0) return -1;
        c->inn += (size_t)r; if (c->inn < 4) continue;
        size_t n = (size_t)c->in[0] << 24 | (size_t)c->in[1] << 16 | (size_t)c->in[2] << 8 | c->in[3]; if (!n || n > ENL_MSG - 1) return -1;
        if (c->inn < n + 4) continue;
        if (memchr(c->in + 4, 0, n)) return -1;
        c->in[n + 4] = 0; c->inn = 0; c->hasta = now + VIVO_MS; if (recibe(c, (char *)c->in + 4, now)) { fprintf(stderr, "enlace: mensaje no válido; se corta\n"); return -1; }
        if (c->fd < 0) return 0;
    }
    return -1;
}
static void saluda(Con *c, double now) {
    int r = mbedtls_ssl_handshake(&c->s); c->quiere = r == MBEDTLS_ERR_SSL_WANT_WRITE ? POLLOUT : POLLIN; if (r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE) return;
    if (r) { /* un corte de red no es un intento con mala clave */
        if (r != MBEDTLS_ERR_SSL_CONN_EOF) { ops.fallo(c->ip, now); if (c->reg && !strcmp(G.estado, "codigo") && ++G.fallos >= INTENTOS) estado(""); }
        corta(c); return;
    }
    c->abierta = 1; c->hasta = now + SALUDO_MS;
    if (c->reg) { if (G.usado) { corta(c); return; } G.usado = 1; mbedtls_platform_zeroize(G.psk, 32); return; } /* el código vale una sola vez */
    for (int i = 0; i < ENL_FDS; i++) if (&C[i] != c && C[i].fd >= 0 && C[i].abierta && !C[i].reg && !strcmp(C[i].lap, c->lap)) corta(&C[i]); /* la nueva sustituye a la anterior */
}
int enl_fds(struct pollfd *p) { int n = 0; for (int i = 0; i < ENL_FDS; i++) if (C[i].fd >= 0) p[n++] = (struct pollfd){ C[i].fd, (short)((C[i].abierta ? POLLIN : 0) | (C[i].abierta && C[i].on ? POLLOUT : 0) | C[i].quiere), 0 }; return n; }
void enl_run(const struct pollfd *p, int n, double now) {
    for (int k = 0; k < n; k++) if (p[k].revents) for (int i = 0; i < ENL_FDS; i++) if (C[i].fd == p[k].fd) {
        Con *c = &C[i]; if (!c->abierta) saluda(c, now);
        if (c->fd >= 0 && c->abierta) { c->quiere = 0; if (lee(c, now)) { if (c->fd >= 0) { if (c->on) vacia(c); corta(c); } } }
        break;
    }
    for (int i = 0; i < ENL_FDS; i++) if (C[i].fd >= 0) { Con *c = &C[i]; if (c->abierta && c->on && vacia(c)) corta(c); else if (now > c->hasta && G.c != c) corta(c); else if (c->reg && c->abierta && c->saludo && G.c != c && !c->on) corta(c); }
    if (*G.estado && now > G.hasta) { Con *c = G.c; if (c) corta(c); else estado(""); }
}
void enl_enviar(const char *lap, const char *json) { for (int i = 0; i < ENL_FDS; i++) if (C[i].fd >= 0 && C[i].abierta && C[i].saludo && !C[i].reg && !strcmp(C[i].lap, lap)) manda(&C[i], json); }
void enl_quitar(const char *lap) {
    for (int i = 0; i < nl; i++) if (!strcmp(L[i].id, lap)) { memmove(&L[i], &L[i + 1], (size_t)(nl - i - 1) * sizeof *L); mbedtls_platform_zeroize(&L[--nl], sizeof *L); guarda(); }
    for (int i = 0; i < ENL_FDS; i++) if (C[i].fd >= 0 && !C[i].reg && !strcmp(C[i].lap, lap)) corta(&C[i]);
    ops.laptops();
}
void enl_registro(const char *op, double now) {
    if (!strcmp(op, "abrir")) {
        if (*G.estado || nl >= ENL_LAPS || !listo) return;
        uint8_t b[12]; char k[13]; azar(b, 12); for (int i = 0, o = 0; i < 12; i++) { k[i] = AB[b[i] & 31]; if (i && i % 4 == 0) G.codigo[o++] = '-'; G.codigo[o++] = k[i]; G.codigo[o] = 0; }
        hmac("rory-home-registro v1", 21, k, 12, G.psk); mbedtls_platform_zeroize(k, sizeof k); G.hasta = now + CODIGO_MS; G.fallos = G.usado = 0; G.c = NULL; estado("codigo");
    } else if (!strcmp(op, "cancelar") || !strcmp(op, "rechazar")) { Con *c = G.c; if (c) { manda(c, "{\"m\":\"rechazada\"}"); if (c->fd >= 0) { vacia(c); corta(c); } } else if (*G.estado) estado(""); }
    else if (!strcmp(op, "permitir") && !strcmp(G.estado, "confirmar") && G.c) {
        uint8_t id[8]; char k[65]; azar(id, 8); memset(&G.nueva, 0, sizeof G.nueva); to_hex(id, 8, G.nueva.id); azar(G.nueva.k, 32); memcpy(G.nueva.nombre, G.nombre, sizeof G.nombre); to_hex(G.nueva.k, 32, k);
        Buf b = { 0 }; buf_f(&b, "{\"m\":\"clave\",\"id\":\"%s\",\"clave\":\"%s\"}", G.nueva.id, k); G.hasta = now + 30000; estado("guardando"); manda(G.c, b.p); mbedtls_platform_zeroize(b.p, b.n); free(b.p); mbedtls_platform_zeroize(k, sizeof k);
    }
}
void enl_lista(Buf *b) {
    buf_f(b, "["); for (int i = 0; i < nl; i++) {
        int en = 0; char u[24] = ""; for (int k = 0; k < ENL_FDS; k++) en |= C[k].fd >= 0 && C[k].foto && !strcmp(C[k].lap, L[i].id);
        if (L[i].ultima > 0) { time_t t = (time_t)L[i].ultima; struct tm m; localtime_r(&t, &m); strftime(u, sizeof u, "%d/%m %H:%M", &m); }
        buf_f(b, "%s{\"id\":\"%s\",\"nombre\":", i ? "," : "", L[i].id); buf_q(b, L[i].nombre); buf_f(b, ",\"enlinea\":%s,\"ultima\":\"%s\"}", en ? "true" : "false", u);
    }
    buf_f(b, "]");
}
void enl_cerrar(void) { for (int i = 0; i < ENL_FDS; i++) corta(&C[i]); mbedtls_platform_zeroize(L, sizeof L); mbedtls_ssl_config_free(&cfg); mbedtls_psa_crypto_free(); }
