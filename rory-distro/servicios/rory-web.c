/* Web local: el panel cifrado en 443 y, en 80, el estado público, las actualizaciones firmadas y el paso a 443.
 * Los archivos salen de una lista cerrada; nunca de una ruta que diga el cliente.
 *
 * El panel usa TLS 1.3 con una clave y un certificado que el propio Echo se hace la primera vez (el navegador avisa: nadie los avala).
 * Cuentas, sesiones y ajustes los decide rory-panel; aquí solo se le pasan las peticiones /api por un socket local.
 * Si el cifrado no arranca, en 80 queda la página sencilla para actualizar. También está siempre en /basica.
 *
 * Dos procesos: el que habla con la red no tiene privilegios (uid 65534) y nunca interpreta el paquete; el otro, de root, solo sabe
 * lanzar rory-actualiza con el extremo de un socket. La seguridad está en la firma, que comprueba rory-actualiza: por eso basta HTTP. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <mbedtls/pk.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include <poll.h>
#include <psa/crypto.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/statvfs.h>
#include <sys/sysinfo.h>
#include <sys/time.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

enum { MAXIMO = 161 << 20, MAXAPI = 16384, HIJOS = 12 };
#ifndef RORY_TEST
#define PUERTO_HTTP 80
#define PUERTO_TLS 443
#define UID_WEB 65534
#define UID_PANEL 205
#define ARCHIVOS "/usr/share/rory/panel/"
#define CLAVE_TLS "/data/rory/sistema/web-tls"
#define DISCO "/data"
#endif
static const char PAGINA[] =
"<!doctype html><html lang=es><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Rory Home OS</title><style>"
"*{box-sizing:border-box}body{background:#09090b;color:#f7f7f8;font:17px system-ui,sans-serif;margin:0;padding:6vh 16px}main{max-width:520px;margin:auto}"
"section{background:#121216;border:1px solid #29292e;border-radius:16px;padding:22px;margin:0 0 18px}h1{font-size:28px;margin:0 0 18px}h2{font-size:20px;margin:0 0 10px}"
"dl{display:grid;grid-template-columns:1fr auto;gap:12px;margin:0}dt,p{color:#a1a1aa}dd{margin:0;text-align:right}p{margin:0 0 16px;line-height:1.45}"
"input{width:100%;margin:0 0 14px;color:#a1a1aa;font:inherit}button{width:100%;padding:14px;border:0;border-radius:10px;background:#c5223b;color:#fff;font:600 17px system-ui;cursor:pointer}"
"button:disabled{background:#29292e;color:#a1a1aa;cursor:default}progress{width:100%;height:10px;margin:14px 0 0;accent-color:#c5223b}#dice{margin:14px 0 0;color:#f7f7f8}#dice.mal{color:#ff8b9a}#dice.bien{color:#7be0a4}[hidden]{display:none}"
"</style><main><h1>Rory Home OS</h1><section><dl><dt>Versión</dt><dd id=version>…</dd><dt>Dirección</dt><dd id=dir>…</dd><dt>Encendido desde hace</dt><dd id=arriba>…</dd><dt>Memoria libre</dt><dd id=memoria>…</dd></dl></section>"
"<section><h2>Actualizar</h2><p>Elige el archivo <b>.rory</b> que preparó tu Dell. El Echo comprueba la firma, lo instala y se reinicia. Si la versión nueva no arranca, vuelve sola a la de ahora.</p>"
"<input type=file id=archivo accept=.rory aria-label='Archivo de actualización'><button id=instalar disabled>Instalar actualización</button><progress id=avance max=100 value=0 hidden></progress><p id=dice role=status hidden></p></section>"
"</main><script src=/panel.js></script></html>";
static const char GUION[] =
"(()=>{const $=i=>document.getElementById(i);let ahora=null,ocupado=false;\n"
"const di=(t,c='')=>{$('dice').hidden=false;$('dice').className=c;$('dice').textContent=t};\n"
"const estado=async()=>{const c=new AbortController(),k=setTimeout(()=>c.abort(),4000);try{const e=await(await fetch('/api/estado',{cache:'no-store',signal:c.signal})).json();"
"$('version').textContent=e.version;$('dir').textContent=location.host;$('arriba').textContent=Math.floor(e.segundos/3600)+' h '+Math.floor(e.segundos/60%60)+' min';$('memoria').textContent=e.memoria+' MB';ahora=e;return e}catch{return null}finally{clearTimeout(k)}};\n"
"const libre=()=>{ocupado=false;$('avance').hidden=true;$('instalar').disabled=!$('archivo').files.length;$('archivo').disabled=false};\n"
"const espera=async(nueva,antes)=>{const fin=Date.now()+300000;di('Instalada. El Echo se está reiniciando…');while(Date.now()<fin){await new Promise(r=>setTimeout(r,3000));const e=await estado();if(e&&e.segundos<antes){"
"e.version===nueva?di('Listo: el Echo ya funciona con la versión '+nueva+'.','bien'):di('El Echo volvió a la versión '+e.version+': la '+nueva+' no arrancó.','mal');return libre()}}"
"di('El Echo no responde en esta dirección. Puede haber cambiado: mírala en la pantalla del Echo.','mal');libre()};\n"
"$('archivo').onchange=libre;\n"
"$('instalar').onclick=()=>{const f=$('archivo').files[0];if(!f||ocupado)return;ocupado=true;$('instalar').disabled=$('archivo').disabled=true;$('avance').hidden=false;$('avance').value=0;di('Enviando…');"
"const x=new XMLHttpRequest();x.open('POST','/api/actualizar');x.setRequestHeader('X-Rory','actualizar');x.setRequestHeader('Content-Type','application/octet-stream');"
"x.upload.onprogress=e=>{$('avance').value=100*e.loaded/e.total;if(e.loaded===e.total)di('Comprobando e instalando. No desconectes el Echo…')};"
"x.onload=()=>{let r={};try{r=JSON.parse(x.responseText)}catch{}if(x.status===200&&r.version)espera(r.version,ahora?ahora.segundos:1e12);else{di(r.error||'El Echo no aceptó el archivo.','mal');libre()}};"
"x.onerror=()=>{di('Se perdió la conexión con el Echo. Revisa la versión antes de repetir.','mal');libre()};x.send(f)};\n"
"estado();setInterval(()=>{if(!ocupado)estado()},15000)})();\n";

static int local(unsigned ip) {
    ip = ntohl(ip);
#ifdef RORY_TEST
    if (ip >> 24 == 127) return 1;
#endif
    return ip >> 24 == 10 || ip >> 20 == 0xac1 || ip >> 16 == 0xc0a8;
}

/* ---------- el cliente: con o sin cifrar ---------- */
static mbedtls_ssl_context tls; static int cifrado, hay_tls, sobra; /* cifrado: esta conexión; hay_tls: el panel está en marcha; sobra: se contestó sin leer todo lo enviado */
static unsigned char par[4096]; static size_t clave_n, cert_n;  /* clave y certificado DER, seguidos */
static int tx(void *c, const unsigned char *b, size_t n) { ssize_t r = send(*(int *)c, b, n, MSG_NOSIGNAL); return r > 0 ? (int)r : MBEDTLS_ERR_SSL_CONN_EOF; }
static int rx(void *c, unsigned char *b, size_t n) { ssize_t r = recv(*(int *)c, b, n, 0); return r > 0 ? (int)r : MBEDTLS_ERR_SSL_CONN_EOF; }
static int todo(int fd, const char *p, size_t n) { /* escribe todo o falla */
    while (n) { ssize_t w = send(fd, p, n, MSG_NOSIGNAL); if (w <= 0) return 0; p += w; n -= (size_t)w; }
    return 1;
}
static ssize_t lee(int fd, void *p, size_t n) {
    if (!cifrado) return read(fd, p, n);
    int r; do r = mbedtls_ssl_read(&tls, p, n); while (r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE);
    return r;
}
static int da(int fd, const void *v, size_t n) { /* al cliente: todo o falla */
    const unsigned char *p = v; if (!cifrado) return todo(fd, v, n);
    while (n) { int r = mbedtls_ssl_write(&tls, p, n); if (r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE) continue; if (r <= 0) return 0; p += r; n -= (size_t)r; }
    return 1;
}
static int saluda(int *fd) { /* todo se inicia aquí, ya en el proceso de esta conexión: dos procesos no deben compartir el azar */
    static mbedtls_ssl_config cfg; static mbedtls_x509_crt crt; static mbedtls_pk_context pk; int r;
    mbedtls_ssl_init(&tls); mbedtls_ssl_config_init(&cfg); mbedtls_x509_crt_init(&crt); mbedtls_pk_init(&pk);
    if (psa_crypto_init() || mbedtls_pk_parse_key(&pk, par, clave_n, NULL, 0) || mbedtls_x509_crt_parse_der(&crt, par + clave_n, cert_n) || mbedtls_ssl_config_defaults(&cfg, MBEDTLS_SSL_IS_SERVER, MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT) || mbedtls_ssl_conf_own_cert(&cfg, &crt, &pk) || mbedtls_ssl_setup(&tls, &cfg)) return 0;
    mbedtls_ssl_set_bio(&tls, fd, tx, rx, NULL); do r = mbedtls_ssl_handshake(&tls); while (r == MBEDTLS_ERR_SSL_WANT_READ || r == MBEDTLS_ERR_SSL_WANT_WRITE);
    return cifrado = !r;
}
static int prepara_tls(void) { /* root, antes de ceder privilegios: lee la clave o la hace la primera vez */
    int fd = open(CLAVE_TLS, O_RDONLY | O_CLOEXEC | O_NOFOLLOW); ssize_t n = fd >= 0 ? read(fd, par, sizeof par) : 0; if (fd >= 0) close(fd);
    if (n > 200 && (size_t)(par[0] << 8 | par[1]) + 100 < (size_t)n) { clave_n = (size_t)(par[0] << 8 | par[1]); cert_n = (size_t)n - 2 - clave_n; memmove(par, par + 2, (size_t)n - 2); return 1; }
    psa_key_attributes_t a = PSA_KEY_ATTRIBUTES_INIT; mbedtls_svc_key_id_t id = MBEDTLS_SVC_KEY_ID_INIT; mbedtls_pk_context pk; mbedtls_x509write_cert w; unsigned char k[256], c[1024], serie[12]; int kn = 0, cn = 0, bien = 0;
    mbedtls_pk_init(&pk); mbedtls_x509write_crt_init(&w);
    psa_set_key_type(&a, PSA_KEY_TYPE_ECC_KEY_PAIR(PSA_ECC_FAMILY_SECP_R1)); psa_set_key_bits(&a, 256); psa_set_key_usage_flags(&a, PSA_KEY_USAGE_SIGN_HASH | PSA_KEY_USAGE_EXPORT); psa_set_key_algorithm(&a, PSA_ALG_ECDSA(PSA_ALG_ANY_HASH));
    if (!psa_crypto_init() && !psa_generate_random(serie, sizeof serie) && !psa_generate_key(&a, &id) && !mbedtls_pk_copy_from_psa(id, &pk) && (kn = mbedtls_pk_write_key_der(&pk, k, sizeof k)) > 0) {
        serie[0] = (serie[0] & 0x7f) | 1; mbedtls_x509write_crt_set_version(&w, MBEDTLS_X509_CRT_VERSION_3); mbedtls_x509write_crt_set_md_alg(&w, MBEDTLS_MD_SHA256); mbedtls_x509write_crt_set_subject_key(&w, &pk); mbedtls_x509write_crt_set_issuer_key(&w, &pk);
        if (!mbedtls_x509write_crt_set_subject_name(&w, "CN=Rory Home OS,O=Echo de casa") && !mbedtls_x509write_crt_set_issuer_name(&w, "CN=Rory Home OS,O=Echo de casa") && !mbedtls_x509write_crt_set_serial_raw(&w, serie, sizeof serie) &&
            !mbedtls_x509write_crt_set_validity(&w, "20260101000000", "20451231235959") && !mbedtls_x509write_crt_set_basic_constraints(&w, 0, -1) && !mbedtls_x509write_crt_set_key_usage(&w, MBEDTLS_X509_KU_DIGITAL_SIGNATURE)) cn = mbedtls_x509write_crt_der(&w, c, sizeof c);
    }
    if (kn > 0 && cn > 0) { /* las dos escrituras DER dejan el resultado al final */
        unsigned char m[2] = { (unsigned char)(kn >> 8), (unsigned char)kn }; memcpy(par, k + sizeof k - kn, (size_t)kn); memcpy(par + kn, c + sizeof c - cn, (size_t)cn); clave_n = (size_t)kn; cert_n = (size_t)cn; bien = 1;
        fd = open(CLAVE_TLS ".tmp", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600); int g = fd >= 0 && write(fd, m, 2) == 2 && write(fd, par, (size_t)(kn + cn)) == kn + cn && !fsync(fd); if (fd >= 0) close(fd);
        if (!g || rename(CLAVE_TLS ".tmp", CLAVE_TLS)) { unlink(CLAVE_TLS ".tmp"); fprintf(stderr, "rory-web: no se pudo guardar el certificado; cambiará al reiniciar\n"); }
    }
    explicit_bzero(k, sizeof k); mbedtls_x509write_crt_free(&w); mbedtls_pk_free(&pk); psa_destroy_key(id); mbedtls_psa_crypto_free(); return bien;
}

/* ---------- respuestas ---------- */
#define SEGURO "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\nX-Frame-Options: DENY\r\nConnection: close\r\n"
#define CSP_PANEL "Content-Security-Policy: default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; connect-src 'self' https://geocoding-api.open-meteo.com; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n"
static void responde(int fd, const char *est, const char *tipo, const char *t) {
    char h[600]; int n = snprintf(h, sizeof h, "HTTP/1.0 %s\r\nContent-Type: %s; charset=utf-8\r\nContent-Length: %zu\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n"
        "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n\r\n", est, tipo, strlen(t));
    if (da(fd, h, (size_t)n)) da(fd, t, strlen(t));
}
static void falla(int fd, const char *est, const char *m) { char b[600]; snprintf(b, sizeof b, "{\"error\":\"%s\"}", m); responde(fd, est, "application/json", b); }

static int archivo(int fd, const char *req) { /* 1 si era uno de los del panel */
    static const struct { const char *ruta, *n, *tipo; } L[] = { { "/", "index.html", "text/html; charset=utf-8" }, { "/login", "index.html", "text/html; charset=utf-8" }, { "/app.js", "app.js", "text/javascript; charset=utf-8" }, { "/style.css", "style.css", "text/css; charset=utf-8" },
        { "/logo.png", "logo.png", "image/png" }, { "/favicon.ico", "favicon.ico", "image/x-icon" }, { "/icons/house.svg", "house.svg", "image/svg+xml" }, { "/icons/brain-circuit.svg", "brain-circuit.svg", "image/svg+xml" }, { "/icons/audio-lines.svg", "audio-lines.svg", "image/svg+xml" },
        { "/icons/fingerprint.svg", "fingerprint.svg", "image/svg+xml" }, { "/icons/monitor.svg", "monitor.svg", "image/svg+xml" }, { "/icons/shield-check.svg", "shield-check.svg", "image/svg+xml" }, { "/icons/cloud-download.svg", "cloud-download.svg", "image/svg+xml" }, { "/icons/map-pin.svg", "map-pin.svg", "image/svg+xml" }, { "/icons/settings.svg", "settings.svg", "image/svg+xml" } };
    if (strncmp(req, "GET ", 4)) return 0;
    size_t k = strcspn(req + 4, " \r\n");
    for (size_t i = 0; i < sizeof L / sizeof *L; i++) if (strlen(L[i].ruta) == k && !strncmp(req + 4, L[i].ruta, k)) {
        static char b[16384]; char h[700]; snprintf(h, sizeof h, "%s%s", ARCHIVOS, L[i].n); int f = open(h, O_RDONLY | O_CLOEXEC); off_t tam = f >= 0 ? lseek(f, 0, SEEK_END) : -1; if (tam < 0 || lseek(f, 0, SEEK_SET)) { if (f >= 0) close(f); return 0; }
        int n = snprintf(h, sizeof h, "HTTP/1.0 200 OK\r\nContent-Type: %s\r\nContent-Length: %lld\r\n" SEGURO CSP_PANEL "\r\n", L[i].tipo, (long long)tam); ssize_t r; int sigue = da(fd, h, (size_t)n);
        while (sigue && (r = read(f, b, sizeof b)) > 0) sigue = da(fd, b, (size_t)r);
        close(f); return 1;
    }
    return 0;
}

/* pide al proceso con privilegios un rory-actualiza al otro lado de un socket */
static int abre_actualiza(int jefe) {
    int s[2]; if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, s)) return -1;
    char c[CMSG_SPACE(sizeof(int))] = {0}, uno = 'a'; struct iovec v = { &uno, 1 }; struct msghdr m = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = c, .msg_controllen = sizeof c };
    struct cmsghdr *x = CMSG_FIRSTHDR(&m); x->cmsg_level = SOL_SOCKET; x->cmsg_type = SCM_RIGHTS; x->cmsg_len = CMSG_LEN(sizeof(int)); memcpy(CMSG_DATA(x), &s[1], sizeof(int));
    int mal = sendmsg(jefe, &m, MSG_NOSIGNAL) != 1; close(s[1]); if (mal) { close(s[0]); return -1; }
    return s[0];
}
static void actualiza(int fd, int jefe, const char *resto, size_t n, long largo) {
    static char b[65536]; int a = abre_actualiza(jefe), sigue = 1; if (a < 0) { falla(fd, "503 Service Unavailable", "El Echo no pudo empezar la actualización."); return; }
    if ((long)n > largo) n = (size_t)largo;
    sigue = todo(a, resto, n); long falta = largo - (long)n;
    while (falta > 0) { /* aunque se rechace antes, se recibe entero: si no, el navegador no llega a leer el motivo */
        ssize_t r = lee(fd, b, falta < (long)sizeof b ? (size_t)falta : sizeof b); if (r <= 0) break;
        falta -= r; if (sigue) sigue = todo(a, b, (size_t)r);
    }
    shutdown(a, SHUT_WR);
    char t[400]; size_t k = 0; ssize_t r; while (k < sizeof t - 1 && (r = read(a, t + k, sizeof t - 1 - k)) > 0) k += (size_t)r;
    t[k] = 0; t[strcspn(t, "\n")] = 0; close(a);
    for (char *p = t; *p; p++) if (*p == '"' || *p == '\\' || (unsigned char)*p < 32) *p = ' ';
    if (!strncmp(t, "ok ", 3)) { char o[80]; snprintf(o, sizeof o, "{\"version\":\"%.20s\"}", t + 3); responde(fd, "200 OK", "application/json", o); }
    else if (!strncmp(t, "error ", 6)) falla(fd, "422 Unprocessable Content", t + 6);
    else falla(fd, "409 Conflict", "Ya hay otra actualización en marcha o se interrumpió.");
}
static const char *cabecera(const char *req, const char *n) { /* valor de una cabecera, o NULL */
    size_t k = strlen(n);
    for (const char *p = strstr(req, "\r\n"); p && p[2] != '\r'; p = strstr(p + 2, "\r\n")) if (!strncasecmp(p + 2, n, k) && p[2 + k] == ':') { p += 3 + k; return p + strspn(p, " \t"); }
    return NULL;
}
static int campo(const char *req, const char *n, char *o, size_t max) { /* copia una cabecera corta; 0 si falta o no cabe */
    const char *v = cabecera(req, n); size_t k = v ? strcspn(v, "\r\n") : 0; if (!v || k >= max) { *o = 0; return 0; } memcpy(o, v, k); o[k] = 0; return 1;
}
static void api(int fd, const char *req, const char *resto, size_t n, const char *ip) { /* de paso hacia rory-panel */
    static char m[MAXAPI + 1200], r[32768]; char tipo[80], len[16], csrf[80], gal[2048], id[65] = ""; int post = !strncmp(req, "POST ", 5); long largo = 0;
    if (post) {
        char *e; if (!campo(req, "Content-Type", tipo, sizeof tipo) || strncasecmp(tipo, "application/json", 16)) { sobra = 1; falla(fd, "415 Unsupported Media Type", "Petición no admitida."); return; }
        if (!campo(req, "Content-Length", len, sizeof len) || (largo = strtol(len, &e, 10), *e || e == len) || largo < 2 || largo > MAXAPI) { sobra = 1; falla(fd, "413 Content Too Large", "Datos demasiado grandes."); return; }
    }
    campo(req, "X-CSRF-Token", csrf, sizeof csrf); campo(req, "Cookie", gal, sizeof gal);
    for (char *p = gal; (p = strstr(p, "rory_session=")); p += 13) if (p == gal || p[-1] == ' ' || p[-1] == ';') { size_t k = strspn(p + 13, "0123456789abcdef"); if (k == 64) { memcpy(id, p + 13, 64); id[64] = 0; } break; }
    size_t rk = strcspn(req, " "); rk += 1 + strcspn(req + rk + 1, " \r\n"); if (rk > 60 || csrf[strspn(csrf, "0123456789abcdef")]) { falla(fd, "404 Not Found", "No existe."); return; }
    size_t c = (size_t)snprintf(m, sizeof m, "%.*s\n%s\n%s\n%s\n", (int)rk, req, ip, id, csrf), va = n < (size_t)largo ? n : (size_t)largo; memcpy(m + c, resto, va);
    while (va < (size_t)largo) { ssize_t k = lee(fd, m + c + va, (size_t)largo - va); if (k <= 0) return; va += (size_t)k; }
    struct sockaddr_un a = { .sun_family = AF_UNIX }; static const char nom[] = "\0rory-panel"; memcpy(a.sun_path, nom, sizeof nom - 1); struct ucred u; socklen_t l = sizeof u; size_t k = 0; ssize_t x;
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (s >= 0 && !connect(s, (void *)&a, (socklen_t)(offsetof(struct sockaddr_un, sun_path) + sizeof nom - 1)) && !getsockopt(s, SOL_SOCKET, SO_PEERCRED, &u, &l) && u.uid == UID_PANEL && todo(s, m, c + va)) { shutdown(s, SHUT_WR); while (k < sizeof r - 1 && (x = read(s, r + k, sizeof r - 1 - k)) > 0) k += (size_t)x; }
    explicit_bzero(m, sizeof m); if (s >= 0) close(s);
    r[k] = 0; char *g = strchr(r, '\n'), *j = g ? strchr(g + 1, '\n') : NULL; int est = atoi(r);
    if (!j || est < 200 || est > 599) { falla(fd, "503 Service Unavailable", "El panel del Echo se está iniciando. Repite en unos segundos."); return; }
    *g++ = 0; *j++ = 0; char h[1000], cook[200] = ""; if (*g == '=') snprintf(cook, sizeof cook, "Set-Cookie: rory_session=; Max-Age=0; HttpOnly; Secure; SameSite=Strict; Path=/\r\n"); else if (strlen(g) == 64) snprintf(cook, sizeof cook, "Set-Cookie: rory_session=%s; Max-Age=3600; HttpOnly; Secure; SameSite=Strict; Path=/\r\n", g);
    int hn = snprintf(h, sizeof h, "HTTP/1.0 %d %s\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: %zu\r\n%s" SEGURO CSP_PANEL "\r\n", est, est == 200 ? "OK" : "Error", strlen(j), cook); if (da(fd, h, (size_t)hn)) da(fd, j, strlen(j));
}
static void al_cifrado(int fd) {
    struct sockaddr_in a; socklen_t l = sizeof a; char ip[16] = "", h[400]; if (getsockname(fd, (void *)&a, &l) || !inet_ntop(AF_INET, &a.sin_addr, ip, sizeof ip)) return;
    int n = snprintf(h, sizeof h, "HTTP/1.0 302 Found\r\nLocation: https://%s/\r\nContent-Length: 0\r\n" SEGURO "\r\n", ip); da(fd, h, (size_t)n);
}
static void atiende(int fd, int jefe, const char *ip) {
    static char req[8192]; size_t n = 0; char *fin; struct sysinfo s;
    while (!(fin = memmem(req, n, "\r\n\r\n", 4))) { /* límite total incluso si llegan bytes de uno en uno */
        if (n >= sizeof req - 1) return;
        ssize_t r = lee(fd, req + n, sizeof req - 1 - n); if (r <= 0) return;
        n += (size_t)r; req[n] = 0;
    }
    fin += 4;
    #define ES(m) (!strncmp(req, m " HTTP/1.", sizeof m " HTTP/1." - 1))
    if (cifrado && archivo(fd, req)) return;
    if (ES("GET /") && hay_tls && !cifrado) al_cifrado(fd);
    else if (ES("GET /") || ES("GET /basica")) responde(fd, "200 OK", "text/html", PAGINA);
    else if (ES("GET /panel.js")) responde(fd, "200 OK", "text/javascript", GUION);
    else if (ES("GET /api/estado") && !sysinfo(&s)) {
        struct statvfs v; unsigned long long libre = statvfs(DISCO, &v) ? 0 : (unsigned long long)v.f_bavail * v.f_frsize / 1048576;
        char b[480], y[200] = ""; int yf = open("/run/rory/youtube", O_RDONLY | O_CLOEXEC | O_NOFOLLOW); if (yf >= 0) { ssize_t yn = read(yf, y, sizeof y - 1); y[yn > 0 ? yn : 0] = 0; close(yf); } /* cómo fue el último video: solo números */
        snprintf(b, sizeof b, "{\"sistema\":\"Rory Home OS\",\"version\":\"%s\",\"segundos\":%ld,\"memoria\":%llu,\"memoria_total\":%llu,\"disco\":%llu%s%s}", RORY_VERSION, (long)s.uptime, (unsigned long long)s.freeram * s.mem_unit / 1048576, (unsigned long long)s.totalram * s.mem_unit / 1048576, libre, *y == '{' ? ",\"youtube\":" : "", *y == '{' ? y : "");
        responde(fd, "200 OK", "application/json", b);
    } else if (ES("POST /api/actualizar")) {
        /* la cabecera propia obliga a otra página a pedir un permiso que aquí nadie da */
        const char *x = cabecera(req, "X-Rory"), *l = cabecera(req, "Content-Length"); char *e = NULL; long largo = l ? strtol(l, &e, 10) : 0;
        int no = !x || strncmp(x, "actualizar\r\n", 12), mal = !l || e == l || *e != '\r' || largo < 512 || largo > MAXIMO;
        if (no) falla(fd, "403 Forbidden", "Petición no admitida.");
        else if (mal) falla(fd, "413 Content Too Large", "Ese archivo no es una actualización de Rory.");
        else { struct timeval q = { 20, 0 }; setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &q, sizeof q); alarm(900); actualiza(fd, jefe, fin, n - (size_t)(fin - req), largo); }
        sobra = no || mal;
    } else if (!strncmp(req, "GET /api/", 9) || !strncmp(req, "POST /api/", 10)) { if (cifrado) api(fd, req, fin, n - (size_t)(fin - req), ip); else sobra = 1, falla(fd, "403 Forbidden", "El panel solo funciona con https."); }
    else responde(fd, "404 Not Found", "text/plain", "No está.");
}

/* sin privilegios: un proceso corto por conexión, doce como mucho */
static void sirve(const int *sock, int jefe) {
    int vivos = 0;
    for (;;) {
        struct pollfd q[2] = { { sock[0], POLLIN, 0 }, { hay_tls ? sock[1] : -1, POLLIN, 0 } }; if (poll(q, 2, -1) < 0) { if (errno != EINTR) sleep(1); continue; }
        for (int k = 0; k < 2; k++) {
            if (!q[k].revents) continue;
            struct sockaddr_in a; socklen_t len = sizeof a; int fd = accept4(sock[k], (void *)&a, &len, SOCK_CLOEXEC);
            while (vivos > 0 && waitpid(-1, NULL, WNOHANG) > 0) vivos--;
            if (fd < 0) { sleep(1); continue; }
            if (local(a.sin_addr.s_addr)) {
                if (vivos >= HIJOS && waitpid(-1, NULL, 0) > 0) vivos--;
                pid_t p = fork();
                if (!p) {
                    char ip[16] = ""; prctl(PR_SET_PDEATHSIG, SIGKILL); close(sock[0]); if (sock[1] >= 0) close(sock[1]); alarm(k ? 15 : 5); inet_ntop(AF_INET, &a.sin_addr, ip, sizeof ip);
                    if (!k || saluda(&fd)) atiende(fd, jefe, ip);
                    if (cifrado) mbedtls_ssl_close_notify(&tls);
                    if (sobra) { static char b[16384]; shutdown(fd, SHUT_WR); alarm(30); while (read(fd, b, sizeof b) > 0) {} } /* cerrar con datos por leer borraría la respuesta */
                    _exit(0);
                }
                if (p > 0) vivos++;
            }
            close(fd);
        }
    }
}
static int escucha(int puerto) {
    int s = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0), uno = 1; struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons((uint16_t)puerto) };
    if (s >= 0 && !setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &uno, sizeof uno) && !bind(s, (void *)&a, sizeof a) && !listen(s, 16)) return s;
    perror("rory-web"); if (s >= 0) close(s); return -1;
}

int main(void) {
    int sock[2] = { escucha(PUERTO_HTTP), -1 }, s[2]; pid_t web = 0, obra = 0; signal(SIGPIPE, SIG_IGN); if (sock[0] < 0) return 1;
    if (!prepara_tls()) fprintf(stderr, "rory-web: sin cifrado; solo la página sencilla\n"); else if ((sock[1] = escucha(PUERTO_TLS)) >= 0) hay_tls = 1;
    for (;;) {
        if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, s)) { sleep(5); continue; }
        if (!(web = fork())) {
            close(s[0]); prctl(PR_SET_PDEATHSIG, SIGKILL);
#ifndef RORY_TEST
            if (setgroups(0, NULL) || setresgid(UID_WEB, UID_WEB, UID_WEB) || setresuid(UID_WEB, UID_WEB, UID_WEB) || !setuid(0)) _exit(1);
#endif
            prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0); prctl(PR_SET_PDEATHSIG, SIGKILL); /* cambiar de usuario lo borra */
            sirve(sock, s[1]); _exit(0);
        }
        close(s[1]);
        for (;;) {
            char c[CMSG_SPACE(sizeof(int))], b; struct iovec v = { &b, 1 }; struct msghdr m = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = c, .msg_controllen = sizeof c }; int fd = -1;
            ssize_t r = recvmsg(s[0], &m, MSG_CMSG_CLOEXEC); if (r < 0 && errno == EINTR) continue;
            if (r <= 0) break;
            struct cmsghdr *x = CMSG_FIRSTHDR(&m); if (x && x->cmsg_level == SOL_SOCKET && x->cmsg_type == SCM_RIGHTS && x->cmsg_len == CMSG_LEN(sizeof(int))) memcpy(&fd, CMSG_DATA(x), sizeof fd);
            if (fd < 0) continue;
            if (obra > 0 && waitpid(obra, NULL, WNOHANG)) obra = 0;
            if (!obra) { /* una actualización cada vez */
                obra = fork();
                if (!obra) { if (dup2(fd, 0) < 0 || dup2(fd, 1) < 0) _exit(126); char *env[] = { "PATH=/usr/sbin:/usr/bin:/sbin:/bin", NULL }; execle("/usr/sbin/rory-actualiza", "rory-actualiza", (char *)NULL, env); _exit(127); }
                if (obra < 0) obra = 0;
            }
            close(fd);
        }
        close(s[0]); if (web > 0) { kill(web, SIGKILL); waitpid(web, NULL, 0); }
        sleep(1);
    }
}
