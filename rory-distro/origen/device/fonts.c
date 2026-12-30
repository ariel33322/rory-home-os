/* Índice de las fuentes incluidas (fonts.S). */
#include <stddef.h>
#include <string.h>
#define F(i) extern const unsigned char f##i[], e##i[];
F(0)
F(1)
F(2)
F(3)
F(4)
F(5)
F(6)
F(7)
F(8)
F(9)
F(10)
const unsigned char *rory_asset(const char *name, size_t *len);
const unsigned char *rory_asset(const char *name, size_t *len) {
    static const struct { const char *n; const unsigned char *p, *e; } T[] = {
        { "FiraSans-Light.ttf", f0, e0 },
        { "FiraSans-Medium.ttf", f1, e1 },
        { "FiraSans-Regular.ttf", f2, e2 },
        { "FiraSans-SemiBold.ttf", f3, e3 },
        { "FiraSans-Thin.ttf", f4, e4 },
        { "NotoSerifDisplay-Light.ttf", f5, e5 },
        { "NotoSerifDisplay-Regular.ttf", f6, e6 },
        { "adwaita.ttf", f7, e7 },
        { "cantarell.otf", f8, e8 },
        { "mdi.ttf", f9, e9 },
        { "mono.ttf", f10, e10 },
    };
    for (size_t i = 0; i < sizeof T / sizeof *T; i++) if (!strcmp(T[i].n, name)) { *len = (size_t)(T[i].e - T[i].p); return T[i].p; }
    return NULL;
}
