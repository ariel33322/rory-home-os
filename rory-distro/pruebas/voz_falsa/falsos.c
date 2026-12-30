/* Para p_voz_aparatos.py: servidor de Gemini (fd WS_FD, un mensaje por paquete), detector que siempre oye «Armidel» y micrófono desde un archivo. */
#define _GNU_SOURCE
#include "voz/echo/ws.h"
#include "voz/echo/mww.h"
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#define mic_desde mic_desde_real
#define alt_desde alt_desde_real
#include "voz/echo/audio.c"
#undef mic_desde
#undef alt_desde
int mic_desde(Mic *m, int fd) { memset(m, 0, sizeof *m); m->fd = fd; m->archivo = 1; m->canales = 1; m->bytes = 2; m->canal_eco = -1; m->t0 = ahora(); return 0; }
int alt_desde(Alt *a, int fd) { memset(a, 0, sizeof *a); a->retener = -1; a->fd = fd; a->archivo = 1; return 0; }
struct Ws { int fd; char b[70000]; }; struct Mww { int x; };
Ws *ws_abrir(const char *h, const char *r, const char *c, const char *ca, char *e, size_t n) { (void)ca; (void)e; (void)n; fprintf(stderr, "abre %s%s (%.16s)\n", h, r, c); Ws *w = calloc(1, sizeof *w); w->fd = atoi(getenv("WS_FD")); return w; }
int ws_fd(const Ws *w) { return w->fd; }
int ws_quiere_escribir(const Ws *w) { (void)w; return 0; }
int ws_avanza(Ws *w) { (void)w; return WS_ABIERTO; }
int ws_mensaje(Ws *w, char **m, size_t *n) { ssize_t k = recv(w->fd, w->b, sizeof w->b - 1, MSG_DONTWAIT); if (k <= 0) return 0; w->b[k] = 0; *m = w->b; *n = (size_t)k; return 1; }
int ws_envia(Ws *w, const char *m, size_t n) { return send(w->fd, m, n, MSG_NOSIGNAL) == (ssize_t)n ? 0 : -1; }
void ws_cierra(Ws *w) { free(w); }
const char *ws_error(const Ws *w) { (void)w; return ""; }
Mww *mww_abrir(const uint8_t *d, size_t n, char *e, size_t k) { (void)d; (void)n; (void)e; (void)k; return calloc(1, sizeof(Mww)); }
void mww_cerrar(Mww *m) { free(m); }
size_t mww_entrada(const Mww *m) { (void)m; return 120; }
int mww_paso(Mww *m, const int8_t *x, size_t n, int *p) { (void)m; (void)x; (void)n; *p = 255; return 0; }
const char *mww_error(const Mww *m) { (void)m; return ""; }
