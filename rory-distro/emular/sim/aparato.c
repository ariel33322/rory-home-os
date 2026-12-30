/* Aparato simulado, DENTRO de la máquina emulada: crea con uinput los mismos dispositivos de entrada que tiene el Echo (nombres,
 * códigos y rangos), hace de luz y de cierre de micrófonos con archivos, escucha el sonido por snd-aloop y obedece a las pruebas
 * por un canal virtio. Nada de esto va en la imagen de Rory Home OS. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <linux/uinput.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <sound/asound.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
static int tactil, teclas, boton, cierre, luz, corte, seg;
static void ms(int n) { usleep((useconds_t)n * 1000); }
static void ev(int fd, int t, int c, int v) { struct input_event e = { .type = (__u16)t, .code = (__u16)c, .value = v }; if (write(fd, &e, sizeof e) < 0) perror("uinput"); }
static void syn(int fd) { ev(fd, EV_SYN, SYN_REPORT, 0); }
static int nuevo(const char *n) { struct uinput_setup s = { .id = { BUS_HOST, 1, 1, 1 } }; snprintf(s.name, sizeof s.name, "%s", n); int fd = open("/dev/uinput", O_RDWR | O_CLOEXEC); if (fd < 0) { perror("uinput"); exit(1); } ioctl(fd, UI_DEV_SETUP, &s); return fd; }
static void eje(int fd, int c, int max) { struct uinput_abs_setup a = { .code = (__u16)c, .absinfo = { .maximum = max } }; ioctl(fd, UI_SET_EVBIT, EV_ABS); ioctl(fd, UI_SET_ABSBIT, c); ioctl(fd, UI_ABS_SETUP, &a); }
static void tecla(int fd, int c) { ioctl(fd, UI_SET_EVBIT, EV_KEY); ioctl(fd, UI_SET_KEYBIT, c); }
static void dedo(int slot, int baja, float x, float y, int primero) { /* marco 960x480 -> panel vertical 480x960 */
    ev(tactil, EV_ABS, ABS_MT_SLOT, slot); if (primero) ev(tactil, EV_ABS, ABS_MT_TRACKING_ID, ++seg & 0xffff);
    if (baja) { ev(tactil, EV_ABS, ABS_MT_POSITION_X, 479 - (int)y); ev(tactil, EV_ABS, ABS_MT_POSITION_Y, (int)x); } else ev(tactil, EV_ABS, ABS_MT_TRACKING_ID, -1);
    syn(tactil);
}
static void pon(const char *f, const char *t) { int fd = open(f, O_WRONLY | O_CREAT | O_TRUNC, 0644); if (fd >= 0) { if (write(fd, t, strlen(t)) < 0) perror(f); close(fd); } }
static void latch(int v) { corte = v; pon("/hw/silencio", v ? "1\n" : "0\n"); ev(cierre, EV_SW, SW_MUTE_DEVICE, v); syn(cierre); }

/* ---------- sonido: un control como el del amplificador, y un micrófono al otro lado del cable ---------- */
static void control(void) {
    int fd = open("/dev/snd/controlC0", O_RDWR); if (fd < 0) return; struct snd_ctl_elem_info i = { .type = SNDRV_CTL_ELEM_TYPE_BOOLEAN, .access = SNDRV_CTL_ELEM_ACCESS_READWRITE, .count = 1, .owner = 1 };
    i.id.iface = SNDRV_CTL_ELEM_IFACE_MIXER; strcpy((char *)i.id.name, "Speaker Safe Mode A"); if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_ADD, &i)) perror("control");
    struct snd_ctl_elem_value v = { .id = i.id }; v.value.integer.value[0] = 1; if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, &v)) perror("control 1"); close(fd);
}
static int leer_control(void) { int fd = open("/dev/snd/controlC0", O_RDWR); struct snd_ctl_elem_value v = { 0 }; v.id.iface = SNDRV_CTL_ELEM_IFACE_MIXER; strcpy((char *)v.id.name, "Speaker Safe Mode A"); int r = ioctl(fd, SNDRV_CTL_IOCTL_ELEM_READ, &v); close(fd); return r ? -1 : (int)v.value.integer.value[0]; }
static void mascara(struct snd_pcm_hw_params *p, int k, unsigned v) { struct snd_mask *m = &p->masks[k - SNDRV_PCM_HW_PARAM_FIRST_MASK]; memset(m->bits, 0, sizeof m->bits); m->bits[v >> 5] = 1u << (v & 31); }
static void intervalo(struct snd_pcm_hw_params *p, int k, unsigned v) { struct snd_interval *i = &p->intervals[k - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL]; i->min = i->max = v; i->integer = 1; }
static void graba(int dur, FILE *o) { /* valor eficaz, pico y frecuencia de cada 50 ms */
    int fd = open("/dev/snd/pcmC0D1c", O_RDWR); /* bloqueante: el modo se fija al abrir */ if (fd < 0) { fprintf(o, "error %s\n", strerror(errno)); return; }
    struct snd_pcm_hw_params p; memset(&p, 0xff, sizeof p); for (int i = 0; i < 12; i++) { p.intervals[i].min = 0; p.intervals[i].max = ~0u; p.intervals[i].openmin = p.intervals[i].openmax = p.intervals[i].integer = p.intervals[i].empty = 0; } p.rmask = ~0u; p.cmask = 0; p.info = ~0u; p.flags = 0;
    mascara(&p, SNDRV_PCM_HW_PARAM_ACCESS, SNDRV_PCM_ACCESS_RW_INTERLEAVED); mascara(&p, SNDRV_PCM_HW_PARAM_FORMAT, SNDRV_PCM_FORMAT_S16_LE); intervalo(&p, SNDRV_PCM_HW_PARAM_CHANNELS, 2); intervalo(&p, SNDRV_PCM_HW_PARAM_RATE, 48000); intervalo(&p, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, 768); intervalo(&p, SNDRV_PCM_HW_PARAM_PERIODS, 4); /* lo mismo que rory-hw: snd-aloop exige que coincidan */
    if (ioctl(fd, SNDRV_PCM_IOCTL_HW_PARAMS, &p) || ioctl(fd, SNDRV_PCM_IOCTL_PREPARE)) { fprintf(o, "error %s\n", strerror(errno)); close(fd); return; }
    static short b[4800];
    for (int t = 0; t < dur; t += 50) {
        struct snd_xferi x = { .buf = b, .frames = 2400 }; alarm(5); int e = ioctl(fd, SNDRV_PCM_IOCTL_READI_FRAMES, &x); alarm(0); if (e) { if (errno == EPIPE) { ioctl(fd, SNDRV_PCM_IOCTL_PREPARE); continue; } fprintf(o, "error %s\n", strerror(errno)); break; }
        double s = 0; int pico = 0, cruces = 0; for (int i = 0; i < 2400; i++) { int v = b[2 * i]; s += v * (double)v; if (abs(v) > pico) pico = abs(v); if (i && (b[2 * i - 2] < 0) != (v < 0)) cruces++; }
        fprintf(o, "%d %.0f %d %d\n", t, sqrt(s / 2400), pico, cruces * 10);
    }
    close(fd);
}

static void shell(const char *c, FILE *o) { /* en la raíz de Rory Home OS, como la vería quien tuviera la consola */
    fflush(o); pid_t p = fork(); if (!p) { setsid(); dup2(fileno(o), 1); dup2(fileno(o), 2); int n = open("/dev/null", O_RDONLY); dup2(n, 0); if (chroot("/proc/1/root") || chdir("/")) _exit(9); signal(SIGPIPE, SIG_DFL); alarm(120); setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin", 1); execl("/bin/sh", "sh", "-c", c, (char *)NULL); _exit(9); }
    int s; waitpid(p, &s, 0); fseek(o, 0, SEEK_END); fprintf(o, "\n%d", WIFEXITED(s) ? WEXITSTATUS(s) : 128 + WTERMSIG(s));
}
static void orden(char *l, FILE *o) {
    float x, y, x2, y2; int n, m;
    if (!strcmp(l, "ping")) fprintf(o, "pong");
    else if (!strncmp(l, "sh ", 3)) shell(l + 3, o);
    else if (sscanf(l, "toca %f %f %d", &x, &y, &n) == 3) { dedo(0, 1, x, y, 1); ms(n); dedo(0, 0, 0, 0, 0); }
    else if (sscanf(l, "arrastra %f %f %f %f %d %d", &x, &y, &x2, &y2, &n, &m) == 6) { dedo(0, 1, x, y, 1); int k = n / 12 + 1; for (int i = 1; i <= k; i++) { ms(12); float f = (float)i / (float)k; dedo(0, 1, x + (x2 - x) * f, y + (y2 - y) * f, 0); } ms(m); dedo(0, 0, 0, 0, 0); }
    else if (sscanf(l, "dosdedos %f %f %f %f", &x, &y, &x2, &y2) == 4) { dedo(0, 1, x, y, 1); ms(60); dedo(1, 1, x2, y2, 1); ms(60); dedo(0, 0, 0, 0, 0); ms(80); dedo(1, 0, 0, 0, 0); }
    else if (sscanf(l, "tecla %d %d", &n, &m) == 2) { ev(teclas, EV_KEY, n, 1); syn(teclas); ms(m); ev(teclas, EV_KEY, n, 0); syn(teclas); }
    else if (sscanf(l, "combo %d", &m) == 1) { ev(teclas, EV_KEY, KEY_VOLUMEUP, 1); syn(teclas); ms(60); ev(teclas, EV_KEY, KEY_VOLUMEDOWN, 1); syn(teclas); ms(m); ev(teclas, EV_KEY, KEY_VOLUMEUP, 0); ev(teclas, EV_KEY, KEY_VOLUMEDOWN, 0); syn(teclas); }
    else if (!strcmp(l, "silencio")) { ev(boton, EV_KEY, KEY_POWER, 1); syn(boton); ms(120); ev(boton, EV_KEY, KEY_POWER, 0); syn(boton); ms(900); latch(!corte); }
    else if (sscanf(l, "lux %d", &n) == 1) { ev(luz, EV_ABS, ABS_X, n); syn(luz); }
    else if (sscanf(l, "graba %d", &n) == 1) graba(n, o);
    else if (sscanf(l, "grabacon %d %n", &n, &m) == 1 && m) { /* graba en otro proceso mientras se hace la otra orden */
        FILE *t = tmpfile(); pid_t p = fork(); if (!p) { graba(n, t); fflush(t); _exit(0); }
        ms(300); FILE *nul = fopen("/dev/null", "w"); orden(l + m, nul); fclose(nul); waitpid(p, NULL, 0); rewind(t); char c[4096]; size_t k; while ((k = fread(c, 1, sizeof c, t)) > 0) fwrite(c, 1, k, o); fclose(t);
    }
    else if (!strcmp(l, "control")) fprintf(o, "%d", leer_control());
    else if (!strcmp(l, "suelta tactil")) { ioctl(tactil, UI_DEV_DESTROY); close(tactil); }
    else fprintf(o, "?");
}
static void relevo(const char *a, int puerto, int aqui) { /* puerta de la red de la prueba: 0.0.0.0:aqui -> a:puerto */
    int s = socket(AF_INET, SOCK_STREAM, 0), uno = 1; setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &uno, sizeof uno); struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons((unsigned short)aqui) };
    if (bind(s, (void *)&d, sizeof d) || listen(s, 32)) { perror("relevo"); exit(1); } signal(SIGCHLD, SIG_IGN); inet_aton(a, &d.sin_addr); d.sin_port = htons((unsigned short)puerto);
    for (;;) {
        int c = accept(s, NULL, NULL); if (c < 0) continue; if (fork()) { close(c); continue; }
        int r = socket(AF_INET, SOCK_STREAM, 0); if (connect(r, (void *)&d, sizeof d)) _exit(1);
        struct pollfd p[2] = { { c, POLLIN, 0 }, { r, POLLIN, 0 } }; static char b[65536]; int ab = 2;
        while (ab && poll(p, 2, 300000) > 0) for (int i = 0; i < 2; i++) if (p[i].revents) { ssize_t n = read(p[i].fd, b, sizeof b), w = 0; int o = i ? c : r; if (n <= 0) { shutdown(o, SHUT_WR); p[i].fd = -1; ab--; continue; } while (w < n) { ssize_t k = write(o, b + w, (size_t)(n - w)); if (k <= 0) _exit(0); w += k; } }
        _exit(0);
    }
}
static void dhcp(const char *ifn) { /* lo justo: una sola dirección, siempre la misma */
    int s = socket(AF_INET, SOCK_DGRAM, 0), uno = 1; setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &uno, sizeof uno); setsockopt(s, SOL_SOCKET, SO_BROADCAST, &uno, sizeof uno); setsockopt(s, SOL_SOCKET, SO_BINDTODEVICE, ifn, strlen(ifn) + 1);
    struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons(67) }; if (bind(s, (void *)&d, sizeof d)) { perror("dhcp"); exit(1); }
    static unsigned char b[1500]; const unsigned char yo[4] = { 192, 168, 77, 1 }, ip[4] = { 192, 168, 77, 20 };
    for (;;) {
        ssize_t n = recv(s, b, sizeof b, 0); if (n < 241 || b[0] != 1) continue; int tipo = 0; for (int i = 240; i + 1 < n && b[i] != 255; i += b[i] ? 2 + b[i + 1] : 1) if (b[i] == 53) tipo = b[i + 2];
        if (tipo != 1 && tipo != 3) continue;
        b[0] = 2; memcpy(b + 16, ip, 4); memcpy(b + 20, yo, 4); memset(b + 44, 0, 192); unsigned char *o = b + 240;
        const unsigned char op[] = { 53, 1, tipo == 1 ? 2 : 5, 54, 4, 192, 168, 77, 1, 51, 4, 0, 0, 2, 88, 1, 4, 255, 255, 255, 0, 3, 4, 192, 168, 77, 1, 6, 4, 192, 168, 77, 1, 255 }; memcpy(o, op, sizeof op);
        d.sin_addr.s_addr = INADDR_BROADCAST; d.sin_port = htons(68); if (sendto(s, b, 240 + sizeof op + 30, 0, (void *)&d, sizeof d) < 0) perror("dhcp");
    }
}
static void dns(const char *a) { /* un nombre cualquiera -> siempre la misma dirección */
    int s = socket(AF_INET, SOCK_DGRAM, 0); struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons(53) }; if (bind(s, (void *)&d, sizeof d)) { perror("dns"); exit(1); }
    static unsigned char b[600]; struct in_addr ip; inet_aton(a, &ip);
    for (;;) {
        socklen_t l = sizeof d; ssize_t n = recvfrom(s, b, 512, 0, (void *)&d, &l); if (n < 17) continue; int i = 12; while (i < n && b[i]) i += b[i] + 1; i += 5; if (i > n) continue;
        int esA = b[i - 3] == 1; b[2] = 0x81; b[3] = 0x80; memset(b + 6, 0, 6); if (esA) { const unsigned char r[] = { 0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4 }; b[7] = 1; memcpy(b + i, r, 12); memcpy(b + i + 12, &ip, 4); i += 16; }
        sendto(s, b, (size_t)i, 0, (void *)&d, l);
    }
}
int main(int argc, char **argv) {
    if (argc > 4 && !strcmp(argv[1], "como")) { /* como UID GRUPO ORDEN...: sin capacidades, igual que los servicios de Rory */
        int u = atoi(argv[2]); gid_t g = (gid_t)atoi(argv[3]); if (setgroups(1, &g) || setresgid((gid_t)u, (gid_t)u, (gid_t)u) || setresuid((uid_t)u, (uid_t)u, (uid_t)u)) { perror("como"); return 99; }
        fprintf(stderr, "como=%d\n", (int)getuid()); execvp(argv[4], argv + 4); perror(argv[4]); return 98;
    }
    if (argc == 3 && !strcmp(argv[1], "dns")) dns(argv[2]);
    if ((argc == 4 || argc == 5) && !strcmp(argv[1], "relevo")) relevo(argv[2], atoi(argv[3]), atoi(argv[argc - 1]));
    if (argc == 3 && !strcmp(argv[1], "dhcp")) dhcp(argv[2]);
    signal(SIGPIPE, SIG_IGN); pon("/hw/silencio", "0\n");
    tactil = nuevo("goodix-ts"); eje(tactil, ABS_MT_SLOT, 9); eje(tactil, ABS_MT_TRACKING_ID, 65535); eje(tactil, ABS_MT_POSITION_X, 479); eje(tactil, ABS_MT_POSITION_Y, 959); ioctl(tactil, UI_SET_PROPBIT, INPUT_PROP_DIRECT); ioctl(tactil, UI_DEV_CREATE);
    teclas = nuevo("gpio-keys"); tecla(teclas, KEY_VOLUMEUP); tecla(teclas, KEY_VOLUMEDOWN); ioctl(teclas, UI_DEV_CREATE);
    boton = nuevo("gpio-privacy-button"); tecla(boton, KEY_POWER); ioctl(boton, UI_DEV_CREATE);
    cierre = nuevo("gpio-privacy-state"); ioctl(cierre, UI_SET_EVBIT, EV_SW); ioctl(cierre, UI_SET_SWBIT, SW_MUTE_DEVICE); ioctl(cierre, UI_DEV_CREATE);
    luz = nuevo("m_alsps_input"); eje(luz, ABS_X, 65535); ioctl(luz, UI_DEV_CREATE);
    control(); pon("/hw/listo", "1\n");
    int c = open(argv[1], O_RDWR); if (c < 0) { perror(argv[1]); return 1; }
    static char b[65536]; size_t n = 0;
    for (;;) {
        struct pollfd p = { c, POLLIN, 0 }; poll(&p, 1, -1); ssize_t r = read(c, b + n, sizeof b - 1 - n); if (r <= 0) { ms(200); continue; } n += (size_t)r; b[n] = 0; char *f;
        while ((f = strchr(b, '\n'))) { *f = 0; int id, k = 0; FILE *o = tmpfile(); if (o && sscanf(b, "#%d %n", &id, &k) == 1) { orden(b + k, o); long t = (fflush(o), fseek(o, 0, SEEK_END), ftell(o)); rewind(o); char h[64]; int q = snprintf(h, sizeof h, "\x01%d %ld\n", id, t); if (write(c, h, (size_t)q) < 0) {} size_t g; static char u[8192]; while ((g = fread(u, 1, sizeof u, o)) > 0) for (size_t w = 0; w < g;) { ssize_t z = write(c, u + w, g - w); if (z <= 0) break; w += (size_t)z; } } if (o) fclose(o); size_t l = (size_t)(f - b) + 1; memmove(b, b + l, n - l + 1); n -= l; }
        if (n >= sizeof b - 1) n = 0;
    }
}
