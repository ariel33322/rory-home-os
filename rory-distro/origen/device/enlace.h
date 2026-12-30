/* Enlace cifrado con las laptops registradas: TLS 1.3 con una clave propia por laptop (PSK-ECDHE).
 * Solo recibe avisos y devuelve «mostrado» y «leído». No hay mensajes para aprobar ni ejecutar nada. */
#ifndef ENLACE_H
#define ENLACE_H
#include "../engine/json.h"
#include <poll.h>
#include <stdint.h>
enum { ENL_FDS = 6, ENL_LAPS = 4, ENL_MSG = 16 * 1024 };
typedef struct {
    void (*laptops)(void);                                                          /* cambió la lista o quién está conectado */
    int (*mensaje)(const char *lap, const char *json);                              /* 0 si se entendió */
    void (*registro)(const char *estado, const char *codigo, const char *nombre);   /* estado: "", codigo, confirmar, guardando */
    int (*guardar)(const char *json, size_t n);                                     /* 0 si quedó escrito */
    void (*fallo)(uint32_t ip, double now);                                         /* alguien sin la clave */
} EnlOps;
int enl_iniciar(const char *json, const EnlOps *o); /* json: lo que se guardó, o NULL */
void enl_acepta(int fd, uint32_t ip, double now);   /* el descriptor pasa a ser del enlace */
int enl_fds(struct pollfd *p);
void enl_run(const struct pollfd *p, int n, double now);
void enl_enviar(const char *lap, const char *json);
void enl_quitar(const char *lap);                   /* olvida la clave y corta la conexión */
void enl_registro(const char *op, double now);      /* abrir, cancelar, permitir, rechazar */
void enl_lista(Buf *b);                             /* [{id,nombre,enlinea,ultima}], sin claves */
void enl_cerrar(void);
#endif
