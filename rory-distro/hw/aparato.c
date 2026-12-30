#define _GNU_SOURCE
#include "aparato.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/watchdog.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

/* ---------- equipo.conf ---------- */
static struct { char k[32], v[160]; } E[48]; static int ne;
int eq_leer(const char *ruta) {
    char l[256]; FILE *f = fopen(ruta, "re"); if (!f) return -1;
    while (ne < 48 && fgets(l, sizeof l, f)) {
        l[strcspn(l, "\r\n")] = 0; char *i = strchr(l, '='); if (*l == '#' || !i) continue;
        *i++ = 0; size_t n = strlen(i); if (n > 1 && *i == '"' && i[n - 1] == '"') { i[n - 1] = 0; i++; }
        snprintf(E[ne].k, sizeof E[ne].k, "%s", l); snprintf(E[ne].v, sizeof E[ne].v, "%s", i); ne++;
    }
    fclose(f); return 0;
}
const char *eq(const char *k, const char *d) { for (int i = 0; i < ne; i++) if (!strcmp(E[i].k, k)) return E[i].v; return d; }
int eq_n(const char *k, int d) { const char *v = eq(k, ""); return *v ? atoi(v) : d; }

static int leer_num(const char *ruta, int *n) {
    char b[32]; int fd = open(ruta, O_RDONLY | O_CLOEXEC); if (fd < 0) return -1;
    ssize_t r = read(fd, b, sizeof b - 1); close(fd); if (r <= 0) return -1;
    b[r] = 0; *n = atoi(b); return 0;
}
static int escribir(const char *ruta, const char *v) {
    int fd = open(ruta, O_WRONLY | O_TRUNC | O_CLOEXEC); if (fd < 0) return -1;
    ssize_t r = write(fd, v, strlen(v)); close(fd); return r < 0 ? -1 : 0;
}

/* ---------- entrada ---------- */
int entrada_abrir(const char *nombre, int exclusiva) {
    /* El nombre se lee en sysfs: abrir y cerrar cada dispositivo para preguntárselo cuesta una espera del núcleo por cada uno */
    DIR *d; struct dirent *e; int hallada = -1; if (!*nombre || !(d = opendir("/sys/class/input"))) return -1;
    while (hallada < 0 && (e = readdir(d))) {
        if (strncmp(e->d_name, "event", 5)) continue;
        char p[300], n[80] = ""; snprintf(p, sizeof p, "/sys/class/input/%s/device/name", e->d_name);
        int fd = open(p, O_RDONLY | O_CLOEXEC); if (fd < 0) continue;
        ssize_t r = read(fd, n, sizeof n - 1); close(fd); if (r <= 0) continue;
        n[r] = 0; n[strcspn(n, "\n")] = 0; if (strcmp(n, nombre)) continue;
        snprintf(p, sizeof p, "/dev/input/%s", e->d_name);
        if ((fd = open(p, O_RDONLY | O_NONBLOCK | O_CLOEXEC)) < 0) continue;
        char m[80] = ""; if (ioctl(fd, EVIOCGNAME(sizeof m - 1), m) < 0 || strcmp(m, nombre)) { close(fd); continue; } /* el nodo es el que dice sysfs */
        if (exclusiva && ioctl(fd, EVIOCGRAB, 1)) fprintf(stderr, "entrada: %s: otro programa la tiene: %s\n", nombre, strerror(errno));
        hallada = fd;
    }
    closedir(d); return hallada;
}

/* ---------- brillo ---------- */
static struct { char ruta[200]; int max, crudo, pide, aut; double lux, prox; } B = { .max = -1, .crudo = -1, .pide = 60, .aut = 1, .lux = -1 };
int brillo_listo(void) {
    if (B.max > 0) return 1;
    char m[220]; const char *d = eq("LUZ_PANTALLA", ""); if (!*d) return 0;
    snprintf(m, sizeof m, "%s/max_brightness", d); if (leer_num(m, &B.max) || B.max < 2) { B.max = -1; return 0; }
    snprintf(B.ruta, sizeof B.ruta, "%s/brightness", d); if (leer_num(B.ruta, &B.crudo)) B.crudo = B.max / 4;
    return 1;
}
void brillo_poner(int p) { B.pide = p < 5 ? 5 : p > 100 ? 100 : p; B.prox = 0; }
void brillo_auto(int si) { B.aut = si; B.prox = 0; }
void brillo_lux(double l) { B.lux = l; }
static int destino(void) {
    double v = B.pide / 100.; v *= v;                                   /* el ojo no es lineal */
    if (B.aut && B.lux >= 0) v *= fmin(1, .25 + .75 * log10(1 + B.lux) / log10(201)); /* a oscuras, un cuarto; a partir de 200 lux, entero */
    int c = (int)lround(v * B.max); int min = eq_n("LUZ_MINIMA", 4); return c < min ? min : c > B.max ? B.max : c; /* nunca se apaga */
}
int brillo_paso(double t) {
    if (!brillo_listo()) return -1;
    int d = destino(); if (d == B.crudo) return -1;
    if (t < B.prox) return (int)(B.prox - t) + 1;
    int falta = d - B.crudo, paso = falta / 8; if (!paso) paso = falta > 0 ? 1 : -1;
    char b[16]; snprintf(b, sizeof b, "%d", B.crudo += paso); if (escribir(B.ruta, b)) { fprintf(stderr, "brillo: %s\n", strerror(errno)); B.max = -1; return -1; }
    B.prox = t + 25; return 25;
}

/* ---------- silencio ---------- */
/* Solo se lee. El cierre físico lo mueve el botón y no hay aquí ninguna función que escriba en él. */
int silencio_leer(void) { int n; const char *p = eq("SILENCIO", ""); return *p && !leer_num(p, &n) ? n == 1 : -1; }

/* ---------- luz de la habitación ---------- */
void luz_encender(void) { const char *d = eq("LUZ_AMBIENTE", ""); char p[220]; if (!*d) return; snprintf(p, sizeof p, "%s/alsdelay", d); escribir(p, "500000000"); snprintf(p, sizeof p, "%s/alsactive", d); escribir(p, "1"); }

/* ---------- guardián ---------- */
static int wd = -1;
int guardian_abierto(void) { return wd >= 0; }
void guardian_soltar(void) { if (wd >= 0) { if (write(wd, "V", 1) < 0) {} close(wd); wd = -1; } } /* si el núcleo no permite soltarlo (nowayout), sigue armado */
int guardian_abrir(void) {
    int t = eq_n("GUARDIAN_SEGUNDOS", 31); if (wd >= 0) return 0;
    if ((wd = open(eq("GUARDIAN", "/dev/watchdog"), O_WRONLY | O_CLOEXEC)) < 0) { fprintf(stderr, "guardián: no hay: %s\n", strerror(errno)); return -1; }
    if (ioctl(wd, WDIOC_SETTIMEOUT, &t)) fprintf(stderr, "guardián: plazo: %s\n", strerror(errno));
    fprintf(stderr, "guardián: en marcha, %d s\n", t); guardian_tocar(); return 0;
}
void guardian_tocar(void) { if (wd >= 0 && ioctl(wd, WDIOC_KEEPALIVE, 0)) { if (write(wd, "\n", 1) < 0) fprintf(stderr, "guardián: %s\n", strerror(errno)); } }
