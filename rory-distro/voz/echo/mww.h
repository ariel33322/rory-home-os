/* mww: modelos microWakeWord (TFLite int8 en streaming) sin TensorFlow. */
#ifndef MWW_H
#define MWW_H
#include <stddef.h>
#include <stdint.h>
typedef struct Mww Mww;
Mww *mww_abrir(const uint8_t *datos, size_t n, char *err, size_t nerr);   /* copia el modelo; NULL y motivo en err si no vale */
void mww_cerrar(Mww *m);
size_t mww_entrada(const Mww *m);                                          /* cuántos int8 espera cada paso (p. ej. 3 × 40) */
int mww_paso(Mww *m, const int8_t *x, size_t n, int *prob);                /* prob 0–255; 0 si va bien */
const char *mww_error(const Mww *m);
int mww_tipo_salida(const Mww *m);
#endif
