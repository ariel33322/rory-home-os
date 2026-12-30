/* rory-btbridge: puente H4 entre el controlador Bluetooth del Echo (/dev/stpbt, módulo mt76x8_bt.ko) y el HCI virtual
 * del núcleo (/dev/vhci, CONFIG_BT_HCIVHCI). Así BlueZ ve hci0 sin cambiar el núcleo.
 *
 * Basado en el comportamiento comprobado de MT7668 en Echo Show 5 (cronos):
 *  - Fija la dirección de fábrica de /proc/idme/bt_mac_addr con el comando MediaTek 0xFC1A.
 *  - Enmarca paquetes H4 completos hacia /dev/vhci.
 *  - Rellena los octetos LE 25-28 de Read Local Supported Commands cuando el firmware los deja en 0.
 *  - Convierte claves de enlace P-256 (0x08/0x07) a P-192 (0x05/0x04) para que el núcleo 4.9 no cierre
 *    teléfonos por cifrado E0 («Missing AES-CCM usage»). */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <time.h>
#include <unistd.h>

enum { H4_CMD = 0x01, H4_ACL = 0x02, H4_SCO = 0x03, H4_EVT = 0x04, H4_ISO = 0x05, HCI_VENDOR = 0xff };

static volatile sig_atomic_t parar;
static void sig_para(int s) { (void)s; parar = 1; }
static const char *eq_env(const char *k, const char *d) { const char *v = getenv(k); return v ? v : d; }
static void di(const char *f, ...) {
    va_list a; va_start(a, f); fprintf(stderr, "btbridge: "); vfprintf(stderr, f, a); fputc('\n', stderr); va_end(a);
}
static double ahora_s(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

static void espera_stp(int fd, int ms) {
    fd_set rfds; FD_ZERO(&rfds); FD_SET(fd, &rfds);
    struct timeval tv = { ms / 1000, (ms % 1000) * 1000 };
    select(fd + 1, &rfds, NULL, NULL, &tv);
}

static int escribe_todo(int fd, const unsigned char *b, size_t n) {
    int llenos = 0;
    while (n > 0 && !parar) {
        ssize_t w = write(fd, b, n);
        if (w < 0) {
            if (errno == EINTR) continue;
            if (errno == ENOSPC && llenos < 100) { llenos++; usleep(10000); continue; }
            return -1;
        }
        b += (size_t)w; n -= (size_t)w;
    }
    return parar ? -1 : 0;
}

static int largo_h4(const unsigned char *b, size_t n) {
    if (!n) return 0;
    switch (b[0]) {
    case H4_EVT: return n < 3 ? 0 : 3 + (int)b[2];
    case H4_ACL: return n < 5 ? 0 : 5 + ((int)b[3] | ((int)b[4] << 8));
    case H4_SCO: return n < 4 ? 0 : 4 + (int)b[3];
    case H4_ISO: return n < 5 ? 0 : 5 + ((int)b[3] | (((int)b[4] & 0x3f) << 8));
    default: return -1;
    }
}

static void arregla_comandos_le(unsigned char *p, size_t n) {
    if (n < 71 || p[0] != H4_EVT || p[1] != 0x0e || p[4] != 0x02 || p[5] != 0x10 || p[6] != 0) return;
    unsigned char *le = p + 7 + 25;
    if (le[0] | le[1] | le[2] | le[3]) return;
    le[0] = 0xf7; le[1] = 0xff; le[2] = 0xff; le[3] = 0x7f;
}

static int clave_p192(unsigned char *p, size_t n) {
    if (n != 26 || p[0] != H4_EVT || p[1] != 0x18 || p[2] != 0x17) return 0;
    if (p[25] == 0x08) { p[25] = 0x05; return 1; }
    if (p[25] == 0x07) { p[25] = 0x04; return 1; }
    return 0;
}

static int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void pon_bdaddr(int stp, const char *hex) {
    if (!hex || strlen(hex) != 12) return;
    unsigned char cmd[10] = { H4_CMD, 0x1a, 0xfc, 0x06 };
    for (int i = 0; i < 6; i++) {
        int hi = hex_val(hex[2 * (5 - i)]), lo = hex_val(hex[2 * (5 - i) + 1]);
        if (hi < 0 || lo < 0) { di("dirección BT no válida"); return; }
        cmd[4 + i] = (unsigned char)((hi << 4) | lo);
    }
    if (escribe_todo(stp, cmd, sizeof cmd) < 0) { di("no se pudo escribir 0xFC1A: %s", strerror(errno)); return; }
    unsigned char b[256]; double fin = ahora_s() + 2.0;
    while (!parar && ahora_s() < fin) {
        ssize_t r = read(stp, b, sizeof b);
        if (r < 0) {
            if (errno == EINTR) continue;
            if (errno == EAGAIN) { espera_stp(stp, 50); continue; }
            di("esperando 0xFC1A: %s", strerror(errno)); return;
        }
        if (r == 0) { espera_stp(stp, 50); continue; }
        if (r >= 7 && b[0] == H4_EVT && b[1] == 0x0e && b[4] == 0x1a && b[5] == 0xfc) {
            if (b[6] == 0) di("dirección BT fijada en %s", hex);
            else di("el controlador rechazó 0xFC1A (0x%02x)", b[6]);
            return;
        }
    }
    di("sin respuesta a 0xFC1A; se conserva la dirección del firmware");
}

static void lee_idme(char out[16]) {
    out[0] = 0;
    const char *env = getenv("BT_BDADDR");
    if (env) { snprintf(out, 16, "%.12s", env); return; }
    FILE *f = fopen("/proc/idme/bt_mac_addr", "re");
    if (!f) return;
    char b[32] = ""; size_t n = fread(b, 1, sizeof b - 1, f); fclose(f);
    size_t k = 0;
    for (size_t i = 0; i < n && k < 12; i++) if (hex_val(b[i]) >= 0) out[k++] = b[i];
    out[k] = 0;
}

typedef struct { int stp, vhci; } Par;

static void *vhci_a_stp(void *arg) {
    Par *p = arg;
    unsigned char *b = malloc(65536);
    if (!b) { parar = 1; return NULL; }
    while (!parar) {
        struct pollfd pf = { p->vhci, POLLIN, 0 };
        int pr = poll(&pf, 1, 200);
        if (pr < 0) { if (errno == EINTR) continue; parar = 1; break; }
        if (pr == 0) continue;
        ssize_t n = read(p->vhci, b, 65536);
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN) continue;
            if (!parar) di("vhci read: %s", strerror(errno));
            parar = 1; break;
        }
        if (n == 0) { parar = 1; break; }
        if (b[0] == HCI_VENDOR) continue;
        if (escribe_todo(p->stp, b, (size_t)n) < 0) {
            if (!parar) di("stp write (%zd): %s", n, strerror(errno));
            parar = 1; break;
        }
    }
    free(b);
    return NULL;
}

int main(void) {
    setvbuf(stderr, NULL, _IOLBF, 0);
    signal(SIGPIPE, SIG_IGN);
    struct sigaction sa = { .sa_handler = sig_para };
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);

    const char *stp_path = eq_env("BT_STP", "/dev/stpbt");
    const char *vhci_path = eq_env("BT_VHCI", "/dev/vhci");
    int stp = open(stp_path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (stp < 0) { di("open %s: %s", stp_path, strerror(errno)); return 1; }

    char addr[16]; lee_idme(addr);
    if (strlen(addr) == 12) pon_bdaddr(stp, addr);

    int vhci = open(vhci_path, O_RDWR | O_CLOEXEC);
    if (vhci < 0) { di("open %s: %s", vhci_path, strerror(errno)); close(stp); return 1; }

    unsigned char crea[2] = { HCI_VENDOR, 0x00 };
    if (write(vhci, crea, sizeof crea) != (ssize_t)sizeof crea) {
        di("vhci create: %s", strerror(errno)); close(vhci); close(stp); return 1;
    }
    di("dispositivo hci registrado");

    Par par = { stp, vhci };
    pthread_t h;
    if (pthread_create(&h, NULL, vhci_a_stp, &par)) {
        di("pthread: %s", strerror(errno)); close(vhci); close(stp); return 1;
    }

    unsigned char *acum = malloc(131072), *tmp = malloc(16384);
    size_t len = 0; int fallos = 0, saltados = 0;
    if (!acum || !tmp) { parar = 1; }

    while (!parar) {
        ssize_t n = read(stp, tmp, 16384);
        if (n < 0) {
            if (errno == EINTR) continue;
            if (errno == EAGAIN) { espera_stp(stp, 50); continue; }
            if (++fallos == 1) di("stp read: %s (reintentando)", strerror(errno));
            if (fallos >= 6) { di("stp read falló %d veces: saliendo", fallos); parar = 1; break; }
            usleep((useconds_t)(100000 * fallos)); continue;
        }
        fallos = 0;
        if (n == 0) { espera_stp(stp, 50); continue; }
        if (len + (size_t)n > 131072) { len = 0; }
        memcpy(acum + len, tmp, (size_t)n); len += (size_t)n;

        size_t pos = 0;
        while (pos < len && !parar) {
            int plen = largo_h4(acum + pos, len - pos);
            if (plen < 0) { pos++; saltados++; continue; }
            if (plen == 0 || (size_t)plen > len - pos) break;
            unsigned char *pkt = acum + pos;
            arregla_comandos_le(pkt, (size_t)plen);
            if (clave_p192(pkt, (size_t)plen)) di("clave de enlace convertida a P-192");
            if (write(vhci, pkt, (size_t)plen) != plen) {
                if (!parar) di("vhci write (%d): %s", plen, strerror(errno));
                parar = 1; break;
            }
            pos += (size_t)plen;
        }
        if (pos > 0) {
            memmove(acum, acum + pos, len - pos);
            len -= pos;
        }
        if (saltados > 0) { di("se descartaron %d bytes fuera de marco H4", saltados); saltados = 0; }
    }

    parar = 1;
    pthread_join(h, NULL);
    close(vhci); close(stp);
    free(acum); free(tmp);
    return 0;
}
