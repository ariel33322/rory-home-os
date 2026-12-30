/* Zonas horarias: un nombre de la base tzdata que existe en este aparato. Lo comprueban rory-panel, para avisar, y rory-hw, antes de usarlo. */
#ifndef ZONA_H
#define ZONA_H
#include <stdio.h>
#include <string.h>
enum { ZONA_MAX = 48 };
static inline int zona_vale(const char *dir, const char *z) {
    size_t n = strlen(z); char r[300], m[4] = ""; if (!n || n >= ZONA_MAX || *z == '/' || strspn(z, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_+-/") != n) return 0; /* sin puntos no se sale de la carpeta */
    if (snprintf(r, sizeof r, "%s/%s", dir, z) >= (int)sizeof r) return 0;
    FILE *f = fopen(r, "re"); if (!f) return 0;
    int ok = fread(m, 1, 4, f) == 4 && !memcmp(m, "TZif", 4); fclose(f); return ok;
}
#endif
