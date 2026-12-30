/* rory-actualiza: recibe por la entrada un paquete de actualización, comprueba su firma y lo instala en la otra ranura.
 *
 * Lo lanza rory-web como root, con la entrada y la salida en un socket. Es lo único con privilegios que toca datos de la red, así que
 * lo primero que lee es una cabecera de tamaño fijo y, si su firma no es de la Dell de casa, no lee nada más.
 * Paquete: 448 bytes de texto (relleno con ceros) + 64 de firma ECDSA P-256 (r y s) + la imagen .tar.gz. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <psa/crypto.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
enum { TEXTO = 448, FIRMA = 64, MAXIMO = 160 << 20 };
#define CASA "/run/rory-act"
#define IMAGEN CASA "/rory-os.tar.gz"
#define SERIE "/data/rory/sistema/serie"
static double limite;
static double reloj(void) { struct timespec t; clock_gettime(CLOCK_BOOTTIME, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static void registra(const char *t) { FILE *f = fopen("/run/rory/registro.log", "ae"); if (f) { fprintf(f, "[%.1f] actualiza: %s\n", reloj(), t); fclose(f); } }
static void fuera(const char *t) { unlink(IMAGEN); registra(t); dprintf(1, "error %s\n", t); exit(1); }
static size_t lee(void *p, size_t n) { /* hasta n bytes, dentro del plazo total */
    size_t k = 0;
    while (k < n) {
        double q = limite - reloj(); struct pollfd f = { 0, POLLIN, 0 }; if (q <= 0) break;
        int r = poll(&f, 1, (int)(q * 1000) + 1); if (r < 0 && errno == EINTR) continue;
        if (r <= 0) break;
        ssize_t w = read(0, (char *)p + k, n - k); if (w < 0 && errno == EINTR) continue;
        if (w <= 0) break;
        k += (size_t)w;
    }
    return k;
}
static int clave_publica(unsigned char *p) { /* 65 bytes en hexadecimal */
    char h[132] = ""; FILE *f = fopen("/etc/rory/actualizar.pub", "re"); if (!f) return 0;
    size_t n = fread(h, 1, 130, f); fclose(f); if (n != 130) return 0;
    for (int i = 0; i < 65; i++) { unsigned v; if (sscanf(h + 2 * i, "%2x", &v) != 1) return 0; p[i] = (unsigned char)v; }
    return p[0] == 4;
}
static int firma_buena(const unsigned char *c) {
    unsigned char p[65]; psa_key_id_t k; psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT;
    if (!clave_publica(p) || psa_crypto_init() != PSA_SUCCESS) return 0;
    psa_set_key_type(&a, PSA_KEY_TYPE_ECC_PUBLIC_KEY(PSA_ECC_FAMILY_SECP_R1)); psa_set_key_bits(&a, 256);
    psa_set_key_usage_flags(&a, PSA_KEY_USAGE_VERIFY_MESSAGE); psa_set_key_algorithm(&a, PSA_ALG_ECDSA(PSA_ALG_SHA_256));
    return psa_import_key(&a, p, sizeof p, &k) == PSA_SUCCESS && psa_verify_message(k, PSA_ALG_ECDSA(PSA_ALG_SHA_256), c, TEXTO, c + TEXTO, FIRMA) == PSA_SUCCESS;
}
int main(void) {
    unsigned char c[TEXTO + FIRMA], h[32]; static unsigned char b[65536];
    char version[16], suma[65], dentro[65], hex[65], serie[24], t[200]; long long s, antes = 0; long tam; int fin = 0; size_t nh;
    signal(SIGPIPE, SIG_IGN); umask(077); limite = reloj() + 10;
    if (lee(c, sizeof c) != sizeof c) fuera("El archivo no llegó entero.");
    if (memcmp(c, "RORY-ACT 1\n", 11)) fuera("Ese archivo no es una actualización de Rory.");
    if (!firma_buena(c)) fuera("La firma no es válida: el archivo no lo preparó tu Dell o está dañado.");
    c[TEXTO - 1] = 0;
    if (sscanf((char *)c, "RORY-ACT 1\nversion=%15[0-9.]\nserie=%lld\ntam=%ld\nsuma=%64[0-9a-f]\ndentro=%64[0-9a-f]\n%n", version, &s, &tam, suma, dentro, &fin) != 5 || !fin || c[fin] || strlen(suma) != 64 || strlen(dentro) != 64 || tam <= 0 || tam > MAXIMO || s <= 0) fuera("La cabecera del paquete no se entiende.");
    FILE *f = fopen(SERIE, "re"); if (f) { if (fscanf(f, "%lld", &antes) != 1) antes = 0; fclose(f); }
    if (s <= antes) fuera("Ese paquete no es más nuevo que el último instalado. Prepara uno nuevo en la Dell.");

    if ((mkdir(CASA, 0700) && errno != EEXIST)) fuera("No hay sitio para recibir la actualización.");
    unlink(IMAGEN); int fd = open(IMAGEN, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600); if (fd < 0) fuera("No hay sitio para recibir la actualización.");
    psa_hash_operation_t op = PSA_HASH_OPERATION_INIT; if (psa_hash_setup(&op, PSA_ALG_SHA_256) != PSA_SUCCESS) fuera("No se pudo comprobar la imagen.");
    limite = reloj() + 600;
    for (long falta = tam; falta > 0;) {
        size_t n = lee(b, falta < (long)sizeof b ? (size_t)falta : sizeof b); if (!n) fuera("La transferencia se cortó. No se cambió nada.");
        if (psa_hash_update(&op, b, n) != PSA_SUCCESS || write(fd, b, n) != (ssize_t)n) fuera("No hay sitio para recibir la actualización.");
        falta -= (long)n;
    }
    close(fd); if (psa_hash_finish(&op, h, sizeof h, &nh) != PSA_SUCCESS) fuera("No se pudo comprobar la imagen.");
    for (int i = 0; i < 32; i++) sprintf(hex + 2 * i, "%02x", h[i]);
    if (strcmp(hex, suma)) fuera("La imagen llegó dañada. No se cambió nada.");
    snprintf(t, sizeof t, "paquete %s con firma válida; se instala", version); registra(t);

    snprintf(serie, sizeof serie, "%lld", s); int p[2]; if (pipe2(p, O_CLOEXEC)) fuera("No se pudo empezar la instalación.");
    pid_t q = fork();
    if (!q) {
        int nul = open("/dev/null", O_RDWR); dup2(nul, 0); dup2(p[1], 1); dup2(nul, 2);
        char *env[] = { "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL }; execle("/usr/libexec/rory/actualizar", "actualizar", IMAGEN, suma, dentro, serie, (char *)NULL, env); _exit(127);
    }
    close(p[1]); size_t n = 0; ssize_t r; char o[400];
    while (q > 0 && (r = read(p[0], o + n, sizeof o - 1 - n)) != 0) { if (r < 0) { if (errno == EINTR) continue; break; } n += (size_t)r; if (n == sizeof o - 1) break; }
    o[n] = 0; o[strcspn(o, "\n")] = 0; close(p[0]); int st = 1; if (q > 0) waitpid(q, &st, 0);
    if (!WIFEXITED(st) || WEXITSTATUS(st)) fuera(*o ? o : "No se pudo instalar. El Echo sigue con la versión que tenía.");
    unlink(IMAGEN); registra(o); dprintf(1, "ok %s\n", version); close(0); close(1);
    sleep(4); sync(); kill(1, SIGTERM); /* reinicio ordenado, cuando la página ya tiene su respuesta */
    return 0;
}
