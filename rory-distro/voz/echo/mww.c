/* mww: intérprete mínimo de modelos microWakeWord (TFLite int8, en streaming) en C, para el Echo.
 *
 * Solo lo que usan esos modelos: CALL_ONCE, VAR_HANDLE, READ_VARIABLE, ASSIGN_VARIABLE, CONCATENATION, STRIDED_SLICE,
 * CONV_2D, DEPTHWISE_CONV_2D, FULLY_CONNECTED, RESHAPE, LOGISTIC, QUANTIZE, SPLIT_V, ADD, MUL, AVERAGE_POOL_2D, MAX_POOL_2D.
 * La aritmética entera sigue la de referencia de TensorFlow Lite; el resultado se compara con LiteRT en la Dell (pruebas_mww.py).
 * Todo lo que llega del archivo se comprueba: un modelo dañado se rechaza, nunca se lee fuera de él. */
#include "mww.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { OP_ADD = 0, OP_AVG = 1, OP_CONCAT = 2, OP_CONV = 3, OP_DW = 4, OP_FC = 9, OP_LOGISTIC = 14, OP_MAXP = 17, OP_MUL = 18, OP_RESHAPE = 22,
       OP_SLICE = 45, OP_SPLITV = 102, OP_QUANT = 114, OP_CALLONCE = 129, OP_VARH = 142, OP_READV = 143, OP_ASSIGNV = 144 };
enum { T_F32 = 0, T_I32 = 2, T_U8 = 3, T_I64 = 4, T_I16 = 7, T_I8 = 9, T_RES = 13 };
enum { MAXT = 512, MAXO = 256, MAXS = 4, MAXV = 64, MAXIO = 16 };

/* ---------- flatbuffers, con límites ---------- */
typedef struct { const uint8_t *b; size_t n; } Fb;
static int dentro(const Fb *f, size_t o, size_t k) { return o <= f->n && k <= f->n - o; }
static uint32_t u32(const Fb *f, size_t o) { if (!dentro(f, o, 4)) return 0; const uint8_t *p = f->b + o; return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint16_t u16(const Fb *f, size_t o) { if (!dentro(f, o, 2)) return 0; return (uint16_t)(f->b[o] | f->b[o + 1] << 8); }
/* posición del campo k de la tabla t, o 0 si no está */
static size_t campo(const Fb *f, size_t t, int k) {
    if (!t || !dentro(f, t, 4)) return 0; size_t vt = t - (size_t)(int32_t)u32(f, t); if (vt > f->n || !dentro(f, vt, 4)) return 0;
    uint16_t vl = u16(f, vt); if (4 + 2 * (size_t)k + 2 > vl) return 0; uint16_t o = u16(f, vt + 4 + 2 * (size_t)k); return o ? t + o : 0;
}
static size_t tabla(const Fb *f, size_t t, int k) { size_t p = campo(f, t, k); return p && dentro(f, p, 4) ? p + u32(f, p) : 0; }
static size_t vec(const Fb *f, size_t t, int k, uint32_t *n, size_t elem) {
    size_t p = tabla(f, t, k); if (!p || !dentro(f, p, 4)) { *n = 0; return 0; } *n = u32(f, p); if (*n > f->n / (elem ? elem : 1) || !dentro(f, p + 4, (size_t)*n * elem)) { *n = 0; return 0; } return p + 4;
}
static size_t vtab(const Fb *f, size_t v, uint32_t i) { size_t p = v + 4 * (size_t)i; return dentro(f, p, 4) ? p + u32(f, p) : 0; }
static int32_t i32c(const Fb *f, size_t t, int k, int32_t d) { size_t p = campo(f, t, k); return p ? (int32_t)u32(f, p) : d; }
static int i8c(const Fb *f, size_t t, int k, int d) { size_t p = campo(f, t, k); return p && dentro(f, p, 1) ? (int8_t)f->b[p] : d; }

/* ---------- el modelo ---------- */
typedef struct { int tipo, nd, dim[5], var; size_t n, bytes; uint8_t *d; const uint8_t *cte; float esc; int32_t zp; float *escs; int nesc; int res; } Ten;
typedef struct { int op, nin, nout, in[MAXIO], out[MAXIO]; size_t opt; } Op;
typedef struct { int nt, no, nin, nout, in[MAXIO], out[MAXIO]; Ten *t; Op *o; } Sub;
struct Mww { Fb f; uint8_t *arch; int ns; Sub s[MAXS]; int nv; struct { char nom[64]; uint8_t *d; size_t bytes; } v[MAXV]; int iniciado; char err[96]; };

static int mal(Mww *m, const char *e) { snprintf(m->err, sizeof m->err, "%s", e); return -1; }
static size_t tam(int tipo) { return tipo == T_F32 || tipo == T_I32 || tipo == T_RES ? 4 : tipo == T_I64 ? 8 : tipo == T_I16 ? 2 : 1; }

static int carga_sub(Mww *m, size_t st, Sub *s, const int *codigos, uint32_t ncod, size_t bufs, uint32_t nbuf) {
    const Fb *f = &m->f; uint32_t nt, no, ni, nu; size_t vt = vec(f, st, 0, &nt, 4), vo = vec(f, st, 3, &no, 4), vi = vec(f, st, 1, &ni, 4), vu = vec(f, st, 2, &nu, 4);
    if (nt > MAXT || no > MAXO || ni > MAXIO || nu > MAXIO) return mal(m, "modelo demasiado grande");
    s->nt = (int)nt; s->no = (int)no; s->nin = (int)ni; s->nout = (int)nu; s->t = calloc(nt ? nt : 1, sizeof *s->t); s->o = calloc(no ? no : 1, sizeof *s->o); if (!s->t || !s->o) return mal(m, "sin memoria");
    for (uint32_t i = 0; i < ni; i++) s->in[i] = (int)u32(f, vi + 4 * i); for (uint32_t i = 0; i < nu; i++) s->out[i] = (int)u32(f, vu + 4 * i);
    for (uint32_t i = 0; i < nt; i++) {
        Ten *t = &s->t[i]; size_t tt = vtab(f, vt, i); uint32_t nd; size_t sh = vec(f, tt, 0, &nd, 4); if (nd > 5) return mal(m, "tensor de más de 5 dimensiones");
        t->tipo = i8c(f, tt, 1, 0); t->nd = (int)nd; t->n = 1; for (uint32_t k = 0; k < nd; k++) { int32_t d = (int32_t)u32(f, sh + 4 * k); if (d < 0 || d > 65536) return mal(m, "dimensión no válida"); t->dim[k] = d; t->n *= (size_t)d; }
        if (t->n > (1u << 22)) return mal(m, "tensor demasiado grande");
        t->var = i8c(f, tt, 5, 0); t->bytes = t->n * tam(t->tipo);
        uint32_t b = (uint32_t)i32c(f, tt, 2, 0); if (b && b < nbuf) { uint32_t nb; size_t pd = vec(f, vtab(f, bufs, b), 0, &nb, 1); if (nb) { if (nb < t->bytes) return mal(m, "datos constantes cortos"); t->cte = f->b + pd; } }
        size_t q = tabla(f, tt, 4); if (q) { uint32_t ne, nz; size_t pe = vec(f, q, 2, &ne, 4), pz = vec(f, q, 3, &nz, 8);
            if (ne) { t->escs = malloc(ne * sizeof(float)); if (!t->escs) return mal(m, "sin memoria"); for (uint32_t k = 0; k < ne; k++) { uint32_t x = u32(f, pe + 4 * k); memcpy(&t->escs[k], &x, 4); } t->nesc = (int)ne; t->esc = t->escs[0]; }
            if (nz) t->zp = (int32_t)u32(f, pz); }
        t->d = calloc(t->bytes ? t->bytes : 1, 1); if (!t->d) return mal(m, "sin memoria"); if (t->cte) memcpy(t->d, t->cte, t->bytes);
        t->res = -1;
    }
    for (uint32_t i = 0; i < no; i++) {
        Op *o = &s->o[i]; size_t ot = vtab(f, vo, i); uint32_t c = (uint32_t)i32c(f, ot, 0, 0), a, b; if (c >= ncod) return mal(m, "operación desconocida");
        o->op = codigos[c]; size_t pa = vec(f, ot, 1, &a, 4), pb = vec(f, ot, 2, &b, 4); if (a > MAXIO || b > MAXIO) return mal(m, "demasiadas entradas");
        o->nin = (int)a; o->nout = (int)b; for (uint32_t k = 0; k < a; k++) { o->in[k] = (int32_t)u32(f, pa + 4 * k); if (o->in[k] >= (int)nt) return mal(m, "índice de tensor"); }
        for (uint32_t k = 0; k < b; k++) { o->out[k] = (int32_t)u32(f, pb + 4 * k); if (o->out[k] < 0 || o->out[k] >= (int)nt) return mal(m, "índice de tensor"); }
        o->opt = tabla(f, ot, 4);
        switch (o->op) { case OP_ADD: case OP_AVG: case OP_CONCAT: case OP_CONV: case OP_DW: case OP_FC: case OP_LOGISTIC: case OP_MAXP: case OP_MUL: case OP_RESHAPE:
            case OP_SLICE: case OP_SPLITV: case OP_QUANT: case OP_CALLONCE: case OP_VARH: case OP_READV: case OP_ASSIGNV: break;
            default: { char e[48]; snprintf(e, sizeof e, "operación %d no admitida", o->op); return mal(m, e); } }
    }
    return 0;
}

Mww *mww_abrir(const uint8_t *datos, size_t n, char *err, size_t nerr) {
    Mww *m = calloc(1, sizeof *m); if (!m) return NULL;
    m->arch = malloc(n ? n : 1); if (!m->arch) { free(m); return NULL; } memcpy(m->arch, datos, n); m->f.b = m->arch; m->f.n = n;
    const Fb *f = &m->f; size_t raiz = u32(f, 0); int ok = n >= 8 && !memcmp(f->b + 4, "TFL3", 4) && raiz < n;
    uint32_t nc = 0, ns = 0, nb = 0; size_t vc = ok ? vec(f, raiz, 1, &nc, 4) : 0, vs = ok ? vec(f, raiz, 2, &ns, 4) : 0, vb = ok ? vec(f, raiz, 4, &nb, 4) : 0;
    int *cod = calloc(nc ? nc : 1, sizeof *cod);
    if (!ok || !cod || !ns || ns > MAXS) { mal(m, ok ? "modelo sin subgrafos" : "no es un modelo TFLite"); goto fallo; }
    for (uint32_t i = 0; i < nc; i++) { size_t t = vtab(f, vc, i); int a = i8c(f, t, 0, 0); int32_t b = i32c(f, t, 3, 0); cod[i] = b > a ? b : a; }
    m->ns = (int)ns; for (uint32_t i = 0; i < ns; i++) if (carga_sub(m, vtab(f, vs, i), &m->s[i], cod, nc, vb, nb)) goto fallo;
    if (m->s[0].nin != 1 || m->s[0].nout != 1 || m->s[0].in[0] < 0 || m->s[0].out[0] < 0) { mal(m, "se espera una entrada y una salida"); goto fallo; }
    free(cod); return m;
fallo: if (err) snprintf(err, nerr, "%s", m->err); free(cod); mww_cerrar(m); return NULL;
}

void mww_cerrar(Mww *m) {
    if (!m) return;
    for (int i = 0; i < m->ns; i++) { for (int k = 0; k < m->s[i].nt; k++) { free(m->s[i].t[k].d); free(m->s[i].t[k].escs); } free(m->s[i].t); free(m->s[i].o); }
    for (int i = 0; i < m->nv; i++) free(m->v[i].d);
    free(m->arch); free(m);
}

/* ---------- aritmética de TFLite ---------- */
static int32_t sat_rdhm(int32_t a, int32_t b) { /* SaturatingRoundingDoublingHighMul */
    if (a == b && a == INT32_MIN) return INT32_MAX; int64_t ab = (int64_t)a * b; int32_t nudge = ab >= 0 ? (1 << 30) : (1 - (1 << 30)); return (int32_t)((ab + nudge) / (1ll << 31));
}
static int32_t rdpot(int32_t x, int e) { if (e <= 0) return x; int32_t mask = (int32_t)((1ll << e) - 1), rem = x & mask, thr = (mask >> 1) + (x < 0); return (x >> e) + (rem > thr); }
typedef struct { int32_t mul; int shift; } Qm;
static Qm qmul(double r) {
    Qm q = { 0, 0 }; if (r == 0) return q; int e; double s = frexp(r, &e); int64_t qf = llround(s * (1ll << 31)); if (qf == (1ll << 31)) { qf /= 2; e++; }
    if (e < -31) { e = 0; qf = 0; } q.mul = (int32_t)qf; q.shift = e; return q;
}
static int32_t mbqm(int32_t x, Qm q) { int ls = q.shift > 0 ? q.shift : 0, rs = q.shift > 0 ? 0 : -q.shift; return rdpot(sat_rdhm((int32_t)((uint32_t)x << ls), q.mul), rs); }
static int32_t lim(int32_t v, int32_t a, int32_t b) { return v < a ? a : v > b ? b : v; }
static void act(int a, int32_t zp, float esc, int32_t *lo, int32_t *hi) {
    *lo = -128; *hi = 127; if (a == 1) *lo = lim(zp, -128, 127); else if (a == 3) { *lo = lim(zp, -128, 127); *hi = lim(zp + (int32_t)lroundf(6.f / esc), -128, 127); } else if (a == 2) { *lo = lim(zp + (int32_t)lroundf(-1.f / esc), -128, 127); *hi = lim(zp + (int32_t)lroundf(1.f / esc), -128, 127); }
}
static int d4(const Ten *t, int k) { /* dimensión k en forma NHWC de 4, rellenando por delante */ int o = 4 - t->nd; return k < o ? 1 : t->dim[k - o]; }

static int conv(Mww *m, Sub *s, Op *o, int dw) {
    const Fb *f = &m->f; Ten *x = &s->t[o->in[0]], *w = &s->t[o->in[1]], *b = o->nin > 2 && o->in[2] >= 0 ? &s->t[o->in[2]] : NULL, *y = &s->t[o->out[0]];
    if (x->tipo != T_I8 || w->tipo != T_I8 || y->tipo != T_I8) return mal(m, "convolución no int8");
    int pad = i8c(f, o->opt, 0, 0), sw = i32c(f, o->opt, 1, 1), sh = i32c(f, o->opt, 2, 1), dm = dw ? i32c(f, o->opt, 3, 1) : 1, a = i8c(f, o->opt, dw ? 4 : 3, 0), dlw = i32c(f, o->opt, dw ? 5 : 4, 1), dlh = i32c(f, o->opt, dw ? 6 : 5, 1);
    int H = d4(x, 1), W = d4(x, 2), C = d4(x, 3), OH = d4(y, 1), OW = d4(y, 2), OC = d4(y, 3), KH = d4(w, 1), KW = d4(w, 2), N = d4(x, 0);
    if (sw < 1 || sh < 1 || dlw < 1 || dlh < 1 || (dw ? OC != C * dm || d4(w, 3) != OC : d4(w, 0) != OC || d4(w, 3) != C)) return mal(m, "convolución: formas");
    int ph = pad == 0 ? (((OH - 1) * sh + (KH - 1) * dlh + 1 - H) > 0 ? ((OH - 1) * sh + (KH - 1) * dlh + 1 - H) / 2 : 0) : 0, pw = pad == 0 ? (((OW - 1) * sw + (KW - 1) * dlw + 1 - W) > 0 ? ((OW - 1) * sw + (KW - 1) * dlw + 1 - W) / 2 : 0) : 0;
    int32_t lo, hi; act(a, y->zp, y->esc, &lo, &hi); const int8_t *X = (const int8_t *)x->d, *Wt = (const int8_t *)w->d; int8_t *Y = (int8_t *)y->d; const int32_t *B = b ? (const int32_t *)b->d : NULL;
    for (int oc = 0; oc < OC; oc++) {
        float we = w->nesc > oc ? w->escs[oc] : w->esc; Qm q = qmul((double)x->esc * we / y->esc);
        for (int n = 0; n < N; n++) for (int oy = 0; oy < OH; oy++) for (int ox = 0; ox < OW; ox++) {
            int32_t acc = B ? B[oc] : 0;
            for (int ky = 0; ky < KH; ky++) { int iy = oy * sh - ph + ky * dlh; if (iy < 0 || iy >= H) continue;
                for (int kx = 0; kx < KW; kx++) { int ix = ox * sw - pw + kx * dlw; if (ix < 0 || ix >= W) continue;
                    const int8_t *px = X + (((size_t)n * H + iy) * W + ix) * C;
                    if (dw) acc += ((int32_t)px[oc / dm] - x->zp) * Wt[((size_t)ky * KW + kx) * OC + oc];
                    else { const int8_t *pk = Wt + (((size_t)oc * KH + ky) * KW + kx) * C; for (int c = 0; c < C; c++) acc += ((int32_t)px[c] - x->zp) * pk[c]; } } }
            Y[(((size_t)n * OH + oy) * OW + ox) * OC + oc] = (int8_t)lim(mbqm(acc, q) + y->zp, lo, hi);
        }
    }
    return 0;
}
static int fc(Mww *m, Sub *s, Op *o) {
    Ten *x = &s->t[o->in[0]], *w = &s->t[o->in[1]], *b = o->nin > 2 && o->in[2] >= 0 ? &s->t[o->in[2]] : NULL, *y = &s->t[o->out[0]];
    if (x->tipo != T_I8 || w->tipo != T_I8 || y->tipo != T_I8 || w->nd != 2) return mal(m, "fully connected no int8");
    int U = w->dim[0], K = w->dim[1]; if (!K || x->n % (size_t)K || y->n != x->n / (size_t)K * (size_t)U) return mal(m, "fully connected: formas");
    int32_t lo, hi; act(i8c(&m->f, o->opt, 0, 0), y->zp, y->esc, &lo, &hi); Qm q = qmul((double)x->esc * w->esc / y->esc);
    for (size_t r = 0; r < x->n / (size_t)K; r++) for (int u = 0; u < U; u++) {
        int32_t acc = b ? ((const int32_t *)b->d)[u] : 0; const int8_t *px = (const int8_t *)x->d + r * (size_t)K, *pw = (const int8_t *)w->d + (size_t)u * K;
        for (int k = 0; k < K; k++) acc += ((int32_t)px[k] - x->zp) * (pw[k] - w->zp);
        ((int8_t *)y->d)[r * (size_t)U + u] = (int8_t)lim(mbqm(acc, q) + y->zp, lo, hi);
    }
    return 0;
}
static int recorte(Mww *m, Sub *s, Op *o) { /* STRIDED_SLICE, hasta 5 dimensiones, sin máscaras raras */
    const Fb *f = &m->f; Ten *x = &s->t[o->in[0]], *bg = &s->t[o->in[1]], *en = &s->t[o->in[2]], *st = &s->t[o->in[3]], *y = &s->t[o->out[0]];
    int bm = i32c(f, o->opt, 0, 0), em = i32c(f, o->opt, 1, 0), nd = x->nd; if (i32c(f, o->opt, 2, 0) || i32c(f, o->opt, 3, 0) || bg->tipo != T_I32 || (int)bg->n != nd) return mal(m, "strided slice no admitido");
    int ini[5], fin[5], pas[5], dim[5]; size_t paso[5]; for (int k = 0; k < 5; k++) { ini[k] = 0; fin[k] = 1; pas[k] = 1; dim[k] = 1; }
    for (int k = 0; k < nd; k++) { int D = x->dim[k], a = ((int32_t *)bg->d)[k], e = ((int32_t *)en->d)[k], p = ((int32_t *)st->d)[k]; if (p != 1) return mal(m, "strided slice con paso");
        if (a < 0) a += D; if (e < 0) e += D; if (bm >> k & 1) a = 0; if (em >> k & 1) e = D; a = lim(a, 0, D); e = lim(e, 0, D); ini[k] = a; fin[k] = e; pas[k] = p; dim[k] = D; }
    size_t el = tam(x->tipo), acc = 1; for (int k = nd - 1; k >= 0; k--) { paso[k] = acc; acc *= (size_t)dim[k]; }
    size_t n = 0; int i[5]; for (i[0] = ini[0]; i[0] < (nd > 0 ? fin[0] : 1); i[0]++) for (i[1] = nd > 1 ? ini[1] : 0; i[1] < (nd > 1 ? fin[1] : 1); i[1]++) for (i[2] = nd > 2 ? ini[2] : 0; i[2] < (nd > 2 ? fin[2] : 1); i[2]++)
        for (i[3] = nd > 3 ? ini[3] : 0; i[3] < (nd > 3 ? fin[3] : 1); i[3]++) for (i[4] = nd > 4 ? ini[4] : 0; i[4] < (nd > 4 ? fin[4] : 1); i[4]++) {
            size_t off = 0; for (int k = 0; k < nd; k++) off += (size_t)i[k] * paso[k]; if (n >= y->n) return mal(m, "strided slice: salida"); memcpy(y->d + n * el, x->d + off * el, el); n++; }
    (void)pas; return n == y->n ? 0 : mal(m, "strided slice: tamaño");
}
static int concat(Mww *m, Sub *s, Op *o) {
    Ten *y = &s->t[o->out[0]]; int ax = i32c(&m->f, o->opt, 0, 0); if (ax < 0) ax += y->nd; if (ax < 0 || ax >= y->nd) return mal(m, "concatenación: eje");
    size_t ext = 1, el = tam(y->tipo); for (int k = 0; k < ax; k++) ext *= (size_t)y->dim[k]; size_t pos = 0, fila = y->n / (ext ? ext : 1);
    for (int i = 0; i < o->nin; i++) { Ten *x = &s->t[o->in[i]]; size_t fx = x->n / (ext ? ext : 1); if (x->tipo != y->tipo || pos + fx > fila || (x->tipo == T_I8 && (x->esc != y->esc || x->zp != y->zp))) return mal(m, "concatenación: entradas");
        for (size_t e = 0; e < ext; e++) memcpy(y->d + (e * fila + pos) * el, x->d + e * fx * el, fx * el); pos += fx; }
    return pos == fila ? 0 : mal(m, "concatenación: tamaño");
}
static int splitv(Mww *m, Sub *s, Op *o) {
    Ten *x = &s->t[o->in[0]], *ax = &s->t[o->in[2]]; int a = ((int32_t *)ax->d)[0]; if (a < 0) a += x->nd; if (a < 0 || a >= x->nd) return mal(m, "split: eje");
    size_t ext = 1, el = tam(x->tipo); for (int k = 0; k < a; k++) ext *= (size_t)x->dim[k]; size_t fila = x->n / (ext ? ext : 1), pos = 0;
    for (int i = 0; i < o->nout; i++) { Ten *y = &s->t[o->out[i]]; size_t fy = y->n / (ext ? ext : 1); if (pos + fy > fila) return mal(m, "split: tamaño");
        for (size_t e = 0; e < ext; e++) memcpy(y->d + e * fy * el, x->d + (e * fila + pos) * el, fy * el); pos += fy; }
    return 0;
}
static int bin(Mww *m, Sub *s, Op *o, int mul) { /* ADD y MUL int8 sin difusión */
    Ten *a = &s->t[o->in[0]], *b = &s->t[o->in[1]], *y = &s->t[o->out[0]]; if (a->n != y->n || b->n != y->n || y->tipo != T_I8) return mal(m, "add/mul: formas");
    int32_t lo, hi; act(i8c(&m->f, o->opt, 0, 0), y->zp, y->esc, &lo, &hi); const int8_t *A = (const int8_t *)a->d, *B = (const int8_t *)b->d; int8_t *Y = (int8_t *)y->d;
    if (mul) { Qm q = qmul((double)a->esc * b->esc / y->esc); for (size_t i = 0; i < y->n; i++) Y[i] = (int8_t)lim(mbqm((A[i] - a->zp) * (B[i] - b->zp), q) + y->zp, lo, hi); return 0; }
    const int ls = 20; double dos = 2.0 * (a->esc > b->esc ? a->esc : b->esc); Qm qa = qmul(a->esc / dos), qb = qmul(b->esc / dos), qy = qmul(dos / ((1 << ls) * (double)y->esc));
    for (size_t i = 0; i < y->n; i++) { int32_t x1 = mbqm((A[i] - a->zp) * (1 << ls), qa), x2 = mbqm((B[i] - b->zp) * (1 << ls), qb); Y[i] = (int8_t)lim(mbqm(x1 + x2, qy) + y->zp, lo, hi); }
    return 0;
}
static int pool(Mww *m, Sub *s, Op *o, int mx) {
    const Fb *f = &m->f; Ten *x = &s->t[o->in[0]], *y = &s->t[o->out[0]]; int pad = i8c(f, o->opt, 0, 0), sw = i32c(f, o->opt, 1, 1), sh = i32c(f, o->opt, 2, 1), fw = i32c(f, o->opt, 3, 1), fh = i32c(f, o->opt, 4, 1);
    int H = d4(x, 1), W = d4(x, 2), C = d4(x, 3), OH = d4(y, 1), OW = d4(y, 2), N = d4(x, 0); if (sw < 1 || sh < 1 || x->tipo != T_I8) return mal(m, "pool");
    int ph = pad == 0 ? (((OH - 1) * sh + fh - H) > 0 ? ((OH - 1) * sh + fh - H) / 2 : 0) : 0, pw = pad == 0 ? (((OW - 1) * sw + fw - W) > 0 ? ((OW - 1) * sw + fw - W) / 2 : 0) : 0;
    int32_t lo, hi; act(i8c(f, o->opt, 5, 0), y->zp, y->esc, &lo, &hi);
    for (int n = 0; n < N; n++) for (int oy = 0; oy < OH; oy++) for (int ox = 0; ox < OW; ox++) for (int c = 0; c < C; c++) {
        int32_t acc = mx ? -128 : 0, k = 0;
        for (int ky = 0; ky < fh; ky++) for (int kx = 0; kx < fw; kx++) { int iy = oy * sh - ph + ky, ix = ox * sw - pw + kx; if (iy < 0 || iy >= H || ix < 0 || ix >= W) continue;
            int32_t v = ((const int8_t *)x->d)[(((size_t)n * H + iy) * W + ix) * C + c]; if (mx) { if (v > acc) acc = v; } else acc += v; k++; }
        if (!mx && k) acc = acc > 0 ? (acc + k / 2) / k : (acc - k / 2) / k;
        ((int8_t *)y->d)[(((size_t)n * OH + oy) * OW + ox) * C + c] = (int8_t)lim(acc, lo, hi);
    }
    return 0;
}
static int logistic(Mww *m, Sub *s, Op *o) { /* como LiteRT: tabla calculada en coma flotante */
    Ten *x = &s->t[o->in[0]], *y = &s->t[o->out[0]]; if (x->n != y->n) return mal(m, "logistic: formas");
    if (x->tipo == T_I8 && y->tipo == T_I8) { for (size_t i = 0; i < x->n; i++) { float v = x->esc * (((int8_t *)x->d)[i] - x->zp), r = 1.f / (1.f + expf(-v)); ((int8_t *)y->d)[i] = (int8_t)lim((int32_t)lroundf(r / y->esc) + y->zp, -128, 127); } return 0; }
    if (x->tipo == T_I8 && y->tipo == T_U8) { for (size_t i = 0; i < x->n; i++) { float v = x->esc * (((int8_t *)x->d)[i] - x->zp), r = 1.f / (1.f + expf(-v)); y->d[i] = (uint8_t)lim((int32_t)lroundf(r / y->esc) + y->zp, 0, 255); } return 0; }
    return mal(m, "logistic: tipos");
}
static int quant(Mww *m, Sub *s, Op *o) {
    Ten *x = &s->t[o->in[0]], *y = &s->t[o->out[0]]; if (x->n != y->n) return mal(m, "quantize: formas");
    for (size_t i = 0; i < x->n; i++) {
        float v = x->tipo == T_F32 ? ((float *)x->d)[i] : x->tipo == T_I8 ? x->esc * (((int8_t *)x->d)[i] - x->zp) : x->tipo == T_U8 ? x->esc * (x->d[i] - x->zp) : NAN; if (isnan(v)) return mal(m, "quantize: tipo");
        int32_t q = (int32_t)lroundf(v / y->esc) + y->zp;
        if (y->tipo == T_I8) ((int8_t *)y->d)[i] = (int8_t)lim(q, -128, 127); else if (y->tipo == T_U8) y->d[i] = (uint8_t)lim(q, 0, 255); else return mal(m, "quantize: salida");
    }
    return 0;
}
static int recurso(Mww *m, Sub *s, Op *o) { /* VAR_HANDLE: el nombre compartido identifica la variable entre subgrafos */
    char nom[64] = ""; uint32_t n; size_t p = vec(&m->f, o->opt, 1, &n, 1); if (n >= sizeof nom) return mal(m, "nombre de variable"); if (n) memcpy(nom, m->f.b + p, n);
    int i; for (i = 0; i < m->nv && strcmp(m->v[i].nom, nom); i++); if (i == m->nv) { if (m->nv == MAXV) return mal(m, "demasiadas variables"); snprintf(m->v[i].nom, sizeof m->v[i].nom, "%s", nom); m->nv++; }
    ((int32_t *)s->t[o->out[0]].d)[0] = i; s->t[o->out[0]].res = i; return 0;
}
static int corre(Mww *m, int sg);
static int paso(Mww *m, Sub *s, Op *o) {
    switch (o->op) {
    case OP_CONV: return conv(m, s, o, 0);
    case OP_DW: return conv(m, s, o, 1);
    case OP_FC: return fc(m, s, o);
    case OP_SLICE: return recorte(m, s, o);
    case OP_CONCAT: return concat(m, s, o);
    case OP_SPLITV: return splitv(m, s, o);
    case OP_ADD: return bin(m, s, o, 0);
    case OP_MUL: return bin(m, s, o, 1);
    case OP_AVG: return pool(m, s, o, 0);
    case OP_MAXP: return pool(m, s, o, 1);
    case OP_LOGISTIC: return logistic(m, s, o);
    case OP_QUANT: return quant(m, s, o);
    case OP_RESHAPE: { Ten *x = &s->t[o->in[0]], *y = &s->t[o->out[0]]; if (x->bytes != y->bytes) return mal(m, "reshape: tamaño"); memcpy(y->d, x->d, y->bytes); return 0; }
    case OP_VARH: return recurso(m, s, o);
    case OP_CALLONCE: { int g = i32c(&m->f, o->opt, 0, -1); if (m->iniciado) return 0; if (g <= 0 || g >= m->ns) return mal(m, "call once"); m->iniciado = 1; return corre(m, g); }
    case OP_READV: case OP_ASSIGNV: {
        int r = s->t[o->in[0]].res; if (r < 0) r = ((int32_t *)s->t[o->in[0]].d)[0]; if (r < 0 || r >= m->nv) return mal(m, "variable desconocida");
        Ten *t = &s->t[o->op == OP_READV ? o->out[0] : o->in[1]];
        if (!m->v[r].d) { m->v[r].d = calloc(t->bytes ? t->bytes : 1, 1); m->v[r].bytes = t->bytes; if (!m->v[r].d) return mal(m, "sin memoria"); }
        if (m->v[r].bytes != t->bytes) return mal(m, "variable: tamaño");
        if (o->op == OP_READV) memcpy(t->d, m->v[r].d, t->bytes); else memcpy(m->v[r].d, t->d, t->bytes);
        return 0; }
    }
    return mal(m, "operación no admitida");
}
static int corre(Mww *m, int sg) { Sub *s = &m->s[sg]; for (int i = 0; i < s->no; i++) if (paso(m, s, &s->o[i])) return -1; return 0; }

size_t mww_entrada(const Mww *m) { return m->s[0].t[m->s[0].in[0]].n; }
int mww_tipo_salida(const Mww *m) { return m->s[0].t[m->s[0].out[0]].tipo; }
const char *mww_error(const Mww *m) { return m->err; }

int mww_paso(Mww *m, const int8_t *x, size_t n, int *prob) {
    Sub *s = &m->s[0]; Ten *e = &s->t[s->in[0]], *y = &s->t[s->out[0]]; if (n != e->n || e->tipo != T_I8) return mal(m, "entrada");
    memcpy(e->d, x, n); if (corre(m, 0)) return -1;
    *prob = y->tipo == T_U8 ? y->d[0] : y->tipo == T_I8 ? ((int8_t *)y->d)[0] + 128 : -1; return *prob < 0 ? mal(m, "salida") : 0;
}
