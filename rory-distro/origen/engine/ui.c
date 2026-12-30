#define _GNU_SOURCE
#include "rory.h"
#include "gfx.h"
#include "config.h"
#include "avisos.h"
#include <locale.h>
#include <stdarg.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define CL(v, a, b) MAX(a, MIN(v, b))
#define W RORY_W
#define H RORY_H
#define CTL_H 318
#define HOLD_MS 480
#define APP_AVISOS APP_COUNT /* el historial se abre como una aplicación, pero no va en el dock */
#define PAGES 8

typedef struct { float v, vel, to; } Anim;
typedef void (*Fn)(Rory *, int);
typedef void (*Sl)(Rory *, int, float, int);
typedef struct { float x, y, w, h; Fn tap, hold; Sl slide; int arg; } Hot;
enum { M_NONE, M_PEND, M_DOCK, M_CTL, M_CLOSE, M_SCROLL, M_SLIDE, M_EL, M_SIZE, M_ICON, M_DEAD };
enum { SH_NONE, SH_APPS, SH_WIDGETS, SH_COLOR };

typedef struct { char id[40], name[48], room[32], kind[16]; int on, can_bri, can_color, ok; float bri; uint32_t color; } Light;
typedef struct { char label[16], icon[16]; float t, hi, lo; } Cast;
typedef struct { int me; char *text; } Msg;
#define MAX_LIGHTS 32
#define MAX_MSG 40
#define MAX_HOT 160

struct Rory {
    Config cfg; Gfx g; Fonts *fonts;
    Surf out, prev, base, wall, wallsrc, blur, appl, thumb[16]; uint32_t *img;
    int wall_dirty, base_dirty, dirty, stale, first;
    Anim dock, ctl, app, sheet, aviso, slot[APP_COUNT]; int appid, sheetkind; float from[3];
    int edit, studio, sel, dockedit, drag, guide_x, guide_y; float dragx, dragy;
    int mode, down; Hot press; float sx, sy, x, y, lx, ly, vx, vy, start, offx, offy; double t0, tl, now, last, used;
    Hot hot[MAX_HOT]; int nhot, hots;
    float scroll[APP_COUNT + 1], smax, svel;
    int page, room, light, warm, confirm; float dim, volume; double wallt, confirm_t;
    struct tm tm; int last_min, last_sec;
    char toast[80]; double toast_t;
    /* datos de los servicios */
    struct { int ok, demo; float t, hi, lo, hum, wind; char icon[16], desc[40], place[40]; Cast h[8], d[6]; int nh, nd; } wx;
    Light lights[MAX_LIGHTS]; int nlights, lights_ok, lights_demo; char rooms[8][32]; int nrooms;
    struct { char id[32], name[32], icon[16]; } scenes[8]; int nscenes;
    struct { int online, demo, state; char detail[120]; Msg m[MAX_MSG]; int n; char chips[4][48]; int nchips; } ai;
    struct { int ok, demo, playing; char title[80], artist[80]; float pos, dur; double at; } md;
    struct { char code[32], addr[64], peer[64]; int wifi; } sys;
    Avisos av; Buf avbuf; struct { char lap[17], titulo[96], detalle[160]; double id; int n, grupo; float x, y, w, h; } ban; /* lo que muestra el aviso, también mientras se va */
    struct { char estado[12], codigo[24], nombre[48]; } reg; char quitar[17]; double quitar_t;
    Buf events[64]; int eh, et; Buf cfgbuf, tmp, cat; locale_t c_loc;
};

/* ---------- utilidades ---------- */
typedef struct { uint32_t text, sub, card, card2, line, tint, accent, onacc; } Th;
static Th th(Rory *r) {
    Th t; float k = 1 - r->cfg.glass * .72f;
    if (r->cfg.dark) t = (Th){ 0xfff4f5f8, 0xa8e6e9f2, 0x17ffffff, 0x2bffffff, 0x1fffffff, rgba(0x12141a, k), 0, 0 };
    else t = (Th){ 0xff1a1c22, 0xb03a3f4b, 0x8cffffff, 0xd9ffffff, 0x1c000000, rgba(0xf1f1f4, k), 0, 0 };
    t.accent = r->cfg.accent; t.onacc = luma(t.accent) > .62f ? 0xff16181d : 0xffffffff;
    return t;
}
static void dirty(Rory *r) { r->dirty = r->stale = 1; } /* para un simple avance de animación basta r->dirty */
static void event(Rory *r, const char *fmt, ...) {
    va_list a; va_start(a, fmt); char s[700]; vsnprintf(s, sizeof s, fmt, a); va_end(a);
    int last = (r->et + 63) % 64;
    if (r->eh != r->et && !strcmp(r->events[last].p, s)) return;
    if ((r->et + 1) % 64 == r->eh) r->eh = (r->eh + 1) % 64;
    Buf *b = &r->events[r->et]; b->n = 0; buf_f(b, "%s", s); r->et = (r->et + 1) % 64;
}
static void changed(Rory *r, int live) { r->base_dirty = r->dirty = 1; event(r, "{\"ev\":\"config\",\"live\":%s}", live ? "true" : "false"); }
static void toast(Rory *r, const char *s) { snprintf(r->toast, sizeof r->toast, "%s", s); r->toast_t = r->now; dirty(r); }
static int step(Rory *r, Anim *a, float dt) {
    if (a->v == a->to && a->vel == 0) return 0;
    if (r->cfg.motion.style == MO_NONE) { a->v = a->to; a->vel = 0; return 1; }
    float w = 17 * r->cfg.motion.speed, z = r->cfg.motion.style == MO_ELASTIC ? .62f : 1;
    for (int n = MAX(1, (int)ceilf(dt / .004f)), i = 0; i < n; i++) { a->vel += (w * w * (a->to - a->v) - 2 * z * w * a->vel) * dt / n; a->v += a->vel * dt / n; }
    if (fabsf(a->v - a->to) < .0015f * MAX(1, fabsf(a->to)) && fabsf(a->vel) < .02f * MAX(1, fabsf(a->to))) { a->v = a->to; a->vel = 0; }
    return 1;
}
static void hot(Rory *r, float x, float y, float w, float h, Fn tap, int arg) {
    if (!r->hots || r->nhot >= MAX_HOT) return;
    float x1 = MIN(x + w, r->g.clip.x1), y1 = MIN(y + h, r->g.clip.y1); x = MAX(x, r->g.clip.x0); y = MAX(y, r->g.clip.y0);
    if (x1 > x && y1 > y) r->hot[r->nhot++] = (Hot){ x, y, x1 - x, y1 - y, tap, NULL, NULL, arg };
}
static float txt(Rory *r, float x, float cy, int al, const char *s, int wt, float size, float maxw, uint32_t c) { return g_label(&r->g, x, cy, al, s, r->cfg.font, wt, size, maxw, c); }
static float txt_w(Rory *r, const char *s, int wt, float size) { return g_text_w(&r->g, s, r->cfg.font, wt, size); }
static Clip clip(Rory *r, float x, float y, float w, float h) {
    Clip o = r->g.clip; r->g.clip = (Clip){ MAX(o.x0, (int)x), MAX(o.y0, (int)y), MIN(o.x1, (int)(x + w)), MIN(o.y1, (int)(y + h)) }; return o;
}
static int pressed(Rory *r, float x, float y, float w, float h) { return r->down && r->mode == M_PEND && r->sx >= x && r->sx < x + w && r->sy >= y && r->sy < y + h; }

static uint32_t wx_icon(const char *k, uint32_t *c, Rory *r) {
    static const struct { const char *k; uint32_t i, c; } t[] = {
        { "sun", 0xF0599, 0xffffc65c }, { "partly", 0xF0595, 0xffffd27a }, { "cloud", 0xF0590, 0xffb9c6d6 }, { "rain", 0xF0597, 0xff7db7ff }, { "pour", 0xF0596, 0xff5f9df5 },
        { "snow", 0xF0598, 0xffbfe3ff }, { "fog", 0xF0591, 0xffb5bfca }, { "storm", 0xF0593, 0xffc3a6ff }, { "night", 0xF0594, 0xffc9d4ff }, { "partly-night", 0xF0F31, 0xffb7c3ea }, { "wind", 0xF059D, 0xffa8d5d8 } };
    for (size_t i = 0; i < sizeof t / sizeof *t; i++) if (!strcmp(t[i].k, k)) { if (c) *c = r && !r->cfg.dark ? mix(t[i].c, 0xff1d2a3a, .28f) : t[i].c; return t[i].i; }
    if (c) *c = 0xffb9c6d6;
    return 0xF0590;
}
static const char *dias[] = { "domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado" }, *meses[] = { "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre" };
static const char *dcor[] = { "DOM", "LUN", "MAR", "MIÉ", "JUE", "VIE", "SÁB" }, *mcor[] = { "ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC" };
static const char *dcap[] = { "Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado" };
static int lights_on(Rory *r) { int n = 0; for (int i = 0; i < r->nlights; i++) n += r->lights[i].on; return n; }

/* ---------- fondo y elementos de inicio ---------- */
static void draw_wall(Rory *r) {
    Config *c = &r->cfg; int n = W * H, si = scene_find(c->wall.scene);
    if (c->wall.kind == 1 && r->img) memcpy(r->wallsrc.px, r->img, n * 4);
    else if (c->wall.kind == 2) for (int i = 0; i < n; i++) r->wallsrc.px[i] = c->wall.color;
    else scene_draw(&r->wallsrc, si < 0 ? 0 : si, c->wall.animated ? (float)r->wallt : 2.5f);
    surf_blur(&r->blur, &r->wallsrc);
    uint32_t k = (uint32_t)((1 - c->wall.dim) * 256), b = (uint32_t)(c->wall.blur * 256);
    for (int i = 0; i < n; i++) {
        uint32_t p = r->wallsrc.px[i], q = r->blur.px[i];
        if (b) p = (((p & 0xff00ff) * (256 - b) + (q & 0xff00ff) * b) >> 8 & 0xff00ff) | (((p & 0xff00) * (256 - b) + (q & 0xff00) * b) >> 8 & 0xff00);
        r->wall.px[i] = 0xff000000 | ((p & 0xff00ff) * k >> 8 & 0xff00ff) | ((p & 0xff00) * k >> 8 & 0xff00);
        r->blur.px[i] = 0xff000000 | ((q & 0xff00ff) * k >> 8 & 0xff00ff) | ((q & 0xff00) * k >> 8 & 0xff00);
    }
}
static float el_font(Rory *r, El *e) { return e->font < 0 ? r->cfg.font : e->font; }
static uint32_t el_ink(Rory *r, El *e) {
    if (e->color) return e->color;
    if (e->card) return th(r).text;
    float s = 0; int n = 0, x0 = CL((int)e->bx, 0, W - 8), x1 = CL((int)(e->bx + e->bw), x0 + 8, W), y0 = CL((int)e->by, 0, H - 8), y1 = CL((int)(e->by + e->bh), y0 + 8, H);
    for (int y = y0; y < y1; y += 8) for (int x = x0; x < x1; x += 8) { s += luma(r->blur.px[y * W + x]); n++; }
    return n && s / n > .63f ? 0xff22252c : 0xffffffff;
}
static float el_text(Rory *r, El *e, float x, float cy, int al, const char *s, int wt, float size, uint32_t c) {
    int f = (int)el_font(r, e);
    if (e->shadow && !e->card && luma(c) > .5f) { float d = MAX(.6f, size * .006f); uint32_t k = rgba(0, .13f * (c >> 24) / 255.f); g_label(&r->g, x, cy + d, al, s, f, wt, size, 0, k); g_label(&r->g, x + d, cy + d * 2.2f, al, s, f, wt, size, 0, k); }
    return g_label(&r->g, x, cy, al, s, f, wt, size, 0, c);
}
static void draw_el(Rory *r, El *e, int measure) {
    Gfx *g = &r->g; int f = (int)el_font(r, e); float s = e->size, w = 0, h = 0; char a[128] = "", b[64] = ""; struct tm *t = &r->tm;
    int hr = e->h24 ? t->tm_hour : (t->tm_hour + 11) % 12 + 1; uint32_t c = measure ? 0 : el_ink(r, e), wc;
    switch (e->type) {
    case E_CLOCK:
        snprintf(b, sizeof b, e->h24 ? "%02d" : "%d", hr);
        if (e->style == 1) { snprintf(a, sizeof a, "%02d", t->tm_min); w = MAX(g_text_w(g, "00", f, e->weight, s), MAX(g_text_w(g, b, f, e->weight, s), g_text_w(g, a, f, e->weight, s))); h = s * 1.62f; }
        else if (e->style == 2) w = h = s * 1.2f;
        else { snprintf(a, sizeof a, "%s:%02d", b, t->tm_min); snprintf(b, sizeof b, "%02d", t->tm_sec); w = g_text_w(g, a, f, e->weight, s) + (e->seconds ? s * .08f + g_text_w(g, "00", f, e->weight, s * .36f) : 0); h = s * .86f; }
        break;
    case E_DATE:
        if (e->style) snprintf(a, sizeof a, "%s  %d  %s", dcor[t->tm_wday], t->tm_mday, mcor[t->tm_mon]);
        else snprintf(a, sizeof a, "%s, %d de %s", dcap[t->tm_wday], t->tm_mday, meses[t->tm_mon]);
        w = g_text_w(g, a, f, e->weight, s); h = s * 1.2f; break;
    case E_TEXT: snprintf(a, sizeof a, "%s", e->text); w = MAX(g_text_w(g, a, f, e->weight, s), 20); h = s * 1.2f; break;
    case E_LIGHTS: { int n = lights_on(r); if (!r->lights_ok) strcpy(a, "Luces sin conexión"); else if (!n) strcpy(a, "Todo apagado"); else snprintf(a, sizeof a, "%d %s", n, n == 1 ? "luz encendida" : "luces encendidas"); }
        w = s * 1.5f + g_text_w(g, a, f, e->weight, s); h = s * 1.3f; break;
    case E_WEATHER:
        if (r->wx.ok) snprintf(a, sizeof a, "%.0f°", r->wx.t); else strcpy(a, "--°");
        w = s * 1.35f + g_text_w(g, a, f, e->weight, s); h = s * 1.25f;
        if (e->style) { snprintf(b, sizeof b, "%s", r->wx.ok ? r->wx.desc : "Sin datos"); w = MAX(w, g_text_w(g, b, f, 400, s * .46f)); h = s * 1.9f; }
        break;
    case E_FORECAST: w = s * 3.1f * 5; h = s * 4.6f; break;
    }
    float x = e->align == A_LEFT ? e->x : e->align == A_RIGHT ? e->x - w : e->x - w / 2, y = e->y - h / 2, p = e->card ? MAX(12, s * .6f) : 0;
    e->bx = x - p; e->by = y - p * .7f; e->bw = w + 2 * p; e->bh = h + p * 1.4f;
    if (measure) return;
    float al = g->alpha; g->alpha *= e->opacity; float cy = e->y;
    if (e->card) g_glass(g, e->bx, e->by, e->bw, e->bh, r->cfg.corner, th(r).tint);
    switch (e->type) {
    case E_CLOCK:
        if (e->style == 1) { el_text(r, e, x + w / 2, cy - s * .42f, A_CENTER, b, e->weight, s, c); el_text(r, e, x + w / 2, cy + s * .42f, A_CENTER, a, e->weight, s, e->color ? mix(c, 0xffffffff, .35f) : mix(c, r->cfg.accent | 0xff000000, .55f)); }
        else if (e->style == 2) {
            float cx = x + w / 2, R = w / 2, an;
            g_stroke(g, cx - R, cy - R, 2 * R, 2 * R, R, MAX(1.5f, R * .02f), rgba(c, .35f));
            for (int i = 0; i < 12; i++) { an = i * (float)M_PI / 6; float q = i % 3 ? .9f : .82f; g_line(g, cx + sinf(an) * R * q, cy - cosf(an) * R * q, cx + sinf(an) * R * .95f, cy - cosf(an) * R * .95f, R * .022f, rgba(c, i % 3 ? .5f : .95f)); }
            an = (t->tm_hour % 12 + t->tm_min / 60.f) * (float)M_PI / 6; g_line(g, cx, cy, cx + sinf(an) * R * .5f, cy - cosf(an) * R * .5f, R * .07f, c);
            an = t->tm_min * (float)M_PI / 30; g_line(g, cx, cy, cx + sinf(an) * R * .76f, cy - cosf(an) * R * .76f, R * .045f, c);
            if (e->seconds) { an = t->tm_sec * (float)M_PI / 30; g_line(g, cx - sinf(an) * R * .15f, cy + cosf(an) * R * .15f, cx + sinf(an) * R * .84f, cy - cosf(an) * R * .84f, R * .016f, r->cfg.accent); }
            g_rrect(g, cx - R * .055f, cy - R * .055f, R * .11f, R * .11f, R, r->cfg.accent);
        } else { float tw = el_text(r, e, x, cy, A_LEFT, a, e->weight, s, c); if (e->seconds) g_text(g, x + tw + s * .08f, cy + g_cap(g, f, e->weight, s) / 2, A_LEFT, b, f, e->weight, s * .36f, rgba(c, .7f)); }
        break;
    case E_DATE: case E_TEXT: el_text(r, e, x, cy, A_LEFT, a, e->weight, s, c); break;
    case E_LIGHTS: g_icon(g, x + s * .55f, cy, lights_on(r) ? 0xF0335 : 0xF0336, s * 1.15f, lights_on(r) ? 0xffffc65c : c); el_text(r, e, x + s * 1.5f, cy, A_LEFT, a, e->weight, s, c); break;
    case E_WEATHER: {
        float yy = e->style ? cy - s * .36f : cy, tw = s * 1.35f + g_text_w(g, a, f, e->weight, s), xx = e->align == A_LEFT ? x : e->align == A_RIGHT ? x + w - tw : x + (w - tw) / 2; uint32_t ic = wx_icon(r->wx.icon, &wc, NULL);
        g_icon(g, xx + s * .55f, yy, ic, s * 1.1f, luma(c) < .5f ? c : wc); el_text(r, e, xx + s * 1.35f, yy, A_LEFT, a, e->weight, s, c);
        if (e->style) el_text(r, e, e->align == A_LEFT ? x : e->align == A_RIGHT ? x + w : x + w / 2, cy + s * .6f, e->align, b, 400, s * .46f, rgba(c, .85f));
        break; }
    case E_FORECAST:
        for (int i = 0; i < 5; i++) {
            float cx = x + w * (i + .5f) / 5; if (i >= r->wx.nh) { g_label(g, cx, cy, A_CENTER, "--", f, 400, s, 0, rgba(c, .5f)); continue; }
            g_label(g, cx, cy - s * 1.6f, A_CENTER, r->wx.h[i].label, f, 400, s * .72f, 0, rgba(c, .7f)); uint32_t ic = wx_icon(r->wx.h[i].icon, &wc, r); g_icon(g, cx, cy, ic, s * 1.5f, wc);
            snprintf(a, sizeof a, "%.0f°", r->wx.h[i].t); g_label(g, cx, cy + s * 1.6f, A_CENTER, a, f, 500, s, 0, c);
        }
        break;
    }
    g->alpha = al;
}
static void draw_base(Rory *r) {
    r->g.s = &r->base; r->g.clip = (Clip){ 0, 0, W, H }; r->g.alpha = 1;
    memcpy(r->base.px, r->wall.px, W * H * 4);
    for (int i = 0; i < r->cfg.nel; i++) { El *e = &r->cfg.el[i]; draw_el(r, e, 1); if (e->visible) draw_el(r, e, 0); else if (r->edit) { r->g.alpha = .3f; draw_el(r, e, 0); r->g.alpha = 1; } }
}

/* ---------- controles ---------- */
static void app_icon(Rory *r, float cx, float cy, float s, int app) {
    Gfx *g = &r->g; Th t = th(r); uint32_t ic = app_icons[app][r->cfg.outline], c = app == APP_ASSISTANT ? r->cfg.accent : app_colors[app]; float rd = s * .29f;
    if (r->cfg.icons == IC_COLOR) { g_vgrad(g, cx - s / 2, cy - s / 2, s, s, rd, mix(c, 0xffffffff, .16f), mix(c, 0xff000000, .1f)); g_icon(g, cx, cy, ic, s * .56f, luma(c) > .75f ? 0xff16181d : 0xffffffff); }
    else if (r->cfg.icons == IC_GLASS) { g_rrect(g, cx - s / 2, cy - s / 2, s, s, rd, t.card2); g_stroke(g, cx - s / 2, cy - s / 2, s, s, rd, 1, t.line); g_icon(g, cx, cy, ic, s * .54f, t.text); }
    else g_icon(g, cx, cy, ic, s * .66f, t.text);
}
static void button(Rory *r, float x, float y, float w, float h, const char *s, uint32_t icon, int on, Fn fn, int arg) {
    Th t = th(r); uint32_t c = on ? t.onacc : t.text; float tw = s ? txt_w(r, s, 500, 16) : 0, iw = icon ? 22 : 0, gap = icon && s ? 8 : 0, x0 = x + (w - tw - iw - gap) / 2;
    g_rrect(&r->g, x, y, w, h, MIN(h / 2, r->cfg.corner), on ? t.accent : t.card2);
    if (pressed(r, x, y, w, h)) g_rrect(&r->g, x, y, w, h, MIN(h / 2, r->cfg.corner), rgba(t.text, .12f));
    if (icon) g_icon(&r->g, x0 + 11, y + h / 2, icon, 22, c);
    if (s) txt(r, x0 + iw + gap, y + h / 2, A_LEFT, s, 500, 16, w - iw - gap - 8, c);
    hot(r, x, y, w, h, fn, arg);
}
static void toggle(Rory *r, float x, float cy, int on, Fn fn, int arg) {
    Th t = th(r); g_rrect(&r->g, x, cy - 15, 54, 30, 15, on ? t.accent : t.card2); g_rrect(&r->g, on ? x + 27 : x + 3, cy - 12, 24, 24, 12, on ? t.onacc : t.sub | 0xff000000); hot(r, x - 14, cy - 24, 82, 48, fn, arg);
}
static void slider(Rory *r, float x, float y, float w, float h, float v, uint32_t icon, uint32_t c, Sl fn, int arg) {
    Th t = th(r); float rd = MIN(h / 2, r->cfg.corner), fw = MAX(h, w * CL(v, 0, 1));
    g_rrect(&r->g, x, y, w, h, rd, t.card2); g_rrect(&r->g, x, y, fw, h, rd, c ? c : t.accent);
    if (icon) g_icon(&r->g, x + h / 2, y + h / 2, icon, MIN(24, h * .55f), luma(c ? c : t.accent) > .62f ? 0xff16181d : 0xffffffff);
    hot(r, x, y - 4, w, h + 8, NULL, arg); if (r->hots && r->nhot) r->hot[r->nhot - 1].slide = fn;
}
static void segment(Rory *r, float x, float y, float w, const char **names, int n, int sel, Fn fn, int base) {
    Th t = th(r); float cw = w / n; g_rrect(&r->g, x, y, w, 40, MIN(20, r->cfg.corner), t.card);
    for (int i = 0; i < n; i++) { if (i == sel) g_rrect(&r->g, x + i * cw + 3, y + 3, cw - 6, 34, MIN(17, r->cfg.corner), t.accent); txt(r, x + (i + .5f) * cw, y + 20, A_CENTER, names[i], 500, 15, cw - 12, i == sel ? t.onacc : t.text); hot(r, x + i * cw, y - 4, cw, 48, fn, base + i); }
}

/* ---------- acciones ---------- */
static void go_home(Rory *r, int a) { (void)a; r->app.to = 0; r->sheet.to = r->ctl.to = 0; r->dockedit = 0; dirty(r); }
static void dock_geom(Rory *r, float *x, float *y, float *w, float *h, float *st) {
    Config *c = &r->cfg; int n = c->dock.n + (r->dockedit && c->dock.n < APP_COUNT); float gap = 18, pad = 14;
    *st = c->dock.size + gap; *w = MAX(1, n) * *st - gap + 2 * pad + 8; *h = c->dock.size + 2 * pad + (c->dock.labels ? 18 : 0);
    *x = c->dock.pos == A_LEFT ? 24 : c->dock.pos == A_RIGHT ? W - 24 - *w : (W - *w) / 2; *y = H - (*h + c->dock.margin) * r->dock.v;
}
static void open_app(Rory *r, int app) {
    float x, y, w, h, st; dock_geom(r, &x, &y, &w, &h, &st); int k = -1; for (int i = 0; i < r->cfg.dock.n; i++) if (r->cfg.dock.items[i] == app) k = i;
    r->from[2] = r->cfg.dock.size; r->from[0] = W / 2.f; r->from[1] = H / 2.f;
    if (k >= 0 && r->dock.v > .3f) { r->from[0] = x + 18 + k * st + r->cfg.dock.size / 2; r->from[1] = y + 14 + r->cfg.dock.size / 2; }
    r->appid = app; r->app.v = r->app.vel = 0; r->app.to = 1; r->ctl.to = 0; r->dockedit = 0; r->edit = 0; r->base_dirty = 1; r->scroll[app] = 0; dirty(r);
    event(r, "{\"ev\":\"app\",\"id\":\"%s\"}", app == APP_AVISOS ? "avisos" : app_ids[app]);
}
static void set_edit(Rory *r, int on) { r->edit = on; if (!on) r->sel = -1; r->dock.to = 0; r->dockedit = 0; r->sheet.to = 0; r->base_dirty = 1; dirty(r); }
static void select_el(Rory *r, int i) { if (r->sel == i) return; r->sel = i; event(r, "{\"ev\":\"select\",\"id\":\"%s\"}", i >= 0 ? r->cfg.el[i].id : ""); dirty(r); }
static void light_event(Rory *r, Light *l) { Buf b = { 0 }; buf_q(&b, l->id); event(r, "{\"ev\":\"light\",\"id\":%s,\"on\":%s,\"bri\":%d,\"color\":\"#%06X\"}", b.p, l->on ? "true" : "false", (int)(l->bri * 100 + .5f), l->color & 0xffffff); free(b.p); r->base_dirty = r->dirty = 1; }
static void tap_light(Rory *r, int i) { Light *l = &r->lights[i]; r->light = i; if (!l->ok) { toast(r, "Esta luz no responde"); return; } l->on = !l->on; light_event(r, l); }
static void pick_light(Rory *r, int i) { r->light = i; dirty(r); }
static void set_bri(Rory *r, int i, float v, int done) { Light *l = &r->lights[i]; l->bri = CL(v, .01f, 1); l->on = 1; dirty(r); if (done) light_event(r, l); }
static const uint32_t hues[] = { 0xffffd9a0, 0xfffff1dc, 0xffe3efff, 0xffff5a5a, 0xffff9f45, 0xff5fd38a, 0xff4fa8ff, 0xff9a6bff, 0xffff6fb5 };
static void set_hue(Rory *r, int i) { Light *l = &r->lights[r->light]; l->color = hues[i]; l->on = 1; light_event(r, l); }
static void run_scene(Rory *r, int i) { Buf b = { 0 }; buf_q(&b, r->scenes[i].id); event(r, "{\"ev\":\"scene\",\"id\":%s}", b.p); free(b.p); toast(r, r->scenes[i].name); }
static void pick_room(Rory *r, int i) { r->room = i; r->scroll[APP_LIGHTS] = 0; dirty(r); }
static void ask(Rory *r, int i) { Buf b = { 0 }; buf_q(&b, r->ai.chips[i]); event(r, "{\"ev\":\"ask\",\"text\":%s}", b.p); free(b.p); }
static void talk(Rory *r, int a) { (void)a; event(r, "{\"ev\":\"voice\"}"); }
static void media(Rory *r, int a) { static const char *op[] = { "prev", "toggle", "next" }; if (a == 1) { r->md.pos = r->md.playing ? r->md.pos + (float)(r->now - r->md.at) / 1000 : r->md.pos; r->md.at = r->now; r->md.playing = !r->md.playing; } event(r, "{\"ev\":\"media\",\"op\":\"%s\"}", op[a]); dirty(r); }

enum { O_MODE, O_LIGHTMODE, O_OUTLINE, O_ICONS, O_FONT = 10, O_ACCENT = 20, O_SCENE = 40, O_ANIM = 60, O_H24, O_SECS, O_STYLE, O_LABELS = 70, O_DPOS, O_DEDIT = 75, O_MOTION, O_PAGE = 90, O_RESET = 110, O_EXIT, O_EDIT, O_WARM, O_ALLOFF, O_SETTINGS };
enum { V_DIM, V_VOL, V_GLASS, V_CORNER, V_WDIM, V_WBLUR, V_CSIZE, V_DSIZE, V_DOP, V_SPEED };
static const uint32_t accents[] = { 0xffe0455e, 0xffff6f91, 0xfff2994a, 0xffe9c46a, 0xff4cc38a, 0xff3ba7c4, 0xff4f8cff, 0xff9b72f2, 0xffe8eaf0 };
static El *clock_el(Rory *r) { for (int i = 0; i < r->cfg.nel; i++) if (r->cfg.el[i].type == E_CLOCK) return &r->cfg.el[i]; return NULL; }
static void opt(Rory *r, int a) {
    Config *c = &r->cfg; El *k = clock_el(r);
    if (a == O_MODE) c->dark = !c->dark;
    else if (a == O_OUTLINE) c->outline = !c->outline;
    else if (a >= O_ICONS && a < O_ICONS + 3) c->icons = a - O_ICONS;
    else if (a >= O_FONT && a < O_FONT + 5) c->font = a - O_FONT;
    else if (a >= O_ACCENT && a < O_ACCENT + 9) c->accent = accents[a - O_ACCENT];
    else if (a >= O_SCENE && a < O_SCENE + scene_count()) { c->wall.kind = 0; snprintf(c->wall.scene, sizeof c->wall.scene, "%s", scene_id(a - O_SCENE)); r->wall_dirty = 1; }
    else if (a == O_ANIM) { c->wall.animated = !c->wall.animated; r->wall_dirty = 1; }
    else if (a == O_H24) { if (k) k->h24 = !k->h24; }
    else if (a == O_SECS) { if (k) k->seconds = !k->seconds; }
    else if (a >= O_STYLE && a < O_STYLE + 3) { if (k) k->style = a - O_STYLE; }
    else if (a == O_LABELS) c->dock.labels = !c->dock.labels;
    else if (a >= O_DPOS && a < O_DPOS + 3) c->dock.pos = a - O_DPOS;
    else if (a >= O_MOTION && a < O_MOTION + 3) c->motion.style = a - O_MOTION;
    else {
        if (a >= O_PAGE && a < O_PAGE + PAGES) { r->page = a - O_PAGE; r->scroll[APP_SETTINGS] = 0; }
        else if (a == O_DEDIT) { go_home(r, 0); r->dock.to = 1; r->dockedit = 1; }
        else if (a == O_RESET) {
            if (r->confirm && r->now - r->confirm_t < 4000) { r->confirm = 0; config_default(c); r->wall_dirty = 1; toast(r, "Diseño original restaurado"); changed(r, 0); }
            else { r->confirm = 1; r->confirm_t = r->now; }
        } else if (a == O_EXIT) event(r, "{\"ev\":\"exit\"}");
        else if (a == O_EDIT) { go_home(r, 0); set_edit(r, 1); }
        else if (a == O_WARM) r->warm = !r->warm;
        else if (a == O_ALLOFF) { for (int i = 0; i < r->nlights; i++) if (r->lights[i].on) { r->lights[i].on = 0; light_event(r, &r->lights[i]); } toast(r, "Luces apagadas"); }
        else if (a == O_SETTINGS) open_app(r, APP_SETTINGS);
        dirty(r); return;
    }
    changed(r, 0);
}
static void val(Rory *r, int a, float v, int done) {
    Config *c = &r->cfg; El *k = clock_el(r);
    switch (a) {
    case V_DIM: r->dim = 1 - CL(v, .12f, 1); dirty(r); return;
    case V_VOL: r->volume = v; dirty(r); event(r, "{\"ev\":\"volume\",\"value\":%d}", (int)(v * 100 + .5f)); return;
    case V_GLASS: c->glass = v; break; case V_CORNER: c->corner = v * 40; break;
    case V_WDIM: c->wall.dim = v * .9f; r->wall_dirty = 1; break; case V_WBLUR: c->wall.blur = v; r->wall_dirty = 1; break;
    case V_CSIZE: if (k) k->size = 60 + v * 200; break; case V_DSIZE: c->dock.size = 48 + v * 48; break; case V_DOP: c->dock.opacity = v; break;
    case V_SPEED: c->motion.speed = .4f + v * 2.1f; break;
    }
    changed(r, !done);
}

/* ---------- dock ---------- */
static void dock_tap(Rory *r, int i) { if (!r->dockedit) open_app(r, r->cfg.dock.items[i]); }
static void dock_hold(Rory *r, int i) { r->dockedit = 1; r->drag = i; r->mode = M_ICON; r->dragx = r->x; r->dragy = r->y; dirty(r); }
static void dock_remove(Rory *r, int i) { Config *c = &r->cfg; for (; i < c->dock.n - 1; i++) c->dock.items[i] = c->dock.items[i + 1]; c->dock.n--; changed(r, 0); }
static void open_sheet(Rory *r, int k) { r->sheetkind = k; r->sheet.to = 1; dirty(r); }
static void dock_done(Rory *r, int a) { (void)a; r->dockedit = 0; dirty(r); }
static void dock_add(Rory *r, int app) { Config *c = &r->cfg; if (c->dock.n < MAX_DOCK) { r->slot[app].v = r->slot[app].to = c->dock.n; c->dock.items[c->dock.n++] = app; changed(r, 0); } r->sheet.to = 0; }
static void draw_dock(Rory *r) {
    if (r->dock.v <= .001f) return;
    Gfx *g = &r->g; Config *c = &r->cfg; Th t = th(r); float x, y, w, h, st, s = c->dock.size; dock_geom(r, &x, &y, &w, &h, &st);
    if (!r->cfg.dock.n && !r->dockedit) { w = 300; x = (W - w) / 2; }
    float a = g->alpha; g->alpha = a * MIN(1, c->dock.opacity * 1.6f); g_shadow(g, x, y + 6, w, h, c->dock.corner, 22, .35f); g->alpha = a;
    if (c->dock.opacity > 0) { g->alpha = a * MIN(1, c->dock.opacity * 2.5f); g_glass(g, x, y, w, h, c->dock.corner, rgba(t.tint, .25f + c->dock.opacity * .7f)); g_stroke(g, x, y, w, h, c->dock.corner, 1, t.line); g->alpha = a; }
    if (!c->dock.n && !r->dockedit) txt(r, x + w / 2, y + h / 2, A_CENTER, "Dock vacío · mantén para editar", 400, 16, 0, t.sub);
    for (int i = 0; i < c->dock.n; i++) {
        int app = c->dock.items[i]; float cx = x + 18 + r->slot[app].v * st + s / 2, cy = y + 14 + s / 2, z = s; if (r->dockedit && r->drag == i) continue;
        if (pressed(r, cx - st / 2, y, st, h)) z *= .92f;
        if (r->dockedit) cx += sinf((float)r->now * .018f + app * 2) * 1.2f;
        app_icon(r, cx, cy, z, app); if (c->dock.labels) txt(r, cx, y + h - 17, A_CENTER, app_names[app], 500, 12.5f, st - 4, t.text);
        hot(r, cx - st / 2, y, st, h, dock_tap, i); if (r->hots && r->nhot) r->hot[r->nhot - 1].hold = dock_hold;
        if (r->dockedit) { g_rrect(g, cx - s / 2 - 8, cy - s / 2 - 8, 26, 26, 13, 0xffe5484d); g_icon(g, cx - s / 2 + 5, cy - s / 2 + 5, 0xF0374, 18, 0xffffffff); hot(r, cx - s / 2 - 16, cy - s / 2 - 16, 42, 42, dock_remove, i); }
    }
    if (r->dockedit) {
        if (c->dock.n < APP_COUNT) { float cx = x + 18 + c->dock.n * st + s / 2, cy = y + 14 + s / 2; g_stroke(g, cx - s / 2, cy - s / 2, s, s, s * .29f, 2, t.sub); g_icon(g, cx, cy, 0xF0415, s * .5f, t.text); hot(r, cx - st / 2, y, st, h, open_sheet, SH_APPS); }
        const char *m = "Arrastra para ordenar"; float tw = txt_w(r, m, 500, 15), bw = tw + 140, bx = CL(x + w / 2 - bw / 2, 16, W - 16 - bw), by = y - 60;
        g_glass(g, bx, by, bw, 46, 23, t.tint); txt(r, bx + 20, by + 23, A_LEFT, m, 500, 15, 0, t.sub); button(r, bx + bw - 98, by + 5, 92, 36, "Listo", 0, 1, dock_done, 0);
        if (r->drag >= 0 && r->drag < c->dock.n) { g_shadow(g, r->dragx - s * .56f, r->dragy - s * .5f, s * 1.12f, s * 1.12f, s * .3f, 20, .4f); app_icon(r, r->dragx, r->dragy, s * 1.12f, c->dock.items[r->drag]); }
    }
}

/* ---------- aplicaciones ---------- */
static void header(Rory *r, const char *title, const char *chip) {
    Th t = th(r); char b[16]; g_icon(&r->g, 36, 42, 0xF0141, 34, t.text); float w = txt(r, 60, 42, A_LEFT, title, 600, 25, 0, t.text); hot(r, 0, 0, 74 + w, 78, go_home, 0);
    if (chip) { float cw = txt_w(r, chip, 500, 13) + 22; g_rrect(&r->g, 76 + w, 30, cw, 25, 12.5f, t.card2); txt(r, 76 + w + cw / 2, 42.5f, A_CENTER, chip, 500, 13, 0, t.sub); }
    snprintf(b, sizeof b, "%02d:%02d", r->tm.tm_hour, r->tm.tm_min); txt(r, W - 32, 42, A_RIGHT, b, 500, 19, 0, t.sub);
}
static void empty(Rory *r, uint32_t icon, const char *a, const char *b) { Th t = th(r); g_icon(&r->g, W / 2.f, 200, icon, 76, t.sub); txt(r, W / 2.f, 268, A_CENTER, a, 600, 22, 0, t.text); txt(r, W / 2.f, 300, A_CENTER, b, 400, 16, 820, t.sub); }

static void app_assistant(Rory *r) {
    Gfx *g = &r->g; Th t = th(r); header(r, "Rory", r->ai.demo ? "Demostración" : NULL);
    float cx = 168, cy = 204, p = (float)(r->now / 1000), R = 62; int st = r->ai.online ? r->ai.state : -1;
    uint32_t c = st < 0 ? 0xff70757f : t.accent; float amp = st == 1 ? .16f : st == 2 ? .09f : st == 3 ? .22f : .03f, sp = st == 3 ? 7 : st == 1 ? 4 : 2.4f; if (st <= 0) p = 0;
    for (int i = 3; i >= 0; i--) { float k = R * (1 + i * .24f + amp * i * .6f * (1 + sinf(p * sp - i * .8f)) * .5f); g_rrect(g, cx - k, cy - k, 2 * k, 2 * k, k, rgba(mix(c, 0xffffffff, i ? 0 : .12f), i == 0 ? 1 : .2f / i)); }
    g_icon(g, cx, cy, app_icons[APP_ASSISTANT][0], 62, st < 0 ? 0xffd4d7de : t.onacc);
    static const char *names[] = { "Lista", "Escuchando…", "Pensando…", "Hablando…" }; txt(r, cx, 338, A_CENTER, st < 0 ? "Sin conexión" : names[CL(st, 0, 3)], 600, 19, 0, t.text);
    if (st >= 0) button(r, cx - 76, 366, 152, 48, st == 1 ? "Terminar" : "Hablar", 0xF036C, 1, talk, 0);
    float x = 336, w = W - x - 32, y0 = 84, y1 = r->ai.nchips && st >= 0 ? 398 : 452;
    if (!r->ai.n) {
        int off[6], len[6]; const char *m = st < 0 ? (*r->ai.detail ? r->ai.detail : "La laptop está apagada o Rory Assistant no se ha iniciado. El resto de Rory Home sigue funcionando.") : "Pregúntame algo o toca una sugerencia.";
        int n = g_wrap(g, m, r->cfg.font, 400, 20, w - 80, off, len, 6); for (int i = 0; i < n; i++) { char b[256]; snprintf(b, sizeof b, "%.*s", len[i], m + off[i]); txt(r, x + w / 2, 240 + (i - (n - 1) / 2.f) * 30, A_CENTER, b, 400, 20, 0, t.sub); }
    }
    Clip o = clip(r, x, y0, w, y1 - y0); float y = y1 - 6 + r->scroll[APP_ASSISTANT], total = 0;
    for (int i = r->ai.n - 1; i >= 0; i--) {
        Msg *m = &r->ai.m[i]; int off[40], len[40], n = g_wrap(g, m->text, r->cfg.font, 400, 18, w * .74f - 32, off, len, 40); float bw = 0, bh = n * 25 + 18; char b[512];
        for (int k = 0; k < n; k++) { snprintf(b, sizeof b, "%.*s", len[k], m->text + off[k]); bw = MAX(bw, txt_w(r, b, 400, 18)); }
        bw += 32; y -= bh; total += bh + 10; float bx = m->me ? x + w - bw : x;
        if (y < y1 && y + bh > y0) { g_rrect(g, bx, y, bw, bh, MIN(20, r->cfg.corner), m->me ? t.accent : t.card2); for (int k = 0; k < n; k++) { snprintf(b, sizeof b, "%.*s", len[k], m->text + off[k]); txt(r, bx + 16, y + 9 + 12.5f + k * 25, A_LEFT, b, 400, 18, 0, m->me ? t.onacc : t.text); } }
        y -= 10;
    }
    r->g.clip = o; r->smax = MAX(0, total - (y1 - y0));
    if (st >= 0) { float px = x; for (int i = 0; i < r->ai.nchips; i++) { float bw = txt_w(r, r->ai.chips[i], 500, 16) + 34; if (px + bw > W - 24) break; button(r, px, 408, bw, 42, r->ai.chips[i], 0, 0, ask, i); px += bw + 10; } }
}
static uint32_t light_icon(Light *l) { return !strcmp(l->kind, "lamp") ? 0xF06B5 : !strcmp(l->kind, "ceiling") ? 0xF0769 : !strcmp(l->kind, "floor") ? 0xF08DD : !strcmp(l->kind, "strip") ? 0xF1051 : 0xF0335; }
static void app_lights(Rory *r) {
    Gfx *g = &r->g; Th t = th(r); header(r, "Iluminación", r->lights_demo ? "Demostración" : NULL);
    if (!r->lights_ok || !r->nlights) { empty(r, 0xF0336, r->lights_ok ? "Aún no hay luces" : "Luces sin conexión", "Vincula tus luces Tuya desde Rory Home Studio. Tus automatizaciones no se modifican."); return; }
    float x = 32; for (int i = 0; i <= r->nrooms; i++) { const char *n = i ? r->rooms[i - 1] : "Todas"; float bw = txt_w(r, n, 500, 16) + 34; if (x + bw > 640) break; button(r, x, 80, bw, 40, n, 0, i == r->room, pick_room, i); x += bw + 8; }
    float y0 = 132, y1 = r->nscenes ? 394 : 456, cw = 196, ch = 84, gap = 10; Clip o = clip(r, 24, y0, 624, y1 - y0); int k = 0;
    for (int i = 0; i < r->nlights; i++) {
        Light *l = &r->lights[i]; if (r->room && strcmp(l->room, r->rooms[r->room - 1])) continue;
        float cx = 32 + (k % 3) * (cw + gap), cy = y0 + (k / 3) * (ch + gap) - r->scroll[APP_LIGHTS]; char b[32]; k++;
        uint32_t lc = l->can_color ? l->color : 0xffffcf7d;
        g_rrect(g, cx, cy, cw, ch, r->cfg.corner, l->on ? t.card2 : t.card); if (l->on) g_rrect(g, cx, cy, MAX(2 * r->cfg.corner, cw * (l->can_bri ? l->bri : 1)), ch, r->cfg.corner, rgba(lc, r->cfg.dark ? .2f : .34f)); if (i == r->light) g_stroke(g, cx, cy, cw, ch, r->cfg.corner, 2, t.accent);
        g_rrect(g, cx + 12, cy + 20, 44, 44, 22, l->on ? lc : t.card2); g_icon(g, cx + 34, cy + 42, light_icon(l), 24, l->on ? (luma(lc) > .5f ? 0xff2a2115 : 0xffffffff) : t.sub);
        txt(r, cx + 66, cy + 32, A_LEFT, l->name, 600, 16, cw - 76, t.text); if (!l->ok) strcpy(b, "No responde"); else if (!l->on) strcpy(b, "Apagada"); else if (l->can_bri) snprintf(b, sizeof b, "%.0f %%", l->bri * 100); else strcpy(b, "Encendida"); txt(r, cx + 66, cy + 55, A_LEFT, b, 400, 14, 0, t.sub);
        hot(r, cx, cy, cw, ch, pick_light, i); hot(r, cx, cy, 62, ch, tap_light, i);
    }
    r->g.clip = o; r->smax = MAX(0, (k + 2) / 3 * (ch + gap) - (y1 - y0));
    x = 32; for (int i = 0; i < r->nscenes; i++) { uint32_t ic = !strcmp(r->scenes[i].icon, "movie") ? 0xF0FCE : !strcmp(r->scenes[i].icon, "night") ? 0xF0F65 : !strcmp(r->scenes[i].icon, "book") ? 0xF14F7 : !strcmp(r->scenes[i].icon, "off") ? 0xF0425 : 0xF05A8; float bw = txt_w(r, r->scenes[i].name, 500, 16) + 62; if (x + bw > 644) break; button(r, x, 406, bw, 44, r->scenes[i].name, ic, 0, run_scene, i); x += bw + 10; }
    r->light = CL(r->light, 0, r->nlights - 1); Light *l = &r->lights[r->light]; float px = 664, pw = W - px - 32, py = 80;
    g_rrect(g, px, py, pw, 374, r->cfg.corner, t.card); txt(r, px + 20, py + 34, A_LEFT, l->name, 600, 20, pw - 108, t.text); txt(r, px + 20, py + 60, A_LEFT, l->room, 400, 15, pw - 108, t.sub); toggle(r, px + pw - 74, py + 44, l->on, tap_light, r->light);
    if (l->can_bri) { txt(r, px + 20, py + 104, A_LEFT, "Brillo", 500, 15, 0, t.sub); char b[16]; snprintf(b, sizeof b, "%.0f %%", l->bri * 100); txt(r, px + pw - 20, py + 104, A_RIGHT, b, 500, 15, 0, t.text); slider(r, px + 20, py + 122, pw - 40, 54, l->on ? l->bri : 0, 0xF00DF, l->on ? (l->can_color ? l->color : 0xffffcf7d) : t.card2, set_bri, r->light); }
    if (l->can_color) { txt(r, px + 20, py + 206, A_LEFT, "Color", 500, 15, 0, t.sub); for (int i = 0; i < 9; i++) { float cx = px + 46 + (i % 5) * 45, cy = py + 246 + (i / 5) * 52; g_rrect(g, cx - 18, cy - 18, 36, 36, 18, hues[i]); if ((hues[i] & 0xffffff) == (l->color & 0xffffff)) g_stroke(g, cx - 22, cy - 22, 44, 44, 22, 2.5f, t.text); hot(r, cx - 22, cy - 25, 44, 50, set_hue, i); } }
    else txt(r, px + 20, py + 214, A_LEFT, l->can_bri ? "Esta luz no admite color" : "Solo encendido y apagado", 400, 15, 0, t.sub);
}
static void app_media(Rory *r) {
    Gfx *g = &r->g; Th t = th(r); header(r, "Multimedia", r->md.demo ? "Demostración" : NULL); if (!r->md.ok) { empty(r, 0xF0387, "Nada en reproducción", "Cuando algo suene en el Echo Show aparecerá aquí."); return; }
    g_shadow(g, 56, 108, 280, 280, r->cfg.corner + 6, 30, .35f); g_vgrad(g, 56, 100, 280, 280, r->cfg.corner + 6, mix(t.accent, 0xffffffff, .2f), mix(t.accent, 0xff160a24, .65f)); g_icon(g, 196, 240, 0xF0387, 120, 0xd9ffffff);
    float x = 384, w = W - x - 56, pos = r->md.pos + (r->md.playing ? (float)(r->now - r->md.at) / 1000 : 0); if (r->md.dur > 0) pos = MIN(pos, r->md.dur); char b[16];
    txt(r, x, 138, A_LEFT, r->md.title, 600, 30, w, t.text); txt(r, x, 176, A_LEFT, r->md.artist, 400, 19, w, t.sub);
    g_rrect(g, x, 222, w, 6, 3, t.card2); if (r->md.dur > 0) g_rrect(g, x, 222, MAX(6, w * pos / r->md.dur), 6, 3, t.accent);
    snprintf(b, sizeof b, "%d:%02d", (int)pos / 60, (int)pos % 60); txt(r, x, 248, A_LEFT, b, 400, 14, 0, t.sub); snprintf(b, sizeof b, "%d:%02d", (int)r->md.dur / 60, (int)r->md.dur % 60); txt(r, x + w, 248, A_RIGHT, b, 400, 14, 0, t.sub);
    float cx = x + w / 2; g_icon(g, cx - 108, 302, 0xF04AE, 44, t.text); hot(r, cx - 150, 262, 84, 80, media, 0); g_rrect(g, cx - 37, 265, 74, 74, 37, t.accent); g_icon(g, cx, 302, r->md.playing ? 0xF03E4 : 0xF040A, 42, t.onacc); hot(r, cx - 44, 258, 88, 88, media, 1); g_icon(g, cx + 108, 302, 0xF04AD, 44, t.text); hot(r, cx + 66, 262, 84, 80, media, 2);
    slider(r, x, 366, w, 40, r->volume, 0xF057E, 0, val, V_VOL);
}
static void app_weather(Rory *r) {
    Gfx *g = &r->g; Th t = th(r); header(r, "Clima", r->wx.demo ? "Demostración" : NULL); if (!r->wx.ok) { empty(r, 0xF0163, "Sin datos del clima", "Elige tu ubicación en Rory Home Studio."); return; }
    uint32_t c, ic = wx_icon(r->wx.icon, &c, r); char b[64]; g_icon(g, 118, 190, ic, 132, c); snprintf(b, sizeof b, "%.0f°", r->wx.t); txt(r, 200, 178, A_LEFT, b, 300, 92, 0, t.text);
    txt(r, 52, 290, A_LEFT, r->wx.desc, 600, 24, 290, t.text); txt(r, 52, 322, A_LEFT, r->wx.place, 400, 17, 290, t.sub); snprintf(b, sizeof b, "Máx %.0f°   Mín %.0f°", r->wx.hi, r->wx.lo); txt(r, 52, 360, A_LEFT, b, 500, 17, 0, t.text); snprintf(b, sizeof b, "Humedad %.0f %%   Viento %.0f km/h", r->wx.hum, r->wx.wind); txt(r, 52, 390, A_LEFT, b, 400, 15, 300, t.sub);
    float x = 372, w = W - x - 32; g_rrect(g, x, 84, w, 136, r->cfg.corner, t.card); int n = MIN(r->wx.nh, 7);
    for (int i = 0; i < n; i++) { float cx = x + w * (i + .5f) / n; txt(r, cx, 106, A_CENTER, r->wx.h[i].label, 400, 14, 0, t.sub); ic = wx_icon(r->wx.h[i].icon, &c, r); g_icon(g, cx, 148, ic, 38, c); snprintf(b, sizeof b, "%.0f°", r->wx.h[i].t); txt(r, cx, 194, A_CENTER, b, 600, 18, 0, t.text); }
    g_rrect(g, x, 232, w, 222, r->cfg.corner, t.card); n = MIN(r->wx.nd, 5); float lo = 99, hi = -99; for (int i = 0; i < n; i++) { lo = MIN(lo, r->wx.d[i].lo); hi = MAX(hi, r->wx.d[i].hi); }
    for (int i = 0; i < n; i++) { float cy = 258 + i * 42.5f, bx = x + 250, bw = w - 320, s = MAX(1, hi - lo); txt(r, x + 22, cy, A_LEFT, r->wx.d[i].label, 500, 17, 110, t.text); ic = wx_icon(r->wx.d[i].icon, &c, r); g_icon(g, x + 156, cy, ic, 30, c); snprintf(b, sizeof b, "%.0f°", r->wx.d[i].lo); txt(r, bx - 14, cy, A_RIGHT, b, 400, 16, 0, t.sub); g_rrect(g, bx, cy - 3, bw, 6, 3, t.card2); g_rrect(g, bx + bw * (r->wx.d[i].lo - lo) / s, cy - 3, MAX(8, bw * (r->wx.d[i].hi - r->wx.d[i].lo) / s), 6, 3, 0xfff2a65a); snprintf(b, sizeof b, "%.0f°", r->wx.d[i].hi); txt(r, x + w - 22, cy, A_RIGHT, b, 600, 16, 0, t.text); }
}
static const uint32_t av_color[] = { 0xff4fb286, 0xfff2b34a, 0xffff6b70 }, av_icono[] = { 0xF05E0, 0xF009E, 0xF0028 };
static int ocupado(Rory *r) { return r->edit || r->dockedit || r->sheet.to > 0 || r->ctl.to > 0 || r->mode == M_CTL; }
static void hace(double ms, char *o, size_t n) { int m = (int)(ms / 60000); if (m < 1) snprintf(o, n, "ahora"); else if (m < 60) snprintf(o, n, "hace %d min", m); else snprintf(o, n, "hace %d h", m / 60); }
enum { N_SILENCIO, N_LEIDOS, N_AJUSTES, N_VER, N_ACTIVO = 10, N_SONIDO, N_PROYECTO, N_HORARIO, N_DESDE_, N_DESDE, N_HASTA_, N_HASTA, N_TIPO = 20, N_SON = 30, N_SEG = 40, N_DIA = 50, N_REG = 60, N_REG_NO, N_REG_SI, N_REG_NEGAR, N_LAP = 70 };
static void av_opt(Rory *r, int a) {
    Avisos *v = &r->av; AvCfg *c = &v->c; int guardar = 1;
    if (a == N_ACTIVO) c->activo = !c->activo; else if (a == N_SONIDO) c->sonido = !c->sonido; else if (a == N_PROYECTO) c->proyecto = !c->proyecto; else if (a == N_HORARIO) c->horario = !c->horario;
    else if (a == N_DESDE_ || a == N_DESDE) c->desde = (c->desde + (a == N_DESDE ? 30 : 1410)) % 1440; else if (a == N_HASTA_ || a == N_HASTA) c->hasta = (c->hasta + (a == N_HASTA ? 30 : 1410)) % 1440;
    else if (a >= N_TIPO && a < N_TIPO + AV_INCIERTO) c->tipos[a - N_TIPO] = !c->tipos[a - N_TIPO]; else if (a >= N_SON && a < N_SON + AV_GRUPOS) c->sonidos[a - N_SON] = !c->sonidos[a - N_SON];
    else if (a >= N_SEG && a < N_SEG + 3) c->segundos = (int[]){ 4, 6, 10 }[a - N_SEG]; else if (a >= N_DIA && a < N_DIA + 7) c->dias ^= 1 << (a - N_DIA);
    else {
        guardar = 0;
        if (a == N_SILENCIO) v->silencio = r->now < v->silencio ? 0 : r->now + 3600e3; else if (a == N_LEIDOS) av_leidos(v); else if (a == N_AJUSTES) { r->page = 7; open_app(r, APP_SETTINGS); } else if (a == N_VER) open_app(r, APP_AVISOS);
        else if (a == N_REG) event(r, "{\"ev\":\"registro\",\"op\":\"abrir\"}"); else if (a == N_REG_NO) event(r, "{\"ev\":\"registro\",\"op\":\"cancelar\"}"); else if (a == N_REG_SI) event(r, "{\"ev\":\"registro\",\"op\":\"permitir\"}"); else if (a == N_REG_NEGAR) event(r, "{\"ev\":\"registro\",\"op\":\"rechazar\"}");
        else if (a >= N_LAP && a < N_LAP + v->nl) {
            AvLap *l = &v->l[a - N_LAP]; if (!strcmp(r->quitar, l->id) && r->now - r->quitar_t < 4000) { event(r, "{\"ev\":\"laptop_quitar\",\"id\":\"%s\"}", l->id); *r->quitar = 0; } else { snprintf(r->quitar, sizeof r->quitar, "%s", l->id); r->quitar_t = r->now; }
        }
    }
    if (guardar) event(r, "{\"ev\":\"avisos_cfg\"}");
    dirty(r);
}
static void av_fila(Rory *r, int i) { if (i < r->av.n) { av_leido(&r->av, &r->av.v[i]); dirty(r); } }
static void app_avisos(Rory *r) {
    Gfx *g = &r->g; Th t = th(r); Avisos *a = &r->av; static const char *mudo[] = { 0, "No molestar", "Silenciado", "Horario silencioso" }; int callado = av_callado(a, r->now, &r->tm), en = 0; char b[160]; for (int i = 0; i < a->nl; i++) en += a->l[i].enlinea;
    if (callado) snprintf(b, sizeof b, "%s", mudo[callado]); else if (!a->nl) strcpy(b, "Sin laptops"); else if (!en) strcpy(b, "Sin conexión con la laptop"); else if (en == 1 && a->nl == 1) snprintf(b, sizeof b, "Conectado a %s", a->l[0].nombre); else snprintf(b, sizeof b, "%d de %d laptops", en, a->nl);
    header(r, "Avisos", b); float y0 = 80, y1 = 396; Clip o = clip(r, 24, y0, W - 48, y1 - y0); int idx[AV_MAX]; for (int i = 0; i < a->n; i++) { int k = i; while (k && a->v[idx[k - 1]].t < a->v[i].t) { idx[k] = idx[k - 1]; k--; } idx[k] = i; }
    for (int q = 0; q < a->n; q++) {
        Aviso *v = &a->v[idx[q]]; float y = y0 + q * 76 - r->scroll[APP_AVISOS]; if (y > y1 || y < y0 - 76) continue;
        int apagado = v->resuelto || v->leido, d = av_dudoso(a, v); uint32_t c = av_color[av_grupo(v->tipo)]; float al = g->alpha; g_rrect(g, 32, y, W - 64, 70, MIN(18, r->cfg.corner), apagado ? t.card : t.card2); g->alpha = al * (apagado ? .6f : 1); g_rrect(g, 46, y + 14, 6, 42, 3, c);
        av_titulo(v, b, sizeof b); txt(r, 70, y + 24, A_LEFT, b, 600, 19, 580, t.text); av_detalle(a, v, b, sizeof b); txt(r, 70, y + 50, A_LEFT, b, 400, 16, 580, t.sub); hace(r->now - v->t, b, sizeof b); txt(r, W - 52, y + 24, A_RIGHT, b, 400, 16, 0, t.sub);
        txt(r, W - 52, y + 50, A_RIGHT, v->resuelto ? "Resuelto" : d ? "Sin confirmar" : v->leido ? "Leído" : av_grupo(v->tipo) == AV_G_PERMISO ? "Pendiente" : "Nuevo", 500, 15, 0, apagado || d ? t.sub : c); g->alpha = al; hot(r, 32, y, W - 64, 70, av_fila, idx[q]);
    }
    g->clip = o; r->smax = MAX(0, a->n * 76 - (y1 - y0)); if (!a->n) empty(r, 0xF009C, "No hay avisos", a->nl ? "Aquí aparecerán los avisos de tus agentes durante 24 horas." : "Registra tu laptop en Ajustes › Avisos para recibir los avisos de tus agentes.");
    button(r, 32, 406, 220, 48, r->now < a->silencio ? "Volver a avisar" : "Silenciar 1 hora", r->now < a->silencio ? 0xF009A : 0xF009B, r->now < a->silencio, av_opt, N_SILENCIO); if (av_pendientes(a, NULL)) button(r, 266, 406, 200, 48, "Marcar leídos", 0xF012C, 0, av_opt, N_LEIDOS); button(r, W - 32 - 150, 406, 150, 48, "Ajustes", 0xF0493, 0, av_opt, N_AJUSTES);
}
/* El aviso busca un hueco que no tape ningún elemento del inicio ni la zona del dock. Si no lo hay, queda solo el indicador. */
static int hueco(Rory *r, float x, float y, float w, float h) { for (int i = 0; i < r->cfg.nel; i++) { El *e = &r->cfg.el[i]; if (e->visible && x < e->bx + e->bw + 8 && x + w > e->bx - 8 && y < e->by + e->bh + 8 && y + h > e->by - 8) return 0; } return 1; }
static int sitio(Rory *r) {
    Config *c = &r->cfg; float h = 84, fondo = H - (c->dock.size + 28 + (c->dock.labels ? 18 : 0) + c->dock.margin) - 10; r->ban.h = h; if (r->app.to > 0) { r->ban.w = 560; r->ban.x = 200; r->ban.y = 24; return 1; }
    static const float an[] = { 560, 440, 340 }; for (int k = 0; k < 3; k++) for (float y = 24; y + h <= fondo; y += 6) { float m = (W - an[k]) / 2; for (float d = 0; d <= m - 24; d += 12) for (int s = -1; s <= 1; s += 2) if (hueco(r, m + s * d, y, an[k], h)) { r->ban.w = an[k]; r->ban.x = m + s * d; r->ban.y = y; return 1; } }
    return 0;
}
static void ban_toca(Rory *r, int cerrar) { Avisos *a = &r->av; Aviso *v = av_busca(a, r->ban.lap, r->ban.id); a->ban.n = 0; if (cerrar) { if (v && r->ban.n == 1) av_leido(a, v); dirty(r); } else open_app(r, APP_AVISOS); }
static void draw_aviso(Rory *r) {
    float p = r->aviso.v; if (p <= .01f || !r->ban.w) return;
    Gfx *g = &r->g; Th t = th(r); float al = g->alpha, x = r->ban.x, y = r->ban.y - 16 * (1 - MIN(1, p)), w = r->ban.w, h = r->ban.h; g->alpha = al * CL(p, 0, 1); g_shadow(g, x, y + 5, w, h, 24, 20, .35f); g_glass(g, x, y, w, h, 24, rgba(t.tint, .86f)); g_stroke(g, x, y, w, h, 24, 1, t.line);
    uint32_t c = av_color[r->ban.grupo]; g_rrect(g, x + 14, y + 16, 6, h - 32, 3, c); g_icon(g, x + 46, y + h / 2, av_icono[r->ban.grupo], 30, c); txt(r, x + 76, y + 31, A_LEFT, r->ban.titulo, 600, 20, w - 136, t.text); txt(r, x + 76, y + 58, A_LEFT, r->ban.detalle, 400, 16, w - 136, t.sub); g_icon(g, x + w - 32, y + h / 2, 0xF0156, 24, t.sub); g->alpha = al;
    if (r->aviso.to > 0) { hot(r, x, y, w - 60, h, ban_toca, 0); hot(r, x + w - 60, y, 60, h, ban_toca, 1); }
}
static void draw_marca(Rory *r) { /* indicador de pendientes */
    int gr, n = av_pendientes(&r->av, &gr); if (!n || r->edit || r->studio) return;
    Gfx *g = &r->g; Th t = th(r); static const float px[] = { 24, W - 24 - 84, 24, W - 24 - 84 }, py[] = { 26, 26, 402, 402 }; char b[8]; snprintf(b, sizeof b, n > 9 ? "9+" : "%d", n);
    for (int i = 0; i < 4; i++) if (hueco(r, px[i], py[i], 84, 44)) { g_glass(g, px[i], py[i], 84, 44, 22, rgba(t.tint, .7f)); g_icon(g, px[i] + 26, py[i] + 22, 0xF009A, 22, av_color[gr]); txt(r, px[i] + 54, py[i] + 22, A_CENTER, b, 600, 18, 0, t.text); hot(r, px[i] - 10, py[i] - 6, 104, 58, av_opt, N_VER); return; }
    g_rrect(g, W - 20, 28, 12, 12, 6, av_color[gr]); hot(r, W - 60, 20, 60, 52, av_opt, N_VER);
}
static void avisos_paso(Rory *r, double epoch) { /* lo que cambió en los avisos, llevado a la pantalla */
    Avisos *a = &r->av; if (av_paso(a, r->now, epoch, &r->tm, ocupado(r))) dirty(r);
    if (a->ban.n && (a->ban.id != r->ban.id || strcmp(a->ban.lap, r->ban.lap) || a->ban.n != r->ban.n || !r->aviso.to)) {
        Aviso *v = av_busca(a, a->ban.lap, a->ban.id); strcpy(r->ban.lap, a->ban.lap); r->ban.id = a->ban.id; r->ban.n = a->ban.n; r->ban.grupo = av_grupo(v->tipo); av_titulo(v, r->ban.titulo, sizeof r->ban.titulo); char d[130]; av_detalle(a, v, d, sizeof d); if (a->ban.n > 1) snprintf(r->ban.detalle, sizeof r->ban.detalle, "%s · y %d más", d, a->ban.n - 1); else snprintf(r->ban.detalle, sizeof r->ban.detalle, "%s", d);
        if (!sitio(r)) r->ban.w = 0;
        r->aviso.to = 1; dirty(r);
    }
    if (!a->ban.n && r->aviso.to > 0) { r->aviso.to = 0; dirty(r); }
    if (*r->quitar && r->now - r->quitar_t > 4000) { *r->quitar = 0; dirty(r); }
}
static void hora(Rory *r, float rx, float cy, int m, int menos) { Th t = th(r); char b[24]; snprintf(b, sizeof b, "%02d:%02d", m / 60, m % 60); button(r, rx - 190, cy - 20, 54, 40, NULL, 0xF0374, 0, av_opt, menos); txt(r, rx - 95, cy, A_CENTER, b, 600, 18, 0, t.text); button(r, rx - 54, cy - 20, 54, 40, NULL, 0xF0415, 0, av_opt, menos + 1); }
static float row(Rory *r, float *y, const char *s);
static void page_avisos(Rory *r, float *y, float rx, float sw) {
    Th t = th(r); Avisos *a = &r->av; AvCfg *c = &a->c; float cy; char b[120];
    if (!strcmp(r->reg.estado, "codigo")) {
        txt(r, 320, 112, A_LEFT, "Registrar una laptop", 600, 20, 0, t.text); txt(r, 320, 142, A_LEFT, "En la laptop, ejecuta esta orden y escribe el código:", 400, 16, 0, t.sub); snprintf(b, sizeof b, "rory-enlace-echo registrar %s", r->sys.addr); g_label(&r->g, 320, 174, A_LEFT, b, F_MONO, 400, 15, 590, t.text);
        g_rrect(&r->g, 320, 198, W - 368, 66, MIN(18, r->cfg.corner), t.card2); g_label(&r->g, (W + 272) / 2.f, 231, A_CENTER, r->reg.codigo, F_MONO, 400, 27, 0, t.text); txt(r, 320, 296, A_LEFT, "Sirve una sola vez y caduca a los 2 minutos.", 400, 16, 0, t.sub); button(r, 320, 330, 160, 46, "Cancelar", 0, 0, av_opt, N_REG_NO); return;
    }
    if (!strcmp(r->reg.estado, "confirmar")) {
        snprintf(b, sizeof b, "¿Permitir avisos de «%s»?", r->reg.nombre); txt(r, 320, 122, A_LEFT, b, 600, 21, 590, t.text); txt(r, 320, 158, A_LEFT, "Podrá mostrar avisos en esta pantalla. No podrá controlarla", 400, 16, 0, t.sub); txt(r, 320, 182, A_LEFT, "ni recibirá órdenes desde aquí.", 400, 16, 0, t.sub);
        button(r, 320, 224, 160, 50, "Permitir", 0, 1, av_opt, N_REG_SI); button(r, 494, 224, 160, 50, "Rechazar", 0, 0, av_opt, N_REG_NEGAR); return;
    }
    if (!strcmp(r->reg.estado, "guardando")) { txt(r, 320, 122, A_LEFT, "Guardando la clave en la laptop…", 600, 20, 0, t.text); return; }
    cy = row(r, y, "Mostrar avisos"); toggle(r, rx - 54, cy, c->activo, av_opt, N_ACTIVO); cy = row(r, y, "Sonidos"); toggle(r, rx - 54, cy, c->sonido, av_opt, N_SONIDO);
    cy = row(r, y, "Tiempo en pantalla"); { static const char *n[] = { "4 s", "6 s", "10 s" }; segment(r, rx - sw, cy - 20, sw, n, 3, c->segundos <= 4 ? 0 : c->segundos <= 7 ? 1 : 2, av_opt, N_SEG); }
    cy = row(r, y, "Mostrar el proyecto"); toggle(r, rx - 54, cy, c->proyecto, av_opt, N_PROYECTO);
    static const char *n[] = { "Tarea terminada", "Espera tu respuesta", "Error", "Límite de uso", "Permiso, al pedirlo", "Permiso sin responder (15 min)" }, *s[] = { "Sonido al terminar", "Sonido de permisos y preguntas", "Sonido de errores y límites" };
    txt(r, 320, *y + 22, A_LEFT, "Qué avisar", 600, 14, 0, t.sub); *y += 36; for (int i = 0; i < AV_INCIERTO; i++) { cy = row(r, y, n[i]); toggle(r, rx - 54, cy, c->tipos[i], av_opt, N_TIPO + i); }
    txt(r, 320, *y + 22, A_LEFT, "Qué sonido usar", 600, 14, 0, t.sub); *y += 36; for (int i = 0; i < AV_GRUPOS; i++) { cy = row(r, y, s[i]); toggle(r, rx - 54, cy, c->sonidos[i], av_opt, N_SON + i); }
    txt(r, 320, *y + 22, A_LEFT, "Horario silencioso", 600, 14, 0, t.sub); *y += 36; cy = row(r, y, "Solo el indicador, sin sonido"); toggle(r, rx - 54, cy, c->horario, av_opt, N_HORARIO);
    if (c->horario) { cy = row(r, y, "Desde"); hora(r, rx, cy, c->desde, N_DESDE_); cy = row(r, y, "Hasta"); hora(r, rx, cy, c->hasta, N_HASTA_); cy = row(r, y, "Días"); static const char *d[] = { "L", "M", "X", "J", "V", "S", "D" }; for (int i = 0; i < 7; i++) button(r, rx - 7 * 48 + i * 48 + 4, cy - 20, 44, 40, d[i], 0, c->dias >> i & 1, av_opt, N_DIA + i); }
    txt(r, 320, *y + 22, A_LEFT, "Laptops registradas", 600, 14, 0, t.sub); *y += 36;
    for (int i = 0; i < a->nl; i++) { AvLap *l = &a->l[i]; int q = !strcmp(r->quitar, l->id); cy = *y + 28; *y += 58; txt(r, 320, cy - 10, A_LEFT, l->nombre, 500, 17, 340, t.text); if (l->enlinea) strcpy(b, "Conectada"); else snprintf(b, sizeof b, "Sin conexión%s%s", *l->ultima ? " · última vez: " : "", l->ultima); txt(r, 320, cy + 12, A_LEFT, b, 400, 14, 0, l->enlinea ? av_color[0] : t.sub); button(r, rx - (q ? 220 : 100), cy - 20, q ? 220 : 100, 40, q ? "Toca otra vez para quitar" : "Quitar", 0, q, av_opt, N_LAP + i); }
    if (a->nl < AV_LAPS) { button(r, 320, *y + 6, 220, 46, "Registrar laptop", 0xF0415, 1, av_opt, N_REG); } else txt(r, 320, *y + 28, A_LEFT, "Quita una laptop para registrar otra.", 400, 15, 0, t.sub);
    button(r, rx - 150, *y + 6, 150, 46, "Ver avisos", 0xF009A, 0, av_opt, N_VER); *y += 60;
}
static float row(Rory *r, float *y, const char *s) { Th t = th(r); float c = *y + 28; txt(r, 320, c, A_LEFT, s, 500, 17, 0, t.text); *y += 58; return c; }
static void app_settings(Rory *r) {
    Gfx *g = &r->g; Th t = th(r); Config *c = &r->cfg; header(r, "Ajustes", NULL); El *k = clock_el(r);
    static const char *pg[] = { "Apariencia", "Fondo", "Reloj", "Dock", "Animaciones", "Rory Studio", "Sistema", "Avisos" }; static const uint32_t pi[] = { 0xF03D8, 0xF02E9, 0xF0150, 0xF10A9, 0xF093A, 0xF0339, 0xF02FD, 0xF009A };
    static const int orden[] = { 0, 1, 2, 3, 4, 7, 5, 6 };
    for (int q = 0; q < PAGES; q++) { int i = orden[q]; float y = 80 + q * 47; if (i == r->page) g_rrect(g, 24, y, 246, 45, MIN(18, c->corner), t.card2); g_icon(g, 50, y + 22.5f, pi[i], 24, i == r->page ? t.accent : t.sub); txt(r, 76, y + 22.5f, A_LEFT, pg[i], i == r->page ? 600 : 500, 17, 0, t.text); hot(r, 24, y, 246, 47, opt, O_PAGE + i); }
    g_rrect(g, 290, 80, W - 290 - 24, 374, c->corner, t.card); Clip o = clip(r, 290, 82, W - 314, 370); float y = 88 - r->scroll[APP_SETTINGS], y0 = y, cy, rx = W - 48, sw = 330;
    switch (r->page) {
    case 0:
        cy = row(r, &y, "Tema oscuro"); toggle(r, rx - 54, cy, c->dark, opt, O_MODE);
        cy = row(r, &y, "Color"); for (int i = 0; i < 9; i++) { float cx = rx - 18 - (8 - i) * 42; g_rrect(g, cx - 14, cy - 14, 28, 28, 14, accents[i]); if (accents[i] == c->accent) g_stroke(g, cx - 18, cy - 18, 36, 36, 18, 2.5f, t.text); hot(r, cx - 21, cy - 26, 42, 52, opt, O_ACCENT + i); }
        cy = row(r, &y, "Iconos"); { static const char *n[] = { "Color", "Cristal", "Planos" }; segment(r, rx - sw, cy - 20, sw, n, 3, c->icons, opt, O_ICONS); }
        cy = row(r, &y, "Iconos de contorno"); toggle(r, rx - 54, cy, c->outline, opt, O_OUTLINE);
        cy = row(r, &y, "Tipografía"); { static const char *n[] = { "Adwaita", "Cantarell", "Fira", "Serif", "Mono" }; segment(r, rx - 440, cy - 20, 440, n, 5, c->font, opt, O_FONT); }
        cy = row(r, &y, "Transparencia"); slider(r, rx - sw, cy - 17, sw, 34, c->glass, 0, 0, val, V_GLASS);
        cy = row(r, &y, "Esquinas"); slider(r, rx - sw, cy - 17, sw, 34, c->corner / 40, 0, 0, val, V_CORNER); break;
    case 1:
        y += 8; for (int i = 0; i < scene_count(); i++) {
            float bx = 310 + (i % 4) * 152, by = y + (i / 4) * 98; Surf *s = &r->thumb[i]; if (!s->px) { *s = surf_new(140, 70); scene_draw(s, i, 2.5f); }
            g_layer(g, s, bx, by, 140, 70, MIN(14, c->corner)); if (c->wall.kind == 0 && !strcmp(scene_id(i), c->wall.scene)) g_stroke(g, bx - 3, by - 3, 146, 76, MIN(17, c->corner + 3), 2.5f, t.accent); txt(r, bx + 70, by + 82, A_CENTER, scene_name(i), 500, 13, 0, t.sub); hot(r, bx, by, 146, 94, opt, O_SCENE + i);
        }
        y += (scene_count() + 3) / 4 * 98 + 4; cy = row(r, &y, "Oscurecer"); slider(r, rx - sw, cy - 17, sw, 34, c->wall.dim / .9f, 0, 0, val, V_WDIM); cy = row(r, &y, "Desenfocar"); slider(r, rx - sw, cy - 17, sw, 34, c->wall.blur, 0, 0, val, V_WBLUR);
        cy = row(r, &y, "Fondo animado"); toggle(r, rx - 54, cy, c->wall.animated, opt, O_ANIM); txt(r, 320, cy + 26, A_LEFT, "Disponible en Aurora, Crepúsculo, Papel y Grafito", 400, 13, 0, t.sub); y += 12; break;
    case 2:
        if (!k) { txt(r, 320, 120, A_LEFT, "No hay ningún reloj en la pantalla de inicio", 400, 17, 0, t.sub); break; }
        cy = row(r, &y, "Estilo"); { static const char *n[] = { "Digital", "Apilado", "Analógico" }; segment(r, rx - sw, cy - 20, sw, n, 3, k->style, opt, O_STYLE); }
        cy = row(r, &y, "Tamaño"); slider(r, rx - sw, cy - 17, sw, 34, (k->size - 60) / 200, 0, 0, val, V_CSIZE); cy = row(r, &y, "Formato de 24 horas"); toggle(r, rx - 54, cy, k->h24, opt, O_H24); cy = row(r, &y, "Mostrar segundos"); toggle(r, rx - 54, cy, k->seconds, opt, O_SECS);
        y += 10; button(r, 320, y, 260, 46, "Editar pantalla de inicio", 0, 1, opt, O_EDIT); y += 60; break;
    case 3:
        cy = row(r, &y, "Posición"); { static const char *n[] = { "Izquierda", "Centro", "Derecha" }; segment(r, rx - sw, cy - 20, sw, n, 3, c->dock.pos, opt, O_DPOS); }
        cy = row(r, &y, "Tamaño de los iconos"); slider(r, rx - sw, cy - 17, sw, 34, (c->dock.size - 48) / 48, 0, 0, val, V_DSIZE); cy = row(r, &y, "Opacidad del panel"); slider(r, rx - sw, cy - 17, sw, 34, c->dock.opacity, 0, 0, val, V_DOP); cy = row(r, &y, "Nombres de las aplicaciones"); toggle(r, rx - 54, cy, c->dock.labels, opt, O_LABELS);
        y += 10; button(r, 320, y, 230, 46, "Ordenar aplicaciones", 0, 1, opt, O_DEDIT); y += 60; break;
    case 4: cy = row(r, &y, "Movimiento"); { static const char *n[] = { "Suave", "Elástico", "Ninguno" }; segment(r, rx - sw, cy - 20, sw, n, 3, c->motion.style, opt, O_MOTION); } cy = row(r, &y, "Velocidad"); slider(r, rx - sw, cy - 17, sw, 34, (c->motion.speed - .4f) / 2.1f, 0, 0, val, V_SPEED); break;
    case 5:
        txt(r, 320, 122, A_LEFT, "Vincular con la laptop", 600, 20, 0, t.text); txt(r, 320, 152, A_LEFT, "En Rory Home Studio, abre Dispositivo y escribe estos datos:", 400, 16, 0, t.sub);
        if (*r->sys.code) { g_rrect(g, 320, 178, W - 320 - 48, 66, MIN(18, c->corner), t.card2); g_label(g, (320 + W - 48) / 2.f, 211, A_CENTER, r->sys.code, F_MONO, 400, 27, 0, t.text); txt(r, 320, 276, A_LEFT, "Dirección", 500, 16, 0, t.sub); txt(r, 430, 276, A_LEFT, r->sys.addr, 600, 17, 0, t.text); txt(r, 320, 308, A_LEFT, "Última conexión", 500, 16, 0, t.sub); txt(r, 460, 308, A_LEFT, *r->sys.peer ? r->sys.peer : "Ninguna", 600, 17, 0, t.text); }
        else txt(r, 320, 210, A_LEFT, "La sincronización está desactivada.", 500, 17, 0, t.text);
        break;
    case 6:
        txt(r, 320, 120, A_LEFT, "Rory Home OS 0.3.0", 600, 20, 0, t.text); txt(r, 320, 150, A_LEFT, "Se ejecuta como complemento de TECHO5, sin modificar el sistema.", 400, 16, 0, t.sub);
        if (r->confirm && r->now - r->confirm_t > 4000) r->confirm = 0;
        y = 186; button(r, 320, y, 250, 48, "Volver a TECHO5", 0xF0206, 0, opt, O_EXIT); button(r, 584, y, 300, 48, r->confirm ? "Toca otra vez para confirmar" : "Restaurar el diseño original", r->confirm ? 0 : 0xF099B, r->confirm, opt, O_RESET); y = y0; break;
    case 7: page_avisos(r, &y, rx, sw); break;
    }
    r->g.clip = o; r->smax = MAX(0, y - y0 + 16 - 370);
}
static void draw_app(Rory *r) {
    Th t = th(r); r->smax = 0; g_glass(&r->g, 0, 0, W, H, 0, rgba(t.tint, r->cfg.dark ? .74f : .7f));
    switch (r->appid) { case APP_ASSISTANT: app_assistant(r); break; case APP_LIGHTS: app_lights(r); break; case APP_MEDIA: app_media(r); break; case APP_WEATHER: app_weather(r); break; case APP_AVISOS: app_avisos(r); break; default: app_settings(r); }
    g_rrect(&r->g, W / 2.f - 62, H - 12, 124, 5, 2.5f, rgba(t.text, .55f));
}

/* ---------- centro de control, hojas y editor ---------- */
static void draw_ctl(Rory *r) {
    float p = r->ctl.v; if (p <= .001f) return;
    Gfx *g = &r->g; Th t = th(r); g_rrect(g, 0, 0, W, H, 0, rgba(0, .45f * MIN(1, p)));
    float w = 760, x = (W - w) / 2, y = -CTL_H - 12 + (CTL_H + 28) * p; char b[64]; g_shadow(g, x, y, w, CTL_H, r->cfg.corner + 8, 26, .4f); g_glass(g, x, y, w, CTL_H, r->cfg.corner + 8, t.tint); g_stroke(g, x, y, w, CTL_H, r->cfg.corner + 8, 1, t.line);
    snprintf(b, sizeof b, "%02d:%02d", r->tm.tm_hour, r->tm.tm_min); float tw = txt(r, x + 28, y + 36, A_LEFT, b, 600, 22, 0, t.text); snprintf(b, sizeof b, "%s %d de %s", dias[r->tm.tm_wday], r->tm.tm_mday, meses[r->tm.tm_mon]); txt(r, x + 44 + tw, y + 36, A_LEFT, b, 400, 17, 0, t.sub);
    g_icon(g, x + w - 40, y + 36, r->sys.wifi ? 0xF05A9 : 0xF05AA, 22, t.text); g_icon(g, x + w - 74, y + 36, r->ai.online ? 0xF1719 : 0xF171A, 22, r->ai.online ? t.accent : t.sub);
    { int gr, np = av_pendientes(&r->av, &gr), cl = av_callado(&r->av, r->now, &r->tm); g_icon(g, x + w - 112, y + 36, cl ? 0xF009B : 0xF009A, 22, np ? av_color[gr] : t.text); hot(r, x + w - 138, y + 10, 48, 52, av_opt, N_VER); }
    int non = lights_on(r); struct { const char *n; uint32_t i; int on, a; } k[] = { { "Tema oscuro", 0xF050E, r->cfg.dark, O_MODE }, { "Luz cálida", 0xF059A, r->warm, O_WARM }, { "Apagar luces", non ? 0xF0335 : 0xF0336, non > 0, O_ALLOFF }, { "Editar inicio", 0xF03EB, 0, O_EDIT }, { "Ajustes", 0xF0493, 0, O_SETTINGS }, { "TECHO5", 0xF0206, 0, O_EXIT } };
    for (int i = 0; i < 6; i++) { float cw = 142, ch = 104, cx = x + 24 + (i % 3) * (cw + 12), cy = y + 68 + (i / 3) * (ch + 12); g_rrect(g, cx, cy, cw, ch, r->cfg.corner, k[i].on ? t.accent : t.card2); if (pressed(r, cx, cy, cw, ch)) g_rrect(g, cx, cy, cw, ch, r->cfg.corner, rgba(t.text, .12f)); g_icon(g, cx + 28, cy + 34, k[i].i, 30, k[i].on ? t.onacc : t.text); txt(r, cx + 16, cy + 78, A_LEFT, k[i].n, 500, 16, cw - 24, k[i].on ? t.onacc : t.text); hot(r, cx, cy, cw, ch, opt, k[i].a); }
    float sx = x + 498, sw = w - 498 - 24; txt(r, sx, y + 80, A_LEFT, "Luminosidad", 500, 15, 0, t.sub); slider(r, sx, y + 98, sw, 62, 1 - r->dim, 0xF00DF, r->cfg.dark ? 0xffe9ecf3 : 0xff3a3f4b, val, V_DIM); txt(r, sx, y + 190, A_LEFT, "Volumen", 500, 15, 0, t.sub); slider(r, sx, y + 208, sw, 62, r->volume, r->volume > 0 ? 0xF057E : 0xF0581, 0, val, V_VOL);
    g_rrect(g, W / 2.f - 30, y + CTL_H - 13, 60, 4, 2, t.sub);
}
static void sheet_close(Rory *r, int a) { (void)a; r->sheet.to = 0; dirty(r); }
static void el_add(Rory *r, int t) {
    Config *c = &r->cfg; if (c->nel >= MAX_EL) { toast(r, "No caben más widgets"); return; }
    El *e = &c->el[c->nel]; el_default(e, t); for (int n = 2, i = 0; i < c->nel; i++) if (!strcmp(c->el[i].id, e->id)) { snprintf(e->id, sizeof e->id, "%s-%d", el_types[t], n++); i = -1; }
    if (t == E_FORECAST) e->y = 400;
    c->nel++; r->sheet.to = 0; r->sel = -1; select_el(r, c->nel - 1); changed(r, 0);
}
static void el_color(Rory *r, int i) { if (r->sel >= 0) r->cfg.el[r->sel].color = i < 0 ? 0 : accents[i]; r->sheet.to = 0; changed(r, 0); }
static void draw_sheet(Rory *r) {
    float p = r->sheet.v; if (p <= .001f) return;
    Gfx *g = &r->g; Th t = th(r); g_rrect(g, 0, 0, W, H, 0, rgba(0, .45f * MIN(1, p))); hot(r, 0, 0, W, H, sheet_close, 0);
    float w = 720, h = 214, x = (W - w) / 2, y = H - (h + 24) * p; g_glass(g, x, y, w, h, r->cfg.corner + 6, t.tint); g_stroke(g, x, y, w, h, r->cfg.corner + 6, 1, t.line); hot(r, x, y, w, h, NULL, 0); g_icon(g, x + w - 36, y + 36, 0xF0156, 26, t.sub); hot(r, x + w - 66, y, 66, 66, sheet_close, 0);
    txt(r, x + 28, y + 36, A_LEFT, r->sheetkind == SH_APPS ? "Añadir al dock" : r->sheetkind == SH_COLOR ? "Color" : "Añadir widget", 600, 20, 0, t.text); float cx = x + 74;
    if (r->sheetkind == SH_APPS) for (int a = 0; a < APP_COUNT; a++) { int in = 0; for (int i = 0; i < r->cfg.dock.n; i++) in |= r->cfg.dock.items[i] == a; if (in) continue; app_icon(r, cx, y + 110, 72, a); txt(r, cx, y + 172, A_CENTER, app_names[a], 500, 14, 0, t.text); hot(r, cx - 54, y + 66, 108, 124, dock_add, a); cx += 116; }
    else if (r->sheetkind == SH_WIDGETS) { static const uint32_t ic[] = { 0xF0150, 0xF00ED, 0xF0595, 0xF0590, 0xF09A9, 0xF0335 }; for (int a = 0; a < E_TYPES; a++) { g_rrect(g, cx - 36, y + 74, 72, 72, 20, t.card2); g_icon(g, cx, y + 110, ic[a], 36, t.text); txt(r, cx, y + 172, A_CENTER, el_names[a], 500, 14, 0, t.text); hot(r, cx - 54, y + 66, 112, 124, el_add, a); cx += 114; } }
    else { cx = x + 60; g_stroke(g, cx - 24, y + 88, 48, 48, 24, 2, t.sub); txt(r, cx, y + 112, A_CENTER, "Auto", 500, 13, 0, t.text); hot(r, cx - 32, y + 76, 64, 72, el_color, -1); for (int i = 0; i < 9; i++) { cx += 66; g_rrect(g, cx - 24, y + 88, 48, 48, 24, accents[i]); hot(r, cx - 32, y + 76, 64, 72, el_color, i); } }
}
enum { T_ADD, T_COLOR, T_WEIGHT, T_STYLE, T_DEL, T_DONE };
static void tool(Rory *r, int a) {
    El *e = r->sel >= 0 ? &r->cfg.el[r->sel] : NULL;
    if (a == T_ADD) open_sheet(r, SH_WIDGETS); else if (a == T_COLOR) open_sheet(r, SH_COLOR); else if (a == T_DONE) set_edit(r, 0);
    else if (e && a == T_WEIGHT) { e->weight = e->weight >= 700 ? 200 : e->weight + 100; changed(r, 0); }
    else if (e && a == T_STYLE) { e->style = (e->style + 1) % (e->type == E_CLOCK ? 3 : 2); changed(r, 0); }
    else if (e && a == T_DEL) { int i = r->sel; memmove(&r->cfg.el[i], &r->cfg.el[i + 1], (r->cfg.nel - i - 1) * sizeof(El)); r->cfg.nel--; select_el(r, -1); changed(r, 0); }
}
static void draw_edit(Rory *r) {
    if (!r->edit) return;
    Gfx *g = &r->g; Th t = th(r); if (!r->studio) g_stroke(g, 3, 3, W - 6, H - 6, 18, 2, rgba(t.accent, .7f));
    if (r->guide_x) g_line(g, r->guide_x, 0, r->guide_x, H, 1.4f, rgba(t.accent, .9f));
    if (r->guide_y) g_line(g, 0, r->guide_y, W, r->guide_y, 1.4f, rgba(t.accent, .9f));
    for (int i = 0; i < r->cfg.nel; i++) { El *e = &r->cfg.el[i]; int s = i == r->sel; float p = 8; g_stroke(g, e->bx - p, e->by - p, e->bw + 2 * p, e->bh + 2 * p, 10, s ? 2 : 1, s ? t.accent : 0x66ffffff); if (s) { float hx = e->bx + e->bw + p, hy = e->by + e->bh + p; g_rrect(g, hx - 11, hy - 11, 22, 22, 11, 0xffffffff); g_rrect(g, hx - 7, hy - 7, 14, 14, 7, t.accent); } }
    if (r->studio) return;
    float n = r->sel >= 0 ? 6 : 2, w = r->sel >= 0 ? 5 * 58 + 116 : 290, x = (W - w) / 2, y = r->sel >= 0 && r->cfg.el[r->sel].by > 250 ? 14 : H - 78; (void)n;
    g_shadow(g, x, y + 4, w, 62, 31, 18, .35f); g_glass(g, x, y, w, 62, 31, t.tint); g_stroke(g, x, y, w, 62, 31, 1, t.line); hot(r, x, y, w, 62, NULL, 0);
    if (r->sel < 0) button(r, x + 8, y + 8, 160, 46, "Añadir widget", 0xF0415, 0, tool, T_ADD);
    else { static const uint32_t ic[] = { 0xF0415, 0xF03D8, 0xF027F, 0xF0674, 0xF01B4 }; for (int i = 0; i < 5; i++) { float cx = x + 38 + i * 58; g_icon(g, cx, y + 31, ic[i], 26, i == 4 ? 0xffff7b80 : t.text); hot(r, cx - 29, y, 58, 62, tool, i); } }
    button(r, x + w - 112, y + 8, 104, 46, "Listo", 0, 1, tool, T_DONE);
}

static void render(Rory *r) {
    Gfx *g = &r->g; if (r->wall_dirty) { draw_wall(r); r->wall_dirty = 0; r->base_dirty = 1; }
    if (r->base_dirty) { r->hots = 0; draw_base(r); r->base_dirty = 0; r->stale = 1; }
    r->nhot = 0; r->hots = 1; g->s = &r->out; g->clip = (Clip){ 0, 0, W, H }; g->alpha = 1; float p = r->app.v;
    if (p < 1) {
        memcpy(r->out.px, r->base.px, W * H * 4); r->hots = p <= 0; draw_edit(r); draw_marca(r); draw_dock(r);
        if (p > 0) {
            g_rrect(g, 0, 0, W, H, 0, rgba(0, .5f * p)); r->hots = 0; if (r->stale) { g->s = &r->appl; draw_app(r); g->s = &r->out; r->stale = 0; } float f = r->from[2], q = CL(p, 0, 1), w = f + (W - f) * q, h = f + (H - f) * q, cx = r->from[0] + (W / 2.f - r->from[0]) * q, cy = r->from[1] + (H / 2.f - r->from[1]) * q;
            g->alpha = MIN(1, q * 4); g_layer(g, &r->appl, cx - w / 2, cy - h / 2, w, h, f * .29f + 26 * (1 - q) * q * 4); g->alpha = 1;
        }
    } else draw_app(r);
    r->hots = 1; draw_aviso(r); if (r->ctl.v > .001f || r->ctl.to > 0) r->nhot = 0;
    draw_ctl(r); draw_sheet(r);
    if (*r->toast) { double a = r->now - r->toast_t; if (a > 2200) *r->toast = 0; else { Th t = th(r); float w = txt_w(r, r->toast, 500, 17) + 44; g->alpha = CL(MIN(a / 150, (2200 - a) / 250), 0, 1); g_glass(g, (W - w) / 2, 24, w, 46, 23, rgba(t.tint, .85f)); txt(r, W / 2.f, 47, A_CENTER, r->toast, 500, 17, 0, t.text); g->alpha = 1; } }
    if (r->warm) for (int i = 0; i < W * H; i++) { uint32_t c = r->out.px[i]; r->out.px[i] = (c & 0xffff0000) | ((c >> 8 & 255) * 215 >> 8) << 8 | ((c & 255) * 140 >> 8); }
    if (r->dim > 0) { uint32_t k = (uint32_t)((1 - r->dim) * 256); for (int i = 0; i < W * H; i++) { uint32_t c = r->out.px[i]; r->out.px[i] = 0xff000000 | ((c & 0xff00ff) * k >> 8 & 0xff00ff) | ((c & 0xff00) * k >> 8 & 0xff00); } }
}

/* ---------- tacto ---------- */
static int in_el(El *e, float x, float y, float p) { return x >= e->bx - p && x < e->bx + e->bw + p && y >= e->by - p && y < e->by + e->bh + p; }
static void drag_icon(Rory *r) {
    Config *c = &r->cfg; float x, y, w, h, st; dock_geom(r, &x, &y, &w, &h, &st); r->dragx = r->x; r->dragy = r->y; int k = CL((int)floorf((r->x - x - 18) / st), 0, c->dock.n - 1);
    while (k != r->drag) { int d = k > r->drag ? 1 : -1, t = c->dock.items[r->drag]; c->dock.items[r->drag] = c->dock.items[r->drag + d]; c->dock.items[r->drag += d] = t; }
    dirty(r);
}
static void drag_el(Rory *r) {
    El *e = &r->cfg.el[r->sel]; r->guide_x = r->guide_y = 0;
    if (r->mode == M_SIZE) { float d = ((r->x - r->sx) / MAX(40, r->offx) + (r->y - r->sy) / MAX(40, r->offy)) / 1.4f; e->size = CL(roundf(r->start * (1 + d)), 12, 320); }
    else {
        float nx = CL(r->offx + r->x - r->sx, 0, W), ny = CL(r->offy + r->y - r->sy, 0, H), mid = e->bx + e->bw / 2 - e->x;
        if (fabsf(nx + mid - W / 2.f) < 8) { nx = W / 2.f - mid; r->guide_x = W / 2; } else if (e->align == A_LEFT && fabsf(nx - 36) < 8) r->guide_x = nx = 36; else if (e->align == A_RIGHT && fabsf(nx - 924) < 8) r->guide_x = nx = 924;
        if (fabsf(ny - H / 2.f) < 8) r->guide_y = ny = H / 2.f;
        else for (int i = 0; i < r->cfg.nel; i++) if (i != r->sel && r->cfg.el[i].visible && fabsf(ny - r->cfg.el[i].y) < 5) { ny = r->cfg.el[i].y; r->guide_y = (int)ny; }
        e->x = roundf(nx); e->y = roundf(ny);
    }
    changed(r, 1);
}
void rory_touch(Rory *r, int type, float x, float y, double ms) {
    x = CL(x, 0, W - 1); y = CL(y, 0, H - 1); r->now = MAX(r->now, ms); r->used = r->now; if (type == 1 && r->mode == M_CLOSE) r->dirty = 1; else dirty(r); int home = r->app.to == 0, ctl = r->ctl.to > 0, sheet = r->sheet.to > 0;
    if (type == 0) {
        r->down = 1; r->mode = M_PEND; r->sx = r->x = r->lx = x; r->sy = r->y = r->ly = y; r->vx = r->vy = r->svel = 0; r->t0 = r->tl = ms; r->press = (Hot){ 0 };
        for (int i = r->nhot - 1; i >= 0; i--) { Hot *h = &r->hot[i]; if (x >= h->x && x < h->x + h->w && y >= h->y && y < h->y + h->h) { r->press = *h; if (!r->press.w) r->press.w = 1; break; } }
        if (r->edit && home && !ctl && !sheet && !r->press.w) {
            int s = r->sel; El *e = s >= 0 ? &r->cfg.el[s] : NULL;
            if (e && fabsf(x - e->bx - e->bw - 8) < 26 && fabsf(y - e->by - e->bh - 8) < 26) { r->mode = M_SIZE; r->start = e->size; r->offx = e->bw; r->offy = e->bh; return; }
            if (!e || !in_el(e, x, y, 8)) { s = -1; for (int i = r->cfg.nel - 1; i >= 0; i--) if (in_el(&r->cfg.el[i], x, y, 8)) { s = i; break; } }
            select_el(r, s); if (s >= 0) { r->mode = M_EL; r->offx = r->cfg.el[s].x; r->offy = r->cfg.el[s].y; r->start = 0; } else r->mode = M_DEAD;
        }
        return;
    }
    if (!r->down) return;
    float dx = x - r->sx, dy = y - r->sy; double dt = ms - r->tl; if (dt > 0 && type == 1) { float k = MIN(1, dt / 40); r->vx += ((x - r->lx) / dt * 1000 - r->vx) * k; r->vy += ((y - r->ly) / dt * 1000 - r->vy) * k; r->tl = ms; }
    float my = y - r->ly; r->x = r->lx = x; r->y = r->ly = y;
    if (r->mode == M_PEND && type == 1 && dx * dx + dy * dy > 100) {
        int vert = fabsf(dy) > fabsf(dx);
        if (r->press.slide) r->mode = M_SLIDE;
        else if (ctl) { r->mode = vert && dy < 0 ? M_CTL : M_DEAD; r->start = 1; }
        else if (sheet || r->edit) r->mode = M_DEAD;
        else if (r->dockedit) { if (r->press.tap == dock_tap) { r->drag = r->press.arg; r->mode = M_ICON; } else r->mode = M_DEAD; }
        else if (vert && dy > 0 && r->sy < (home && r->dock.to == 0 ? H * .6f : 72)) { r->mode = M_CTL; r->start = 0; }
        else if (!home) { if (vert && dy < 0 && r->sy > H - 36) r->mode = M_CLOSE; else r->mode = vert ? M_SCROLL : M_DEAD; }
        else if (vert && ((dy < 0 && r->dock.to == 0 && r->sy > H * .4f) || (dy > 0 && r->dock.to > 0))) { r->mode = M_DOCK; r->start = r->dock.v; }
        else r->mode = M_DEAD;
    }
    float travel = r->cfg.dock.size + 60;
    switch (r->mode) {
    case M_SLIDE: r->press.slide(r, r->press.arg, CL((x - r->press.x) / r->press.w, 0, 1), type >= 2); break;
    case M_CTL: r->ctl.v = CL(r->start + dy / (CTL_H * .8f), 0, 1); r->ctl.vel = 0; r->ctl.to = r->ctl.v; break;
    case M_DOCK: r->dock.v = CL(r->start - dy / travel, 0, 1); r->dock.vel = 0; break;
    case M_CLOSE: r->app.v = CL(1 + dy / 420, .02f, 1); r->app.vel = 0; break;
    case M_SCROLL: { float *s = &r->scroll[r->appid]; *s = CL(*s + (r->appid == APP_ASSISTANT ? my : -my), 0, r->smax); break; }
    case M_ICON: drag_icon(r); break;
    case M_EL: if (!r->start && dx * dx + dy * dy > 36) r->start = 1; if (r->start) drag_el(r); break;
    case M_SIZE: drag_el(r); break;
    }
    if (type < 2) return;
    int mode = r->mode; r->down = 0; r->mode = M_NONE; r->guide_x = r->guide_y = 0;
    if (mode == M_PEND && type == 2) {
        if (r->press.slide) r->press.slide(r, r->press.arg, CL((x - r->press.x) / r->press.w, 0, 1), 1);
        else if (r->press.tap) r->press.tap(r, r->press.arg);
        else if (ctl) r->ctl.to = r->press.w || (y < CTL_H + 16 && x > 100 && x < W - 100);
        else if (home && !r->press.w) { r->dock.to = 0; r->dockedit = 0; }
    }
    else if (mode == M_CTL) r->ctl.to = r->vy > 350 ? 1 : r->vy < -350 ? 0 : r->ctl.v > .45f;
    else if (mode == M_DOCK) r->dock.to = r->vy < -250 ? 1 : r->vy > 250 ? 0 : r->dock.v > .45f;
    else if (mode == M_CLOSE) { if (r->vy < -250 || r->app.v < .78f) go_home(r, 0); else r->app.to = 1; r->dock.to = 0; }
    else if (mode == M_SCROLL) r->svel = r->appid == APP_ASSISTANT ? r->vy : -r->vy;
    else if (mode == M_ICON) { float a, b, w, h, st; dock_geom(r, &a, &b, &w, &h, &st); int i = r->drag; r->drag = -1; r->slot[r->cfg.dock.items[i]].v = (r->x - a - 18 - r->cfg.dock.size / 2) / st; if (y < b - 46) dock_remove(r, i); else changed(r, 0); }
    else if ((mode == M_EL && r->start) || mode == M_SIZE) changed(r, 0);
}

/* ---------- API ---------- */
#define LOC locale_t old_loc = uselocale(r->c_loc)
#define UNLOC uselocale(old_loc)
static void av_evento(void *r, const char *s) { event(r, "%s", s); }
Rory *rory_new(const char *assets) {
    Rory *r = calloc(1, sizeof *r); r->fonts = fonts_open(assets); if (!r->fonts) { free(r); return NULL; }
    r->c_loc = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0); Surf *s[] = { &r->out, &r->prev, &r->base, &r->wall, &r->wallsrc, &r->blur, &r->appl }; for (int i = 0; i < 7; i++) *s[i] = surf_new(W, H);
    r->g.f = r->fonts; r->g.glass = &r->blur; config_default(&r->cfg); r->sel = r->drag = -1; r->volume = .4f; r->wall_dirty = r->dirty = r->first = 1; r->last_min = r->last_sec = -1; r->sys.wifi = 1;
    av_init(&r->av); r->av.ev = av_evento; r->av.quien = r;
    if (g_text_w(&r->g, "0", F_ADWAITA, 400, 20) <= 0) { rory_free(r); return NULL; } /* faltan las fuentes */
    return r;
}
void rory_free(Rory *r) {
    if (!r) return;
    Surf *s[] = { &r->out, &r->prev, &r->base, &r->wall, &r->wallsrc, &r->blur, &r->appl }; for (int i = 0; i < 7; i++) surf_free(s[i]);
    for (int i = 0; i < 16; i++) surf_free(&r->thumb[i]);
    for (int i = 0; i < 64; i++) free(r->events[i].p);
    for (int i = 0; i < r->ai.n; i++) free(r->ai.m[i].text);
    free(r->cfgbuf.p); free(r->avbuf.p); free(r->tmp.p); free(r->cat.p); free(r->img); freelocale(r->c_loc); fonts_close(r->fonts); free(r);
}
const uint32_t *rory_pixels(Rory *r) { return r->out.px; }
int rory_set_config(Rory *r, const char *json) {
    LOC; Json *j = json_parse(json); UNLOC; if (!j || j->t != 'o') { json_free(j); return -1; }
    Config c, o = r->cfg; char sel[24] = ""; if (r->sel >= 0) strcpy(sel, r->cfg.el[r->sel].id);
    config_read(&c, j); json_free(j); r->cfg = c; r->sel = -1; for (int i = 0; i < c.nel; i++) if (*sel && !strcmp(sel, c.el[i].id)) r->sel = i;
    if (memcmp(&o.wall, &c.wall, sizeof c.wall)) r->wall_dirty = 1;
    if (r->drag >= c.dock.n) { r->drag = -1; r->mode = M_DEAD; }
    if (r->mode == M_EL || r->mode == M_SIZE) if (r->sel < 0) r->mode = M_DEAD;
    r->base_dirty = r->dirty = 1; return 0;
}
const char *rory_config(Rory *r) { LOC; config_write(&r->cfg, &r->cfgbuf); UNLOC; return r->cfgbuf.p; }
const char *rory_catalog(Rory *r) {
    Buf *b = &r->cat; b->n = 0; buf_f(b, "{\"scenes\":["); for (int i = 0; i < scene_count(); i++) buf_f(b, "%s{\"id\":\"%s\",\"name\":\"%s\",\"moves\":%s}", i ? "," : "", scene_id(i), scene_name(i), scene_moves(i) ? "true" : "false");
    buf_f(b, "],\"fonts\":["); for (int i = 0; i < 5; i++) buf_f(b, "%s{\"id\":\"%s\",\"name\":\"%s\"}", i ? "," : "", font_ids[i], font_names[i]);
    buf_f(b, "],\"apps\":["); for (int i = 0; i < APP_COUNT; i++) buf_f(b, "%s{\"id\":\"%s\",\"name\":\"%s\",\"color\":\"#%06X\",\"icon\":%u}", i ? "," : "", app_ids[i], app_names[i], app_colors[i] & 0xffffff, app_icons[i][0]);
    buf_f(b, "],\"widgets\":["); for (int i = 0; i < E_TYPES; i++) buf_f(b, "%s{\"id\":\"%s\",\"name\":\"%s\"}", i ? "," : "", el_types[i], el_names[i]);
    buf_f(b, "],\"max_elements\":%d,\"width\":%d,\"height\":%d,\"reserved_top\":20}", MAX_EL, W, H); return b->p;
}
void rory_wallpaper(Rory *r, const uint32_t *px) { if (!px) { free(r->img); r->img = NULL; } else { if (!r->img) r->img = malloc(W * H * 4); memcpy(r->img, px, W * H * 4); } r->wall_dirty = r->dirty = 1; }
void rory_thumb(int i, int w, int h, uint32_t *px) { if (i < 0 || i >= scene_count()) return; Surf s = { w, h, px }; scene_draw(&s, i, 2.5f); }
#define STR(d, j, k) snprintf(d, sizeof d, "%s", json_str(j, k, ""))
static uint32_t col(const Json *j, const char *k, uint32_t d) { const char *s = json_str(j, k, ""); return *s == '#' && strlen(s) == 7 ? 0xff000000 | strtoul(s + 1, NULL, 16) : d; }
void rory_data(Rory *r, const char *json) {
    LOC; Json *j = json_parse(json), *o, *k; UNLOC; if (!j) return;
    if ((o = json_get(j, "weather"))) {
        r->wx.ok = json_bool(o, "ok", 0); r->wx.demo = json_bool(o, "demo", 0); r->wx.t = json_num(o, "temp", 0); r->wx.hi = json_num(o, "hi", 0); r->wx.lo = json_num(o, "lo", 0); r->wx.hum = json_num(o, "humidity", 0); r->wx.wind = json_num(o, "wind", 0); STR(r->wx.icon, o, "icon"); STR(r->wx.desc, o, "desc"); STR(r->wx.place, o, "place"); r->wx.nh = r->wx.nd = 0;
        if ((k = json_get(o, "hours"))) for (k = k->kid; k && r->wx.nh < 8; k = k->next) { Cast *c = &r->wx.h[r->wx.nh++]; STR(c->label, k, "label"); STR(c->icon, k, "icon"); c->t = json_num(k, "temp", 0); }
        if ((k = json_get(o, "days"))) for (k = k->kid; k && r->wx.nd < 6; k = k->next) { Cast *c = &r->wx.d[r->wx.nd++]; STR(c->label, k, "label"); STR(c->icon, k, "icon"); c->hi = json_num(k, "hi", 0); c->lo = json_num(k, "lo", 0); }
        r->base_dirty = 1;
    }
    if ((o = json_get(j, "lights"))) {
        r->lights_ok = json_bool(o, "ok", 0); r->lights_demo = json_bool(o, "demo", 0); r->nlights = r->nrooms = r->nscenes = 0;
        if ((k = json_get(o, "items"))) for (k = k->kid; k && r->nlights < MAX_LIGHTS; k = k->next) {
            Light *l = &r->lights[r->nlights++]; STR(l->id, k, "id"); STR(l->name, k, "name"); STR(l->room, k, "room"); STR(l->kind, k, "kind"); l->on = json_bool(k, "on", 0); l->ok = json_bool(k, "ok", 1); l->can_bri = json_bool(k, "can_bri", 0); l->can_color = json_bool(k, "can_color", 0); l->bri = CL(json_num(k, "bri", 100) / 100, 0, 1); l->color = col(k, "color", hues[0]);
            int f = !*l->room; for (int i = 0; i < r->nrooms; i++) f |= !strcmp(r->rooms[i], l->room);
            if (!f && r->nrooms < 8) strcpy(r->rooms[r->nrooms++], l->room);
        }
        if ((k = json_get(o, "scenes"))) for (k = k->kid; k && r->nscenes < 8; k = k->next) { STR(r->scenes[r->nscenes].id, k, "id"); STR(r->scenes[r->nscenes].name, k, "name"); STR(r->scenes[r->nscenes].icon, k, "icon"); r->nscenes++; }
        if (r->room > r->nrooms) r->room = 0;
        r->light = CL(r->light, 0, MAX(0, r->nlights - 1)); r->base_dirty = 1;
    }
    if ((o = json_get(j, "assistant"))) {
        static const char *st[] = { "idle", "listening", "thinking", "speaking" }; r->ai.online = json_bool(o, "online", 0); r->ai.demo = json_bool(o, "demo", 0); r->ai.state = find(st, 4, json_str(o, "state", NULL), 0); STR(r->ai.detail, o, "detail");
        if ((k = json_get(o, "messages"))) { for (int i = 0; i < r->ai.n; i++) free(r->ai.m[i].text); r->ai.n = 0; for (k = k->kid; k && r->ai.n < MAX_MSG; k = k->next) { r->ai.m[r->ai.n].me = json_bool(k, "me", 0); r->ai.m[r->ai.n++].text = strdup(json_str(k, "text", "")); } }
        if ((k = json_get(o, "suggestions"))) { r->ai.nchips = 0; for (k = k->kid; k && r->ai.nchips < 4; k = k->next) if (k->t == 's') snprintf(r->ai.chips[r->ai.nchips++], 48, "%s", k->s); }
    }
    if ((o = json_get(j, "media"))) { r->md.ok = json_bool(o, "ok", 0); r->md.demo = json_bool(o, "demo", 0); r->md.playing = json_bool(o, "playing", 0); STR(r->md.title, o, "title"); STR(r->md.artist, o, "artist"); r->md.pos = json_num(o, "pos", 0); r->md.dur = json_num(o, "dur", 0); r->md.at = r->now; }
    if ((o = json_get(j, "system"))) { STR(r->sys.code, o, "code"); STR(r->sys.addr, o, "address"); STR(r->sys.peer, o, "peer"); r->sys.wifi = json_bool(o, "wifi", 1); r->volume = CL(json_num(o, "volume", r->volume * 100) / 100, 0, 1); }
    if ((o = json_get(j, "laptops"))) av_laptops(&r->av, o);
    if ((o = json_get(j, "registro"))) { STR(r->reg.estado, o, "estado"); STR(r->reg.codigo, o, "codigo"); av_limpia(r->reg.nombre, sizeof r->reg.nombre, json_str(o, "nombre", "")); }
    if ((o = json_get(j, "aparato"))) { Avisos *a = &r->av; a->dnd = json_bool(o, "dnd", a->dnd); a->quieto = json_bool(o, "quieto", a->quieto); a->noche = json_bool(o, "noche", a->noche); a->mudo = json_bool(o, "mudo", a->mudo); a->volumen = json_num(o, "volumen", a->volumen); a->visible = json_bool(o, "visible", a->visible); double s = json_num(o, "calla", 0); if (s > 0) a->voz = r->now + s * 1000; }
    json_free(j); dirty(r);
}
int rory_avisos_mensaje(Rory *r, const char *lap, const char *json, double ms) {
    LOC; Json *j = json_parse(json); UNLOC; r->now = MAX(r->now, ms); int e = j ? av_mensaje(&r->av, lap, j, r->now) : -1; json_free(j); dirty(r); return e;
}
int rory_set_avisos(Rory *r, const char *json) { LOC; Json *j = json_parse(json); UNLOC; if (!j || j->t != 'o') { json_free(j); return -1; } av_leer_cfg(&r->av, j); json_free(j); dirty(r); return 0; }
const char *rory_avisos(Rory *r) { r->avbuf.n = 0; av_escribir_cfg(&r->av, &r->avbuf); return r->avbuf.p; }
void rory_avisos_tick(Rory *r, double ms, double epoch) { r->now = MAX(r->now, ms); time_t t = (time_t)epoch; localtime_r(&t, &r->tm); avisos_paso(r, epoch); }
void rory_command(Rory *r, const char *c) {
    if (!strcmp(c, "home")) { go_home(r, 0); r->dock.to = 0; if (!r->studio) set_edit(r, 0); } else if (!strcmp(c, "dock")) { go_home(r, 0); r->dock.to = r->dock.to > 0 ? 0 : 1; r->used = r->now; }
    else if (!strcmp(c, "dockedit")) { go_home(r, 0); r->dock.to = 1; r->dockedit = 1; } else if (!strcmp(c, "control")) r->ctl.to = r->ctl.to > 0 ? 0 : 1; else if (!strcmp(c, "edit")) { go_home(r, 0); set_edit(r, 1); }
    else if (!strncmp(c, "studio:", 7)) { int on = c[7] == '1'; if (on != r->studio) { r->studio = on; if (on) { go_home(r, 0); r->app.v = r->app.vel = 0; } set_edit(r, on); } }
    else if (!strncmp(c, "select:", 7)) { int s = -1; for (int i = 0; i < r->cfg.nel; i++) if (!strcmp(r->cfg.el[i].id, c + 7)) s = i; r->sel = s; }
    else if (!strncmp(c, "app:", 4)) { int a = find(app_ids, APP_COUNT, c + 4, -1); if (a >= 0) open_app(r, a); } else if (!strncmp(c, "page:", 5)) r->page = CL(atoi(c + 5), 0, PAGES - 1);
    else if (!strcmp(c, "avisos")) { if (!(r->app.to > 0 && r->appid == APP_AVISOS)) { go_home(r, 0); open_app(r, APP_AVISOS); } } else if (!strcmp(c, "tarjeta:fuera")) av_tarjeta_fuera(&r->av);
    dirty(r);
}
int rory_busy(Rory *r) { Anim *a[] = { &r->dock, &r->ctl, &r->app, &r->sheet, &r->aviso }; for (int i = 0; i < 5; i++) if (a[i]->v != a[i]->to) return 1; return r->down || r->dirty || r->dockedit || *r->toast || r->svel != 0 || (r->app.to > 0 && r->appid == APP_ASSISTANT && r->ai.online && r->ai.state > 0); }
int rory_wait(Rory *r) {
    int si = scene_find(r->cfg.wall.scene);
    return rory_busy(r) ? 0 : r->cfg.wall.kind == 0 && r->cfg.wall.animated && si >= 0 && scene_moves(si) && r->app.v < 1 ? 40 : 200;
}
int rory_tick(Rory *r, double ms, double epoch, int *y0, int *y1) {
    r->now = MAX(r->now, ms); float dt = CL((r->now - r->last) / 1000, 0, .05); r->last = r->now; time_t t = (time_t)epoch; localtime_r(&t, &r->tm); avisos_paso(r, epoch);
    if (r->down && r->mode == M_PEND && r->now - r->t0 > HOLD_MS) {
        if (r->press.hold) r->press.hold(r, r->press.arg);
        else if (!r->press.w && r->app.to == 0 && r->app.v < .01f && r->ctl.to == 0 && !r->edit && r->dock.to == 0) { set_edit(r, 1); for (int i = 0; i < r->cfg.nel; i++) if (in_el(&r->cfg.el[i], r->sx, r->sy, 8)) { select_el(r, i); r->mode = M_EL; r->offx = r->cfg.el[i].x; r->offy = r->cfg.el[i].y; r->start = 0; } if (r->mode == M_PEND) r->mode = M_DEAD; }
        else if (!r->press.w && r->dock.to > 0 && !r->dockedit && !r->cfg.dock.n) { r->dockedit = 1; r->mode = M_DEAD; }
    }
    int mv = step(r, &r->ctl, r->mode == M_CTL ? 0 : dt) | step(r, &r->sheet, dt) | step(r, &r->aviso, dt); if (r->mode != M_DOCK) mv |= step(r, &r->dock, dt); if (r->mode != M_CLOSE) mv |= step(r, &r->app, dt);
    for (int i = 0; i < r->cfg.dock.n; i++) { Anim *a = &r->slot[r->cfg.dock.items[i]]; a->to = i; if (r->dock.v <= .01f) { a->v = i; a->vel = 0; } mv |= step(r, a, dt); }
    if (r->svel != 0) { float *s = &r->scroll[r->appid]; *s = CL(*s + r->svel * dt, 0, r->smax); r->svel *= expf(-4.5f * dt); if (fabsf(r->svel) < 12 || r->cfg.motion.style == MO_NONE) r->svel = 0; dirty(r); }
    if (r->dock.to > 0 && r->cfg.dock.hide > 0 && !r->dockedit && !r->down && r->app.to == 0 && r->now - r->used > r->cfg.dock.hide * 1000) { r->dock.to = 0; mv = 1; }
    if (r->app.to > 0 && r->app.v >= .999f && r->dock.v > 0) r->dock.v = r->dock.to = r->dock.vel = 0;
    if (mv) r->dirty = 1;
    if (r->dockedit || *r->toast || (r->app.v > 0 && r->appid == APP_ASSISTANT && r->ai.online && r->ai.state > 0)) dirty(r);
    int secs = 0; for (int i = 0; i < r->cfg.nel; i++) secs |= r->cfg.el[i].type == E_CLOCK && r->cfg.el[i].visible && r->cfg.el[i].seconds;
    if (r->tm.tm_min != r->last_min || (secs && r->tm.tm_sec != r->last_sec)) r->base_dirty = 1;
    if (r->base_dirty || (r->tm.tm_sec != r->last_sec && r->app.v > 0 && r->appid == APP_MEDIA && r->md.playing)) dirty(r);
    if (r->confirm && r->now - r->confirm_t > 4000) dirty(r);
    r->last_min = r->tm.tm_min; r->last_sec = r->tm.tm_sec;
    int si = scene_find(r->cfg.wall.scene); if (r->cfg.wall.kind == 0 && r->cfg.wall.animated && si >= 0 && scene_moves(si) && r->app.v < 1 && !r->down) { static const double gap = 1 / 12.; double w = r->now / 1000; if (w - r->wallt >= gap || w < r->wallt) { r->wallt = w; r->wall_dirty = 1; dirty(r); } }
    if (!r->dirty) return 0;
    r->dirty = 0; LOC; render(r); UNLOC;
    int a = 0, b = H; if (!r->first) { while (a < H && !memcmp(r->out.px + a * W, r->prev.px + a * W, W * 4)) a++; while (b > a && !memcmp(r->out.px + (b - 1) * W, r->prev.px + (b - 1) * W, W * 4)) b--; }
    if (a >= b) return 0;
    r->first = 0; memcpy(r->prev.px + a * W, r->out.px + a * W, (size_t)(b - a) * W * 4); if (y0) *y0 = a; if (y1) *y1 = b; return 1;
}
const char *rory_event(Rory *r) { if (r->eh == r->et) return NULL; const char *s = r->events[r->eh].p; r->eh = (r->eh + 1) % 64; return s; }
const char *rory_layout(Rory *r) { LOC; Buf *b = &r->tmp; b->n = 0; buf_f(b, "["); for (int i = 0; i < r->cfg.nel; i++) { El *e = &r->cfg.el[i]; buf_f(b, "%s{\"id\":\"%s\",\"x\":%.1f,\"y\":%.1f,\"w\":%.1f,\"h\":%.1f}", i ? "," : "", e->id, e->bx, e->by, e->bw, e->bh); } buf_f(b, "]"); UNLOC; return b->p; }
