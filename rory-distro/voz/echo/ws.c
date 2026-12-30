/* ws: cliente WebSocket (RFC 6455) sobre TLS 1.3 con mbedTLS, sin bloquear nunca el bucle de audio.
 * El nombre se resuelve en un proceso hijo (getaddrinfo bloquea); la conexión, el saludo TLS y la actualización HTTP avanzan
 * paso a paso desde poll. El certificado del servidor se comprueba contra autoridades fijas: sin él no se envía nada. */
#define _GNU_SOURCE
#include "ws.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <mbedtls/base64.h>
#include <mbedtls/net_sockets.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <psa/crypto.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

enum { E_DNS, E_TCP, E_TLS, E_HTTP, E_ABIERTO, E_CERRADO };
enum { MAXMSG = 4 << 20, MAXCOLA = 1 << 20 };
struct Ws {
    int e, fd, dns, cerr; pid_t hijo; char host[128], pedido[2048], clave[32], err[120];
    mbedtls_ssl_context s; mbedtls_ssl_config c; mbedtls_x509_crt ca; int tls;
    unsigned char *sal; size_t ns, os, cs;                  /* cola de salida (ya enmarcada) */
    unsigned char *ent; size_t ne, ce;                      /* lo recibido sin procesar */
    char *msg; size_t nm, cm; int frag;                     /* mensaje en construcción (fragmentos) */
    char *listo; size_t nlisto;
};
static int falla(Ws *w, const char *e) { if (w->e != E_CERRADO) { snprintf(w->err, sizeof w->err, "%s", e); w->e = E_CERRADO; } return WS_CERRADO; }
static int envia(void *c, const unsigned char *b, size_t n) { ssize_t r = send(*(int *)c, b, n, MSG_NOSIGNAL); return r >= 0 ? (int)r : errno == EAGAIN || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_WRITE : MBEDTLS_ERR_NET_SEND_FAILED; }
static int recibe(void *c, unsigned char *b, size_t n) { ssize_t r = recv(*(int *)c, b, n, 0); return r > 0 ? (int)r : r == 0 ? MBEDTLS_ERR_NET_CONN_RESET : errno == EAGAIN || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_NET_RECV_FAILED; }
static int crece(unsigned char **p, size_t *cap, size_t quiero, size_t max) {
    if (quiero <= *cap) return 0; if (quiero > max) return -1; size_t c = *cap ? *cap : 4096; while (c < quiero) c *= 2; if (c > max) c = max;
    unsigned char *q = realloc(*p, c); if (!q) return -1; *p = q; *cap = c; return 0;
}

Ws *ws_abrir(const char *host, const char *ruta, const char *cabecera, const char *ca, char *err, size_t nerr) {
    Ws *w = calloc(1, sizeof *w); if (!w) return NULL; w->fd = w->dns = -1; snprintf(w->host, sizeof w->host, "%s", host);
    unsigned char k[16]; size_t o; if (getrandom(k, sizeof k, 0) != sizeof k || mbedtls_base64_encode((unsigned char *)w->clave, sizeof w->clave, &o, k, sizeof k)) { snprintf(err, nerr, "sin azar"); free(w); return NULL; }
    int n = snprintf(w->pedido, sizeof w->pedido, "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n%s%s\r\n",
                     ruta, host, w->clave, cabecera ? cabecera : "", cabecera ? "\r\n" : "");
    if (n <= 0 || (size_t)n >= sizeof w->pedido) { snprintf(err, nerr, "pedido demasiado largo"); free(w); return NULL; }
    mbedtls_ssl_init(&w->s); mbedtls_ssl_config_init(&w->c); mbedtls_x509_crt_init(&w->ca); w->tls = 1; int e;
    if ((e = psa_crypto_init()) || (e = mbedtls_x509_crt_parse_file(&w->ca, ca))) { snprintf(err, nerr, "autoridades ilegibles (-0x%x)", (unsigned)-e); ws_cierra(w); return NULL; }
    if (mbedtls_ssl_config_defaults(&w->c, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT)) { snprintf(err, nerr, "TLS"); ws_cierra(w); return NULL; }
    mbedtls_ssl_conf_authmode(&w->c, MBEDTLS_SSL_VERIFY_REQUIRED); mbedtls_ssl_conf_ca_chain(&w->c, &w->ca, NULL);
    if (mbedtls_ssl_setup(&w->s, &w->c) || mbedtls_ssl_set_hostname(&w->s, host)) { snprintf(err, nerr, "TLS"); ws_cierra(w); return NULL; }
    int p[2]; if (pipe2(p, O_CLOEXEC | O_NONBLOCK)) { snprintf(err, nerr, "pipe"); ws_cierra(w); return NULL; }
    w->hijo = fork(); if (w->hijo < 0) { close(p[0]); close(p[1]); snprintf(err, nerr, "fork"); ws_cierra(w); return NULL; }
    if (!w->hijo) { /* solo resuelve el nombre y escribe una dirección IPv4 */
        signal(SIGPIPE, SIG_DFL); alarm(10); close(p[0]); struct addrinfo h = { .ai_family = AF_INET, .ai_socktype = SOCK_STREAM }, *l = NULL;
        if (getaddrinfo(host, "443", &h, &l) || !l) _exit(1); struct sockaddr_in a = *(struct sockaddr_in *)l->ai_addr; _exit(write(p[1], &a, sizeof a) == sizeof a ? 0 : 1);
    }
    close(p[1]); w->dns = p[0]; w->e = E_DNS; return w;
}
int ws_fd(const Ws *w) { return w->e == E_DNS ? w->dns : w->fd; }
int ws_quiere_escribir(const Ws *w) { return w->e == E_TCP || (w->e >= E_TLS && w->e < E_CERRADO && w->ns > w->os); }
const char *ws_error(const Ws *w) { return w->err; }

/* enmarca y encola: opcode, máscara aleatoria (obligatoria del cliente) */
static int encola(Ws *w, int op, const unsigned char *m, size_t n) {
    if (w->e == E_CERRADO) return -1; size_t h = 2 + (n > 125 ? (n > 65535 ? 8 : 2) : 0) + 4;
    if (w->os > 0 && w->os == w->ns) w->os = w->ns = 0; if (w->os > (1 << 16)) { memmove(w->sal, w->sal + w->os, w->ns - w->os); w->ns -= w->os; w->os = 0; }
    if (crece(&w->sal, &w->cs, w->ns + h + n, MAXCOLA + 65536)) return -1; unsigned char *q = w->sal + w->ns, k[4];
    if (getrandom(k, 4, 0) != 4) return -1; *q++ = (unsigned char)(0x80 | op);
    if (n <= 125) *q++ = (unsigned char)(0x80 | n); else if (n <= 65535) { *q++ = 0x80 | 126; *q++ = (unsigned char)(n >> 8); *q++ = (unsigned char)n; }
    else { *q++ = 0x80 | 127; for (int i = 7; i >= 0; i--) *q++ = (unsigned char)((uint64_t)n >> (8 * i)); }
    memcpy(q, k, 4); q += 4; for (size_t i = 0; i < n; i++) q[i] = m[i] ^ k[i & 3]; w->ns += h + n; return 0;
}
int ws_envia(Ws *w, const char *m, size_t n) { if (w->e != E_ABIERTO || w->ns - w->os + n > MAXCOLA) return -1; return encola(w, 1, (const unsigned char *)m, n); }

static int escribe(Ws *w) {
    while (w->os < w->ns) { int r = mbedtls_ssl_write(&w->s, w->sal + w->os, w->ns - w->os); if (r == MBEDTLS_ERR_SSL_WANT_WRITE || r == MBEDTLS_ERR_SSL_WANT_READ) return 0; if (r <= 0) return -1; w->os += (size_t)r; }
    return 0;
}
static int lee(Ws *w) { /* lo que haya, sin esperar; 1 si el otro lado cerró */
    for (;;) { if (crece(&w->ent, &w->ce, w->ne + 16384, MAXMSG + 65536)) return -1; int r = mbedtls_ssl_read(&w->s, w->ent + w->ne, w->ce - w->ne);
        if (r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE || r == MBEDTLS_ERR_SSL_RECEIVED_NEW_SESSION_TICKET) return 0;
        if (r == 0 || r == MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY || r == MBEDTLS_ERR_NET_CONN_RESET) return 1; if (r < 0) return -1; w->ne += (size_t)r; }
}
/* separa un marco completo de w->ent; 1 si hay mensaje listo */
static int marco(Ws *w) {
    for (;;) {
        if (w->ne < 2) return 0; unsigned char *p = w->ent; int fin = p[0] >> 7, op = p[0] & 15; uint64_t n = p[1] & 127; size_t h = 2;
        if (p[1] & 0x80) return falla(w, "el servidor enmascaró un marco"), -1;
        if (n == 126) { if (w->ne < 4) return 0; n = (uint64_t)p[2] << 8 | p[3]; h = 4; } else if (n == 127) { if (w->ne < 10) return 0; n = 0; for (int i = 0; i < 8; i++) n = n << 8 | p[2 + i]; h = 10; }
        if (n > MAXMSG) return falla(w, "mensaje demasiado grande"), -1; if (w->ne < h + n) return 0;
        unsigned char *d = p + h; int listo = 0;
        if (op == 9) encola(w, 10, d, (size_t)n);                                  /* ping → pong */
        else if (op == 8) { w->cerr = n >= 2 ? d[0] << 8 | d[1] : 1005; encola(w, 8, d, n >= 2 ? 2 : 0); char e[96]; snprintf(e, sizeof e, "el servidor cerró (%d%s%.*s)", w->cerr, n > 2 ? ": " : "", n > 2 ? (int)(n - 2 > 60 ? 60 : n - 2) : 0, (char *)d + 2); escribe(w); return falla(w, e), -1; }
        else if (op == 1 || op == 2 || op == 0) {
            if (op && w->frag) return falla(w, "fragmentos mezclados"), -1; if (!op && !w->frag) return falla(w, "continuación sin inicio"), -1;
            if (op) w->nm = 0; if (crece((unsigned char **)&w->msg, &w->cm, w->nm + n + 1, MAXMSG + 1)) return falla(w, "sin memoria"), -1;
            memcpy(w->msg + w->nm, d, n); w->nm += n; w->msg[w->nm] = 0; w->frag = !fin; listo = fin;
        } else if (op != 10) return falla(w, "marco desconocido"), -1;
        memmove(w->ent, w->ent + h + n, w->ne - h - n); w->ne -= h + n;
        if (listo) return 1;
    }
}

int ws_avanza(Ws *w) {
    int r;
    switch (w->e) {
    case E_DNS: {
        struct sockaddr_in a; ssize_t n = read(w->dns, &a, sizeof a); if (n < 0 && errno == EAGAIN) return WS_CONECTANDO;
        close(w->dns); w->dns = -1; waitpid(w->hijo, NULL, 0); w->hijo = 0; if (n != sizeof a) return falla(w, "sin DNS");
        w->fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0); if (w->fd < 0) return falla(w, "socket");
        int uno = 1; setsockopt(w->fd, IPPROTO_TCP, TCP_NODELAY, &uno, sizeof uno);
        if (connect(w->fd, (struct sockaddr *)&a, sizeof a) && errno != EINPROGRESS) return falla(w, "sin red");
        mbedtls_ssl_set_bio(&w->s, &w->fd, envia, recibe, NULL); w->e = E_TCP; return WS_CONECTANDO; }
    case E_TCP: { int e = 0; socklen_t l = sizeof e; if (getsockopt(w->fd, SOL_SOCKET, SO_ERROR, &e, &l) || e) return falla(w, "sin conexión con el servidor"); w->e = E_TLS; } /* fall through */
    case E_TLS:
        r = mbedtls_ssl_handshake(&w->s); if (r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE) return WS_CONECTANDO;
        if (r || mbedtls_ssl_get_verify_result(&w->s)) { char e[64]; snprintf(e, sizeof e, "TLS -0x%x, certificado 0x%x", (unsigned)-r, mbedtls_ssl_get_verify_result(&w->s)); return falla(w, e); }
        if (crece(&w->sal, &w->cs, strlen(w->pedido), MAXCOLA)) return falla(w, "sin memoria");
        memcpy(w->sal, w->pedido, strlen(w->pedido)); w->ns = strlen(w->pedido); w->os = 0; explicit_bzero(w->pedido, sizeof w->pedido); w->e = E_HTTP; /* fall through */
    case E_HTTP: {
        if (escribe(w)) return falla(w, "la conexión se cortó"); int c = lee(w); if (c) return falla(w, c > 0 ? "el servidor cerró" : "la conexión se cortó");
        if (crece(&w->ent, &w->ce, w->ne + 1, MAXMSG + 65536)) return falla(w, "sin memoria"); w->ent[w->ne] = 0; char *f = strstr((char *)w->ent, "\r\n\r\n");
        if (!f) return w->ne > 16384 ? falla(w, "respuesta HTTP demasiado larga") : WS_CONECTANDO;
        if (strncmp((char *)w->ent, "HTTP/1.1 101", 12)) { char e[80]; snprintf(e, sizeof e, "el servidor no aceptó (%.24s)", (char *)w->ent + 9); return falla(w, e); }
        size_t h = (size_t)(f + 4 - (char *)w->ent); memmove(w->ent, w->ent + h, w->ne - h); w->ne -= h; w->e = E_ABIERTO; return WS_ABIERTO; }
    case E_ABIERTO:
        if (escribe(w)) return falla(w, "la conexión se cortó");
        if ((r = lee(w))) { if (marco(w) < 0) return WS_CERRADO; return falla(w, r > 0 ? "el servidor cerró" : "la conexión se cortó"); }
        return WS_ABIERTO;
    }
    return WS_CERRADO;
}
int ws_mensaje(Ws *w, char **m, size_t *n) {
    if (w->e != E_ABIERTO && w->ne == 0) return 0; int r = marco(w); if (r <= 0) return 0;
    *m = w->msg; *n = w->nm; w->nm = 0; return 1;
}
void ws_cierra(Ws *w) {
    if (!w) return; if (w->hijo > 0) { kill(w->hijo, SIGKILL); waitpid(w->hijo, NULL, 0); }
    if (w->tls && w->e == E_ABIERTO) { encola(w, 8, (const unsigned char *)"\x03\xe8", 2); escribe(w); mbedtls_ssl_close_notify(&w->s); }
    if (w->dns >= 0) close(w->dns); if (w->fd >= 0) close(w->fd);
    if (w->tls) { mbedtls_ssl_free(&w->s); mbedtls_ssl_config_free(&w->c); mbedtls_x509_crt_free(&w->ca); }
    explicit_bzero(w->pedido, sizeof w->pedido); free(w->sal); free(w->ent); free(w->msg); free(w);
}
