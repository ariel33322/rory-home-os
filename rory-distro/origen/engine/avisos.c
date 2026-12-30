#include "avisos.h"
#include "config.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define DIA 86400e3
#define CADUCA 600e3       /* un «terminó» de hace más de 10 minutos no interrumpe */
#define ENTRE_SONIDOS 3000
const char *av_tipos[] = { "fin", "pregunta", "fallo", "limite", "permiso", "permiso_vencido", "permiso_incierto" };
const char *av_grupos[] = { "fin", "permiso", "error" };
const char *av_agentes[] = { "claude", "codex", "gemini" };
static const char *quien[] = { "Claude Code", "Codex", "Gemini CLI" };

static double num(const Json *j, const char *k, double d, double lo, double hi) { double v = json_num(j, k, d); return v < lo ? lo : v > hi ? hi : v; }
int av_grupo(int t) { return t == AV_FIN ? AV_G_FIN : t == AV_FALLO || t == AV_LIMITE ? AV_G_ERROR : AV_G_PERMISO; }
static int es_permiso(int t) { return t >= AV_PERMISO; }
void av_limpia(char *o, size_t n, const char *s) {
    size_t w = 0; int marcas = 0; const unsigned char *p = (const unsigned char *)s;
    while (*p) {
        int l = *p < 0x80 ? 1 : *p >= 0xc2 && *p < 0xe0 ? 2 : (*p & 0xf0) == 0xe0 ? 3 : *p >= 0xf0 && *p < 0xf5 ? 4 : 0, ok = l > 0; uint32_t c = l == 1 ? *p : l ? *p & (0xffu >> (l + 1)) : 0;
        for (int i = 1; ok && i < l; i++) { if ((p[i] & 0xc0) != 0x80) ok = 0; else c = c << 6 | (p[i] & 63); }
        if (!ok) { p++; continue; }
        if ((l == 3 && c < 0x800) || (l == 4 && (c < 0x10000 || c > 0x10ffff)) || (c >= 0xd800 && c < 0xe000)) ok = 0;
        if (c < 32 || (c >= 0x7f && c < 0xa0) || c == 0xad || c == 0x61c || c == 0x180e || (c >= 0x200b && c < 0x2010) || (c >= 0x2028 && c < 0x202f) || (c >= 0x2060 && c < 0x2070) || (c >= 0xfe00 && c < 0xfe10) || c == 0xfeff || (c >= 0xfff0 && c < 0x10000) || c >= 0xe0000) ok = 0;
        int marca = (c >= 0x300 && c < 0x370) || (c >= 0x1ab0 && c < 0x1b00) || (c >= 0x1dc0 && c < 0x1e00) || (c >= 0x20d0 && c < 0x2100) || (c >= 0xfe20 && c < 0xfe30);
        if (marca && ++marcas > 2) ok = 0;
        if (!marca) marcas = 0;
        if (ok) { if (w + (size_t)l >= n) break; memcpy(o + w, p, (size_t)l); w += (size_t)l; }
        p += l;
    }
    o[w] = 0;
}
void av_init(Avisos *a) { memset(a, 0, sizeof *a); av_leer_cfg(a, NULL); a->visible = 1; a->volumen = 1; a->sono = -1e9; }
void av_leer_cfg(Avisos *a, const Json *j) {
    AvCfg *c = &a->c; const Json *t = json_get(j, "tipos"), *s = json_get(j, "sonidos"), *h = json_get(j, "horario");
    c->activo = json_bool(j, "activo", 1); c->sonido = json_bool(j, "sonido", 1); c->proyecto = json_bool(j, "proyecto", 1); c->segundos = (int)num(j, "segundos", 6, 3, 20);
    for (int i = 0; i < AV_INCIERTO; i++) c->tipos[i] = json_bool(t, av_tipos[i], i != AV_PERMISO); /* como en la laptop: el permiso avisa a los 15 minutos */
    for (int i = 0; i < AV_GRUPOS; i++) c->sonidos[i] = json_bool(s, av_grupos[i], 1);
    c->horario = json_bool(h, "activo", 0); c->desde = (int)num(h, "desde", 22 * 60, 0, 1439); c->hasta = (int)num(h, "hasta", 7 * 60, 0, 1439); c->dias = (int)num(h, "dias", 127, 0, 127);
}
#define B(v) ((v) ? "true" : "false")
void av_escribir_cfg(const Avisos *a, Buf *b) {
    const AvCfg *c = &a->c;
    buf_f(b, "{\"version\":1,\"activo\":%s,\"sonido\":%s,\"proyecto\":%s,\"segundos\":%d,\"tipos\":{", B(c->activo), B(c->sonido), B(c->proyecto), c->segundos);
    for (int i = 0; i < AV_INCIERTO; i++) buf_f(b, "%s\"%s\":%s", i ? "," : "", av_tipos[i], B(c->tipos[i]));
    buf_f(b, "},\"sonidos\":{"); for (int i = 0; i < AV_GRUPOS; i++) buf_f(b, "%s\"%s\":%s", i ? "," : "", av_grupos[i], B(c->sonidos[i]));
    buf_f(b, "},\"horario\":{\"activo\":%s,\"desde\":%d,\"hasta\":%d,\"dias\":%d}}", B(c->horario), c->desde, c->hasta, c->dias);
}
static void emite(Avisos *a, Buf *b) { if (a->ev && b->p) a->ev(a->quien, b->p); free(b->p); }
static AvLap *laptop(Avisos *a, const char *id) { for (int i = 0; i < a->nl; i++) if (!strcmp(a->l[i].id, id)) return &a->l[i]; return NULL; }
Aviso *av_busca(Avisos *a, const char *lap, double id) { for (int i = 0; i < a->n; i++) if (a->v[i].id == id && !strcmp(a->v[i].lap, lap)) return &a->v[i]; return NULL; }
static void quita(Avisos *a, int i) { memmove(&a->v[i], &a->v[i + 1], (size_t)(a->n - i - 1) * sizeof(Aviso)); a->n--; }
const char *av_nombre(const Avisos *a, const char *lap) { for (int i = 0; i < a->nl; i++) if (!strcmp(a->l[i].id, lap)) return a->l[i].nombre; return ""; }
int av_laptops(Avisos *a, const Json *lista) {
    AvLap viejo[AV_LAPS]; int nv = a->nl; memcpy(viejo, a->l, sizeof viejo); a->nl = 0;
    for (const Json *k = lista ? lista->kid : NULL; k && a->nl < AV_LAPS; k = k->next) {
        AvLap x = { 0 }; snprintf(x.id, sizeof x.id, "%s", json_str(k, "id", "")); if (!*x.id || laptop(a, x.id)) continue;
        for (int i = 0; i < nv; i++) if (!strcmp(viejo[i].id, x.id)) x = viejo[i];
        av_limpia(x.nombre, sizeof x.nombre, json_str(k, "nombre", "")); av_limpia(x.ultima, sizeof x.ultima, json_str(k, "ultima", "")); x.enlinea = json_bool(k, "enlinea", 0); a->l[a->nl++] = x;
    }
    for (int i = a->n - 1; i >= 0; i--) if (!laptop(a, a->v[i].lap)) quita(a, i);
    return 1;
}
int av_dudoso(const Avisos *a, const Aviso *v) {
    if (!es_permiso(v->tipo) || v->resuelto) return 0;
    if (v->tipo == AV_INCIERTO) return 1;
    for (int i = 0; i < a->nl; i++) if (!strcmp(a->l[i].id, v->lap)) return !a->l[i].enlinea;
    return 1;
}
static int interesa(const Avisos *a, const Aviso *v) { /* quien pide ver los permisos al momento también ve el recordatorio */
    const AvCfg *c = &a->c; return c->activo && (es_permiso(v->tipo) ? (v->tipo == AV_PERMISO ? c->tipos[AV_PERMISO] : c->tipos[AV_VENCIDO] || c->tipos[AV_PERMISO]) : c->tipos[v->tipo]);
}
static int cuenta(const Avisos *a, const Aviso *v) { return interesa(a, v) && !v->leido && !v->resuelto && !av_dudoso(a, v); }
int av_pendientes(const Avisos *a, int *grupo) {
    int n = 0, g = AV_G_FIN; for (int i = 0; i < a->n; i++) if (cuenta(a, &a->v[i])) { int k = av_grupo(a->v[i].tipo); n++; if (k == AV_G_PERMISO || g == AV_G_FIN) g = k; }
    if (grupo) *grupo = g;
    return n;
}
static int pone(Avisos *a, const char *lap, const Json *j, double now, int foto) {
    double id = json_num(j, "id", -1), rev = json_num(j, "rev", -1), edad = num(j, "edad", 0, 0, 365 * 86400.); int tipo = find(av_tipos, AV_TIPOS, json_str(j, "tipo", NULL), -1), ag = find(av_agentes, 3, json_str(j, "agente", NULL), -1);
    if (id < 1 || id > 9e15 || floor(id) != id || rev < 0 || tipo < 0 || ag < 0) return -1;
    if (edad * 1e3 > DIA) return 0;
    Aviso *v = av_busca(a, lap, id); int es_nuevo = !v;
    if (v && !foto && rev <= v->rev) return 0; /* repetido o atrasado */
    if (!v) {
        if (a->n == AV_MAX) { /* sobra el más viejo; antes uno ya resuelto o leído que un permiso vivo */
            int k = 0; double peor = -1; for (int i = 0; i < a->n; i++) { double p = now - a->v[i].t + (cuenta(a, &a->v[i]) ? 0 : DIA); if (p > peor) { peor = p; k = i; } }
            quita(a, k);
        }
        v = &a->v[a->n++]; memset(v, 0, sizeof *v); snprintf(v->lap, sizeof v->lap, "%s", lap); v->id = id;
    }
    v->rev = rev; v->tipo = tipo; v->agente = ag; v->t = now - edad * 1e3; v->resuelto = !strcmp(json_str(j, "estado", ""), "resuelto"); av_limpia(v->proyecto, sizeof v->proyecto, json_str(j, "proyecto", ""));
    int leido = json_bool(j, "leido", 0); if (v->leido && !leido && foto) { Buf b = { 0 }; buf_f(&b, "{\"ev\":\"aviso_leido\",\"lap\":\"%s\",\"id\":%.0f}", lap, id); emite(a, &b); } /* se leyó sin conexión */
    v->leido |= leido; if (es_nuevo) v->nuevo = !json_bool(j, "mostrado", 0);
    if (v->leido || v->resuelto) v->nuevo = 0;
    return 0;
}
int av_mensaje(Avisos *a, const char *lap, const Json *m, double now) {
    AvLap *l = laptop(a, lap); const char *op = json_str(m, "m", ""); double rev = json_num(m, "rev", -1); if (!l) return -1;
    if (!strcmp(op, "instantanea")) { /* sustituye todo lo que se sabía de esa laptop: lo que no viene, ya no existe */
        const Json *k = json_get(m, "avisos"); double ids[AV_MAX]; int n = 0; if (!k || k->t != 'a' || rev < 0) return -1;
        for (k = k->kid; k && n < AV_MAX; k = k->next) { if (pone(a, lap, k, now, 1)) return -1; ids[n++] = json_num(k, "id", -1); }
        for (int i = a->n - 1; i >= 0; i--) if (!strcmp(a->v[i].lap, lap)) { int esta = 0; for (int q = 0; q < n; q++) esta |= ids[q] == a->v[i].id; if (!esta) quita(a, i); }
        l->rev = rev; l->dicho = -1; return 0;
    }
    if (!strcmp(op, "aviso")) { const Json *k = json_get(m, "aviso"); if (!k || pone(a, lap, k, now, 0)) return -1; rev = json_num(k, "rev", -1); if (rev > l->rev) l->rev = rev; return 0; }
    if (!strcmp(op, "quitar")) { double id = json_num(m, "id", -1); for (int i = a->n - 1; i >= 0; i--) if (a->v[i].id == id && !strcmp(a->v[i].lap, lap) && rev > a->v[i].rev) quita(a, i); if (rev > l->rev) l->rev = rev; return rev < 0 ? -1 : 0; }
    return -1;
}
void av_titulo(const Aviso *v, char *o, size_t n) {
    static const char *q[] = { "terminó la tarea", "espera tu respuesta", "se detuvo por un error", "alcanzó su límite de uso", "pide permiso", "sigue esperando tu permiso", "pidió permiso, sin confirmar" };
    snprintf(o, n, "%s %s", quien[v->agente], v->resuelto && es_permiso(v->tipo) ? "· permiso ya resuelto" : q[v->tipo]);
}
void av_detalle(const Avisos *a, const Aviso *v, char *o, size_t n) {
    const char *l = av_nombre(a, v->lap); snprintf(o, n, "%s%s%s", a->c.proyecto && *v->proyecto ? v->proyecto : "", a->c.proyecto && *v->proyecto && *l ? " · " : "", l);
}
void av_leido(Avisos *a, Aviso *v) { if (v->leido) return; v->leido = 1; v->nuevo = 0; Buf b = { 0 }; buf_f(&b, "{\"ev\":\"aviso_leido\",\"lap\":\"%s\",\"id\":%.0f}", v->lap, v->id); emite(a, &b); }
void av_leidos(Avisos *a) {
    for (int i = 0; i < a->n; i++) a->v[i].leido = 1, a->v[i].nuevo = 0;
    for (int i = 0; i < a->nl; i++) { Buf b = { 0 }; buf_f(&b, "{\"ev\":\"avisos_leidos\",\"lap\":\"%s\",\"hasta\":%.0f}", a->l[i].id, a->l[i].rev); emite(a, &b); }
}
int av_callado(const Avisos *a, double now, const struct tm *t) {
    if (a->dnd) return 1;
    if (now < a->silencio) return 2;
    const AvCfg *c = &a->c; if (!c->horario || c->desde == c->hasta) return 0;
    int m = t->tm_hour * 60 + t->tm_min, d = (t->tm_wday + 6) % 7, ayer = (d + 6) % 7; /* el día es aquel en que empieza el horario */
    if (c->desde < c->hasta) return m >= c->desde && m < c->hasta && c->dias >> d & 1 ? 3 : 0;
    return (m >= c->desde && c->dias >> d & 1) || (m < c->hasta && c->dias >> ayer & 1) ? 3 : 0;
}
static void tarjeta(Avisos *a, double now, double epoch) {
    Buf b = { 0 }; Aviso *v = a->tar.n ? av_busca(a, a->tar.lap, a->tar.id) : NULL; char t[96], d[160], h[8]; if (!v) { a->tar.n = 0; buf_f(&b, "{\"ev\":\"aviso_tarjeta\",\"on\":false}"); emite(a, &b); return; }
    time_t s = (time_t)(epoch - (now - v->t) / 1e3); struct tm tm; localtime_r(&s, &tm); strftime(h, sizeof h, "%H:%M", &tm); av_titulo(v, t, sizeof t); av_detalle(a, v, d, sizeof d);
    buf_f(&b, "{\"ev\":\"aviso_tarjeta\",\"on\":true,\"titulo\":"); buf_q(&b, t); Buf x = { 0 }; buf_f(&x, "%s%s%s", d, *d ? " · " : "", h); if (a->tar.n > 1) buf_f(&x, " · y %d más", a->tar.n - 1); buf_f(&b, ",\"detalle\":"); buf_q(&b, x.p); free(x.p); buf_f(&b, "}"); emite(a, &b);
}
void av_tarjeta_fuera(Avisos *a) { a->tar.n = 0; }
int av_paso(Avisos *a, double now, double epoch, const struct tm *t, int ocupado) {
    int cambio = 0;
    for (int i = a->n - 1; i >= 0; i--) if (now - a->v[i].t > DIA) { quita(a, i); cambio = 1; }
    if (a->ban.n) { Aviso *v = av_busca(a, a->ban.lap, a->ban.id); if (!v || !cuenta(a, v) || now >= a->ban.hasta || !a->visible) { a->ban.n = 0; cambio = 1; } }
    if (a->tar.n) { Aviso *v = av_busca(a, a->tar.lap, a->tar.id); if (!v || !cuenta(a, v) || a->visible || now - v->t > 7200e3) { a->tar.n = 0; tarjeta(a, now, epoch); } }
    if (a->visible && ocupado) return cambio; /* espera a que termine de editar */
    Aviso *mejor = NULL; int n = 0;
    for (int i = 0; i < a->n; i++) {
        Aviso *v = &a->v[i]; if (!v->nuevo) continue;
        if (av_dudoso(a, v) && v->tipo != AV_INCIERTO) continue; /* sin conexión no se sabe: se decide al volver */
        v->nuevo = 0; cambio = 1; if (!cuenta(a, v) || (!es_permiso(v->tipo) && now - v->t > CADUCA)) continue;
        n++; if (!mejor || (av_grupo(v->tipo) == AV_G_PERMISO) > (av_grupo(mejor->tipo) == AV_G_PERMISO) || ((av_grupo(v->tipo) == AV_G_PERMISO) == (av_grupo(mejor->tipo) == AV_G_PERMISO) && v->t > mejor->t)) mejor = v;
    }
    int callado = av_callado(a, now, t);
    if (mejor) {
        if (a->visible && !callado) { int antes = a->ban.n; snprintf(a->ban.lap, sizeof a->ban.lap, "%s", mejor->lap); a->ban.id = mejor->id; a->ban.n = antes + n; a->ban.hasta = now + a->c.segundos * (av_grupo(mejor->tipo) == AV_G_FIN ? 1e3 : 1.67e3); }
        if (!a->visible) { int antes = a->tar.n; snprintf(a->tar.lap, sizeof a->tar.lap, "%s", mejor->lap); a->tar.id = mejor->id; a->tar.n = antes + n; tarjeta(a, now, epoch); }
        if (!callado && a->c.sonido && a->c.sonidos[av_grupo(mejor->tipo)] && !a->quieto && !a->noche && !a->mudo && a->volumen > 0 && now >= a->voz && now - a->sono >= ENTRE_SONIDOS) {
            static const char *s[] = { "done", "chime", "error" }; a->sono = now; Buf b = { 0 }; buf_f(&b, "{\"ev\":\"aviso_sonido\",\"nombre\":\"%s\"}", s[av_grupo(mejor->tipo)]); emite(a, &b);
        }
    }
    for (int i = 0; i < a->nl; i++) if (a->l[i].enlinea && a->l[i].dicho < a->l[i].rev) { a->l[i].dicho = a->l[i].rev; Buf b = { 0 }; buf_f(&b, "{\"ev\":\"avisos_recibidos\",\"lap\":\"%s\",\"rev\":%.0f}", a->l[i].id, a->l[i].rev); emite(a, &b); }
    return cambio;
}
