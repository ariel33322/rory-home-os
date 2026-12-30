/* local: voz sintetizada en el propio Echo (SVOX Pico, español), por pasos cortos para no parar el bucle de audio. */
#ifndef LOCAL_H
#define LOCAL_H
#include <stddef.h>
#include <stdint.h>
int local_abrir(const char *carpeta);                  /* 0 bien; se puede repetir: solo carga la primera vez */
void local_ajusta(int velocidad, int tono);            /* 100 y 100 son los de fábrica */
void local_texto(const char *t);                       /* añade texto; habla por frases completas */
void local_fin(void);                                  /* no viene más: di también lo que quede sin punto */
void local_calla(void);
int local_pendiente(void);                             /* 1 si queda algo por sintetizar */
size_t local_audio(int16_t *s, size_t max, double seg);/* muestras a 24 kHz; trabaja como mucho «seg» segundos */
#endif
