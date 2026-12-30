#include "config.h"
#include "gfx.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const char *el_types[] = { "clock", "date", "weather", "forecast", "text", "lights" };
const char *el_names[] = { "Reloj", "Fecha", "Clima", "Pronóstico", "Texto", "Luces" };
const char *app_ids[] = { "assistant", "lights", "media", "weather", "settings" };
const char *app_names[] = { "Rory", "Iluminación", "Multimedia", "Clima", "Ajustes" };
const uint32_t app_icons[][2] = { { 0xF1719, 0xF171A }, { 0xF0335, 0xF0336 }, { 0xF0386, 0xF0AD4 }, { 0xF015F, 0xF0163 }, { 0xF0493, 0xF08BB } };
const uint32_t app_colors[] = { 0xffd8445f, 0xffe9a23b, 0xff8b5cf6, 0xff3b9ee0, 0xff69717f };
const char *font_ids[] = { "adwaita", "cantarell", "fira", "serif", "mono" };
const char *font_names[] = { "Adwaita Sans", "Cantarell", "Fira Sans", "Noto Serif Display", "Adwaita Mono" };
const char *icon_styles[] = { "color", "cristal", "plano" };
const char *motion_ids[] = { "suave", "elastica", "ninguna" };
const char *aligns[] = { "left", "center", "right" };

int find(const char **l, int n, const char *s, int d) { for (int i = 0; s && i < n; i++) if (!strcmp(l[i], s)) return i; return d; }
static float num(const Json *j, const char *k, float d, float lo, float hi) { float v = json_num(j, k, d); return v < lo ? lo : v > hi ? hi : v; }
static void copy(char *d, size_t n, const char *s) { /* sin cortar un carácter UTF-8 */
    size_t l = strlen(s); if (l >= n) { l = n - 1; while (l && (s[l] & 0xc0) == 0x80) l--; } memcpy(d, s, l); d[l] = 0;
}
static uint32_t color(const Json *j, const char *k, uint32_t d) {
    const char *s = json_str(j, k, NULL); if (!s) return d;
    if (!*s) return 0;
    char *e; unsigned long v = s[0] == '#' && strlen(s) == 7 ? strtoul(s + 1, &e, 16) : (e = "x", 0);
    return *e ? d : 0xff000000 | (uint32_t)v;
}
void el_default(El *e, int t) {
    static const float size[] = { 168, 26, 46, 24, 28, 24 };
    *e = (El){ .type = t, .visible = 1, .x = 480, .y = 240, .size = size[t], .opacity = 1, .weight = t == E_CLOCK ? 300 : 400, .align = A_CENTER, .font = -1, .h24 = 1, .shadow = 1, .card = t == E_FORECAST };
    snprintf(e->id, sizeof e->id, "%s", el_types[t]);
    if (t == E_TEXT) strcpy(e->text, "Hola");
}
void config_default(Config *c) {
    memset(c, 0, sizeof *c);
    c->dark = 1; c->accent = 0xffe0455e; c->font = F_ADWAITA; c->icons = IC_COLOR; c->glass = .55f; c->corner = 22;
    strcpy(c->wall.scene, "dunas"); c->wall.color = 0xff15171c; c->wall.dim = .12f;
    c->nel = 3;
    el_default(&c->el[0], E_CLOCK); c->el[0].y = 196;
    el_default(&c->el[1], E_DATE); c->el[1].y = 308; c->el[1].opacity = .92f;
    el_default(&c->el[2], E_WEATHER); c->el[2].x = 924; c->el[2].y = 48; c->el[2].size = 34; c->el[2].align = A_RIGHT;
    c->dock.n = 4; c->dock.items[0] = APP_ASSISTANT; c->dock.items[1] = APP_LIGHTS; c->dock.items[2] = APP_MEDIA; c->dock.items[3] = APP_SETTINGS;
    c->dock.size = 68; c->dock.opacity = .5f; c->dock.corner = 30; c->dock.margin = 14; c->dock.hide = 6; c->dock.pos = A_CENTER; c->dock.labels = 1;
    c->motion.speed = 1;
}
static void read_el(Config *c, const Json *j) {
    int t = find(el_types, E_TYPES, json_str(j, "type", NULL), -1);
    if (t < 0 || c->nel >= MAX_EL) return;
    El *e = &c->el[c->nel]; el_default(e, t);
    char id[24]; copy(id, sizeof id, json_str(j, "id", el_types[t]));
    for (char *p = id; *p; p++) if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9'))) *p = '-';
    if (!*id) strcpy(id, el_types[t]);
    copy(e->id, sizeof e->id, id);
    for (int n = 2, i = 0; i < c->nel; i++) if (!strcmp(c->el[i].id, e->id)) { snprintf(e->id, sizeof e->id, "%.18s-%d", id, n++ % 100); i = -1; }
    e->visible = json_bool(j, "visible", 1);
    e->x = num(j, "x", e->x, 0, 960); e->y = num(j, "y", e->y, 0, 480); e->size = num(j, "size", e->size, 12, 320);
    e->color = color(j, "color", 0); e->opacity = num(j, "opacity", e->opacity, 0, 1); e->weight = (int)(num(j, "weight", e->weight, 100, 900) / 100 + .5f) * 100;
    e->align = find(aligns, 3, json_str(j, "align", NULL), e->align); e->font = find(font_ids, 5, json_str(j, "font", NULL), -1);
    e->style = num(j, "style", 0, 0, 2); e->h24 = json_bool(j, "h24", 1); e->seconds = json_bool(j, "seconds", 0);
    e->shadow = json_bool(j, "shadow", 1); e->card = json_bool(j, "card", e->card);
    copy(e->text, sizeof e->text, json_str(j, "text", e->text));
    c->nel++;
}
void config_read(Config *c, const Json *j) {
    config_default(c);
    Json *t = json_get(j, "theme");
    c->dark = strcmp(json_str(t, "mode", "dark"), "light") != 0;
    c->accent = color(t, "accent", c->accent); if (!c->accent) c->accent = 0xffe0455e;
    c->font = find(font_ids, 5, json_str(t, "font", NULL), c->font);
    c->outline = json_bool(t, "outline", 0); c->icons = find(icon_styles, IC_STYLES, json_str(t, "icons", NULL), c->icons);
    c->glass = num(t, "glass", c->glass, 0, 1); c->corner = num(t, "corner", c->corner, 0, 40);
    Json *w = json_get(j, "wallpaper"); static const char *kinds[] = { "scene", "image", "color" };
    c->wall.kind = find(kinds, 3, json_str(w, "kind", NULL), 0);
    copy(c->wall.scene, sizeof c->wall.scene, json_str(w, "scene", c->wall.scene)); if (scene_find(c->wall.scene) < 0) strcpy(c->wall.scene, "dunas");
    copy(c->wall.image, sizeof c->wall.image, json_str(w, "image", ""));
    c->wall.color = color(w, "color", c->wall.color); if (!c->wall.color) c->wall.color = 0xff15171c;
    c->wall.dim = num(w, "dim", c->wall.dim, 0, .9f); c->wall.blur = num(w, "blur", 0, 0, 1); c->wall.animated = json_bool(w, "animated", 0);
    Json *e = json_get(j, "elements");
    if (e && e->t == 'a') { c->nel = 0; for (Json *k = e->kid; k; k = k->next) read_el(c, k); }
    Json *d = json_get(j, "dock"), *it = json_get(d, "items");
    if (it && it->t == 'a') {
        c->dock.n = 0;
        for (Json *k = it->kid; k && c->dock.n < MAX_DOCK; k = k->next) {
            int a = k->t == 's' ? find(app_ids, APP_COUNT, k->s, -1) : -1, dup = 0;
            for (int i = 0; i < c->dock.n; i++) dup |= c->dock.items[i] == a;
            if (a >= 0 && !dup) c->dock.items[c->dock.n++] = a;
        }
    }
    c->dock.size = num(d, "size", c->dock.size, 48, 96); c->dock.opacity = num(d, "opacity", c->dock.opacity, 0, 1);
    c->dock.corner = num(d, "corner", c->dock.corner, 0, 60); c->dock.margin = num(d, "margin", c->dock.margin, 0, 60);
    c->dock.hide = num(d, "hide_after", c->dock.hide, 0, 60); c->dock.pos = find(aligns, 3, json_str(d, "position", NULL), c->dock.pos);
    c->dock.labels = json_bool(d, "labels", c->dock.labels);
    Json *m = json_get(j, "motion");
    c->motion.style = find(motion_ids, MO_STYLES, json_str(m, "style", NULL), 0); c->motion.speed = num(m, "speed", 1, .4f, 2.5f);
}
static void hex(Buf *b, const char *k, uint32_t c) { if (c) buf_f(b, "\"%s\":\"#%06X\"", k, c & 0xffffff); else buf_f(b, "\"%s\":\"\"", k); }
#define B(v) ((v) ? "true" : "false")
/* Números con punto decimal: el proceso que carga el motor debe dejar LC_NUMERIC en C. */
void config_write(const Config *c, Buf *b) {
    static const char *kinds[] = { "scene", "image", "color" };
    b->n = 0;
    buf_f(b, "{\"version\":1,\"theme\":{\"mode\":\"%s\",", c->dark ? "dark" : "light"); hex(b, "accent", c->accent);
    buf_f(b, ",\"font\":\"%s\",\"outline\":%s,\"icons\":\"%s\",\"glass\":%.3g,\"corner\":%.4g}", font_ids[c->font], B(c->outline), icon_styles[c->icons], c->glass, c->corner);
    buf_f(b, ",\"wallpaper\":{\"kind\":\"%s\",\"scene\":\"%s\",\"image\":", kinds[c->wall.kind], c->wall.scene); buf_q(b, c->wall.image); buf_f(b, ","); hex(b, "color", c->wall.color);
    buf_f(b, ",\"dim\":%.3g,\"blur\":%.3g,\"animated\":%s},\"elements\":[", c->wall.dim, c->wall.blur, B(c->wall.animated));
    for (int i = 0; i < c->nel; i++) {
        const El *e = &c->el[i];
        buf_f(b, "%s{\"id\":\"%s\",\"type\":\"%s\",\"visible\":%s,\"x\":%.4g,\"y\":%.4g,\"size\":%.4g,", i ? "," : "", e->id, el_types[e->type], B(e->visible), e->x, e->y, e->size);
        hex(b, "color", e->color);
        buf_f(b, ",\"opacity\":%.3g,\"weight\":%d,\"align\":\"%s\",\"font\":\"%s\",\"style\":%d,\"h24\":%s,\"seconds\":%s,\"shadow\":%s,\"card\":%s,\"text\":", e->opacity, e->weight, aligns[e->align], e->font < 0 ? "" : font_ids[e->font], e->style, B(e->h24), B(e->seconds), B(e->shadow), B(e->card));
        buf_q(b, e->text); buf_f(b, "}");
    }
    buf_f(b, "],\"dock\":{\"items\":["); for (int i = 0; i < c->dock.n; i++) buf_f(b, "%s\"%s\"", i ? "," : "", app_ids[c->dock.items[i]]);
    buf_f(b, "],\"size\":%.4g,\"opacity\":%.3g,\"corner\":%.4g,\"margin\":%.4g,\"hide_after\":%.3g,\"position\":\"%s\",\"labels\":%s}", c->dock.size, c->dock.opacity, c->dock.corner, c->dock.margin, c->dock.hide, aligns[c->dock.pos], B(c->dock.labels));
    buf_f(b, ",\"motion\":{\"style\":\"%s\",\"speed\":%.3g}}", motion_ids[c->motion.style], c->motion.speed);
}
