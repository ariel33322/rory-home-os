/* La pantalla prestada por TECHO5: /dev/fb0 girado un cuarto de vuelta. */
#ifndef FB_H
#define FB_H
#include <stdint.h>
int fb_open(const char *dev);      /* 0 bien */
void fb_close(void);               /* suelta el dispositivo y su memoria: TECHO5 lo exige en 500 ms */
int fb_is_open(void);
int fb_show(const uint32_t *px, int y0, int y1); /* filas cambiadas de la imagen 960x480 */
#endif
