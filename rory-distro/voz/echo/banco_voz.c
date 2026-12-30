/* banco_voz: en la Dell, el mismo camino que el Echo. Audio s16 16 kHz → características (microfrontend) → int8 → modelo.
 * uso: banco_voz MODELO.tflite AUDIO.raw   imprime por línea: «f» y las 40 características int8 de cada trama, «p» y la probabilidad de cada paso */
#include "frontend/frontend.h"
#include "frontend/frontend_util.h"
#include "mww.h"
#include <stdio.h>
#include <stdlib.h>
static unsigned char *lee(const char *n, size_t *k) { FILE *f = fopen(n, "rb"); if (!f) return NULL; fseek(f, 0, SEEK_END); long l = ftell(f); rewind(f); unsigned char *b = malloc(l > 0 ? (size_t)l : 1); *k = fread(b, 1, (size_t)(l > 0 ? l : 0), f); fclose(f); return b; }
int main(int c, char **v) {
    if (c != 3) return 2; size_t nm, na; unsigned char *mb = lee(v[1], &nm), *ab = lee(v[2], &na); char e[96]; if (!mb || !ab) return 1;
    Mww *m = mww_abrir(mb, nm, e, sizeof e); if (!m) { fprintf(stderr, "modelo: %s\n", e); return 1; }
    struct FrontendConfig cfg; struct FrontendState st; FrontendFillConfigWithDefaults(&cfg);
    cfg.window.size_ms = 30; cfg.window.step_size_ms = 10; cfg.filterbank.num_channels = 40; cfg.filterbank.lower_band_limit = 125; cfg.filterbank.upper_band_limit = 7500;
    cfg.noise_reduction.smoothing_bits = 10; cfg.noise_reduction.even_smoothing = .025f; cfg.noise_reduction.odd_smoothing = .06f; cfg.noise_reduction.min_signal_remaining = .05f;
    cfg.pcan_gain_control.enable_pcan = 1; cfg.pcan_gain_control.strength = .95f; cfg.pcan_gain_control.offset = 80; cfg.pcan_gain_control.gain_bits = 21; cfg.log_scale.enable_log = 1; cfg.log_scale.scale_shift = 6;
    if (!FrontendPopulateState(&cfg, &st, 16000)) return 1;
    size_t paso = mww_entrada(m), hay = 0; int8_t *x = malloc(paso); const int16_t *s = (const int16_t *)ab; size_t n = na / 2;
    while (n) { size_t leidas = 0; struct FrontendOutput o = FrontendProcessSamples(&st, s, n, &leidas); s += leidas; n -= leidas; if (!leidas && !o.size) break;
        if (!o.size) continue; printf("f");
        for (size_t i = 0; i < o.size; i++) { int32_t q = ((int32_t)o.values[i] * 256 + 333) / 666 - 128; if (q < -128) q = -128; if (q > 127) q = 127; x[hay++] = (int8_t)q; printf(" %d", q); } printf("\n");
        if (hay == paso) { int p; if (mww_paso(m, x, paso, &p)) { fprintf(stderr, "modelo: %s\n", mww_error(m)); return 1; } printf("p %d\n", p); hay = 0; } }
    return 0;
}
