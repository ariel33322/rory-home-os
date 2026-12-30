/* p_voz_local CARPETA SALIDA.pcm [velocidad tono]: la voz local dice un texto que llega a trozos, como desde la IA. */
#include "voz/echo/local.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
static double t(void) { struct timespec x; clock_gettime(CLOCK_MONOTONIC, &x); return x.tv_sec + x.tv_nsec / 1e9; }
static size_t todo(FILE *f, double *peor) { static int16_t s[4096]; size_t n = 0; long energia = 0; while (local_pendiente()) { double a = t(); size_t k = local_audio(s, 4096, .006); a = t() - a; if (a > *peor) *peor = a; for (size_t i = 0; i < k; i++) energia += abs(s[i]); n += k; if (f) fwrite(s, 2, k, f); } assert(!n || energia / (long)n > 100); return n; }
int main(int c, char **v) {
    assert(c > 2); assert(local_abrir("/no/existe")); assert(!local_abrir(v[1]) && !local_abrir(v[1])); if (c > 4) local_ajusta(atoi(v[3]), atoi(v[4]));
    FILE *f = fopen(v[2], "wb"); double p = 0, a = t();
    local_texto("¡Hola! Soy Rory Armi"); local_texto("del. Afuera hay 27.5 grados y está soleado. <b>No</b> & *sí*, ¿cómo te fue ma"); local_texto("ñana"); local_fin();
    size_t n = todo(f, &p); double d = n / 24000.; printf("%.2f s de voz en %.3f s; paso más largo %.1f ms\n", d, t() - a, p * 1e3); assert(d > 4 && d < 20);
    local_texto("Esto se interrumpe a la mitad. Y esto no debe sonar."); int16_t s[4096]; local_audio(s, 4096, .002); local_calla(); assert(!local_pendiente());
    local_texto("Listo."); local_fin(); n = todo(f, &p); assert(n > 6000 && n < 48000);
    for (int i = 0; i < 3000; i++) local_texto("palabra "); local_fin(); local_calla(); local_texto("... \n !? \n"); local_fin(); assert(!todo(NULL, &p)); fclose(f); puts("voz local: bien"); return 0;
}
