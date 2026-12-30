#include "gfx.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <ft2build.h>
#include FT_FREETYPE_H
#include FT_MULTIPLE_MASTERS_H

#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
static inline float clampf(float v, float a, float b) { return v < a ? a : v > b ? b : v; }

Surf surf_new(int w, int h) { Surf s = { w, h, calloc((size_t)w * h, 4) }; return s; }
void surf_free(Surf *s) { free(s->px); s->px = NULL; }

uint32_t rgba(uint32_t rgb, float a) { return (rgb & 0xffffff) | (uint32_t)(clampf(a, 0, 1) * 255 + .5f) << 24; }
uint32_t mix(uint32_t a, uint32_t b, float t) {
    t = clampf(t, 0, 1); uint32_t o = 0;
    for (int s = 0; s < 32; s += 8) {
        float x = a >> s & 255, y = b >> s & 255;
        o |= (uint32_t)(x + (y - x) * t + .5f) << s;
    }
    return o;
}
float luma(uint32_t c) { return ((c >> 16 & 255) * .299f + (c >> 8 & 255) * .587f + (c & 255) * .114f) / 255; }
uint32_t hsv(float h, float s, float v) {
    float out[3];
    for (int i = 0; i < 3; i++) {
        float k = fmodf((i == 0 ? 5 : i == 1 ? 3 : 1) + h * 6, 6);
        out[i] = v - v * s * MAX(0, MIN(MIN(k, 4 - k), 1));
    }
    return 0xff000000 | (uint32_t)(out[0] * 255) << 16 | (uint32_t)(out[1] * 255) << 8 | (uint32_t)(out[2] * 255);
}

/* mezcla entera; a de 0 a 256 */
static inline uint32_t over(uint32_t d, uint32_t s, uint32_t a) {
    uint32_t i = 256 - a;
    uint32_t rb = ((d & 0xff00ff) * i + (s & 0xff00ff) * a) >> 8 & 0xff00ff;
    uint32_t g = ((d & 0x00ff00) * i + (s & 0x00ff00) * a) >> 8 & 0x00ff00;
    return 0xff000000 | rb | g;
}

typedef struct { int kind; uint32_t c0, c1; float y0, h; } Paint; /* 0 sólido, 1 degradado, 2 cristal */

static inline float rr_sdf(float px, float py, float cx, float cy, float hw, float hh, float r) {
    float qx = fabsf(px - cx) - hw + r, qy = fabsf(py - cy) - hh + r;
    float ax = MAX(qx, 0), ay = MAX(qy, 0);
    return MIN(MAX(qx, qy), 0) + sqrtf(ax * ax + ay * ay) - r;
}

static void fill(Gfx *g, float x, float y, float w, float h, float r, Paint p) {
    if (w <= 0 || h <= 0 || g->alpha <= 0) return;
    r = MIN(r, MIN(w, h) / 2);
    int ya = MAX(g->clip.y0, (int)floorf(y)), yb = MIN(g->clip.y1, (int)ceilf(y + h));
    int xa = MAX(g->clip.x0, (int)floorf(x)), xb = MIN(g->clip.x1, (int)ceilf(x + w));
    float cx = x + w / 2, cy = y + h / 2;
    for (int j = ya; j < yb; j++) {
        uint32_t *d = g->s->px + (size_t)j * g->s->w;
        const uint32_t *gl = p.kind == 2 && g->glass ? g->glass->px + (size_t)j * g->glass->w : NULL;
        uint32_t c = p.c0;
        if (p.kind == 1) c = mix(p.c0, p.c1, (j + .5f - p.y0) / p.h);
        float fa = p.kind == 2 ? g->alpha : (c >> 24) / 255.f * g->alpha;
        uint32_t a = (uint32_t)(fa * 256 + .5f), ta = (uint32_t)((c >> 24) / 255.f * 256 + .5f);
        /* tramo interior, con cobertura completa */
        float py = j + .5f, inset = 1;
        float ey = MAX(0, fabsf(py - cy) - (h / 2 - r));
        if (ey > 0) inset = r - sqrtf(MAX(0, r * r - ey * ey)) + 1.5f;
        int ia = (int)ceilf(x + inset), ib = (int)floorf(x + w - inset);
        if (py - y < 1 || y + h - py < 1) ib = ia = xb; /* filas del borde: todo por distancia */
        ia = MAX(ia, xa); ib = MIN(ib, xb); if (ib < ia) ib = ia = xb;
        for (int i = xa; i < xb; i++) {
            if (i == ia && ib > ia) i = ib; /* el interior va aparte, sin ramas */
            if (i >= xb) break;
            float cov = clampf(.5f - rr_sdf(i + .5f, py, cx, cy, w / 2, h / 2, r), 0, 1);
            if (cov <= 0) continue;
            uint32_t aa = (uint32_t)(fa * cov * 256 + .5f), s = gl ? over(gl[i], c, ta) : c;
            d[i] = aa >= 256 ? (s | 0xff000000) : over(d[i], s, aa);
        }
        if (gl && a >= 256) for (int i = ia; i < ib; i++) d[i] = over(gl[i], c, ta);
        else if (gl) for (int i = ia; i < ib; i++) d[i] = over(d[i], over(gl[i], c, ta), a);
        else if (a >= 256) for (int i = ia; i < ib; i++) d[i] = c | 0xff000000;
        else for (int i = ia; i < ib; i++) d[i] = over(d[i], c, a);
    }
}
void g_rrect(Gfx *g, float x, float y, float w, float h, float r, uint32_t c) { fill(g, x, y, w, h, r, (Paint){ 0, c, c, 0, 1 }); }
void g_vgrad(Gfx *g, float x, float y, float w, float h, float r, uint32_t a, uint32_t b) { fill(g, x, y, w, h, r, (Paint){ 1, a, b, y, h }); }
void g_glass(Gfx *g, float x, float y, float w, float h, float r, uint32_t c) { fill(g, x, y, w, h, r, (Paint){ 2, c, c, 0, 1 }); }

#define EACH(X0, Y0, X1, Y1) \
    for (int j = MAX(g->clip.y0, (int)floorf(Y0)); j < MIN(g->clip.y1, (int)ceilf(Y1)); j++) \
        for (int i = MAX(g->clip.x0, (int)floorf(X0)); i < MIN(g->clip.x1, (int)ceilf(X1)); i++)

static inline void put(Gfx *g, int i, int j, uint32_t c, float cov) {
    uint32_t a = (uint32_t)(clampf(cov, 0, 1) * (c >> 24) / 255.f * g->alpha * 256 + .5f);
    if (a) { uint32_t *d = g->s->px + (size_t)j * g->s->w + i; *d = over(*d, c, a); }
}
void g_stroke(Gfx *g, float x, float y, float w, float h, float r, float t, uint32_t c) {
    r = MIN(r, MIN(w, h) / 2);
    float in = MAX(r, t) + 1;
    EACH(x - 1, y - 1, x + w + 1, y + h + 1) {
        if (i > x + in && i < x + w - in && j > y + in && j < y + h - in) { i = (int)(x + w - in); continue; }
        float d = rr_sdf(i + .5f, j + .5f, x + w / 2, y + h / 2, w / 2, h / 2, r);
        put(g, i, j, c, MIN(.5f - d, d + t + .5f));
    }
}
void g_line(Gfx *g, float x0, float y0, float x1, float y1, float t, uint32_t c) {
    float dx = x1 - x0, dy = y1 - y0, ll = MAX(dx * dx + dy * dy, 1e-6f), p = t / 2 + 1;
    EACH(MIN(x0, x1) - p, MIN(y0, y1) - p, MAX(x0, x1) + p, MAX(y0, y1) + p) {
        float px = i + .5f - x0, py = j + .5f - y0, u = clampf((px * dx + py * dy) / ll, 0, 1);
        float ex = px - u * dx, ey = py - u * dy;
        put(g, i, j, c, t / 2 + .5f - sqrtf(ex * ex + ey * ey));
    }
}
void g_shadow(Gfx *g, float x, float y, float w, float h, float r, float b, float a) {
    r = MIN(r, MIN(w, h) / 2);
    EACH(x - b, y - b, x + w + b, y + h + b) {
        if (i > x + r && i < x + w - r && j > y + 12 && j < y + h - 14) { i = (int)(x + w - r); continue; } /* queda tapado */
        float u = clampf(1 - (rr_sdf(i + .5f, j + .5f, x + w / 2, y + h / 2, w / 2, h / 2, r) + b * .3f) / (b * 1.3f), 0, 1);
        put(g, i, j, 0xff000000, u * u * a);
    }
}
void g_layer(Gfx *g, const Surf *s, float x, float y, float w, float h, float r) {
    if (w < 1 || h < 1) return;
    r = MIN(r, MIN(w, h) / 2);
    int32_t sx = (int32_t)(s->w / w * 65536), sy = (int32_t)(s->h / h * 65536), um = ((s->w - 1) << 16) - 1, vm = ((s->h - 1) << 16) - 1;
    int xa = MAX(g->clip.x0, (int)floorf(x)), xb = MIN(g->clip.x1, (int)ceilf(x + w)), yb = MIN(g->clip.y1, (int)ceilf(y + h));
    uint32_t a = (uint32_t)(g->alpha * 256 + .5f);
    for (int j = MAX(g->clip.y0, (int)floorf(y)); j < yb; j++) {
        uint32_t *d = g->s->px + (size_t)j * g->s->w;
        int32_t v = (int32_t)((j - y) * sy), u = (int32_t)((xa - x) * sx); v = MAX(0, MIN(v, vm));
        const uint32_t *p0 = s->px + (size_t)(v >> 16) * s->w, *p1 = p0 + s->w; uint32_t fy = v >> 8 & 255;
        int band = j < y + r + 1 || j > y + h - r - 2, ia = (int)ceilf(x + r + 1), ib = (int)floorf(x + w - r - 2);
        for (int i = xa; i < xb; i++, u += sx) {
            uint32_t aa = a;
            if (band || i < ia || i > ib) {
                float cov = clampf(.5f - rr_sdf(i + .5f, j + .5f, x + w / 2, y + h / 2, w / 2, h / 2, r), 0, 1);
                if (cov <= 0) continue;
                aa = (uint32_t)(cov * g->alpha * 256 + .5f);
            }
            int32_t q = MAX(0, MIN(u, um)); int k = q >> 16; uint32_t fx = q >> 8 & 255, c = over(over(p0[k], p0[k + 1], fx), over(p1[k], p1[k + 1], fx), fy);
            d[i] = aa >= 256 ? c : over(d[i], c, aa);
        }
    }
}

/* ---------- texto ---------- */
typedef struct { uint32_t key1, key2; int w, h, left, top; float adv; uint8_t *bits; } Glyph;
#define SLOTS 4096
struct Fonts {
    FT_Library lib; char dir[512];
    FT_Face face[F_COUNT][10];
    Glyph g[SLOTS]; int n; size_t bytes;
};
Fonts *fonts_open(const char *dir) {
    Fonts *f = calloc(1, sizeof *f);
    if (!f || FT_Init_FreeType(&f->lib)) { free(f); return NULL; }
    snprintf(f->dir, sizeof f->dir, "%s", dir);
    return f;
}
static void glyphs_clear(Fonts *f) {
    for (int i = 0; i < SLOTS; i++) free(f->g[i].bits);
    memset(f->g, 0, sizeof f->g); f->n = 0; f->bytes = 0;
}
void fonts_close(Fonts *f) { if (!f) return; glyphs_clear(f); FT_Done_FreeType(f->lib); free(f); }

/* En el Echo las fuentes van dentro del programa (device/fonts.S); en la laptop se leen de assets/. */
__attribute__((weak)) const unsigned char *rory_asset(const char *name, size_t *len);

static FT_Face face_of(Fonts *f, int font, int wt) {
    int k = MAX(1, MIN(9, (wt + 50) / 100));
    if (font == F_MONO || font == F_ICONS) k = 4;
    if (font == F_FIRA) k = k <= 2 ? 2 : k >= 6 ? 6 : k;
    if (font == F_SERIF) k = k <= 3 ? 3 : 4;
    if (f->face[font][k]) return f->face[font][k];
    const char *fira[] = { 0, 0, "Thin", "Light", "Regular", "Medium", "SemiBold" };
    char p[700];
    if (font == F_FIRA) snprintf(p, sizeof p, "%s/fonts/FiraSans-%s.ttf", f->dir, fira[k]);
    else if (font == F_SERIF) snprintf(p, sizeof p, "%s/fonts/NotoSerifDisplay-%s.ttf", f->dir, k == 3 ? "Light" : "Regular");
    else snprintf(p, sizeof p, "%s/fonts/%s", f->dir, font == F_ADWAITA ? "adwaita.ttf" : font == F_CANTARELL ? "cantarell.otf" : font == F_MONO ? "mono.ttf" : "mdi.ttf");
    FT_Face fc;
    size_t n; const unsigned char *in = rory_asset ? rory_asset(strrchr(p, '/') + 1, &n) : NULL;
    if (in ? FT_New_Memory_Face(f->lib, in, (FT_Long)n, 0, &fc) : FT_New_Face(f->lib, p, 0, &fc)) return NULL;
    FT_MM_Var *mm;
    if ((font == F_ADWAITA || font == F_CANTARELL) && !FT_Get_MM_Var(fc, &mm)) {
        FT_Fixed co[16];
        for (FT_UInt i = 0; i < mm->num_axis && i < 16; i++) {
            co[i] = mm->axis[i].def;
            if (mm->axis[i].tag == FT_MAKE_TAG('w', 'g', 'h', 't')) co[i] = MAX(mm->axis[i].minimum, MIN(mm->axis[i].maximum, (FT_Fixed)(k * 100) << 16));
        }
        FT_Set_Var_Design_Coordinates(fc, MIN(mm->num_axis, 16), co);
        FT_Done_MM_Var(f->lib, mm);
    }
    return f->face[font][k] = fc;
}
static Glyph *glyph(Fonts *f, int font, int wt, float size, uint32_t cp) {
    uint32_t q = (uint32_t)(size * 4 + .5f), k1 = cp | (uint32_t)font << 24, k2 = q << 8 | (uint32_t)(wt / 10) | 1u << 31;
    uint32_t h = (k1 * 2654435761u ^ k2 * 40503u) >> 4;
    if (f->n > SLOTS * 3 / 4 || f->bytes > 6u << 20) glyphs_clear(f);
    for (;; h++) {
        Glyph *g = &f->g[h % SLOTS];
        if (g->key2 && (g->key1 != k1 || g->key2 != k2)) continue;
        if (g->key2) return g;
        FT_Face fc = face_of(f, font, wt);
        if (!fc) return NULL;
        FT_Set_Char_Size(fc, 0, q * 16, 72, 72);
        if (FT_Load_Char(fc, cp, FT_LOAD_RENDER | FT_LOAD_NO_HINTING)) return NULL;
        FT_GlyphSlot s = fc->glyph;
        g->key1 = k1; g->key2 = k2; f->n++;
        g->w = s->bitmap.width; g->h = s->bitmap.rows; g->left = s->bitmap_left; g->top = s->bitmap_top;
        g->adv = s->linearHoriAdvance / 65536.f;
        size_t n = (size_t)g->w * g->h;
        if (n) { g->bits = malloc(n); f->bytes += n; for (int y = 0; y < g->h; y++) memcpy(g->bits + y * g->w, s->bitmap.buffer + y * s->bitmap.pitch, g->w); }
        return g;
    }
}
static uint32_t utf8(const char **s) {
    const unsigned char *p = (const unsigned char *)*s;
    int n = *p < 0x80 ? 0 : *p >= 0xf0 ? 3 : *p >= 0xe0 ? 2 : *p >= 0xc0 ? 1 : 0;
    uint32_t c = n ? *p & (0x3f >> n) : *p; p++;
    while (n-- && (*p & 0xc0) == 0x80) c = c << 6 | (*p++ & 0x3f);
    *s = (const char *)p;
    return c;
}
static void stamp(Gfx *g, Glyph *q, int x, int y, uint32_t c) {
    if (!q || !q->bits) return;
    float fa = (c >> 24) / 255.f * g->alpha; uint32_t a = (uint32_t)(fa * 256 + .5f);
    int ya = MAX(0, g->clip.y0 - y), yb = MIN(q->h, g->clip.y1 - y), xa = MAX(0, g->clip.x0 - x), xb = MIN(q->w, g->clip.x1 - x);
    for (int j = ya; j < yb; j++) {
        uint32_t *d = g->s->px + (size_t)(y + j) * g->s->w + x; const uint8_t *b = q->bits + j * q->w;
        for (int i = xa; i < xb; i++) if (b[i]) d[i] = over(d[i], c, (b[i] * a + 127) / 255);
    }
}
static float text_n(Gfx *g, const char *s, const char *end, int font, int wt, float size, float x, float y, uint32_t c, int draw) {
    float w = 0;
    while (*s && (!end || s < end)) {
        Glyph *q = glyph(g->f, font, wt, size, utf8(&s));
        if (!q) continue;
        if (draw) stamp(g, q, (int)floorf(x + w + .5f) + q->left, (int)floorf(y + .5f) - q->top, c);
        w += q->adv;
    }
    return w;
}
float g_text_w(Gfx *g, const char *s, int font, int wt, float size) { return text_n(g, s, NULL, font, wt, size, 0, 0, 0, 0); }
float g_cap(Gfx *g, int font, int wt, float size) { Glyph *q = glyph(g->f, font, wt, size, 'H'); return q ? q->top : size * .7f; }
float g_text(Gfx *g, float x, float y, int al, const char *s, int font, int wt, float size, uint32_t c) {
    float w = al ? g_text_w(g, s, font, wt, size) : 0;
    return text_n(g, s, NULL, font, wt, size, al == A_CENTER ? x - w / 2 : al == A_RIGHT ? x - w : x, y, c, 1);
}
float g_label(Gfx *g, float x, float cy, int al, const char *s, int font, int wt, float size, float maxw, uint32_t c) {
    char buf[256];
    float y = cy + g_cap(g, font, wt, size) / 2;
    if (maxw > 0 && g_text_w(g, s, font, wt, size) > maxw) {
        float room = maxw - g_text_w(g, "…", font, wt, size), w = 0; const char *p = s, *cut = s;
        while (*p) { const char *q = p; uint32_t cp = utf8(&p); Glyph *gl = glyph(g->f, font, wt, size, cp); w += gl ? gl->adv : 0; if (w > room || p - s > 240) { cut = q; break; } cut = p; }
        while (cut > s && cut[-1] == ' ') cut--;
        snprintf(buf, sizeof buf, "%.*s…", (int)(cut - s), s); s = buf;
    }
    return g_text(g, x, y, al, s, font, wt, size, c);
}
void g_icon(Gfx *g, float cx, float cy, uint32_t code, float size, uint32_t c) {
    Glyph *q = glyph(g->f, F_ICONS, 400, size, code);
    if (q) stamp(g, q, (int)floorf(cx - size / 2 + .5f) + q->left, (int)floorf(cy - size / 2 + size * .875f + .5f) - q->top, c);
}
int g_wrap(Gfx *g, const char *s, int font, int wt, float size, float maxw, int *off, int *len, int max) {
    int n = 0; const char *line = s, *p = s, *brk = NULL; float w = 0, wb = 0;
    while (n < max) {
        const char *q = p; uint32_t cp = *p ? utf8(&p) : 0;
        if (!cp || cp == '\n') { off[n] = line - s; len[n++] = q - line; if (!cp) break; line = p; w = 0; brk = NULL; continue; }
        Glyph *gl = glyph(g->f, font, wt, size, cp); float a = gl ? gl->adv : 0;
        if (cp == ' ') { brk = p; wb = w + a; }
        if (w + a > maxw && cp != ' ' && q > line) {
            const char *e = brk ? brk : q; off[n] = line - s; len[n++] = e - line; w = brk ? w - wb : 0; line = e; brk = NULL;
        }
        w += a;
    }
    return n;
}

/* ---------- fondos ---------- */
void surf_blur(Surf *dst, const Surf *src) { /* reduce a 1/8, tres cajas, amplía */
    int w = src->w / 8, h = src->h / 8; float *a = malloc(sizeof(float) * w * h * 3), *b = malloc(sizeof(float) * w * h * 3);
    for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
        uint32_t r = 0, g = 0, bl = 0;
        for (int j = 0; j < 8; j += 2) for (int i = 0; i < 8; i += 2) { uint32_t p = src->px[(y * 8 + j) * src->w + x * 8 + i]; r += p >> 16 & 255; g += p >> 8 & 255; bl += p & 255; }
        float *o = a + (y * w + x) * 3; o[0] = r / 16.f; o[1] = g / 16.f; o[2] = bl / 16.f;
    }
    for (int pass = 0; pass < 6; pass++) {
        int hz = !(pass & 1), R = 3;
        for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) for (int c = 0; c < 3; c++) {
            float s = 0;
            for (int k = -R; k <= R; k++) { int xx = hz ? MAX(0, MIN(w - 1, x + k)) : x, yy = hz ? y : MAX(0, MIN(h - 1, y + k)); s += a[(yy * w + xx) * 3 + c]; }
            b[(y * w + x) * 3 + c] = s / (2 * R + 1);
        }
        float *t = a; a = b; b = t;
    }
    for (int y = 0; y < dst->h; y++) {
        float v = clampf((y + .5f) / 8 - .5f, 0, h - 1.001f); int vy = (int)v; float fy = v - vy;
        for (int x = 0; x < dst->w; x++) {
            float u = clampf((x + .5f) / 8 - .5f, 0, w - 1.001f); int ux = (int)u; float fx = u - ux; uint32_t o = 0xff;
            const float *p = a + (vy * w + ux) * 3, *q = p + w * 3;
            float n = ((x * 7 + y * 13 + (x ^ y) * 5) & 15) / 16.f;
            for (int c = 0; c < 3; c++) { float t = p[c] + (p[c + 3] - p[c]) * fx, bt = q[c] + (q[c + 3] - q[c]) * fx; o = o << 8 | (uint32_t)(t + (bt - t) * fy + n); }
            dst->px[y * dst->w + x] = o;
        }
    }
    free(a); free(b);
}

typedef struct { const char *id, *name; int kind; uint32_t c[5]; } Scene; /* 0 dunas, 1 manchas, 2 noche */
static const Scene scenes[] = {
    { "dunas", "Dunas", 0, { 0x1b1e3c, 0xe08a6d, 0x9a4f63, 0x1a1230, 0xffd9a8 } },
    { "carmesi", "Carmesí", 0, { 0x0c0509, 0x7c1428, 0x4a0d1e, 0x0a0307, 0xff6b6b } },
    { "sakura", "Sakura", 0, { 0x8d5a86, 0xffc9d8, 0xd987a8, 0x4b2547, 0xfff1ec } },
    { "bruma", "Bruma", 0, { 0xb9cbd6, 0xf3ece2, 0x9fb4bf, 0x46606e, 0xffffff } },
    { "bosque", "Bosque", 0, { 0x123036, 0x9fc3a5, 0x3f7767, 0x071d1c, 0xf6f3c4 } },
    { "aurora", "Aurora", 1, { 0x070b1e, 0x1b6f7a, 0x5a3bb0, 0x0f9b76, 0x10204f } },
    { "crepusculo", "Crepúsculo", 1, { 0x1a0b2a, 0xd2527f, 0xf2965a, 0x4c2a85, 0x2a1247 } },
    { "papel", "Papel", 1, { 0xefe9e1, 0xf7d9c4, 0xd6e4ea, 0xf3e6ef, 0xfaf7f2 } },
    { "noche", "Noche", 2, { 0x03050f, 0x18244f, 0x0c1330, 0x04060e, 0xcfdcff } },
    { "grafito", "Grafito", 1, { 0x101114, 0x23262d, 0x17191e, 0x2b2e36, 0x0c0d0f } },
};
#define NSC ((int)(sizeof scenes / sizeof *scenes))
int scene_count(void) { return NSC; }
const char *scene_id(int i) { return scenes[i].id; }
const char *scene_name(int i) { return scenes[i].name; }
int scene_find(const char *id) { for (int i = 0; i < NSC; i++) if (!strcmp(scenes[i].id, id)) return i; return -1; }
int scene_moves(int i) { return scenes[i].kind == 1; }

static void f3(uint32_t c, float *o) { o[0] = c >> 16 & 255; o[1] = c >> 8 & 255; o[2] = c & 255; }
static float hash1(uint32_t n) { n = (n << 13) ^ n; n = n * (n * n * 15731u + 789221u) + 1376312589u; return (n & 0xffffff) / 16777216.f; }
static inline void store(Surf *d, int x, int y, const float *c) {
    float n = hash1(x * 1973u + y * 9277u); uint32_t o = 0xff;
    for (int k = 0; k < 3; k++) o = o << 8 | (uint32_t)clampf(c[k] + n, 0, 255);
    d->px[y * d->w + x] = o;
}
static void dunes(Surf *d, const Scene *s, int night) {
    float top[3], bot[3], far[3], near[3], sun[3]; f3(s->c[0], top); f3(s->c[1], bot); f3(s->c[2], far); f3(s->c[3], near); f3(s->c[4], sun);
    enum { L = 5 };
    for (int x = 0; x < d->w; x++) {
        float u = (float)x / d->h, rid[L];
        for (int k = 0; k < L; k++) {
            float q = k * 1.7f + (night ? 4 : 0);
            rid[k] = .56f + k * .095f + (.055f + k * .006f) * sinf(u * (1.9f + k * .35f) + q * 2.1f) + .028f * sinf(u * (4.3f + k) + q) + .006f * sinf(u * 13 + q * 3);
        }
        for (int y = 0; y < d->h; y++) {
            float v = (float)y / d->h, c[3], t = clampf(v / .68f, 0, 1); t = t * t * (3 - 2 * t);
            float dx = u - 1.66f, dy = v - .46f, rr = sqrtf(dx * dx + dy * dy), gl = expf(-rr * rr * 7) * (night ? .12f : .55f);
            float disc = night ? 0 : clampf((.075f - rr) * d->h * .8f, 0, 1) * .9f;
            for (int k = 0; k < 3; k++) { c[k] = top[k] + (bot[k] - top[k]) * t; c[k] += (sun[k] - c[k]) * gl; c[k] += (sun[k] - c[k]) * disc; }
            if (night && v < .7f) { float h = hash1(x * 7919u + y * 104729u); if (h > .9984f) { float b = (h - .9984f) / .0016f * (1 - v); for (int k = 0; k < 3; k++) c[k] += (sun[k] - c[k]) * b; } }
            for (int l = 0; l < L; l++) {
                float e = (v - rid[l]) * d->h; if (e <= 0) continue;
                float a = MIN(e, 1), m = (l + .35f) / (L - .65f), shade = clampf((v - rid[l]) / .25f, 0, 1);
                for (int k = 0; k < 3; k++) { float q = far[k] + (near[k] - far[k]) * m; q += (bot[k] - q) * (1 - shade) * .16f * (1 - m); c[k] += (q - c[k]) * a; }
            }
            store(d, x, y, c);
        }
    }
}
static void blobs(Surf *d, const Scene *s, float t) {
    enum { W = 61, H = 31 }; static float lo[H][W][3]; float col[5][3]; for (int i = 0; i < 5; i++) f3(s->c[i], col[i]);
    for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) {
        float u = x / 30.f, v = y / 30.f; float *c = lo[y][x]; memcpy(c, col[0], sizeof col[0]);
        for (int k = 1; k < 5; k++) {
            float px = 1 + .85f * sinf(t * (.21f + .05f * k) + k * 2.2f), py = .5f + .42f * cosf(t * (.17f + .04f * k) + k * 1.3f);
            float q = expf(-((u - px) * (u - px) * 1.5f + (v - py) * (v - py) * 3.2f)) * .85f;
            for (int i = 0; i < 3; i++) c[i] += (col[k][i] - c[i]) * q;
        }
    }
    /* ampliación en enteros (12 bits de fracción) con un tramado repetido, para que animarlo salga barato */
    static uint16_t noise[64][64]; if (!noise[0][1]) for (int y = 0; y < 64; y++) for (int x = 0; x < 64; x++) noise[y][x] = 1 + (uint16_t)(hash1(x * 1973u + y * 9277u) * 4094);
    for (int y = 0; y < d->h; y++) {
        float v = y * 30.f / d->h; int vy = (int)v; float fy = v - vy; int row[W][3];
        for (int x = 0; x < W; x++) for (int i = 0; i < 3; i++) row[x][i] = (int)(clampf(lo[vy][x][i] + (lo[vy + 1][x][i] - lo[vy][x][i]) * fy, 0, 254) * 4096);
        uint32_t *o = d->px + (size_t)y * d->w;
        for (int k = 0; k < W - 1; k++) {
            int xa = k * d->w / (W - 1), xb = (k + 1) * d->w / (W - 1), n = MAX(1, xb - xa), c[3], st[3];
            for (int i = 0; i < 3; i++) { c[i] = row[k][i]; st[i] = (row[k + 1][i] - row[k][i]) / n; }
            for (int x = xa; x < xb; x++) { int z = noise[y & 63][x & 63]; o[x] = 0xff000000 | (uint32_t)((c[0] + z) >> 12) << 16 | (uint32_t)((c[1] + z) >> 12) << 8 | (uint32_t)((c[2] + z) >> 12); for (int i = 0; i < 3; i++) c[i] += st[i]; }
        }
    }
}
void scene_draw(Surf *d, int i, float t) {
    const Scene *s = &scenes[i];
    if (s->kind == 1) blobs(d, s, t); else dunes(d, s, s->kind == 2);
}
