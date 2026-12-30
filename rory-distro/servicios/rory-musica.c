/* rory-musica: Spotify Connect y receptor Bluetooth A2DP dentro del Echo.
 *
 * Cuida de go-librespot (GPL-3.0, programa aparte, sin ALSA), que deja la música de Spotify en una tubería a 44,1 kHz,
 * y de rory-bt, que recibe audio A2DP desde un teléfono (Amazon Music, Apple Music, YouTube, etc.) a 44,1 o 48 kHz
 * y maneja emparejamiento y controles AVRCP. Aquí se pasa a 48 kHz si hace falta y sale por el altavoz.
 *
 * El altavoz es de rory-hw: se pide al empezar a sonar y se suelta en cuanto lo pide (Armidel, una alarma). Mientras se
 * conversa o suena una alarma la fuente activa queda en pausa y luego sigue sola, salvo que se haya pedido pausarla.
 * Dos hilos: este lleva el sonido, el socket con rory-hw y rory-bt sin esperar nunca; el otro habla con la API local
 * de go-librespot y despacha las órdenes de voz y pantalla. */
#define _GNU_SOURCE
#include "comun.h"
#include "engine/json.h"
#include "voz/audio.h"
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { API = 3678, PUERTO_CONNECT = 32651, ANILLO = 48000 * 3, LLENO = 44100 * 2 / 5, MAXORD = 16 };
enum { F_SPOTIFY = 0, F_BT = 1, F_NAV = 2 }; /* F_NAV: el sonido de YouTube, que llega por un socket de rory-nav a 48 kHz */

static const char *eq_env(const char *n, const char *d) { const char *v = getenv(n); return v && *v ? v : d; }
static void di(const char *f, ...) { va_list a; char b[300]; va_start(a, f); vsnprintf(b, sizeof b, f, a); va_end(a); fprintf(stderr, "musica: %s\n", b); }

/* ---------- 44,1 → 48 kHz: 160/147, filtro de 32 coeficientes por fase; 48 kHz pasa directo ---------- */
enum { FASES = 160, SALTO = 147, COEF = 32 };
static float filtro[FASES][COEF];
static void filtro_prepara(void) {
    for (int f = 0; f < FASES; f++) {
        double s = 0; for (int k = 0; k < COEF; k++) {
            double x = k - (COEF / 2 - 1) - (double)f / FASES, c = .92, v = fabs(x) < 1e-9 ? c : sin(M_PI * c * x) / (M_PI * x), w = x / (COEF / 2.);
            v *= fabs(w) >= 1 ? 0 : .42 + .5 * cos(M_PI * w) + .08 * cos(2 * M_PI * w); filtro[f][k] = (float)v; s += v; }
        for (int k = 0; k < COEF; k++) filtro[f][k] /= (float)s;
    }
}
static int16_t anillo[ANILLO][2]; static size_t ini, hay; static int fase;
static int rate_actual = 44100;
static atomic_int fuente_act = F_SPOTIFY;

static void anillo_limpia(void) { ini = 0; hay = 0; fase = 0; }

static int saca(int16_t *e, double g) { /* un periodo del altavoz; 0 si no queda bastante para llenarlo entero */
    int algo = 0;
    if (rate_actual == 48000) {
        for (int i = 0; i < ALT_PERIODO; i++) {
            float l = 0, r = 0;
            if (hay > 0) { algo = 1; l = anillo[ini][0]; r = anillo[ini][1]; ini = (ini + 1) % ANILLO; hay--; }
            double a = l * g, b = r * g;
            e[2 * i] = (int16_t)lrint(fmax(-32768, fmin(32767, a)));
            e[2 * i + 1] = (int16_t)lrint(fmax(-32768, fmin(32767, b)));
        }
        return algo;
    }
    for (int i = 0; i < ALT_PERIODO; i++) {
        float l = 0, r = 0;
        if (hay >= COEF) { algo = 1; const float *c = filtro[fase]; for (int k = 0; k < COEF; k++) { const int16_t *m = anillo[(ini + (size_t)k) % ANILLO]; l += c[k] * m[0]; r += c[k] * m[1]; }
            fase += SALTO; if (fase >= FASES) { fase -= FASES; ini = (ini + 1) % ANILLO; hay--; } }
        double a = l * g, b = r * g; e[2 * i] = (int16_t)lrint(fmax(-32768, fmin(32767, a))); e[2 * i + 1] = (int16_t)lrint(fmax(-32768, fmin(32767, b)));
    }
    return algo;
}

/* ---------- estado Bluetooth (compartido con el hilo de la API bajo cerrojo) ---------- */
typedef struct {
    int listo, emparejando, restante, conectado, sonando, audible, pausa, rate;
    char dispositivo[96], mac[20], titulo[160], artista[160];
    double pos, dur;
    char raw[2400];
} BtEst;

static BtEst bt_est = { .rate = 48000, .raw = "{\"listo\":false}" };
static int bt_so = -1, bt_pcm = -1;
static int nav_oye = -1, nav_pcm = -1; static double nav_ult; /* el socket donde espera, la conexión abierta y cuándo llegó lo último */
static pid_t hijo_bt;
static double nacio_bt, otra_bt;
static int fallos_bt;

static pthread_mutex_t cerrojo = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t aviso;
static atomic_int suena_ya;

static void a_bt(const char *m) {
    pthread_mutex_lock(&cerrojo);
    int fd = bt_so;
    if (fd >= 0 && send(fd, m, strlen(m), MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) {}
    pthread_mutex_unlock(&cerrojo);
}

/* ---------- órdenes para el hilo de la API ---------- */
typedef struct { char que[28], tipo[10], busca[200]; int n; } Orden;
static Orden cola[MAXORD]; static int ncola;
static void encola(const Orden *o) { pthread_mutex_lock(&cerrojo); if (ncola < MAXORD) cola[ncola++] = *o; else if (o->n) { char b[60]; snprintf(b, sizeof b, "{\"n\":%d,\"ok\":false}", o->n); decir("resultado ", b); } pthread_cond_signal(&aviso); pthread_mutex_unlock(&cerrojo); }
static void encola_simple(const char *q) { Orden o = { 0 }; snprintf(o.que, sizeof o.que, "%s", q); encola(&o); }

/* Una petición a la API de este mismo aparato. Devuelve el código HTTP (0, no contestó) y, si se pide, el cuerpo. */
static int http(const char *met, const char *ruta, const char *cuerpo, char **sale, int seg) {
    int s = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0), cod = 0; if (sale) *sale = NULL; if (s < 0) return 0;
    struct sockaddr_in d = { .sin_family = AF_INET, .sin_port = htons((uint16_t)atoi(eq_env("MUSICA_API", "3678"))), .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };
    struct timeval tv = { seg, 0 }; setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv); setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    Buf b = { 0 }; size_t n = 0, cap = 1 << 18; char *r = NULL; double fin = s_boot() + seg;
    buf_f(&b, "%s %s HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: %zu\r\n\r\n%s", met, ruta, cuerpo ? strlen(cuerpo) : 0, cuerpo ? cuerpo : "");
    if (!connect(s, (void *)&d, sizeof d) && send(s, b.p, b.n, MSG_NOSIGNAL) == (ssize_t)b.n && (r = malloc(cap + 1))) {
        ssize_t k; while (n < cap && s_boot() < fin && (k = recv(s, r + n, cap - n, 0)) > 0) n += (size_t)k;
        r[n] = 0; char *c = strstr(r, "\r\n\r\n");
        if (c && sscanf(r, "HTTP/%*s %d", &cod) == 1 && sale) *sale = strdup(c + 4);
    }
    free(r); free(b.p); close(s); return cod;
}
static void url(Buf *b, const char *s) { for (; *s; s++) { unsigned char c = (unsigned char)*s; if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')) buf_f(b, "%c", c); else buf_f(b, "%%%02X", c); } }

static void publica_media(const char *ti, const char *ar, int playing, double pos, double dur, char *texto, size_t max) {
    static char antes[700]; static double cuando;
    if (!ti || !*ti) {
        if (*antes || !cuando) { *antes = 0; cuando = 1; decir("", "{\"media\":{\"ok\":false}}"); }
        return;
    }
    char tt[160], aa[160]; snprintf(tt, sizeof tt, "%.150s", ti); snprintf(aa, sizeof aa, "%.150s", ar ? ar : "");
    for (char *q = tt; q; q = q == tt ? aa : NULL) { size_t k = strlen(q); while (k && k >= 149 && ((unsigned char)q[k - 1] & 0xC0) == 0x80) q[--k] = 0; if (k >= 148 && (unsigned char)q[k - 1] >= 0xC0) q[k - 1] = 0; }
    Buf b = { 0 };
    buf_f(&b, "{\"media\":{\"ok\":true,\"playing\":%s,\"title\":", playing ? "true" : "false"); buf_q(&b, tt); buf_f(&b, ",\"artist\":"); buf_q(&b, aa);
    if (texto) snprintf(texto, max, "%s, de %s", tt, *aa ? aa : "artista desconocido");
    size_t fijo = b.n; int igual = !strncmp(antes, b.p, fijo < sizeof antes ? fijo : sizeof antes - 1) && strlen(antes) == fijo; double ah = s_boot();
    if (fijo < sizeof antes) memcpy(antes, b.p, fijo + 1);
    if (!igual || ah - cuando > 10) { cuando = ah; buf_f(&b, ",\"pos\":%.1f,\"dur\":%.1f}}", pos, dur); decir("", b.p); }
    free(b.p);
}

/* Lo que suena, para la pantalla «Multimedia». Devuelve -1 sin sesión, 0 en pausa/parado y 1 sonando.
 * Si es_bt != NULL, pone 1 cuando la fuente activa mostrada es Bluetooth. */
static int mira(char *texto, size_t max, int *es_bt) {
    if (texto) *texto = 0;
    if (es_bt) *es_bt = 0;
    BtEst b; pthread_mutex_lock(&cerrojo); b = bt_est; pthread_mutex_unlock(&cerrojo);
    char *r = NULL; int c = http("GET", "/status", NULL, &r, 3), e_sp = -1;
    Json *j = c == 200 && r ? json_parse(r) : NULL; const Json *t = json_get(j, "track"); const char *ti = json_str(t, "name", "");
    if (j) e_sp = !json_bool(j, "stopped", 1) && !json_bool(j, "paused", 1);

    int f_bt = atomic_load(&fuente_act) == F_BT;
    int bt_play = b.conectado && (b.sonando || b.audible);
    int usa_bt = b.conectado && (bt_play || (e_sp != 1 && (f_bt || b.pausa || *b.titulo || e_sp < 0)));

    if (usa_bt) {
        const char *bt_ti = *b.titulo ? b.titulo : (*b.dispositivo ? b.dispositivo : "Bluetooth");
        const char *bt_ar = *b.artista ? b.artista : (*b.titulo ? (*b.dispositivo ? b.dispositivo : "Bluetooth") : "Bluetooth");
        publica_media(bt_ti, bt_ar, bt_play, b.pos, b.dur, texto, max);
        if (texto && !*b.titulo) snprintf(texto, max, "audio por Bluetooth desde %s", *b.dispositivo ? b.dispositivo : "tu teléfono");
        if (es_bt) *es_bt = 1;
        json_free(j); free(r);
        return bt_play ? 1 : 0;
    }

    if (*ti && !json_bool(j, "stopped", 1)) {
        const Json *a = json_get(t, "artist_names"); a = a && a->t == 'a' ? a->kid : NULL; const char *ar = a && a->t == 's' ? a->s : "";
        publica_media(ti, ar, e_sp == 1, json_num(t, "position", 0) / 1000, json_num(t, "duration", 0) / 1000, texto, max);
    } else {
        publica_media(NULL, NULL, 0, 0, 0, NULL, 0);
    }
    json_free(j); free(r);
    return e_sp;
}

static void contesta(int n, int ok, const char *t) { if (!n) return; Buf b = { 0 }; buf_f(&b, "{\"n\":%d,\"ok\":%s,\"texto\":", n, ok ? "true" : "false"); buf_q(&b, t); buf_f(&b, "}"); decir("resultado ", b.p); free(b.p); }
static const char SIN[] = "Spotify aún no está conectado: en el teléfono, con el mismo Wi-Fi, abre Spotify, toca el icono de dispositivos y elige Rory Echo. Hace falta Spotify Premium.";
static int pon(const char *tipo, const char *busca, int pausada, char *txt, size_t max) { /* busca, y toca el primer resultado */
    static const struct { const char *t, *r; } R[] = { { "cancion", "tracks" }, { "artista", "artists" }, { "album", "albums" }, { "lista", "playlists" } }; const char *donde = "tracks";
    for (int i = 0; i < 4; i++) if (!strcmp(tipo, R[i].t)) donde = R[i].r;
    Buf b = { 0 }; char *r; buf_f(&b, "/search/%s?limit=1&q=", donde); url(&b, busca); int c = http("GET", b.p, NULL, &r, 5); b.n = 0;
    Json *j = c == 200 && r ? json_parse(r) : NULL; const Json *i = json_get(j, "items"); i = i && i->t == 'a' ? i->kid : NULL; const char *u = json_str(i, "uri", ""); int bien = 0;
    if (c == 204) snprintf(txt, max, "%s", SIN);
    else if (c != 200) { di("la búsqueda contestó %d", c); snprintf(txt, max, "Spotify no contestó a la búsqueda. La música se puede poner desde la app de Spotify."); }
    else if (strncmp(u, "spotify:", 8)) snprintf(txt, max, "no se encontró en Spotify");
    else { buf_f(&b, "{\"uri\":"); buf_q(&b, u); buf_f(&b, ",\"paused\":%s}", pausada ? "true" : "false"); c = http("POST", "/player/play", b.p, NULL, 7); bien = c == 200;
        if (bien) snprintf(txt, max, "empezará a sonar al terminar de hablar: %.120s", json_str(i, "name", busca)); else { di("reproducir contestó %d", c); snprintf(txt, max, "%s", c == 204 ? SIN : "Spotify no pudo reproducirlo"); } }
    json_free(j); free(r); free(b.p); return bien;
}

static void *api(void *x) {
    (void)x; int callada = 0, mia_sp = 0, mia_bt = 0; double prox = 0, visto = 0;
    for (;;) {
        Orden o = { 0 }; pthread_mutex_lock(&cerrojo);
        if (!ncola) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); t.tv_sec += 1; pthread_cond_timedwait(&aviso, &cerrojo, &t); }
        if (ncola) { o = cola[0]; memmove(cola, cola + 1, (size_t)--ncola * sizeof *cola); } pthread_mutex_unlock(&cerrojo);
        if (!*o.que) {
            double a = s_boot();
            if (a >= prox) { int bt = 0, e = mira(NULL, 0, &bt); if (e >= 0) visto = a; prox = a + (e == 1 || atomic_load(&suena_ya) ? 2 : visto && a - visto < 600 ? 4 : 10); }
            continue;
        }
        if (!strcmp(o.que, "pausa_sp")) { http("POST", "/player/pause", NULL, NULL, 3); continue; }
        if (!strcmp(o.que, "calla")) {
            if (!callada) {
                BtEst b; pthread_mutex_lock(&cerrojo); b = bt_est; pthread_mutex_unlock(&cerrojo);
                int bt = 0, e = mira(NULL, 0, &bt);
                if (!bt && e == 1) { mia_sp = 1; http("POST", "/player/pause", NULL, NULL, 3); }
                if (b.conectado && (b.sonando || b.audible)) { mia_bt = 1; a_bt("pause"); }
            }
            callada = 1; continue;
        }
        if (!strcmp(o.que, "habla")) {
            callada = 0;
            if (mia_sp) http("POST", "/player/resume", NULL, NULL, 5);
            if (mia_bt) a_bt("play");
            mia_sp = mia_bt = 0; prox = 0; continue;
        }
        if (!strcmp(o.que, "estado")) { prox = 0; continue; }

        BtEst b; pthread_mutex_lock(&cerrojo); b = bt_est; pthread_mutex_unlock(&cerrojo);
        if (!strcmp(o.que, "bluetooth_emparejar")) {
            if (!b.listo) contesta(o.n, 0, "Bluetooth no está disponible en este aparato.");
            else { a_bt("emparejar"); contesta(o.n, 1, "Bluetooth visible durante tres minutos. En tu teléfono busca Rory Echo y conéctate."); }
            continue;
        }
        if (!strcmp(o.que, "bluetooth_desconectar")) {
            if (!b.conectado) contesta(o.n, 0, "No hay ningún teléfono conectado por Bluetooth.");
            else { mia_bt = 0; a_bt("desconectar"); contesta(o.n, 1, "Bluetooth desconectado."); }
            continue;
        }
        if (!strcmp(o.que, "bluetooth_estado")) {
            char t[220];
            if (!b.listo) snprintf(t, sizeof t, "Bluetooth no está disponible en este aparato.");
            else if (b.conectado) snprintf(t, sizeof t, "Bluetooth conectado a %.120s.", *b.dispositivo ? b.dispositivo : "un teléfono");
            else if (b.emparejando) snprintf(t, sizeof t, "Bluetooth visible para emparejar como Rory Echo.");
            else snprintf(t, sizeof t, "Bluetooth encendido, sin ningún teléfono conectado.");
            contesta(o.n, b.listo, t);
            continue;
        }

        char t[340] = ""; int bt = 0, e = mira(t, sizeof t, &bt), ok = 0; const char *di_ = NULL, *r = NULL;
        if (!strcmp(o.que, "que_suena")) { ok = e >= 0 && *t; di_ = ok ? t : e < 0 ? SIN : "no suena nada"; }
        else if (!strcmp(o.que, "poner")) {
            if (b.conectado && (b.sonando || b.audible)) { mia_bt = 0; a_bt("pause"); }
            if ((ok = pon(o.tipo, o.busca, callada, t, sizeof t))) mia_sp = callada;
            di_ = t;
        } else if (bt) {
            if (!strcmp(o.que, "toggle") || !strcmp(o.que, "pausar") || !strcmp(o.que, "seguir")) {
                int para = !strcmp(o.que, "pausar") || (!strcmp(o.que, "toggle") && e == 1);
                if (para) { mia_bt = 0; a_bt("pause"); ok = 1; }
                else if (callada) { mia_bt = 1; ok = 1; }
                else { a_bt("play"); ok = 1; }
            } else if (!strcmp(o.que, "siguiente")) {
                a_bt("next"); ok = 1; if (callada) { a_bt("pause"); mia_bt = 1; }
            } else if (!strcmp(o.que, "anterior")) {
                a_bt("prev"); ok = 1; if (callada) { a_bt("pause"); mia_bt = 1; }
            } else di_ = "orden no válida";
        } else if (e < 0) di_ = SIN;
        else if (!strcmp(o.que, "toggle") || !strcmp(o.que, "pausar") || !strcmp(o.que, "seguir")) {
            int para = !strcmp(o.que, "pausar") || (!strcmp(o.que, "toggle") && e == 1);
            if (para) { mia_sp = 0; ok = e == 0 || http("POST", "/player/pause", NULL, NULL, 4) == 200; }
            else if (callada) mia_sp = ok = 1; else ok = e == 1 || http("POST", "/player/resume", NULL, NULL, 5) == 200;
        } else if (!strcmp(o.que, "siguiente")) r = "/player/next";
        else if (!strcmp(o.que, "anterior")) r = "/player/prev";
        else di_ = "orden no válida";
        if (r) { ok = http("POST", r, "{}", NULL, 5) == 200; if (ok && callada) { http("POST", "/player/pause", NULL, NULL, 3); mia_sp = 1; } }
        contesta(o.n, ok, di_ ? di_ : ok ? "hecho" : "Spotify no respondió"); prox = s_boot() + .4;
    }
    return NULL;
}

/* ---------- go-librespot y rory-bt ---------- */
static pid_t hijo; static double nacio, otra; static int fallos; static char tubo[340];
static int configura(void) {
    char c[1600]; const char *n = eq_env("MUSICA_NOMBRE", "Rory Echo");
    int k = snprintf(c, sizeof c, "log_level: warn\nlog_disable_timestamp: true\ndevice_name: \"%s\"\ndevice_type: speaker\naudio_backend: pipe\naudio_output_pipe: \"%s\"\naudio_output_pipe_format: s16le\nbitrate: 160\ninitial_volume: 100\n"
        "zeroconf_enabled: true\nzeroconf_port: %d\nzeroconf_backend: builtin\naccesspoint_ports: [443, 80, 4070]\ncredentials:\n  type: zeroconf\n  zeroconf:\n    persist_credentials: true\nserver:\n  enabled: true\n  address: 127.0.0.1\n  port: %d\ncache:\n  enabled: false\nsearch:\n  enabled: true\n", n, tubo, PUERTO_CONNECT, API);
    char *v = cargar("config.yml", 4096); int igual = v && !strcmp(v, c); free(v); return igual ? 0 : guardar("config.yml", c, (size_t)k);
}
static void lanza(void) {
    const char *p = eq_env("MUSICA_PROGRAMA", "/usr/bin/go-librespot"); nacio = s_boot(); pid_t yo = getpid(); hijo = fork();
    if (!hijo) {
        prctl(PR_SET_PDEATHSIG, SIGKILL); if (getppid() != yo) _exit(1); signal(SIGPIPE, SIG_DFL); for (int i = 3; i < 96; i++) close(i);
        char h[340], x[340]; snprintf(h, sizeof h, "HOME=%s", casa); snprintf(x, sizeof x, "XDG_CONFIG_HOME=%s", casa);
        char *env[] = { "PATH=/usr/bin:/bin", h, x, "GOMEMLIMIT=72MiB", "GOMAXPROCS=2", NULL }; execle(p, "go-librespot", "--config_dir", casa, (char *)NULL, env); fprintf(stderr, "musica: %s: %s\n", p, strerror(errno)); _exit(127);
    }
    if (hijo < 0) { hijo = 0; otra = nacio + 10; }
}
static const char *prog_bt(void) {
    const char *p = getenv("MUSICA_BT_PROGRAMA");
    if (p) return *p ? p : NULL;
    if (getenv("MUSICA_PRUEBA")) return NULL;
    return access("/usr/bin/rory-bt", X_OK) == 0 ? "/usr/bin/rory-bt" : NULL;
}
static void cierra_bt_fds(void) {
    pthread_mutex_lock(&cerrojo);
    if (bt_so >= 0) { close(bt_so); bt_so = -1; }
    bt_est.listo = bt_est.emparejando = bt_est.conectado = bt_est.sonando = bt_est.audible = bt_est.pausa = 0;
    snprintf(bt_est.raw, sizeof bt_est.raw, "{\"listo\":false}");
    pthread_mutex_unlock(&cerrojo);
    if (bt_pcm >= 0) { close(bt_pcm); bt_pcm = -1; }
}
static void lanza_bt(void) {
    const char *p = prog_bt(); if (!p) return;
    int cs[2], bp[2];
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, cs)) { otra_bt = s_boot() + 10; return; }
    if (pipe2(bp, O_CLOEXEC | O_NONBLOCK)) { close(cs[0]); close(cs[1]); otra_bt = s_boot() + 10; return; }
    fcntl(bp[0], F_SETPIPE_SZ, 32768);
    nacio_bt = s_boot(); pid_t yo = getpid(); hijo_bt = fork();
    if (!hijo_bt) {
        prctl(PR_SET_PDEATHSIG, SIGKILL); if (getppid() != yo) _exit(1); signal(SIGPIPE, SIG_DFL);
        int a = fcntl(cs[1], F_DUPFD_CLOEXEC, 80), b = fcntl(bp[1], F_DUPFD_CLOEXEC, 80);
        if (a < 0 || b < 0 || dup2(a, 3) < 0 || dup2(b, 4) < 0) _exit(126);
        for (int i = 5; i < 96; i++) close(i);
        char nom[120], dbus[260];
        snprintf(nom, sizeof nom, "MUSICA_NOMBRE=%s", eq_env("MUSICA_NOMBRE", "Rory Echo"));
        const char *bd = getenv("BT_DBUS");
        if (bd && *bd) snprintf(dbus, sizeof dbus, "BT_DBUS=%s", bd);
        char *env[] = { "PATH=/usr/bin:/bin", nom, (bd && *bd) ? dbus : NULL, NULL };
        execle(p, "rory-bt", (char *)NULL, env);
        fprintf(stderr, "musica: %s: %s\n", p, strerror(errno)); _exit(127);
    }
    close(cs[1]); close(bp[1]);
    if (hijo_bt < 0) { close(cs[0]); close(bp[0]); hijo_bt = 0; otra_bt = nacio_bt + 10; return; }
    pthread_mutex_lock(&cerrojo); bt_so = cs[0]; pthread_mutex_unlock(&cerrojo);
    bt_pcm = bp[0];
}
static int hay_red(void) {
    char l[200]; int si = 0; if (getenv("MUSICA_PRUEBA")) return 1; FILE *f = fopen("/proc/net/route", "re"); if (!f) return 1; unsigned long d; while (fgets(l, sizeof l, f)) if (sscanf(l, "%*s %lx", &d) == 1 && !d) si = 1; fclose(f); return si;
}
static void cuida(double t) {
    int st;
    if (hijo && waitpid(hijo, &st, WNOHANG) == hijo) { hijo = 0; fallos = t - nacio > 120 ? 1 : fallos + 1; otra = t + (fallos > 8 ? 60 : fallos > 2 ? 15 : 3); di("go-librespot terminó (%d); se vuelve a abrir en %.0f s", WIFEXITED(st) ? WEXITSTATUS(st) : -WTERMSIG(st), otra - t); encola_simple("estado"); }
    if (!hijo && t >= otra) { if (hay_red()) lanza(); else otra = t + 2; }
    if (hijo_bt && waitpid(hijo_bt, &st, WNOHANG) == hijo_bt) {
        hijo_bt = 0; cierra_bt_fds();
        fallos_bt = t - nacio_bt > 120 ? 1 : fallos_bt + 1;
        otra_bt = t + (fallos_bt > 8 ? 60 : fallos_bt > 2 ? 15 : 3);
        di("rory-bt terminó (%d); se vuelve a abrir en %.0f s", WIFEXITED(st) ? WEXITSTATUS(st) : -WTERMSIG(st), otra_bt - t);
        decir("bt_estado ", "{\"listo\":false}");
        encola_simple("estado");
    }
    if (!hijo_bt && t >= otra_bt && prog_bt()) lanza_bt();
}

static void lee_bt_ctrl(void) {
    char m[2600];
    for (;;) {
        ssize_t n = recv(bt_so, m, sizeof m - 1, MSG_DONTWAIT);
        if (n < 0) { if (errno == EAGAIN || errno == EINTR) return; cierra_bt_fds(); return; }
        if (n == 0) { cierra_bt_fds(); return; }
        m[n] = 0;
        if (strncmp(m, "bt_estado {", 11)) continue;
        Json *j = json_parse(m + 10);
        if (!j) continue;
        pthread_mutex_lock(&cerrojo);
        bt_est.listo = json_bool(j, "listo", 0);
        bt_est.emparejando = json_bool(j, "emparejando", 0);
        bt_est.restante = (int)json_num(j, "restante", 0);
        bt_est.conectado = json_bool(j, "conectado", 0);
        bt_est.sonando = json_bool(j, "sonando", 0);
        bt_est.audible = json_bool(j, "audible", 0);
        bt_est.pausa = json_bool(j, "pausa", 0);
        int nr = (int)json_num(j, "rate", 48000);
        bt_est.rate = nr == 44100 ? 44100 : 48000;
        snprintf(bt_est.dispositivo, sizeof bt_est.dispositivo, "%s", json_str(j, "dispositivo", ""));
        snprintf(bt_est.mac, sizeof bt_est.mac, "%s", json_str(j, "mac", ""));
        snprintf(bt_est.titulo, sizeof bt_est.titulo, "%s", json_str(j, "titulo", ""));
        snprintf(bt_est.artista, sizeof bt_est.artista, "%s", json_str(j, "artista", ""));
        bt_est.pos = json_num(j, "pos", 0);
        bt_est.dur = json_num(j, "dur", 0);
        snprintf(bt_est.raw, sizeof bt_est.raw, "%.2399s", m + 10);
        pthread_mutex_unlock(&cerrojo);
        json_free(j);
        decir("bt_estado ", m + 10);
        encola_simple("estado");
    }
}

/* ---------- sonido y rory-hw ---------- */
static Alt alt = { .fd = -1, .retener = -1 }; static int volumen = 40, voz, alarma; static double pedido, no_antes, vacio;
static void suelta(int esperar) { if (alt.fd < 0) return; alt_cerrar(&alt, esperar); vacio = 0; atomic_store(&suena_ya, 0); decir("altavoz 0", ""); }
static void silencia(int *q, int si) { int a = voz || alarma; *q = si; if (a == (voz || alarma)) return; if (!a) { suelta(0); encola_simple("calla"); } else encola_simple("habla"); }

static int mac_valida(const char *s) {
    if (strlen(s) != 17) return 0;
    for (int i = 0; i < 17; i++) {
        if (i % 3 == 2) { if (s[i] != ':') return 0; }
        else if (!isxdigit((unsigned char)s[i])) return 0;
    }
    return 1;
}

static void orden(const char *s) {
    Json *j = json_parse(s); if (!j) return; Orden o = { .n = (int)json_num(j, "n", 0) }; snprintf(o.que, sizeof o.que, "%s", json_str(j, "accion", "")); snprintf(o.tipo, sizeof o.tipo, "%s", json_str(j, "tipo", "")); snprintf(o.busca, sizeof o.busca, "%s", json_str(j, "busca", "")); json_free(j);
    static const char *const V[] = { "poner", "pausar", "seguir", "siguiente", "anterior", "que_suena", "bluetooth_emparejar", "bluetooth_desconectar", "bluetooth_estado" };
    int v = 0; for (size_t i = 0; i < sizeof V / sizeof *V; i++) v |= !strcmp(o.que, V[i]);
    if (!v || (!strcmp(o.que, "poner") && !*o.busca)) contesta(o.n, 0, "falta decir qué poner"); else encola(&o);
}

static int de_hw(void) { /* 0: rory-hw ya no está */
    static char m[6100]; char c[CMSG_SPACE(sizeof(int))];
    for (;;) {
        struct iovec v = { m, sizeof m - 1 }; struct msghdr h = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = c, .msg_controllen = sizeof c }; int fd = -1, x; ssize_t k = recvmsg(HW, &h, MSG_DONTWAIT | MSG_CMSG_CLOEXEC);
        if (k < 0) return errno == EAGAIN || errno == EINTR; if (!k) return 0; m[k] = 0;
        struct cmsghdr *q = CMSG_FIRSTHDR(&h); if (q && q->cmsg_level == SOL_SOCKET && q->cmsg_type == SCM_RIGHTS) memcpy(&fd, CMSG_DATA(q), sizeof fd);
        if (!strcmp(m, "nav_sonido") && fd >= 0) { if (nav_oye >= 0) close(nav_oye); nav_oye = fd; fd = -1; }
        else if (!strcmp(m, "altavoz") && fd >= 0) { pedido = 0; if (voz || alarma || alt.fd >= 0) { close(fd); decir("altavoz 0", ""); } else { if (getenv("MUSICA_PRUEBA")) { memset(&alt, 0, sizeof alt); alt.retener = -1; alt.fd = fd; alt.archivo = 1; } else alt_desde(&alt, fd); atomic_store(&suena_ya, 1); } fd = -1; }
        else if (!strcmp(m, "altavoz no")) { pedido = 0; no_antes = s_boot() + .3; }
        else if (!strcmp(m, "suelta")) { if (alt.fd < 0) decir("altavoz 0", ""); else suelta(0); no_antes = s_boot() + .5; }
        else if (sscanf(m, "volumen %d", &x) == 1 && x >= 0 && x <= 100) volumen = x;
        else if (!strcmp(m, "voz 1") || !strcmp(m, "voz 0")) silencia(&voz, m[4] == '1');
        else if (!strcmp(m, "alarma 1") || !strcmp(m, "alarma 0")) silencia(&alarma, m[7] == '1');
        else if (!strncmp(m, "musica {", 8)) orden(m + 7);
        else if (!strcmp(m, "media prev")) encola_simple("anterior");
        else if (!strcmp(m, "media next")) encola_simple("siguiente");
        else if (!strcmp(m, "media toggle")) encola_simple("toggle");
        else if (!strcmp(m, "bt emparejar")) a_bt("emparejar");
        else if (!strcmp(m, "bt cerrar")) a_bt("cerrar_emparejar");
        else if (!strcmp(m, "bt desconectar")) a_bt("desconectar");
        else if (!strncmp(m, "bt olvidar ", 11) && mac_valida(m + 11)) { char o[40]; snprintf(o, sizeof o, "olvidar %.17s", m + 11); a_bt(o); }
        else if (!strcmp(m, "bt estado")) {
            char raw[2400]; pthread_mutex_lock(&cerrojo); snprintf(raw, sizeof raw, "%s", bt_est.raw); pthread_mutex_unlock(&cerrojo);
            decir("bt_estado ", raw);
        }
        if (fd >= 0) close(fd);
    }
}

static void nav_cierra(void) { if (nav_pcm >= 0) close(nav_pcm); nav_pcm = -1; }
static void nav_acepta(void) { int q = accept4(nav_oye, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK); if (q < 0) return; nav_cierra(); int t = 16384; setsockopt(q, SOL_SOCKET, SO_RCVBUF, &t, sizeof t); nav_pcm = q; }
static void lee_tubo(int f, int es_bt) { /* es_bt: la fuente, F_* */
    static unsigned char s[3][16384]; static size_t resto[3];
    int calla = voz || alarma;
    size_t tope = calla ? ANILLO - 1 : LLENO;
    for (int v = 0; v < 8; v++) {
        if (hay >= tope && !calla) return;
        ssize_t n = read(f, s[es_bt] + resto[es_bt], sizeof s[es_bt] - resto[es_bt]);
        if (es_bt == F_NAV && (!n || (n < 0 && errno != EAGAIN && errno != EINTR))) { nav_cierra(); resto[F_NAV] = 0; return; }
        if (n <= 0) return;
        if (es_bt == F_NAV) nav_ult = s_boot();
        size_t t = resto[es_bt] + (size_t)n, k = t / 4;
        if (!calla && k > 0) {
            int f_act = atomic_load(&fuente_act);
            int nr = 44100;
            if (es_bt == F_NAV) nr = 48000;
            else if (es_bt) { pthread_mutex_lock(&cerrojo); nr = bt_est.rate; pthread_mutex_unlock(&cerrojo); }
            if (f_act != es_bt || rate_actual != nr) {
                if (f_act != es_bt) {
                    if (es_bt != F_SPOTIFY) encola_simple("pausa_sp");
                    if (es_bt != F_BT) a_bt("pause");
                    if (f_act == F_NAV && s_boot() - nav_ult < 1) decir("nav pausa", "");
                    atomic_store(&fuente_act, es_bt);
                    encola_simple("estado");
                }
                anillo_limpia();
                rate_actual = nr;
            }
            for (size_t i = 0; i < k && hay < ANILLO - 1; i++) {
                memcpy(anillo[(ini + hay) % ANILLO], s[es_bt] + i * 4, 4);
                hay++;
            }
        }
        resto[es_bt] = t % 4;
        memmove(s[es_bt], s[es_bt] + k * 4, resto[es_bt]);
    }
}

static volatile sig_atomic_t basta; static void para(int s) { (void)s; basta = 1; }
int main(void) {
    servicio(); signal(SIGTERM, para); signal(SIGINT, para); filtro_prepara(); snprintf(tubo, sizeof tubo, "%s/sonido", casa);
    struct stat st; if (lstat(tubo, &st) || !S_ISFIFO(st.st_mode)) { unlink(tubo); if (mkfifo(tubo, 0600)) { di("tubería: %s", strerror(errno)); return 1; } }
    int f = open(tubo, O_RDWR | O_NONBLOCK | O_CLOEXEC); if (f < 0) { di("tubería: %s", strerror(errno)); return 1; } fcntl(f, F_SETPIPE_SZ, 32768);
    if (configura()) di("no se pudo guardar la configuración: %s", strerror(errno));
    pthread_condattr_t ca; pthread_condattr_init(&ca); pthread_condattr_setclock(&ca, CLOCK_MONOTONIC); pthread_cond_init(&aviso, &ca); pthread_attr_t at; pthread_attr_init(&at); pthread_attr_setstacksize(&at, 256 * 1024);
    pthread_t h; if (pthread_create(&h, &at, api, NULL)) { di("hilo: %s", strerror(errno)); return 1; } di("en marcha");
    int16_t e[ALT_PERIODO * 2]; int pend = 0;
    while (!basta) {
        double t = s_boot(); cuida(t); int calla = voz || alarma;
        int bs; pthread_mutex_lock(&cerrojo); bs = bt_so; pthread_mutex_unlock(&cerrojo);
        int leer_audio = hay < LLENO || calla;
        struct pollfd p[6] = {
            { HW, POLLIN, 0 },
            { leer_audio ? f : -1, POLLIN, 0 },
            { bs, POLLIN, 0 },
            { leer_audio && bt_pcm >= 0 ? bt_pcm : -1, POLLIN, 0 },
            { nav_oye, POLLIN, 0 },
            { leer_audio ? nav_pcm : -1, POLLIN, 0 },
        };
        if (poll(p, 6, alt.fd >= 0 ? 8 : hay >= LLENO / 2 && !calla ? 50 : 500) < 0 && errno != EINTR) return 1;
        if (p[0].revents && !de_hw()) break;
        if (p[2].revents && bs >= 0) lee_bt_ctrl();
        if (p[1].revents) lee_tubo(f, F_SPOTIFY);
        if (p[3].revents && bt_pcm >= 0) lee_tubo(bt_pcm, F_BT);
        if (p[5].revents && nav_pcm >= 0) lee_tubo(nav_pcm, F_NAV);
        if (p[4].revents) nav_acepta();
        t = s_boot(); calla = voz || alarma;
        if (alt.fd < 0) {
            pend = 0;
            size_t min_ini = rate_actual == 48000 ? ALT_PERIODO : COEF * 2;
            if (!calla && hay >= min_ini && t >= no_antes && (!pedido || t - pedido > 1)) {
                if (hay >= LLENO / 2 || (vacio && t - vacio > .5)) { pedido = t; vacio = 0; decir("altavoz", ""); }
                else if (!vacio) vacio = t;
            }
            continue;
        }
        double g = volumen ? curva_volumen(volumen) * 2 : 0;
        for (int v = 0; v < 6; v++) {
            if (!pend) { int algo = saca(e, g > 1 ? 1 : g); if (algo) vacio = 0; else if (!vacio) vacio = t; pend = 1; }
            int r = alt_escribir(&alt, e); if (r < 0) { di("altavoz: %s", strerror(errno)); suelta(0); no_antes = t + 1; break; } if (!r) break; pend = 0; if (alt.archivo) break;
        }
        if (alt.fd >= 0 && vacio && t - vacio > 1.5) suelta(0);
    }
    if (hijo) { kill(hijo, SIGTERM); for (int i = 0; i < 20 && waitpid(hijo, NULL, WNOHANG) == 0; i++) usleep(100000); }
    if (hijo_bt) { kill(hijo_bt, SIGTERM); for (int i = 0; i < 20 && waitpid(hijo_bt, NULL, WNOHANG) == 0; i++) usleep(100000); }
    cierra_bt_fds();
    if (alt.fd >= 0) alt_cerrar(&alt, 0);
    return 0;
}
