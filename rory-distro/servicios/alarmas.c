#define _GNU_SOURCE
#include "alarmas.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
static const char *SON[] = { "amanecer", "campana", "digital", "suave" };
static double dia(double pared, int mas, int h, int m, int *fecha, int *sem) { /* la hora h:m del día de «pared» más «mas» días */
    time_t t = (time_t)pared; struct tm k; localtime_r(&t, &k); k.tm_mday += mas; k.tm_hour = 12; k.tm_min = k.tm_sec = 0; k.tm_isdst = -1; mktime(&k);
    if (fecha) *fecha = (k.tm_year + 1900) * 10000 + (k.tm_mon + 1) * 100 + k.tm_mday;
    if (sem) *sem = (k.tm_wday + 6) % 7;
    k.tm_hour = h; k.tm_min = m; k.tm_sec = 0; k.tm_isdst = -1; return (double)mktime(&k); /* en el cambio de horario, mktime da una hora real cercana */
}
static double de_fecha(int f, int h, int m) { struct tm k = { .tm_year = f / 10000 - 1900, .tm_mon = f / 100 % 100 - 1, .tm_mday = f % 100, .tm_hour = h, .tm_min = m, .tm_isdst = -1 }; return (double)mktime(&k); }
double rl_proxima(const RlAlarma *a, double p) {
    if (!a->on) return 0;
    double s = 0; int f, w;
    if (a->dias) { for (int d = 0; d < 9 && !s; d++) { double t = dia(p, d, a->h, a->m, &f, &w); if (a->dias >> w & 1 && t > p && t != a->ultima) s = t; } }
    else if (a->fecha) { s = de_fecha(a->fecha, a->h, a->m); if (s <= p || s == a->ultima) s = 0; }
    if (a->posp && (!s || a->posp < s)) s = a->posp;
    return s;
}
static double pasada(const RlAlarma *a, double p) { /* la última vez que debió sonar */
    int w;
    if (!a->dias) { double t = a->fecha ? de_fecha(a->fecha, a->h, a->m) : 0; return t && t <= p ? t : 0; }
    for (int d = 0; d > -8; d--) { double t = dia(p, d, a->h, a->m, NULL, &w); if (a->dias >> w & 1 && t <= p) return t; }
    return 0;
}
static void pon_fecha(RlAlarma *a, double p) { int f; a->fecha = 0; if (a->dias) return; if (dia(p, 0, a->h, a->m, &f, NULL) <= p) dia(p, 1, a->h, a->m, &f, NULL); a->fecha = f; }
static RlAlarma *al(Reloj *r, int id) { for (int i = 0; i < r->na; i++) if (r->a[i].id == id) return &r->a[i]; return NULL; }
static RlTemp *te(Reloj *r, int id) { for (int i = 0; i < r->nt; i++) if (r->t[i].id == id) return &r->t[i]; return NULL; }
static void quita_t(Reloj *r, int id) { for (int i = 0; i < r->nt; i++) if (r->t[i].id == id) { memmove(&r->t[i], &r->t[i + 1], (size_t)(r->nt - i - 1) * sizeof *r->t); r->nt--; return; } }
static void quita_a(Reloj *r, int id) { for (int i = 0; i < r->na; i++) if (r->a[i].id == id) { memmove(&r->a[i], &r->a[i + 1], (size_t)(r->na - i - 1) * sizeof *r->a); r->na--; return; } }
static void toca(Reloj *r) { r->guardar = r->cambio = 1; }
static void copia(char *d, size_t n, const char *s) { /* sin controles ni UTF-8 cortado */
    size_t k = 0; while (*s && k + 1 < n) { if ((unsigned char)*s >= 32 && *s != 127) d[k++] = *s; s++; }
    if (*s) while (k && ((unsigned char)d[k - 1] & 0xc0) == 0x80) k--; if (*s && k && (unsigned char)d[k - 1] >= 0xc0) k--; d[k] = 0;
}
static int sonido_ok(const char *s) { for (int i = 0; i < 4; i++) if (!strcmp(SON[i], s)) return 1; return 0; }
static void perdida(Reloj *r, const char *s) { if (r->np == RL_PER) { memmove(r->per[0], r->per[1], sizeof r->per[0] * (RL_PER - 1)); r->np--; } snprintf(r->per[r->np++], sizeof r->per[0], "%s", s); toca(r); }
static void perdida_a(Reloj *r, const RlAlarma *a, double occ, const char *por) { char b[120]; time_t t = (time_t)occ; struct tm k; localtime_r(&t, &k); snprintf(b, sizeof b, "%s de las %02d:%02d del %d/%d %s", *a->nombre ? a->nombre : "Alarma", a->h, a->m, k.tm_mday, k.tm_mon + 1, por); perdida(r, b); }

void rl_init(Reloj *r, double minima) { memset(r, 0, sizeof *r); r->volumen = 60; r->posponer = 9; r->sig = 1; r->minima = (int)minima; }
static int ent(const Json *j, const char *k, int d, int lo, int hi) { double v = json_num(j, k, d); return !(v >= lo) ? lo : v > hi ? hi : (int)v; }
static void lee_a(RlAlarma *a, const Json *j) {
    a->h = ent(j, "h", 7, 0, 23); a->m = ent(j, "m", 0, 0, 59); a->dias = ent(j, "dias", 0, 0, 127); a->on = json_bool(j, "on", 1);
    copia(a->nombre, sizeof a->nombre, json_str(j, "nombre", "")); copia(a->sonido, sizeof a->sonido, json_str(j, "sonido", "")); if (!sonido_ok(a->sonido)) strcpy(a->sonido, SON[0]);
}
int rl_leer(Reloj *r, const char *s) {
    Json *j = json_parse(s), *k; if (!j || j->t != 'o' || json_num(j, "version", 0) != 1) { json_free(j); return -1; }
    int m = r->minima; rl_init(r, m); r->volumen = ent(j, "volumen", 60, 25, 100); r->posponer = ent(j, "posponer", 9, 1, 30);
    if ((k = json_get(j, "alarmas"))) for (k = k->kid; k && r->na < RL_AL; k = k->next) {
        RlAlarma *a = &r->a[r->na]; memset(a, 0, sizeof *a); lee_a(a, k); a->id = ent(k, "id", 0, 0, 1 << 30); a->fecha = ent(k, "fecha", 0, 0, 99991231); a->desde = json_num(k, "desde", 0); a->ultima = json_num(k, "ultima", 0); a->posp = json_num(k, "posp", 0);
        if (a->id <= 0 || al(r, a->id)) continue; r->na++; if (a->id >= r->sig) r->sig = a->id + 1;
    }
    if ((k = json_get(j, "temps"))) for (k = k->kid; k && r->nt < RL_TE; k = k->next) {
        RlTemp *t = &r->t[r->nt]; memset(t, 0, sizeof *t); t->id = ent(k, "id", 0, 0, 1 << 30); t->total = ent(k, "total", 60, 1, 86400); t->fin = json_num(k, "fin", 0); t->resto = json_num(k, "resto", 0); copia(t->nombre, sizeof t->nombre, json_str(k, "nombre", ""));
        if (t->id <= 0 || al(r, t->id) || te(r, t->id)) continue; r->nt++; if (t->id >= r->sig) r->sig = t->id + 1;
    }
    if ((k = json_get(j, "perdidas"))) for (k = k->kid; k && r->np < RL_PER; k = k->next) if (k->t == 's') copia(r->per[r->np++], sizeof r->per[0], k->s);
    json_free(j); r->cambio = 1; return 0;
}
static void pub_per(const Reloj *r, Buf *b) { buf_f(b, ",\"perdidas\":["); for (int i = 0; i < r->np; i++) { if (i) buf_f(b, ","); buf_q(b, r->per[i]); } buf_f(b, "]"); }
static void pub_a(const RlAlarma *a, Buf *b) { buf_f(b, "{\"id\":%d,\"h\":%d,\"m\":%d,\"dias\":%d,\"on\":%s,\"nombre\":", a->id, a->h, a->m, a->dias, a->on ? "true" : "false"); buf_q(b, a->nombre); buf_f(b, ",\"sonido\":\"%s\"", a->sonido); }
void rl_escribir(const Reloj *r, Buf *b) {
    b->n = 0; buf_f(b, "{\"version\":1,\"volumen\":%d,\"posponer\":%d,\"alarmas\":[", r->volumen, r->posponer);
    for (int i = 0; i < r->na; i++) { const RlAlarma *a = &r->a[i]; if (i) buf_f(b, ","); pub_a(a, b); buf_f(b, ",\"fecha\":%d,\"desde\":%.0f,\"ultima\":%.0f,\"posp\":%.0f}", a->fecha, a->desde, a->ultima, a->posp); }
    buf_f(b, "],\"temps\":["); for (int i = 0; i < r->nt; i++) { const RlTemp *t = &r->t[i]; buf_f(b, "%s{\"id\":%d,\"total\":%d,\"fin\":%.1f,\"resto\":%.1f,\"nombre\":", i ? "," : "", t->id, t->total, t->fin, t->resto); buf_q(b, t->nombre); buf_f(b, "}"); }
    buf_f(b, "]"); pub_per(r, b); buf_f(b, "}");
}
void rl_estado(const Reloj *r, Buf *b, double boot, double p, int guardado) {
    double prox = 0; b->n = 0; buf_f(b, "{\"reloj\":{\"fiable\":%s,\"guardado\":%s,\"volumen\":%d,\"posponer\":%d,\"alarmas\":[", r->fiable ? "true" : "false", guardado ? "true" : "false", r->volumen, r->posponer);
    for (int i = 0; i < r->na; i++) { const RlAlarma *a = &r->a[i]; double x = r->fiable ? rl_proxima(a, p) : 0; if (x && (!prox || x < prox)) prox = x; if (i) buf_f(b, ","); pub_a(a, b); buf_f(b, ",\"prox\":%.0f,\"posp\":%s}", x, a->posp ? "true" : "false"); }
    buf_f(b, "],\"temps\":[");
    for (int i = 0; i < r->nt; i++) { const RlTemp *t = &r->t[i]; double q = t->resto > 0 ? t->resto : t->fboot ? fmax(0, t->fboot - boot) : t->total; buf_f(b, "%s{\"id\":%d,\"total\":%d,\"pausa\":%s,\"resta\":%.1f,\"nombre\":", i ? "," : "", t->id, t->total, t->resto > 0 || !t->fboot ? "true" : "false", q); buf_q(b, t->nombre); buf_f(b, "}"); }
    buf_f(b, "],\"proxima\":%.0f", prox); pub_per(r, b);
    if (r->s.tipo) {
        const char *n = ""; int h = 0, m = 0, tot = 0; for (int i = 0; i < r->na; i++) if (r->s.tipo == 1 && r->a[i].id == r->s.id) { n = r->a[i].nombre; h = r->a[i].h; m = r->a[i].m; }
        for (int i = 0; i < r->nt; i++) if (r->s.tipo == 2 && r->t[i].id == r->s.id) { n = r->t[i].nombre; tot = r->t[i].total; }
        buf_f(b, ",\"suena\":{\"tipo\":%d,\"h\":%d,\"m\":%d,\"total\":%d,\"nombre\":", r->s.tipo, h, m, tot); buf_q(b, n); buf_f(b, "}");
    }
    buf_f(b, "}}");
}
const char *rl_sonido(const Reloj *r) { if (r->s.tipo == 2) return "temporizador"; for (int i = 0; i < r->na; i++) if (r->a[i].id == r->s.id) return r->a[i].sonido; return SON[0]; }

/* parar: 0 la persona la paró, 1 la pospuso, 2 nadie contestó */
static void calla(Reloj *r, int como, double boot, double p) {
    if (r->s.tipo == 1) {
        RlAlarma *a = al(r, r->s.id);
        if (a) { a->ultima = r->s.occ; a->posp = a->pboot = 0;
            if (como == 1) { a->posp = p + r->posponer * 60; a->pboot = boot + r->posponer * 60; } else if (!a->dias) a->on = 0;
            if (como == 2) perdida_a(r, a, r->s.occ, "sonó 10 minutos sin respuesta"); }
    } else if (r->s.tipo == 2) {
        RlTemp *t = te(r, r->s.id); if (t && como == 2) { char b[120]; snprintf(b, sizeof b, "El temporizador %s sonó 10 minutos sin respuesta", *t->nombre ? t->nombre : ""); perdida(r, b); } quita_t(r, r->s.id);
    }
    r->s.tipo = 0; toca(r);
}
int rl_orden(Reloj *r, const char *s, double boot, double p) {
    Json *j = json_parse(s); if (!j || j->t != 'o') { json_free(j); return -1; }
    const char *op = json_str(j, "op", ""); int id = ent(j, "id", 0, 0, 1 << 30), e = 0; RlAlarma *a = al(r, id); RlTemp *t = te(r, id);
    if (!strcmp(op, "estado")) r->cambio = 1;
    else if (!strcmp(op, "alarma")) {
        if (!a) { if (id || r->na == RL_AL) { json_free(j); return -1; } a = &r->a[r->na++]; memset(a, 0, sizeof *a); a->id = r->sig++; }
        if (r->s.tipo == 1 && r->s.id == a->id) r->s.tipo = 0;
        lee_a(a, j); a->desde = p; a->posp = a->pboot = a->ultima = 0; a->fecha = 0; if (r->fiable) pon_fecha(a, p); toca(r);
    } else if (!strcmp(op, "alarma_on") && a) {
        if (r->s.tipo == 1 && r->s.id == id) calla(r, 0, boot, p);
        a->on = json_bool(j, "on", 1); a->desde = p; a->posp = a->pboot = 0; a->fecha = 0; if (a->on && r->fiable) pon_fecha(a, p); toca(r);
    } else if (!strcmp(op, "alarma_quitar") && a) { if (r->s.tipo == 1 && r->s.id == id) r->s.tipo = 0; quita_a(r, id); toca(r); }
    else if (!strcmp(op, "temp") && r->nt < RL_TE) { t = &r->t[r->nt++]; memset(t, 0, sizeof *t); t->id = r->sig++; t->total = ent(j, "s", 60, 1, 86400); t->fboot = boot + t->total; t->fin = p + t->total; copia(t->nombre, sizeof t->nombre, json_str(j, "nombre", "")); toca(r); }
    else if (!strcmp(op, "temp_pausa") && t && !(r->s.tipo == 2 && r->s.id == id)) {
        if (t->resto > 0) { t->fboot = boot + t->resto; t->fin = p + t->resto; t->resto = 0; } else if (t->fboot) { t->resto = fmax(.1, t->fboot - boot); t->fboot = t->fin = 0; }
        toca(r);
    } else if (!strcmp(op, "temp_mas") && t) {
        int m = ent(j, "s", 60, 1, 3600); if (r->s.tipo == 2 && r->s.id == id) { r->s.tipo = 0; t->fboot = boot; t->fin = p; t->total = 0; }
        if (t->resto > 0) t->resto = fmin(86400, t->resto + m); else if (t->fboot) { t->fboot += m; t->fin += m; }
        t->total = t->total + m > 86400 ? 86400 : t->total + m; toca(r);
    } else if (!strcmp(op, "temp_quitar") && t) { if (r->s.tipo == 2 && r->s.id == id) r->s.tipo = 0; quita_t(r, id); toca(r); }
    else if (!strcmp(op, "parar")) { if (r->s.tipo) calla(r, 0, boot, p); }
    else if (!strcmp(op, "posponer")) { if (r->s.tipo) calla(r, r->s.tipo == 1, boot, p); }
    else if (!strcmp(op, "boton")) { if (r->s.tipo) calla(r, r->s.tipo == 1, boot, p); } /* un botón del aparato nunca apaga una alarma del todo: la pospone */
    else if (!strcmp(op, "ajustes")) { r->volumen = ent(j, "volumen", r->volumen, 25, 100); r->posponer = ent(j, "posponer", r->posponer, 1, 30); toca(r); }
    else if (!strcmp(op, "vistas")) { r->np = 0; toca(r); }
    else if (!strcmp(op, "probar")) { copia(r->probar, sizeof r->probar, json_str(j, "sonido", "")); if (!sonido_ok(r->probar)) *r->probar = 0; }
    else e = -1;
    json_free(j); return e;
}
void rl_zona(Reloj *r, double p) { /* lo que quedó atrás solo por el cambio de zona no cuenta como perdido */
    for (int i = 0; i < r->na; i++) { RlAlarma *a = &r->a[i]; if (!a->on || (r->s.tipo == 1 && r->s.id == a->id)) continue; a->desde = p; if (r->fiable && a->fecha && !a->posp && de_fecha(a->fecha, a->h, a->m) <= p) pon_fecha(a, p); }
    toca(r);
}
static void empieza(Reloj *r, int tipo, int id, double occ, double boot) { r->s.tipo = tipo; r->s.id = id; r->s.occ = occ; r->s.desde = boot; r->cambio = 1; }
double rl_paso(Reloj *r, double boot, double p) {
    double d = p - boot, w = 1; int fi = p >= r->minima;
    if (r->hay_dif && fabs(d - r->dif) > 1.5) { /* saltó la hora: lo que se cuenta desde el encendido no cambia */
        for (int i = 0; i < r->nt; i++) if (r->t[i].fboot) r->t[i].fin = p + r->t[i].fboot - boot;
        for (int i = 0; i < r->na; i++) if (r->a[i].pboot) r->a[i].posp = p + r->a[i].pboot - boot;
        toca(r);
    }
    r->dif = d; r->hay_dif = 1; if (fi != r->fiable) { r->fiable = fi; r->cambio = 1; }
    if (r->s.tipo && boot - r->s.desde >= RL_SUENA) calla(r, 2, boot, p);
    if (fi) for (int i = 0; i < r->nt; i++) if (!r->t[i].fboot && !(r->t[i].resto > 0)) { r->t[i].fboot = boot + r->t[i].fin - p; if (!r->t[i].fboot) r->t[i].fboot = 1e-3; r->cambio = 1; } /* venía de antes de apagarse */
    if (fi) for (int i = 0; i < r->na; i++) {
        RlAlarma *a = &r->a[i]; if (!a->on) continue;
        if (!a->dias && !a->fecha) { pon_fecha(a, p); a->desde = fmin(a->desde, p); toca(r); }
        if (a->desde > p) a->desde = p;
        if (a->posp && !a->pboot) a->pboot = boot + a->posp - p;
        if (r->s.tipo == 1 && r->s.id == a->id) continue;
        double occ = pasada(a, p), tarde; int pos = 0;
        if (a->posp && boot >= a->pboot) { pos = 1; occ = a->posp; tarde = boot - a->pboot; } else if (occ && occ > a->desde && occ != a->ultima) tarde = p - occ; else continue;
        if (tarde < RL_TARDE) { if (!r->s.tipo) empieza(r, 1, a->id, pos ? a->ultima : occ, boot); }
        else { perdida_a(r, a, pos ? a->ultima : occ, pos ? "quedó pospuesta y el Echo se apagó" : "no sonó: el Echo estaba apagado"); if (pos) a->posp = a->pboot = 0; else a->ultima = occ; if (!a->dias) a->on = 0; }
    }
    for (int i = 0; i < r->nt; i++) {
        RlTemp *t = &r->t[i]; if (!t->fboot || (r->s.tipo == 2 && r->s.id == t->id)) continue;
        if (boot < t->fboot) { w = fmin(w, t->fboot - boot); continue; }
        if (boot - t->fboot < RL_TARDE) { if (!r->s.tipo) empieza(r, 2, t->id, 0, boot); }
        else { char b[120]; int m = t->total / 60, s = t->total % 60; snprintf(b, sizeof b, "El temporizador de %d:%02d terminó con el Echo apagado", m, s); perdida(r, b); quita_t(r, t->id); i--; }
    }
    return fmax(.02, w);
}
