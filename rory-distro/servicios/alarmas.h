/* Alarmas y temporizadores: lógica pura. No abre archivos, no suena, no conoce la pantalla ni la red. El tiempo se le da:
 * «boot» son segundos desde el encendido (nunca salta) y «pared» la hora unix (puede saltar cuando llega la hora de la red). */
#ifndef ALARMAS_H
#define ALARMAS_H
#include "engine/json.h"
enum { RL_AL = 12, RL_TE = 8, RL_PER = 4, RL_TARDE = 600, RL_SUENA = 600 };
typedef struct { int id, h, m, dias, on, fecha; char nombre[40], sonido[16]; double desde, ultima, posp, pboot; } RlAlarma; /* dias: bit 0 = lunes; 0 = una vez, el día «fecha» (aaaammdd) */
typedef struct { int id, total; char nombre[40]; double fin, fboot, resto; } RlTemp;  /* resto > 0: en pausa */
typedef struct {
    RlAlarma a[RL_AL]; int na; RlTemp t[RL_TE]; int nt; int volumen, posponer, sig;
    char per[RL_PER][120]; int np;
    struct { int tipo, id; double desde, occ; } s;   /* tipo: 0 nada, 1 alarma, 2 temporizador */
    double dif; int hay_dif, fiable, minima;
    int guardar, cambio;                               /* lo que el programa debe atender después de cada llamada */
    char probar[16];
} Reloj;
void rl_init(Reloj *r, double hora_minima);
int rl_leer(Reloj *r, const char *json);              /* 0 si era un archivo válido; si no, no cambia nada */
void rl_escribir(const Reloj *r, Buf *b);
void rl_estado(const Reloj *r, Buf *b, double boot, double pared, int guardado);
int rl_orden(Reloj *r, const char *json, double boot, double pared); /* 0 si se entendió */
void rl_zona(Reloj *r, double pared);                 /* después de cambiar TZ: las alarmas conservan su hora local */
double rl_paso(Reloj *r, double boot, double pared);  /* segundos que se puede dormir */
double rl_proxima(const RlAlarma *a, double pared);   /* 0 si no volverá a sonar */
const char *rl_sonido(const Reloj *r);                /* el de lo que está sonando */
#endif
