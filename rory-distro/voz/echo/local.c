/* local: ver local.h. Pico entrega 16 kHz; aquí se pasa a los 24 kHz de la cola de rory-voz. */
#define _GNU_SOURCE
#include "local.h"
#include "picoapi.h"
#include "picodefs.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
enum { ARENA = 2500000, MAXT = 16384 };
static void *arena; static pico_System sis; static pico_Resource ta, sg; static pico_Engine mot;
static int vel = 100, ton = 100, hablando;
static char crudo[1024]; static size_t ncrudo;              /* la frase que se está recibiendo */
static char sal[MAXT]; static size_t ini, fin;              /* frases completas para Pico, cada una terminada en 0 */
static int16_t ant; static int fase;                         /* interpolación 2 → 3 */

int local_abrir(const char *c) {
    char r[320]; pico_Retstring n; if (mot) return 0; if (!arena && !(arena = malloc(ARENA))) return -1;
    if (pico_initialize(arena, ARENA, &sis)) return -1;
    int e = 1; static const pico_Char V[] = "Rory";
    do {
        snprintf(r, sizeof r, "%s/es-ES_ta.bin", c); if (pico_loadResource(sis, (pico_Char *)r, &ta)) break;
        snprintf(r, sizeof r, "%s/es-ES_zl0_sg.bin", c); if (pico_loadResource(sis, (pico_Char *)r, &sg)) break;
        if (pico_createVoiceDefinition(sis, V)) break;
        if (pico_getResourceName(sis, ta, n) || pico_addResourceToVoiceDefinition(sis, V, (pico_Char *)n)) break;
        if (pico_getResourceName(sis, sg, n) || pico_addResourceToVoiceDefinition(sis, V, (pico_Char *)n)) break;
        e = pico_newEngine(sis, V, &mot) != 0;
    } while (0);
    if (e) { mot = NULL; pico_terminate(&sis); free(arena); arena = NULL; return -1; }
    return 0;
}
void local_ajusta(int v, int t) { vel = v < 50 ? 50 : v > 200 ? 200 : v; ton = t < 50 ? 50 : t > 150 ? 150 : t; }
static void frase(void) { /* pasa «crudo» a la cola con sus marcas; si no cabe, se pierde esa frase y no otra */
    size_t i = 0; while (i < ncrudo && (unsigned char)crudo[i] <= ' ') i++; crudo[ncrudo] = 0;
    int dice = 0; for (size_t k = i; k < ncrudo; k++) dice |= (unsigned char)crudo[k] >= 0x80 || (crudo[k] >= '0' && crudo[k] <= '9') || ((crudo[k] | 32) >= 'a' && (crudo[k] | 32) <= 'z');
    if (dice && mot) {
        if (ini) { memmove(sal, sal + ini, fin - ini); fin -= ini; ini = 0; }
        int n = snprintf(sal + fin, MAXT - fin, "<volume level=\"65\"><speed level=\"%d\"><pitch level=\"%d\">%s</pitch></speed></volume>", vel, ton, crudo + i);
        if (n > 0 && (size_t)n < MAXT - fin) fin += (size_t)n + 1;
    }
    ncrudo = 0;
}
void local_texto(const char *t) {
    for (; *t; t++) {
        char c = *t; if (c == '<' || c == '>' || c == '&' || c == '*' || c == '_' || c == '#' || c == '\\') c = ' '; /* ni marcas ni formato */
        int corte = c == '\n';
        if (ncrudo && c == ' ') { char p = crudo[ncrudo - 1]; corte |= p == '.' || p == '!' || p == '?' || ((p == ',' || p == ';' || p == ':') && ncrudo > 120) || ncrudo > sizeof crudo - 80; }
        if (corte) frase(); else if (ncrudo < sizeof crudo - 1) crudo[ncrudo++] = (unsigned char)c < ' ' ? ' ' : c;
    }
}
void local_fin(void) { if (ncrudo) frase(); }
void local_calla(void) { ncrudo = ini = fin = 0; ant = 0; fase = 0; if (mot && hablando) pico_resetEngine(mot, PICO_RESET_SOFT); hablando = 0; }
int local_pendiente(void) { return mot && (ncrudo || fin > ini || hablando); }
static double reloj(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
size_t local_audio(int16_t *s, size_t max, double seg) {
    size_t n = 0; double tope = reloj() + seg; if (!mot) return 0;
    while (n + 256 <= max && (hablando || fin > ini)) {
        if (fin > ini) { pico_Int16 k = 0; size_t q = fin - ini; if (pico_putTextUtf8(mot, (pico_Char *)sal + ini, (pico_Int16)(q > 1000 ? 1000 : q), &k)) { pico_resetEngine(mot, PICO_RESET_FULL); local_calla(); break; } ini += (size_t)k; if (ini == fin) ini = fin = 0; if (k) hablando = 1; }
        int16_t b[64]; pico_Int16 k = 0, tipo = 0; pico_Status r = pico_getData(mot, b, sizeof b, &k, &tipo);
        for (int i = 0; i < k / 2; i++) { /* por cada dos muestras de entrada salen tres */
            int v = b[i]; if (!fase) { s[n++] = (int16_t)((ant + 2 * v) / 3); fase = 1; } else { s[n++] = (int16_t)((2 * ant + v) / 3 + 0); s[n++] = (int16_t)v; fase = 0; }
            ant = (int16_t)v; }
        if (r == PICO_STEP_IDLE) { if (fin == ini) hablando = 0; }
        else if (r != PICO_STEP_BUSY) { fprintf(stderr, "voz: la voz local falló (%d)\n", (int)r); pico_resetEngine(mot, PICO_RESET_FULL); local_calla(); break; }
        if (reloj() >= tope) break;
    }
    return n;
}
