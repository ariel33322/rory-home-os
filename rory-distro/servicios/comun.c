#define _GNU_SOURCE
#include "comun.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
char casa[300];
double s_boot(void) { struct timespec t; clock_gettime(CLOCK_BOOTTIME, &t); return t.tv_sec + t.tv_nsec / 1e9; }
double s_pared(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return t.tv_sec + t.tv_nsec / 1e9; }
void servicio(void) { const char *c = getenv("RORY_CASA"); setvbuf(stderr, NULL, _IOLBF, 0); signal(SIGPIPE, SIG_IGN); if (!c) { fprintf(stderr, "lo inicia rory-hw\n"); exit(2); } snprintf(casa, sizeof casa, "%s", c); }
int guardar(const char *n, const void *p, size_t k) {
    char a[400], t[400], v[400]; snprintf(a, sizeof a, "%s/%s", casa, n); snprintf(t, sizeof t, "%s/.%s.tmp", casa, n); snprintf(v, sizeof v, "%s/%s.antes", casa, n);
    int fd = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600), ok = fd >= 0; const char *q = p;
    while (ok && k) { ssize_t w = write(fd, q, k); if (w < 0 && errno == EINTR) continue; if (w <= 0) ok = 0; else { q += w; k -= (size_t)w; } }
    if (fd >= 0) { if (ok && fsync(fd)) ok = 0; if (close(fd)) ok = 0; }
    if (ok) { unlink(v); if (link(a, v) && errno != ENOENT) {} if (rename(t, a)) ok = 0; else if ((fd = open(casa, O_RDONLY | O_DIRECTORY | O_CLOEXEC)) >= 0) { fsync(fd); close(fd); } }
    if (!ok) { int e = errno; unlink(t); errno = e; }
    return ok ? 0 : -1;
}
char *cargar(const char *n, size_t max) {
    char a[400]; snprintf(a, sizeof a, "%s/%s", casa, n); FILE *f = fopen(a, "re"); if (!f) return NULL;
    char *p = malloc(max + 2); size_t k = p ? fread(p, 1, max + 1, f) : 0; fclose(f); if (!p || !k || k > max) { free(p); return NULL; }
    p[k] = 0; return p;
}
int decir(const char *a, const char *t) {
    size_t n = strlen(a), k = strlen(t); char *b = malloc(n + k + 1); if (!b) return 0;
    memcpy(b, a, n); memcpy(b + n, t, k + 1); ssize_t r = send(HW, b, n + k, MSG_DONTWAIT | MSG_NOSIGNAL); int e = errno; free(b);
    return r < 0 && e != EAGAIN && e != EMSGSIZE ? -1 : 0;
}
