/* Táctil multitoque (protocolo B) del panel vertical, girado al marco 960x480 de Rory. Un dedo cada vez. */
#ifndef TACTIL_H
#define TACTIL_H
int tactil_iniciar(int fd);                       /* 0 si es un táctil que se entiende */
/* tipo: 0 baja, 1 mueve, 2 sube, 3 cancela. -1 si se perdió el dispositivo. */
int tactil_leer(void (*f)(int tipo, float x, float y));
#endif
