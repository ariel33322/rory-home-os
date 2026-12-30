#define _GNU_SOURCE
#include "clima.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static const struct { int c; const char *i, *d; } WMO[] = { { 0, "sun", "Despejado" }, { 1, "sun", "Mayormente despejado" }, { 2, "partly", "Parcialmente nublado" }, { 3, "cloud", "Nublado" }, { 45, "fog", "Niebla" }, { 48, "fog", "Niebla con escarcha" },
    { 51, "rain", "Llovizna ligera" }, { 53, "rain", "Llovizna" }, { 55, "rain", "Llovizna intensa" }, { 56, "rain", "Llovizna helada" }, { 57, "rain", "Llovizna helada" }, { 61, "rain", "Lluvia ligera" }, { 63, "rain", "Lluvia" }, { 65, "pour", "Lluvia intensa" },
    { 66, "rain", "Lluvia helada" }, { 67, "pour", "Lluvia helada" }, { 71, "snow", "Nieve ligera" }, { 73, "snow", "Nieve" }, { 75, "snow", "Nieve intensa" }, { 77, "snow", "Granos de nieve" }, { 80, "rain", "Chubascos" }, { 81, "rain", "Chubascos" }, { 82, "pour", "Chubascos fuertes" },
    { 85, "snow", "Chubascos de nieve" }, { 86, "snow", "Chubascos de nieve" }, { 95, "storm", "Tormenta" }, { 96, "storm", "Tormenta con granizo" }, { 99, "storm", "Tormenta con granizo" } };
static const char *icono(int c, int dia) { const char *i = "cloud"; for (size_t k = 0; k < sizeof WMO / sizeof *WMO; k++) if (WMO[k].c == c) i = WMO[k].i; return dia ? i : !strcmp(i, "sun") ? "night" : !strcmp(i, "partly") ? "partly-night" : i; }
static const char *texto(int c) { for (size_t k = 0; k < sizeof WMO / sizeof *WMO; k++) if (WMO[k].c == c) return WMO[k].d; return "Sin descripción"; }
static const Json *en(const Json *o, const char *k, int i) { const Json *a = json_get(o, k); if (!a || a->t != 'a') return NULL; a = a->kid; while (a && i-- > 0) a = a->next; return a; }
static double nu(const Json *o, const char *k, int i) { const Json *a = en(o, k, i); return a && a->t == 'n' ? a->n : NAN; }
static int cuenta(const Json *o) { const Json *a = json_get(o, "time"); int n = 0; if (a && a->t == 'a') for (a = a->kid; a; a = a->next) n += a->t == 's'; return n; }
static int grados(double v) { return v > -90 && v < 65; }
int clima_valida(const Json *j) {
    if (!j || j->t != 'o') return 0;
    const Json *h = json_get(j, "hourly"), *d = json_get(j, "daily"), *c = json_get(j, "current"); int nh = cuenta(h), nd = cuenta(d);
    if (!c || nh < 24 || nd < 2 || !grados(json_num(c, "temperature_2m", 999)) || fabs(json_num(j, "utc_offset_seconds", 1e9)) > 15 * 3600) return 0;
    for (int i = 0; i < nh; i++) if (!grados(nu(h, "temperature_2m", i)) || !en(h, "time", i) || strlen(en(h, "time", i)->s) < 13) return i >= 24; /* el final puede venir vacío */
    for (int i = 0; i < 2; i++) if (!grados(nu(d, "temperature_2m_max", i)) || !grados(nu(d, "temperature_2m_min", i))) return 0;
    return 1;
}
int clima_sinred(const char *m) { return strstr(m, "conexión") != NULL; }
void clima_nada(const char *l, const char *m, Buf *b) { b->n = 0; buf_f(b, "{\"weather\":{\"ok\":false,\"estado\":\"nada\",\"sinred\":%s,\"place\":", clima_sinred(m) ? "true" : "false"); buf_q(b, l); buf_f(b, ",\"motivo\":"); buf_q(b, m); buf_f(b, "}}"); }
int clima_datos(const Json *j, const char *lugar, double ahora, double cuando, const char *motivo, Buf *b) {
    static const char *D[] = { "Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado" };
    const Json *h = json_get(j, "hourly"), *d = json_get(j, "daily"), *c = json_get(j, "current"); time_t t = (time_t)(ahora + json_num(j, "utc_offset_seconds", 0)); struct tm k; char hora[24], hoy[16]; gmtime_r(&t, &k);
    strftime(hora, sizeof hora, "%Y-%m-%dT%H", &k); strftime(hoy, sizeof hoy, "%Y-%m-%d", &k); int nh = cuenta(h), nd = cuenta(d), a = -1, e = -1; double edad = fmax(0, (ahora - cuando) / 60);
    for (int i = 0; i < nh; i++) if (!strncmp(en(h, "time", i)->s, hora, 13)) a = i;
    for (int i = 0; i < nd; i++) if (!strncmp(en(d, "time", i)->s, hoy, 10)) e = i;
    if (a < 0 || e < 0 || !grados(nu(h, "temperature_2m", a)) || !grados(nu(d, "temperature_2m_max", e)) || !grados(nu(d, "temperature_2m_min", e))) { clima_nada(lugar, *motivo ? motivo : "Los datos guardados ya no sirven", b); return -1; }
    int viejo = edad > 90; double te = viejo ? nu(h, "temperature_2m", a) : json_num(c, "temperature_2m", 0), hu = viejo ? nu(h, "relative_humidity_2m", a) : json_num(c, "relative_humidity_2m", 0), vi = viejo ? nu(h, "wind_speed_10m", a) : json_num(c, "wind_speed_10m", 0);
    int co = (int)(viejo ? nu(h, "weather_code", a) : json_num(c, "weather_code", -1)), di = viejo ? nu(h, "is_day", a) == 1 : json_num(c, "is_day", 1) == 1; if (hu != hu) hu = 0; if (vi != vi) vi = 0;
    const char *est = edad > CLIMA_ANTIGUO ? "antiguo" : *motivo || viejo ? "guardado" : "actual";
    b->n = 0; buf_f(b, "{\"weather\":{\"ok\":true,\"estado\":\"%s\",\"sinred\":%s,\"cuando\":%.0f,", est, clima_sinred(motivo) ? "true" : "false", cuando); buf_f(b, "\"viejo\":%s,\"edad\":%.0f,\"temp\":%.1f,\"humidity\":%.0f,\"wind\":%.1f,\"icon\":\"%s\",\"desc\":\"%s\",\"hi\":%.1f,\"lo\":%.1f,\"place\":", viejo ? "true" : "false", edad, te, hu, vi, icono(co, di), texto(co), nu(d, "temperature_2m_max", e), nu(d, "temperature_2m_min", e));
    buf_q(b, lugar); buf_f(b, ",\"motivo\":"); buf_q(b, motivo); buf_f(b, ",\"hours\":[");
    for (int i = a, n = 0; i < nh && n < 7; i++) { double x = nu(h, "temperature_2m", i); if (!grados(x)) break; char l[8] = "Ahora"; if (n) snprintf(l, sizeof l, "%.2s", en(h, "time", i)->s + 11); buf_f(b, "%s{\"label\":\"%s\",\"temp\":%.1f,\"icon\":\"%s\"}", n++ ? "," : "", l, i == a ? te : x, icono((int)nu(h, "weather_code", i), nu(h, "is_day", i) == 1)); }
    buf_f(b, "],\"days\":[");
    for (int i = e, n = 0; i < nd && n < 5; i++, n++) { double x = nu(d, "temperature_2m_max", i), y = nu(d, "temperature_2m_min", i); if (!grados(x) || !grados(y)) break; buf_f(b, "%s{\"label\":\"%s\",\"hi\":%.1f,\"lo\":%.1f,\"icon\":\"%s\"}", n ? "," : "", !n ? "Hoy" : n == 1 ? "Mañana" : D[(k.tm_wday + n) % 7], x, y, icono((int)nu(d, "weather_code", i), 1)); }
    buf_f(b, "]}}"); return 0;
}
