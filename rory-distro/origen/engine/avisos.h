/* Avisos de los agentes: lista, ajustes y qué anunciar. Lógica pura: no dibuja, no suena y no conoce redes.
 * Solo informa: no existe ninguna operación para aprobar ni ejecutar nada en una laptop. */
#ifndef AVISOS_H
#define AVISOS_H
#include "json.h"
#include <stdint.h>
#include <time.h>
enum { AV_MAX = 60, AV_LAPS = 4 };
enum { AV_FIN, AV_PREGUNTA, AV_FALLO, AV_LIMITE, AV_PERMISO, AV_VENCIDO, AV_INCIERTO, AV_TIPOS };
enum { AV_G_FIN, AV_G_PERMISO, AV_G_ERROR, AV_GRUPOS };
typedef struct { char lap[17], proyecto[64]; double id, rev, t; int agente, tipo, resuelto, leido, nuevo; } Aviso;
typedef struct { char id[17], nombre[48]; char ultima[16]; int enlinea; double rev, dicho; } AvLap; /* rev: última recibida; dicho: última confirmada */
typedef struct { int activo, sonido, proyecto, segundos, horario, desde, hasta, dias, tipos[AV_INCIERTO], sonidos[AV_GRUPOS]; } AvCfg; /* dias: bit 0 = lunes */
typedef struct {
    AvCfg c; Aviso v[AV_MAX]; int n; AvLap l[AV_LAPS]; int nl;
    /* estado del aparato */
    int visible, dnd, quieto, noche, mudo; float volumen; double voz;
    double silencio, sono;
    struct { char lap[17]; double id, hasta; int n; } ban, tar; /* aviso en pantalla y tarjeta de TECHO5; n = 0: ninguno */
    void (*ev)(void *, const char *json); void *quien;
} Avisos;
extern const char *av_tipos[], *av_grupos[], *av_agentes[];
void av_init(Avisos *a);
void av_leer_cfg(Avisos *a, const Json *j);                    /* lo que falta o no vale toma su valor inicial */
void av_escribir_cfg(const Avisos *a, Buf *b);
int av_laptops(Avisos *a, const Json *lista);                  /* la lista completa; olvida los avisos de las que ya no están */
int av_mensaje(Avisos *a, const char *lap, const Json *m, double now); /* 0 si se entendió */
int av_paso(Avisos *a, double now, double epoch, const struct tm *t, int ocupado); /* 1 si cambió algo que se ve */
int av_grupo(int tipo);
int av_dudoso(const Avisos *a, const Aviso *v);                /* permiso que no se puede confirmar sin conexión */
int av_pendientes(const Avisos *a, int *grupo);
int av_callado(const Avisos *a, double now, const struct tm *t); /* 0 no, 1 No molestar, 2 silenciado un rato, 3 horario propio */
Aviso *av_busca(Avisos *a, const char *lap, double id);
const char *av_nombre(const Avisos *a, const char *lap);
void av_titulo(const Aviso *v, char *o, size_t n);
void av_detalle(const Avisos *a, const Aviso *v, char *o, size_t n);
void av_leido(Avisos *a, Aviso *v);
void av_leidos(Avisos *a);
void av_tarjeta_fuera(Avisos *a);                              /* la persona descartó la tarjeta */
void av_limpia(char *o, size_t n, const char *s);              /* UTF-8 válido, sin controles ni caracteres invisibles */
#endif
