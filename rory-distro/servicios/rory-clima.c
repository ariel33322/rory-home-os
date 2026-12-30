/* rory-clima: el único proceso de Rory Home OS que sale a Internet, y solo para preguntar el clima a api.open-meteo.com por TLS 1.3
 * con el certificado comprobado. No escucha, no tiene privilegios y lo que recibe se valida entero antes de usarlo.
 * Envía la ubicación redondeada a dos decimales (cerca de 1 km) y nada más: ni identificador, ni versión, ni cookies. */
#define _GNU_SOURCE
#include "clima.h"
#include "comun.h"
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <mbedtls/net_sockets.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include <netdb.h>
#include <poll.h>
#include <psa/crypto.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#ifndef RORY_FECHA
#define RORY_FECHA 1797724800
#endif
enum { MAXR = 65536, CADA = 600, MIRA = 60, CORTE = 10 }; /* s: entre consultas, mínimo al abrir Clima, y sin Wi-Fi antes de decirlo */
static char lugar[64]; static double la, lo; static Json *J; static double cuando;
static const char *motivo = "";
#define SIN_CONFIRMAR "Comprobando los datos guardados" /* lo leído del disco no es «actual» hasta que una consulta lo confirma */
static int envia(void *c, const unsigned char *b, size_t n) { ssize_t r = send(*(int *)c, b, n, MSG_NOSIGNAL); return r >= 0 ? (int)r : errno == EINTR ? MBEDTLS_ERR_SSL_WANT_WRITE : MBEDTLS_ERR_NET_SEND_FAILED; }
static int recibe(void *c, unsigned char *b, size_t n) { ssize_t r = recv(*(int *)c, b, n, 0); return r >= 0 ? (int)r : errno == EINTR ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_NET_RECV_FAILED; }

/* Corre en un proceso hijo con un plazo total: un servidor de nombres o una red que no contestan no bloquean nada. */
enum { F_RED = 10, F_DNS, F_CERT, F_TLS, F_HTTP, F_CORTO };
static int consulta(int sal) {
    char r[1400], q[1000]; static unsigned char b[MAXR + 1]; size_t n = 0; int fd = -1, e;
    struct addrinfo h = { .ai_family = AF_INET, .ai_socktype = SOCK_STREAM }, *l = NULL, *i; if (getaddrinfo(CLIMA_HOST, "443", &h, &l)) return F_DNS;
    for (i = l; i && fd < 0; i = i->ai_next) { fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0); struct timeval t = { 8, 0 }; setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t); setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t); if (connect(fd, i->ai_addr, i->ai_addrlen)) { close(fd); fd = -1; } }
    if (fd < 0) return F_RED;
    static mbedtls_ssl_context s; static mbedtls_ssl_config c; static mbedtls_x509_crt ca; mbedtls_ssl_init(&s); mbedtls_ssl_config_init(&c); mbedtls_x509_crt_init(&ca);
    const char *f = getenv("CLIMA_CA"); if ((e = psa_crypto_init()) || !f || (e = mbedtls_x509_crt_parse_file(&ca, f))) { fprintf(stderr, "clima: autoridades ilegibles (-0x%x)\n", (unsigned)-e); return F_CERT; }
    if (mbedtls_ssl_config_defaults(&c, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT)) return F_TLS;
    mbedtls_ssl_conf_authmode(&c, MBEDTLS_SSL_VERIFY_REQUIRED); mbedtls_ssl_conf_ca_chain(&c, &ca, NULL);
    if (mbedtls_ssl_setup(&s, &c) || mbedtls_ssl_set_hostname(&s, CLIMA_HOST)) return F_TLS;
    mbedtls_ssl_set_bio(&s, &fd, envia, recibe, NULL);
    while ((e = mbedtls_ssl_handshake(&s))) if (e != MBEDTLS_ERR_SSL_WANT_READ && e != MBEDTLS_ERR_SSL_WANT_WRITE) { unsigned v = mbedtls_ssl_get_verify_result(&s); fprintf(stderr, "clima: TLS -0x%x, certificado 0x%x\n", (unsigned)-e, v); return e == MBEDTLS_ERR_X509_CERT_VERIFY_FAILED ? F_CERT : F_TLS; }
    if (mbedtls_ssl_get_verify_result(&s)) return F_CERT;
    snprintf(q, sizeof q, CLIMA_RUTA, la, lo); int k = snprintf(r, sizeof r, "GET %s HTTP/1.0\r\nHost: " CLIMA_HOST "\r\nAccept: application/json\r\nConnection: close\r\n\r\n", q);
    for (int o = 0; o < k; o += e) { e = mbedtls_ssl_write(&s, (unsigned char *)r + o, (size_t)(k - o)); if (e == MBEDTLS_ERR_SSL_WANT_READ || e == MBEDTLS_ERR_SSL_WANT_WRITE) e = 0; else if (e <= 0) return F_TLS; }
    for (;;) { e = mbedtls_ssl_read(&s, b + n, MAXR - n); if (e == MBEDTLS_ERR_SSL_WANT_READ || e == MBEDTLS_ERR_SSL_WANT_WRITE || e == MBEDTLS_ERR_SSL_RECEIVED_NEW_SESSION_TICKET) continue; if (e <= 0) break; n += (size_t)e; if (n >= MAXR) return F_HTTP; }
    b[n] = 0; char *t = (char *)b, *cu = strstr(t, "\r\n\r\n"); if (strncmp(t, "HTTP/1.", 7) || !cu || strncmp(t + 8, " 200", 4)) return F_HTTP;
    *cu = 0; cu += 4; size_t m = n - (size_t)(cu - t); const char *cl = strcasestr(t, "\ncontent-length:"); if (cl && strtoul(cl + 16, NULL, 10) != m) return F_CORTO;
    if (strcasestr(t, "\ntransfer-encoding:")) { /* no debería con HTTP/1.0, pero se admite */
        char *in = cu, *ou = cu, *fin = cu + m; for (;;) { char *x; unsigned long z = strtoul(in, &x, 16); if (x == in || !(x = strstr(x, "\r\n")) || z > MAXR) return F_CORTO; in = x + 2; if (!z) break; if (z + 2 > (size_t)(fin - in)) return F_CORTO; memmove(ou, in, z); ou += z; in += z + 2; } *ou = 0; m = (size_t)(ou - cu);
    }
    for (size_t o = 0; o < m;) { ssize_t w = write(sal, cu + o, m - o); if (w <= 0) return F_CORTO; o += (size_t)w; }
    return 0;
}
static const char *falla(int e) { return e == F_DNS || e == F_RED ? "Sin conexión a Internet" : e == F_CERT ? "No se pudo comprobar el servidor del clima" : e == F_TLS || e == F_CORTO ? "La conexión se cortó" : "El servicio del clima no respondió bien"; }

static void borra(void) { json_free(J); J = NULL; cuando = 0; }
static int pon(const char *s, double t) { Json *j = json_parse(s); if (!clima_valida(j)) { json_free(j); return -1; } json_free(J); J = j; cuando = t; const char *z = json_str(j, "timezone", ""); if (*z && strlen(z) < 48) decir("zona ", z); return 0; } /* la zona horaria del lugar: rory-hw decide si la usa */
static void lee_cache(void) { /* primera línea: hora y lugar; después, la respuesta tal cual */
    char *c = cargar("cache.json", MAXR + 200), *p; double t, a, o; if (c && (p = strchr(c, '\n')) && sscanf(c, "%lf %lf %lf", &t, &a, &o) == 3 && fabs(a - la) < .005 && fabs(o - lo) < .005 && t >= RORY_FECHA) pon(p + 1, t); free(c);
}
static int lee_lugar(const char *s) { Json *j = json_parse(s); double a = json_num(j, "lat", 999), o = json_num(j, "lon", 999); const char *n = json_str(j, "n", ""); int ok = fabs(a) <= 90 && fabs(o) <= 180 && *n && strlen(n) < sizeof lugar; if (ok) { la = round(a * 100) / 100; lo = round(o * 100) / 100; snprintf(lugar, sizeof lugar, "%s", n); } json_free(j); return ok ? 0 : -1; }
/* 1 si el router acaba de dar servidores de nombres (el archivo se reemplaza en cada conexión): merece la pena preguntar ya */
static int red_nueva(void) { static struct timespec visto; static ino_t nodo; struct stat s; if (stat("/etc/resolv.conf", &s) || !s.st_size) return 0; int n = s.st_ino != nodo || s.st_mtim.tv_sec != visto.tv_sec || s.st_mtim.tv_nsec != visto.tv_nsec; nodo = s.st_ino; visto = s.st_mtim; return n; }
/* 1 si el Wi-Fi está caído. Un archivo del núcleo: sin permisos, sin red y sin abrir procesos. Lo que no se conoce no cuenta como caída. */
static int sin_wifi(void) { static const char *f; char b[16] = ""; if (!f && !(f = getenv("CLIMA_ENLACE"))) f = "/sys/class/net/wlan0/operstate"; int d = open(f, O_RDONLY | O_CLOEXEC); if (d < 0) return 0; ssize_t n = read(d, b, sizeof b - 1); close(d); return n > 0 && (!strncmp(b, "down", 4) || !strncmp(b, "lowerlayerdown", 14) || !strncmp(b, "notpresent", 10) || !strncmp(b, "dormant", 7)); }
static unsigned azar(unsigned n) { unsigned v = 0; if (getrandom(&v, sizeof v, 0) < 0) v = 7; return v % n; }

int main(void) {
    servicio(); static Buf b; static char m[MAX_ORDEN]; static char *r; size_t rn = 0; char *f; int en = -1, fallos = 0, ultimo = -1, publica = 1; pid_t hijo = 0; double limite = 0, prox = s_boot() + 1, refresca = 0, cae = 0, mirado = -MIRA; int corte = 0;
    if ((f = cargar("lugar.json", 400))) { lee_lugar(f); free(f); }
    if (!*lugar) { const char *l = getenv("CLIMA_LUGAR"), *c = getenv("CLIMA_COORDENADAS"); if (l && c && *l && sscanf(c, "%lf,%lf", &la, &lo) == 2) snprintf(lugar, sizeof lugar, "%s", l); }
    lee_cache(); if (J) motivo = SIN_CONFIRMAR; r = malloc(MAXR + 1); if (!r) return 1;
    fprintf(stderr, "clima: en marcha, %s\n", J ? "con datos guardados" : "sin datos guardados");
    for (;;) {
        double t = s_boot(), p = s_pared();
        if (*motivo && !hijo && red_nueva()) { fallos = 0; if (prox > t + 3) prox = t + 3; } /* 3 s: lo que tarda el cortafuegos en dejar pasar */
        if (!sin_wifi()) { cae = 0; if (corte) { corte = 0; fallos = 0; prox = t + 5; } } /* volvió: se confirma enseguida, aunque los datos sean recientes */
        else { if (!cae) cae = t; if (!corte && t - cae >= CORTE) { corte = 1; motivo = falla(F_RED); publica = 1; if (ultimo != F_RED) fprintf(stderr, "clima: %s\n", motivo); ultimo = F_RED; } }
        if (corte && prox < t + 5) prox = t + 5; /* sin Wi-Fi no se pregunta */
        if (!hijo && *lugar && t >= prox) {
            mirado = t;
            if (p < RORY_FECHA) { motivo = "Esperando la hora de la red"; prox = t + 15; publica = 1; } /* sin hora no se puede comprobar un certificado */
            else { int s[2]; if (pipe2(s, O_CLOEXEC)) prox = t + 60; else { hijo = fork(); if (!hijo) { close(s[0]); close(HW); signal(SIGPIPE, SIG_DFL); alarm(25); _exit(consulta(s[1])); } close(s[1]); if (hijo < 0) { hijo = 0; close(s[0]); prox = t + 60; } else { en = s[0]; rn = 0; limite = t + 30; } } }
        }
        if (publica || t >= refresca) { if (!*lugar) clima_nada("", "Elige tu ubicación en Ajustes › Clima", &b); else if (J) clima_datos(J, lugar, p, cuando, motivo, &b); else clima_nada(lugar, *motivo ? motivo : "Consultando el clima…", &b); if (decir("", b.p)) return 0; publica = 0; refresca = t + 60; }
        double w = refresca; if (!hijo && *lugar && prox < w) w = prox; if (hijo && limite < w) w = limite; w = w > t ? w - t : 0; if (w > 5) w = 5;
        struct pollfd q[2] = { { HW, POLLIN, 0 }, { en, POLLIN, 0 } }; if (poll(q, 2, (int)(w * 1000) + 1) < 0 && errno != EINTR) return 1;
        ssize_t n = 1; while (q[0].revents && (n = recv(HW, m, sizeof m - 1, MSG_DONTWAIT)) > 0) {
            m[n] = 0; Json *j = json_parse(m); const char *op = json_str(j, "op", ""); publica = 1;
            if (!strcmp(op, "lugar") && !lee_lugar(m)) { if (guardar("lugar.json", m, (size_t)n)) fprintf(stderr, "clima: no se pudo guardar la ubicación: %s\n", strerror(errno)); if (hijo) { kill(hijo, SIGKILL); waitpid(hijo, NULL, 0); hijo = 0; close(en); en = -1; } borra(); lee_cache(); motivo = J ? SIN_CONFIRMAR : ""; fallos = 0; prox = s_boot() + 1; fprintf(stderr, "clima: ubicación cambiada\n"); }
            else if (!strcmp(op, "mira") && !hijo && !corte && s_boot() - mirado >= MIRA) prox = 0; /* la persona abrió Clima */
            json_free(j);
        }
        if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) return 0;
        int acaba = 0; if (hijo && q[1].revents) { n = read(en, r + rn, MAXR - rn); if (n > 0) rn += (size_t)n; else acaba = 1; if (rn >= MAXR) acaba = 2; }
        if (hijo && s_boot() >= limite) acaba = 2;
        if (acaba) {
            int st = 0, e; if (acaba == 2) kill(hijo, SIGKILL); waitpid(hijo, &st, 0); hijo = 0; close(en); en = -1; r[rn] = 0; e = WIFEXITED(st) ? WEXITSTATUS(st) : F_RED; if (!e && pon(r, s_pared())) e = F_HTTP;
            if (!e) { fallos = 0; motivo = ""; corte = 0; cae = 0; prox = s_boot() + CADA + azar(120); Buf g = { 0 }; buf_f(&g, "%.0f %.2f %.2f\n%s", cuando, la, lo, r); if (guardar("cache.json", g.p, g.n)) fprintf(stderr, "clima: no se pudo guardar la copia: %s\n", strerror(errno)); free(g.p); }
            else { static const int esp[] = { 15, 30, 60, 120, 300, 300 }; motivo = falla(e); prox = s_boot() + esp[fallos < 5 ? fallos : 5] + azar(10); fallos++; }
            if (e == F_DNS) e = F_RED; /* para el registro son lo mismo */
            if (e != ultimo) fprintf(stderr, "clima: %s\n", e ? motivo : "actualizado"); ultimo = e; publica = 1;
        }
    }
}
