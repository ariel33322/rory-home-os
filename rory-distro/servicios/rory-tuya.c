/* rory-tuya: maneja los aparatos Tuya (Smart Life) de la casa desde el propio Echo, por la red local, sin nube ni laptop.
 *
 * Es la versión en C de rory-ai-gateway/rory_gateway/tuya.py. Un hilo por aparato, dueño de su conexión: las órdenes le llegan por
 * una cola, de una en una, así que dos órdenes a la misma regleta no se pisan. Lo inicia rory-hw sin privilegios (uid 204) y el
 * cortafuegos solo le deja abrir el puerto 6668 de equipos de la casa.
 * Entra por el socket de rory-hw: {"m":"luz",...}, {"m":"tuya",...} (la lista con claves, una vez) y {"op":"estado"}.
 * Sale: «luces {...}» (nombres y estados), «resultado {...}» y «guardado {...}». Las claves nunca salen ni van al registro. */
#define _GNU_SOURCE
#include "comun.h"
#include "engine/json.h"
#include "tuya_lan.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/eventfd.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

enum { MAXAP = 16, MAXCANAL = 8, MAXDATO = 48, MAXCOLA = 6, MAXMANDO = 32, MAXABIERTAS = 32, RAFAGA = 32, ARCHIVO = 64 * 1024 };
#define ESPERA 4.   /* conectar, negociar y leer el estado */
#define CONFIRMA 3. /* lo que tarda como mucho un aparato en confirmar una orden */
typedef struct { char n[4]; int sw, luz, bri, b0, b1, temp, t0, t1, col, v2, modo, vel, vels; char nom[48]; } Canal; /* 0: no lo tiene; vel: dato de la velocidad de un ventilador; nom: nombre propio del mando */
typedef struct { int k; char t; double n; char s[32]; } Dato;                               /* t: b, n o s, como en Json */
typedef struct { int n, on, bri, vel, toque, lote; char color[8]; Canal c; } Orden;              /* -1 o "": no se pide */
typedef struct {
    char id[33], nom[48], cuarto[32], ip[16]; TyByte clave[16]; int ver;
    Canal fijo[MAXCANAL]; int nfijo;                       /* mandos del mapa oficial; sin él se deducen de los datos */
    Dato d[MAXDATO]; int nd; int linea, d22, ev; TySesion s; /* s, solo desde su hilo */
    Orden cola[MAXCOLA]; int nc;
} Ap;
static Ap ap[MAXAP]; static int nap, puerto = 6668, aviso = -1, saliendo;
static struct { int faltan, n; char mal[200]; } lote[8];                          /* una orden de la voz puede ir a varios mandos */
static pthread_mutex_t M = PTHREAD_MUTEX_INITIALIZER, B = PTHREAD_MUTEX_INITIALIZER; /* M: todo lo de arriba menos s; B: la búsqueda */
static char abiertas[MAXABIERTAS][16]; static int nab; static double barrido = -1e9;
static const char *const BLANCOS[] = { "#FFD9A0", "#FFF1DC", "#E3EFFF" };

static void despierta(int fd) { uint64_t u = 1; if (write(fd, &u, sizeof u) < 0) {} }
static void vacia(int fd) { uint64_t u; if (read(fd, &u, sizeof u) < 0) {} }
static double lim(double v, double a, double b) { return v < a ? a : v > b ? b : v; }

/* ---------- datos y mandos (con M tomado) ---------- */
static const Dato *dato(const Ap *a, int k) { if (k > 0) for (int i = 0; i < a->nd; i++) if (a->d[i].k == k) return &a->d[i]; return NULL; }
static int es(const Ap *a, int k, char t) { const Dato *d = dato(a, k); return d && d->t == t; }
static int si(const Ap *a, int k) { const Dato *d = dato(a, k); return d && d->t == 'b' && d->n != 0; }
static const char *texto(const Ap *a, int k) { const Dato *d = dato(a, k); return d && d->t == 's' ? d->s : ""; }
static int mandos(const Ap *a, Canal *c) {
    if (a->nfijo) { memcpy(c, a->fijo, sizeof *c * (size_t)a->nfijo); return a->nfijo; }
    memset(c, 0, sizeof *c * MAXCANAL); const char *m2 = texto(a, 2); int n = 0;
    if (es(a, 20, 'b')) {
        int modo = dato(a, 21) != NULL;
        *c = (Canal){ .sw = 20, .luz = 1, .modo = modo ? 21 : 0, .bri = dato(a, 22) ? 22 : 0, .b0 = 10, .b1 = 1000, .temp = dato(a, 23) ? 23 : 0, .t1 = 1000, .col = modo && dato(a, 24) ? 24 : 0, .v2 = 1 }; return 1;
    }
    if (es(a, 1, 'b') && (!strcmp(m2, "white") || !strcmp(m2, "colour") || !strncmp(m2, "scene", 5))) {
        *c = (Canal){ .sw = 1, .luz = 1, .modo = 2, .bri = dato(a, 3) ? 3 : 0, .b0 = 25, .b1 = 255, .temp = dato(a, 4) ? 4 : 0, .t1 = 255, .col = dato(a, 5) ? 5 : 0 }; return 1;
    }
    for (int k = 1; k <= 6; k++) if (es(a, k, 'b')) { c[n].sw = k; snprintf(c[n].n, sizeof c[n].n, "%d", k); n++; }
    if (n == 1) *c->n = 0;
    return n;
}

/* ---------- color: tono, saturación y brillo de 0 a 1 ---------- */
static int cifras(const char *s, int de, int n) { char b[5] = ""; memcpy(b, s + de, (size_t)n); return (int)strtol(b, NULL, 16); }
static int color_lee(const char *s, double *h) {
    size_t n = strlen(s); if ((n != 12 && n != 14) || strspn(s, "0123456789abcdefABCDEF") != n) return 0;
    if (n == 12) { h[0] = lim(cifras(s, 0, 4) / 360., 0, 1); h[1] = lim(cifras(s, 4, 4) / 1000., 0, 1); h[2] = lim(cifras(s, 8, 4) / 1000., 0, 1); }
    else { h[0] = lim(cifras(s, 6, 4) / 360., 0, 1); h[1] = cifras(s, 10, 2) / 255.; h[2] = cifras(s, 12, 2) / 255.; }
    return 1;
}
static void a_rgb(double h, double s, double v, int *o) {
    double x = h * 6, f = x - floor(x), p = v * (1 - s), q = v * (1 - s * f), t = v * (1 - s * (1 - f)), r[6][3] = { { v, t, p }, { q, v, p }, { p, v, t }, { p, q, v }, { t, p, v }, { v, p, q } };
    for (int i = 0; i < 3; i++) o[i] = (int)lround(lim(r[(int)floor(x) % 6][i], 0, 1) * 255);
}
static void de_rgb(const char *s, double *h) { /* #RRGGBB */
    double r = cifras(s, 1, 2) / 255., g = cifras(s, 3, 2) / 255., b = cifras(s, 5, 2) / 255., mx = fmax(r, fmax(g, b)), d = mx - fmin(r, fmin(g, b)); h[0] = 0; h[1] = mx > 0 ? d / mx : 0; h[2] = mx;
    if (d > 0) { h[0] = (mx == r ? (g - b) / d : mx == g ? 2 + (b - r) / d : 4 + (r - g) / d) / 6; if (h[0] < 0) h[0] += 1; }
}
static void color_escribe(const double *h, double v, int v2, char *o, size_t n) {
    if (v2) { snprintf(o, n, "%04x%04x%04x", (int)lround(h[0] * 360), (int)lround(h[1] * 1000), (int)lround(v * 1000)); return; }
    int c[3]; a_rgb(h[0], h[1], v, c); snprintf(o, n, "%02x%02x%02x%04x%02x%02x", c[0], c[1], c[2], (int)lround(h[0] * 360), (int)lround(h[1] * 255), (int)lround(v * 255));
}
static int en_color(const Ap *a, const Canal *c, double *h) { return !strcmp(texto(a, c->modo), "colour") && color_lee(texto(a, c->col), h); }
/* ---------- velocidad de un ventilador ----------
 * Cada marca la escribe a su manera (3, "3", "level_3" o "high"): se aprende de lo que el aparato dice y se le contesta igual. */
static const char *const PASOS[] = { "low", "middle", "high" };
static int vel_lee(const Ap *a, const Canal *c) { /* 0 si no se sabe */
    const Dato *d = dato(a, c->vel); if (!d) return 0;
    int v = 0; const char *s = d->s;
    if (d->t == 'n') v = (int)d->n;
    else if (d->t == 's') {
        if (!strncmp(s, "level_", 6)) s += 6;
        if (*s && strspn(s, "0123456789") == strlen(s) && strlen(s) < 4) v = atoi(s);
        else if (c->vels == 3) v = !strcmp(s, "low") ? 1 : !strncmp(s, "mid", 3) || !strcmp(s, "medium") ? 2 : !strcmp(s, "high") ? 3 : 0;
    }
    return v < 0 || v > c->vels ? 0 : v;
}
static int vel_escribe(const Ap *a, const Canal *c, int v, char *t, char *s, size_t n) { /* -1: no se entiende cómo las llama */
    const Dato *d = dato(a, c->vel); *t = d ? d->t : 's'; *s = 0;
    if (*t == 'n') return 0;
    if (*t != 's') return -1;
    const char *x = d ? d->s : "";
    if (!strncmp(x, "level_", 6)) snprintf(s, n, "level_%d", v);
    else if (strspn(x, "0123456789") == strlen(x)) snprintf(s, n, "%d", v);
    else if (vel_lee(a, c)) snprintf(s, n, "%s", v == 2 && !strncmp(x, "m", 1) ? x : PASOS[v - 1]);
    else return -1;
    return 0;
}
static void estado(const Ap *a, const Canal *c, int *on, int *bri, char *color) {
    double h[3], b = 100; *on = si(a, c->sw); snprintf(color, 8, "%s", BLANCOS[0]);
    if (en_color(a, c, h)) { int o[3]; a_rgb(h[0], h[1], 1, o); b = h[2] * 100; snprintf(color, 8, "#%02X%02X%02X", o[0] & 255, o[1] & 255, o[2] & 255); }
    else {
        if (es(a, c->bri, 'n')) b = dato(a, c->bri)->n * 100 / c->b1;
        if (es(a, c->temp, 'n')) snprintf(color, 8, "%s", BLANCOS[(int)lim((dato(a, c->temp)->n - c->t0) / (c->t1 - c->t0) * 3, 0, 2)]);
    }
    if (c->vel) b = vel_lee(a, c) * 100. / c->vels;
    *bri = (int)lround(lim(b, 1, 100));
}
static void pon(Dato *d, int *n, int k, char t, double v, const char *s) {
    int i = 0; while (i < *n && d[i].k != k) i++;
    if (i == *n) ++*n;
    d[i] = (Dato){ .k = k, .t = t, .n = v }; snprintf(d[i].s, sizeof d[i].s, "%s", s);
}
/* Lo que hay que escribir en el aparato; NULL si sabe hacerlo, o por qué no. */
static const char *traduce(const Ap *a, const Orden *o, Dato *d, int *n) {
    const Canal *c = &o->c; int bri = o->bri, on0, b0; char k0[8], tx[32]; const char *color = o->color; *n = 0;
    if (!o->on) { pon(d, n, c->sw, 'b', 0, ""); return NULL; }
    estado(a, c, &on0, &b0, k0);
    if (o->toque) { if (bri == b0 || (!c->bri && !c->col && !c->vel)) bri = -1; if (!strcasecmp(color, k0) || !c->col) color = ""; } /* un toque trae todo el estado: solo cuenta lo distinto */
    pon(d, n, c->sw, 'b', 1, ""); int vel = o->vel;
    if (c->vel && bri >= 0) { if (vel < 0) vel = (int)fmax(1, lround(bri * c->vels / 100.)); bri = -1; } /* «brillo» de un ventilador: la barra de la pantalla */
    if (vel >= 0) {
        char t; if (!c->vel) return "no tiene velocidades";
        if (vel < 1 || vel > c->vels) return "no tiene esa velocidad";
        if (vel_escribe(a, c, vel, &t, tx, sizeof tx)) return "no reconozco cómo llama a sus velocidades";
        pon(d, n, c->vel, t, t == 'n' ? vel : 0, tx);
    }
    double h[3]; int hay = en_color(a, c, h), blanco = -1;
    for (int i = 0; i < 3; i++) if (!strcasecmp(color, BLANCOS[i])) blanco = i;
    if (blanco >= 0) {
        if (!c->temp && !c->col) return "no admite color";
        if (c->modo) pon(d, n, c->modo, 's', 0, "white");
        if (c->temp) pon(d, n, c->temp, 'n', round(c->t0 + (c->t1 - c->t0) * blanco / 2.), "");
        if (bri < 0 && hay) bri = (int)fmax(1, lround(h[2] * 100));
        hay = 0;
    } else if (*color) {
        if (!c->col) return "no admite color";
        de_rgb(color, h); hay = 1; pon(d, n, c->modo, 's', 0, "colour");
        if (bri < 0) { color_escribe(h, b0 / 100., c->v2, tx, sizeof tx); pon(d, n, c->col, 's', 0, tx); }
    }
    if (bri >= 0) {
        bri = (int)lim(bri, 1, 100);
        if (hay) { color_escribe(h, bri / 100., c->v2, tx, sizeof tx); pon(d, n, c->col, 's', 0, tx); }
        else if (!c->bri) return "no admite brillo";
        else { pon(d, n, c->bri, 'n', fmax(c->b0, round(c->b1 * bri / 100.)), ""); const char *m = texto(a, c->modo); if (c->modo && *m && strcmp(m, "white")) pon(d, n, c->modo, 's', 0, "white"); }
    }
    return NULL;
}

/* ---------- la conexión de un aparato (solo desde su hilo) ---------- */
static int conecta(const char *ip, double s) {
    struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons((uint16_t)puerto) }; if (inet_pton(AF_INET, ip, &d.sin_addr) != 1) return -1;
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0), e = 0; socklen_t n = sizeof e; if (fd < 0) return -1;
    if (connect(fd, (struct sockaddr *)&d, sizeof d)) { struct pollfd p = { fd, POLLOUT, 0 }; if (errno != EINPROGRESS || poll(&p, 1, (int)(s * 1000)) != 1 || getsockopt(fd, SOL_SOCKET, SO_ERROR, &e, &n) || e) { close(fd); return -1; } }
    struct timeval t = { (time_t)ESPERA, 0 }; fcntl(fd, F_SETFL, 0); setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t); setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t); return fd;
}
static int manda(Ap *a, int cmd, Buf *b) { int r = ty_envia(&a->s, cmd, b->p, b->n); free(b->p); return r; }
static int consulta(Ap *a) {
    Buf b = { 0 }; if (a->s.v != 33) { buf_f(&b, "{}"); return manda(a, 16, &b); }
    buf_f(&b, "{\"devId\":\"%s\",\"uid\":\"%s\",\"t\":\"%.0f\"", a->id, a->id, s_pared());
    if (a->d22) { buf_f(&b, ",\"dps\":{\"1\":null,\"2\":null,\"3\":null,\"4\":null,\"5\":null,\"20\":null,\"21\":null,\"22\":null,\"23\":null,\"24\":null"); for (int i = 0; i < a->nfijo; i++) { int k[] = { a->fijo[i].sw, a->fijo[i].vel }; for (int q = 0; q < 2; q++) if (k[q] > 5 && (k[q] < 20 || k[q] > 24)) buf_f(&b, ",\"%d\":null", k[q]); } buf_f(&b, "}}"); return manda(a, 13, &b); } /* algunos 3.3 solo contestan si se les dice qué datos se quieren */
    buf_f(&b, ",\"gwId\":\"%s\"}", a->id); return manda(a, 10, &b);
}
static int recibe(Ap *a) { /* 1 si trajo datos, 0 si no, -1 si la conexión ya no sirve */
    TyByte t[TY_MAX + 1]; uint32_t cmd; int n = ty_lee(&a->s, &cmd, t); if (n < 0) return -1;
    if (a->s.v == 33 && !a->d22 && strstr((char *)t, "data unvalid")) { a->d22 = 1; return consulta(a); }
    Json *j = *t == '{' ? json_parse((char *)t) : NULL; const Json *d = json_get(j, "dps"); if (!d) d = json_get(json_get(j, "data"), "dps");
    int hay = 0, cambio = 0; pthread_mutex_lock(&M);
    for (const Json *k = d && d->t == 'o' ? d->kid : NULL; k; k = k->next) {
        int c = atoi(k->k); if (c < 1 || c > 255 || !strchr("bns", k->t)) continue; hay = 1;
        Dato x = { .k = c, .t = k->t, .n = k->n }; if (k->t == 's') snprintf(x.s, sizeof x.s, "%s", k->s);
        const Dato *v = dato(a, c); if (v && v->t == x.t && v->n == x.n && !strcmp(v->s, x.s)) continue;
        if (!v && a->nd == MAXDATO) continue;
        pon(a->d, &a->nd, c, x.t, x.n, x.s); cambio = 1;
    }
    pthread_mutex_unlock(&M); json_free(j); if (cambio) despierta(aviso); return hay;
}
static void suelta(Ap *a) { if (a->s.fd > 0) close(a->s.fd); explicit_bzero(&a->s, sizeof a->s); }
/* Conecta y no vuelve hasta haber leído el estado: eso prueba que la dirección, la versión y la clave son las suyas. */
static int abre(Ap *a, const char *ip, int ver) {
    double fin = s_boot() + ESPERA; int fd = conecta(ip, ESPERA), r = 0; if (fd < 0) return -1;
    if (ty_inicia(&a->s, fd, ver, a->clave) || consulta(a)) r = -1;
    while (!r) { struct pollfd p = { fd, POLLIN, 0 }; double q = fin - s_boot(); if (q <= 0 || poll(&p, 1, (int)(q * 1000) + 1) != 1) r = -1; else r = recibe(a); }
    if (r < 0) { a->s.fd = fd; suelta(a); return -1; }
    return 0;
}
static int igual(const Dato *x, const Dato *y) { return x && (y->t == 's' ? x->t == 's' && !strcasecmp(x->s, y->s) : x->t != 's' && x->n == y->n); } /* el color puede volver en mayúsculas */
/* Escribe y espera a que el propio aparato confirme. NULL si se hizo. *vivo queda a 0 si la conexión se cortó. */
static const char *ejecuta(Ap *a, const Orden *o, int *vivo) {
    Dato d[8]; int n; pthread_mutex_lock(&M); const char *e = traduce(a, o, d, &n); pthread_mutex_unlock(&M); if (e) return e;
    Buf b = { 0 }; if (a->s.v == 33) buf_f(&b, "{\"devId\":\"%s\",\"uid\":\"%s\",\"t\":\"%.0f\",\"dps\":{", a->id, a->id, s_pared()); else buf_f(&b, "{\"protocol\":5,\"t\":%.0f,\"data\":{\"dps\":{", floor(s_pared()));
    for (int i = 0; i < n; i++) { buf_f(&b, "%s\"%d\":", i ? "," : "", d[i].k); if (d[i].t == 's') buf_q(&b, d[i].s); else if (d[i].t == 'b') buf_f(&b, d[i].n != 0 ? "true" : "false"); else buf_f(&b, "%.0f", d[i].n); }
    buf_f(&b, a->s.v == 33 ? "}}" : "}}}"); if (manda(a, a->s.v == 33 ? 7 : 13, &b)) { *vivo = 0; return "no responde"; }
    double ini = s_boot(); int preguntado = 0;
    for (;;) {
        int bien = 1; pthread_mutex_lock(&M); for (int i = 0; i < n; i++) bien &= igual(dato(a, d[i].k), &d[i]); pthread_mutex_unlock(&M); if (bien) return NULL;
        double t = s_boot() - ini; if (t >= CONFIRMA) return "no confirmó el cambio";
        if (t >= 1 && !preguntado) { preguntado = 1; if (consulta(a)) { *vivo = 0; return "no responde"; } }
        struct pollfd p = { a->s.fd, POLLIN, 0 }; if (poll(&p, 1, (int)(((preguntado ? CONFIRMA : 1) - t) * 1000) + 1) == 1 && recibe(a) < 0) { *vivo = 0; return "no responde"; }
    }
}

/* ---------- órdenes ---------- */
static void contesta(int n, const char *mal) { if (n < 1) return; Buf b = { 0 }; buf_f(&b, "{\"n\":%d,\"ok\":%s,\"texto\":", n, *mal ? "false" : "true"); buf_q(&b, *mal ? mal : "hecho"); buf_f(&b, "}"); decir("resultado ", b.p); free(b.p); }
static void acaba(int l, const Ap *a, const char *e) { /* con M tomado: una parte de una orden terminó; la última contesta */
    size_t k = strlen(lote[l].mal); if (e) snprintf(lote[l].mal + k, sizeof lote[l].mal - k, "%s%s: %s", k ? "; " : "", a->nom, e);
    if (--lote[l].faltan == 0) contesta(lote[l].n, lote[l].mal);
}
static void orden(const Json *j) {
    const char *id = json_str(j, "id", ""), *color = json_str(j, "color", ""); int n = (int)json_num(j, "n", 0), luces = !strcmp(id, "luces"), l = 0, hay = 0;
    Orden o = { .n = n, .on = json_bool(j, "on", -1), .bri = (int)lim(json_num(j, "bri", -1), -1, 101), .vel = (int)lim(json_num(j, "vel", -1), -1, 101), .toque = json_get(j, "toque") != NULL }; snprintf(o.color, sizeof o.color, "%s", color);
    if (o.bri > 100 || (*color && (strlen(color) != 7 || *color != '#' || strspn(color + 1, "0123456789abcdefABCDEF") != 6))) { contesta(n, "orden no válida"); return; }
    if (!o.bri || !o.vel) { o.on = 0; o.bri = o.vel = -1; *o.color = 0; }
    if (o.on < 0 && o.bri < 0 && o.vel < 0 && !*o.color) { contesta(n, "orden vacía"); return; }
    pthread_mutex_lock(&M); while (l < 8 && lote[l].faltan) l++;
    if (l == 8) { pthread_mutex_unlock(&M); contesta(n, "demasiadas órdenes a la vez"); despierta(aviso); return; }
    lote[l].faltan = 1; lote[l].n = n; *lote[l].mal = 0; o.lote = l; /* uno de más, para que no conteste antes de repartir todas */
    for (int i = 0; i < nap; i++) {
        Ap *a = &ap[i]; Canal c[MAXCANAL]; int k = mandos(a, c);
        for (int q = 0; q < k; q++) {
            char yo[48]; if (*c[q].n) snprintf(yo, sizeof yo, "%s/%d", a->id, c[q].sw); else snprintf(yo, sizeof yo, "%s", a->id);
            if (luces ? !c[q].luz || !a->linea : strcmp(yo, id)) continue;
            hay = 1; lote[l].faltan++; o.c = c[q]; if (!a->linea) acaba(l, a, "no responde"); else if (a->nc == MAXCOLA) acaba(l, a, "demasiadas órdenes a la vez"); else { a->cola[a->nc++] = o; despierta(a->ev); }
        }
    }
    if (!hay) snprintf(lote[l].mal, sizeof lote[l].mal, "%s", luces ? "no hay luces conectadas" : "ese aparato no responde");
    if (--lote[l].faltan == 0) contesta(n, lote[l].mal);
    pthread_mutex_unlock(&M); despierta(aviso); /* aunque falle: la pantalla ya había pintado el cambio */
}

/* ---------- dónde está cada uno ---------- */
static int barre(void) { /* direcciones de la red de casa con el puerto de Tuya abierto; con B tomado. 0 si aún no hay red */
    char red[16] = ""; const char *e = getenv("TUYA_RED"); nab = 0;
    if (e && *e) snprintf(red, sizeof red, "%s", e);
    else { /* no envía nada: solo pregunta al núcleo qué dirección usaría */
        struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons(9) }, y; socklen_t k = sizeof y; inet_pton(AF_INET, "192.0.2.1", &d.sin_addr); int s = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0); if (s < 0) return 0;
        if (!connect(s, (struct sockaddr *)&d, sizeof d) && !getsockname(s, (struct sockaddr *)&y, &k)) { uint32_t i = ntohl(y.sin_addr.s_addr); if (i >> 24 == 10 || i >> 20 == 0xac1 || i >> 16 == 0xc0a8) snprintf(red, sizeof red, "%u.%u.%u", i >> 24, i >> 16 & 255, i >> 8 & 255); }
        close(s); if (!*red) return 0;
    }
    for (int x = 1; x < 255; x += RAFAGA) {
        struct pollfd p[RAFAGA]; double fin = s_boot() + 1.5; int vivos = 0;
        for (int i = 0; i < RAFAGA; i++) {
            char ip[24]; struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons((uint16_t)puerto) }; p[i] = (struct pollfd){ -1, POLLOUT, 0 }; if (x + i > 254) continue;
            snprintf(ip, sizeof ip, "%s.%d", red, x + i); if (inet_pton(AF_INET, ip, &d.sin_addr) != 1) continue;
            int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0); if (fd < 0) continue;
            if (connect(fd, (struct sockaddr *)&d, sizeof d) && errno != EINPROGRESS) { close(fd); continue; }
            p[i].fd = fd; vivos++;
        }
        for (double q; vivos && (q = fin - s_boot()) > 0 && poll(p, RAFAGA, (int)(q * 1000) + 1) > 0;) for (int i = 0; i < RAFAGA; i++) if (p[i].fd >= 0 && p[i].revents) {
            int er = 0; socklen_t k = sizeof er; getsockopt(p[i].fd, SOL_SOCKET, SO_ERROR, &er, &k); if (!er && nab < MAXABIERTAS) snprintf(abiertas[nab++], sizeof *abiertas, "%.11s.%d", red, x + i);
            close(p[i].fd); p[i].fd = -1; vivos--;
        }
        for (int i = 0; i < RAFAGA; i++) if (p[i].fd >= 0) close(p[i].fd);
    }
    return 1;
}
static int localiza(Ap *a) { /* cambió de dirección o es nuevo: prueba su clave en los equipos que tienen abierto el puerto */
    pthread_mutex_lock(&B); int r = -1;
    if (s_boot() - barrido > 120) {
        if (!barre()) { pthread_mutex_unlock(&B); return -1; }
        barrido = s_boot() - (nab ? 0 : 105); /* sin equipos todavía (p. ej. Wi-Fi recién levantado): reintenta en 15 s */
    }
    for (int i = 0; i < nab && r; i++) {
        int ocupada = 0; pthread_mutex_lock(&M); for (int k = 0; k < nap; k++) ocupada |= &ap[k] != a && ap[k].linea && !strcmp(ap[k].ip, abiertas[i]); pthread_mutex_unlock(&M); if (ocupada) continue;
        for (int v = a->ver ? a->ver : 35; v >= 33 && r; v--) { if (!abre(a, abiertas[i], v)) { pthread_mutex_lock(&M); snprintf(a->ip, sizeof a->ip, "%s", abiertas[i]); a->ver = v; pthread_mutex_unlock(&M); r = 0; } if (a->ver) break; }
    }
    pthread_mutex_unlock(&B); return r;
}
static void guarda_sitios(void) { /* las direcciones, aparte de las claves: así el archivo de claves no se reescribe nunca */
    Buf b = { 0 }; pthread_mutex_lock(&M);
    if (!saliendo) {
        buf_f(&b, "{"); for (int i = 0, k = 0; i < nap; i++) if (*ap[i].ip && ap[i].ver) buf_f(&b, "%s\"%s\":{\"ip\":\"%s\",\"ver\":%d}", k++ ? "," : "", ap[i].id, ap[i].ip, ap[i].ver);
        buf_f(&b, "}"); if (guardar("sitios.json", b.p, b.n)) fprintf(stderr, "tuya: no se pudieron guardar las direcciones: %s\n", strerror(errno));
    }
    pthread_mutex_unlock(&M); free(b.p);
}

/* ---------- la vida de un aparato ---------- */
static void vive(Ap *a) { /* hasta que se corta */
    double ultimo = s_boot(), latido = ultimo + 10; int vivo = 1; pthread_mutex_lock(&M); a->linea = 1; a->nc = 0; pthread_mutex_unlock(&M); despierta(aviso);
    while (vivo) {
        double t = s_boot(); if (t >= latido) { Buf b = { 0 }; if (a->s.v == 33) buf_f(&b, "{\"gwId\":\"%s\",\"devId\":\"%s\"}", a->id, a->id); else buf_f(&b, "{}"); latido = t + 10; if (manda(a, 9, &b)) break; }
        if (t - ultimo > 30) break;
        struct pollfd p[2] = { { a->s.fd, POLLIN, 0 }, { a->ev, POLLIN, 0 } }; if (poll(p, 2, (int)(lim(latido - t, 0, 10) * 1000) + 1) < 0 && errno != EINTR) break;
        if (p[0].revents) { if (recibe(a) < 0) break; ultimo = s_boot(); }
        if (p[1].revents) vacia(a->ev);
        for (;;) {
            Orden o; pthread_mutex_lock(&M); int hay = a->nc > 0; if (hay) { o = a->cola[0]; memmove(a->cola, a->cola + 1, sizeof o * (size_t)--a->nc); } pthread_mutex_unlock(&M); if (!hay) break;
            const char *e = vivo ? ejecuta(a, &o, &vivo) : "no responde"; pthread_mutex_lock(&M); acaba(o.lote, a, e); pthread_mutex_unlock(&M); despierta(aviso); if (vivo) ultimo = s_boot();
        }
    }
    pthread_mutex_lock(&M); a->linea = 0; for (int i = 0; i < a->nc; i++) acaba(a->cola[i].lote, a, "no responde"); a->nc = 0; pthread_mutex_unlock(&M); suelta(a); despierta(aviso);
}
static void *hilo(void *x) {
    Ap *a = x; int fallos = 0;
    for (;;) {
        char ip[16]; int ver, r = -1; pthread_mutex_lock(&M); memcpy(ip, a->ip, sizeof ip); ver = a->ver; pthread_mutex_unlock(&M);
        if (*ip && ver) r = abre(a, ip, ver);
        if (r && (!*ip || fallos >= 2) && !(r = localiza(a))) guarda_sitios();
        if (r) { if (fallos++ == 0) fprintf(stderr, "tuya: «%s» no responde\n", a->nom); } else { fallos = 0; fprintf(stderr, "tuya: «%s» conectado\n", a->nom); vive(a); fprintf(stderr, "tuya: «%s» se desconectó\n", a->nom); }
        struct timespec t = { fallos > 5 ? 120 : 3 << fallos, 0 }; nanosleep(&t, NULL);
    }
    return NULL;
}

/* ---------- lo que ve la interfaz ---------- */
typedef struct { const Ap *a; Canal c; } Mando;
static int va_antes(const void *x, const void *y) { const Mando *p = x, *q = y; int r = q->c.luz - p->c.luz; if (!r) r = strcmp(p->a->cuarto, q->a->cuarto); if (!r) r = strcmp(p->a->nom, q->a->nom); return r ? r : p->c.sw - q->c.sw; }
static void publica(void) {
    static Mando m[MAXAP * MAXCANAL]; int n = 0; Buf b = { 0 }; pthread_mutex_lock(&M);
    for (int i = 0; i < nap; i++) { Canal c[MAXCANAL]; int k = mandos(&ap[i], c); for (int q = 0; q < k; q++) m[n++] = (Mando){ &ap[i], c[q] }; }
    qsort(m, (size_t)n, sizeof *m, va_antes); buf_f(&b, "{\"propios\":%d,\"lights\":{\"ok\":true,\"demo\":false,\"items\":[", nap);
    for (int i = 0; i < n && i < MAXMANDO && b.n < 5500; i++) { /* cabe siempre en un mensaje para rory-hw */
        const Ap *a = m[i].a; const Canal *c = &m[i].c; int on, bri; char color[8], nom[56]; estado(a, c, &on, &bri, color); if (*c->nom) snprintf(nom, sizeof nom, "%s", c->nom); else snprintf(nom, sizeof nom, "%s%s%s", a->nom, *c->n ? " " : "", c->n);
        buf_f(&b, "%s{\"id\":\"%s", i ? "," : "", a->id); if (*c->n) buf_f(&b, "/%d", c->sw); buf_f(&b, "\",\"name\":"); buf_q(&b, nom); buf_f(&b, ",\"room\":"); buf_q(&b, a->cuarto);
        buf_f(&b, ",\"kind\":\"%s\",\"on\":%s,\"ok\":%s,\"bri\":%d,\"can_bri\":%s,\"can_color\":%s,\"color\":\"%s\"", c->luz ? "bulb" : "plug", on && a->linea ? "true" : "false", a->linea ? "true" : "false", bri, c->bri || c->vel ? "true" : "false", c->col ? "true" : "false", color);
        if (c->vel) buf_f(&b, ",\"vel\":%d,\"vels\":%d", vel_lee(a, c), c->vels);
        buf_f(&b, "}");
    }
    pthread_mutex_unlock(&M); buf_f(&b, "]}}"); decir("luces ", b.p); free(b.p);
}

/* ---------- la lista con las claves ---------- */
static int entero(const Json *j, const char *k, int a, int b, int d) { double v = json_num(j, k, d); return v >= a && v <= b ? (int)v : d; }
static int de_casa(const char *ip) { struct in_addr x; if (inet_pton(AF_INET, ip, &x) != 1) return 0; uint32_t i = ntohl(x.s_addr); return i >> 24 == 10 || i >> 20 == 0xac1 || i >> 16 == 0xc0a8 || (puerto != 6668 && i >> 24 == 127); } /* 127: solo en las pruebas */
static int un_aparato(const Json *j, Ap *a) { /* 0 si se entiende */
    const char *id = json_str(j, "id", ""), *cl = json_str(j, "clave", ""), *ip = json_str(j, "ip", ""); size_t n = strlen(id); memset(a, 0, sizeof *a);
    if (n < 8 || n > 32 || strspn(id, "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") != n || strlen(cl) != 16 || !*json_str(j, "nom", "")) return -1;
    memcpy(a->id, id, n); memcpy(a->clave, cl, 16); snprintf(a->nom, sizeof a->nom, "%s", json_str(j, "nom", "")); snprintf(a->cuarto, sizeof a->cuarto, "%s", json_str(j, "cuarto", ""));
    int v = entero(j, "ver", 33, 35, 0); if (v && de_casa(ip)) { snprintf(a->ip, sizeof a->ip, "%s", ip); a->ver = v; }
    const Json *l = json_get(j, "mandos"); for (const Json *k = l && l->t == 'a' ? l->kid : NULL; k && a->nfijo < MAXCANAL; k = k->next) {
        Canal c = { .sw = entero(k, "sw", 1, 255, 0), .luz = entero(k, "luz", 0, 1, 0), .bri = entero(k, "bri", 1, 255, 0), .b0 = entero(k, "b0", 0, 1 << 20, 10), .b1 = entero(k, "b1", 1, 1 << 20, 1000), .temp = entero(k, "temp", 1, 255, 0), .t0 = entero(k, "t0", 0, 1 << 20, 0), .t1 = entero(k, "t1", 1, 1 << 20, 1000),
                    .col = entero(k, "col", 1, 255, 0), .v2 = entero(k, "v2", 0, 1, 0), .modo = entero(k, "modo", 1, 255, 0), .vel = entero(k, "vel", 1, 255, 0), .vels = entero(k, "vels", 2, 6, 3) };
        snprintf(c.n, sizeof c.n, "%.3s", json_str(k, "n", "")); snprintf(c.nom, sizeof c.nom, "%s", json_str(k, "nom", "")); if (!c.sw || c.b1 <= c.b0 || c.t1 <= c.t0 || (c.col && !c.modo)) return -1;
        /* Mandos guardados antes del cambio de nombres. */
        if (!strcasecmp(a->nom, "apagador sala/frente")) {
            if (!strcasecmp(c.nom, "apagador sala")) strcpy(c.nom, "luz sala");
            else if (!strcasecmp(c.nom, "apagador frente")) strcpy(c.nom, "luz frente");
        }
        a->fijo[a->nfijo++] = c;
    }
    return 0;
}
/* Llegan de uno en uno; solo con el último se cambia la lista entera, de una vez. Devuelve 1 si hay lista nueva. */
static int importa(const Json *j, const char *crudo) {
    static Buf b; static int toca; int i = entero(j, "i", 0, MAXAP - 1, -1), de = entero(j, "de", 0, MAXAP, -1), bien = 0, nueva = 0; static Ap x; const char *p = strstr(crudo, "\"ap\":{");
    if (i == 0) { if (b.p) explicit_bzero(b.p, b.cap); b.n = 0; toca = 0; }
    if (i == 0 && de == 0) {
        pthread_mutex_lock(&M); saliendo = 1; bien = nueva = 1; char r[400]; const char *q[] = { "aparatos.json", "aparatos.json.antes", "sitios.json", "sitios.json.antes" };
        for (int k = 0; k < 4; k++) { snprintf(r, sizeof r, "%s/%s", casa, q[k]); if (unlink(r) && errno != ENOENT) bien = nueva = 0; }
        if (!nueva) saliendo = 0;
        pthread_mutex_unlock(&M);
    } else if (de > 0 && i >= 0 && i < de && i == toca && p && !un_aparato(json_get(j, "ap"), &x)) {
        const char *f = strrchr(p, '}'); size_t n = f ? (size_t)(f - p) - 5 : 0; char *c = n ? strndup(p + 5, n) : NULL; Json *v = json_parse(c); /* «ap» es el último campo: hasta la llave de fuera */
        if (v) {
            if (b.cap < ARCHIVO) { char *g = realloc(b.p, ARCHIVO); if (g) { b.p = g; b.cap = ARCHIVO; } } /* de una vez, para no dejar copias por la memoria */
            if (b.cap >= ARCHIVO && b.n + n + 8 < ARCHIVO) { buf_f(&b, "%s%s", i ? "," : "[", c); toca++; bien = 1; }
            if (bien && toca == de) {
                buf_f(&b, "]"); bien = nueva = !guardar("aparatos.json", b.p, b.n); toca = 0; explicit_bzero(b.p, b.cap); b.n = 0;
                if (nueva) {
                    pthread_mutex_lock(&M); saliendo = 1; char r[400]; const char *q[] = { "aparatos.json.antes", "sitios.json", "sitios.json.antes" };
                    for (int k = 0; k < 3; k++) { snprintf(r, sizeof r, "%s/%s", casa, q[k]); unlink(r); } /* sin copias de claves viejas ni direcciones viejas */
                    pthread_mutex_unlock(&M);
                }
            }
        }
        if (c) { explicit_bzero(c, n); free(c); }
        json_free(v);
    }
    explicit_bzero(&x, sizeof x); if (!bien) toca = -1;
    char r[64]; snprintf(r, sizeof r, "{\"i\":%d,\"ok\":%s,\"fin\":%s}", i, bien ? "true" : "false", nueva ? "true" : "false"); decir("guardado ", r); return nueva;
}
static void carga(void) {
    char *t = cargar("aparatos.json", ARCHIVO), *s = cargar("sitios.json", ARCHIVO); Json *j = json_parse(t), *q = json_parse(s);
    for (const Json *k = j && j->t == 'a' ? j->kid : NULL; k && nap < MAXAP; k = k->next) {
        Ap *a = &ap[nap]; int rep = 0; if (un_aparato(k, a)) { fprintf(stderr, "tuya: un aparato guardado no se entiende\n"); continue; }
        for (int i = 0; i < nap; i++) rep |= !strcmp(ap[i].id, a->id); if (rep) continue;
        const Json *z = json_get(q, a->id); int v = entero(z, "ver", 33, 35, 0); if (v && de_casa(json_str(z, "ip", ""))) { snprintf(a->ip, sizeof a->ip, "%s", json_str(z, "ip", "")); a->ver = v; }
        if ((a->ev = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK)) >= 0) nap++;
    }
    if (t) { explicit_bzero(t, strlen(t)); free(t); }
    free(s); json_free(j); json_free(q);
}

int main(void) {
    servicio(); const char *p = getenv("TUYA_PUERTO"); if (p && atoi(p) > 0 && atoi(p) < 65536) puerto = atoi(p);
    aviso = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK); if (aviso < 0 || psa_crypto_init()) { fprintf(stderr, "tuya: el cifrado no arrancó\n"); return 1; }
    carga(); fprintf(stderr, "tuya: %d aparatos guardados en el Echo\n", nap); despierta(aviso);
    pthread_attr_t at; pthread_attr_init(&at); pthread_attr_setstacksize(&at, 256 * 1024);
    for (int i = 0; i < nap; i++) { pthread_t h; if (pthread_create(&h, &at, hilo, &ap[i])) { fprintf(stderr, "tuya: no se pudo atender un aparato\n"); return 1; } pthread_detach(h); }
    for (;;) {
        struct pollfd q[2] = { { HW, POLLIN, 0 }, { aviso, POLLIN, 0 } }; if (poll(q, 2, -1) < 0 && errno != EINTR) return 1;
        if (q[0].revents) {
            static char m[MAX_ORDEN + 100]; ssize_t n = recv(HW, m, sizeof m - 1, MSG_DONTWAIT); if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) return 0;
            if (n > 0) {
                m[n] = 0; Json *j = json_parse(m); const char *op = json_str(j, "m", ""); int nueva = 0;
                if (!strcmp(op, "luz")) orden(j); else if (!strcmp(op, "tuya")) nueva = importa(j, m); else if (!strcmp(json_str(j, "op", ""), "estado")) despierta(aviso);
                json_free(j); explicit_bzero(m, (size_t)n); if (nueva) { fprintf(stderr, "tuya: lista nueva; se vuelve a empezar\n"); return 0; } /* rory-hw lo levanta enseguida con la lista nueva */
            }
        }
        if (q[1].revents) { vacia(aviso); publica(); struct timespec t = { 0, 100000000 }; nanosleep(&t, NULL); } /* varios cambios seguidos van en un mensaje */
    }
}
