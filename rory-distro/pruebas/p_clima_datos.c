#include "servicios/clima.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static int n, mal;
#define SI(c) do { n++; if (!(c)) { mal++; printf("FALLA %d %s\n", __LINE__, #c); } } while (0)
int main(int c, char **v) {
    (void)c; static char s[70000]; FILE *f = fopen(v[1], "r"); size_t k = fread(s, 1, sizeof s - 1, f); fclose(f); Json *j = json_parse(s), *w; Buf b = { 0 }; SI(clima_valida(j));
    struct tm t = { 0 }; strptime(json_str(json_get(j, "current"), "time", ""), "%Y-%m-%dT%H:%M", &t); double t0 = (double)timegm(&t) - json_num(j, "utc_offset_seconds", 0);
    for (int h = 0; h < 24 * 8; h++) { int r = clima_datos(j, "Hermosillo, Sonora", t0 + h * 3600, t0, "", &b); Json *o = json_parse(b.p); w = json_get(o, "weather"); SI(w != NULL); if (h < 24 * 6) { int nh = 0, nd = 0; SI(!r && json_bool(w, "ok", 0) && json_bool(w, "viejo", 0) == (h >= 2)); for (Json *x = json_get(w, "hours")->kid; x; x = x->next) nh++; for (Json *x = json_get(w, "days")->kid; x; x = x->next) nd++; SI(nh == 7 && nd >= 1 && nd <= 5); SI(!strcmp(json_str(json_get(w, "days")->kid, "label", ""), "Hoy")); } if (h > 24 * 7) SI(r && !json_bool(w, "ok", 1)); json_free(o); }
    /* estados (0.2.1): qué se dice según la antigüedad y según si la última consulta falló */
    static const struct { int min; const char *motivo, *est; int sin; } E[] = { { 0, "", "actual", 0 }, { 12, "", "actual", 0 }, { 90, "", "actual", 0 }, { 91, "", "guardado", 0 }, { 720, "", "guardado", 0 }, { 721, "", "antiguo", 0 },
        { 0, "Sin conexión a Internet", "guardado", 1 }, { 5, "Sin conexión a Internet", "guardado", 1 }, { 719, "Sin conexión a Internet", "guardado", 1 }, { 1500, "Sin conexión a Internet", "antiguo", 1 }, { 5, "El servicio del clima no respondió bien", "guardado", 0 } };
    for (size_t i = 0; i < sizeof E / sizeof *E; i++) { SI(!clima_datos(j, "x", t0 + E[i].min * 60, t0, E[i].motivo, &b)); Json *o = json_parse(b.p); w = json_get(o, "weather"); SI(json_bool(w, "ok", 0) && !strcmp(json_str(w, "estado", ""), E[i].est) && json_bool(w, "sinred", 0) == E[i].sin); SI(json_num(w, "edad", -1) == E[i].min && json_num(w, "cuando", 0) == t0 && json_num(w, "temp", -99) > -99); json_free(o); }
    clima_nada("x", "Sin conexión a Internet", &b); { Json *o = json_parse(b.p); w = json_get(o, "weather"); SI(!json_bool(w, "ok", 1) && !strcmp(json_str(w, "estado", ""), "nada") && json_bool(w, "sinred", 0)); json_free(o); }
    json_free(j); srand(7); int validas = 0; for (int i = 0; i < 6000; i++) { char *m = malloc(k + 1); memcpy(m, s, k + 1); if (i % 3 == 0) m[(size_t)rand() % k] = 0; else for (int q = 0; q < 1 + i % 9; q++) m[(size_t)rand() % k] = (char)(i % 3 == 1 ? rand() : "0123456789,[]{}\"-n"[rand() % 18]); Json *x = json_parse(m); if (clima_valida(x)) { validas++; clima_datos(x, "a\"b", t0 + rand() % 900000, t0, "", &b); Json *o = json_parse(b.p); SI(o != NULL); json_free(o); } json_free(x); free(m); }
    SI(!clima_valida(NULL)); printf("%d comprobaciones, %d fallos; %d respuestas alteradas aún válidas\n", n, mal, validas); free(b.p); return mal > 0;
}
