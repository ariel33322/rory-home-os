/* rory-voz: Rory Armidel por voz en el Echo. Escucha «Armidel» en el propio aparato y solo entonces conversa con la IA elegida
 * en el panel: Gemini Live u OpenAI Realtime. La voz puede ser la de esa IA (en línea) o la del propio Echo (local.c).
 *
 * Privacidad: el audio no sale del Echo hasta que el detector local oye «Armidel». Con el botón de silencio puesto (o si el
 * micrófono entrega solo ceros) no se detecta, no se conecta y una conversación en marcha se corta en el acto.
 * Una alarma o un temporizador mandan: rory-hw pide «calla», se suelta el altavoz y se cuelga.
 * La clave solo viaja en la cabecera de la conexión cifrada (TLS 1.3, certificado comprobado) y nunca se escribe en el registro.
 * Aparatos de la casa: solo conoce nombres y estados, y solo puede pedir encender, apagar, brillo, color y velocidad; los maneja rory-tuya.
 * Recuerdos: archivo local; el modelo solo puede añadir con la herramienta «recordar», con límite de tamaño y de número. */
#define _GNU_SOURCE
#include "audio.h"
#include "comun.h"
#include "engine/json.h"
#include "frontend/frontend.h"
#include "frontend/frontend_util.h"
#include "local.h"
#include "mww.h"
#include "ws.h"
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <mbedtls/base64.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define HOST "generativelanguage.googleapis.com"
#define HOST_OPENAI "api.openai.com"
enum { IA_GEMINI, IA_OPENAI, NIA };
#define RUTA "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
enum { ESCUCHA, CONECTA, CONVERSA };
enum { PREVIO = MIC_TASA * 6, COLA = 24000 * 120, ENVIO = 1600, MAXRECUERDOS = 200, MAXTEXTO = 240 };
static int estado = ESCUCHA, mudo = -1, mudo_dicho = -2, volumen = 40, hay_hw = 1;
static double t_estado, t_actividad, t_habla_fin, refractario, t_mudo, t_ceros;
static int charla;
static double ultima_voz, inicio_turno;
static char clima_local[512];
static int espera_clima;
static int entrada_cerrada, turno_fin;
static const char *(eq)(const char *k, const char *d) { const char *v = getenv(k); return v && *v ? v : d; }
static double ahora(void) { return s_boot(); }
static void di(const char *f, ...) __attribute__((format(printf, 1, 2)));
static void di(const char *f, ...) { va_list a; va_start(a, f); fprintf(stderr, "[%.1f] voz: ", ahora()); vfprintf(stderr, f, a); fputc('\n', stderr); va_end(a); }
static void a_hw(const char *m) { if (hay_hw && send(HW, m, strlen(m), MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) hay_hw = 0; }

/* ---------- detector ---------- */
/* Una sola palabra: «Armidel» (decisión del 23-12-2026). No hay otra de reserva: sin su modelo no se escucha nada. */
typedef struct { const char *nombre; Mww *m; int8_t entrada[3 * 40]; size_t en, paso; int ventana[16], nv, iv, tam, umbral; } Det;
static Det det = { .nombre = "Armidel" };
static struct FrontendState fe;
static int aj_oido, aj_espera, aj_eco = 1, aj_p[10]; /* del panel web; 0 (o eco 1) mientras no se cambien: vale lo de fábrica */
static void detector_reinicia(void) { FrontendReset(&fe); det.en = det.nv = det.iv = 0; }
static int detector(const int16_t *s, size_t n) { /* 1 si oyó «Armidel» */
    int oido = 0; Det *x = &det;
    while (n) { size_t leidas = 0; struct FrontendOutput o = FrontendProcessSamples(&fe, s, n, &leidas); s += leidas; n -= leidas; if (!leidas) break; if (!o.size) continue;
        for (size_t i = 0; i < o.size && x->en < x->paso; i++) { int32_t q = ((int32_t)o.values[i] * 256 + 333) / 666 - 128; x->entrada[x->en++] = (int8_t)(q < -128 ? -128 : q > 127 ? 127 : q); }
        if (x->en < x->paso) continue; x->en = 0; int p;
        if (mww_paso(x->m, x->entrada, x->paso, &p)) { di("detector de «%s»: %s", x->nombre, mww_error(x->m)); continue; }
        x->ventana[x->iv] = p; x->iv = (x->iv + 1) % x->tam; if (x->nv < x->tam) x->nv++;
        int suma = 0; for (int k = 0; k < x->nv; k++) suma += x->ventana[k]; if (x->nv == x->tam && suma / x->nv >= x->umbral) oido = 1;
    }
    return oido;
}
static int detector_carga(Det *x, const char *ruta, const char *umbral, const char *ventana) {
    char e[96]; size_t n = 0; FILE *f = fopen(ruta, "re"); unsigned char *d = f ? malloc(1 << 20) : NULL; if (d) n = fread(d, 1, 1 << 20, f); if (f) fclose(f);
    if (!d || !n || !(x->m = mww_abrir(d, n, e, sizeof e))) { di("sin detector de «%s» (%s)", x->nombre, d ? e : ruta); free(d); x->m = NULL; return -1; } free(d);
    x->paso = mww_entrada(x->m); if (x->paso > sizeof x->entrada) { di("detector de «%s» con entrada inesperada", x->nombre); mww_cerrar(x->m); x->m = NULL; return -1; }
    x->umbral = (int)lrint(atof(umbral) * 255); x->tam = atoi(ventana); if (x->tam < 1 || x->tam > 16) x->tam = 5; return 0;
}

/* ---------- recuerdos ---------- */
typedef struct { double t; char k[16], c[MAXTEXTO + 1]; } Recuerdo;
static Recuerdo rec[MAXRECUERDOS]; static int nrec;
static void recuerdos_leer(void) {
    char *s = cargar("voz-recuerdos.json", 256 * 1024); if (!s) return; Json *j = json_parse(s); free(s); const Json *a = json_get(j, "recuerdos");
    for (const Json *r = a && a->t == 'a' ? a->kid : NULL; r && nrec < MAXRECUERDOS; r = r->next) { const char *c = json_str(r, "c", ""); if (!*c || strlen(c) > MAXTEXTO) continue;
        Recuerdo *x = &rec[nrec++]; x->t = json_num(r, "t", 0); snprintf(x->k, sizeof x->k, "%s", json_str(r, "k", "recuerdo")); snprintf(x->c, sizeof x->c, "%s", c); }
    json_free(j); di("%d recuerdos", nrec);
}
static int recuerdos_guardar(void) {
    Buf b = { 0 }; buf_f(&b, "{\"recuerdos\":["); for (int i = 0; i < nrec; i++) { buf_f(&b, "%s{\"t\":%.0f,\"k\":", i ? "," : "", rec[i].t); buf_q(&b, rec[i].k); buf_f(&b, ",\"c\":"); buf_q(&b, rec[i].c); buf_f(&b, "}"); }
    buf_f(&b, "]}\n"); int r = guardar("voz-recuerdos.json", b.p, b.n); free(b.p); return r;
}
static const char *recordar(const char *dato) {
    size_t n = strlen(dato); if (!n || n > MAXTEXTO) return "dato vacío o demasiado largo";
    for (const char *p = dato; *p; p++) if ((unsigned char)*p < 32) return "dato no válido";
    for (int i = 0; i < nrec; i++) if (!strcmp(rec[i].c, dato)) return NULL;
    if (nrec == MAXRECUERDOS) { memmove(rec, rec + 1, sizeof *rec * (MAXRECUERDOS - 1)); nrec--; } /* se olvida el más antiguo */
    Recuerdo *x = &rec[nrec++]; x->t = s_pared(); snprintf(x->k, sizeof x->k, "voz"); snprintf(x->c, sizeof x->c, "%s", dato);
    return recuerdos_guardar() ? "no se pudo guardar" : NULL;
}

/* ---------- aparatos de la casa ---------- */
enum { MAXAP = 32, MAXPED = 8 };
enum { FR_ENCENDER, FR_APAGAR, FR_VELOCIDAD, FR_ALARMA, FR_TEMP, FR_VOLUMEN, FR_BRILLO, FR_FALLO, NFRASES, MAXVAR = 5 };
static const char *const FR_NOM[NFRASES] = { "encender", "apagar", "velocidad", "alarma", "temporizador", "volumen", "brillo", "fallo" };
static int ultima_frase[NFRASES]; /* variantes desde 1 */
static int loc_otra; /* 1 si la conversación requiere respuesta hablada de Gemini (otra herramienta o error de validación) */
typedef struct { char id[40], n[48], c[32]; int luz, on, ok, b, cb, cc, v, vs; } Ap; /* v de vs: velocidad de un ventilador */
static Ap ap[MAXAP], dicho[MAXAP]; static int nap, ndicho;   /* dicho: la lista tal como la conoce la conversación; a1 es dicho[0] */
static struct { int n, cat, listo, ok; double t; char id[80], nom[32], txt[160]; } ped[MAXPED]; static int cuenta;
static void aparatos_leer(const char *s) {
    Json *j = json_parse(s); if (!j) return; nap = 0; const Json *a = json_get(j, "a");
    for (const Json *k = a && a->t == 'a' ? a->kid : NULL; k && nap < MAXAP; k = k->next) { Ap *x = &ap[nap++]; snprintf(x->id, sizeof x->id, "%s", json_str(k, "id", "")); snprintf(x->n, sizeof x->n, "%s", json_str(k, "n", "")); snprintf(x->c, sizeof x->c, "%s", json_str(k, "c", ""));
        x->luz = (int)json_num(k, "luz", 0); x->on = (int)json_num(k, "on", 0); x->ok = (int)json_num(k, "ok", 0); x->b = (int)json_num(k, "b", 0); x->cb = (int)json_num(k, "cb", 0); x->cc = (int)json_num(k, "cc", 0); x->v = (int)json_num(k, "v", 0); x->vs = (int)json_num(k, "vs", 0); }
    json_free(j);
}
static void aparatos_lista(Buf *b) {
    memcpy(dicho, ap, sizeof dicho); ndicho = nap; if (!nap) buf_f(b, "Ahora no hay ninguno conectado.\n");
    for (int i = 0; i < nap; i++) { const Ap *x = &ap[i]; buf_f(b, "- a%d: %s%s%s%s, %s, ", i + 1, x->n, *x->c ? " (" : "", x->c, *x->c ? ")" : "", x->luz ? "luz" : x->vs ? "ventilador" : "enchufe o aparato"); if (!x->ok) buf_f(b, "no responde"); else if (x->on && x->vs && x->v) buf_f(b, "encendido en velocidad %d", x->v); else if (x->on && x->cb && !x->vs) buf_f(b, "encendido al %d %%", x->b); else buf_f(b, x->on ? "encendido" : "apagado");
        if (x->vs) buf_f(b, "; admite velocidad de 1 (baja) a %d (alta)\n", x->vs); else buf_f(b, "%s\n", x->cb && x->cc ? "; admite brillo y color" : x->cb ? "; admite brillo" : ""); }
}

/* ---------- Gemini Live ---------- */
static Ws *ws; static int listo, setup_enviado; static char *personalidad;
static int ia, tts_local, aj_vel = 100, aj_tono = 100; static char claves[NIA][240], modelos[NIA][65], voces[NIA][25];   /* lo elegido en el panel; vacío: lo de fábrica */
#define clave claves[ia]
static const char *const ARCHIVO_CLAVE[NIA] = { "voz-clave", "voz-clave-openai" };
static int oa_pend, oa_oye;                                               /* OpenAI: herramientas por contestar y si la persona está hablando */
static const char *modelo_ia(void) {
    static char m[80]; if (ia == IA_OPENAI) return *modelos[ia] ? modelos[ia] : "gpt-realtime";
    if (!*modelos[ia]) return eq("VOZ_MODELO", "models/gemini-4-live");
    snprintf(m, sizeof m, "%s%s", strncmp(modelos[ia], "models/", 7) ? "models/" : "", modelos[ia]); return m;
}
static const char *voz_ia(void) { return *voces[ia] ? voces[ia] : ia == IA_OPENAI ? "marin" : eq("VOZ_VOZ", "Kore"); }
static void problema(const char *t) { /* lo último que falló con la IA, para el panel; vacío: ya funciona */
    char m[140]; int n = snprintf(m, sizeof m, "problema %s", t); if (n >= (int)sizeof m) n = sizeof m - 1;
    while (n > 9 && ((unsigned char)m[n - 1] & 0xC0) == 0x80) n--; if (n > 9 && (unsigned char)m[n - 1] >= 0xC0) n--; m[n] = 0; /* sin letras a medias */
    for (char *p = m; *p; p++) if ((unsigned char)*p < 32 || *p == '"' || *p == '\\') *p = ' ';
    a_hw(m);
}
static void di_claves(void) { char m[16]; snprintf(m, sizeof m, "clave %d", (*claves[IA_GEMINI] ? 1 : 0) | (*claves[IA_OPENAI] ? 2 : 0)); a_hw(m); }
static int16_t previo[PREVIO]; static size_t nprevio;                     /* lo dicho desde «Armidel» mientras se conecta */
static int16_t envio[ENVIO]; static size_t nenvio;
static int16_t *cola; static size_t cola_ini, cola_fin;                  /* respuesta a 24 kHz, aún por sonar */
static Alt alt = { .fd = -1, .retener = -1 }; static double espera_mic; static double t_alt_vacio, t_pide_alt, t_pide_mic, t_espera_alt, t_otra_alt;
static void suelta_alt(int esperar) { if (alt.fd < 0) return; alt_cerrar(&alt, esperar); if (hay_hw) a_hw("altavoz 0"); }
static void cola_vacia(void) { cola_ini = cola_fin = 0; }
static void callate(void) { cola_vacia(); local_calla(); }
static void cuelga(const char *por) {
    espera_clima = charla = 0; entrada_cerrada = turno_fin = loc_otra = oa_pend = oa_oye = 0;
    if (ws || estado != ESCUCHA) di("conversación terminada: %s", por);
    if (ws) { ws_cierra(ws); ws = NULL; }
    memset(ped, 0, sizeof ped); listo = setup_enviado = 0; nprevio = nenvio = 0; callate(); suelta_alt(0); t_pide_alt = t_espera_alt = 0;
    if (estado != ESCUCHA) a_hw("voz 0"); estado = ESCUCHA; t_estado = ahora(); detector_reinicia(); refractario = ahora() + 1.5;
}
static int manda(Buf *b) { int r = ws && listo ? ws_envia(ws, b->p, b->n) : -1; free(b->p); b->p = NULL; b->n = b->cap = 0; return r; }
static void herramientas_lista(Buf *b) {
    buf_f(b, "{\"name\":\"recordar\",\"description\":\"Guarda en la memoria local de la casa un dato duradero, en una frase corta.\",\"parameters\":{\"type\":\"OBJECT\",\"properties\":{\"dato\":{\"type\":\"STRING\"}},\"required\":[\"dato\"]}},");
    buf_f(b, "{\"name\":\"ajustar_echo\",\"description\":\"Solo por petición explícita: volumen del Echo (0 a 100) o brillo de su pantalla (5 a 100), nunca luces. Para subir o bajar usa cambio con signo, por defecto +10 o -10. Para fijar usa nivel. Espera confirmación.\",\"parameters\":{\"type\":\"OBJECT\",\"properties\":{\"ajuste\":{\"type\":\"STRING\",\"enum\":[\"volumen\",\"brillo\"]},\"modo\":{\"type\":\"STRING\",\"enum\":[\"nivel\",\"cambio\"]},\"valor\":{\"type\":\"INTEGER\"}},\"required\":[\"ajuste\",\"modo\",\"valor\"]}},");
    buf_f(b, "{\"name\":\"poner_alarma\",\"description\":\"Alarma única para la próxima hora local indicada (0-23 y minuto 0-59), sin repetición ni fecha específica. Solo por petición explícita. Espera el resultado antes de confirmar.\",\"parameters\":{\"type\":\"OBJECT\",\"properties\":{\"hora\":{\"type\":\"INTEGER\"},\"minuto\":{\"type\":\"INTEGER\"}},\"required\":[\"hora\",\"minuto\"]}},");
    buf_f(b, "{\"name\":\"poner_temporizador\",\"description\":\"Temporizador de 1 a 86400 segundos. Solo por petición explícita. Espera el resultado antes de confirmar.\",\"parameters\":{\"type\":\"OBJECT\",\"properties\":{\"segundos\":{\"type\":\"INTEGER\"}},\"required\":[\"segundos\"]}},");
    buf_f(b, "{\"name\":\"iniciar_charla\",\"description\":\"Solo ante petición explícita de platicar o iniciar modo charla. Nunca por una pregunta normal.\"},{\"name\":\"consultar_clima\",\"description\":\"Clima local que muestra la pantalla del Echo.\"},");
    if (nap) buf_f(b, "{\"name\":\"controlar_aparato\",\"description\":\"Enciende, apaga o ajusta una luz, un enchufe o la velocidad de un ventilador de la casa. Úsala solo si la persona lo pide y no digas que está hecho hasta recibir el resultado.\",\"parameters\":{\"type\":\"OBJECT\",\"properties\":{"
             "\"aparato\":{\"type\":\"STRING\",\"description\":\"Número de la lista, como a1, o «luces» para todas las luces a la vez\"},\"encender\":{\"type\":\"BOOLEAN\",\"description\":\"true enciende, false apaga\"},\"brillo\":{\"type\":\"INTEGER\",\"description\":\"De 1 a 100\"},"
             "\"velocidad\":{\"type\":\"INTEGER\",\"description\":\"Solo ventiladores: 1 baja, 2 media, 3 alta. Para subirla o bajarla, un paso desde la actual\"},"
             "\"color\":{\"type\":\"STRING\",\"description\":\"#RRGGBB. Blanco cálido #FFD9A0, neutro #FFF1DC, frío #E3EFFF\"}},\"required\":[\"aparato\"]}},{\"name\":\"ver_aparatos\",\"description\":\"Devuelve cómo están ahora las luces y los enchufes.\"},");
    buf_f(b, "{\"name\":\"controlar_musica\",\"description\":\"Música de Spotify, videos de YouTube y altavoz Bluetooth en el Echo. Solo por petición explícita. Para poner algo de Spotify usa accion poner con busca y tipo. pausar, seguir, siguiente, anterior y que_suena sirven tanto para Spotify como para Bluetooth (Amazon Music, Apple Music, YouTube desde el teléfono). Para ver un video o poner algo en YouTube usa youtube con busca (vacía solo para abrirlo); con YouTube en pantalla, pausar y seguir lo manejan. Para emparejar un teléfono usa bluetooth_emparejar (abre 3 min como Rory Echo), bluetooth_desconectar o bluetooth_estado. Espera el resultado; si falla, di el motivo.\",\"parameters\":{\"type\":\"OBJECT\",\"properties\":{\"accion\":{\"type\":\"STRING\",\"enum\":[\"poner\",\"pausar\",\"seguir\",\"siguiente\",\"anterior\",\"que_suena\",\"bluetooth_emparejar\",\"bluetooth_desconectar\",\"bluetooth_estado\",\"youtube\"]},\"tipo\":{\"type\":\"STRING\",\"enum\":[\"cancion\",\"artista\",\"album\",\"lista\"]},\"busca\":{\"type\":\"STRING\"}},\"required\":[\"accion\"]}},");
    buf_f(b,
             "{\"name\":\"terminar_conversacion\",\"description\":\"Cuelga. Úsala sin decir nada si lo que oyes no va dirigido a ti (plática entre personas, tele, música o ruido) o si la persona dice que ya no necesita nada.\"}");
}
/* De las declaraciones de Gemini a las de OpenAI: cada una dice que es una función y los tipos van en minúsculas. */
static void a_openai(Buf *b, const char *t) {
    int tipo = 0;
    while (*t) {
        if (!strncmp(t, "{\"name\":", 8)) { buf_f(b, "{\"type\":\"function\",\"name\":"); t += 8; continue; }
        if (!strncmp(t, "\"type\":\"", 8)) { buf_f(b, "\"type\":\""); t += 8; tipo = 1; continue; }
        if (*t == '"') tipo = 0;
        buf_f(b, "%c", tipo && *t >= 'A' && *t <= 'Z' ? *t | 32 : *t); t++;
    }
}
static void manda_setup(void) {
    Buf b = { 0 }, s = { 0 }; buf_f(&s, "%s\n\nRecuerdos de la casa (los más recientes al final):\n", personalidad ? personalidad : "Eres Rory Armidel.");
    int desde = nrec > 80 ? nrec - 80 : 0; for (int i = desde; i < nrec; i++) buf_f(&s, "- %s\n", rec[i].c);
    buf_f(&s, "\nSi te dicen «quiero platicar», llama a iniciar_charla y responde brevemente. Solo en ese modo puedes seguir sin repetir Armidel. Para el clima local consulta siempre consultar_clima, incluso sin internet de búsqueda.\n");
    if (aj_p[0] >= 0 && aj_oido) { /* solo si la persona movió algo en el panel */
        static const struct { const char *n; int d; } R[10] = { { "capacidad analítica", 95 }, { "curiosidad", 90 }, { "humor", 80 }, { "sarcasmo", 65 }, { "afecto", 75 }, { "picardía", 70 }, { "formalidad", 30 }, { "iniciativa", 80 }, { "expresividad", 85 }, { "paciencia", 85 } };
        int otro = 0; for (int i = 0; i < 10; i++) otro |= aj_p[i] != R[i].d;
        if (otro) { buf_f(&s, "\nCarácter que la persona eligió en el panel, de 0 (nada) a 100 (muchísimo). Tu forma habitual está entre paréntesis; ajusta tu tono a estos valores sin mencionarlos y sin saltarte los límites:\n"); for (int i = 0; i < 10; i++) buf_f(&s, "- %s: %d (%d)\n", R[i].n, aj_p[i], R[i].d); }
    }
    if (nap) { buf_f(&s, "\nAparatos de la casa que puedes manejar con controlar_aparato (a1, a2… son sus números: nunca los digas en voz alta). Cada renglón es un mando independiente: los canales de un apagador doble van por separado, y el foco de un ventilador es una luz aparte del ventilador. Maneja solo el que te pidan. Así estaban al empezar la conversación:\n"); aparatos_lista(&s); }
    Buf h = { 0 }; herramientas_lista(&h);
    if (ia == IA_OPENAI) { /* Realtime: audio de entrada y salida a 24 kHz; con la voz local solo se pide texto */
        buf_f(&b, "{\"type\":\"session.update\",\"session\":{\"type\":\"realtime\",\"output_modalities\":[\"%s\"],\"instructions\":", tts_local ? "text" : "audio"); buf_q(&b, s.p);
        buf_f(&b, ",\"audio\":{\"input\":{\"format\":{\"type\":\"audio/pcm\",\"rate\":24000},\"transcription\":{\"model\":\"gpt-4o-mini-transcribe\",\"language\":\"es\"},\"turn_detection\":{\"type\":\"server_vad\",\"silence_duration_ms\":700,\"create_response\":true,\"interrupt_response\":false}}");
        if (!tts_local) { buf_f(&b, ",\"output\":{\"format\":{\"type\":\"audio/pcm\",\"rate\":24000},\"voice\":"); buf_q(&b, voz_ia()); buf_f(&b, "}"); }
        buf_f(&b, "},\"tool_choice\":\"auto\",\"tools\":["); a_openai(&b, h.p); buf_f(&b, "]}}");
    } else {
        buf_f(&b, "{\"setup\":{\"model\":"); buf_q(&b, modelo_ia());
        buf_f(&b, ",\"generationConfig\":{\"responseModalities\":[\"AUDIO\"],\"speechConfig\":{\"voiceConfig\":{\"prebuiltVoiceConfig\":{\"voiceName\":"); buf_q(&b, voz_ia()); buf_f(&b, "}}}}");
        buf_f(&b, ",\"systemInstruction\":{\"parts\":[{\"text\":"); buf_q(&b, s.p); buf_f(&b, "}]},\"tools\":[{\"functionDeclarations\":[%s]}],\"inputAudioTranscription\":{}%s", h.p, tts_local ? ",\"outputAudioTranscription\":{}" : "");
        buf_f(&b, ",\"realtimeInputConfig\":{\"automaticActivityDetection\":{\"silenceDurationMs\":700}}}}");
    }
    free(h.p); free(s.p); if (ws_envia(ws, b.p, b.n)) cuelga("no se pudo enviar la configuración"); free(b.p);
}
static void manda_audio(const int16_t *s, size_t n) {
    static unsigned char b64[ENVIO * 4 + 8]; static int16_t s24[ENVIO * 3 / 2 + 3], ant; size_t o;
    if (ia == IA_OPENAI) { /* de 16 a 24 kHz: tres muestras por cada dos */
        size_t k = 0; for (size_t i = 0; i + 1 < n; i += 2) { s24[k++] = (int16_t)((ant + 2 * s[i]) / 3); s24[k++] = (int16_t)((2 * s[i] + s[i + 1]) / 3); s24[k++] = s[i + 1]; ant = s[i + 1]; }
        s = s24; n = k;
    }
    if (mbedtls_base64_encode(b64, sizeof b64, &o, (const unsigned char *)s, n * 2)) return;
    Buf b = { 0 };
    if (ia == IA_OPENAI) buf_f(&b, "{\"type\":\"input_audio_buffer.append\",\"audio\":\"%.*s\"}", (int)o, b64);
    else buf_f(&b, "{\"realtimeInput\":{\"audio\":{\"mimeType\":\"audio/pcm;rate=16000\",\"data\":\"%.*s\"}}}", (int)o, b64); if (manda(&b)) cuelga("la cola de salida se llenó");
}
static void cola_hueco(void) { if (cola_ini) { memmove(cola, cola + cola_ini, (cola_fin - cola_ini) * 2); cola_fin -= cola_ini; cola_ini = 0; } }
static void voz_local(void) { /* sintetiza a ratos: hasta 1,5 s por delante de lo que suena */
    if (!local_pendiente() || cola_fin - cola_ini > 36000) return; if (cola_fin + 4096 > COLA) cola_hueco();
    cola_fin += local_audio(cola + cola_fin, 4096, .006);
}
static void sonido(const char *b64) {
    size_t n = strlen(b64), o = 0; if (!n) return; unsigned char *d = malloc(n); if (!d) return;
    if (!mbedtls_base64_decode(d, n, &o, (const unsigned char *)b64, n)) {
        size_t k = o / 2; if (cola_fin + k > COLA) { if (cola_ini) { memmove(cola, cola + cola_ini, (cola_fin - cola_ini) * 2); cola_fin -= cola_ini; cola_ini = 0; } if (cola_fin + k > COLA) k = COLA - cola_fin; }
        memcpy(cola + cola_fin, d, k * 2); cola_fin += k; }
    free(d);
}
static void responde(const char *id, const char *nom, const char *res) {
    Buf b = { 0 }; turno_fin = 0; /* con esto la IA sigue hablando: el turno no ha terminado aunque ya lo hubiera avisado */
    if (ia == IA_OPENAI) {
        buf_f(&b, "{\"type\":\"conversation.item.create\",\"item\":{\"type\":\"function_call_output\",\"call_id\":"); buf_q(&b, id); buf_f(&b, ",\"output\":"); buf_q(&b, res); buf_f(&b, "}}"); manda(&b);
        if (oa_pend > 0 && !--oa_pend && t_actividad >= 0) { buf_f(&b, "{\"type\":\"response.create\"}"); manda(&b); } /* no contesta sola */
        return;
    }
    buf_f(&b, "{\"toolResponse\":{\"functionResponses\":[{\"id\":"); buf_q(&b, id); buf_f(&b, ",\"name\":"); buf_q(&b, nom); buf_f(&b, ",\"response\":{\"resultado\":"); buf_q(&b, res); buf_f(&b, "}}]}}"); manda(&b);
}
static unsigned azar_u32(void) {
    unsigned r = 0;
    if (getrandom(&r, sizeof r, 0) != sizeof r) r = (unsigned)rand();
    return r;
}
static const char *const FR_TXT[NFRASES][MAXVAR] = { /* las de voz/grabar_frases.py, para la voz local */
    { "Listo, ya quedó.", "Hecho, ya se prendió.", "Va, ya está encendido.", "Claro, con gusto.", "Listo, ya está." },
    { "Listo, ya se apagó.", "Hecho, apagado.", "Va, ya quedó apagado.", "Claro, ya está apagado.", "Perfecto, ya lo apagué." },
    { "Listo, ya cambié la velocidad.", "Hecho, velocidad ajustada.", "Va, ya quedó esa velocidad.", "Claro, ya la ajusté.", "Perfecto, velocidad cambiada." },
    { "Listo, alarma puesta.", "Hecho, ya te puse la alarma.", "Va, alarma programada.", "Claro, ya quedó tu alarma.", "Perfecto, yo te aviso." },
    { "Listo, temporizador en marcha.", "Hecho, ya empezó a correr.", "Va, temporizador puesto.", "Claro, ya está corriendo el tiempo.", "Perfecto, yo te aviso cuando acabe." },
    { "Listo, volumen ajustado.", "Ya ajusté el volumen.", "Va, ya quedó el volumen.", "Hecho, cambié el volumen.", "Listo, ya quedó el sonido." },
    { "Listo, brillo ajustado.", "Ya ajusté el brillo.", "Va, ya quedó el brillo.", "Hecho, cambié el brillo.", "Listo, ajusté el brillo de la pantalla." },
    { "Uy, no pude hacerlo.", "Lo siento, no respondió.", "Mmm, algo falló y no se pudo.", "No logré hacerlo, intenta de nuevo.", "Perdón, no pude completar eso." } };
static int frase_tocar(int cat) {
    if (cat < 0 || cat >= NFRASES) return -1;
    if (tts_local) {
        int k = (int)(azar_u32() % MAXVAR) + 1; if (k == ultima_frase[cat]) k = k % MAXVAR + 1;
        local_calla(); local_texto(FR_TXT[cat][k - 1]); local_fin(); ultima_frase[cat] = k; di("respuesta local: %s-%d (voz del Echo)", FR_NOM[cat], k); return 0;
    }
    if (ia != IA_GEMINI || strcmp(voz_ia(), "Kore")) return -1; /* las grabaciones son de Kore: con otra voz contesta la IA, para no mezclar dos */
    const char *dir = eq("VOZ_FRASES", "/usr/share/rory/voz/frases");
    int disp[MAXVAR], nd = 0;
    for (int k = 1; k <= MAXVAR; k++) {
        char r[320]; snprintf(r, sizeof r, "%s/%s-%d.pcm", dir, FR_NOM[cat], k);
        if (!access(r, R_OK)) disp[nd++] = k;
    }
    if (!nd) return -1;
    int cand[MAXVAR], nc = 0;
    for (int i = 0; i < nd; i++) if (nd == 1 || disp[i] != ultima_frase[cat]) cand[nc++] = disp[i];
    int cual = cand[azar_u32() % (unsigned)nc];
    char ruta[320]; snprintf(ruta, sizeof ruta, "%s/%s-%d.pcm", dir, FR_NOM[cat], cual);
    FILE *f = fopen(ruta, "re"); if (!f) return -1;
    if (alt.fd < 0) cola_vacia();
    if (cola_fin > cola_ini) cola_hueco();
    size_t cap = COLA - cola_fin, n = cap ? fread(cola + cola_fin, 2, cap, f) : 0;
    fclose(f);
    if (!n) return -1;
    cola_fin += n; ultima_frase[cat] = cual;
    di("respuesta local: %s-%d (%.2f s)", FR_NOM[cat], cual, n / 24000.);
    return 0;
}
static int ped_hay(void) { for (int i = 0; i < MAXPED; i++) if (ped[i].n) return 1; return 0; }
static void ped_responde_listos(void) {
    for (int i = 0; i < MAXPED; i++) if (ped[i].n && ped[i].listo) {
        responde(ped[i].id, ped[i].nom, ped[i].txt);
        ped[i].n = 0;
    }
}
static void revisa_locales(void) {
    if (loc_otra) { ped_responde_listos(); return; }
    int pend = 0, hechos = 0, fallo = 0, cat = FR_ENCENDER;
    for (int i = 0; i < MAXPED; i++) if (ped[i].n) {
        if (!ped[i].listo) pend++;
        else { hechos++; if (!ped[i].ok) fallo = 1; cat = ped[i].cat; }
    }
    if (pend || !hechos) return;
    if (hechos > 1 && !fallo) {
        for (int i = 0; i < MAXPED; i++)
            if (ped[i].n && (ped[i].cat == FR_VOLUMEN || ped[i].cat == FR_BRILLO)) {
                loc_otra = 1; ped_responde_listos(); return;
            }
    }
    if (fallo) cat = FR_FALLO;
    if (!frase_tocar(cat)) {
        memset(ped, 0, sizeof ped);
        if (ws) { ws_cierra(ws); ws = NULL; }
        listo = setup_enviado = 0;
        entrada_cerrada = turno_fin = 1;
        t_actividad = ahora();
        return;
    }
    ped_responde_listos();
}
static int musica_si; /* suena música: el retorno del altavoz no es la voz de Rory y se atiende a «Armidel» */
static const char *musica(const Json *args, const char *id, const char *nom) {
    const char *a = json_str(args, "accion", ""), *q = json_str(args, "busca", ""); int i = 0; if (!hay_hw) return "música no disponible";
    if (!strcmp(a, "poner") && !*q) return "falta decir qué poner"; if (strlen(q) > 190) return "búsqueda demasiado larga";
    while (i < MAXPED && ped[i].n) i++; if (i == MAXPED) return "demasiadas órdenes a la vez";
    loc_otra = 1; ped_responde_listos(); ped[i].n = ++cuenta; ped[i].listo = ped[i].ok = 0; ped[i].t = ahora() + 6; /* buscar en Spotify tarda más que una luz */
    snprintf(ped[i].id, sizeof ped[i].id, "%s", id); snprintf(ped[i].nom, sizeof ped[i].nom, "%s", nom);
    Buf b = { 0 }; buf_f(&b, "musica {\"n\":%d,\"accion\":", cuenta); buf_q(&b, a); buf_f(&b, ",\"tipo\":"); buf_q(&b, json_str(args, "tipo", "cancion")); buf_f(&b, ",\"busca\":"); buf_q(&b, q); buf_f(&b, "}"); a_hw(b.p); free(b.p); return NULL;
}
static const char *programa(const Json *args, const char *id, const char *nom) {
    int alarma = !strcmp(nom, "poner_alarma");
    double x = json_num(args, alarma ? "hora" : "segundos", -1);
    double y = alarma ? json_num(args, "minuto", -1) : 0;
    if (!(x >= (alarma ? 0 : 1) && x <= (alarma ? 23 : 86400) && y >= 0 && y <= 59 &&
          x == (int)x && y == (int)y)) return "hora o duración no válida";
    if (!hay_hw) return "reloj no disponible";
    int i = 0; while (i < MAXPED && ped[i].n) i++;
    if (i == MAXPED) return "demasiadas órdenes a la vez";
    ped[i].n = ++cuenta; ped[i].cat = alarma ? FR_ALARMA : FR_TEMP; ped[i].listo = ped[i].ok = 0; ped[i].t = ahora();
    snprintf(ped[i].id, sizeof ped[i].id, "%s", id);
    snprintf(ped[i].nom, sizeof ped[i].nom, "%s", nom);
    char m[80]; snprintf(m, sizeof m, "programar %d %c %d %d", cuenta, alarma ? 'a' : 't', (int)x, (int)y);
    a_hw(m); return NULL;
}
static const char *controla(const Json *args, const char *id, const char *nom) { /* NULL: pedido; se responde cuando conteste el aparato */
    const char *q = json_str(args, "aparato", ""), *cual = !strcmp(q, "luces") ? q : NULL, *c = json_str(args, "color", ""); int k = 0, on = json_bool(args, "encender", -1), bri = (int)json_num(args, "brillo", -1), vel = (int)json_num(args, "velocidad", -1), i = 0; char fin;
    if (!cual && sscanf(q, "a%d%c", &k, &fin) == 1 && k >= 1 && k <= ndicho) cual = dicho[k - 1].id;
    if (!cual) return "ese aparato no está en la lista"; if (on < 0 && bri < 0 && vel < 0 && !*c) return "falta decir qué hacer"; if (bri > 100 || vel > 6 || strlen(c) > 7) return "valor no válido";
    if (!hay_hw) return "ahora no se pueden manejar los aparatos"; while (i < MAXPED && ped[i].n) i++; if (i == MAXPED) return "demasiadas órdenes a la vez";
    ped[i].n = ++cuenta; ped[i].cat = vel >= 0 ? FR_VELOCIDAD : on == 0 ? FR_APAGAR : FR_ENCENDER; ped[i].listo = ped[i].ok = 0; ped[i].t = ahora(); snprintf(ped[i].id, sizeof ped[i].id, "%s", id); snprintf(ped[i].nom, sizeof ped[i].nom, "%s", nom);
    Buf b = { 0 }; buf_f(&b, "aparato {\"n\":%d,\"id\":", cuenta); buf_q(&b, cual); if (on >= 0) buf_f(&b, ",\"on\":%s", on ? "true" : "false"); if (bri >= 0) buf_f(&b, ",\"bri\":%d", bri); if (vel >= 0) buf_f(&b, ",\"vel\":%d", vel); if (*c) { buf_f(&b, ",\"color\":"); buf_q(&b, c); } buf_f(&b, "}"); a_hw(b.p); free(b.p); return NULL;
}
static void aparato_resultado(const char *s) {
    Json *j = json_parse(s); int n = (int)json_num(j, "n", 0), ok = json_bool(j, "ok", 0), cambio = 0;
    for (int i = 0; n > 0 && i < MAXPED; i++) if (ped[i].n == n && !ped[i].listo) {
        t_actividad = ahora(); di("aparato: %s", ok ? "hecho" : "no se pudo");
        const char *txt = ok ? "hecho" : json_str(j, "texto", "no se pudo");
        if (loc_otra) { ped[i].n = 0; responde(ped[i].id, ped[i].nom, txt); }
        else { ped[i].listo = 1; ped[i].ok = ok; snprintf(ped[i].txt, sizeof ped[i].txt, "%s", txt); cambio = 1; }
    }
    json_free(j);
    if (cambio) revisa_locales();
}
static void aparatos_paso(double t) {
    int cambio = 0;
    for (int i = 0; i < MAXPED; i++) if (ped[i].n && !ped[i].listo) {
        t_actividad = t;
        if (t - ped[i].t > 8) {
            di("aparato: sin respuesta");
            if (loc_otra) { ped[i].n = 0; responde(ped[i].id, ped[i].nom, "no se sabe si se hizo: no llegó confirmación"); }
            else { ped[i].listo = 1; ped[i].ok = 0; snprintf(ped[i].txt, sizeof ped[i].txt, "no se sabe si se hizo: no llegó confirmación"); cambio = 1; }
        }
    }
    if (cambio) revisa_locales();
}
static const char *ajusta_echo(const Json *args, const char *id, const char *nom) {
    const char *a = json_str(args, "ajuste", ""), *modo = json_str(args, "modo", "");
    int cambio = !strcmp(modo, "cambio"), brillo = !strcmp(a, "brillo");
    double x = json_num(args, "valor", 101);
    if ((!brillo && strcmp(a, "volumen")) || (!cambio && strcmp(modo, "nivel")) ||
        !(x >= (cambio ? -100 : brillo ? 5 : 0) && x <= 100 && x == (int)x))
        return "ajuste no válido";
    if (!hay_hw) return "Echo no disponible";
    int i = 0;
    while (i < MAXPED && ped[i].n) i++;
    if (i == MAXPED) return "demasiadas órdenes a la vez";
    ped[i].cat = brillo ? FR_BRILLO : FR_VOLUMEN;
    ped[i].n = ++cuenta; ped[i].listo = ped[i].ok = 0; ped[i].t = ahora();
    snprintf(ped[i].id, sizeof ped[i].id, "%s", id);
    snprintf(ped[i].nom, sizeof ped[i].nom, "%s", nom);
    char m[80];
    snprintf(m, sizeof m, "ajuste %d %s %d %d", cuenta, a, cambio, (int)x);
    a_hw(m);
    return NULL;
}
static void herramienta(const char *nom, const char *id, const Json *args) {
    const char *res = "hecho";
    if (!strcmp(nom, "recordar")) { const char *e = recordar(json_str(args, "dato", "")); if (e) res = e; di("recordar: %s", e ? e : "guardado"); }
    else if (!strcmp(nom, "iniciar_charla")) { charla = 1; res = "Modo charla activo"; }
    else if (!strcmp(nom, "consultar_clima")) {
        /* Gemini puede cerrar el turno de la herramienta antes del audio.
         * Sigue vigente el límite de espera de respuesta. */
        espera_clima = ia == IA_GEMINI;
        t_actividad = ahora();
        res = *clima_local ? clima_local : "Di en voz alta que aún no hay datos del clima y sugiere revisar la ubicación y el Wi-Fi.";
    }
    else if (!strcmp(nom, "terminar_conversacion")) { charla = 0; t_actividad = -1e9; res = "colgando"; di("la persona se despidió"); } /* se cuelga cuando acabe de sonar la despedida */
    else if (!strcmp(nom, "ajustar_echo")) { if (!(res = ajusta_echo(args, id, nom))) return; }
    else if (!strcmp(nom, "controlar_musica")) { if (!(res = musica(args, id, nom))) return; }
    else if (!strcmp(nom, "poner_alarma") || !strcmp(nom, "poner_temporizador")) { if (!(res = programa(args, id, nom))) return; }
    else if (!strcmp(nom, "controlar_aparato")) { if (!(res = controla(args, id, nom))) return; }
    else if (!strcmp(nom, "ver_aparatos")) { loc_otra = 1; ped_responde_listos(); Buf l = { 0 }; aparatos_lista(&l); responde(id, nom, l.p); free(l.p); return; }
    else res = "herramienta desconocida";
    loc_otra = 1; ped_responde_listos();
    responde(id, nom, res);
}
static void abierta(void) {
    listo = 1; estado = CONVERSA; inicio_turno = t_actividad = ahora(); di("conversación abierta (%.2f s desde «Armidel»)", ahora() - t_estado); problema("");
    for (size_t i = 0; i + ENVIO <= nprevio && ws; i += ENVIO) manda_audio(previo + i, ENVIO);
    nprevio = 0;
}
static void fin_turno(void) { entrada_cerrada = turno_fin = 1; if (tts_local) local_fin(); }
static void mensaje_openai(const Json *j) {
    const char *t = json_str(j, "type", ""); double a = ahora();
    if (!strcmp(t, "session.updated")) { if (!listo) abierta(); }
    else if (!strcmp(t, "input_audio_buffer.speech_started")) { oa_oye = 1; if (t_actividad >= 0) ultima_voz = t_actividad = a; }
    else if (!strcmp(t, "input_audio_buffer.speech_stopped")) { oa_oye = 0; if (t_actividad >= 0) ultima_voz = t_actividad = a; }
    else if (!strcmp(t, "input_audio_buffer.committed") || !strcmp(t, "response.created")) { oa_oye = 0; entrada_cerrada = 1; if (t_actividad >= 0) t_actividad = a; }
    else if (!strcmp(t, "response.output_audio.delta")) { if (!tts_local) sonido(json_str(j, "delta", "")); if (t_actividad >= 0) t_actividad = a; }
    else if (!strcmp(t, "response.output_text.delta")) { if (tts_local) local_texto(json_str(j, "delta", "")); if (t_actividad >= 0) t_actividad = a; }
    else if (!strcmp(t, "response.done")) {
        const Json *r = json_get(j, "response"), *o = json_get(r, "output"); int n = 0;
        if (!strcmp(json_str(r, "status", ""), "failed")) { const char *e = json_str(json_get(json_get(r, "status_details"), "error"), "message", "la IA no pudo responder"); di("OpenAI: %.160s", e); problema(e); cuelga("la IA falló"); return; }
        if (!o || o->t != 'a') o = NULL;
        for (const Json *k = o ? o->kid : NULL; k; k = k->next) n += !strcmp(json_str(k, "type", ""), "function_call");
        if (!n) { fin_turno(); return; }
        entrada_cerrada = 1; oa_pend = n; if (tts_local) local_fin();
        for (const Json *k = o->kid; k && ws; k = k->next) if (!strcmp(json_str(k, "type", ""), "function_call")) { Json *g = json_parse(json_str(k, "arguments", "{}")); herramienta(json_str(k, "name", ""), json_str(k, "call_id", ""), g); json_free(g); }
    } else if (!strcmp(t, "error")) {
        const char *e = json_str(json_get(j, "error"), "message", "error sin detalle"); di("OpenAI: %.160s", e);
        if (!listo) { problema(e); cuelga("la IA no aceptó la configuración"); }
    }
}
static void mensaje(const char *m) {
    Json *j = json_parse(m); if (!j) { di("mensaje ilegible del servidor"); return; }
    if (ia == IA_OPENAI) { mensaje_openai(j); json_free(j); return; }
    if (json_get(j, "setupComplete")) abierta();
    const Json *sc = json_get(j, "serverContent");
    if (sc) { const Json *mt = json_get(sc, "modelTurn"), *ps = json_get(mt, "parts");
        for (const Json *p = ps && ps->t == 'a' ? ps->kid : NULL; p; p = p->next) {
            const char *audio = json_str(json_get(p, "inlineData"), "data", "");
            if (!*audio) continue;
            if (!tts_local) { espera_clima = 0; sonido(audio); }
            t_actividad = ahora();
        }
        if (tts_local) {
            const char *texto = json_str(json_get(sc, "outputTranscription"), "text", "");
            if (*texto) espera_clima = 0;
            local_texto(texto);
        }
        if (mt || json_bool(sc, "generationComplete", 0)) entrada_cerrada = 1;
        if (!espera_clima && json_bool(sc, "turnComplete", 0)) fin_turno();
        if (json_bool(sc, "interrupted", 0)) callate();
        if (!entrada_cerrada && *json_str(json_get(sc, "inputTranscription"), "text", ""))
            ultima_voz = t_actividad = ahora(); }
    const Json *tc = json_get(json_get(j, "toolCall"), "functionCalls");
    if (tc) entrada_cerrada = 1;
    for (const Json *f = tc && tc->t == 'a' ? tc->kid : NULL; f; f = f->next) herramienta(json_str(f, "name", ""), json_str(f, "id", ""), json_get(f, "args"));
    if (json_get(j, "goAway")) di("el servidor avisa que cerrará pronto");
    json_free(j);
}
static void llama(void) {
    char h[300], e[120], r[160]; snprintf(h, sizeof h, "%s%s", ia == IA_OPENAI ? "Authorization: Bearer " : "x-goog-api-key: ", clave); snprintf(r, sizeof r, "/v1/realtime?model=%s", modelo_ia());
    ws = ws_abrir(ia == IA_OPENAI ? HOST_OPENAI : HOST, ia == IA_OPENAI ? r : RUTA, h, eq("VOZ_CA", "/usr/share/rory/voz/autoridades-google.crt"), e, sizeof e); explicit_bzero(h, sizeof h);
    if (!ws) { di("no se pudo llamar: %s", e); cuelga("sin conexión"); return; }
    estado = CONECTA; t_estado = ahora(); nprevio = 0; a_hw("voz 1");
}

/* ---------- altavoz: 24 → 48 kHz, estéreo, con el volumen del aparato ---------- */
static void altavoz(void) {
    if (cola_fin > cola_ini && alt.fd < 0) {
        if (hay_hw) { double t = ahora(); if (!t_espera_alt) t_espera_alt = t;
            if (t - t_espera_alt > 3) { di("el altavoz sigue ocupado: se descarta la respuesta"); cola_vacia(); t_pide_alt = t_espera_alt = 0; }
            else if (!t_pide_alt && t >= t_otra_alt) { t_pide_alt = t; a_hw("altavoz"); } else if (t_pide_alt && t - t_pide_alt > 1) t_pide_alt = 0; /* sin respuesta: se vuelve a pedir */
            return; }
        if (alt_abrir(&alt, eq("SONIDO", "/dev/snd/pcmC0D0p"), eq("SONIDO_RETENER", ""))) { di("altavoz ausente: se descarta la respuesta"); cola_vacia(); return; } }
    if (alt.fd < 0) return; double g = volumen ? curva_volumen(volumen) : 0; static int16_t b[ALT_PERIODO * 2];
    for (int vuelta = 0; vuelta < 8; vuelta++) {
        size_t hay = cola_fin - cola_ini; if (!hay) { if (!t_alt_vacio) t_alt_vacio = ahora(); break; }
        size_t usa = hay < ALT_PERIODO / 2 ? hay : ALT_PERIODO / 2;
        for (int i = 0; i < ALT_PERIODO; i++) { size_t k = (size_t)i / 2; double v = k < usa ? cola[cola_ini + k] : 0; if (i & 1 && k + 1 < usa) v = (v + cola[cola_ini + k + 1]) / 2; int16_t s = (int16_t)lrint(v * g * 2 > 32767 ? 32767 : v * g * 2 < -32768 ? -32768 : v * g * 2); b[2 * i] = b[2 * i + 1] = s; }
        int r = alt_escribir(&alt, b); if (r < 0) { di("altavoz: %s", strerror(errno)); suelta_alt(0); cola_vacia(); return; } if (!r) break;
        cola_ini += usa; t_alt_vacio = 0; t_habla_fin = ahora();
    }
    if (cola_fin == cola_ini) cola_ini = cola_fin = 0;
    if (t_alt_vacio && ahora() - t_alt_vacio > 1.5) { suelta_alt(1); t_alt_vacio = 0; }  /* suelta el altavoz para las alarmas */
}
static int hablando(void) { return cola_fin > cola_ini || local_pendiente() || (alt.fd >= 0 && ahora() - t_habla_fin < .4); }

/* ---------- botón de silencio ---------- */
static int silencio_leer(void) { const char *p = getenv("SILENCIO"); if (!p || !*p) return -1; char b[8] = ""; int fd = open(p, O_RDONLY | O_CLOEXEC); if (fd < 0) return -1; ssize_t n = read(fd, b, sizeof b - 1); close(fd); return n > 0 ? b[0] == '1' : -1; }

/* lo que dice rory-hw; puede traer un descriptor ya abierto (micrófono o altavoz) */
static ssize_t de_hw(char *m, size_t max, int *fd) {
    char c[CMSG_SPACE(sizeof(int))]; struct iovec v = { m, max - 1 }; struct msghdr h = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = c, .msg_controllen = sizeof c };
    ssize_t k = recvmsg(HW, &h, MSG_DONTWAIT | MSG_CMSG_CLOEXEC); *fd = -1; if (k < 0) return k; m[k] = 0;
    for (struct cmsghdr *x = CMSG_FIRSTHDR(&h); x; x = CMSG_NXTHDR(&h, x)) if (x->cmsg_level == SOL_SOCKET && x->cmsg_type == SCM_RIGHTS) memcpy(fd, CMSG_DATA(x), sizeof(int));
    return k;
}
/* ---------- lo que se cambia en el panel web ---------- */
static void ajustes(const char *t) {
    Json *j = json_parse(t); if (!j) return; int v; const Json *a = json_get(j, "p"), *k = a && a->t == 'a' ? a->kid : NULL;
    if ((v = (int)json_num(j, "umbral", 0)) >= 50 && v <= 99) det.umbral = v == 86 ? (int)lrint(atof(eq("VOZ_UMBRAL", "0.863")) * 255) : (int)lrint(v * 2.55); /* 86 es el de fábrica: 0,863 */
    if ((v = (int)json_num(j, "espera", 0)) >= 5 && v <= 60) aj_espera = v;
    if ((v = (int)json_num(j, "eco", 1)) >= -80 && v <= 0) aj_eco = v;
    for (int i = 0; i < 10; i++, k = k ? k->next : NULL) aj_p[i] = k && k->t == 'n' && k->n >= 0 && k->n <= 100 ? (int)k->n : -1;
    if ((v = (int)json_num(j, "oido", 0)) >= 5 && v <= 30) aj_oido = v;
    int nia = json_num(j, "ia", 0) == IA_OPENAI, nl = json_num(j, "tts", 0) == 1, igual = nia == ia && nl == tts_local; char s[65];
    const Json *mo = json_get(j, "m"), *vo = json_get(j, "v"); mo = mo && mo->t == 'a' ? mo->kid : NULL; vo = vo && vo->t == 'a' ? vo->kid : NULL;
    for (int i = 0; i < NIA; i++, mo = mo ? mo->next : NULL, vo = vo ? vo->next : NULL) {
        snprintf(s, sizeof s, "%s", mo && mo->t == 's' ? mo->s : ""); if (i == nia && strcmp(s, modelos[i])) igual = 0; strcpy(modelos[i], s);
        snprintf(s, sizeof voces[0], "%s", vo && vo->t == 's' ? vo->s : ""); if (i == nia && strcmp(s, voces[i])) igual = 0; strcpy(voces[i], s); }
    if (!igual) { /* una conversación en marcha no puede cambiar de IA ni de voz */
        if (estado != ESCUCHA) cuelga("cambio de IA o de voz"); ia = nia; tts_local = nl; }
    if (tts_local && local_abrir(eq("VOZ_LOCAL", "/usr/share/rory/voz/local"))) { tts_local = 0; di("la voz local no se pudo cargar: habla la de la IA"); problema("La voz del Echo no se pudo cargar; se usa la de la IA."); }
    if ((v = (int)json_num(j, "vel", 0)) >= 50 && v <= 200) aj_vel = v;
    if ((v = (int)json_num(j, "tono", 0)) >= 50 && v <= 150) aj_tono = v;
    local_ajusta(aj_vel, aj_tono); di("IA: %s, modelo %s, voz %s", ia == IA_OPENAI ? "OpenAI" : "Gemini", modelo_ia(), tts_local ? "del Echo" : voz_ia());
    json_free(j); di("ajustes del panel: umbral %d/255, escucha %d s, espera %d s", det.umbral, aj_oido, aj_espera);
}
static void clave_nueva(int de, const char *c) {
    size_t n = strlen(c); if (n < 20 || n >= sizeof claves[0]) return;
    if (guardar(ARCHIVO_CLAVE[de], c, n)) { di("no se pudo guardar la clave nueva"); return; }
    char v[340]; snprintf(v, sizeof v, "%s/%s.antes", casa, ARCHIVO_CLAVE[de]); unlink(v); /* la anterior no se conserva */
    cuelga("clave nueva"); explicit_bzero(claves[de], sizeof claves[0]); memcpy(claves[de], c, n); di("clave nueva guardada"); problema(""); di_claves();
}
static volatile sig_atomic_t basta; static void para(int s) { (void)s; basta = 1; }
int main(void) {
    servicio(); signal(SIGTERM, para); signal(SIGINT, para); hay_hw = fcntl(HW, F_GETFD) >= 0;
    /* 0,863 en 5 pasos: 1 activación falsa al día en validación con armidel-r2/016000 (v4/registros/elige-armidel-20261223-194415.json) */
    if (detector_carga(&det, eq("VOZ_DETECTOR", "/usr/share/rory/voz/armidel.tflite"), eq("VOZ_UMBRAL", "0.863"), eq("VOZ_VENTANA", "5"))) { di("sin detector: no se escucha nada"); while (!basta) pause(); return 0; }
    /* la propia voz de Rory, una alarma o cualquier sonido del altavoz: con el retorno del altavoz por encima de este nivel no se atiende al detector */
    double eco_max = 32768 * pow(10, atof(eq("VOZ_ECO_DB", "-60")) / 20), t_eco = 0;
    struct FrontendConfig cfg; FrontendFillConfigWithDefaults(&cfg);
    cfg.window.size_ms = 30; cfg.window.step_size_ms = 10; cfg.filterbank.num_channels = 40; cfg.filterbank.lower_band_limit = 125; cfg.filterbank.upper_band_limit = 7500;
    cfg.noise_reduction.smoothing_bits = 10; cfg.noise_reduction.even_smoothing = .025f; cfg.noise_reduction.odd_smoothing = .06f; cfg.noise_reduction.min_signal_remaining = .05f;
    cfg.pcan_gain_control.enable_pcan = 1; cfg.pcan_gain_control.strength = .95f; cfg.pcan_gain_control.offset = 80; cfg.pcan_gain_control.gain_bits = 21; cfg.log_scale.enable_log = 1; cfg.log_scale.scale_shift = 6;
    if (!FrontendPopulateState(&cfg, &fe, MIC_TASA)) return 1;
    for (int i = 0; i < NIA; i++) { char *c = cargar(ARCHIVO_CLAVE[i], 300); if (c) { c[strcspn(c, "\r\n")] = 0; snprintf(claves[i], sizeof claves[i], "%s", c); explicit_bzero(c, strlen(c)); free(c); } }
    { const char *pp = eq("VOZ_PERSONALIDAD", "/usr/share/rory/voz/personalidad.txt"); FILE *f = fopen(pp, "re"); if (f) { personalidad = calloc(1, 16384); if (personalidad && !fread(personalidad, 1, 16383, f)) { free(personalidad); personalidad = NULL; } fclose(f); } }
    recuerdos_leer(); cola = malloc(COLA * sizeof *cola); if (!cola) return 1;
    double gan = pow(10, atof(eq("VOZ_GANANCIA_DB", "26")) / 20); int canal = atoi(eq("VOZ_CANAL", "0")) & 3;
    Mic mic = { .fd = -1 }; const char *dev = eq("VOZ_MIC", "/dev/snd/pcmC0D22c");
    di("detector de «%s»: %zu entradas, umbral %d/255 en %d pasos", det.nombre, det.paso, det.umbral, det.tam);
    di("en marcha, %s", *clave ? "con clave" : "SIN CLAVE: solo detecta");
    int16_t s[MIC_PERIODO]; double mira = 0; di_claves();
    while (!basta) {
        double t = ahora();
        if (t >= mira) { mira = t + .25; int m = hay_hw ? mudo : silencio_leer(); if (m != mudo || m != mudo_dicho) { mudo = mudo_dicho = m; di("micrófonos %s", m == 1 ? "cortados por el botón: no se escucha" : m == 0 ? "activos" : "en estado desconocido"); }
            if (mudo == 1) { if (estado != ESCUCHA) cuelga("botón de silencio"); if (mic.fd >= 0) mic_cerrar(&mic); t_mudo = t; } }
        if (mudo != 1 && mic.fd < 0 && t - t_mudo > .5) {
            if (hay_hw) { if (mudo == 0 && (!t_pide_mic || t - t_pide_mic > 5)) { t_pide_mic = t; a_hw("micro"); } }   /* sin saber el estado del botón no se pide */
            else if (mic_abrir(&mic, dev)) { di("no se pudo abrir el micrófono; se reintenta en 5 s"); t_mudo = t + 4.5; } else detector_reinicia(); }
        struct pollfd q[3] = { { HW, POLLIN, 0 }, { mic.fd, POLLIN, 0 }, { ws ? ws_fd(ws) : -1, (short)(POLLIN | (ws && ws_quiere_escribir(ws) ? POLLOUT : 0)), 0 } };
        int espera = mic.fd >= 0 && mic.leidas >= 0 ? 10 : 100; if (poll(q, 3, espera) < 0 && errno != EINTR) break;
        if (q[0].revents & POLLIN) { static char m[6100]; int fd; ssize_t k = de_hw(m, sizeof m, &fd); if (k == 0) break; if (k > 0) { int v;
            if (!strcmp(m, "micro") && fd >= 0) { t_pide_mic = 0; if (mudo == 1 || mic.fd >= 0) close(fd); else if (mic_desde(&mic, fd)) { di("el micrófono no admite el formato"); t_mudo = t + 30; } else { a_hw("micro listo"); detector_reinicia(); espera_mic = 0; di("micrófono abierto"); } fd = -1; }
            else if (!strcmp(m, "altavoz") && fd >= 0) { t_pide_alt = 0; if (alt.fd >= 0 || cola_fin == cola_ini) { close(fd); a_hw("altavoz 0"); } else { alt_desde(&alt, fd); t_espera_alt = 0; } fd = -1; }
            else if (!strcmp(m, "micro no")) { if (espera_mic < 60) espera_mic = espera_mic ? espera_mic * 2 : 10; t_mudo = t + espera_mic; t_pide_mic = 0; } /* no hay micrófono: se pregunta cada vez menos */
            else if (!strcmp(m, "altavoz no")) { t_pide_alt = 0; t_otra_alt = t + .3; }   /* lo usa una alarma o un sonido: se reintenta */
            else if (!strcmp(m, "activar")) {
                if (estado == ESCUCHA && mudo == 0 && mic.fd >= 0 && *clave &&
                    (!t_ceros || t - t_ceros < 1 || mic.archivo)) { di("activación táctil"); llama(); }
                else if (estado == ESCUCHA) di("activación táctil ignorada (%s)", mudo != 0 ? "silencio" : mic.fd < 0 ? "sin micrófono" : !*clave ? "sin clave" : "micrófono en ceros");
            }
            else if (!strncmp(m, "calla", 5)) { cuelga("alarma o temporizador"); a_hw("callada"); }
            else if (*m == '{') {
                Json *j = json_parse(m);
                const Json *w = json_get(j, "weather");
                clima_local[0] = 0;
                if (json_bool(w, "ok", 0))
                    snprintf(clima_local, sizeof clima_local, "%s: %.1f °C, %.80s, máxima %.1f °C, mínima %.1f °C, humedad %.0f%%, viento %.1f km/h.",
                        json_bool(w, "viejo", 0) || json_bool(w, "sinred", 0) ? "Datos guardados, advierte que pueden estar desactualizados" : "Clima local",
                        json_num(w, "temp", 0), json_str(w, "desc", ""), json_num(w, "hi", 0),
                        json_num(w, "lo", 0), json_num(w, "humidity", 0), json_num(w, "wind", 0));
                json_free(j);
            }
            else if (!strncmp(m, "aparatos {", 10)) aparatos_leer(m + 9);
            else if (!strncmp(m, "resultado {", 11)) aparato_resultado(m + 10);
            else if (!strncmp(m, "ajustes {", 9)) { ajustes(m + 8); if (aj_eco <= 0) eco_max = aj_eco ? 32768 * pow(10, aj_eco / 20.) : 1e9; }
            else if (!strncmp(m, "clave ", 6)) { clave_nueva(IA_GEMINI, m + 6); explicit_bzero(m, sizeof m); }
            else if (!strncmp(m, "clave-openai ", 13)) { clave_nueva(IA_OPENAI, m + 13); explicit_bzero(m, sizeof m); }
            else if (!strcmp(m, "musica 1") || !strcmp(m, "musica 0")) musica_si = m[7] == '1';
            else if (sscanf(m, "volumen %d", &v) == 1 && v >= 0 && v <= 100) volumen = v;
            else if (sscanf(m, "silencio %d", &v) == 1) { mudo = v ? 1 : 0; mira = 0; }
            if (fd >= 0) close(fd); } }
        if (q[0].revents & (POLLHUP | POLLERR)) break;
        static int ceros_dicho;
        while (mic.fd >= 0) { int r = mic_leer(&mic, s, canal, gan); if (r < 0) { di("micrófono: %s", strerror(errno)); mic_cerrar(&mic); break; } if (!r) break;
            int ceros = 1; for (int i = 0; i < MIC_PERIODO && ceros; i++) ceros = !s[i]; if (!ceros) { t_ceros = 0; if (ceros_dicho) { ceros_dicho = 0; di("el micrófono vuelve a entregar señal"); } } else if (!t_ceros) t_ceros = t;
            if (t_ceros && t - t_ceros > 1 && !mic.archivo) { if (!ceros_dicho) { ceros_dicho = 1; di("el micrófono solo da ceros"); } if (estado != ESCUCHA) cuelga("el micrófono solo da ceros (¿botón de silencio?)"); continue; }
            if (mic.eco > eco_max) t_eco = t + .4;   /* el altavoz suena: lo que oiga el detector puede ser la propia Rory */
            if (estado == ESCUCHA) { int w = detector(s, MIC_PERIODO); if (w && t < t_eco && !musica_si) { if (t >= refractario) di("«%s» mientras sonaba el altavoz: no se atiende", det.nombre); refractario = t + 1; }
                else if (w && t >= refractario) { di("«%s»", det.nombre); if (*clave) llama(); else { di("sin clave: no hay con quién hablar"); refractario = t + 3; } } }
            else if (estado == CONECTA) { if (nprevio + MIC_PERIODO <= PREVIO) { memcpy(previo + nprevio, s, sizeof s); nprevio += MIC_PERIODO; } }
            else if (!entrada_cerrada && !hablando()) { memcpy(envio + nenvio, s, sizeof s); nenvio += MIC_PERIODO; if (nenvio + MIC_PERIODO > ENVIO) { manda_audio(envio, nenvio); nenvio = 0; } }
        }
        if (ws) { int st = ws_avanza(ws); char *m; size_t k;
            if (st == WS_ABIERTO && estado == CONECTA && !setup_enviado) { setup_enviado = 1; manda_setup(); }
            while (ws && ws_mensaje(ws, &m, &k)) mensaje(m);
            if (ws && st == WS_CERRADO) { di("conexión: %s", ws_error(ws)); if (!turno_fin) problema(ws_error(ws)); cuelga("se cortó"); } }
        if (estado == CONECTA && ahora() - t_estado > 10) { problema("El servidor de la IA no contestó en 10 segundos."); cuelga("el servidor no contestó en 10 s"); }
        if (oa_oye && t_actividad >= 0) ultima_voz = ahora(); /* OpenAI transcribe al final: mientras se oiga voz, no hay silencio */
        if (estado == CONVERSA && !entrada_cerrada && charla && ahora() - ultima_voz >= 5) cuelga("cinco segundos sin voz");
        if (estado == CONVERSA && !entrada_cerrada && ahora() - inicio_turno >= (charla ? 30 : aj_oido ? aj_oido : atof(eq("VOZ_OIDO", "10")))) { /* una petición larga se contesta con lo oído hasta aquí; el micrófono ya no sale del Echo */
            entrada_cerrada = 1; t_actividad = ahora(); di("tope de escucha: se cierra el micrófono");
            Buf fin = { 0 }; oa_oye = 0;
            if (ia == IA_OPENAI) { buf_f(&fin, "{\"type\":\"input_audio_buffer.commit\"}"); manda(&fin); buf_f(&fin, "{\"type\":\"response.create\"}"); }
            else buf_f(&fin, "{\"realtimeInput\":{\"audioStreamEnd\":true}}");
            manda(&fin);
        }
        if (estado == CONVERSA && ahora() - t_estado > 14 * 60) cuelga("límite de sesión");
        if (estado == CONVERSA && !hablando() && !ped_hay()) { /* con una orden sin confirmar no se cuelga: falta decir cómo quedó */
            if (turno_fin && charla && ws && t_actividad >= 0) {
                entrada_cerrada = turno_fin = 0;
                nenvio = 0;
                ultima_voz = inicio_turno = t_actividad = ahora();
                a_hw("voz 1");
            } else if (turno_fin) cuelga("fin de respuesta");
            else if (t_actividad < 0 || (entrada_cerrada && ahora() - t_actividad > (aj_espera ? aj_espera : atof(eq("VOZ_ESPERA", "8"))))) cuelga(t_actividad < 0 ? "despedida" : "silencio");
        }
        static int anterior = -1;
        static double refresco;
        int fase = mudo != 0 || mic.fd < 0 || !*clave || (t_ceros && t - t_ceros >= 1 && !mic.archivo) ? 0 :
                   estado == ESCUCHA ? 1 : entrada_cerrada ? 3 : 2;
        if (fase != anterior || t >= refresco) {
            a_hw(fase == 1 ? "fase 1" : fase == 2 ? "fase 2" : fase == 3 ? "fase 3" : "fase 0");
            anterior = fase; refresco = t + 2;
        }
        if (estado == ESCUCHA) t_actividad = 0; else aparatos_paso(ahora());
        voz_local(); altavoz();
    }
    cuelga("apagado"); mic_cerrar(&mic); explicit_bzero(claves, sizeof claves); return 0;
}
