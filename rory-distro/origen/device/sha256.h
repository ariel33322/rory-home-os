/* SHA-256 y HMAC (FIPS 180-4, RFC 2104). */
#ifndef SHA256_H
#define SHA256_H
#include <stddef.h>
#include <stdint.h>
typedef struct { uint32_t h[8]; uint64_t n; uint8_t b[64]; } Sha;
void sha_init(Sha *s);
void sha_add(Sha *s, const void *p, size_t n);
void sha_end(Sha *s, uint8_t out[32]);
void sha_hex(const void *p, size_t n, char out[65]);
void hmac(const void *key, size_t kn, const void *msg, size_t n, uint8_t out[32]);
void to_hex(const uint8_t *p, size_t n, char *out);
#endif
