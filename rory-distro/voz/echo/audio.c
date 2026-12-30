/* audio: el mismo acceso al PCM que hw/sonido.c y prueba-mic/grabar.c, pero sin bloquear, para un bucle con poll.
 * Micrófono: S24_3LE, 4 canales a 16 kHz (0 y 1 son micrófonos; 2 y 3, la vuelta del altavoz). Anillo de unos 640 ms.
 * Altavoz: S16_LE estéreo a 48 kHz; como en sonido.c se retiene otro nodo antes de abrirlo (pánico del núcleo 4.9 con DL1). */
#define _GNU_SOURCE
#include "audio.h"
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <sound/asound.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
enum { MIC_PERIODOS = 8, ALT_PERIODOS = 4 };
static int llevo; /* tramas ya leídas del periodo en curso */

double curva_volumen(int p) { /* la de hw/sonido.c: 30 pasos de TECHO5 para este altavoz */
    if (p <= 0) return 0;
    double paso = p * 30 / 100., db = paso <= 15 ? -45 + (paso < 1 ? 0 : (paso - 1) * 1.5) : -24 + (paso - 15) * 1.2;
    return pow(10, fmin(db, -6) / 20);
}
static double ahora(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static struct snd_mask *msk(struct snd_pcm_hw_params *p, int k) { return &p->masks[k - SNDRV_PCM_HW_PARAM_FIRST_MASK]; }
static struct snd_interval *itv(struct snd_pcm_hw_params *p, int k) { return &p->intervals[k - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL]; }
static void pon(struct snd_pcm_hw_params *p, int k, unsigned v) { struct snd_interval *i = itv(p, k); i->min = i->max = v; i->integer = 1; }
static void una(struct snd_pcm_hw_params *p, int k, unsigned b) { struct snd_mask *m = msk(p, k); memset(m, 0, sizeof *m); m->bits[b >> 5] = 1u << (b & 31); }
static int pcm_fd(int fd, const char *dev, int fmt, int can, int bits, unsigned tasa, unsigned per, unsigned nper, int captura) {
    struct snd_pcm_hw_params h; memset(&h, 0, sizeof h);
    for (int k = SNDRV_PCM_HW_PARAM_FIRST_MASK; k <= SNDRV_PCM_HW_PARAM_LAST_MASK; k++) memset(msk(&h, k), 0xff, sizeof(struct snd_mask));
    for (int k = SNDRV_PCM_HW_PARAM_FIRST_INTERVAL; k <= SNDRV_PCM_HW_PARAM_LAST_INTERVAL; k++) itv(&h, k)->max = ~0u;
    h.rmask = h.info = ~0u;
    una(&h, SNDRV_PCM_HW_PARAM_ACCESS, SNDRV_PCM_ACCESS_RW_INTERLEAVED); una(&h, SNDRV_PCM_HW_PARAM_FORMAT, (unsigned)fmt); una(&h, SNDRV_PCM_HW_PARAM_SUBFORMAT, SNDRV_PCM_SUBFORMAT_STD);
    pon(&h, SNDRV_PCM_HW_PARAM_CHANNELS, (unsigned)can); pon(&h, SNDRV_PCM_HW_PARAM_SAMPLE_BITS, (unsigned)bits); pon(&h, SNDRV_PCM_HW_PARAM_FRAME_BITS, (unsigned)(can * bits)); pon(&h, SNDRV_PCM_HW_PARAM_RATE, tasa);
    pon(&h, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, per); pon(&h, SNDRV_PCM_HW_PARAM_PERIODS, nper);
    if (ioctl(fd, SNDRV_PCM_IOCTL_HW_PARAMS, &h)) { fprintf(stderr, "voz: %s: formato no admitido: %s\n", dev, strerror(errno)); close(fd); return -1; }
    struct snd_pcm_sw_params s; memset(&s, 0, sizeof s);
    s.tstamp_mode = SNDRV_PCM_TSTAMP_NONE; s.period_step = 1; s.avail_min = per; s.start_threshold = captura ? 1 : per * nper; s.stop_threshold = per * nper;
    s.boundary = per * nper; while (s.boundary * 2 <= 0x7fffffffUL - per * nper) s.boundary *= 2;
    if (ioctl(fd, SNDRV_PCM_IOCTL_SW_PARAMS, &s) || ioctl(fd, SNDRV_PCM_IOCTL_PREPARE) || (captura && ioctl(fd, SNDRV_PCM_IOCTL_START))) { fprintf(stderr, "voz: %s: no se preparó: %s\n", dev, strerror(errno)); close(fd); return -1; }
    return fd;
}
static int pcm(const char *dev, int fmt, int can, int bits, unsigned tasa, unsigned per, unsigned nper, int captura) {
    int fd = open(dev, O_RDWR | O_NONBLOCK | O_CLOEXEC); if (fd < 0) { fprintf(stderr, "voz: %s: %s\n", dev, strerror(errno)); return -1; }
    return pcm_fd(fd, dev, fmt, can, bits, tasa, per, nper, captura);
}
int mic_desde(Mic *m, int fd) { /* el PCM que entrega rory-hw ya abierto */
    memset(m, 0, sizeof *m); llevo = 0; m->canal_eco = 2; m->canales = 4; m->bytes = 3; fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
    m->fd = pcm_fd(fd, "micrófono", SNDRV_PCM_FORMAT_S24_3LE, 4, 24, MIC_TASA, MIC_PERIODO, MIC_PERIODOS, 1); return m->fd < 0 ? -1 : 0;
}
int alt_desde(Alt *a, int fd) { /* rory-hw lo entrega abierto y configurado, y retiene él el otro nodo */
    memset(a, 0, sizeof *a); a->retener = -1; a->fd = fd; fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK); return 0;
}

int mic_abrir(Mic *m, const char *dev) {
    memset(m, 0, sizeof *m);
    m->canal_eco = 2;
    if (!strncmp(dev, "archivo:", 8)) { m->fd = open(dev + 8, O_RDONLY | O_CLOEXEC); m->archivo = 1; m->canales = 1; m->bytes = 2; m->canal_eco = -1; m->t0 = ahora(); return m->fd < 0 ? -1 : 0; }
    if (!strncmp(dev, "archivo4:", 9)) { m->fd = open(dev + 9, O_RDONLY | O_CLOEXEC); m->archivo = 1; m->canales = 4; m->bytes = 2; m->t0 = ahora(); return m->fd < 0 ? -1 : 0; }
    m->canales = 4; m->bytes = 3; m->fd = pcm(dev, SNDRV_PCM_FORMAT_S24_3LE, 4, 24, MIC_TASA, MIC_PERIODO, MIC_PERIODOS, 1); return m->fd < 0 ? -1 : 0;
}
int mic_leer(Mic *m, int16_t *s, int canal, double ganancia) {
    static unsigned char b[MIC_PERIODO * 4 * 3]; /* lo que falte de un periodo queda aquí hasta la próxima lectura */
    if (m->archivo) { /* al ritmo real, para que la Dell se comporte como el Echo */
        if (ahora() - m->t0 < (m->leidas + MIC_PERIODO) / (double)MIC_TASA) return 0;
        size_t t = (size_t)MIC_PERIODO * 2 * (size_t)m->canales; ssize_t n = read(m->fd, b, t); m->eco = 0;
        if (n <= 0) { memset(s, 0, MIC_PERIODO * 2); m->leidas += MIC_PERIODO; return 1; } /* al acabar, silencio */
        memset(b + n, 0, t - (size_t)n); const int16_t *w = (const int16_t *)b; double e = 0;
        for (int i = 0; i < MIC_PERIODO; i++) { double g = w[i * m->canales + (m->canales > 1 ? canal : 0)] * (m->canales > 1 ? ganancia : 1); s[i] = (int16_t)(g > 32767 ? 32767 : g < -32768 ? -32768 : g);
            if (m->canal_eco >= 0) e += (double)w[i * m->canales + m->canal_eco] * w[i * m->canales + m->canal_eco]; }
        if (m->canal_eco >= 0) m->eco = sqrt(e / MIC_PERIODO);
        m->leidas += MIC_PERIODO; return 1;
    }
    struct snd_xferi x = { .buf = b + llevo * 12, .frames = (snd_pcm_uframes_t)(MIC_PERIODO - llevo) };
    if (ioctl(m->fd, SNDRV_PCM_IOCTL_READI_FRAMES, &x) < 0) {
        if (errno == EAGAIN) return 0;
        if (errno == EPIPE) { llevo = 0; fprintf(stderr, "voz: el micrófono se desbordó; sigue\n"); ioctl(m->fd, SNDRV_PCM_IOCTL_PREPARE); ioctl(m->fd, SNDRV_PCM_IOCTL_START); return 0; }
        return -1;
    }
    if (x.result > 0) llevo += (int)x.result; if (llevo < MIC_PERIODO) return 0; llevo = 0;
    for (int i = 0; i < MIC_PERIODO; i++) { const unsigned char *p = b + (i * 4 + canal) * 3; int32_t v = (int32_t)((uint32_t)p[0] << 8 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 24) >> 8; double g = v * ganancia / 256; s[i] = (int16_t)(g > 32767 ? 32767 : g < -32768 ? -32768 : g); }
    if (m->canal_eco >= 0) { double e = 0; for (int i = 0; i < MIC_PERIODO; i++) { const unsigned char *p = b + (i * 4 + m->canal_eco) * 3; double v = ((int32_t)((uint32_t)p[0] << 8 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 24) >> 8) / 256.; e += v * v; } m->eco = sqrt(e / MIC_PERIODO); }
    return 1;
}
void mic_cerrar(Mic *m) { llevo = 0; if (m->fd >= 0) { if (!m->archivo) ioctl(m->fd, SNDRV_PCM_IOCTL_DROP); close(m->fd); } m->fd = -1; }

int alt_abrir(Alt *a, const char *dev, const char *retener) {
    memset(a, 0, sizeof *a); a->retener = -1;
    if (!strncmp(dev, "archivo:", 8)) { a->fd = open(dev + 8, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600); a->archivo = 1; return a->fd < 0 ? -1 : 0; }
    if (retener && *retener && (a->retener = open(retener, O_RDWR | O_NONBLOCK | O_CLOEXEC)) < 0) { fprintf(stderr, "voz: no se pudo retener %s; no se toca el altavoz\n", retener); a->fd = -1; return -1; }
    a->fd = pcm(dev, SNDRV_PCM_FORMAT_S16_LE, 2, 16, ALT_TASA, ALT_PERIODO, ALT_PERIODOS, 0);
    if (a->fd < 0) { if (a->retener >= 0) close(a->retener); a->retener = -1; return -1; }
    return 0;
}
int alt_escribir(Alt *a, const int16_t *e) {
    if (a->archivo) { ssize_t n = write(a->fd, e, ALT_PERIODO * 4); a->escritas += ALT_PERIODO; return n == ALT_PERIODO * 4 ? 1 : -1; }
    /* el núcleo puede aceptar solo una parte: el resto se entrega en la próxima llamada, no se pierde */
    struct snd_xferi x = { .buf = (void *)(e + a->llevo * 2), .frames = (snd_pcm_uframes_t)(ALT_PERIODO - a->llevo) };
    for (int otra = 0; ioctl(a->fd, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x) < 0; otra++) {
        if (errno == EAGAIN) return 0; if (errno != EPIPE || otra) return -1; ioctl(a->fd, SNDRV_PCM_IOCTL_PREPARE); /* se vació: vuelve a llenar */
    }
    if (x.result > 0) a->llevo += (int)x.result; if (a->llevo < ALT_PERIODO) return 0; a->llevo = 0;
    a->escritas += ALT_PERIODO; return 1;
}
void alt_cerrar(Alt *a, int esperar) {
    if (a->fd >= 0) { if (!a->archivo) { if (esperar) { fcntl(a->fd, F_SETFL, fcntl(a->fd, F_GETFL) & ~O_NONBLOCK); ioctl(a->fd, SNDRV_PCM_IOCTL_DRAIN); } else ioctl(a->fd, SNDRV_PCM_IOCTL_DROP); } close(a->fd); }
    if (a->retener >= 0) close(a->retener); a->fd = a->retener = -1;
}
