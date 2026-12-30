/* audio: micrófono y altavoz del Echo por el PCM del núcleo, sin alsa-lib y sin bloquear. En la Dell, «archivo:RUTA» los simula. */
#ifndef AUDIO_H
#define AUDIO_H
#include <stddef.h>
#include <stdint.h>
enum { MIC_TASA = 16000, MIC_PERIODO = 320, ALT_TASA = 48000, ALT_PERIODO = 768 };
typedef struct { int fd, archivo, canales, bytes, canal_eco; double t0, eco; long leidas; } Mic; /* eco: nivel RMS (escala de 16 bits, sin ganancia) del canal de retorno del altavoz en el último periodo */
typedef struct { int fd, retener, archivo, llevo; long escritas; } Alt; /* llevo: tramas ya entregadas del periodo a medias */
int mic_abrir(Mic *m, const char *dev);                 /* 0 bien; «archivo:» s16 de 1 canal, «archivo4:» s16 de 4 canales (el 2 hace de retorno del altavoz) */
int mic_leer(Mic *m, int16_t *s, int canal, double ganancia); /* MIC_PERIODO muestras de un canal, de 24 a 16 bits con ganancia; 0 si aún no hay; -1 error */
void mic_cerrar(Mic *m);
int mic_desde(Mic *m, int fd);                          /* PCM ya abierto por rory-hw */
int alt_desde(Alt *a, int fd);                          /* PCM ya abierto y configurado por rory-hw */
int alt_abrir(Alt *a, const char *dev, const char *retener);
int alt_escribir(Alt *a, const int16_t *estereo);       /* ALT_PERIODO tramas; 1 escrito, 0 lleno (se repite con el mismo periodo), -1 error */
void alt_cerrar(Alt *a, int esperar);
double curva_volumen(int p);
#endif
