/* Pruebas de la lógica de alarmas en la Dell: horas, repeticiones, saltos de reloj, apagones, cambio de horario. */
#include "servicios/alarmas.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static int n, mal; static Reloj r; static double B, P; static Buf buf;
#define SI(c) do { n++; if (!(c)) { mal++; printf("FALLA %s:%d %s\n", __FILE__, __LINE__, #c); } } while (0)
static double en(int a, int me, int d, int h, int mi, int s) { struct tm k = { .tm_year = a - 1900, .tm_mon = me - 1, .tm_mday = d, .tm_hour = h, .tm_min = mi, .tm_sec = s, .tm_isdst = -1 }; return (double)mktime(&k); }
static void zona(const char *z) { setenv("TZ", z, 1); tzset(); }
static void nuevo(double p) { rl_init(&r, 1797724800); B = 100; P = p; rl_paso(&r, B, P); }
static void va(double s) { while (s > 0) { double k = s > 1 ? 1 : s; B += k; P += k; s -= k; rl_paso(&r, B, P); } }
static int o(const char *s) { int e = rl_orden(&r, s, B, P); rl_paso(&r, B, P); return e; }
static void apagon(double seg) { rl_escribir(&r, &buf); char *c = strdup(buf.p); rl_init(&r, 1797724800); SI(!rl_leer(&r, c)); free(c); P += seg; B = 20; rl_paso(&r, B, P); }
int main(void) {
    zona("America/Hermosillo");
    /* una vez, hoy */ nuevo(en(2027, 1, 4, 6, 59, 0)); SI(!o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":0,\"nombre\":\"Despertar\"}")); va(59); SI(!r.s.tipo); va(1); SI(r.s.tipo == 1); o("{\"op\":\"parar\"}"); SI(!r.s.tipo && !r.a[0].on); va(90000); SI(!r.s.tipo && !r.np);
    /* cambia la zona: la alarma conserva su hora local, y lo que quedó atrás por el cambio ni suena ni se da por perdido */
    nuevo(en(2027, 1, 4, 6, 0, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); o("{\"op\":\"alarma\",\"h\":6,\"m\":30,\"dias\":127}"); o("{\"op\":\"alarma\",\"h\":6,\"m\":55}"); zona(":America/Mexico_City"); rl_zona(&r, P); rl_paso(&r, B, P); /* de las 6:00 a las 7:00 */
    SI(!r.s.tipo && !r.np && r.a[0].on && r.a[1].on && r.a[2].on); SI(rl_proxima(&r.a[0], P) == en(2027, 1, 5, 7, 0, 0)); SI(rl_proxima(&r.a[1], P) == en(2027, 1, 5, 6, 30, 0)); SI(rl_proxima(&r.a[2], P) == en(2027, 1, 5, 6, 55, 0));
    zona(":America/Hermosillo"); rl_zona(&r, P); rl_paso(&r, B, P); SI(rl_proxima(&r.a[1], P) == en(2027, 1, 4, 6, 30, 0)); va(1800); SI(r.s.tipo == 1); rl_zona(&r, P); rl_paso(&r, B, P); SI(r.s.tipo == 1); zona("America/Hermosillo");
    /* una vez, ya pasó la hora: mañana */ nuevo(en(2027, 1, 4, 8, 0, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); SI(r.a[0].fecha == 20270105); va(60); SI(!r.s.tipo); SI(rl_proxima(&r.a[0], P) == en(2027, 1, 5, 7, 0, 0));
    /* crear una hora que acaba de pasar no suena */ nuevo(en(2027, 1, 4, 7, 3, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); va(30); SI(!r.s.tipo); SI(rl_proxima(&r.a[0], P) == en(2027, 1, 5, 7, 0, 0));
    /* lunes a viernes: el sábado no */ nuevo(en(2027, 1, 8, 6, 0, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":30,\"dias\":31}"); va(5400); SI(r.s.tipo == 1); o("{\"op\":\"parar\"}"); SI(r.a[0].on); SI(rl_proxima(&r.a[0], P) == en(2027, 1, 11, 7, 30, 0)); va(86400); SI(!r.s.tipo);
    /* posponer y volver a sonar; el botón pospone, no apaga */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); va(1); SI(r.s.tipo); o("{\"op\":\"boton\"}"); SI(!r.s.tipo && r.a[0].on && r.a[0].posp); va(539); SI(!r.s.tipo); va(1.1); SI(r.s.tipo == 1); o("{\"op\":\"parar\"}"); SI(!r.a[0].on && !r.a[0].posp);
    /* pospuesta y apagón corto */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); va(1); o("{\"op\":\"posponer\"}"); apagon(60); SI(!r.s.tipo && r.a[0].posp); va(480); SI(r.s.tipo == 1); o("{\"op\":\"parar\"}"); va(3600); SI(!r.s.tipo);
    /* apagón mientras suena: vuelve a sonar */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); va(5); SI(r.s.tipo); apagon(40); SI(r.s.tipo == 1);
    /* apagado a la hora: menos de 10 min suena, más deja aviso, una sola vez */ nuevo(en(2027, 1, 4, 6, 0, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); apagon(3600 + 300); SI(r.s.tipo == 1);
    nuevo(en(2027, 1, 4, 6, 0, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127,\"nombre\":\"Trabajo\"}"); apagon(3600 * 3); SI(!r.s.tipo && r.np == 1 && strstr(r.per[0], "Trabajo de las 07:00")); apagon(10); SI(r.np == 1); o("{\"op\":\"vistas\"}"); SI(!r.np); apagon(10); SI(!r.np && r.a[0].on);
    /* una semana apagado: un solo aviso */ apagon(7 * 86400); SI(r.np == 1);
    /* sin hora de fiar no suena; al llegar, se calcula */ nuevo(1000); SI(!r.fiable); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); SI(!r.a[0].fecha); va(30); P = en(2027, 1, 4, 6, 59, 0); rl_paso(&r, B, P); SI(r.fiable && r.a[0].fecha == 20270104); va(60); SI(r.s.tipo == 1);
    /* temporizador creado sin hora: no lo mueve la llegada de la hora */ nuevo(1000); o("{\"op\":\"temp\",\"s\":120}"); va(30); P = en(2027, 1, 4, 6, 0, 0); rl_paso(&r, B, P); va(89); SI(!r.s.tipo); va(1); SI(r.s.tipo == 2); SI(!r.np);
    /* la hora retrocede 3 min después de sonar: no repite */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); va(1); o("{\"op\":\"parar\"}"); P -= 180; rl_paso(&r, B, P); va(400); SI(!r.s.tipo && !r.np);
    /* la hora se adelanta 5 min y cruza la alarma: suena */ nuevo(en(2027, 1, 4, 6, 58, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); P += 300; rl_paso(&r, B, P); SI(r.s.tipo == 1);
    /* pospuesta y salto de hora: se respeta el tiempo real */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); va(1); o("{\"op\":\"posponer\"}"); P += 200; rl_paso(&r, B, P); va(500); SI(!r.s.tipo); va(41); SI(r.s.tipo == 1);
    /* 10 min sin respuesta */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); va(1); va(599); SI(r.s.tipo); va(2); SI(!r.s.tipo && r.np == 1); va(60); SI(!r.s.tipo);
    /* temporizadores: varios, pausa, más, apagón */ nuevo(en(2027, 1, 4, 10, 0, 0)); o("{\"op\":\"temp\",\"s\":60}"); o("{\"op\":\"temp\",\"s\":300,\"nombre\":\"Pasta\"}"); SI(r.nt == 2); o("{\"op\":\"temp_pausa\",\"id\":2}"); va(60); SI(r.s.tipo == 2 && r.s.id == 1); o("{\"op\":\"temp_mas\",\"id\":1,\"s\":60}"); SI(!r.s.tipo); va(60); SI(r.s.tipo == 2); o("{\"op\":\"parar\"}"); SI(r.nt == 1); va(500); SI(!r.s.tipo); o("{\"op\":\"temp_pausa\",\"id\":2}"); apagon(100); va(199); SI(!r.s.tipo); va(1.2); SI(r.s.tipo == 2 && r.s.id == 2); o("{\"op\":\"boton\"}"); SI(!r.nt);
    o("{\"op\":\"temp\",\"s\":60}"); apagon(3600); SI(!r.nt && r.np == 1 && !r.s.tipo); o("{\"op\":\"vistas\"}"); o("{\"op\":\"temp\",\"s\":60}"); int idp = r.t[0].id; { char q[60]; snprintf(q, sizeof q, "{\"op\":\"temp_pausa\",\"id\":%d}", idp); o(q); } apagon(7200); SI(r.nt == 1 && r.t[0].id == idp && r.t[0].resto > 50);
    /* dos a la vez: una detrás de otra */ nuevo(en(2027, 1, 4, 6, 59, 0)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0}"); o("{\"op\":\"temp\",\"s\":60}"); va(60); SI(r.s.tipo == 1); o("{\"op\":\"parar\"}"); SI(r.s.tipo == 2); o("{\"op\":\"parar\"}"); SI(!r.s.tipo);
    /* editar, apagar, quitar lo que suena */ nuevo(en(2027, 1, 4, 6, 59, 59)); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); va(1); SI(r.s.tipo); o("{\"op\":\"alarma\",\"id\":1,\"h\":8,\"m\":15,\"dias\":3}"); SI(!r.s.tipo && r.na == 1 && r.a[0].h == 8); o("{\"op\":\"alarma_on\",\"id\":1,\"on\":false}"); va(86400); SI(!r.s.tipo && !r.np); o("{\"op\":\"alarma_quitar\",\"id\":1}"); SI(!r.na);
    /* horario de verano de Nueva York: 02:30 no existe el 14-3-2027; las 7:00 siguen siendo las 7:00 */ zona("America/New_York"); nuevo(en(2027, 3, 13, 20, 0, 0)); o("{\"op\":\"alarma\",\"h\":2,\"m\":30,\"dias\":127}"); o("{\"op\":\"alarma\",\"h\":7,\"m\":0,\"dias\":127}"); int veces = 0; for (int i = 0; i < 12 * 3600; i++) { va(1); if (r.s.tipo) { veces++; time_t t = (time_t)P; struct tm k; localtime_r(&t, &k); if (r.s.id == 2) SI(k.tm_hour == 7 && k.tm_min == 0); o("{\"op\":\"parar\"}"); } } SI(veces == 2);
    /* la hora que se repite (7-11-2027, 01:30) suena una vez */ nuevo(en(2027, 11, 6, 20, 0, 0)); o("{\"op\":\"alarma\",\"h\":1,\"m\":30,\"dias\":127}"); veces = 0; for (int i = 0; i < 10 * 3600; i++) { va(1); if (r.s.tipo) { veces++; o("{\"op\":\"parar\"}"); } } SI(veces == 1);
    /* límites y basura */ zona("America/Hermosillo"); nuevo(en(2027, 1, 4, 6, 0, 0)); for (int i = 0; i < RL_AL; i++) SI(!o("{\"op\":\"alarma\",\"h\":99,\"m\":-4,\"dias\":999,\"sonido\":\"../x\"}")); SI(o("{\"op\":\"alarma\",\"h\":1,\"m\":1}") == -1 && r.na == RL_AL && r.a[0].h == 23 && !strcmp(r.a[0].sonido, "amanecer"));
    SI(o("hola") == -1 && o("{}") == -1 && o("[1]") == -1 && o("{\"op\":\"alarma\",\"id\":777,\"h\":1}") == -1); SI(rl_leer(&r, "{\"version\":1,\"alarmas\":[{\"id\":1},{\"id\":1},{\"id\":-3},5]}") == 0 && r.na == 1); SI(rl_leer(&r, "{\"alarmas\":[") == -1 && rl_leer(&r, "{}") == -1 && r.na == 1);
    nuevo(en(2027, 1, 4, 6, 0, 0)); o("{\"op\":\"alarma\",\"h\":1,\"nombre\":\"\\u0001áááááááááááááááááááááááááááááááááá\"}"); SI(strlen(r.a[0].nombre) == 38); rl_estado(&r, &buf, B, P, 1); Json *j = json_parse(buf.p); SI(j != NULL); json_free(j);
    printf("%d comprobaciones, %d fallos\n", n, mal); return mal > 0;
}
