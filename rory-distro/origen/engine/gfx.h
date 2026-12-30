/* Primitivas de dibujo de Rory Home. Todo en memoria, 32 bits XRGB, sin GPU ni hilos. */
#ifndef GFX_H
#define GFX_H
#include <stdint.h>
#include <stddef.h>

typedef struct { int w, h; uint32_t *px; } Surf;
typedef struct { int x0, y0, x1, y1; } Clip;
typedef struct Fonts Fonts;
typedef struct {
    Surf *s; Clip clip;
    float alpha;        /* opacidad global de lo que se dibuja */
    const Surf *glass;  /* fondo desenfocado, del tamaño de s, para el efecto cristal */
    Fonts *f;
} Gfx;

enum { F_ADWAITA, F_CANTARELL, F_FIRA, F_SERIF, F_MONO, F_ICONS, F_COUNT };
enum { A_LEFT, A_CENTER, A_RIGHT };

Surf surf_new(int w, int h);
void surf_free(Surf *s);
Fonts *fonts_open(const char *dir);
void fonts_close(Fonts *f);

uint32_t rgba(uint32_t rgb, float a);
uint32_t mix(uint32_t a, uint32_t b, float t);
float luma(uint32_t c);
uint32_t hsv(float h, float s, float v);

void g_rrect(Gfx *g, float x, float y, float w, float h, float r, uint32_t c);
void g_vgrad(Gfx *g, float x, float y, float w, float h, float r, uint32_t top, uint32_t bottom);
/* cristal: fondo desenfocado teñido con c (su alfa es cuánto tiñe) */
void g_glass(Gfx *g, float x, float y, float w, float h, float r, uint32_t c);
void g_stroke(Gfx *g, float x, float y, float w, float h, float r, float t, uint32_t c);
void g_line(Gfx *g, float x0, float y0, float x1, float y1, float t, uint32_t c);
void g_shadow(Gfx *g, float x, float y, float w, float h, float r, float blur, float a);
void g_layer(Gfx *g, const Surf *src, float x, float y, float w, float h, float r);

float g_text_w(Gfx *g, const char *s, int font, int wt, float size);
float g_cap(Gfx *g, int font, int wt, float size);
/* y es la línea base; devuelve el ancho */
float g_text(Gfx *g, float x, float y, int align, const char *s, int font, int wt, float size, uint32_t c);
/* como g_text, con cy el centro vertical de las mayúsculas y recorte con … a maxw (0: sin límite) */
float g_label(Gfx *g, float x, float cy, int align, const char *s, int font, int wt, float size, float maxw, uint32_t c);
void g_icon(Gfx *g, float cx, float cy, uint32_t code, float size, uint32_t c);
/* parte s en líneas de ancho maxw; off/len por línea; devuelve cuántas */
int g_wrap(Gfx *g, const char *s, int font, int wt, float size, float maxw, int *off, int *len, int max);

void surf_blur(Surf *dst, const Surf *src);
int scene_count(void);
const char *scene_id(int i);
const char *scene_name(int i);
int scene_find(const char *id);
int scene_moves(int i);
void scene_draw(Surf *dst, int i, float t);
#endif
