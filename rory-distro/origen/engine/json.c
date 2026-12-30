#include "json.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

void json_free(Json *j) { while (j) { Json *n = j->next; json_free(j->kid); free(j->k); free(j->s); free(j); j = n; } }
static void ws(const char **p) { while (**p == ' ' || **p == '\n' || **p == '\t' || **p == '\r') ++*p; }
static int hex4(const char *p, unsigned *o) { *o = 0; for (int i = 0; i < 4; i++) { char c = p[i]; int v = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 87 : c >= 'A' && c <= 'F' ? c - 55 : -1; if (v < 0) return 0; *o = *o << 4 | v; } return 1; }
static char *str(const char **p) {
    const char *s = *p + 1, *e = s; while (*e && *e != '"') e += *e == '\\' && e[1] ? 2 : 1;
    if (!*e) return NULL;
    char *o = malloc(e - s + 1), *w = o;
    while (s < e) {
        if ((unsigned char)*s < 32) { free(o); return NULL; }
        if (*s != '\\') { *w++ = *s++; continue; }
        s++;
        unsigned u, v;
        switch (*s++) {
        case 'n': *w++ = '\n'; break; case 't': *w++ = '\t'; break; case 'r': case 'b': case 'f': *w++ = ' '; break;
        case '"': *w++ = '"'; break; case '\\': *w++ = '\\'; break; case '/': *w++ = '/'; break;
        case 'u':
            if (!hex4(s, &u)) { free(o); return NULL; }
            s += 4;
            if (u >= 0xd800 && u < 0xdc00 && s[0] == '\\' && s[1] == 'u' && hex4(s + 2, &v) && v >= 0xdc00 && v < 0xe000) { u = 0x10000 + ((u - 0xd800) << 10) + (v - 0xdc00); s += 6; }
            if (!u) u = ' ';
            if (u < 0x80) *w++ = u; else if (u < 0x800) { *w++ = 0xc0 | u >> 6; *w++ = 0x80 | (u & 63); }
            else if (u < 0x10000) { *w++ = 0xe0 | u >> 12; *w++ = 0x80 | (u >> 6 & 63); *w++ = 0x80 | (u & 63); }
            else { *w++ = 0xf0 | u >> 18; *w++ = 0x80 | (u >> 12 & 63); *w++ = 0x80 | (u >> 6 & 63); *w++ = 0x80 | (u & 63); }
            break;
        default: free(o); return NULL;
        }
    }
    *w = 0; *p = e + 1; return o;
}
static Json *val(const char **p, int depth) {
    ws(p); if (depth > 16) return NULL;
    Json *j = calloc(1, sizeof *j); char c = **p;
    if (c == '{' || c == '[') {
        char end = c == '{' ? '}' : ']'; Json **tail = &j->kid; j->t = c == '{' ? 'o' : 'a'; ++*p; ws(p);
        if (**p == end) { ++*p; return j; }
        for (;;) {
            char *k = NULL; ws(p);
            if (c == '{') { if (**p != '"' || !(k = str(p))) goto bad; ws(p); if (**p != ':') { free(k); goto bad; } ++*p; }
            Json *v = val(p, depth + 1); if (!v) { free(k); goto bad; }
            v->k = k; *tail = v; tail = &v->next; ws(p);
            if (**p == ',') { ++*p; continue; }
            if (**p == end) { ++*p; return j; }
            goto bad;
        }
    }
    if (c == '"') { j->t = 's'; if ((j->s = str(p))) return j; goto bad; }
    if (!strncmp(*p, "true", 4)) { j->t = 'b'; j->n = 1; *p += 4; return j; }
    if (!strncmp(*p, "false", 5)) { j->t = 'b'; *p += 5; return j; }
    if (!strncmp(*p, "null", 4)) { j->t = '0'; *p += 4; return j; }
    if (c == '-' || (c >= '0' && c <= '9')) { char *e; j->t = 'n'; j->n = strtod(*p, &e); if (e != *p && isfinite(j->n)) { *p = e; return j; } }
bad: json_free(j); return NULL;
}
Json *json_parse(const char *s) { if (!s) return NULL; Json *j = val(&s, 0); ws(&s); if (j && *s) { json_free(j); return NULL; } return j; }
Json *json_get(const Json *j, const char *k) { if (!j || j->t != 'o') return NULL; for (Json *c = j->kid; c; c = c->next) if (c->k && !strcmp(c->k, k)) return c; return NULL; }
double json_num(const Json *j, const char *k, double d) { Json *v = json_get(j, k); return v && v->t == 'n' ? v->n : d; }
int json_bool(const Json *j, const char *k, int d) { Json *v = json_get(j, k); return v && v->t == 'b' ? v->n != 0 : d; }
const char *json_str(const Json *j, const char *k, const char *d) { Json *v = json_get(j, k); return v && v->t == 's' ? v->s : d; }
void buf_f(Buf *b, const char *fmt, ...) {
    va_list a; va_start(a, fmt); va_list c; va_copy(c, a); int n = vsnprintf(NULL, 0, fmt, a); va_end(a);
    if (b->n + n + 1 > b->cap) { b->cap = (b->n + n + 1) * 2; b->p = realloc(b->p, b->cap); }
    vsnprintf(b->p + b->n, n + 1, fmt, c); va_end(c); b->n += n;
}
void buf_q(Buf *b, const char *s) {
    buf_f(b, "\"");
    for (; *s; s++) if (*s == '"' || *s == '\\') buf_f(b, "\\%c", *s); else if ((unsigned char)*s < 32) buf_f(b, "\\u%04x", *s); else buf_f(b, "%c", *s);
    buf_f(b, "\"");
}
