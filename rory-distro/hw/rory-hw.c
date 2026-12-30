/* rory-hw: el único proceso con privilegios de Rory Home OS que se mantiene en marcha para la pantalla.
 *
 * Abre los dispositivos, entrega la pantalla y el táctil ya abiertos a rory-shell (sin privilegios), atiende botones, luz,
 * volumen y sonido, vigila que la interfaz responda y alimenta el guardián del aparato solo mientras él mismo funciona.
 * Se habla con la interfaz por un socket privado con las órdenes de orden(): ninguna ejecuta programas ni abre rutas. */
#define _GNU_SOURCE
#include "aparato.h"
#include "servicios/zona.h"
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { RORY, RESCATE };
static struct { pid_t pid; int so, que; double nace, late; int sano; } H = { .so = -1 };
static struct { int volumen, brillo, autom, zona_fija; double guardar; } A = { 40, 60, 1, 0, 0 };
static char zona[ZONA_MAX] = "UTC", zona_lugar[ZONA_MAX]; /* la que está en uso y la de la ubicación del clima, que se sigue si la persona no fijó otra */
enum { ARMIDEL = 2 }; /* «despertar 2» a la interfaz: la única palabra de activación; 0, sin voz */
static int tactil = -1, teclas = -1, boton = -1, cierre = -1, luz = -1, mudo = -2, subir, bajar, quiere = RORY, relevo, fallos, confirmada, acabar;
static pid_t hijo_sonido, hijo_orden; static char orden_de[16];
static double ahora, combo, mira_silencio, otra_vez, primer_fallo, ultimo_sano, estable, busca;

/* Servicios sin pantalla. Viven aparte de la interfaz: si esta se cierra, las alarmas siguen. */
typedef struct { const char *n, *prog, *pr, *uid; int u, red, mem, hilos, fds; pid_t pid; int so, fallos; double nace, otra; } Serv;
static Serv Y[] = { { "reloj", "RELOJ", "/usr/bin/rory-reloj", "UID_RELOJ", 201, 0, 32, 4, 24, 0, -1, 0, 0, 0 }, { "clima", "CLIMA", "/usr/bin/rory-clima", "UID_CLIMA", 202, 1, 48, 4, 24, 0, -1, 0, 0, 0 },
                    { "voz", "VOZ", "/usr/bin/rory-voz", "UID_VOZ", 203, 1, 64, 4, 24, 0, -1, 0, 0, 0 },
                    { "tuya", "TUYA", "/usr/bin/rory-tuya", "UID_TUYA", 204, 1, 48, 24, 96, 0, -1, 0, 0, 0 }, /* un hilo por aparato */
                    { "panel", "PANEL", "/usr/bin/rory-panel", "UID_PANEL", 205, 0, 32, 4, 24, 0, -1, 0, 0, 0 }, /* cuentas y ajustes de la página web */
                    { "musica", "MUSICA", "/usr/bin/rory-musica", "UID_MUSICA", 206, 1, 768, 48, 96, 0, -1, 0, 0, 0 }, /* Spotify Connect; el límite es de direcciones, que Go reserva sin usarlas (su memoria la limita GOMEMLIMIT) */
                    { "nav", "NAV", "/usr/bin/rory-nav", "UID_NAV", 207, 1, 0, 400, 1024, 0, -1, 0, 0, 0 } }; /* YouTube: solo mientras se usa. Sin límite de direcciones, que WebKit reserva a lo grande; si falta memoria, es el primero que cierra el núcleo */
enum { S_RELOJ, S_CLIMA, S_VOZ, S_TUYA, S_PANEL, S_MUSICA, S_NAV, NSERV };
static int nav_ve, nav_listo, nav_oye = -1; static double nav_fin, nav_mata; /* YouTube: si está delante, si ya pintó algo, el socket por el que da el sonido a rory-musica y cuándo se cierra tras dejarlo */
static int voz_ret = -1, voz_alt, voz_habla, voz_fase, voz_clave; static char voz_ajustes[700], voz_problema[140]; static double voz_calla; /* rory-voz: nodo retenido mientras tiene el altavoz, si lo tiene, si conversa, su fase, si tiene clave de Gemini y los ajustes que pidió el panel, para cuando se reinicia */
static int mus_ret = -1, mus_alt, mus_chime; static double mus_calla; /* rory-musica: nodo retenido, si tiene el altavoz y si queda por sonar el aviso de que Rory escucha */
static char bt_estado[2500] = "bt_estado {\"listo\":false}";
static char tiempo_voz[6100];
static char aparatos[6100]; /* última lista de aparatos de la casa que dio la interfaz, para cuando rory-voz se reinicia */
static struct { pid_t pid; int fd; size_t n; double fin; char cola[1024], b[6100]; } F = { .fd = -1 }; /* rory-wifi: uno cada vez y, como mucho, una petición en espera */
static pid_t hijo_timbre; static int timbre_si, timbre_vol; static char timbre_de[16]; static double timbre_otra;

static double reloj(void) { struct timespec t; clock_gettime(CLOCK_BOOTTIME, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
static void di(const char *f, ...) { va_list a; va_start(a, f); fprintf(stderr, "[%.1f] hw: ", reloj() / 1000); vfprintf(stderr, f, a); fputc('\n', stderr); va_end(a); }
static const char *en_datos(const char *n) { static char b[2][240]; static int k; k ^= 1; snprintf(b[k], sizeof b[k], "%s/%s", eq("DATOS", "/data/rory"), n); return b[k]; }

/* ---------- ajustes y registro ---------- */
static void ajustes_leer(void) {
    char l[64]; int n; FILE *f = fopen(en_datos("sistema/ajustes"), "re"); if (!f) return;
    while (fgets(l, sizeof l, f)) { if (sscanf(l, "volumen=%d", &n) == 1 && n >= 0 && n <= 100) A.volumen = n; else if (sscanf(l, "brillo=%d", &n) == 1 && n >= 5 && n <= 100) A.brillo = n; else if (sscanf(l, "auto=%d", &n) == 1) A.autom = !!n; else if (sscanf(l, "zonafija=%d", &n) == 1) A.zona_fija = !!n; }
    fclose(f);
}
static void ajustes_guardar(void) {
    char t[256], b[96]; snprintf(t, sizeof t, "%s.tmp", en_datos("sistema/ajustes")); A.guardar = 0;
    int n = snprintf(b, sizeof b, "volumen=%d\nbrillo=%d\nauto=%d\nzonafija=%d\n", A.volumen, A.brillo, A.autom, A.zona_fija), fd = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    int ok = fd >= 0 && write(fd, b, (size_t)n) == n && !fsync(fd); if (fd >= 0) close(fd);
    if (!ok || rename(t, en_datos("sistema/ajustes"))) { di("no se pudieron guardar los ajustes: %s", strerror(errno)); unlink(t); }
}
static void registro_copia(const char *a, int vaciar) { /* registro en RAM; a la memoria interna solo cuando algo va mal, se llena o se apaga */
    struct stat s; if (fstat(2, &s) || !S_ISREG(s.st_mode)) return;
    char p[32] = "/proc/self/fd/2", b[4096]; int r = open(p, O_RDONLY | O_CLOEXEC), w = open(en_datos(a), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600); ssize_t n;
    while (r >= 0 && w >= 0 && (n = read(r, b, sizeof b)) > 0) if (write(w, b, (size_t)n) != n) break;
    if (r >= 0) close(r); if (w >= 0) close(w);
    if (vaciar && ftruncate(2, 0)) {}
}

/* ---------- la interfaz ---------- */
static void dile(const char *f, ...) {
    char b[256]; va_list a; if (H.so < 0) return;
    va_start(a, f); int n = vsnprintf(b, sizeof b, f, a); va_end(a); if (n >= (int)sizeof b) n = sizeof b - 1;
    if (send(H.so, b, (size_t)n, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) {}
}
static void dile_json(const char *b, size_t n) { if (H.so >= 0 && H.que == RORY && send(H.so, b, n, MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {} }
static void al_serv(int k, const char *b) { if (k == S_MUSICA && (!strncmp(b, "voz ", 4) || !strncmp(b, "alarma ", 7))) al_serv(S_NAV, b); /* YouTube también se calla */ if (Y[k].so >= 0 && send(Y[k].so, b, strlen(b), MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {} }
/* entrega un descriptor ya abierto con un mensaje (SCM_RIGHTS) */
static void al_serv_fd(int k, const char *b, int fd) {
    char c[CMSG_SPACE(sizeof(int))]; memset(c, 0, sizeof c); struct iovec v = { (void *)b, strlen(b) }; struct msghdr h = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = c, .msg_controllen = sizeof c };
    struct cmsghdr *x = CMSG_FIRSTHDR(&h); x->cmsg_level = SOL_SOCKET; x->cmsg_type = SCM_RIGHTS; x->cmsg_len = CMSG_LEN(sizeof(int)); memcpy(CMSG_DATA(x), &fd, sizeof(int));
    if (Y[k].so >= 0 && sendmsg(Y[k].so, &h, MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {}
}
static void mus_suelta(void) { if (mus_ret >= 0) close(mus_ret); mus_ret = -1; if (mus_alt) al_serv(S_VOZ, "musica 0"); mus_alt = 0; mus_calla = 0; }
static void voz_suelta(void) { if (voz_ret >= 0) close(voz_ret); voz_ret = -1; voz_alt = 0; }
static void zona_dice(void);
static void dile_todo(void) { zona_dice(); dile("volumen %d", A.volumen); dile("brillo %d", A.brillo); dile("despertar %d", Y[S_VOZ].so >= 0 ? ARMIDEL : 0); dile("fase %d", Y[S_VOZ].so >= 0 ? voz_fase : 0); if (mudo >= 0) dile("silencio %d", mudo); }
/* ---------- zona horaria ---------- */
static const char *zonas(void) { return eq("ZONAS", "/usr/share/zoneinfo"); }
static void zona_leer(void) { char l[ZONA_MAX + 2] = ""; FILE *f = fopen(en_datos("sistema/zona"), "re"); if (!f) return; if (fgets(l, sizeof l, f)) { l[strcspn(l, "\n")] = 0; if (zona_vale(zonas(), l)) snprintf(zona, sizeof zona, "%s", l); } fclose(f); }
static void zona_dice(void) { char b[120]; int n = snprintf(b, sizeof b, "{\"zona\":{\"n\":\"%s\",\"auto\":%s}}", zona, A.zona_fija ? "false" : "true"); dile_json(b, (size_t)n); }
static void zona_pon(const char *z) { /* se guarda, vale para lo que se abra después (/etc/localtime) y se avisa a quien ya está en marcha */
    char t[256], e[256], b[80]; if (!strcmp(z, zona) || !zona_vale(zonas(), z)) return;
    snprintf(zona, sizeof zona, "%s", z); snprintf(t, sizeof t, "%s.tmp", en_datos("sistema/zona")); int n = snprintf(b, sizeof b, "%s\n", zona), fd = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600), ok = fd >= 0 && write(fd, b, (size_t)n) == n && !fsync(fd); if (fd >= 0) close(fd);
    if (!ok || rename(t, en_datos("sistema/zona"))) { di("no se pudo guardar la zona horaria: %s", strerror(errno)); unlink(t); }
    const char *en = eq("ZONA_ENLACE", "/run/rory/localtime"); snprintf(t, sizeof t, "%s.tmp", en); snprintf(e, sizeof e, "%s/%s", zonas(), zona); unlink(t); if (symlink(e, t) || rename(t, en)) di("zona horaria: %s", strerror(errno));
    snprintf(b, sizeof b, "zona %s", zona); al_serv(S_RELOJ, b); di("zona horaria: %s", zona);
}
static void zona_elige(const char *z) { /* «auto» o un nombre */
    int fija = strcmp(z, "auto") != 0; if (fija && !zona_vale(zonas(), z)) { di("zona horaria no válida"); return; }
    if (fija != A.zona_fija) { A.zona_fija = fija; ajustes_guardar(); }
    zona_pon(fija ? z : zona_lugar); zona_dice();
}
static void lanza_serv(Serv *y) {
    int s[2]; if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, s)) { y->otra = ahora + 5000; return; }
    const char *prog = eq(y->prog, y->pr); pid_t p = fork();
    if (!p) {
        sigset_t v; sigemptyset(&v); sigprocmask(SIG_SETMASK, &v, NULL); signal(SIGPIPE, SIG_DFL); setsid(); prctl(PR_SET_PDEATHSIG, SIGKILL);
        int a = fcntl(s[1], F_DUPFD_CLOEXEC, 100), nul = open("/dev/null", O_RDWR); if (a < 0 || nul < 0 || dup2(nul, 0) < 0 || dup2(nul, 1) < 0 || dup2(a, 3) < 0) _exit(126);
        for (int i = 4; i < 256; i++) close(i);
        if (y == &Y[S_NAV]) { int o = open("/proc/self/oom_score_adj", O_WRONLY | O_CLOEXEC); if (o >= 0) { if (write(o, "900", 3) < 0) {} close(o); } }
        struct rlimit mem = { (rlim_t)y->mem << 20, (rlim_t)y->mem << 20 }, nuc = { 0, 0 }, proc = { (rlim_t)y->hilos, (rlim_t)y->hilos }, fds = { (rlim_t)y->fds, (rlim_t)y->fds }; setrlimit(RLIMIT_CORE, &nuc); setrlimit(RLIMIT_NOFILE, &fds); if (y->mem && eq_n("SHELL_MEMORIA_MB", 160)) setrlimit(RLIMIT_AS, &mem);
        int u = eq_n(y->uid, y->u); gid_t g[1] = { (gid_t)eq_n("GID_RED", 3003) };
        if (!geteuid()) { setrlimit(RLIMIT_NPROC, &proc); if (setgroups((size_t)(y->red ? 1 : 0), g) || setresgid((gid_t)u, (gid_t)u, (gid_t)u) || setresuid((uid_t)u, (uid_t)u, (uid_t)u) || !setuid(0)) _exit(125); }
        prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0); umask(077);
        char e[6][280]; snprintf(e[5], 280, "RORY_SONIDO=%s", eq("NAV_SONIDO", "/run/rory/nav-sonido")); snprintf(e[0], 280, "RORY_CASA=%s", en_datos(y->n)); snprintf(e[1], 280, "CLIMA_CA=%s", eq("CLIMA_CA", "/usr/share/rory/autoridades.crt")); snprintf(e[2], 280, "CLIMA_LUGAR=%s", eq("CLIMA_LUGAR", "")); snprintf(e[3], 280, "CLIMA_COORDENADAS=%s", eq("CLIMA_COORDENADAS", "")); snprintf(e[4], 280, "TUYA_PUERTO=%d", eq_n("TUYA_PUERTO", 6668));
        char *env[] = { "PATH=/usr/bin:/bin", e[0], y->red ? e[1] : NULL, e[2], e[3], e[4], y == &Y[S_NAV] ? e[5] : NULL, NULL }; execle(prog, prog, (char *)NULL, env); fprintf(stderr, "%s: %s\n", prog, strerror(errno)); _exit(127);
    }
    close(s[1]); if (p < 0) { close(s[0]); y->otra = ahora + 5000; return; }
    y->pid = p; y->so = s[0]; y->nace = ahora;
    if (y == &Y[S_VOZ]) { if (*tiempo_voz) al_serv(S_VOZ, tiempo_voz); char b[32]; snprintf(b, sizeof b, "volumen %d", A.volumen); al_serv(S_VOZ, b); dile("despertar %d", ARMIDEL); if (mudo >= 0) { snprintf(b, sizeof b, "silencio %d", mudo); al_serv(S_VOZ, b); } if (*aparatos) al_serv(S_VOZ, aparatos); if (*voz_ajustes) al_serv(S_VOZ, voz_ajustes); if (mus_alt) al_serv(S_VOZ, "musica 1"); }
    if (y == &Y[S_MUSICA]) { char b[32]; snprintf(b, sizeof b, "volumen %d", A.volumen); al_serv(S_MUSICA, b); if (voz_habla) al_serv(S_MUSICA, "voz 1"); if (timbre_si) al_serv(S_MUSICA, "alarma 1"); if (nav_oye >= 0) al_serv_fd(S_MUSICA, "nav_sonido", nav_oye); }
    if (y == &Y[S_NAV]) { if (voz_habla) al_serv(S_NAV, "voz 1"); if (timbre_si) al_serv(S_NAV, "alarma 1"); }
}
/* ---------- YouTube ---------- */
static int turbo_on;
static void cpu_escribir(const char *ruta, const char *v) { int fd = open(ruta, O_WRONLY | O_CLOEXEC); if (fd >= 0) { if (write(fd, v, strlen(v)) < 0) {} close(fd); } }
static void cpu_turbo(int activo) { /* mantiene los 4 núcleos activos a máxima frecuencia mientras YouTube está visible */
    activo = !!activo; if (activo == turbo_on) return;
    turbo_on = activo;
    const char *gov = activo ? "performance" : "interactive";
    cpu_escribir("/sys/devices/system/cpu/cpufreq/policy0/scaling_governor", gov);
    cpu_escribir("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", gov);
    cpu_escribir("/proc/hps/num_base_perf_serv", activo ? "4 0\n" : "1 0\n");
}
static void nav_carpeta(void) { /* donde deja la imagen: suya, y legible para la interfaz */
    const char *d = eq("NAV_RUN", "/run/rory/nav"), *s = eq("NAV_SONIDO", "/run/rory/nav-sonido"); struct sockaddr_un a = { .sun_family = AF_UNIX }; int u = eq_n("UID_NAV", 207), g = eq_n("UID_RORY", 200);
    if (mkdir(d, 0700) && errno != EEXIST) di("youtube: %s", strerror(errno));
    if (!geteuid() && (chown(d, (uid_t)u, (gid_t)g) || chmod(d, 02750))) di("youtube: %s", strerror(errno));
    if (nav_oye >= 0 || strlen(s) >= sizeof a.sun_path) return;
    unlink(s); strcpy(a.sun_path, s); nav_oye = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (nav_oye < 0 || bind(nav_oye, (void *)&a, sizeof a) || listen(nav_oye, 2) || (!geteuid() && chown(s, (uid_t)u, (gid_t)u))) { di("youtube: sin sonido: %s", strerror(errno)); if (nav_oye >= 0) close(nav_oye); nav_oye = -1; return; }
    al_serv_fd(S_MUSICA, "nav_sonido", nav_oye);
}
static void nav_mide(int ms, int fps, int tarde, int paradas) { /* lo lee rory-web para /api/estado; el procesador es el de todo el aparato entre dos medidas */
    static unsigned long long va, oa; unsigned long long c[8] = { 0 }, t = 0, o; int cpu = -1; FILE *f = fopen("/proc/stat", "re");
    if (f) { if (fscanf(f, "cpu %llu %llu %llu %llu %llu %llu %llu %llu", c, c + 1, c + 2, c + 3, c + 4, c + 5, c + 6, c + 7) == 8) { for (int i = 0; i < 8; i++) t += c[i]; o = c[3] + c[4]; if (va && t > va) cpu = (int)(100 - (o - oa) * 100 / (t - va)); va = t; oa = o; } fclose(f); }
    char b[200]; int n = snprintf(b, sizeof b, "{\"empieza_ms\":%d,\"fotogramas\":%d.%d,\"tarde\":%d.%d,\"paradas\":%d,\"procesador\":%d}", ms, fps / 10, fps % 10, tarde / 10, tarde % 10, paradas, cpu);
    const char *d = eq("NAV_MEDIDA", "/run/rory/youtube"); int fd = open(d, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0644); if (fd < 0) return;
    if (fchmod(fd, 0644) || write(fd, b, (size_t)n) != n) {} close(fd);
}
static int nav_memoria(void) { /* MB que se pueden usar ahora */
    char l[96]; long k = -1; FILE *f = fopen("/proc/meminfo", "re"); if (!f) return 9999;
    while (fgets(l, sizeof l, f)) if (sscanf(l, "MemAvailable: %ld", &k) == 1) break;
    fclose(f); return k < 0 ? 9999 : (int)(k / 1024);
}
static int nav_abre(const char *m) { /* m: lo que se busca, si se pidió por voz. 0 si no se puede */
    if (H.que != RORY || H.so < 0 || access(eq("NAV", "/usr/bin/rory-nav"), X_OK)) return 0;
    Serv *y = &Y[S_NAV]; if (nav_mata) { dile("nav no YouTube se está cerrando. Prueba en unos segundos."); return 0; }
    if (!y->pid) {
        int hay = nav_memoria(); if (hay < eq_n("NAV_MEMORIA_MB", 420)) { di("youtube: solo quedan %d MB", hay); dile("nav no No queda memoria para abrir YouTube."); return 0; }
        nav_carpeta(); nav_listo = 0; lanza_serv(y); if (!y->pid) return 0;
        di("youtube: abierto, con %d MB libres", hay);
    }
    nav_ve = 1; nav_fin = 0; cpu_turbo(1); al_serv(S_NAV, m ? m : "sigue"); dile("nav abre"); if (nav_listo) dile("nav listo");
    return 1;
}
static void nav_deja(void) { /* vuelve la interfaz; el video se para y, si no se usa en cinco minutos, se cierra */
    if (!nav_ve) return;
    nav_ve = 0; cpu_turbo(0); nav_fin = ahora + eq_n("NAV_ESPERA_SEGUNDOS", 300) * 1000.; al_serv(S_NAV, "pausa"); dile("nav fuera");
}
static void murio_serv(int k) {
    Serv *y = &Y[k]; if (k == S_NAV) kill(-y->pid, SIGKILL); /* sus procesos */
    close(y->so); y->so = -1; y->pid = 0; if (acabar) return;
    if (k == S_NAV) { di("youtube: cerrado"); cpu_turbo(0); if (nav_ve) dile("nav no YouTube se cerró."); dile("nav fuera"); nav_ve = nav_listo = 0; nav_fin = nav_mata = 0; return; }
    y->fallos = ahora - y->nace > 60000 ? 1 : y->fallos + 1; y->otra = ahora + (y->fallos > 6 ? 30000 : y->fallos > 2 ? 3000 : 200); di("%s se cerró solo; fallo %d", y->n, y->fallos);
    if (k == S_VOZ) { voz_suelta(); voz_habla = voz_fase = voz_clave = 0; dile("despertar 0"); al_serv(S_MUSICA, "voz 0"); }
    if (k == S_MUSICA) { mus_suelta(); snprintf(bt_estado, sizeof bt_estado, "bt_estado {\"listo\":false}"); al_serv(S_PANEL, bt_estado); dile_json("{\"media\":{\"ok\":false}}", 22); }
    if (k == S_TUYA && y->fallos > 2) { static const char sin[] = "luces {\"propios\":0}"; dile_json(sin, sizeof sin - 1); } /* la pantalla no debe enseñar estados viejos */
    if (k == S_RELOJ) { timbre_si = 0; al_serv(S_MUSICA, "alarma 0"); if (hijo_timbre) kill(hijo_timbre, SIGTERM); if (y->fallos > 2) dile_json("{\"reloj\":{\"caido\":true}}", 24); } /* al volver, lo que sonaba vuelve a sonar */
}
static void lanza(int que) {
    int s[2], fb = open(eq("PANTALLA", "/dev/fb0"), O_RDWR | O_CLOEXEC);
    if (fb < 0) { di("pantalla: %s", strerror(errno)); otra_vez = ahora + 2000; return; }
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, s)) { close(fb); otra_vez = ahora + 2000; return; }
    const char *prog = que == RORY ? eq("SHELL", "/usr/bin/rory-shell") : eq("RESCATE", "/usr/bin/rory-rescate"); char casa[240]; snprintf(casa, sizeof casa, "%s", en_datos("casa"));
    pid_t p = fork();
    if (!p) {
        sigset_t v; sigemptyset(&v); sigprocmask(SIG_SETMASK, &v, NULL); signal(SIGPIPE, SIG_DFL); setsid(); prctl(PR_SET_PDEATHSIG, SIGKILL);
        /* 3 socket, 4 pantalla, 5 táctil: primero lejos, para no pisarse */
        int a = fcntl(s[1], F_DUPFD_CLOEXEC, 100), b = fcntl(fb, F_DUPFD_CLOEXEC, 100), c = tactil >= 0 ? fcntl(tactil, F_DUPFD_CLOEXEC, 100) : open("/dev/null", O_RDONLY | O_CLOEXEC), nul = open("/dev/null", O_RDWR);
        if (a < 0 || b < 0 || c < 0 || nul < 0 || dup2(nul, 0) < 0 || dup2(nul, 1) < 0 || dup2(a, 3) < 0 || dup2(b, 4) < 0 || dup2(c, 5) < 0) _exit(126);
        for (int i = 6; i < 256; i++) close(i);
        struct rlimit mem = { (rlim_t)eq_n("SHELL_MEMORIA_MB", 160) << 20, (rlim_t)eq_n("SHELL_MEMORIA_MB", 160) << 20 }, nuc = { 0, 0 }, proc = { 16, 16 }; setrlimit(RLIMIT_CORE, &nuc); if (eq_n("SHELL_MEMORIA_MB", 160)) setrlimit(RLIMIT_AS, &mem);
        int u = eq_n("UID_RORY", 200), inet = eq_n("GID_RED", 3003); gid_t g[1] = { (gid_t)inet };
        if (!geteuid()) { setrlimit(RLIMIT_NPROC, &proc); if (setgroups(1, g) || setresgid((gid_t)u, (gid_t)u, (gid_t)u) || setresuid((uid_t)u, (uid_t)u, (uid_t)u) || !setuid(0)) _exit(125); }
        prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0); umask(077);
        char e1[260], e2[200], e3[40]; snprintf(e1, sizeof e1, "RORY_CASA=%s", casa); snprintf(e2, sizeof e2, "RORY_ASSETS=%s", eq("RECURSOS", "/usr/share/rory")); snprintf(e3, sizeof e3, "RORY_PORT=%d", eq_n("PUERTO", 32650));
        char *env[] = { e1, e2, e3, "PATH=/usr/bin:/bin", getenv("ASAN_OPTIONS") ? "ASAN_OPTIONS=detect_leaks=0" : NULL, NULL };
        execle(prog, prog, (char *)NULL, env); fprintf(stderr, "%s: %s\n", prog, strerror(errno)); _exit(127);
    }
    close(s[1]); close(fb);
    if (p < 0) { close(s[0]); otra_vez = ahora + 2000; return; }
    H.pid = p; H.so = s[0]; H.que = que; H.nace = H.late = ahora; H.sano = 0; di("%s en marcha (%d)", prog, (int)p); dile_todo();
    if (que == RESCATE) dile("motivo %s", fallos >= 4 ? "La interfaz falló varias veces seguidas." : "Abierto desde los botones o los ajustes.");
}
static void cambia(int que) { quiere = que; if (H.pid) { if (H.que == que) return; kill(H.pid, SIGTERM); H.late = ahora - eq_n("LATIDO_SEGUNDOS", 15) * 1000. + 3000; /* tres segundos para despedirse */ } else otra_vez = 0; }
static void murio(int st) {
    char m[60]; if (WIFSIGNALED(st)) snprintf(m, sizeof m, "señal %d", WTERMSIG(st)); else snprintf(m, sizeof m, "salida %d", WEXITSTATUS(st));
    nav_deja(); close(H.so); H.so = -1; H.pid = 0; estable = 0; if (acabar) return;
    if (relevo) { relevo = 0; otra_vez = 0; }
    else if (quiere == H.que) { /* nadie se lo pidió */
        if (ahora - primer_fallo > 120000) { primer_fallo = ahora; fallos = 0; }
        fallos++; di("la interfaz se cerró sola (%s); fallo %d", m, fallos); registro_copia("registro/fallo.log", 0); otra_vez = ahora + (fallos > 8 ? 30000 : fallos > 1 ? 1500 : 300); /* si no hay manera, sin quemar CPU: cada 30 s, y a los 10 min sin interfaz se reinicia */
        if (fallos >= 4 && H.que == RORY) { di("demasiados fallos: se abre la recuperación"); quiere = RESCATE; }
    } else { otra_vez = 0; }
}

/* ---------- programas propios del sistema ---------- */
static void corre(const char *que) { /* lista cerrada; uno cada vez */
    static const struct { const char *n, *p, *a; } T[] = { { "confirmar", "/usr/sbin/rory-ranura", "confirmar" }, { "volver", "/usr/sbin/rory-ranura", "volver" }, { "consola", "/usr/libexec/rory/consola", "abrir" } };
    if (hijo_orden) return;
    for (int i = 0; i < 3; i++) if (!strcmp(T[i].n, que)) {
        snprintf(orden_de, sizeof orden_de, "%s", que); hijo_orden = fork();
        if (!hijo_orden) { sigset_t v; sigemptyset(&v); sigprocmask(SIG_SETMASK, &v, NULL); setsid(); char *env[] = { "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL }; execle(T[i].p, T[i].p, T[i].a, (char *)NULL, env); _exit(127); }
        if (hijo_orden < 0) hijo_orden = 0;
    }
}
static void sistema(int senal, const char *por) { if (acabar) return; di("%s", por); acabar = 1; ajustes_guardar(); registro_copia("registro/ultimo.log", 0); if (getpid() != 1 && !geteuid() && !eq_n("PRUEBA", 0)) kill(1, senal); else di("prueba: señal %d", senal); }
/* Redes Wi-Fi: la petición va por una tubería, nunca en los argumentos (lleva la contraseña). Al registro, nada de su contenido. */
static void lanza_wifi(const char *m) {
    int e[2], s[2]; size_t n = strlen(m); if (n >= sizeof F.cola) { di("petición de Wi-Fi demasiado larga"); return; }
    if (F.pid || F.fd >= 0) { if (!strstr(m, "\"op\":\"busca\"")) memcpy(F.cola, m, n + 1); return; }
    if (pipe2(e, O_CLOEXEC)) return;
    if (pipe2(s, O_CLOEXEC)) { close(e[0]); close(e[1]); return; }
    pid_t p = fork();
    if (!p) {
        sigset_t v; sigemptyset(&v); sigprocmask(SIG_SETMASK, &v, NULL); setsid(); if (dup2(e[0], 0) < 0 || dup2(s[1], 1) < 0) _exit(126);
        for (int i = 3; i < 256; i++) close(i);
        const char *prog = eq("WIFI", "/usr/sbin/rory-wifi"); char *env[] = { "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL }; execle(prog, prog, eq("WIFI_INTERFAZ", "wlan0"), "/run/rory/wpa", en_datos("red/wifi.conf"), (char *)NULL, env); _exit(127);
    }
    close(e[0]); close(s[1]);
    if (p > 0) { if (write(e[1], m, n) < 0) {} F.pid = p; F.fd = s[0]; F.n = 0; F.fin = ahora + 120000; fcntl(s[0], F_SETFL, O_NONBLOCK); } else close(s[0]); /* la petición cabe entera en la tubería */
    close(e[1]);
}
static void lee_wifi(void) {
    ssize_t n; while ((n = read(F.fd, F.b + F.n, sizeof F.b - 1 - F.n)) > 0) F.n += (size_t)n;
    if (n < 0 && (errno == EAGAIN || errno == EINTR)) return;
    close(F.fd); F.fd = -1; F.b[F.n] = 0;
    if (F.n && F.b[F.n - 1] == '\n') dile_json(F.b, F.n - 1); else { static const char mal[] = "{\"redes\":{\"op\":\"\",\"motivo\":\"fallo\"}}"; di("rory-wifi terminó sin respuesta"); dile_json(mal, sizeof mal - 1); }
}
static void acabo_orden(int st) {
    int ok = WIFEXITED(st) && !WEXITSTATUS(st); di("%s: %s", orden_de, ok ? "hecho" : "no se pudo");
    if (!strcmp(orden_de, "volver")) { if (ok) sistema(SIGTERM, "vuelta a la otra ranura"); else dile("aviso No hay otro sistema en buen estado al que volver."); }
    else if (!strcmp(orden_de, "consola")) dile(ok ? "aviso Consola USB abierta hasta el próximo reinicio." : "aviso No se pudo abrir la consola USB.");
}

static void volumen(int v) { /* solo desde los botones: avisa siempre, también en 0 y en 100, para que se vea el indicador */
    v = v < 0 ? 0 : v > 100 ? 100 : v; if (v != A.volumen) { A.volumen = v; A.guardar = ahora + 3000; } dile("volumen %d tecla", v);
    char b[24]; snprintf(b, sizeof b, "volumen %d", v); al_serv(S_VOZ, b); al_serv(S_MUSICA, b);
}
static void suena(const char *n) { if (hijo_sonido || hijo_timbre || timbre_si || voz_alt || mus_alt) return; int p = sonido_tocar(n, A.volumen); if (p > 0) hijo_sonido = p; }
static int num(const char *s, int min, int max, int *v) { char *e; long n = strtol(s, &e, 10); if (e == s || *e || n < min || n > max) return 0; *v = (int)n; return 1; }
static void de_panel(char *m, size_t n) { /* lo que se puede pedir desde la página web, ya con la sesión comprobada; nada más */
    int v; char b[512];
    if (!strcmp(m, "estado")) { snprintf(b, sizeof b, "ajustes {\"volumen\":%d,\"brillo\":%d,\"silencio\":%d,\"fase\":%d,\"voz\":%d,\"clave\":%d,\"problema\":\"%s\",\"zona\":\"%s\",\"fija\":%d}", A.volumen, A.brillo, mudo, voz_fase, Y[S_VOZ].so >= 0, voz_clave, voz_problema, zona, A.zona_fija); if (*tiempo_voz) al_serv(S_PANEL, tiempo_voz); al_serv(S_PANEL, bt_estado); al_serv(S_PANEL, b); }
    else if (!strncmp(m, "bt ", 3) && n < 40) al_serv(S_MUSICA, m);
    else if (!strncmp(m, "volumen ", 8) && num(m + 8, 0, 100, &v)) { A.volumen = v; A.guardar = ahora + 3000; dile("volumen %d", v); al_serv(S_VOZ, m); al_serv(S_MUSICA, m); }
    else if (!strncmp(m, "brillo ", 7) && num(m + 7, 5, 100, &v)) { A.brillo = v; brillo_poner(v); A.guardar = ahora + 3000; dile("brillo %d", v); }
    else if (!strncmp(m, "zona ", 5) && n < 5 + ZONA_MAX) zona_elige(m + 5);
    else if (!strncmp(m, "lugar {\"op\":\"lugar\",", 20) && n < 390) al_serv(S_CLIMA, m + 6);
    else if (!strncmp(m, "ajustes {", 9) && n < sizeof voz_ajustes) { memcpy(voz_ajustes, m, n + 1); al_serv(S_VOZ, m); }
    else if ((!strncmp(m, "clave ", 6) || !strncmp(m, "clave-openai ", 13)) && n <= 252) al_serv(S_VOZ, m); /* ni se guarda aquí ni va al registro */
    else if (!strcmp(m, "codigo") || (!strncmp(m, "codigo ", 7) && n == 15 && strspn(m + 7, "0123456789") == 8)) { if (H.que == RORY) dile("%s", m); }
    else di("orden no admitida del panel");
}
static void de_serv(int k, char *m, size_t n) {
    char q[16]; int v; if (k == S_PANEL) { de_panel(m, n); explicit_bzero(m, n); return; }
    if (k == S_CLIMA && *m == '{' && n < sizeof tiempo_voz) {
        memcpy(tiempo_voz, m, n + 1);
        al_serv(S_VOZ, tiempo_voz);
    }
    if (*m == '{') { dile_json(m, n); return; } /* estado para la interfaz */
    if (k == S_CLIMA && !strncmp(m, "zona ", 5) && n < 5 + ZONA_MAX) { if (zona_vale(zonas(), m + 5)) { snprintf(zona_lugar, sizeof zona_lugar, "%s", m + 5); if (!A.zona_fija && strcmp(zona, zona_lugar)) { zona_pon(zona_lugar); zona_dice(); } } return; }
    if (k == S_VOZ) { /* la voz solo pide lo que necesita: el micrófono (si el botón no lo corta) y el altavoz (si nadie lo usa) */
        if (!strcmp(m, "micro")) { if (mudo != 0) return; sonido_micro(); int fd = open(eq("VOZ_MIC", "/dev/snd/pcmC0D22c"), O_RDWR | O_NONBLOCK | O_CLOEXEC); if (fd < 0) { static int dicho; if (!dicho++) di("voz: micrófono: %s", strerror(errno)); al_serv(S_VOZ, "micro no"); return; } al_serv_fd(S_VOZ, "micro", fd); close(fd); }
        else if (!strcmp(m, "micro listo")) { if (mudo == 0) sonido_micro(); }
        else if (!strcmp(m, "altavoz")) { int fd = -1; if (mus_alt) al_serv(S_MUSICA, "suelta"); /* la voz vuelve a pedirlo enseguida */ else if (!voz_alt && !hijo_sonido && !hijo_timbre && !timbre_si) fd = sonido_altavoz(&voz_ret);
            if (fd < 0) al_serv(S_VOZ, "altavoz no"); else { voz_alt = 1; al_serv_fd(S_VOZ, "altavoz", fd); close(fd); } }
        else if (!strcmp(m, "altavoz 0") || !strcmp(m, "callada")) voz_suelta();
        else if (!strncmp(m, "fase ", 5) && m[5] >= '0' && m[5] <= '3' && !m[6]) { voz_fase = m[5] - '0'; dile("fase %d", voz_fase); }
        else if (!strncmp(m, "clave ", 6) && m[6] >= '0' && m[6] <= '3' && !m[7]) voz_clave = m[6] - '0'; /* 1, Gemini; 2, OpenAI; 3, las dos */
        else if (!strncmp(m, "problema ", 9) && n < sizeof voz_problema) { snprintf(voz_problema, sizeof voz_problema, "%s", m + 9); for (char *p = voz_problema; *p; p++) if ((unsigned char)*p < 32 || *p == '"' || *p == '\\') *p = ' '; }
        else if (!strcmp(m, "voz 1")) { if (!voz_habla) al_serv(S_MUSICA, "voz 1"); voz_habla = 1; di("voz: conversación"); if (mus_alt) mus_chime = 1; else suena("chime"); }   /* se oye que Rory escucha */
        else if (!strcmp(m, "voz 0")) { voz_habla = mus_chime = 0; di("voz: fin de la conversación"); al_serv(S_MUSICA, "voz 0"); }
        else if (!strncmp(m, "ajuste ", 7) && n < 80) {
            int id, relativo; char fin;
            if (sscanf(m + 7, "%d %15s %d %d%c", &id, q, &relativo, &v, &fin) != 4 ||
                id <= 0 || (relativo != 0 && relativo != 1) || v < -100 || v > 100) return;
            int luz = !strcmp(q, "brillo"), minimo = luz ? 5 : 0;
            if ((!luz && strcmp(q, "volumen")) || (!relativo && v < minimo)) return;
            if (relativo) v += luz ? A.brillo : A.volumen;
            v = v < minimo ? minimo : v > 100 ? 100 : v;
            if (luz) {
                A.brillo = v; brillo_poner(v); A.guardar = ahora + 3000;
                dile("brillo %d", v);
            } else volumen(v);
            char respuesta[80];
            snprintf(respuesta, sizeof respuesta, "resultado {\"n\":%d,\"ok\":true}", id);
            al_serv(S_VOZ, respuesta);
        }
        else if (!strncmp(m, "programar ", 10) && n < 80) al_serv(S_RELOJ, m);
        else if (!strncmp(m, "aparato {", 9) && n < 400) { if (H.so >= 0 && H.que == RORY && send(H.so, m, n, MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {} } /* una luz o un enchufe: la interfaz lo pasa a quien los maneje */
        else if (!strncmp(m, "musica {", 8) && n < 600 && (strstr(m, ",\"accion\":\"youtube\"") || (nav_ve && (strstr(m, ",\"accion\":\"pausar\"") || strstr(m, ",\"accion\":\"seguir\""))))) { /* para YouTube */
            int id = 0, bien; if (sscanf(m, "musica {\"n\":%d,", &id) != 1) return;
            if (strstr(m, "\"accion\":\"youtube\"")) bien = nav_abre(m); else { al_serv(S_NAV, m); bien = 1; }
            char r[140]; snprintf(r, sizeof r, "resultado {\"n\":%d,\"ok\":%s,\"texto\":\"%s\"}", id, bien ? "true" : "false", bien ? "hecho en YouTube, en la pantalla" : "YouTube no se pudo abrir"); al_serv(S_VOZ, r);
        }
        else if (!strncmp(m, "musica {", 8) && n < 600) { if (Y[S_MUSICA].so >= 0) al_serv(S_MUSICA, m); }
        else di("orden no admitida de voz");
        return;
    }
    if (k == S_TUYA) { /* aparatos de la casa: su estado va a la interfaz; el resultado de una orden, a la voz */
        if (!strncmp(m, "luces {", 7) || !strncmp(m, "guardado {", 10)) dile_json(m, n);
        else if (!strncmp(m, "resultado {", 11)) al_serv(S_VOZ, m);
        else di("orden no admitida de tuya");
        return;
    }
    if (k == S_MUSICA) { /* pide el altavoz como la voz, pero cede ante ella, las alarmas y los avisos */
        if (!strcmp(m, "altavoz")) { int fd = -1; if (!mus_alt && !voz_alt && !voz_habla && !hijo_sonido && !hijo_timbre && !timbre_si) fd = sonido_altavoz(&mus_ret);
            if (fd < 0) al_serv(k, "altavoz no"); else { mus_alt = 1; al_serv_fd(k, "altavoz", fd); close(fd); al_serv(S_VOZ, "musica 1"); } }
        else if (!strcmp(m, "altavoz 0")) { mus_suelta(); if (mus_chime && voz_habla) suena("chime"); mus_chime = 0; }
        else if (!strncmp(m, "resultado {", 11)) al_serv(S_VOZ, m);
        else if (!strncmp(m, "bt_estado {", 11) && n < sizeof bt_estado) { memcpy(bt_estado, m, n + 1); al_serv(S_PANEL, bt_estado); }
        else if (!strcmp(m, "nav pausa")) al_serv(S_NAV, "pausar"); /* empezó a sonar otra cosa */
        else di("orden no admitida de musica");
        return;
    }
    if (k == S_NAV) { int a4[4]; if (!strcmp(m, "listo")) { nav_listo = 1; if (nav_ve) dile("nav listo"); } else if (!strcmp(m, "cierra")) nav_deja(); else if (sscanf(m, "medida %d %d %d %d", &a4[0], &a4[1], &a4[2], &a4[3]) == 4 && a4[0] >= 0 && a4[1] >= 0 && a4[2] >= 0 && a4[3] >= 0) nav_mide(a4[0], a4[1], a4[2], a4[3]); else di("orden no admitida de nav"); return; }
    if (k == S_RELOJ && !strncmp(m, "resultado {", 11)) { al_serv(S_VOZ, m); return; }
    if (k == S_RELOJ && sscanf(m, "timbre %15s %d", q, &v) == 2) { if (voz_alt || voz_habla) al_serv(S_VOZ, "calla"); snprintf(timbre_de, sizeof timbre_de, "%s", q); timbre_vol = v; timbre_si = 1; al_serv(S_MUSICA, "alarma 1"); timbre_otra = voz_alt || mus_alt ? ahora + 300 : 0; if (hijo_timbre) kill(hijo_timbre, SIGTERM); }
    else if (k == S_RELOJ && !strcmp(m, "callar")) { timbre_si = 0; al_serv(S_MUSICA, "alarma 0"); if (hijo_timbre) kill(hijo_timbre, SIGTERM); }
    else if (k == S_RELOJ && sscanf(m, "probar %15s %d", q, &v) == 2) { if (hijo_timbre) kill(hijo_timbre, SIGTERM); else if (!hijo_sonido && !timbre_si && !mus_alt) { int p = sonido_timbre(q, v, 4); if (p > 0) hijo_timbre = p; } }
    else di("orden no admitida de %s", Y[k].n);
}
static void orden(const char *m) {
    int n; H.late = ahora;
    if (!strcmp(m, "vivo")) { if (!H.sano) { H.sano = 1; di("la interfaz responde"); if (H.que == RORY) { estable = ahora; for (int k = 0; k < NSERV; k++) al_serv(k, "{\"op\":\"estado\"}"); } } ultimo_sano = ahora; }
    else if (!strcmp(m, "activar") && H.que == RORY && !timbre_si && !voz_habla && mudo == 0) al_serv(S_VOZ, "activar");
    else if (!strncmp(m, "brillo ", 7) && num(m + 7, 5, 100, &n)) { A.brillo = n; brillo_poner(n); A.guardar = ahora + 3000; }
    else if (!strncmp(m, "volumen ", 8) && num(m + 8, 0, 100, &n)) { A.volumen = n; A.guardar = ahora + 3000; al_serv(S_VOZ, m); al_serv(S_MUSICA, m); }
    else if (!strncmp(m, "sonido ", 7)) { if (!strcmp(m + 7, "done") || !strcmp(m + 7, "chime") || !strcmp(m + 7, "error")) suena(m + 7); }
    else if (H.que == RORY && !strncmp(m, "reloj {", 7)) al_serv(S_RELOJ, m + 6);
    else if (H.que == RORY && !strncmp(m, "clima {", 7)) { char z[ZONA_MAX]; if (sscanf(m, "clima {\"ev\":\"clima\",\"op\":\"zona\",\"n\":\"%47[A-Za-z0-9_+/-]\"}", z) == 1) zona_elige(z); else al_serv(S_CLIMA, m + 6); }
    else if (H.que == RORY && !strncmp(m, "aparatos {", 10)) { snprintf(aparatos, sizeof aparatos, "%s", m); al_serv(S_VOZ, m); }
    else if (H.que == RORY && !strncmp(m, "resultado {", 11)) al_serv(S_VOZ, m);
    else if (H.que == RORY && !strncmp(m, "tuya {", 6)) al_serv(S_TUYA, m + 5);
    else if (H.que == RORY && (!strcmp(m, "media prev") || !strcmp(m, "media toggle") || !strcmp(m, "media next"))) al_serv(S_MUSICA, m);
    else if (H.que == RORY && !strncmp(m, "wifi {", 6)) lanza_wifi(m + 5);
    else if (H.que == RORY && !strcmp(m, "nav abre")) nav_abre(NULL);
    else if (H.que == RORY && !strcmp(m, "nav cierra")) nav_deja();
    else if (H.que == RORY && !strncmp(m, "nav toque ", 10)) { int t, x, y; char q[48]; if (nav_ve && sscanf(m + 10, "%d %d %d", &t, &x, &y) == 3 && t >= 0 && t <= 3 && x >= 0 && x < 960 && y >= 0 && y < 480) { snprintf(q, sizeof q, "toque %d %d %d", t, x, y); al_serv(S_NAV, q); } }
    else if (!strcmp(m, "recuperacion") && H.que == RORY) cambia(RESCATE);
    else if (H.que == RESCATE && !strncmp(m, "elige ", 6)) { /* solo la pantalla de recuperación, y siempre con un dedo o un botón de por medio */
        m += 6; di("recuperación: %s", m);
        if (!strcmp(m, "rory")) { fallos = 0; cambia(RORY); } else if (!strcmp(m, "reiniciar")) sistema(SIGTERM, "reinicio pedido en el aparato"); else if (!strcmp(m, "apagar")) sistema(SIGUSR2, "apagado pedido en el aparato");
        else if (!strcmp(m, "volver") || !strcmp(m, "consola")) corre(m);
    } else di("orden no admitida de la interfaz");
}

/* ---------- entradas ---------- */
static void busca_entradas(void) {
    busca = ahora + 2000;
    if (tactil < 0 && (tactil = entrada_abrir(eq("TACTIL", "goodix-ts"), 1)) >= 0) { di("táctil listo"); if (H.pid) { di("se reinicia la interfaz para darle el táctil"); relevo = 1; kill(H.pid, SIGTERM); } }
    if (teclas < 0 && (teclas = entrada_abrir(eq("TECLAS", "gpio-keys"), 1)) >= 0) di("botones de volumen listos");
    if (boton < 0 && (boton = entrada_abrir(eq("BOTON_SILENCIO", "gpio-privacy-button"), 1)) >= 0) di("botón de silencio listo");
    if (cierre < 0) cierre = entrada_abrir(eq("ESTADO_SILENCIO", "gpio-privacy-state"), 0);
    if (luz < 0 && (luz = entrada_abrir(eq("SENSOR_LUZ", "m_alsps_input"), 0)) >= 0) { struct input_absinfo a; luz_encender(); if (!ioctl(luz, EVIOCGABS(ABS_X), &a)) brillo_lux(a.value); di("sensor de luz listo"); }
    if (tactil >= 0 && teclas >= 0 && boton >= 0 && cierre >= 0 && luz >= 0) busca = 1e18;
}
static void silencio(void) {
    int s = silencio_leer(); mira_silencio = ahora + 5000; if (s == mudo) return;
    di("micrófonos: %s", s < 0 ? "estado desconocido" : s ? "cortados por el botón" : "sin cortar"); int antes = mudo; mudo = s; if (s >= 0) dile("silencio %d%s", s, antes >= 0 ? " ahora" : "");
    char b[24]; snprintf(b, sizeof b, "silencio %d", s < 0 ? 1 : s); al_serv(S_VOZ, b); /* sin saber el estado, la voz no escucha */
}
static void eventos(int *fd) {
    struct input_event e[32]; ssize_t n = read(*fd, e, sizeof e);
    if (n <= 0) { if (n < 0 && (errno == EAGAIN || errno == EINTR)) return; di("se perdió un dispositivo de entrada"); close(*fd); *fd = -1; busca = ahora + 1000; if (fd == &teclas) { subir = bajar = 0; combo = 0; } return; }
    for (int i = 0; i < (int)(n / (ssize_t)sizeof *e); i++) {
        int t = e[i].type, c = e[i].code, v = e[i].value;
        if (fd == &teclas && t == EV_KEY && (c == KEY_VOLUMEUP || c == KEY_VOLUMEDOWN) && v != 2) {
            if (v && timbre_si) { al_serv(S_RELOJ, "{\"op\":\"boton\"}"); continue; } /* mientras suena, cualquier botón de volumen la calla */
            *(c == KEY_VOLUMEUP ? &subir : &bajar) = v;
            if (subir && bajar) combo = ahora; else combo = 0;
            if (v && !(subir && bajar)) { if (H.que == RESCATE && H.pid) dile(c == KEY_VOLUMEUP ? "tecla sube" : "tecla baja"); else { volumen(A.volumen + (c == KEY_VOLUMEUP ? 5 : -5)); suena("tecla"); } }
        } else if (fd == &boton && t == EV_KEY && c == KEY_POWER && !v) mira_silencio = ahora + 1300; /* el circuito tarda un segundo; aquí solo se lee */
        else if (fd == &cierre && t == EV_SW) mira_silencio = ahora + 50;
        else if (fd == &luz && t == EV_ABS && c == ABS_X) brillo_lux(v);
    }
}

int main(int argc, char **argv) {
    setvbuf(stderr, NULL, _IOLBF, 0); ahora = reloj(); signal(SIGPIPE, SIG_IGN); umask(077);
    if (eq_leer(argc > 1 ? argv[1] : "/etc/rory/equipo.conf")) { fprintf(stderr, "falta equipo.conf\n"); return 2; }
    const char *reg = eq("REGISTRO", ""); int rf = *reg ? open(reg, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600) : -1; if (rf >= 0) { dup2(rf, 2); close(rf); }
    di("Rory Home OS %s, %s", RORY_VERSION, eq("NOMBRE", "aparato sin nombre")); if (eq_n("GUARDIAN_ACTIVO", 1)) guardian_abrir();
    ajustes_leer(); zona_leer(); brillo_poner(A.brillo); brillo_auto(A.autom); silencio(); busca_entradas();
    sigset_t m; sigemptyset(&m); sigaddset(&m, SIGCHLD); sigaddset(&m, SIGTERM); sigaddset(&m, SIGINT); sigprocmask(SIG_BLOCK, &m, NULL); int sf = signalfd(-1, &m, SFD_CLOEXEC | SFD_NONBLOCK);
    double toca = 0, registro = 0, fin = 0; ultimo_sano = primer_fallo = ahora; const double plazo = eq_n("LATIDO_SEGUNDOS", 15) * 1000., inicial = eq_n("PRIMER_LATIDO_SEGUNDOS", 45) * 1000., asentar = eq_n("ESTABLE_SEGUNDOS", 300) * 1000.;
    while (!fin || (H.pid && ahora < fin)) {
        int *fs[] = { &teclas, &boton, &cierre, &luz }; struct pollfd p[7 + NSERV] = { { sf, POLLIN, 0 }, { H.so, POLLIN, 0 } }; for (int k = 0; k < NSERV; k++) p[6 + k] = (struct pollfd){ Y[k].so, POLLIN, 0 }; p[6 + NSERV] = (struct pollfd){ F.fd, POLLIN, 0 }; for (int i = 0; i < 4; i++) p[2 + i] = (struct pollfd){ *fs[i], POLLIN, 0 };
        int w = brillo_paso(ahora); if (w < 0 || w > 1000) w = 1000; if (combo && w > 100) w = 100; if (!H.pid && otra_vez > ahora && otra_vez - ahora < w) w = (int)(otra_vez - ahora) + 1; if (!H.pid && otra_vez <= ahora) w = 0; if (mira_silencio - ahora < w) w = mira_silencio > ahora ? (int)(mira_silencio - ahora) + 1 : 0;
        for (int k = 0; k < NSERV; k++) if (!Y[k].pid && !acabar && k != S_NAV && Y[k].otra - ahora < w) w = Y[k].otra > ahora ? (int)(Y[k].otra - ahora) + 1 : 0;
        if (timbre_si && !hijo_timbre && !hijo_sonido && timbre_otra - ahora < w) w = timbre_otra > ahora ? (int)(timbre_otra - ahora) + 1 : 0;
        if (poll(p, 7 + NSERV, w) < 0 && errno != EINTR) { di("poll: %s", strerror(errno)); return 1; }
        ahora = reloj();
        if (ahora >= toca) { guardian_tocar(); toca = ahora + 5000; }
        struct signalfd_siginfo si; while (read(sf, &si, sizeof si) == sizeof si) if (si.ssi_signo != SIGCHLD && !fin) { acabar = 1; fin = ahora + 3000; if (H.pid) kill(H.pid, SIGTERM); }
        int st; pid_t q; static char b[6100]; ssize_t n;
        for (int k = 0; k < NSERV; k++) if (p[6 + k].revents) while (Y[k].so >= 0 && (n = recv(Y[k].so, b, sizeof b - 1, MSG_DONTWAIT)) > 0) { b[n] = 0; de_serv(k, b, (size_t)n); }
        if (p[1].revents) while (H.so >= 0 && (n = recv(H.so, b, sizeof b - 1, MSG_DONTWAIT)) > 0) { b[n] = 0; orden(b); if (!strncmp(b, "wifi ", 5) || !strncmp(b, "tuya ", 5)) explicit_bzero(b, (size_t)n); }
        if (p[6 + NSERV].revents && F.fd >= 0) lee_wifi();
        while ((q = waitpid(-1, &st, WNOHANG)) > 0) if (q == H.pid) murio(st); else if (q == hijo_sonido) hijo_sonido = 0; else if (q == hijo_timbre) { hijo_timbre = 0; if (timbre_si && (!WIFEXITED(st) || WEXITSTATUS(st))) { di("el timbre falló; se reintenta"); timbre_otra = ahora + 1500; } } else if (q == F.pid) F.pid = 0; else if (q == hijo_orden) { hijo_orden = 0; acabo_orden(st); } else { for (int k = 0; k < NSERV; k++) if (q == Y[k].pid) { murio_serv(k); break; } }
        for (int i = 0; i < 4; i++) if (p[2 + i].revents && *fs[i] >= 0) eventos(fs[i]);
        if (F.pid && ahora >= F.fin) { char s[64]; snprintf(s, sizeof s, "/run/rory/wifi-%d.s", (int)F.pid); di("rory-wifi no termina: se cierra"); kill(F.pid, SIGKILL); unlink(s); F.fin = ahora + 5000; }
        if (!F.pid && F.fd < 0 && *F.cola) { char c[sizeof F.cola]; memcpy(c, F.cola, sizeof c); explicit_bzero(F.cola, sizeof F.cola); lanza_wifi(c); explicit_bzero(c, sizeof c); }
        if (ahora >= busca) busca_entradas();
        if (ahora >= mira_silencio) silencio();
        if (H.pid && ahora - H.late > (H.sano ? plazo : inicial)) { /* la primera vez, cargar fuentes y diseño lleva más */ if (quiere == H.que) di("la interfaz no responde desde hace %.0f s: se cierra", (ahora - H.late) / 1000); kill(H.pid, SIGKILL); H.late = ahora; }
        if (!H.pid && !acabar && ahora >= otra_vez) lanza(quiere);
        for (int k = 0; k < NSERV; k++) if (!Y[k].pid && !acabar && k != S_NAV && ahora >= Y[k].otra) lanza_serv(&Y[k]);
        if (nav_fin && ahora >= nav_fin) { nav_fin = 0; if (Y[S_NAV].pid) { al_serv(S_NAV, "fin"); nav_mata = ahora + 8000; } }
        if (nav_mata && ahora >= nav_mata) { nav_mata = ahora + 8000; if (Y[S_NAV].pid) { di("youtube: no se cierra solo"); kill(-Y[S_NAV].pid, SIGKILL); } else nav_mata = 0; }
        if (timbre_si && voz_alt && ahora >= timbre_otra) { /* la voz aún no soltó el altavoz: se le insiste y, pasado un segundo, se la cierra */
            if (!voz_calla) voz_calla = ahora; al_serv(S_VOZ, "calla"); timbre_otra = ahora + 300;
            if (ahora - voz_calla > 1000 && Y[S_VOZ].pid) { di("voz: no suelta el altavoz; se cierra para que suene la alarma"); kill(Y[S_VOZ].pid, SIGKILL); } }
        if (!voz_alt) voz_calla = 0;
        if (timbre_si && mus_alt) { if (!mus_calla) mus_calla = ahora; if (ahora - mus_calla > 1000 && Y[S_MUSICA].pid) { di("música: no suelta el altavoz; se cierra para que suene la alarma"); kill(Y[S_MUSICA].pid, SIGKILL); mus_calla = ahora; } if (timbre_otra < ahora + 100) timbre_otra = ahora + 100; }
        if (timbre_si && !hijo_timbre && !hijo_sonido && !voz_alt && !mus_alt && ahora >= timbre_otra) { int t = sonido_timbre(timbre_de, timbre_vol, 620); if (t > 0) hijo_timbre = t; else timbre_otra = ahora + 5000; }
        if (combo && ahora - combo >= eq_n("COMBO_SEGUNDOS", 5) * 1000) { combo = 0; di("volumen + y − mantenidos"); cambia(RESCATE); }
        if (estable && !confirmada && ahora - estable >= asentar) { confirmada = 1; corre("confirmar"); }
        if (ahora - ultimo_sano > eq_n("SIN_INTERFAZ_SEGUNDOS", 600) * 1000.) { ultimo_sano = ahora; sistema(SIGTERM, "ninguna interfaz responde: se reinicia"); }
        if (A.guardar && ahora >= A.guardar) ajustes_guardar();
        if (ahora >= registro) { struct stat s; registro = ahora + 60000; if (!fstat(2, &s) && S_ISREG(s.st_mode) && s.st_size > 256 * 1024) registro_copia("registro/anterior.log", 1); }
    }
    if (H.pid) kill(H.pid, SIGKILL);
    for (int k = 0; k < NSERV; k++) if (Y[k].pid) kill(Y[k].pid, SIGTERM);
    if (hijo_timbre) { kill(hijo_timbre, SIGTERM); waitpid(hijo_timbre, NULL, 0); }
    cpu_turbo(0);
    guardian_soltar(); /* apagado ordenado: un apagado lento no debe acabar en reinicio */
    if (A.guardar) ajustes_guardar();
    registro_copia("registro/ultimo.log", 0); di("fin"); return 0;
}
