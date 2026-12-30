/* Complemento de GStreamer para el navegador de Rory Home OS (rory-nav).
 *  roryh264: decodifica H.264 y enseña cada fotograma a su hora en un archivo compartido (RORY_VIDEO) que rory-shell pinta directamente;
 *            a WebKit le pasa solo una miniatura, porque sin tarjeta gráfica pintar el video en la página cuesta más que decodificarlo.
 *  roryson:  entrega el sonido (48 kHz, estéreo, S16) a rory-musica por el socket RORY_SONIDO, al ritmo del altavoz. */
#define _GNU_SOURCE
#include "nav.h"
#include <errno.h>
#include <fcntl.h>
#include <gst/audio/gstaudiosink.h>
#include <gst/video/video.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <termios.h>
#include <unistd.h>
#define PACKAGE "rory"

/* ---------- fotogramas ---------- */
static NavVideo *V;
static NavVideo *video(void) {
    static gsize una; if (g_once_init_enter(&una)) {
        const char *r = getenv("RORY_VIDEO"); int fd = r ? open(r, O_RDWR | O_CLOEXEC | O_NOFOLLOW) : -1;
        if (fd >= 0) { void *p = mmap(NULL, sizeof(NavVideo), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0); if (p != MAP_FAILED) V = p; close(fd); }
        if (!V) g_printerr("rory-nav: sin archivo de video\n");
        g_once_init_leave(&una, 1);
    }
    return V;
}
static void publica(GstBuffer *b, GstVideoInfo *i) {
    NavVideo *v = video(); GstVideoFrame f; if (!v || !gst_video_frame_map(&f, i, b, GST_MAP_READ)) return;
    int w = GST_VIDEO_FRAME_WIDTH(&f), h = GST_VIDEO_FRAME_HEIGHT(&f);
    if (w > 0 && h > 0 && w <= NAV_VW && h <= NAV_VH) {
        unsigned n = atomic_load(&v->n) + 1; NavFoto *o = &v->f[n % NAV_FOTOS]; o->w = w; o->h = h;
        for (int p = 0; p < 3; p++) { int pw = p ? (w + 1) / 2 : w, ph = p ? (h + 1) / 2 : h, st = p ? NAV_VW / 2 : NAV_VW; guint8 *d = p == 0 ? o->y : p == 1 ? o->u : o->v, *q = GST_VIDEO_FRAME_COMP_DATA(&f, p); for (int k = 0; k < ph; k++) memcpy(d + k * st, q + k * GST_VIDEO_FRAME_COMP_STRIDE(&f, p), (size_t)pw); }
        atomic_store(&v->n, n);
    }
    gst_video_frame_unmap(&f);
}

/* ---------- decodificador ----------
 * Los fotogramas se apartan al salir del decodificador, sin frenar nada, y un hilo los enseña cuando los marca el reloj de la reproducción. */
enum { ESPERA = 16 };
typedef struct { GstBin b; GMutex m; GCond c; GThread *h; gboolean fin, uno, corta; GstSegment s; GstVideoInfo i; gboolean ci; GstClockTime mini; gdouble est; gint64 em; struct { GstBuffer *b; GstVideoInfo i; GstClockTime t; } q[ESPERA + 4]; int nq; } RoryVid; typedef struct { GstBinClass c; } RoryVidClass;
G_DEFINE_TYPE(RoryVid, rory_vid, GST_TYPE_BIN)
static GstStaticPadTemplate ts = GST_STATIC_PAD_TEMPLATE("sink", GST_PAD_SINK, GST_PAD_ALWAYS, GST_STATIC_CAPS("video/x-h264, stream-format=(string){ avc, byte-stream }, alignment=(string)au"));
static GstStaticPadTemplate to = GST_STATIC_PAD_TEMPLATE("src", GST_PAD_SRC, GST_PAD_ALWAYS, GST_STATIC_CAPS("video/x-raw"));
static void quita(RoryVid *s, int n) { for (int i = 0; i < n; i++) gst_buffer_unref(s->q[i].b); s->nq -= n; memmove(s->q, s->q + n, (size_t)s->nq * sizeof *s->q); g_cond_broadcast(&s->c); }
/* El reloj es el del sonido, y avanza a saltos: rory-musica recoge hasta 85 ms de una vez. Seguirlo tal cual hacía vencer dos o tres
 * fotogramas juntos y solo se veía el último. Se va con el reloj del sistema y se corrige poco a poco hacia el del sonido. */
static GstClockTime suave(RoryVid *s, GstClockTime ya) {
    gint64 m = g_get_monotonic_time(); gdouble p = s->est + (gdouble)(m - s->em) * 1000, e = (gdouble)ya - p, k = (gdouble)(m - s->em) / 1000000;
    if (!s->em || e > 2e8 || e < -2e8) s->est = (gdouble)ya; else s->est = p + e * (k > 1 ? 1 : k);
    s->em = m; return s->est > 0 ? (GstClockTime)s->est : 0;
}
static gpointer hilo(gpointer x) {
    RoryVid *s = x; g_mutex_lock(&s->m);
    while (!s->fin) {
        gint64 hasta = g_get_monotonic_time() + 200000; int k = -1;
        if (s->nq && s->uno) { k = 0; s->uno = FALSE; } /* el primero tras empezar o saltar se ve aunque esté en pausa */
        else if (s->nq && GST_STATE(s) == GST_STATE_PLAYING) {
            GstClock *r = gst_element_get_clock(GST_ELEMENT(s)); GstClockTime base = gst_element_get_base_time(GST_ELEMENT(s)), ya = r ? gst_clock_get_time(r) : GST_CLOCK_TIME_NONE; if (r) gst_object_unref(r);
            if (GST_CLOCK_TIME_IS_VALID(ya) && ya >= base) { ya = suave(s, ya - base); while (k + 1 < s->nq && s->q[k + 1].t <= ya) k++; if (k + 1 < s->nq) { gint64 d = (gint64)(s->q[k + 1].t - ya) / 1000; if (d < 200000) hasta = g_get_monotonic_time() + d + 500; } }
        }
        if (GST_STATE(s) != GST_STATE_PLAYING) s->em = 0; /* en pausa el reloj no cuenta */
        if (k > 0 && video()) atomic_fetch_add(&V->tarde, (unsigned)k);
        if (k >= 0) { GstBuffer *b = gst_buffer_ref(s->q[k].b); GstVideoInfo i = s->q[k].i; quita(s, k + 1); g_mutex_unlock(&s->m); publica(b, &i); gst_buffer_unref(b); g_mutex_lock(&s->m); continue; }
        g_cond_wait_until(&s->c, &s->m, hasta);
    }
    quita(s, s->nq); g_mutex_unlock(&s->m); return NULL;
}
static GstPadProbeReturn pasa(GstPad *p, GstPadProbeInfo *q, gpointer x) {
    RoryVid *s = x; GstPadProbeReturn sale = GST_PAD_PROBE_OK; (void)p; g_mutex_lock(&s->m);
    if (q->type & GST_PAD_PROBE_TYPE_BUFFER) {
        GstBuffer *b = GST_PAD_PROBE_INFO_BUFFER(q); GstClockTime t = GST_BUFFER_PTS(b);
        if (s->ci && GST_CLOCK_TIME_IS_VALID(t) && s->s.format == GST_FORMAT_TIME && GST_CLOCK_TIME_IS_VALID(t = gst_segment_to_running_time(&s->s, GST_FORMAT_TIME, t))) {
            /* llena: se espera a que el reloj saque uno, y así el decodificador no se adelanta; al saltar o cerrar se suelta */
            gboolean pausa; /* en pausa no se retiene ni se descarta: el reproductor necesita un cuadro para poder seguir, y él mismo frena los demás */
            while (!(pausa = GST_STATE(s) != GST_STATE_PLAYING) && s->nq >= ESPERA && !s->corta && !s->fin) g_cond_wait_until(&s->c, &s->m, g_get_monotonic_time() + 50000);
            if (s->nq == ESPERA + 4) quita(s, 1);
            if (s->corta || s->fin) { g_mutex_unlock(&s->m); return GST_PAD_PROBE_DROP; }
            s->q[s->nq].b = gst_buffer_ref(b); s->q[s->nq].i = s->i; s->q[s->nq++].t = t; g_cond_broadcast(&s->c);
            /* a la página le basta una miniatura por segundo: con cada una repinta todo el hueco, y eso costaba más que decodificar el video */
            if (!pausa && GST_CLOCK_TIME_IS_VALID(s->mini) && t >= s->mini && t - s->mini < GST_SECOND) sale = GST_PAD_PROBE_DROP; else s->mini = t;
        }
    } else if (q->type & (GST_PAD_PROBE_TYPE_EVENT_DOWNSTREAM | GST_PAD_PROBE_TYPE_EVENT_FLUSH)) {
        GstEvent *e = GST_PAD_PROBE_INFO_EVENT(q); GstCaps *c;
        if (GST_EVENT_TYPE(e) == GST_EVENT_SEGMENT) { gst_event_copy_segment(e, &s->s); s->mini = GST_CLOCK_TIME_NONE; }
        else if (GST_EVENT_TYPE(e) == GST_EVENT_CAPS) { gst_event_parse_caps(e, &c); s->ci = gst_video_info_from_caps(&s->i, c) && (GST_VIDEO_INFO_FORMAT(&s->i) == GST_VIDEO_FORMAT_I420 || GST_VIDEO_INFO_FORMAT(&s->i) == GST_VIDEO_FORMAT_YV12); }
        else if (GST_EVENT_TYPE(e) == GST_EVENT_FLUSH_START) { s->corta = TRUE; g_cond_broadcast(&s->c); }
        else if (GST_EVENT_TYPE(e) == GST_EVENT_FLUSH_STOP) { s->corta = FALSE; quita(s, s->nq); s->uno = TRUE; gst_segment_init(&s->s, GST_FORMAT_UNDEFINED); }
    }
    g_mutex_unlock(&s->m); return sale;
}
static GstStateChangeReturn rory_vid_cambia(GstElement *e, GstStateChange t) { /* al parar, primero se suelta a quien espere sitio en la cola */
    RoryVid *s = (RoryVid *)e; if (t == GST_STATE_CHANGE_PAUSED_TO_READY || t == GST_STATE_CHANGE_READY_TO_PAUSED) { g_mutex_lock(&s->m); s->corta = t == GST_STATE_CHANGE_PAUSED_TO_READY; quita(s, s->nq); if (!s->corta) { s->uno = TRUE; s->mini = GST_CLOCK_TIME_NONE; } g_mutex_unlock(&s->m); }
    return GST_ELEMENT_CLASS(rory_vid_parent_class)->change_state(e, t);
}
static void rory_vid_finalize(GObject *o) {
    RoryVid *s = (RoryVid *)o; g_mutex_lock(&s->m); s->fin = TRUE; g_cond_broadcast(&s->c); g_mutex_unlock(&s->m); if (s->h) g_thread_join(s->h);
    g_mutex_clear(&s->m); g_cond_clear(&s->c); G_OBJECT_CLASS(rory_vid_parent_class)->finalize(o);
}
static void rory_vid_class_init(RoryVidClass *k) {
    GstElementClass *e = GST_ELEMENT_CLASS(k); G_OBJECT_CLASS(k)->finalize = rory_vid_finalize; e->change_state = rory_vid_cambia; gst_element_class_add_static_pad_template(e, &ts); gst_element_class_add_static_pad_template(e, &to);
    gst_element_class_set_static_metadata(e, "H.264 para Rory", "Codec/Decoder/Video", "Decodifica y enseña fuera de la página", "Rory Home OS");
}
static void rory_vid_init(RoryVid *s) {
    const char *n[] = { "avdec_h264", "videorate", "videoscale", "capsfilter" }; enum { D, R, S, F, N }; GstElement *e[N];
    g_mutex_init(&s->m); g_cond_init(&s->c); s->uno = TRUE; s->mini = GST_CLOCK_TIME_NONE; gst_segment_init(&s->s, GST_FORMAT_UNDEFINED);
    for (int i = 0; i < N; i++) { if (!(e[i] = gst_element_factory_make(n[i], NULL))) { g_printerr("rory-nav: falta %s\n", n[i]); return; } gst_bin_add(GST_BIN(s), e[i]); }
    const char *f = getenv("RORY_FPS"); g_object_set(e[R], "drop-only", TRUE, "max-rate", f ? atoi(f) : 30, NULL);
    gst_util_set_object_arg(G_OBJECT(e[S]), "method", "nearest-neighbour"); g_object_set(e[S], "add-borders", FALSE, NULL);
    GstCaps *q = gst_caps_from_string("video/x-raw, width=(int)64, height=(int)36"); g_object_set(e[F], "caps", q, NULL); gst_caps_unref(q);
    if (!gst_element_link_many(e[D], e[R], e[S], e[F], NULL)) g_printerr("rory-nav: el decodificador no se pudo unir\n");
    GstPad *a = gst_element_get_static_pad(e[D], "sink"), *b = gst_element_get_static_pad(e[F], "src"), *r = gst_element_get_static_pad(e[R], "src");
    gst_pad_add_probe(r, GST_PAD_PROBE_TYPE_BUFFER | GST_PAD_PROBE_TYPE_EVENT_DOWNSTREAM | GST_PAD_PROBE_TYPE_EVENT_FLUSH, pasa, s, NULL); gst_object_unref(r);
    gst_element_add_pad(GST_ELEMENT(s), gst_ghost_pad_new_from_template("sink", a, gst_static_pad_template_get(&ts))); gst_element_add_pad(GST_ELEMENT(s), gst_ghost_pad_new_from_template("src", b, gst_static_pad_template_get(&to)));
    gst_object_unref(a); gst_object_unref(b); s->h = g_thread_new("rory-video", hilo, s);
}

/* ---------- sonido ---------- */
typedef struct { GstAudioSink b; int fd; gint64 toca, van; } RorySon; typedef struct { GstAudioSinkClass c; } RorySonClass;
G_DEFINE_TYPE(RorySon, rory_son, GST_TYPE_AUDIO_SINK)
static GstStaticPadTemplate tson = GST_STATIC_PAD_TEMPLATE("sink", GST_PAD_SINK, GST_PAD_ALWAYS, GST_STATIC_CAPS("audio/x-raw, format=(string)S16LE, layout=(string)interleaved, rate=(int)48000, channels=(int)2"));
static gboolean son_abre(GstAudioSink *a) { ((RorySon *)a)->fd = -1; return TRUE; }
static gboolean son_prepara(GstAudioSink *a, GstAudioRingBufferSpec *q) {
    RorySon *s = (RorySon *)a; q->segsize = 1024 * 4; q->segtotal = 8; const char *r = getenv("RORY_SONIDO"); struct sockaddr_un d = { .sun_family = AF_UNIX };
    s->toca = s->van = 0; if (r && strlen(r) < sizeof d.sun_path) {
        strcpy(d.sun_path, r); s->fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0); int t = 131072; /* con 16 KB solo cabía un trozo cada vez y el sonido pasaba a la mitad de velocidad, y el video con él: el adelanto lo limita son_escribe */ setsockopt(s->fd, SOL_SOCKET, SO_SNDBUF, &t, sizeof t);
        if (connect(s->fd, (void *)&d, sizeof d)) { g_printerr("rory-nav: sin altavoz: %s\n", strerror(errno)); close(s->fd); s->fd = -1; }
    }
    return TRUE; /* sin altavoz, el video sigue, mudo */
}
static gboolean son_suelta(GstAudioSink *a) { RorySon *s = (RorySon *)a; if (s->fd >= 0) close(s->fd); s->fd = -1; return TRUE; }
static gboolean son_cierra(GstAudioSink *a) { (void)a; return TRUE; }
static gint son_escribe(GstAudioSink *a, gpointer p, guint n) {
    RorySon *s = (RorySon *)a; gint64 t = g_get_monotonic_time();
    if (s->fd >= 0) { /* el ritmo lo marca quien lee; si deja de leer (Armidel, una alarma), se sigue al ritmo del reloj */
        struct pollfd f = { s->fd, POLLOUT, 0 }; int r = poll(&f, 1, 200);
        if (r > 0) { ssize_t w = send(s->fd, p, n, MSG_NOSIGNAL | MSG_DONTWAIT); if (w > 0) { s->van += w; n = (guint)w; } else if (w < 0 && errno != EAGAIN && errno != EINTR) { close(s->fd); s->fd = -1; } }
    }
    t = g_get_monotonic_time(); if (s->toca < t - 100000) s->toca = t; /* nunca más rápido que el tiempo real, con un cuarto de segundo de margen para llenar el altavoz */
    s->toca += (gint64)n * 1000000 / (48000 * 4); if (s->toca > t + 250000) g_usleep((gulong)(s->toca - t - 250000));
    return (gint)n;
}
static guint son_retraso(GstAudioSink *a) { /* lo que aún no se ha oído: rory-musica guarda unos 180 ms y el altavoz 64; así la imagen espera al sonido */
    RorySon *s = (RorySon *)a; int q = 0; if (s->fd < 0) return 0;
    if (ioctl(s->fd, TIOCOUTQ, &q)) q = 0;
    gint64 d = 12000 + q / 8, v = s->van / 4; /* la cola del socket cuenta también lo que ocupa el núcleo: se toma la mitad */ return (guint)(d < v ? d : v);
}
static void son_corta(GstAudioSink *a) { (void)a; }
static void rory_son_class_init(RorySonClass *k) {
    GstElementClass *e = GST_ELEMENT_CLASS(k); GstAudioSinkClass *c = GST_AUDIO_SINK_CLASS(k); gst_element_class_add_static_pad_template(e, &tson); gst_element_class_set_static_metadata(e, "Altavoz de Rory", "Sink/Audio", "Sonido para rory-musica", "Rory Home OS");
    c->open = son_abre; c->prepare = son_prepara; c->unprepare = son_suelta; c->close = son_cierra; c->write = son_escribe; c->delay = son_retraso; c->reset = son_corta;
}
static void rory_son_init(RorySon *s) { s->fd = -1; }

static gboolean ini(GstPlugin *p) {
    return gst_element_register(p, "roryh264", GST_RANK_PRIMARY + 300, rory_vid_get_type()) && gst_element_register(p, "roryson", GST_RANK_PRIMARY + 300, rory_son_get_type());
}
GST_PLUGIN_DEFINE(GST_VERSION_MAJOR, GST_VERSION_MINOR, rory, "Rory Home OS", ini, "1.0", "LGPL", "rory", "https://rory.local")
