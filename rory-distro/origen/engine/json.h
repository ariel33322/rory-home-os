#ifndef JSON_H
#define JSON_H
#include <stddef.h>
typedef struct Json { char t; /* o a s n b 0 */ char *k, *s; double n; struct Json *kid, *next; } Json;
Json *json_parse(const char *s);   /* NULL si no es JSON válido */
void json_free(Json *j);
Json *json_get(const Json *j, const char *k);
double json_num(const Json *j, const char *k, double d);
int json_bool(const Json *j, const char *k, int d);
const char *json_str(const Json *j, const char *k, const char *d);
typedef struct { char *p; size_t n, cap; } Buf;
void buf_f(Buf *b, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
void buf_q(Buf *b, const char *s); /* cadena entre comillas */
#endif
