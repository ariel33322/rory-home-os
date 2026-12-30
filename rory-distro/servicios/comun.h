/* Lo que comparten los servicios sin pantalla: reloj, archivos enteros o nada, y el socket (3) con rory-hw. */
#ifndef COMUN_H
#define COMUN_H
#include <stddef.h>
enum { HW = 3, MAX_ORDEN = 6000 };
extern char casa[300];
double s_boot(void), s_pared(void);
int guardar(const char *nombre, const void *p, size_t n);  /* 0 bien; deja la versión anterior como NOMBRE.antes */
char *cargar(const char *nombre, size_t max);              /* NULL si no está o es demasiado grande */
int decir(const char *antes, const char *texto);           /* -1 si rory-hw ya no está */
void servicio(void);                                       /* señales, casa y registro */
#endif
