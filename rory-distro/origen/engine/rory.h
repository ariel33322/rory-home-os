/* Motor de Rory Home OS: dibuja la interfaz y atiende el tacto. No sabe nada de redes, de TECHO5 ni de
 * Tuya: los servicios le dan datos con rory_data() y reciben lo que pide la persona con rory_event().
 * El mismo código dibuja en el Echo Show y en la vista previa de Rory Home Studio. */
#ifndef RORY_ENGINE_H
#define RORY_ENGINE_H
#include <stdint.h>
#define RORY_W 960
#define RORY_H 480
typedef struct Rory Rory;

Rory *rory_new(const char *assets);               /* carpeta con fonts/ */
void rory_free(Rory *r);
const uint32_t *rory_pixels(Rory *r);             /* 960x480, XRGB8888 (B,G,R,X en memoria) */

/* Configuración en JSON. Lo que falta toma su valor por defecto, lo que se sale de rango se ajusta.
 * rory_config devuelve la configuración completa ya normalizada; el puntero vale hasta la próxima llamada. */
int rory_set_config(Rory *r, const char *json);   /* 0 bien, -1 JSON ilegible (no cambia nada) */
const char *rory_config(Rory *r);
const char *rory_catalog(Rory *r);                /* fondos, fuentes, aplicaciones, widgets y límites */
void rory_wallpaper(Rory *r, const uint32_t *px); /* imagen ya recortada a 960x480; NULL la quita */

void rory_data(Rory *r, const char *json);        /* clima, luces, asistente, multimedia, sistema */
/* tipo: 0 baja, 1 mueve, 2 sube, 3 cancela. ms: reloj monótono, el mismo que rory_tick */
void rory_touch(Rory *r, int type, float x, float y, double ms);
void rory_command(Rory *r, const char *cmd);      /* "home", "dock", "control", "avisos", "tarjeta:fuera", "app:lights", "edit", "studio:1", "select:id" */
/* Avanza y dibuja si hace falta. epoch: hora unix. Devuelve 1 si la imagen cambió; y0,y1: filas cambiadas. */
int rory_tick(Rory *r, double ms, double epoch, int *y0, int *y1);
int rory_busy(Rory *r);                           /* 1 mientras hay animación o un dedo */
int rory_wait(Rory *r);                           /* ms que se puede dormir antes del próximo rory_tick; 0 si hay animación */
const char *rory_event(Rory *r);                  /* siguiente suceso en JSON, o NULL */
const char *rory_layout(Rory *r);                 /* recuadros de los elementos de inicio */
/* Avisos de los agentes. Su configuración va aparte del diseño. Funcionan también sin pantalla: entonces se llama a
 * rory_avisos_tick en lugar de rory_tick, tras rory_data({"aparato":{"visible":false}}). */
int rory_avisos_mensaje(Rory *r, const char *laptop, const char *json, double ms); /* 0 si se entendió */
int rory_set_avisos(Rory *r, const char *json);
const char *rory_avisos(Rory *r);
void rory_avisos_tick(Rory *r, double ms, double epoch);
void rory_thumb(int scene, int w, int h, uint32_t *px); /* miniatura de un fondo */
#endif
