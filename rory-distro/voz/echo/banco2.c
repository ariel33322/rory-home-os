/* banco2: el mismo camino que rory-voz (microfrontend → int8 → modelos) con uno o dos modelos a la vez, para evaluaciones largas.
 * uso: banco2 MODELO1 [MODELO2] < audio s16 16 kHz   escribe en la salida un byte de probabilidad por paso y por modelo (intercalados);
 * al final, en stderr: segundos de audio, segundos de CPU, memoria máxima (KiB) */
#include "frontend/frontend.h"
#include "frontend/frontend_util.h"
#include "mww.h"
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
static unsigned char *lee(const char *n, size_t *k) { FILE *f = fopen(n, "rb"); if (!f) return NULL; fseek(f, 0, SEEK_END); long l = ftell(f); rewind(f); unsigned char *b = malloc(l > 0 ? (size_t)l : 1); *k = fread(b, 1, (size_t)l, f); fclose(f); return b; }
int main(int c, char **v) {
    if (c < 2 || c > 3) return 2; int nm = c - 1; Mww *m[2]; size_t paso[2], hay[2] = { 0, 0 }; int8_t x[2][256]; char e[96];
    for (int i = 0; i < nm; i++) { size_t k; unsigned char *b = lee(v[i + 1], &k); if (!b || !(m[i] = mww_abrir(b, k, e, sizeof e))) { fprintf(stderr, "modelo %s: %s\n", v[i + 1], b ? e : "no se lee"); return 1; } free(b); paso[i] = mww_entrada(m[i]); if (paso[i] > 256) return 1; }
    struct FrontendConfig cfg; struct FrontendState st; FrontendFillConfigWithDefaults(&cfg);
    cfg.window.size_ms = 30; cfg.window.step_size_ms = 10; cfg.filterbank.num_channels = 40; cfg.filterbank.lower_band_limit = 125; cfg.filterbank.upper_band_limit = 7500;
    cfg.noise_reduction.smoothing_bits = 10; cfg.noise_reduction.even_smoothing = .025f; cfg.noise_reduction.odd_smoothing = .06f; cfg.noise_reduction.min_signal_remaining = .05f;
    cfg.pcan_gain_control.enable_pcan = 1; cfg.pcan_gain_control.strength = .95f; cfg.pcan_gain_control.offset = 80; cfg.pcan_gain_control.gain_bits = 21; cfg.log_scale.enable_log = 1; cfg.log_scale.scale_shift = 6;
    if (!FrontendPopulateState(&cfg, &st, 16000)) return 1;
    static int16_t s[16000]; size_t n, total = 0; unsigned char out[2];
    while ((n = fread(s, 2, 160 * 20, stdin)) > 0) { const int16_t *p = s; total += n;
        while (n) { size_t leidas = 0; struct FrontendOutput o = FrontendProcessSamples(&st, p, n, &leidas); p += leidas; n -= leidas; if (!leidas) break; if (!o.size) continue;
            int listo = 1;
            for (int i = 0; i < nm; i++) { for (size_t j = 0; j < o.size; j++) { int32_t q = ((int32_t)o.values[j] * 256 + 333) / 666 - 128; x[i][hay[i]++] = (int8_t)(q < -128 ? -128 : q > 127 ? 127 : q); }
                if (hay[i] < paso[i]) { listo = 0; continue; } hay[i] = 0; int pr; if (mww_paso(m[i], x[i], paso[i], &pr)) { fprintf(stderr, "modelo: %s\n", mww_error(m[i])); return 1; } out[i] = (unsigned char)pr; }
            if (listo) fwrite(out, 1, (size_t)nm, stdout); } }
    struct rusage r; getrusage(RUSAGE_SELF, &r);
    fprintf(stderr, "audio %.1f s cpu %.3f s memoria %ld KiB\n", total / 16000., r.ru_utime.tv_sec + r.ru_stime.tv_sec + (r.ru_utime.tv_usec + r.ru_stime.tv_usec) / 1e6, r.ru_maxrss);
    return 0;
}
