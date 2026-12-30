/* Capa de hardware de Rory Home OS. Lo que cambia de un aparato a otro está en /etc/rory/equipo.conf; aquí no hay
 * ninguna ruta escrita en el código. Los datos del Echo Show 5 2.ª gen. proceden de TECHO5 (licencia MIT). */
#ifndef APARATO_H
#define APARATO_H
#include <stdint.h>
const char *eq(const char *clave, const char *defecto);   /* valor de equipo.conf */
int eq_n(const char *clave, int defecto);
int eq_leer(const char *ruta);

int entrada_abrir(const char *nombre, int exclusiva);     /* /dev/input/eventN cuyo nombre es ese; -1 si no está */

int brillo_listo(void);
void brillo_poner(int porciento);                          /* 5-100, lo que pide la persona */
void brillo_auto(int si);
void brillo_lux(double lux);
int brillo_paso(double ahora);                             /* acerca la luz a su destino; ms hasta el próximo paso, -1 si ya llegó */

int silencio_leer(void);                                   /* 1 micrófonos cortados, 0 no, -1 no se sabe */

void luz_encender(void);

int guardian_abrir(void);                                  /* watchdog */
void guardian_tocar(void);
int guardian_abierto(void);
void guardian_soltar(void);

/* Toca un sonido propio en un proceso aparte. 0 si se pudo empezar. */
int sonido_tocar(const char *nombre, int volumen);
/* Se repite hasta SIGTERM o hasta «segundos», creciendo durante medio minuto. Devuelve su pid. */
int sonido_timbre(const char *nombre, int volumen, int segundos);
int sonido_altavoz(int *retenido);                        /* PCM del altavoz ya configurado, para rory-voz */
void sonido_micro(void);                                  /* enruta y ajusta la ganancia del ADC del micrófono */
double curva_volumen(int porciento);                       /* ganancia lineal, nunca más de -6 dB */
#endif
