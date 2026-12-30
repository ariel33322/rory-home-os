/* FreeType pide Brotli solo para abrir fuentes WOFF2 y la de Alpine viene como bytecode de GCC, que clang no
 * enlaza. Rory Home no usa WOFF2: aquí se rechaza (0 = BROTLI_DECODER_RESULT_ERROR). */
#include <stddef.h>
int BrotliDecoderDecompress(size_t n, const unsigned char *in, size_t *out_n, unsigned char *out);
int BrotliDecoderDecompress(size_t n, const unsigned char *in, size_t *out_n, unsigned char *out) { (void)n; (void)in; (void)out_n; (void)out; return 0; }
