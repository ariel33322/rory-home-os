/* rory-reloj: alarmas y temporizadores. Sin red, sin pantalla y sin privilegios. Funciona aunque la interfaz esté cerrada: pide el
 * sonido directamente a rory-hw. Si este proceso cae mientras suena, rory-hw lo levanta y vuelve a sonar. */
#include "alarmas.h"
#include "comun.h"
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#ifndef RORY_FECHA
#define RORY_FECHA 1797724800
#endif
static Reloj R;
/* Desde voz solo se permite crear, nunca editar ni eliminar. */
static void programa(const char *m) {
    int n, x, y; char tipo, extra, orden[96], res[192];
    if (sscanf(m, "programar %9d %c %6d %2d%c", &n, &tipo, &x, &y, &extra) != 4 || n <= 0) return;
    if (tipo == 'a' && x >= 0 && x < 24 && y >= 0 && y < 60)
        snprintf(orden, sizeof orden, "{\"op\":\"alarma\",\"h\":%d,\"m\":%d}", x, y);
    else if (tipo == 't' && x >= 1 && x <= 86400 && !y)
        snprintf(orden, sizeof orden, "{\"op\":\"temp\",\"s\":%d}", x);
    else return;
    const char *error = tipo == 'a' && !R.fiable ? "hora sin sincronizar" :
        rl_orden(&R, orden, s_boot(), s_pared()) ? "no hay espacio en el reloj" : NULL;
    snprintf(res, sizeof res, "{\"n\":%d,\"ok\":%s,\"texto\":\"%s\"}", n, error ? "false" : "true", error ? error : "hecho");
    decir("resultado ", res);
}
int main(void) {
    servicio(); rl_init(&R, RORY_FECHA); static Buf b; static char m[MAX_ORDEN]; char *f; int hay = 0, guardado = 1, sonaba = 0, id = 0; double reintento = 0;
    static const char *N[] = { "alarmas.json", "alarmas.json.antes" };
    for (int i = 0; i < 2 && !hay; i++) if ((f = cargar(N[i], 65536))) { hay = !rl_leer(&R, f); free(f); if (!hay) fprintf(stderr, "reloj: %s ilegible%s\n", N[i], i ? "" : ": se prueba con la copia anterior"); else if (i) fprintf(stderr, "reloj: recuperado de la copia anterior\n"); }
    R.cambio = 1; fprintf(stderr, "reloj: en marcha, %d alarmas y %d temporizadores\n", R.na, R.nt);
    for (;;) {
        double boot = s_boot(), w = rl_paso(&R, boot, s_pared());
        if (R.guardar || (!guardado && boot >= reintento)) { rl_escribir(&R, &b); int e = guardar(N[0], b.p, b.n); if (e) { if (guardado) fprintf(stderr, "reloj: no se pudo guardar: %s\n", strerror(errno)); reintento = boot + 30; } if (guardado != !e) R.cambio = 1; guardado = !e; R.guardar = 0; }
        int s = R.s.tipo; if (s && (!sonaba || id != R.s.id)) { char o[60]; snprintf(o, sizeof o, "%s %d", rl_sonido(&R), R.volumen); if (decir("timbre ", o)) return 0; fprintf(stderr, "reloj: suena %s\n", s == 1 ? "una alarma" : "un temporizador"); } else if (!s && sonaba) { if (decir("callar", "")) return 0; fprintf(stderr, "reloj: en silencio\n"); }
        sonaba = s; id = R.s.id;
        if (*R.probar) { char o[60]; snprintf(o, sizeof o, "%s %d", R.probar, R.volumen); if (!s) decir("probar ", o); *R.probar = 0; }
        if (R.cambio) { rl_estado(&R, &b, boot, s_pared(), guardado); if (decir("", b.p)) return 0; R.cambio = 0; }
        struct pollfd p = { HW, POLLIN, 0 }; if (poll(&p, 1, (int)(w * 1000) + 1) < 0 && errno != EINTR) return 1;
        ssize_t n = 1; while (p.revents && (n = recv(HW, m, sizeof m - 1, MSG_DONTWAIT)) > 0) { m[n] = 0; if (!strncmp(m, "programar ", 10)) programa(m); else if (!strncmp(m, "zona ", 5)) { char z[80]; snprintf(z, sizeof z, ":%s", m + 5); setenv("TZ", z, 1); tzset(); rl_zona(&R, s_pared()); fprintf(stderr, "reloj: zona %s\n", m + 5); } else if (rl_orden(&R, m, s_boot(), s_pared())) fprintf(stderr, "reloj: orden no admitida\n"); }
        if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) return 0;
    }
}
