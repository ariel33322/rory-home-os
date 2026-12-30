/* Sonidos propios por el PCM del aparato, sin alsa-lib. Solo reproducción: este sistema no abre ningún micrófono para escuchar.
 *
 * En el núcleo 4.9 del Echo, si DL1 se abre sin otra secuencia abierta, su memoria va a la SRAM y la primera copia provoca un
 * pánico. TECHO5 (MIT) lo halló y lo evita abriendo otro nodo y dejándolo sin configurar; aquí se hace igual y, si ese
 * nodo no se puede abrir, no se toca nada. El anillo se llena entero antes de arrancar por el mismo motivo. */
#define _GNU_SOURCE
#include "aparato.h"
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <sound/asound.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <unistd.h>
enum { RATE = 48000, PERIODO = 768, PERIODOS = 4 };

double curva_volumen(int p) { /* 30 pasos de TECHO5 para este altavoz: -45 dB abajo, -24 en la mitad, -6 arriba */
    if (p <= 0) return 0;
    double paso = p * 30 / 100., db = paso <= 15 ? -45 + (paso < 1 ? 0 : (paso - 1) * 1.5) : -24 + (paso - 15) * 1.2;
    return pow(10, fmin(db, -6) / 20);
}
static struct snd_mask *msk(struct snd_pcm_hw_params *p, int k) { return &p->masks[k - SNDRV_PCM_HW_PARAM_FIRST_MASK]; }
static struct snd_interval *itv(struct snd_pcm_hw_params *p, int k) { return &p->intervals[k - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL]; }
static void pon(struct snd_pcm_hw_params *p, int k, unsigned v) { struct snd_interval *i = itv(p, k); i->min = i->max = v; i->integer = 1; }
static void una(struct snd_pcm_hw_params *p, int k, unsigned b) { struct snd_mask *m = msk(p, k); memset(m, 0, sizeof *m); m->bits[b >> 5] = 1u << (b & 31); }

static int abrir(const char *dev) {
    int fd = open(dev, O_RDWR | O_NONBLOCK | O_CLOEXEC); if (fd < 0) { fprintf(stderr, "sonido: %s: %s\n", dev, strerror(errno)); return -1; }
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
    struct snd_pcm_hw_params h; memset(&h, 0, sizeof h);
    for (int k = SNDRV_PCM_HW_PARAM_FIRST_MASK; k <= SNDRV_PCM_HW_PARAM_LAST_MASK; k++) memset(msk(&h, k), 0xff, sizeof(struct snd_mask));
    for (int k = SNDRV_PCM_HW_PARAM_FIRST_INTERVAL; k <= SNDRV_PCM_HW_PARAM_LAST_INTERVAL; k++) itv(&h, k)->max = ~0u;
    h.rmask = ~0u; h.info = ~0u;
    una(&h, SNDRV_PCM_HW_PARAM_ACCESS, SNDRV_PCM_ACCESS_RW_INTERLEAVED); una(&h, SNDRV_PCM_HW_PARAM_FORMAT, SNDRV_PCM_FORMAT_S16_LE); una(&h, SNDRV_PCM_HW_PARAM_SUBFORMAT, SNDRV_PCM_SUBFORMAT_STD);
    pon(&h, SNDRV_PCM_HW_PARAM_CHANNELS, 2); pon(&h, SNDRV_PCM_HW_PARAM_SAMPLE_BITS, 16); pon(&h, SNDRV_PCM_HW_PARAM_FRAME_BITS, 32); pon(&h, SNDRV_PCM_HW_PARAM_RATE, RATE);
    pon(&h, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, PERIODO); pon(&h, SNDRV_PCM_HW_PARAM_PERIODS, PERIODOS);
    if (ioctl(fd, SNDRV_PCM_IOCTL_HW_PARAMS, &h)) { fprintf(stderr, "sonido: formato no admitido: %s\n", strerror(errno)); close(fd); return -1; }
    struct snd_pcm_sw_params s; memset(&s, 0, sizeof s);
    s.tstamp_mode = SNDRV_PCM_TSTAMP_NONE; s.period_step = 1; s.avail_min = PERIODO; s.start_threshold = PERIODO * PERIODOS; s.stop_threshold = PERIODO * PERIODOS;
    s.boundary = PERIODO * PERIODOS; while (s.boundary * 2 <= 0x7fffffffUL - PERIODO * PERIODOS) s.boundary *= 2;
    if (ioctl(fd, SNDRV_PCM_IOCTL_SW_PARAMS, &s) || ioctl(fd, SNDRV_PCM_IOCTL_PREPARE)) { fprintf(stderr, "sonido: no se preparó: %s\n", strerror(errno)); close(fd); return -1; }
    return fd;
}
/* El MAX98396 arranca en un modo seguro que quita unos 30 dB; se desactiva por su nombre, si el aparato lo tiene. */
static void mezclador(void) {
    const char *dev = eq("SONIDO_CONTROL", ""), *n = eq("SONIDO_CERO", ""); if (!*dev || !*n) return;
    int fd = open(dev, O_RDWR | O_CLOEXEC); if (fd < 0) return;
    struct snd_ctl_elem_value *v = calloc(1, sizeof *v); if (v) { v->id.iface = SNDRV_CTL_ELEM_IFACE_MIXER; snprintf((char *)v->id.name, sizeof v->id.name, "%s", n); if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, v) < 0 && errno != ENOENT) fprintf(stderr, "sonido: %s: %s\n", n, strerror(errno)); free(v); }
    close(fd);
}
static int ctl_poner(int fd, const char *n, long val, long otro) {
    struct snd_ctl_elem_info *i = calloc(1, sizeof *i);
    struct snd_ctl_elem_value *v = calloc(1, sizeof *v);
    int ok = 0;
    if (i && v) {
        i->id.iface = SNDRV_CTL_ELEM_IFACE_MIXER;
        snprintf((char *)i->id.name, sizeof i->id.name, "%s", n);
        if (!ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, i)) {
            unsigned cnt = i->count;
            if (cnt < 1) cnt = 1;
            if (cnt > 128) cnt = 128;
            v->id = i->id;
            for (unsigned k = 0; k < cnt; k++) v->value.integer.value[k] = otro;
            (void)ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, v);
            for (unsigned k = 0; k < cnt; k++) v->value.integer.value[k] = val;
            if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, v) < 0) fprintf(stderr, "sonido: %s=%ld: %s\n", n, val, strerror(errno));
            else ok = 1;
        } else if (errno != ENOENT) fprintf(stderr, "sonido: %s: %s\n", n, strerror(errno));
    }
    free(i); free(v);
    return ok;
}
/* Sin el HAL de Android, el TLV320AIC3101 del Echo arranca con las entradas desconectadas y ganancia 0 (-95 dBFS).
 * Se enrutan DIF1_L/R, se quita el silencio del ADC y se fija MICPGA en 20 dB (40 pasos de 0,5 dB), como hace TECHO5. */
void sonido_micro(void) {
    const char *dev = eq("SONIDO_CONTROL", ""); if (!*dev) return;
    int fd = open(dev, O_RDWR | O_CLOEXEC); if (fd < 0) return;
    long pga = eq_n("VOZ_MIC_GANANCIA", 40); if (pga < 0) pga = 0; if (pga > 119) pga = 119;
    static const struct { const char *n; long v, o; } C[] = {
        { "ADC_A DIF1_L Input Gain", 0, 1 },
        { "ADC_A DIF1_R Input Gain", 0, 1 },
        { "ADC_A Left Ip Select ADC_A DIF1_L switch", 1, 0 },
        { "ADC_A Right Ip Select ADC_A DIF1_R switch", 1, 0 },
        { "ADC_A Left Mute", 0, 1 },
        { "ADC_A Right Mute", 0, 1 },
    };
    int ok = 0;
    for (size_t k = 0; k < sizeof C / sizeof *C; k++) ok += ctl_poner(fd, C[k].n, C[k].v, C[k].o);
    ok += ctl_poner(fd, "ADC_A MICPGA Volume Ctrl", pga, pga > 0 ? pga - 1 : 1);
    close(fd);
    if (ok) fprintf(stderr, "sonido: micrófono listo (%d controles, pga %ld)\n", ok, pga);
}
static int tocar(const double *f, int nf, double g) {
    const char *ret = eq("SONIDO_RETENER", ""); int rf = -1;
    if (*ret && (rf = open(ret, O_RDWR | O_NONBLOCK | O_CLOEXEC)) < 0) { fprintf(stderr, "sonido: no se pudo retener %s; no se toca nada\n", ret); return 1; }
    mezclador(); int fd = abrir(eq("SONIDO", "/dev/snd/pcmC0D0p")); if (fd < 0) return 1;
    const int nota = RATE * 14 / 100, cola = RATE * 35 / 100, total = (nota * (nf - 1) + cola + PERIODO - 1) / PERIODO * PERIODO + PERIODO * PERIODOS; int16_t b[PERIODO * 2];
    for (int t = 0; t < total; t += PERIODO) {
        for (int i = 0; i < PERIODO; i++) {
            double s = 0; for (int k = 0; k < nf; k++) { double u = (t + i - k * nota) / (double)RATE; if (u >= 0 && u < .35) s += sin(2 * M_PI * f[k] * u) * fmin(1, u / .006) * exp(-u * 9) * fmin(1, (.35 - u) / .02); }
            s *= .5 * g; b[2 * i] = b[2 * i + 1] = (int16_t)lrint(fmax(-1, fmin(1, s)) * 32767);
        }
        struct snd_xferi x = { .buf = b, .frames = PERIODO }; int r, otra = 0;
        while ((r = ioctl(fd, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x)) < 0 && errno == EPIPE && otra++ < 2) ioctl(fd, SNDRV_PCM_IOCTL_PREPARE);
        if (r < 0) { fprintf(stderr, "sonido: escritura: %s\n", strerror(errno)); return 1; }
    }
    ioctl(fd, SNDRV_PCM_IOCTL_DRAIN); close(fd); if (rf >= 0) close(rf);
    return 0;
}
/* El altavoz para rory-voz, que no tiene permisos sobre /dev/snd: se retiene el otro nodo (queda en *ret, lo cierra rory-hw
 * cuando la voz lo suelta) y se entrega el PCM ya configurado. -1 si no se puede. */
int sonido_altavoz(int *ret) {
    const char *r = eq("SONIDO_RETENER", ""); *ret = -1;
    if (!*eq("SONIDO", "") || (*r && (*ret = open(r, O_RDWR | O_NONBLOCK | O_CLOEXEC)) < 0)) return -1;
    mezclador(); int fd = abrir(eq("SONIDO", "/dev/snd/pcmC0D0p")); if (fd < 0 && *ret >= 0) { close(*ret); *ret = -1; }
    return fd;
}
/* Timbre de alarma: se repite y crece durante 30 s. Termina con SIGTERM, siempre cerrando el PCM en orden. */
typedef struct { double t, f, d; } Nota;
static const struct { const char *n; double per, ar; Nota k[8]; } TIM[] = { /* ar: cuánto brillan los armónicos */
    { "amanecer", 3.2, .15, { { 0, 523.25, 1.1 }, { .4, 659.26, 1.1 }, { .8, 783.99, 1.1 }, { 1.2, 1046.5, 1.6 }, { 1.7, 783.99, 1.2 } } },
    { "campana", 2.4, .45, { { 0, 659.26, 2.2 }, { 1.2, 523.25, 1.2 } } },
    { "digital", 1.2, .6, { { 0, 987.77, .11 }, { .16, 987.77, .11 }, { .32, 987.77, .11 }, { .48, 987.77, .11 } } },
    { "suave", 4, .05, { { 0, 392, 1.9 }, { 1, 493.88, 1.9 }, { 2, 587.33, 1.9 } } },
    { "temporizador", 1.8, .3, { { 0, 880, .3 }, { .22, 1108.73, .3 }, { .44, 1318.51, .5 } } } };
static volatile sig_atomic_t basta; static void para(int s) { (void)s; basta = 1; }
static int timbre(int q, double g, double dura) {
    const char *ret = eq("SONIDO_RETENER", ""); int rf = -1;
    if (*ret && (rf = open(ret, O_RDWR | O_NONBLOCK | O_CLOEXEC)) < 0) { fprintf(stderr, "sonido: no se pudo retener %s; no se toca nada\n", ret); return 1; }
    mezclador(); int fd = abrir(eq("SONIDO", "/dev/snd/pcmC0D0p")), e = 0; if (fd < 0) return 1;
    int16_t b[PERIODO * 2]; const long per = (long)(TIM[q].per * RATE);
    for (long t = 0; !basta && t < dura * RATE; t += PERIODO) {
        for (int i = 0; i < PERIODO; i++) {
            double u = (double)((t + i) % per) / RATE, s = 0, a = fmin(1, .3 + .7 * (t + i) / (30. * RATE));
            for (const Nota *k = TIM[q].k; k < TIM[q].k + 8 && k->f > 0; k++) { double x = u - k->t; if (x < 0 || x >= k->d) continue; double w = 2 * M_PI * k->f * x; s += (sin(w) + TIM[q].ar * (.5 * sin(2 * w) + .25 * sin(3 * w))) * fmin(1, x / .008) * exp(-3 * x / k->d) * fmin(1, (k->d - x) / .02); }
            b[2 * i] = b[2 * i + 1] = (int16_t)lrint(fmax(-1, fmin(1, s * .6 * a * g)) * 32767);
        }
        struct snd_xferi x = { .buf = b, .frames = PERIODO }; int r, otra = 0;
        while ((r = ioctl(fd, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x)) < 0 && errno == EPIPE && otra++ < 2) ioctl(fd, SNDRV_PCM_IOCTL_PREPARE);
        if (r < 0 && !basta && errno != EINTR) { fprintf(stderr, "sonido: escritura: %s\n", strerror(errno)); e = 1; break; }
    }
    ioctl(fd, SNDRV_PCM_IOCTL_DROP); close(fd); if (rf >= 0) close(rf);
    return e;
}
int sonido_timbre(const char *n, int vol, int segundos) {
    int q = -1; for (int i = 0; i < 5; i++) if (!strcmp(TIM[i].n, n)) q = i;
    if (q < 0 || !*eq("SONIDO", "")) return -1;
    double g = curva_volumen(vol < 25 ? 25 : vol); /* una alarma nunca es muda, esté como esté el volumen general */
    pid_t p = fork(); if (p < 0) return -1;
    if (!p) { sigset_t v; struct sigaction a = { .sa_handler = para }; sigaction(SIGTERM, &a, NULL); prctl(PR_SET_PDEATHSIG, SIGTERM); signal(SIGALRM, SIG_DFL); sigemptyset(&v); sigprocmask(SIG_SETMASK, &v, NULL); alarm((unsigned)segundos + 10); _exit(timbre(q, g, segundos)); }
    return (int)p;
}
int sonido_tocar(const char *n, int vol) {
    static const struct { const char *n; double f[3]; int k; } S[] = { { "done", { 659.26, 987.77 }, 2 }, { "chime", { 783.99, 1046.5 }, 2 }, { "error", { 440, 349.23 }, 2 }, { "tecla", { 880 }, 1 } };
    double g = curva_volumen(vol); int q = -1; for (int i = 0; i < 4; i++) if (!strcmp(S[i].n, n)) q = i;
    if (q < 0 || g <= 0 || !*eq("SONIDO", "")) return -1;
    pid_t p = fork(); if (p < 0) return -1;
    if (!p) { signal(SIGALRM, SIG_DFL); signal(SIGTERM, SIG_DFL); alarm(5); _exit(tocar(S[q].f, S[q].k, g)); }
    return (int)p;
}
