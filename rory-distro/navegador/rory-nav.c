/* rory-nav: YouTube como si fuera una aplicación más del Echo. Una sola ventana de WebKitGTK, sin barras ni pestañas.
 *
 * Lo lanza rory-hw con su propio usuario (207) solo cuando se abre, y lo cierra al dejar de usarlo. No ve la pantalla ni el táctil:
 * dibuja en un X en memoria (Xvfb) que rory-shell copia, y los toques le llegan por el socket 3. El video no pasa por la página:
 * va por libgstrory.so (ver gstrory.c). Solo se puede navegar por YouTube y por la cuenta de Google. */
#define _GNU_SOURCE
#include "nav.h"
#include <errno.h>
#include <fcntl.h>
#include <glib-unix.h>
#include <gtk/gtk.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <webkit2/webkit2.h>
enum { HW = 3 };
#define INICIO "https://m.youtube.com/"
static WebKitWebView *W; static GtkWidget *ven; static NavVideo *V; static const char *run; static int caidas, listo, callado; static pid_t xvfb;
static int reg = 2; /* el registro del sistema; lo que digan las bibliotecas no va ahí */
static void di(const char *f, ...) { va_list a; char b[300]; va_start(a, f); vsnprintf(b, sizeof b, f, a); va_end(a); dprintf(reg, "nav: %s\n", b); }
static void decir(const char *m) { if (send(HW, m, strlen(m), MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {} }
static void sitio(int x, int y, int w, int h) { if (V) { atomic_store(&V->sitio[0], (uint32_t)x); atomic_store(&V->sitio[1], (uint32_t)y); atomic_store(&V->sitio[2], (uint32_t)w); atomic_store(&V->sitio[3], (uint32_t)h); } }

/* ---------- a dónde se puede ir ---------- */
static int cabe(const char *u) {
    static const char *const S[] = { "youtube.com", "youtu.be", "youtube-nocookie.com", "accounts.google.com", "consent.google.com", "accounts.google.com.mx", "myaccount.google.com" };
    GUri *g = g_uri_parse(u, G_URI_FLAGS_PARSE_RELAXED, NULL); int si = 0; if (!g) return 0;
    const char *h = g_uri_get_host(g), *e = g_uri_get_scheme(g);
    if (h && !strcmp(e, "https")) for (size_t i = 0; i < G_N_ELEMENTS(S); i++) { size_t a = strlen(h), b = strlen(S[i]); if (a >= b && !g_ascii_strcasecmp(h + a - b, S[i]) && (a == b || h[a - b - 1] == '.')) si = 1; }
    g_uri_unref(g); return si;
}
static gboolean decide(WebKitWebView *v, WebKitPolicyDecision *d, WebKitPolicyDecisionType t, gpointer x) {
    (void)x; if (t == WEBKIT_POLICY_DECISION_TYPE_RESPONSE) return FALSE;
    WebKitNavigationAction *a = webkit_navigation_policy_decision_get_navigation_action(WEBKIT_NAVIGATION_POLICY_DECISION(d)); const char *u = webkit_uri_request_get_uri(webkit_navigation_action_get_request(a)); int ok = cabe(u);
    if (t == WEBKIT_POLICY_DECISION_TYPE_NEW_WINDOW_ACTION) { if (ok) webkit_web_view_load_uri(v, u); webkit_policy_decision_ignore(d); return TRUE; }
    if (ok || !strcmp(u, "about:blank") || webkit_navigation_action_get_frame_name(a)) return FALSE;
    if (!webkit_navigation_action_is_user_gesture(a) && webkit_web_view_get_uri(v) && strcmp(webkit_web_view_get_uri(v), u)) return FALSE; /* un marco de la propia página: la dirección principal no cambia */
    webkit_policy_decision_ignore(d); return TRUE;
}
static void cambio_uri(GObject *o, GParamSpec *p, gpointer x) { (void)p; (void)x; const char *u = webkit_web_view_get_uri(WEBKIT_WEB_VIEW(o)); if (u && *u && strcmp(u, "about:blank") && !cabe(u)) { di("fuera de YouTube: se vuelve al inicio"); webkit_web_view_load_uri(W, INICIO); } } /* el hueco no se toca aquí: YouTube cambia la dirección sin cargar otra página, y el video se quedaría en negro */
static gboolean permiso(WebKitWebView *v, WebKitPermissionRequest *r, gpointer x) { (void)v; (void)x; webkit_permission_request_deny(r); return TRUE; }
static gboolean sin_menu(WebKitWebView *v, WebKitContextMenu *m, GdkEvent *e, WebKitHitTestResult *h, gpointer x) { (void)v; (void)m; (void)e; (void)h; (void)x; return TRUE; }
static void descarga(WebKitWebContext *c, WebKitDownload *d, gpointer x) { (void)c; (void)x; webkit_download_cancel(d); }
static void cayo(WebKitWebView *v, WebKitWebProcessTerminationReason q, gpointer x) { (void)x; sitio(0, 0, 0, 0); di("la página se cerró (%s)", q == WEBKIT_WEB_PROCESS_EXCEEDED_MEMORY_LIMIT ? "memoria" : "fallo"); if (++caidas > 3) { decir("cierra"); gtk_main_quit(); } else webkit_web_view_load_uri(v, INICIO); }
static void js(const char *s) { webkit_web_view_evaluate_javascript(W, s, -1, NULL, NULL, NULL, NULL, NULL); }
static void carga(WebKitWebView *v, WebKitLoadEvent e, gpointer x) { (void)v; (void)x; if (e == WEBKIT_LOAD_COMMITTED) sitio(0, 0, 0, 0); if (e == WEBKIT_LOAD_COMMITTED && !listo) { listo = 1; decir("listo"); } if (callado && e >= WEBKIT_LOAD_COMMITTED) js("window.roryCalla&&roryCalla(true)"); }
static gboolean falla(WebKitWebView *v, WebKitLoadEvent e, char *u, GError *g, gpointer x) {
    (void)e; (void)u; (void)x; if (g_error_matches(g, WEBKIT_NETWORK_ERROR, WEBKIT_NETWORK_ERROR_CANCELLED) || g_error_matches(g, WEBKIT_POLICY_ERROR, WEBKIT_POLICY_ERROR_FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE)) return TRUE;
    di("no cargó: %s", g->message); webkit_web_view_load_alternate_html(v, "<body style='background:#0f0f0f;color:#fff;font:22px sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;margin:0'><p>YouTube no carga. Revisa el Wi-Fi.</p><a href='" INICIO "' style='color:#fff;background:#c00;border-radius:24px;padding:12px 28px;text-decoration:none'>Reintentar</a>", INICIO, NULL); return TRUE;
}
/* Cómo va el video, para verlo desde la Dell en /api/estado: ms hasta empezar, fotogramas por segundo, tardíos y paradas. Ni títulos ni direcciones. */
static void medida(int esperas) {
    static uint32_t n, tarde; static gint64 t; static int ms; gint64 ya = g_get_monotonic_time(); char b[100]; if (!V) return;
    uint32_t a = atomic_load(&V->n), z = atomic_load(&V->tarde); if (esperas < 0) ms = -esperas;
    else if (t && ya - t > 2000000 && ya - t < 9000000) { snprintf(b, sizeof b, "medida %d %d %d %d", ms, (int)((gint64)(a - n) * 10000000 / (ya - t)), (int)((gint64)(z - tarde) * 10000000 / (ya - t)), esperas); decir(b); }
    n = a; tarde = z; t = ya;
}
static void mensaje(WebKitUserContentManager *m, WebKitJavascriptResult *r, gpointer x) {
    (void)m; (void)x; char *s = jsc_value_to_string(webkit_javascript_result_get_js_value(r)); int a, b, c, d;
    if (!strcmp(s, "cierra")) decir("cierra"); else if (sscanf(s, "sitio %d %d %d %d", &a, &b, &c, &d) == 4 && abs(a) < 4000 && abs(b) < 4000 && c >= 0 && d >= 0 && c < 4000 && d < 4000) sitio(a, b, c, d);
    else if (sscanf(s, "empieza %d", &a) == 1 && a > 0 && a < 600000) medida(-a); else if (sscanf(s, "sigue %d", &a) == 1 && a >= 0 && a < 10000) medida(a);
    g_free(s);
}

/* ---------- órdenes de rory-hw ---------- */
static void toque(int t, double x, double y) { /* un dedo, como lo daría una pantalla táctil: WebKit pone el clic, el arrastre y la inercia */
    static const GdkEventType T[] = { GDK_TOUCH_BEGIN, GDK_TOUCH_UPDATE, GDK_TOUCH_END, GDK_TOUCH_CANCEL }; static int abajo; static guint32 sec = 1;
    if (t < 0 || t > 3 || (t && !abajo)) return;
    if (!t) sec++;
    abajo = t < 2;
    GdkWindow *g = gtk_widget_get_window(GTK_WIDGET(W)); if (!g) return;
    GdkDevice *p = gdk_seat_get_pointer(gdk_display_get_default_seat(gdk_display_get_default())); GdkEvent *e = gdk_event_new(T[t]);
    e->touch.window = g_object_ref(g); e->touch.send_event = FALSE; e->touch.time = (guint32)(g_get_monotonic_time() / 1000); e->touch.x = e->touch.x_root = x; e->touch.y = e->touch.y_root = y; e->touch.state = t == 1 || t == 2 ? GDK_BUTTON1_MASK : 0; e->touch.sequence = GUINT_TO_POINTER(sec); e->touch.emulating_pointer = TRUE;
    gdk_event_set_device(e, p); gdk_event_set_source_device(e, p); gtk_main_do_event(e); gdk_event_free(e);
}
/* El panel avisa más veces de las que se puede dibujar: de los movimientos seguidos solo pasa el último, uno cada 14 ms. Empezar y soltar nunca esperan. */
static struct { int hay, x, y; guint reloj; gint64 t; } D;
static void dedo_ya(void) { if (D.reloj) g_source_remove(D.reloj); D.reloj = 0; if (D.hay) { D.hay = 0; D.t = g_get_monotonic_time(); toque(1, D.x, D.y); } }
static gboolean dedo_luego(gpointer x) { (void)x; D.reloj = 0; dedo_ya(); return G_SOURCE_REMOVE; }
static void dedo(int t, int x, int y) {
    if (t != 1) { dedo_ya(); D.t = 0; toque(t, x, y); return; }
    D.hay = 1; D.x = x; D.y = y; gint64 falta = 14000 - (g_get_monotonic_time() - D.t);
    if (falta <= 0) dedo_ya(); else if (!D.reloj) D.reloj = g_timeout_add((guint)(falta / 1000) + 1, dedo_luego, NULL);
}
static void pintada(GdkFrameClock *c, gpointer x) { (void)c; (void)x; gdk_display_sync(gdk_display_get_default()); if (V) atomic_fetch_add(&V->pagina, 1); } /* ya está en la memoria de Xvfb: rory-shell la enseña */
static void busca(const char *q) { char *e = g_uri_escape_string(q, NULL, FALSE), *u = g_strdup_printf(INICIO "results?search_query=%s&rory=1", e); webkit_web_view_load_uri(W, u); g_free(u); g_free(e); }
static void pide(const char *m) { /* de la voz: {"accion":"youtube|pausar|seguir","busca":"…"} */
    JSCContext *c = jsc_context_new(); JSCValue *v = jsc_value_new_from_json(c, m); if (v && jsc_value_is_object(v)) {
        JSCValue *a = jsc_value_object_get_property(v, "accion"), *b = jsc_value_object_get_property(v, "busca"); char *x = jsc_value_to_string(a), *q = jsc_value_is_string(b) ? jsc_value_to_string(b) : g_strdup("");
        if (!strcmp(x, "youtube")) { if (*q) busca(q); else js("window.roryCalla&&roryCalla(false)"); } else if (!strcmp(x, "pausar")) js("window.roryMando&&roryMando(false)"); else if (!strcmp(x, "seguir")) js("window.roryMando&&roryMando(true)");
        g_free(x); g_free(q); g_object_unref(a); g_object_unref(b);
    }
    if (v) g_object_unref(v);
    g_object_unref(c);
}
static gboolean de_hw(gint fd, GIOCondition c, gpointer x) {
    char m[1024]; ssize_t n; int t, a, b; (void)c; (void)x;
    while ((n = recv(fd, m, sizeof m - 1, MSG_DONTWAIT)) > 0) {
        m[n] = 0;
        if (!strcmp(m, "fin")) gtk_main_quit();
        else if (sscanf(m, "toque %d %d %d", &t, &a, &b) == 3) dedo(t, a, b);
        else if (!strncmp(m, "busca ", 6) && g_utf8_validate(m + 6, -1, NULL)) busca(m + 6);
        else if (!strncmp(m, "musica {", 8)) { callado &= ~4; pide(m + 7); }
        else if (!strcmp(m, "atras")) { if (webkit_web_view_can_go_back(W)) webkit_web_view_go_back(W); else decir("cierra"); }
        else if (!strcmp(m, "pausar")) js("window.roryMando&&roryMando(false)");
        else { /* motivos para callar: se sigue cuando no queda ninguno */
            static const struct { const char *m; int b, si; } M[] = { { "voz 1", 1, 1 }, { "voz 0", 1, 0 }, { "alarma 1", 2, 1 }, { "alarma 0", 2, 0 }, { "pausa", 4, 1 }, { "sigue", 4, 0 } }; int antes = callado;
            for (size_t i = 0; i < G_N_ELEMENTS(M); i++) if (!strcmp(m, M[i].m)) callado = M[i].si ? callado | M[i].b : callado & ~M[i].b;
            if (!antes != !callado) js(callado ? "window.roryCalla&&roryCalla(true)" : "window.roryCalla&&roryCalla(false)");
        }
    }
    if (!n || (n < 0 && errno != EAGAIN && errno != EINTR)) { gtk_main_quit(); return G_SOURCE_REMOVE; }
    return G_SOURCE_CONTINUE;
}
static gboolean para(gpointer x) { (void)x; gtk_main_quit(); return G_SOURCE_REMOVE; }

static int pantalla(void) { /* Xvfb y el archivo del video, legibles para rory-shell (el grupo de la carpeta) */
    char f[200], t[200]; struct stat s; snprintf(f, sizeof f, "%s/Xvfb_screen0", run); unlink(f); unlink("/tmp/.X7-lock"); pid_t yo = getpid();
    if (!(xvfb = fork())) { prctl(PR_SET_PDEATHSIG, SIGKILL); if (getppid() != yo) _exit(1); close(HW); execl("/usr/bin/Xvfb", "Xvfb", ":7", "-screen", "0", "960x480x24", "-fbdir", run, "-nolisten", "tcp", "-noreset", "-nocursor", "-extension", "GLX", (char *)NULL); _exit(127); }
    snprintf(t, sizeof t, "/tmp/.X11-unix/X7"); for (int i = 0; i < 200 && (stat(t, &s) || stat(f, &s) || s.st_size < NAV_W * NAV_H * 4); i++) { if (waitpid(xvfb, NULL, WNOHANG)) return -1; usleep(50000); }
    if (chmod(f, 0640)) return -1;
    snprintf(f, sizeof f, "%s/video", run); unlink(f); int fd = open(f, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0640); if (fd < 0 || fchmod(fd, 0640) || ftruncate(fd, sizeof *V)) return -1;
    void *p = mmap(NULL, sizeof *V, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0); close(fd); if (p == MAP_FAILED) return -1;
    V = p; setenv("RORY_VIDEO", f, 1); return 0;
}
int main(int c, char **a) {
    const char *casa = getenv("RORY_CASA"); run = getenv("NAV_RUN") ? getenv("NAV_RUN") : "/run/rory/nav"; if (!casa) return 2;
    if (!getenv("NAV_DEPURA")) { int nul = open("/dev/null", O_WRONLY | O_CLOEXEC); reg = fcntl(2, F_DUPFD_CLOEXEC, 10); if (nul >= 0) dup2(nul, 2); }
    umask(027); signal(SIGPIPE, SIG_IGN); fcntl(HW, F_SETFD, FD_CLOEXEC); if (pantalla()) { di("sin pantalla: %s", strerror(errno)); return 1; }
    umask(077); char b[260]; snprintf(b, sizeof b, "%s/x", run); mkdir(b, 0700); setenv("XDG_RUNTIME_DIR", b, 1); setenv("HOME", casa, 1); setenv("TMPDIR", b, 1);
    setenv("DISPLAY", ":7", 1); setenv("GDK_BACKEND", "x11", 1); setenv("NO_AT_BRIDGE", "1", 1); setenv("GTK_A11Y", "none", 1); setenv("GIO_USE_VFS", "local", 1); setenv("GSETTINGS_BACKEND", "memory", 1); setenv("LANG", "es_MX.UTF-8", 1);
    setenv("WEBKIT_DISABLE_COMPOSITING_MODE", "1", 1); setenv("JSC_forceRAMSize", "402653184", 1); setenv("JSC_useDFGJIT", "0", 1); setenv("JSC_thresholdForJITAfterWarmUp", "2000", 1); setenv("JSC_thresholdForJITSoon", "400", 1); /* en estos núcleos, optimizar a fondo la página cuesta más de lo que ahorra: del toque a la imagen, un 20 % menos */ setenv("GIGACAGE_ENABLED", "0", 1); /* en 64 bits aparta decenas de GB de direcciones, y el núcleo del Echo tiene pocas */ setenv("GST_PLUGIN_SYSTEM_PATH_1_0", "/usr/lib/gstreamer-1.0", 0); { char q[300]; snprintf(q, sizeof q, "%s/gst.bin", casa); setenv("GST_REGISTRY_1_0", q, 0); } setenv("GST_REGISTRY_FORK", "no", 1);
    if (!gtk_init_check(&c, &a)) { di("GTK no arrancó"); return 1; }
    char d[300], k[300]; snprintf(d, sizeof d, "%s/datos", casa); snprintf(k, sizeof k, "%s/cache", casa);
    WebKitWebsiteDataManager *m = webkit_website_data_manager_new("base-data-directory", d, "base-cache-directory", k, NULL); WebKitMemoryPressureSettings *p = webkit_memory_pressure_settings_new();
    webkit_memory_pressure_settings_set_memory_limit(p, 380); webkit_memory_pressure_settings_set_kill_threshold(p, 0); webkit_memory_pressure_settings_set_poll_interval(p, 10);
    webkit_memory_pressure_settings_set_strict_threshold(p, .85); webkit_memory_pressure_settings_set_conservative_threshold(p, .7); /* de fábrica empieza en 125 MB, menos de lo que ocupa YouTube: vaciaba sus cachés y lo ya compilado sin parar */
    WebKitWebContext *x = g_object_new(WEBKIT_TYPE_WEB_CONTEXT, "website-data-manager", m, "memory-pressure-settings", p, NULL); webkit_web_context_set_cache_model(x, WEBKIT_CACHE_MODEL_DOCUMENT_BROWSER); g_signal_connect(x, "download-started", G_CALLBACK(descarga), NULL);
    const char *idi[] = { "es-MX", "es", NULL }; webkit_web_context_set_preferred_languages(x, idi);
    snprintf(b, sizeof b, "%s/galletas.sqlite", casa); WebKitCookieManager *g = webkit_web_context_get_cookie_manager(x); webkit_cookie_manager_set_persistent_storage(g, b, WEBKIT_COOKIE_PERSISTENT_STORAGE_SQLITE); webkit_cookie_manager_set_accept_policy(g, WEBKIT_COOKIE_POLICY_ACCEPT_NO_THIRD_PARTY);
    WebKitSettings *s = webkit_settings_new(); webkit_settings_set_hardware_acceleration_policy(s, WEBKIT_HARDWARE_ACCELERATION_POLICY_NEVER); webkit_settings_set_enable_webgl(s, FALSE); webkit_settings_set_media_playback_requires_user_gesture(s, FALSE); webkit_settings_set_enable_back_forward_navigation_gestures(s, FALSE); webkit_settings_set_enable_page_cache(s, FALSE); webkit_settings_set_enable_webrtc(s, FALSE); webkit_settings_set_enable_media_stream(s, FALSE); webkit_settings_set_enable_smooth_scrolling(s, FALSE); webkit_settings_set_enable_dns_prefetching(s, TRUE);
    webkit_settings_set_user_agent(s, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.3 Mobile/15E148 Safari/604.1"); /* la versión móvil, que es la táctil; el motor es el de Safari */
    WebKitUserContentManager *u = webkit_user_content_manager_new(); char *guion = NULL; const char *pg = getenv("NAV_PAGINA") ? getenv("NAV_PAGINA") : "/usr/share/rory/nav/pagina.js";
    if (!g_file_get_contents(pg, &guion, NULL, NULL)) { di("falta pagina.js"); return 1; }
    static const char *const donde[] = { "https://*.youtube.com/*", "https://youtube.com/*", "https://accounts.google.com/*", "https://consent.google.com/*", NULL }; webkit_user_content_manager_add_script(u, webkit_user_script_new(guion, WEBKIT_USER_CONTENT_INJECT_ALL_FRAMES, WEBKIT_USER_SCRIPT_INJECT_AT_DOCUMENT_START, donde, NULL)); g_free(guion);
    g_signal_connect(u, "script-message-received::rory", G_CALLBACK(mensaje), NULL); webkit_user_content_manager_register_script_message_handler(u, "rory");
    W = WEBKIT_WEB_VIEW(g_object_new(WEBKIT_TYPE_WEB_VIEW, "web-context", x, "settings", s, "user-content-manager", u, "website-policies", webkit_website_policies_new_with_policies("autoplay", WEBKIT_AUTOPLAY_ALLOW, NULL), NULL));
    GdkRGBA negro = { .06, .06, .06, 1 }; webkit_web_view_set_background_color(W, &negro);
    g_signal_connect(W, "decide-policy", G_CALLBACK(decide), NULL); g_signal_connect(W, "notify::uri", G_CALLBACK(cambio_uri), NULL); g_signal_connect(W, "context-menu", G_CALLBACK(sin_menu), NULL); g_signal_connect(W, "permission-request", G_CALLBACK(permiso), NULL); g_signal_connect(W, "web-process-terminated", G_CALLBACK(cayo), NULL); g_signal_connect(W, "load-changed", G_CALLBACK(carga), NULL); g_signal_connect(W, "load-failed", G_CALLBACK(falla), NULL);
    ven = gtk_window_new(GTK_WINDOW_POPUP); gtk_window_set_default_size(GTK_WINDOW(ven), NAV_W, NAV_H); gtk_container_add(GTK_CONTAINER(ven), GTK_WIDGET(W)); gtk_window_move(GTK_WINDOW(ven), 0, 0); gtk_drag_dest_unset(GTK_WIDGET(W)); gtk_widget_show_all(ven); gtk_widget_grab_focus(GTK_WIDGET(W)); g_signal_connect(gtk_widget_get_frame_clock(ven), "after-paint", G_CALLBACK(pintada), NULL);
    g_unix_fd_add(HW, G_IO_IN | G_IO_HUP, de_hw, NULL); g_unix_signal_add(SIGTERM, para, NULL);
    if (c > 1) webkit_web_view_load_uri(W, a[1]); else webkit_web_view_load_uri(W, INICIO);
    gtk_main(); gtk_widget_destroy(ven); for (int i = 0; i < 40; i++) { while (gtk_events_pending()) gtk_main_iteration(); usleep(10000); } /* que las galletas lleguen al disco */
    if (xvfb > 0) kill(xvfb, SIGTERM);
    return 0;
}
