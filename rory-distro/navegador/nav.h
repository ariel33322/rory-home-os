/* Lo que comparten el navegador (rory-nav y su complemento de GStreamer) y rory-shell, en archivos de /run/rory/nav */
#ifndef RORY_NAV_H
#define RORY_NAV_H
#include <stdatomic.h>
#include <stdint.h>
enum { NAV_W = 960, NAV_H = 480, NAV_VW = 640, NAV_VH = 640, NAV_FOTOS = 4 };
#define NAV_CLAVE 0x010203u /* el color con que la página deja libre el hueco del video */
typedef struct { int32_t w, h; uint8_t y[NAV_VW * NAV_VH], u[NAV_VW / 2 * NAV_VH / 2], v[NAV_VW / 2 * NAV_VH / 2]; } NavFoto;
typedef struct { _Atomic uint32_t n; _Atomic uint32_t sitio[4]; NavFoto f[NAV_FOTOS]; _Atomic uint32_t tarde, pagina; } NavVideo; /* n: último fotograma completo, f[n % NAV_FOTOS]; sitio: x, y, ancho y alto del hueco; tarde: fotogramas que no se enseñaron por llegar después de su hora; pagina: cambia cada vez que la página termina de pintarse */
#endif
