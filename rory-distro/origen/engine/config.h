#ifndef CONFIG_H
#define CONFIG_H
#include "json.h"
#include <stdint.h>
#define MAX_EL 16
#define MAX_DOCK 8
enum { E_CLOCK, E_DATE, E_WEATHER, E_FORECAST, E_TEXT, E_LIGHTS, E_TYPES };
enum { APP_ASSISTANT, APP_LIGHTS, APP_MEDIA, APP_WEATHER, APP_SETTINGS, APP_COUNT };
enum { IC_COLOR, IC_GLASS, IC_PLAIN, IC_STYLES };
enum { MO_SMOOTH, MO_ELASTIC, MO_NONE, MO_STYLES };
typedef struct {
    char id[24]; int type, visible; float x, y, size; uint32_t color; /* 0: automático */
    float opacity; int weight, align, font; /* -1: la del tema */
    int style, h24, seconds, shadow, card; char text[96];
    float bx, by, bw, bh; /* recuadro dibujado */
} El;
typedef struct {
    int dark; uint32_t accent; int font, outline, icons; float glass, corner;
    struct { int kind; /* 0 escena, 1 imagen, 2 color */ char scene[24], image[96]; uint32_t color; float dim, blur; int animated; } wall;
    El el[MAX_EL]; int nel;
    struct { int items[MAX_DOCK], n; float size, opacity, corner, margin, hide; int pos, labels; } dock;
    struct { int style; float speed; } motion;
} Config;
extern const char *el_types[], *el_names[], *app_ids[], *app_names[], *font_ids[], *font_names[], *icon_styles[], *motion_ids[], *aligns[];
extern const uint32_t app_icons[][2], app_colors[];
void config_default(Config *c);
void config_read(Config *c, const Json *j); /* parte de los valores por defecto */
void config_write(const Config *c, Buf *b);
void el_default(El *e, int type);
int find(const char **list, int n, const char *s, int d);
#endif
