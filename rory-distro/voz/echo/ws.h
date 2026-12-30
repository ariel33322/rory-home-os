/* ws: cliente WebSocket sobre TLS 1.3 (mbedTLS) sin bloquear, para Gemini Live. Un solo servidor, certificado comprobado. */
#ifndef WS_H
#define WS_H
#include <stddef.h>
typedef struct Ws Ws;
enum { WS_CONECTANDO, WS_ABIERTO, WS_CERRADO };
/* host y ruta fijos; cabecera: una línea extra («Nombre: valor») que no se registra nunca. ca: archivo PEM de autoridades. */
Ws *ws_abrir(const char *host, const char *ruta, const char *cabecera, const char *ca, char *err, size_t nerr);
int ws_fd(const Ws *w);                         /* para poll */
int ws_quiere_escribir(const Ws *w);            /* 1 si hay datos pendientes de salir */
int ws_avanza(Ws *w);                           /* tras poll: estado (WS_*). Lee lo que haya */
int ws_mensaje(Ws *w, char **m, size_t *n);     /* 1 y un mensaje completo (texto o binario) terminado en 0; el puntero vale hasta la siguiente llamada */
int ws_envia(Ws *w, const char *m, size_t n);   /* encola un mensaje de texto; -1 si la cola está llena (más de 1 MB) */
void ws_cierra(Ws *w);
const char *ws_error(const Ws *w);
#endif
