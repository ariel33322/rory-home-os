/* rory-panel: cuenta, sesiones y ajustes del panel web. Sin red y sin privilegios (uid 205).
 *
 * rory-web atiende al navegador y le pasa cada petición /api por un socket local abstracto; aquí se decide si vale.
 * Lo que cambia algo del aparato se pide a rory-hw con una lista cerrada de órdenes: volumen, brillo, ajustes de voz, ubicación, zona horaria, clave y código.
 * Crear la cuenta (o recuperarla) exige un código que solo se ve en la pantalla del Echo.
 * La contraseña se guarda como PBKDF2-HMAC-SHA256 con sal propia. La clave de la IA pasa de largo: ni se guarda aquí ni se devuelve nunca. */
#define _GNU_SOURCE
#include "comun.h"
#include "zona.h"
#include "device/sha256.h"
#include "engine/json.h"
#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

enum { VUELTAS = 60000, NSES = 8, NIP = 32, FALLOS = 5, VENTANA = 300, HORA = 3600, VIDA_CODIGO = 180, NPER = 10, MAXPET = 20000 };
static const char *PER[NPER] = { "analitica", "curiosidad", "humor", "sarcasmo", "afecto", "picardia", "formalidad", "iniciativa", "expresividad", "paciencia" };
static const int PER0[NPER] = { 95, 90, 80, 65, 75, 70, 30, 80, 85, 85 };
static struct { int hay, vueltas; char usuario[33]; unsigned char sal[16], h[32]; } cuenta;
static struct { char id[65], csrf[49]; double hasta; } ses[NSES];
static struct { char ip[16]; double t[FALLOS]; int n; } fal[NIP];
static struct { char c[9]; double hasta, pedidos[3]; int fallos, n; } cod;
enum { NIA = 2 }; /* 0, Gemini Live; 1, OpenAI Realtime: las que conversan por voz */
static const char *const IA_NOM[NIA] = { "Gemini", "OpenAI" }, *const IA_ID[NIA] = { "gemini", "openai" };
static const char *const VOCES[NIA] = { "|Kore|Aoede|Leda|Zephyr|Callirrhoe|Autonoe|Despina|Erinome|Laomedeia|Achernar|Gacrux|Pulcherrima|Vindemiatrix|Sulafat|Puck|Charon|Fenrir|Orus|Enceladus|Iapetus|Umbriel|Algieba|Algenib|Rasalgethi|Alnilam|Schedar|Achird|Zubenelgenubi|Sadachbia|Sadaltager|",
    "|marin|coral|sage|shimmer|alloy|cedar|ash|ballad|echo|verse|" };
static struct { int umbral, espera, oido, eco, p[NPER], ia, tts, vel, tono; char m[NIA][65], v[NIA][25]; } aj = { .umbral = 86, .espera = 8, .oido = 10, .eco = -60, .vel = 100, .tono = 100, .v = { "Kore", "marin" } };
static struct { int volumen, brillo, micro, fase, voz, clave; char problema[140]; } hw;
static struct { int hay, ok; double temp; char lugar[64], desc[40], motivo[96], zona[ZONA_MAX]; int fija; } si; /* sitio: lo último que publicó rory-clima y la zona horaria en uso */
static char bt_json[2400] = "{\"listo\":false}";
#define ZONAS "/usr/share/zoneinfo"
static int hw_vivo = 1;

/* ---------- utilidades ---------- */
static void azar(void *p, size_t n) { if (getrandom(p, n, 0) != (ssize_t)n) abort(); }
static void azar_hex(char *o, size_t bytes) { unsigned char b[32]; azar(b, bytes); to_hex(b, bytes, o); }
static int igual(const void *a, const void *b, size_t n) { const volatile unsigned char *x = a, *y = b; unsigned d = 0; while (n--) d |= (unsigned)(*x++ ^ *y++); return !d; }
static void deriva(const char *clave, const unsigned char sal[16], int vueltas, unsigned char out[32]) { /* un solo bloque de PBKDF2 */
    unsigned char m[20], u[32]; memcpy(m, sal, 16); memcpy(m + 16, "\0\0\0\1", 4); size_t n = strlen(clave);
    hmac(clave, n, m, sizeof m, u); memcpy(out, u, 32);
    for (int i = 1; i < vueltas; i++) { hmac(clave, n, u, 32, u); for (int k = 0; k < 32; k++) out[k] ^= u[k]; }
    explicit_bzero(u, sizeof u);
}
static int de_hex(const char *s, unsigned char *o, size_t n) { if (strlen(s) != n * 2 || strspn(s, "0123456789abcdef") != n * 2) return 0; for (size_t i = 0; i < n; i++) { unsigned v; sscanf(s + 2 * i, "%2x", &v); o[i] = (unsigned char)v; } return 1; }
static int entero(const Json *j, const char *k, int min, int max, int *v) { /* 1 bien, 0 no viene, -1 no vale; los formularios mandan texto */
    const Json *x = json_get(j, k); double d; if (!x) return 0;
    if (x->t == 'n') d = x->n; else if (x->t == 's' && *x->s) { char *e; d = strtod(x->s, &e); if (*e) return -1; } else return -1;
    if (!(d >= min && d <= max) || d != (int)d) return -1;
    *v = (int)d; return 1;
}

/* ---------- rory-hw ---------- */
static void a_hw(const char *m) { if (send(HW, m, strlen(m), MSG_NOSIGNAL | MSG_DONTWAIT) < 0 && errno != EAGAIN) hw_vivo = 0; }
static int lee_hw(int *listo) { /* 0 si rory-hw ya no está */
    char b[6100]; ssize_t n;
    while ((n = recv(HW, b, sizeof b - 1, MSG_DONTWAIT)) > 0) { b[n] = 0;
        if (!strncmp(b, "{\"weather\":", 11)) { Json *j = json_parse(b), *w = json_get(j, "weather"); if (w) { si.hay = 1; si.ok = json_bool(w, "ok", 0); si.temp = json_num(w, "temp", 0); snprintf(si.lugar, sizeof si.lugar, "%s", json_str(w, "place", "")); snprintf(si.desc, sizeof si.desc, "%s", json_str(w, "desc", "")); snprintf(si.motivo, sizeof si.motivo, "%s", json_str(w, "motivo", "")); } json_free(j); continue; }
        if (!strncmp(b, "bt_estado {", 11) && (size_t)n - 10 < sizeof bt_json) { memcpy(bt_json, b + 10, (size_t)n - 9); continue; }
        if (strncmp(b, "ajustes {", 9)) continue;
        Json *j = json_parse(b + 8); if (!j) continue;
        hw.volumen = (int)json_num(j, "volumen", 0); hw.brillo = (int)json_num(j, "brillo", 5); hw.micro = (int)json_num(j, "silencio", -1); hw.fase = (int)json_num(j, "fase", 0); hw.voz = (int)json_num(j, "voz", 0); hw.clave = (int)json_num(j, "clave", 0); snprintf(hw.problema, sizeof hw.problema, "%s", json_str(j, "problema", "")); snprintf(si.zona, sizeof si.zona, "%s", json_str(j, "zona", "")); si.fija = (int)json_num(j, "fija", 0); json_free(j); if (listo) *listo = 1; }
    if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) hw_vivo = 0;
    return hw_vivo;
}
static int estado_hw(void) { /* 1 si contestó */
    int listo = 0; double fin = s_boot() + 3; lee_hw(NULL); a_hw("estado");
    while (hw_vivo && !listo && s_boot() < fin) { struct pollfd p = { HW, POLLIN, 0 }; if (poll(&p, 1, 100) > 0) lee_hw(&listo); }
    return listo;
}
static void manda_voz(int guarda) {
    Buf b = { 0 }; buf_f(&b, "ajustes {\"umbral\":%d,\"espera\":%d,\"oido\":%d,\"eco\":%d,\"p\":[", aj.umbral, aj.espera, aj.oido, aj.eco);
    for (int i = 0; i < NPER; i++) buf_f(&b, "%s%d", i ? "," : "", aj.p[i]);
    buf_f(&b, "],\"ia\":%d,\"tts\":%d,\"vel\":%d,\"tono\":%d,\"m\":[", aj.ia, aj.tts, aj.vel, aj.tono);
    for (int i = 0; i < NIA; i++) { buf_f(&b, i ? "," : ""); buf_q(&b, aj.m[i]); } buf_f(&b, "],\"v\":["); for (int i = 0; i < NIA; i++) { buf_f(&b, i ? "," : ""); buf_q(&b, aj.v[i]); }
    buf_f(&b, "]}"); if (guarda && guardar("ajustes.json", b.p + 8, b.n - 8)) fprintf(stderr, "panel: no se pudieron guardar los ajustes\n");
    a_hw(b.p); free(b.p);
}
static int modelo_vale(const char *s) { return strlen(s) <= 64 && strspn(s, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/:") == strlen(s) && !strstr(s, ".."); }
static int voz_vale(int ia, const char *s) { char q[30]; return *s && !strchr(s, '|') && snprintf(q, sizeof q, "|%s|", s) < 27 && strstr(VOCES[ia], q); }
static void ajustes_leer(void) {
    memcpy(aj.p, PER0, sizeof aj.p); char *s = cargar("ajustes.json", 4096); if (!s) return; Json *j = json_parse(s); free(s); if (!j) return;
    entero(j, "umbral", 50, 99, &aj.umbral); entero(j, "espera", 5, 60, &aj.espera); entero(j, "oido", 5, 30, &aj.oido); entero(j, "eco", -80, 0, &aj.eco);
    const Json *a = json_get(j, "p"), *k = a && a->t == 'a' ? a->kid : NULL; for (int i = 0; i < NPER && k; i++, k = k->next) if (k->t == 'n' && k->n >= 0 && k->n <= 100) aj.p[i] = (int)k->n;
    entero(j, "ia", 0, NIA - 1, &aj.ia); entero(j, "tts", 0, 1, &aj.tts); entero(j, "vel", 70, 150, &aj.vel); entero(j, "tono", 70, 130, &aj.tono);
    a = json_get(j, "m"); k = a && a->t == 'a' ? a->kid : NULL; for (int i = 0; i < NIA && k; i++, k = k->next) if (k->t == 's' && modelo_vale(k->s)) snprintf(aj.m[i], sizeof aj.m[i], "%s", k->s);
    a = json_get(j, "v"); k = a && a->t == 'a' ? a->kid : NULL; for (int i = 0; i < NIA && k; i++, k = k->next) if (k->t == 's' && voz_vale(i, k->s)) snprintf(aj.v[i], sizeof aj.v[i], "%s", k->s);
    json_free(j); manda_voz(0);
}

/* ---------- cuenta ---------- */
static void cuenta_leer(void) {
    char *s = cargar("cuenta.json", 1024); if (!s) return; Json *j = json_parse(s); explicit_bzero(s, strlen(s)); free(s);
    const char *u = json_str(j, "usuario", ""); int v = (int)json_num(j, "vueltas", 0);
    if (*u && strlen(u) < sizeof cuenta.usuario && v >= 1000 && v <= 5000000 && de_hex(json_str(j, "sal", ""), cuenta.sal, 16) && de_hex(json_str(j, "h", ""), cuenta.h, 32)) { strcpy(cuenta.usuario, u); cuenta.vueltas = v; cuenta.hay = 1; }
    else fprintf(stderr, "panel: cuenta ilegible; hay que crearla otra vez con el código de la pantalla\n");
    json_free(j);
}
static int cuenta_pon(const char *u, const char *clave) {
    unsigned char sal[16], h[32]; char us[33], xs[33], xh[65]; snprintf(us, sizeof us, "%s", u); azar(sal, 16); deriva(clave, sal, VUELTAS, h); to_hex(sal, 16, xs); to_hex(h, 32, xh);
    Buf b = { 0 }; buf_f(&b, "{\"usuario\":"); buf_q(&b, us); buf_f(&b, ",\"vueltas\":%d,\"sal\":\"%s\",\"h\":\"%s\"}\n", VUELTAS, xs, xh); int e = guardar("cuenta.json", b.p, b.n); free(b.p); if (e) return -1;
    char v[340]; snprintf(v, sizeof v, "%s/cuenta.json.antes", casa); unlink(v); /* la contraseña anterior no se conserva */
    strcpy(cuenta.usuario, us); memcpy(cuenta.sal, sal, 16); memcpy(cuenta.h, h, 32); cuenta.vueltas = VUELTAS; cuenta.hay = 1; return 0;
}
static int cuenta_vale(const char *u, const char *clave) { /* tarda lo mismo si el usuario no existe */
    unsigned char h[32]; char a[33] = "", b[33] = ""; deriva(clave, cuenta.sal, cuenta.hay ? cuenta.vueltas : VUELTAS, h); snprintf(a, sizeof a, "%s", u); memcpy(b, cuenta.usuario, sizeof b);
    int si = igual(h, cuenta.h, 32) & igual(a, b, sizeof a) & (strlen(u) < sizeof a) & cuenta.hay; explicit_bzero(h, sizeof h); return si;
}
static const char *clave_mal(const Json *j) {
    const char *c = json_str(j, "password", ""); size_t n = strlen(c);
    return n < 12 || n > 128 ? "La contraseña debe tener entre 12 y 128 caracteres." : strcmp(c, json_str(j, "confirm", "")) ? "Las dos contraseñas no coinciden." : NULL;
}

/* ---------- intentos, sesiones y código ---------- */
static int de_ip(const char *ip) { /* su ficha; si no hay sitio, la más antigua */
    int viejo = 0; double t = 1e18;
    for (int i = 0; i < NIP; i++) { if (!strcmp(fal[i].ip, ip)) return i; double u = 0; for (int k = 0; k < FALLOS; k++) if (fal[i].t[k] > u) u = fal[i].t[k]; if (u < t) { t = u; viejo = i; } }
    memset(&fal[viejo], 0, sizeof *fal); snprintf(fal[viejo].ip, sizeof fal->ip, "%s", ip); return viejo;
}
static int bloqueada(int f) { double a = s_boot(), min = 1e18; int k = 0; for (int i = 0; i < FALLOS; i++) if (fal[f].t[i] > 0 && a - fal[f].t[i] < VENTANA) { k++; if (fal[f].t[i] < min) min = fal[f].t[i]; } return k >= FALLOS ? (int)(VENTANA - (a - min)) + 1 : 0; }
static void fallo(int f) { fal[f].t[fal[f].n++ % FALLOS] = s_boot(); }
static int sesion(const char *id) { int r = -1; if (strlen(id) != 64) return -1; for (int i = 0; i < NSES; i++) if (*ses[i].id && s_boot() < ses[i].hasta && igual(ses[i].id, id, 64)) r = i; return r; }
static int abre_sesion(void) {
    int m = 0; for (int i = 0; i < NSES; i++) { if (!*ses[i].id || s_boot() >= ses[i].hasta) { m = i; break; } if (ses[i].hasta < ses[m].hasta) m = i; }
    azar_hex(ses[m].id, 32); azar_hex(ses[m].csrf, 24); ses[m].hasta = s_boot() + HORA; return m;
}
static void codigo_fin(void) { if (*cod.c) a_hw("codigo"); explicit_bzero(cod.c, sizeof cod.c); cod.hasta = 0; cod.fallos = 0; }
static const char *codigo_pide(void) { /* NULL si ya está en la pantalla */
    char m[24]; double a = s_boot();
    if (!*cod.c) {
        double *v = &cod.pedidos[cod.n % 3]; if (*v > 0 && a - *v < 600) return "Se pidieron varios códigos seguidos. Espera unos minutos.";
        *v = a; cod.n++; unsigned r; do azar(&r, sizeof r); while (r >= 4200000000u); snprintf(cod.c, sizeof cod.c, "%08u", r % 100000000u); cod.hasta = a + VIDA_CODIGO; cod.fallos = 0;
    }
    snprintf(m, sizeof m, "codigo %s", cod.c); a_hw(m); explicit_bzero(m, sizeof m); return hw_vivo ? NULL : "La pantalla del Echo no responde.";
}
static int codigo_vale(const char *s) { /* se admite con espacios o guiones */
    char c[9] = ""; size_t n = 0; for (; *s; s++) { if (*s == ' ' || *s == '-') continue; if (n == 8) return 0; c[n++] = *s; }
    if (!*cod.c) return 0;
    if (n == 8 && igual(c, cod.c, 8)) return 1;
    if (++cod.fallos >= FALLOS) codigo_fin();
    return 0;
}

/* ---------- peticiones ---------- */
static int est; static char galleta[66]; static Buf res;
static void di(int e, const char *json) { est = e; res.n = 0; buf_f(&res, "%s", json); }
static void mal(int e, const char *m) { est = e; res.n = 0; buf_f(&res, "{\"error\":"); buf_q(&res, m); buf_f(&res, "}"); }
static void demasiados(int seg) { est = 429; res.n = 0; buf_f(&res, "{\"error\":\"too_many_attempts\",\"retry_after\":%d}", seg); }
static void entra(void) { int s = abre_sesion(); snprintf(galleta, sizeof galleta, "%s", ses[s].id); est = 200; res.n = 0; buf_f(&res, "{\"ok\":true,\"csrf\":\"%s\",\"redirect\":\"/\"}", ses[s].csrf); }
static void config_da(void) {
    if (!estado_hw()) { mal(503, "El Echo no contestó. Repite en unos segundos."); return; }
    est = 200; res.n = 0; buf_f(&res, "{\"volumen\":%d,\"brightness\":%d,\"umbral_armidel\":%d,\"espera\":%d,\"oido\":%d,\"eco_db\":", hw.volumen, hw.brillo, aj.umbral, aj.espera, aj.oido);
    if (aj.eco) buf_f(&res, "\"%d\"", aj.eco); else buf_f(&res, "\"Apagado\"");
    buf_f(&res, ",\"clave\":%s,\"voz\":%s,\"silencio\":%s,\"fase\":%d,\"usuario\":", hw.clave >> aj.ia & 1 ? "true" : "false", hw.voz ? "true" : "false", hw.micro == 1 ? "true" : "false", hw.fase); buf_q(&res, cuenta.usuario);
    buf_f(&res, ",\"provider\":\"%s\",\"tts\":\"%s\",\"velocidad\":%d,\"tono\":%d,\"problema\":", IA_ID[aj.ia], aj.tts ? "local" : "online", aj.vel, aj.tono); buf_q(&res, hw.problema); buf_f(&res, ",\"ias\":{");
    for (int i = 0; i < NIA; i++) { buf_f(&res, "%s\"%s\":{\"clave\":%s,\"model\":", i ? "," : "", IA_ID[i], hw.clave >> i & 1 ? "true" : "false"); buf_q(&res, aj.m[i]); buf_f(&res, ",\"voice\":"); buf_q(&res, aj.v[i]); buf_f(&res, "}"); }
    buf_f(&res, "},\"personality_values\":{"); for (int i = 0; i < NPER; i++) buf_f(&res, "%s\"%s\":%d", i ? "," : "", PER[i], aj.p[i]);
    buf_f(&res, "},\"zona\":"); buf_q(&res, si.zona); buf_f(&res, ",\"zona_auto\":%s,\"clima\":{\"ok\":%s,\"temp\":%.1f,\"lugar\":", si.fija ? "false" : "true", si.ok ? "true" : "false", si.temp); buf_q(&res, si.lugar); buf_f(&res, ",\"desc\":"); buf_q(&res, si.desc); buf_f(&res, ",\"motivo\":"); buf_q(&res, si.motivo);
    buf_f(&res, "},\"bt\":%s}", bt_json);
}
static int mac_valida(const char *s) {
    if (strlen(s) != 17) return 0;
    for (int i = 0; i < 17; i++) if (i % 3 == 2 ? s[i] != ':' : !isxdigit((unsigned char)s[i])) return 0;
    return 1;
}
static int lugar_vale(const Json *l, Buf *b) { /* {"n":nombre,"lat":,"lon":}, y en b la orden para rory-clima */
    const Json *a = json_get(l, "lat"), *o = json_get(l, "lon"), *n = json_get(l, "n"); if (l->t != 'o' || !a || !o || !n || a->t != 'n' || o->t != 'n' || n->t != 's' || !(fabs(a->n) <= 90) || !(fabs(o->n) <= 180) || !*n->s || strlen(n->s) > 63) return 0;
    for (const char *p = n->s; *p; p++) if ((unsigned char)*p < 32 || *p == 127) return 0;
    buf_f(b, "lugar {\"op\":\"lugar\",\"n\":"); buf_q(b, n->s); buf_f(b, ",\"lat\":%.2f,\"lon\":%.2f}", a->n, o->n); return b->n < 380;
}
static void config_pon(const Json *j) { /* se comprueba todo antes de cambiar nada */
    static const char *SI[] = { "volumen", "brightness", "umbral_armidel", "espera", "oido", "eco_db", "api_key", "personality_values", "provider", "model", "voice", "tts", "velocidad", "tono", "lugar", "zona", "bt" };
    typeof(aj) n = aj; int vol = -1, bri = -1, bien = j->t == 'o', voz = 0, r; const char *clave = json_str(j, "api_key", "");
    for (const Json *k = j->kid; k && bien; k = k->next) { int e = 0; for (size_t i = 0; i < sizeof SI / sizeof *SI; i++) e |= !strcmp(k->k, SI[i]); bien = e; }
    #define UNO(k, a, b, v, es_voz) if (bien) { r = entero(j, k, a, b, v); if (r < 0) bien = 0; else if (r && es_voz) voz = 1; }
    UNO("volumen", 0, 100, &vol, 0) UNO("brightness", 5, 100, &bri, 0) UNO("umbral_armidel", 50, 99, &n.umbral, 1) UNO("espera", 5, 60, &n.espera, 1) UNO("oido", 5, 30, &n.oido, 1)
    if (bien && !strcmp(json_str(j, "eco_db", ""), "Apagado")) { n.eco = 0; voz = 1; } else UNO("eco_db", -80, -30, &n.eco, 1)
    UNO("velocidad", 70, 150, &n.vel, 1) UNO("tono", 70, 130, &n.tono, 1)
    const Json *x = json_get(j, "provider"); /* el modelo, la voz y la clave son de la IA elegida en la misma petición, o de la actual */
    if (x) { int i = 0; while (i < NIA && (x->t != 's' || strcmp(x->s, IA_ID[i]))) i++; if (i == NIA) bien = 0; else { n.ia = i; voz = 1; } }
    if ((x = json_get(j, "tts"))) { int l = x->t == 's' && !strcmp(x->s, "local"); if (!l && (x->t != 's' || strcmp(x->s, "online"))) bien = 0; else { n.tts = l; voz = 1; } }
    if ((x = json_get(j, "model"))) { if (x->t != 's' || !modelo_vale(x->s)) bien = 0; else { snprintf(n.m[n.ia], sizeof n.m[0], "%s", x->s); voz = 1; } }
    if ((x = json_get(j, "voice"))) { if (x->t != 's' || !voz_vale(n.ia, x->s)) bien = 0; else { snprintf(n.v[n.ia], sizeof n.v[0], "%s", x->s); voz = 1; } }
    Buf lu = { 0 }; if ((x = json_get(j, "lugar")) && !lugar_vale(x, &lu)) bien = 0;
    const Json *zo = json_get(j, "zona"); if (zo && (zo->t != 's' || (strcmp(zo->s, "auto") && !zona_vale(ZONAS, zo->s)))) { free(lu.p); mal(400, "El Echo no conoce esa zona horaria. No se cambió nada."); return; }
    char bt_cmd[40] = ""; const Json *btj = json_get(j, "bt");
    if (btj) {
        if (btj->t != 's') bien = 0;
        else if (!strcmp(btj->s, "emparejar") || !strcmp(btj->s, "cerrar") || !strcmp(btj->s, "desconectar")) snprintf(bt_cmd, sizeof bt_cmd, "bt %s", btj->s);
        else if (!strncmp(btj->s, "olvidar:", 8) && mac_valida(btj->s + 8)) snprintf(bt_cmd, sizeof bt_cmd, "bt olvidar %s", btj->s + 8);
        else bien = 0;
    }
    const Json *p = json_get(j, "personality_values"); if (p && p->t != 'o') bien = 0;
    for (int i = 0; p && i < NPER; i++) { r = entero(p, PER[i], 0, 100, &n.p[i]); if (r < 0) bien = 0; else if (r) voz = 1; }
    size_t kn = strlen(clave); if (kn) { bien = bien && kn >= 20 && kn <= 230; for (size_t i = 0; i < kn; i++) if (clave[i] <= 32 || clave[i] > 126) bien = 0; }
    if (!bien) { free(lu.p); mal(400, kn ? "La clave o algún valor no es válido. No se cambió nada." : "Algún valor no es válido. No se cambió nada."); return; }
    if (!estado_hw() || ((kn || voz) && !hw.voz)) { free(lu.p); mal(503, "La voz del Echo no contestó. Repite en unos segundos."); return; }
    if (n.ia != aj.ia && !kn && !(hw.clave >> n.ia & 1)) { free(lu.p); char f[120]; snprintf(f, sizeof f, "Falta la clave API de %s. Escríbela para poder usarla.", IA_NOM[n.ia]); mal(400, f); return; }
    char m[300]; if (vol >= 0 && vol != hw.volumen) { snprintf(m, sizeof m, "volumen %d", vol); a_hw(m); } if (bri >= 0 && bri != hw.brillo) { snprintf(m, sizeof m, "brillo %d", bri); a_hw(m); }
    if (voz) { aj = n; manda_voz(1); }
    if (lu.p) { a_hw(lu.p); free(lu.p); }
    if (zo) { snprintf(m, sizeof m, "zona %s", zo->s); a_hw(m); }
    if (*bt_cmd) a_hw(bt_cmd);
    if (kn) { snprintf(m, sizeof m, "%s %s", n.ia ? "clave-openai" : "clave", clave); a_hw(m); explicit_bzero(m, sizeof m); }
    di(200, "{\"ok\":true}");
}
static void atiende(const char *que, const char *ip, const char *id, const char *csrf, const char *cuerpo) {
    int s = sesion(id), f = de_ip(ip), t = bloqueada(f); *galleta = 0;
    if (*cod.c && s_boot() >= cod.hasta) codigo_fin();
    if (!strcmp(que, "GET /api/status")) { est = 200; res.n = 0; buf_f(&res, "{\"initialized\":%s,\"csrf\":\"%s\"}", cuenta.hay ? "true" : "false", s >= 0 ? ses[s].csrf : ""); return; }
    if (!strcmp(que, "GET /api/config")) { if (s < 0) mal(401, "auth_required"); else config_da(); return; }
    if (strncmp(que, "POST ", 5)) { mal(404, "No existe."); return; }
    Json *j = json_parse(cuerpo); const char *r = que + 5, *e; if (!j || j->t != 'o') { json_free(j); mal(400, "Datos no válidos."); return; }
    if (!strcmp(r, "/api/codigo")) { if (t) demasiados(t); else if ((e = codigo_pide())) mal(429, e); else di(200, "{\"ok\":true}"); }
    else if (!strcmp(r, "/api/setup")) { /* primera cuenta o recuperación: siempre con el código de la pantalla */
        const char *u = json_str(j, "user", ""); size_t n = strlen(u); int malo = n < 1 || n > 32; for (size_t i = 0; i < n; i++) malo |= (unsigned char)u[i] < 33 || u[i] == 127;
        if (t) demasiados(t); else if (malo) mal(400, "El usuario debe tener hasta 32 caracteres, sin espacios."); else if ((e = clave_mal(j))) mal(400, e);
        else if (!codigo_vale(json_str(j, "presence", ""))) { fallo(f); mal(400, *cod.c ? "Ese código no es el de la pantalla del Echo." : "El código ya no vale. Pide otro."); }
        else if (cuenta_pon(u, json_str(j, "password", ""))) mal(500, "No se pudo guardar la cuenta en el Echo.");
        else { codigo_fin(); explicit_bzero(ses, sizeof ses); entra(); fprintf(stderr, "panel: cuenta creada con el código de la pantalla\n"); }
    } else if (!strcmp(r, "/api/login")) {
        const char *c = json_str(j, "password", "");
        if (t) demasiados(t); else if (strlen(c) > 128 || !cuenta_vale(json_str(j, "user", ""), c)) { fallo(f); mal(401, "Usuario o contraseña incorrectos."); } else entra();
    } else if (s < 0 || strlen(csrf) != 48 || !igual(csrf, ses[s].csrf, 48)) mal(401, "auth_required");
    else if (!strcmp(r, "/api/logout")) { explicit_bzero(&ses[s], sizeof *ses); strcpy(galleta, "="); di(200, "{\"ok\":true}"); }
    else if (!strcmp(r, "/api/password")) {
        const char *c = json_str(j, "current", "");
        if (t) demasiados(t); else if ((e = clave_mal(j))) mal(400, e); else if (strlen(c) > 128 || !cuenta_vale(cuenta.usuario, c)) { fallo(f); mal(400, "La contraseña actual no es correcta."); }
        else if (cuenta_pon(cuenta.usuario, json_str(j, "password", ""))) mal(500, "No se pudo guardar la contraseña."); else { typeof(*ses) yo = ses[s]; explicit_bzero(ses, sizeof ses); ses[0] = yo; di(200, "{\"ok\":true}"); } /* las demás sesiones se cierran */
    } else if (!strcmp(r, "/api/config")) config_pon(j);
    else mal(404, "No existe.");
    json_free(j);
}
static void conexion(int fd) { /* «MÉTODO RUTA\nIP\nSESIÓN\nCSRF\nCUERPO» → «ESTADO\nGALLETA\nJSON» */
    static char b[MAXPET + 1]; size_t n = 0; ssize_t r; struct timeval q = { 2, 0 }; double fin = s_boot() + 3; setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &q, sizeof q); setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &q, sizeof q);
    while (n < MAXPET && (r = read(fd, b + n, MAXPET - n)) > 0) { n += (size_t)r; if (s_boot() > fin) return; }
    b[n] = 0; char *c[5] = { b }; int k = 1; for (char *p = b; k < 5 && (p = strchr(p, '\n')); k++) { *p++ = 0; c[k] = p; }
    if (k < 5 || n == MAXPET || strlen(c[4]) != n - (size_t)(c[4] - b)) return;
    atiende(c[0], c[1], c[2], c[3], c[4]); explicit_bzero(b, n);
    char h[90]; int m = snprintf(h, sizeof h, "%d\n%s\n", est, *galleta ? galleta : "-"); if (write(fd, h, (size_t)m) != m || write(fd, res.p, res.n) < 0) {}
    explicit_bzero(h, sizeof h); explicit_bzero(galleta, sizeof galleta);
}

int main(void) {
    servicio(); const char *w = getenv("PANEL_WEB_UID"); uid_t web = w ? (uid_t)atoi(w) : 65534; /* solo rory-web */
    struct sockaddr_un a = { .sun_family = AF_UNIX }; static const char nom[] = "\0rory-panel"; memcpy(a.sun_path, nom, sizeof nom - 1);
    int s = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (s < 0 || bind(s, (void *)&a, (socklen_t)(offsetof(struct sockaddr_un, sun_path) + sizeof nom - 1)) || listen(s, 8)) { perror("rory-panel"); return 1; }
    cuenta_leer(); ajustes_leer(); fprintf(stderr, "panel: en marcha, %s\n", cuenta.hay ? "con cuenta" : "sin cuenta todavía");
    while (hw_vivo) {
        struct pollfd p[2] = { { HW, POLLIN, 0 }, { s, POLLIN, 0 } }; if (poll(p, 2, *cod.c ? 1000 : -1) < 0 && errno != EINTR) return 1;
        if (*cod.c && s_boot() >= cod.hasta) codigo_fin();
        if (p[0].revents && !lee_hw(NULL)) break;
        if (p[1].revents) {
            int fd = accept4(s, NULL, NULL, SOCK_CLOEXEC); struct ucred u; socklen_t l = sizeof u; if (fd < 0) continue;
            if (!getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &u, &l) && u.uid == web) conexion(fd);
            close(fd);
        }
    }
    explicit_bzero(ses, sizeof ses); explicit_bzero(&cuenta, sizeof cuenta); return 0;
}
