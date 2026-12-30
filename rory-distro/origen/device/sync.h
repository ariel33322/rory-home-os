/* Servidor de sincronización: el mismo protocolo que studio/rory_studio/sync.py. */
#ifndef SYNC_H
#define SYNC_H
#include <poll.h>
#include <stddef.h>
#include <stdint.h>
enum { SYNC_FDS = 9, WALL_BYTES = 960 * 480 * 4 };
typedef struct {
    const char *(*config)(void);                        /* JSON actual */
    int (*put_config)(const char *json, const char *ip); /* 0 si se aceptó */
    int (*put_wallpaper)(const void *px);                /* 0 si se aceptó */
    const char *(*notices)(void);                        /* avisos: ajustes y nombres de las laptops, sin claves */
    int (*put_notices)(const char *json);                /* 0 si se aceptó */
    void (*tls)(int fd, uint32_t ip, double now);        /* conexión cifrada de una laptop: se queda con el descriptor */
} SyncOps;
int sync_start(int port, const char *key, const SyncOps *ops);
int sync_fds(struct pollfd *p);          /* rellena hasta SYNC_FDS y dice cuántos */
void sync_run(const struct pollfd *p, int n, double now);
void sync_fallo(uint32_t ip, double now); /* cuenta un intento con mala clave; diez por minuto bloquean la dirección */
void key_new(char out[20]);              /* XXXX-XXXX-XXXX-XXXX */
int key_ok(const char *k);
#endif
