/* Pantalla de recuperación. Programa aparte y pequeño: no lee el diseño, ni la red, ni nada que haya podido estropear Rory Home.
 * Se maneja con el dedo o con los botones: + cambia de opción, − la acepta manteniendo la confirmación. */
#define _GNU_SOURCE
#include "engine/gfx.h"
#include "engine/rory.h"
#include "device/fb.h"
#include "tactil.h"
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
enum { HW = 3, TACTO = 5, N = 5 };
static const struct { const char *t, *d, *o; } OP[N] = {
    { "Volver a Rory Home", "Abre de nuevo la interfaz", "rory" }, { "Reiniciar el aparato", "Tarda alrededor de un minuto", "reiniciar" },
    { "Volver a TECHO5", "Arranca la otra ranura, si está en buen estado", "volver" }, { "Abrir la consola USB", "Para diagnóstico, hasta el próximo reinicio", "consola" }, { "Apagar", "Para encenderlo, vuelve a conectar la corriente", "apagar" } };
static int sel, conf = -1, sucia = 1, abajo = -1; static double conf_t, ahora; static char motivo[200], estado[200]; static volatile sig_atomic_t fin;
static void on_term(int s) { (void)s; fin = 1; }
static double ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }
static void di(const char *s) { if (send(HW, s, strlen(s), MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) fin = 2; }
static void elige(int i) {
    sucia = 1; sel = i;
    if (i && conf != i) { conf = i; conf_t = ahora; return; } /* todo menos volver pide confirmación */
    conf = -1; char b[40]; snprintf(b, sizeof b, "elige %s", OP[i].o); di(b);
}
static int donde(float x, float y) { for (int i = 0; i < N; i++) if (x >= 400 && x < 928 && y >= 28 + i * 86 && y < 28 + i * 86 + 76) return i; return -1; }
static void toque(int t, float x, float y) { if (!t) { abajo = donde(x, y); if (abajo >= 0) sel = abajo; sucia = 1; } else if (t == 2) { int i = donde(x, y); if (i >= 0 && i == abajo) elige(i); abajo = -1; sucia = 1; } else if (t == 3) abajo = -1; }
static void estado_lee(void) { /* lo prepara el sistema en un archivo público, sin datos privados */
    FILE *f = fopen("/run/rory/estado", "re"); size_t n = f ? fread(estado, 1, sizeof estado - 1, f) : 0; if (f) fclose(f); estado[n] = 0; for (char *p = estado; *p; p++) if ((unsigned char)*p < 32 && *p != '\n') *p = ' ';
}
static void parrafo(Gfx *g, const char *s, float y, uint32_t c) { int o[8], l[8], n = g_wrap(g, s, F_ADWAITA, 400, 16, 330, o, l, 8); for (int i = 0; i < n; i++) { char b[200]; snprintf(b, sizeof b, "%.*s", l[i], s + o[i]); g_text(g, 32, y + (float)i * 24, A_LEFT, b, F_ADWAITA, 400, 16, c); } }
static void pinta(Gfx *g) {
    g_rrect(g, 0, 0, 960, 480, 0, 0xff11141a); g_text(g, 32, 62, A_LEFT, "Recuperación", F_ADWAITA, 700, 30, 0xffffffff); g_text(g, 32, 92, A_LEFT, "Rory Home OS " RORY_VERSION, F_ADWAITA, 400, 16, 0xff9aa3b2);
    parrafo(g, motivo, 136, 0xffe9ecf3); float y = 226; char b[200]; snprintf(b, sizeof b, "%s", estado); char *q; for (char *p = strtok_r(b, "\n", &q); p && y < 340; p = strtok_r(NULL, "\n", &q), y += 24) g_text(g, 32, y, A_LEFT, p, F_ADWAITA, 400, 15, 0xff9aa3b2);
    parrafo(g, "Toca una opción, o usa volumen + para moverte y volumen − para aceptar.", 400, 0xff9aa3b2);
    for (int i = 0; i < N; i++) {
        float yy = 28 + (float)i * 86; int c = conf == i; g_rrect(g, 400, yy, 528, 76, 16, c ? 0xffc2410c : i == abajo ? 0xff374151 : 0xff1f2530); if (i == sel) g_stroke(g, 400, yy, 528, 76, 16, 2.5f, 0xff7aa2ff);
        g_text(g, 424, yy + 33, A_LEFT, c ? "Toca otra vez para confirmar" : OP[i].t, F_ADWAITA, 600, 20, 0xffffffff); g_text(g, 424, yy + 58, A_LEFT, c ? OP[i].t : OP[i].d, F_ADWAITA, 400, 15, 0xffc5ccd8);
    }
}
int main(void) {
    const char *as = getenv("RORY_ASSETS"); struct sigaction sa = { .sa_handler = on_term }; sigaction(SIGTERM, &sa, NULL); signal(SIGPIPE, SIG_IGN); setvbuf(stderr, NULL, _IOLBF, 0);
    Surf s = surf_new(960, 480); Gfx g = { .s = &s, .clip = { 0, 0, 960, 480 }, .alpha = 1, .glass = &s, .f = fonts_open(as ? as : "/usr/share/rory") };
    if (!s.px || !g.f || fb_open("fd:4")) return 1;
    int tacto = !tactil_iniciar(TACTO); double vivo = 0, lee = 0; fprintf(stderr, "recuperación en pantalla\n");
    while (!fin) {
        struct pollfd p[2] = { { HW, POLLIN, 0 }, { tacto ? TACTO : -1, POLLIN, 0 } }; if (poll(p, 2, sucia ? 0 : 500) < 0 && errno != EINTR) break;
        ahora = ms(); char b[260]; ssize_t n;
        if (p[0].revents) { while ((n = recv(HW, b, sizeof b - 1, MSG_DONTWAIT)) > 0) { b[n] = 0; if (!strncmp(b, "motivo ", 7) || !strncmp(b, "aviso ", 6)) { snprintf(motivo, sizeof motivo, "%s", strchr(b, ' ') + 1); sucia = 1; } else if (!strcmp(b, "tecla sube")) { sel = (sel + 1) % N; conf = -1; sucia = 1; } else if (!strcmp(b, "tecla baja")) elige(sel); } if (!n) break; }
        if (p[1].revents && tactil_leer(toque)) tacto = 0;
        if (conf >= 0 && ahora - conf_t > 6000) { conf = -1; sucia = 1; }
        if (ahora >= lee) { estado_lee(); sucia = 1; lee = ahora + 5000; }
        if (sucia) { sucia = 0; pinta(&g); if (fb_show(s.px, 0, RORY_H)) return 1; }
        if (ahora >= vivo) { di("vivo"); vivo = ahora + 2000; }
    }
    fb_close(); return fin == 1 ? 0 : 1;
}
