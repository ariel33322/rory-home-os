/* rory-bt: gestor Bluetooth A2DP/AVRCP sin privilegios (uid 206, musica) sobre D-Bus.
 *
 * Habla con bluetoothd (org.bluez) y bluealsa (org.bluealsa) por el bus del sistema:
 *  - Registra el agente NoInputNoOutput (/org/rory/bt/agent): solo acepta emparejamientos durante la ventana
 *    de 3 minutos abierta por la persona y solo autoriza perfiles de audio (A2DP y AVRCP).
 *  - Abre los flujos A2DP-sink de BlueALSA (Mode=source), detecta cuándo el teléfono envía audio real
 *    (no silencio) y lo entrega en PCM S16_LE estéreo por el descriptor 4 hacia rory-musica.
 *  - Lee metadatos AVRCP (título, artista, posición, duración) y envía Play/Pause/Next/Previous al teléfono.
 *  - Intercambia estado y órdenes con rory-musica por el socket SEQPACKET en el descriptor 3. */
#define _GNU_SOURCE
#include "comun.h"
#include "engine/json.h"
#include <ctype.h>
#include <dbus/dbus.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

enum { CTRL_FD = 3, PCM_FD = 4, MAX_DEVS = 16, MAX_PLAYERS = 8, MAX_PCMS = 8, PAIR_SECS = 180 };

static volatile sig_atomic_t parar;
static void sig_para(int s) { (void)s; parar = 1; }
static void di(const char *f, ...) {
    va_list a; va_start(a, f); fprintf(stderr, "bt: "); vfprintf(stderr, f, a); fputc('\n', stderr); va_end(a);
}
static const char *eq_env(const char *k, const char *d) { const char *v = getenv(k); return v && *v ? v : d; }

/* ---------- estado en memoria ---------- */
typedef struct {
    int usado;
    char path[96], mac[20], name[96];
    int paired, connected, trusted;
} Dev;

typedef struct {
    int usado;
    char path[128], dev[96], status[16], title[160], artist[160];
    uint32_t dur_ms, pos_ms;
    double pos_at;
} Player;

typedef struct {
    int usado;
    char path[128], dev[96], transport[32], mode[16];
    int channels, rate, running, softvol;
} Pcm;

static DBusConnection *bus;
static char adapter[64];
static int bt_ready, dirty = 1;
static double pair_until, last_sent, next_retry;
static int paired_before;

static Dev devs[MAX_DEVS];
static Player players[MAX_PLAYERS];
static Pcm pcms[MAX_PCMS];

/* Hilo lector del flujo PCM de BlueALSA */
static pthread_t th;
static int th_active;
static atomic_int th_stop, th_audible, th_ended;
static char open_path[128], open_dev[96];
static int open_rate, open_ch, open_in_fd = -1, open_ctrl_fd = -1;

/* ---------- utilidades de tablas ---------- */
static Dev *dev_get(const char *path, int crear) {
    int libre = -1;
    for (int i = 0; i < MAX_DEVS; i++) {
        if (devs[i].usado && !strcmp(devs[i].path, path)) return &devs[i];
        if (!devs[i].usado && libre < 0) libre = i;
    }
    if (!crear || libre < 0) return NULL;
    memset(&devs[libre], 0, sizeof devs[libre]);
    devs[libre].usado = 1;
    snprintf(devs[libre].path, sizeof devs[libre].path, "%s", path);
    return &devs[libre];
}
static void dev_del(const char *path) {
    for (int i = 0; i < MAX_DEVS; i++) if (devs[i].usado && !strcmp(devs[i].path, path)) { devs[i].usado = 0; dirty = 1; }
}
static Player *pl_get(const char *path, int crear) {
    int libre = -1;
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (players[i].usado && !strcmp(players[i].path, path)) return &players[i];
        if (!players[i].usado && libre < 0) libre = i;
    }
    if (!crear || libre < 0) return NULL;
    memset(&players[libre], 0, sizeof players[libre]);
    players[libre].usado = 1;
    snprintf(players[libre].path, sizeof players[libre].path, "%s", path);
    return &players[libre];
}
static void pl_del(const char *path) {
    for (int i = 0; i < MAX_PLAYERS; i++) if (players[i].usado && !strcmp(players[i].path, path)) { players[i].usado = 0; dirty = 1; }
}
static Pcm *pcm_get(const char *path, int crear) {
    int libre = -1;
    for (int i = 0; i < MAX_PCMS; i++) {
        if (pcms[i].usado && !strcmp(pcms[i].path, path)) return &pcms[i];
        if (!pcms[i].usado && libre < 0) libre = i;
    }
    if (!crear || libre < 0) return NULL;
    memset(&pcms[libre], 0, sizeof pcms[libre]);
    pcms[libre].usado = 1;
    snprintf(pcms[libre].path, sizeof pcms[libre].path, "%s", path);
    return &pcms[libre];
}
static void pcm_del(const char *path) {
    for (int i = 0; i < MAX_PCMS; i++) if (pcms[i].usado && !strcmp(pcms[i].path, path)) { pcms[i].usado = 0; dirty = 1; }
}

static void limpia_utf8(char *s, size_t max) {
    size_t k = strlen(s);
    if (k >= max - 1) {
        while (k && ((unsigned char)s[k - 1] & 0xC0) == 0x80) s[--k] = 0;
        if (k && (unsigned char)s[k - 1] >= 0xC0) s[--k] = 0;
    }
    for (size_t i = 0; i < k; i++) if ((unsigned char)s[i] < 32) s[i] = ' ';
}

static int pcm_recibible(const Pcm *p) {
    return p && p->usado && !strncmp(p->transport, "A2DP", 4) && !strcmp(p->mode, "source") && p->channels > 0 && p->rate > 0;
}

/* ---------- llamadas D-Bus ---------- */
static int set_prop(const char *dest, const char *path, const char *iface, const char *prop, int tipo, const void *val) {
    if (!bus || !path || !*path) return -1;
    DBusMessage *m = dbus_message_new_method_call(dest, path, "org.freedesktop.DBus.Properties", "Set");
    if (!m) return -1;
    DBusMessageIter it, v;
    dbus_message_iter_init_append(m, &it);
    dbus_message_iter_append_basic(&it, DBUS_TYPE_STRING, &iface);
    dbus_message_iter_append_basic(&it, DBUS_TYPE_STRING, &prop);
    const char *sig = tipo == DBUS_TYPE_BOOLEAN ? "b" : tipo == DBUS_TYPE_UINT32 ? "u" : "s";
    dbus_message_iter_open_container(&it, DBUS_TYPE_VARIANT, sig, &v);
    dbus_message_iter_append_basic(&v, tipo, val);
    dbus_message_iter_close_container(&it, &v);
    DBusError err; dbus_error_init(&err);
    DBusMessage *r = dbus_connection_send_with_reply_and_block(bus, m, 3000, &err);
    dbus_message_unref(m);
    if (!r) {
        if (dbus_error_is_set(&err)) { di("Set %s.%s: %s", iface, prop, err.message); dbus_error_free(&err); }
        return -1;
    }
    dbus_message_unref(r);
    return 0;
}
static int set_bool(const char *dest, const char *path, const char *iface, const char *prop, int b) {
    dbus_bool_t v = b ? TRUE : FALSE; return set_prop(dest, path, iface, prop, DBUS_TYPE_BOOLEAN, &v);
}
static int set_u32(const char *dest, const char *path, const char *iface, const char *prop, uint32_t u) {
    return set_prop(dest, path, iface, prop, DBUS_TYPE_UINT32, &u);
}
static int set_str(const char *dest, const char *path, const char *iface, const char *prop, const char *s) {
    return set_prop(dest, path, iface, prop, DBUS_TYPE_STRING, &s);
}

static int call_void(const char *dest, const char *path, const char *iface, const char *method, const char *obj_arg) {
    if (!bus || !path || !*path) return -1;
    DBusMessage *m = dbus_message_new_method_call(dest, path, iface, method);
    if (!m) return -1;
    if (obj_arg) dbus_message_append_args(m, DBUS_TYPE_OBJECT_PATH, &obj_arg, DBUS_TYPE_INVALID);
    DBusError err; dbus_error_init(&err);
    DBusMessage *r = dbus_connection_send_with_reply_and_block(bus, m, 4000, &err);
    dbus_message_unref(m);
    if (!r) {
        if (dbus_error_is_set(&err)) { di("%s.%s: %s", iface, method, err.message); dbus_error_free(&err); }
        return -1;
    }
    dbus_message_unref(r);
    return 0;
}

/* ---------- lectura de diccionarios de propiedades D-Bus ---------- */
static void parse_dev_props(Dev *d, DBusMessageIter *dict) {
    while (dbus_message_iter_get_arg_type(dict) == DBUS_TYPE_DICT_ENTRY) {
        DBusMessageIter e, v; const char *k = "";
        dbus_message_iter_recurse(dict, &e);
        dbus_message_iter_get_basic(&e, &k);
        dbus_message_iter_next(&e);
        if (dbus_message_iter_get_arg_type(&e) == DBUS_TYPE_VARIANT) {
            dbus_message_iter_recurse(&e, &v);
            int t = dbus_message_iter_get_arg_type(&v);
            if (!strcmp(k, "Address") && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(d->mac, sizeof d->mac, "%s", s);
            } else if ((!strcmp(k, "Alias") || (!strcmp(k, "Name") && !*d->name)) && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(d->name, sizeof d->name, "%s", s); limpia_utf8(d->name, sizeof d->name);
            } else if (!strcmp(k, "Paired") && t == DBUS_TYPE_BOOLEAN) {
                dbus_bool_t b; dbus_message_iter_get_basic(&v, &b); d->paired = !!b;
            } else if (!strcmp(k, "Connected") && t == DBUS_TYPE_BOOLEAN) {
                dbus_bool_t b; dbus_message_iter_get_basic(&v, &b); d->connected = !!b;
            } else if (!strcmp(k, "Trusted") && t == DBUS_TYPE_BOOLEAN) {
                dbus_bool_t b; dbus_message_iter_get_basic(&v, &b); d->trusted = !!b;
            }
        }
        dbus_message_iter_next(dict);
    }
    dirty = 1;
}

static void parse_track(Player *pl, DBusMessageIter *dict) {
    pl->title[0] = 0; pl->artist[0] = 0; pl->dur_ms = 0;
    while (dbus_message_iter_get_arg_type(dict) == DBUS_TYPE_DICT_ENTRY) {
        DBusMessageIter e, v; const char *k = "";
        dbus_message_iter_recurse(dict, &e);
        dbus_message_iter_get_basic(&e, &k);
        dbus_message_iter_next(&e);
        if (dbus_message_iter_get_arg_type(&e) == DBUS_TYPE_VARIANT) {
            dbus_message_iter_recurse(&e, &v);
            int t = dbus_message_iter_get_arg_type(&v);
            if (!strcmp(k, "Title") && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(pl->title, sizeof pl->title, "%s", s); limpia_utf8(pl->title, sizeof pl->title);
            } else if (!strcmp(k, "Artist") && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(pl->artist, sizeof pl->artist, "%s", s); limpia_utf8(pl->artist, sizeof pl->artist);
            } else if (!strcmp(k, "Duration") && t == DBUS_TYPE_UINT32) {
                dbus_message_iter_get_basic(&v, &pl->dur_ms);
            }
        }
        dbus_message_iter_next(dict);
    }
}

static void parse_player_props(Player *pl, DBusMessageIter *dict) {
    while (dbus_message_iter_get_arg_type(dict) == DBUS_TYPE_DICT_ENTRY) {
        DBusMessageIter e, v; const char *k = "";
        dbus_message_iter_recurse(dict, &e);
        dbus_message_iter_get_basic(&e, &k);
        dbus_message_iter_next(&e);
        if (dbus_message_iter_get_arg_type(&e) == DBUS_TYPE_VARIANT) {
            dbus_message_iter_recurse(&e, &v);
            int t = dbus_message_iter_get_arg_type(&v);
            if (!strcmp(k, "Device") && t == DBUS_TYPE_OBJECT_PATH) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(pl->dev, sizeof pl->dev, "%s", s);
            } else if (!strcmp(k, "Status") && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(pl->status, sizeof pl->status, "%s", s);
            } else if (!strcmp(k, "Position") && t == DBUS_TYPE_UINT32) {
                dbus_message_iter_get_basic(&v, &pl->pos_ms); pl->pos_at = s_boot();
            } else if (!strcmp(k, "Track") && t == DBUS_TYPE_ARRAY) {
                DBusMessageIter td; dbus_message_iter_recurse(&v, &td); parse_track(pl, &td);
            }
        }
        dbus_message_iter_next(dict);
    }
    dirty = 1;
}

static void parse_pcm_props(Pcm *p, DBusMessageIter *dict) {
    while (dbus_message_iter_get_arg_type(dict) == DBUS_TYPE_DICT_ENTRY) {
        DBusMessageIter e, v; const char *k = "";
        dbus_message_iter_recurse(dict, &e);
        dbus_message_iter_get_basic(&e, &k);
        dbus_message_iter_next(&e);
        if (dbus_message_iter_get_arg_type(&e) == DBUS_TYPE_VARIANT) {
            dbus_message_iter_recurse(&e, &v);
            int t = dbus_message_iter_get_arg_type(&v);
            if (!strcmp(k, "Device") && t == DBUS_TYPE_OBJECT_PATH) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(p->dev, sizeof p->dev, "%s", s);
            } else if (!strcmp(k, "Transport") && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(p->transport, sizeof p->transport, "%s", s);
            } else if (!strcmp(k, "Mode") && t == DBUS_TYPE_STRING) {
                const char *s; dbus_message_iter_get_basic(&v, &s); snprintf(p->mode, sizeof p->mode, "%s", s);
            } else if (!strcmp(k, "Channels") && t == DBUS_TYPE_BYTE) {
                unsigned char b; dbus_message_iter_get_basic(&v, &b); p->channels = (int)b;
            } else if ((!strcmp(k, "Rate") || !strcmp(k, "Sampling")) && t == DBUS_TYPE_UINT32) {
                uint32_t u; dbus_message_iter_get_basic(&v, &u); p->rate = (int)u;
            } else if (!strcmp(k, "Running") && t == DBUS_TYPE_BOOLEAN) {
                dbus_bool_t b; dbus_message_iter_get_basic(&v, &b); p->running = !!b;
            } else if (!strcmp(k, "SoftVolume") && t == DBUS_TYPE_BOOLEAN) {
                dbus_bool_t b; dbus_message_iter_get_basic(&v, &b); p->softvol = !!b;
            }
        }
        dbus_message_iter_next(dict);
    }
    dirty = 1;
}

static void procesa_ifaces(const char *path, DBusMessageIter *ifaces) {
    while (dbus_message_iter_get_arg_type(ifaces) == DBUS_TYPE_DICT_ENTRY) {
        DBusMessageIter e, props; const char *iface = "";
        dbus_message_iter_recurse(ifaces, &e);
        dbus_message_iter_get_basic(&e, &iface);
        dbus_message_iter_next(&e);
        if (dbus_message_iter_get_arg_type(&e) == DBUS_TYPE_ARRAY) {
            dbus_message_iter_recurse(&e, &props);
            if (!strcmp(iface, "org.bluez.Adapter1")) {
                if (!*adapter) {
                    snprintf(adapter, sizeof adapter, "%s", path);
                    di("adaptador encontrado: %s", adapter);
                    dirty = 1;
                }
            } else if (!strcmp(iface, "org.bluez.Device1")) {
                Dev *d = dev_get(path, 1); if (d) parse_dev_props(d, &props);
            } else if (!strcmp(iface, "org.bluez.MediaPlayer1")) {
                Player *pl = pl_get(path, 1); if (pl) parse_player_props(pl, &props);
            } else if (!strcmp(iface, "org.bluealsa.PCM1")) {
                Pcm *p = pcm_get(path, 1); if (p) parse_pcm_props(p, &props);
            }
        }
        dbus_message_iter_next(ifaces);
    }
}

static int carga_objetos(const char *dest, const char *root) {
    if (!bus) return -1;
    DBusMessage *m = dbus_message_new_method_call(dest, root, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects");
    if (!m) return -1;
    DBusError err; dbus_error_init(&err);
    DBusMessage *r = dbus_connection_send_with_reply_and_block(bus, m, 3000, &err);
    dbus_message_unref(m);
    if (!r) { if (dbus_error_is_set(&err)) dbus_error_free(&err); return -1; }
    DBusMessageIter it, arr;
    if (dbus_message_iter_init(r, &it) && dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_ARRAY) {
        dbus_message_iter_recurse(&it, &arr);
        while (dbus_message_iter_get_arg_type(&arr) == DBUS_TYPE_DICT_ENTRY) {
            DBusMessageIter e, ifaces; const char *path = "";
            dbus_message_iter_recurse(&arr, &e);
            dbus_message_iter_get_basic(&e, &path);
            dbus_message_iter_next(&e);
            if (dbus_message_iter_get_arg_type(&e) == DBUS_TYPE_ARRAY) {
                dbus_message_iter_recurse(&e, &ifaces);
                procesa_ifaces(path, &ifaces);
            }
            dbus_message_iter_next(&arr);
        }
    }
    dbus_message_unref(r);
    return 0;
}

/* ---------- hilo lector de PCM ---------- */
static void escribe_pcm(const unsigned char *b, size_t n) {
    size_t off = 0;
    while (off < n && !atomic_load(&th_stop)) {
        ssize_t w = write(PCM_FD, b + off, n - off);
        if (w < 0) {
            if (errno == EINTR) continue;
            break; /* EAGAIN/EPIPE: soltamos este bloque para no trabar BlueALSA */
        }
        if (w == 0) break;
        off += (size_t)w;
    }
}

static void *hilo_pcm(void *arg) {
    (void)arg;
    int fd = open_in_fd, ch = open_ch, rate = open_rate;
    int frame = 2 * ch;
    unsigned char buf[4096], out[8192];
    size_t have = 0;
    double last_sound = 0;
    int audible = 0;
    double frac = 0;
    int16_t prev_l = 0, prev_r = 0;

    while (!atomic_load(&th_stop) && !parar) {
        struct pollfd p = { fd, POLLIN, 0 };
        int pr = poll(&p, 1, 100);
        if (pr < 0) { if (errno == EINTR) continue; break; }
        double t = s_boot();
        if (pr == 0) {
            if (audible && t - last_sound > 1.5) { audible = 0; atomic_store(&th_audible, 0); }
            continue;
        }
        ssize_t n = read(fd, buf + have, sizeof buf - have);
        if (n < 0) { if (errno == EINTR || errno == EAGAIN) continue; break; }
        if (n == 0) break;
        have += (size_t)n;
        size_t whole = have - (have % (size_t)frame);
        if (whole > 0) {
            int16_t *s = (int16_t *)buf;
            size_t samples = whole / 2;
            int peak = 0;
            for (size_t i = 0; i < samples; i++) {
                int v = s[i] < 0 ? -s[i] : s[i];
                if (v > peak) peak = v;
            }
            if (peak > 24) {
                last_sound = t;
                if (!audible) { audible = 1; atomic_store(&th_audible, 1); }
            } else if (audible && t - last_sound > 1.5) {
                audible = 0; atomic_store(&th_audible, 0);
            }
            if (audible) {
                size_t frames = whole / (size_t)frame;
                if (ch == 2 && (rate == 44100 || rate == 48000)) {
                    escribe_pcm(buf, whole);
                } else if (ch == 1 && (rate == 44100 || rate == 48000)) {
                    int16_t *o = (int16_t *)out;
                    for (size_t i = 0; i < frames; i++) { o[2 * i] = s[i]; o[2 * i + 1] = s[i]; }
                    escribe_pcm(out, frames * 4);
                } else {
                    /* Remuestreo lineal a 48 kHz estéreo para frecuencias poco comunes (p. ej. 32 kHz) */
                    double step = (double)rate / 48000.0;
                    int16_t *o = (int16_t *)out;
                    size_t oi = 0;
                    for (size_t i = 0; i < frames; i++) {
                        int16_t cl = ch == 1 ? s[i] : s[2 * i];
                        int16_t cr = ch == 1 ? s[i] : s[2 * i + 1];
                        while (frac < 1.0 && oi < sizeof out / 4) {
                            o[2 * oi] = (int16_t)(prev_l + (cl - prev_l) * frac);
                            o[2 * oi + 1] = (int16_t)(prev_r + (cr - prev_r) * frac);
                            oi++;
                            frac += step;
                        }
                        frac -= 1.0;
                        prev_l = cl; prev_r = cr;
                    }
                    if (oi > 0) escribe_pcm(out, oi * 4);
                }
            }
            have -= whole;
            if (have > 0) memmove(buf, buf + whole, have);
        }
    }
    atomic_store(&th_audible, 0);
    atomic_store(&th_ended, 1);
    return NULL;
}

static void cierra_pcm(void) {
    if (!th_active) return;
    atomic_store(&th_stop, 1);
    pthread_join(th, NULL);
    if (open_in_fd >= 0) { close(open_in_fd); open_in_fd = -1; }
    if (open_ctrl_fd >= 0) { close(open_ctrl_fd); open_ctrl_fd = -1; }
    th_active = 0;
    atomic_store(&th_audible, 0);
    atomic_store(&th_ended, 0);
    open_path[0] = 0; open_dev[0] = 0; open_rate = 0; open_ch = 0;
    dirty = 1;
}

static int abre_pcm(const Pcm *p) {
    if (!bus || !pcm_recibible(p)) return -1;
    /* Que BlueALSA aplique el volumen AVRCP del teléfono al PCM */
    set_bool("org.bluealsa", p->path, "org.bluealsa.PCM1", "SoftVolume", 1);
    DBusMessage *m = dbus_message_new_method_call("org.bluealsa", p->path, "org.bluealsa.PCM1", "Open");
    if (!m) return -1;
    DBusError err; dbus_error_init(&err);
    DBusMessage *r = dbus_connection_send_with_reply_and_block(bus, m, 3000, &err);
    dbus_message_unref(m);
    if (!r) {
        if (dbus_error_is_set(&err)) { di("BlueALSA Open(%s): %s", p->path, err.message); dbus_error_free(&err); }
        return -1;
    }
    int f1 = -1, f2 = -1;
    int ok = dbus_message_get_args(r, &err, DBUS_TYPE_UNIX_FD, &f1, DBUS_TYPE_UNIX_FD, &f2, DBUS_TYPE_INVALID);
    dbus_message_unref(r);
    if (!ok || f1 < 0 || f2 < 0) {
        if (dbus_error_is_set(&err)) dbus_error_free(&err);
        if (f1 >= 0) close(f1);
        if (f2 >= 0) close(f2);
        return -1;
    }
    fcntl(f1, F_SETFD, FD_CLOEXEC); fcntl(f2, F_SETFD, FD_CLOEXEC);
    fcntl(f1, F_SETFL, O_NONBLOCK);
    open_in_fd = f1; open_ctrl_fd = f2;
    snprintf(open_path, sizeof open_path, "%s", p->path);
    snprintf(open_dev, sizeof open_dev, "%s", p->dev);
    open_rate = p->rate; open_ch = p->channels;
    atomic_store(&th_stop, 0); atomic_store(&th_audible, 0); atomic_store(&th_ended, 0);
    if (pthread_create(&th, NULL, hilo_pcm, NULL)) {
        close(open_in_fd); close(open_ctrl_fd); open_in_fd = open_ctrl_fd = -1;
        return -1;
    }
    th_active = 1;
    di("flujo A2DP abierto: %s (%d Hz, %d ch)", p->path, p->rate, p->channels);
    dirty = 1;
    return 0;
}

static void revisa_pcm(void) {
    if (th_active && atomic_load(&th_ended)) {
        di("flujo A2DP cerrado");
        cierra_pcm();
    }
    const Pcm *mejor = NULL;
    for (int i = 0; i < MAX_PCMS; i++) {
        if (pcm_recibible(&pcms[i])) {
            if (!mejor || (pcms[i].running && !mejor->running)) mejor = &pcms[i];
        }
    }
    if (!mejor) {
        if (th_active) cierra_pcm();
        return;
    }
    if (th_active) {
        if (!strcmp(open_path, mejor->path) && open_rate == mejor->rate && open_ch == mejor->channels) return;
        cierra_pcm();
    }
    abre_pcm(mejor);
}

/* ---------- ventana de emparejamiento y agente BlueZ ---------- */
static void emparejar_pon(int abrir) {
    if (!bus || !*adapter) return;
    if (abrir) {
        paired_before = 0;
        for (int i = 0; i < MAX_DEVS; i++) if (devs[i].usado && devs[i].paired) paired_before++;
        set_u32("org.bluez", adapter, "org.bluez.Adapter1", "DiscoverableTimeout", PAIR_SECS);
        set_u32("org.bluez", adapter, "org.bluez.Adapter1", "PairableTimeout", PAIR_SECS);
        set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Pairable", 1);
        set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Discoverable", 1);
        pair_until = s_boot() + PAIR_SECS;
        di("emparejamiento abierto (%d s)", PAIR_SECS);
    } else {
        pair_until = 0;
        set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Discoverable", 0);
        set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Pairable", 0);
        di("emparejamiento cerrado");
    }
    dirty = 1;
}

static int uuid_audio_valido(const char *u) {
    if (!u) return 0;
    char p[9] = "";
    for (int i = 0; i < 8 && u[i]; i++) p[i] = (char)tolower((unsigned char)u[i]);
    return !strcmp(p, "0000110a") || !strcmp(p, "0000110b") || !strcmp(p, "0000110c") ||
           !strcmp(p, "0000110d") || !strcmp(p, "0000110e") || !strcmp(p, "0000110f");
}

static DBusHandlerResult agente_cb(DBusConnection *c, DBusMessage *m, void *ud) {
    (void)ud;
    if (!dbus_message_has_interface(m, "org.bluez.Agent1")) return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    const char *met = dbus_message_get_member(m);
    if (!met) return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    DBusMessage *rep = NULL;
    int abierta = pair_until > 0 && s_boot() < pair_until;

    if (!strcmp(met, "Release") || !strcmp(met, "Cancel") || !strcmp(met, "DisplayPinCode") || !strcmp(met, "DisplayPasskey")) {
        rep = dbus_message_new_method_return(m);
    } else if (!strcmp(met, "RequestConfirmation") || !strcmp(met, "RequestAuthorization")) {
        const char *dev = NULL; uint32_t pass = 0;
        if (!strcmp(met, "RequestConfirmation")) dbus_message_get_args(m, NULL, DBUS_TYPE_OBJECT_PATH, &dev, DBUS_TYPE_UINT32, &pass, DBUS_TYPE_INVALID);
        else dbus_message_get_args(m, NULL, DBUS_TYPE_OBJECT_PATH, &dev, DBUS_TYPE_INVALID);
        if (abierta && dev) {
            di("aceptado emparejamiento de %s", dev);
            rep = dbus_message_new_method_return(m);
        } else {
            di("emparejamiento rechazado fuera de ventana (%s)", dev ? dev : "?");
            rep = dbus_message_new_error(m, "org.bluez.Error.Rejected", "Pairing window closed");
        }
    } else if (!strcmp(met, "AuthorizeService")) {
        const char *dev = NULL, *uuid = NULL;
        dbus_message_get_args(m, NULL, DBUS_TYPE_OBJECT_PATH, &dev, DBUS_TYPE_STRING, &uuid, DBUS_TYPE_INVALID);
        const Dev *d = dev ? dev_get(dev, 0) : NULL; /* audio, y solo de un teléfono ya emparejado o con la ventana abierta */
        if (uuid_audio_valido(uuid) && (abierta || (d && d->paired))) {
            rep = dbus_message_new_method_return(m);
        } else {
            di("perfil rechazado (%s): %s", dev ? dev : "?", uuid ? uuid : "?");
            rep = dbus_message_new_error(m, "org.bluez.Error.Rejected", "Only audio profiles are allowed");
        }
    } else {
        rep = dbus_message_new_error(m, "org.bluez.Error.Rejected", "Unsupported method");
    }
    if (rep) { dbus_connection_send(c, rep, NULL); dbus_message_unref(rep); }
    return DBUS_HANDLER_RESULT_HANDLED;
}

static DBusHandlerResult filtro_bus(DBusConnection *c, DBusMessage *m, void *ud) {
    (void)c; (void)ud;
    if (dbus_message_get_type(m) != DBUS_MESSAGE_TYPE_SIGNAL) return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
    const char *iface = dbus_message_get_interface(m), *mem = dbus_message_get_member(m), *path = dbus_message_get_path(m);
    if (!iface || !mem) return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;

    if (!strcmp(iface, "org.freedesktop.DBus") && !strcmp(mem, "NameOwnerChanged")) {
        const char *name = NULL, *oldo = NULL, *newo = NULL;
        if (dbus_message_get_args(m, NULL, DBUS_TYPE_STRING, &name, DBUS_TYPE_STRING, &oldo, DBUS_TYPE_STRING, &newo, DBUS_TYPE_INVALID) && name) {
            if (!strcmp(name, "org.bluealsa") && newo && *newo) {
                di("org.bluealsa disponible");
                carga_objetos("org.bluealsa", "/org/bluealsa");
                dirty = 1;
            } else if (!strcmp(name, "org.bluez") && newo && *newo) {
                di("org.bluez reiniciado");
                adapter[0] = 0; bt_ready = 0;
                memset(devs, 0, sizeof devs); memset(players, 0, sizeof players);
                dirty = 1;
            }
        }
    } else if (!strcmp(iface, "org.freedesktop.DBus.ObjectManager") && !strcmp(mem, "InterfacesAdded")) {
        DBusMessageIter it, ifaces; const char *op = NULL;
        if (dbus_message_iter_init(m, &it) && dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_OBJECT_PATH) {
            dbus_message_iter_get_basic(&it, &op);
            dbus_message_iter_next(&it);
            if (dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_ARRAY) {
                dbus_message_iter_recurse(&it, &ifaces);
                procesa_ifaces(op, &ifaces);
            }
        }
    } else if (!strcmp(iface, "org.freedesktop.DBus.ObjectManager") && !strcmp(mem, "InterfacesRemoved")) {
        DBusMessageIter it, arr; const char *op = NULL;
        if (dbus_message_iter_init(m, &it) && dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_OBJECT_PATH) {
            dbus_message_iter_get_basic(&it, &op);
            dbus_message_iter_next(&it);
            if (dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_ARRAY) {
                dbus_message_iter_recurse(&it, &arr);
                while (dbus_message_iter_get_arg_type(&arr) == DBUS_TYPE_STRING) {
                    const char *rem = ""; dbus_message_iter_get_basic(&arr, &rem);
                    if (!strcmp(rem, "org.bluez.Device1")) dev_del(op);
                    else if (!strcmp(rem, "org.bluez.MediaPlayer1")) pl_del(op);
                    else if (!strcmp(rem, "org.bluealsa.PCM1")) pcm_del(op);
                    else if (!strcmp(rem, "org.bluez.Adapter1") && !strcmp(op, adapter)) { adapter[0] = 0; bt_ready = 0; dirty = 1; }
                    dbus_message_iter_next(&arr);
                }
            }
        }
    } else if (!strcmp(iface, "org.freedesktop.DBus.Properties") && !strcmp(mem, "PropertiesChanged") && path) {
        DBusMessageIter it, dict; const char *pi = NULL;
        if (dbus_message_iter_init(m, &it) && dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_STRING) {
            dbus_message_iter_get_basic(&it, &pi);
            dbus_message_iter_next(&it);
            if (dbus_message_iter_get_arg_type(&it) == DBUS_TYPE_ARRAY) {
                dbus_message_iter_recurse(&it, &dict);
                if (!strcmp(pi, "org.bluez.Device1")) {
                    Dev *d = dev_get(path, 1); if (d) parse_dev_props(d, &dict);
                } else if (!strcmp(pi, "org.bluez.MediaPlayer1")) {
                    Player *pl = pl_get(path, 1); if (pl) parse_player_props(pl, &dict);
                } else if (!strcmp(pi, "org.bluealsa.PCM1")) {
                    Pcm *p = pcm_get(path, 1); if (p) parse_pcm_props(p, &dict);
                }
            }
        }
    }
    return DBUS_HANDLER_RESULT_NOT_YET_HANDLED;
}

static int prepara_adaptador(void) {
    if (!bus) return 0;
    if (!*adapter) carga_objetos("org.bluez", "/");
    if (!*adapter) return 0;
    const char *nom = eq_env("MUSICA_NOMBRE", "Rory Echo");
    set_str("org.bluez", adapter, "org.bluez.Adapter1", "Alias", nom);
    set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Powered", 1);
    set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Discoverable", 0);
    set_bool("org.bluez", adapter, "org.bluez.Adapter1", "Pairable", 0);

    DBusMessage *m = dbus_message_new_method_call("org.bluez", "/org/bluez", "org.bluez.AgentManager1", "RegisterAgent");
    if (m) {
        const char *ap = "/org/rory/bt/agent", *cap = "NoInputNoOutput";
        dbus_message_append_args(m, DBUS_TYPE_OBJECT_PATH, &ap, DBUS_TYPE_STRING, &cap, DBUS_TYPE_INVALID);
        DBusError err; dbus_error_init(&err);
        DBusMessage *r = dbus_connection_send_with_reply_and_block(bus, m, 3000, &err);
        dbus_message_unref(m);
        if (r) dbus_message_unref(r);
        else if (dbus_error_is_set(&err)) {
            if (!strstr(err.name, "AlreadyExists")) di("RegisterAgent: %s", err.message);
            dbus_error_free(&err);
        }
    }
    call_void("org.bluez", "/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", "/org/rory/bt/agent");
    carga_objetos("org.bluealsa", "/org/bluealsa");
    bt_ready = 1;
    dirty = 1;
    di("listo (%s, alias «%s»)", adapter, nom);
    return 1;
}

static void desconecta_bus(void) {
    cierra_pcm();
    if (bus) { dbus_connection_close(bus); dbus_connection_unref(bus); bus = NULL; }
    adapter[0] = 0; bt_ready = 0; pair_until = 0;
    memset(devs, 0, sizeof devs); memset(players, 0, sizeof players); memset(pcms, 0, sizeof pcms);
    dirty = 1;
}

static int conecta_bus(void) {
    DBusError err; dbus_error_init(&err);
    const char *dir = getenv("BT_DBUS");
    if (dir && *dir) {
        bus = dbus_connection_open_private(dir, &err);
        if (bus && !dbus_bus_register(bus, &err)) { dbus_connection_close(bus); dbus_connection_unref(bus); bus = NULL; }
    } else {
        bus = dbus_bus_get_private(DBUS_BUS_SYSTEM, &err);
    }
    if (!bus) {
        if (dbus_error_is_set(&err)) dbus_error_free(&err);
        return 0;
    }
    dbus_connection_set_exit_on_disconnect(bus, FALSE);
    DBusObjectPathVTable vt = { .message_function = agente_cb };
    dbus_connection_register_object_path(bus, "/org/rory/bt/agent", &vt, NULL);
    dbus_connection_add_filter(bus, filtro_bus, NULL, NULL);

    static const char *const RULES[] = {
        "type='signal',sender='org.freedesktop.DBus',interface='org.freedesktop.DBus',member='NameOwnerChanged'",
        "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.ObjectManager'",
        "type='signal',sender='org.bluez',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'",
        "type='signal',sender='org.bluealsa',interface='org.freedesktop.DBus.ObjectManager'",
        "type='signal',sender='org.bluealsa',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged'",
    };
    for (size_t i = 0; i < sizeof RULES / sizeof *RULES; i++) {
        dbus_bus_add_match(bus, RULES[i], &err);
        if (dbus_error_is_set(&err)) dbus_error_free(&err);
    }
    prepara_adaptador();
    return 1;
}

/* ---------- dispositivo y reproductor activos ---------- */
static const Dev *dev_activo(void) {
    if (th_active && *open_dev) {
        for (int i = 0; i < MAX_DEVS; i++) if (devs[i].usado && !strcmp(devs[i].path, open_dev)) return &devs[i];
    }
    for (int i = 0; i < MAX_DEVS; i++) if (devs[i].usado && devs[i].connected) return &devs[i];
    return NULL;
}

static const Player *player_activo(const Dev *d) {
    if (!d) return NULL;
    for (int i = 0; i < MAX_PLAYERS; i++) if (players[i].usado && !strcmp(players[i].dev, d->path)) return &players[i];
    /* BlueZ a veces cuelga MediaPlayer1 como hijo de /org/bluez/hci0/dev_XX.../player0 sin propiedad Device */
    size_t n = strlen(d->path);
    for (int i = 0; i < MAX_PLAYERS; i++) if (players[i].usado && !strncmp(players[i].path, d->path, n) && players[i].path[n] == '/') return &players[i];
    return NULL;
}

static void envia_estado(void) {
    double ah = s_boot();
    int emp = pair_until > 0 && ah < pair_until;
    int rest = emp ? (int)(pair_until - ah + 0.5) : 0;
    const Dev *d = dev_activo();
    const Player *pl = player_activo(d);
    int aud = atomic_load(&th_audible);
    int sonando = aud || (pl && !strcmp(pl->status, "playing") && d && d->connected);
    int pausa = d && d->connected && !sonando && ((pl && !strcmp(pl->status, "paused")) || th_active);
    double pos = 0, dur = 0;
    if (pl) {
        dur = pl->dur_ms / 1000.0;
        pos = pl->pos_ms / 1000.0;
        if (!strcmp(pl->status, "playing") && pl->pos_at > 0) pos += ah - pl->pos_at;
        if (dur > 0 && pos > dur) pos = dur;
    }
    int rate = open_rate == 44100 ? 44100 : 48000;

    Buf b = { 0 };
    buf_f(&b, "bt_estado {\"listo\":%s,\"emparejando\":%s,\"restante\":%d,\"conectado\":%s,\"sonando\":%s,\"audible\":%s,\"pausa\":%s,\"rate\":%d,\"dispositivo\":",
          bt_ready ? "true" : "false", emp ? "true" : "false", rest,
          d && d->connected ? "true" : "false", sonando ? "true" : "false", aud ? "true" : "false", pausa ? "true" : "false", rate);
    buf_q(&b, d ? (*d->name ? d->name : d->mac) : "");
    buf_f(&b, ",\"mac\":"); buf_q(&b, d ? d->mac : "");
    buf_f(&b, ",\"titulo\":"); buf_q(&b, pl ? pl->title : "");
    buf_f(&b, ",\"artista\":"); buf_q(&b, pl ? pl->artist : "");
    buf_f(&b, ",\"pos\":%.1f,\"dur\":%.1f,\"emparejados\":[", pos, dur);
    int k = 0;
    for (int i = 0; i < MAX_DEVS; i++) {
        if (!devs[i].usado || !devs[i].paired) continue;
        buf_f(&b, "%s{\"mac\":", k++ ? "," : "");
        buf_q(&b, devs[i].mac);
        buf_f(&b, ",\"nombre\":");
        buf_q(&b, *devs[i].name ? devs[i].name : devs[i].mac);
        buf_f(&b, ",\"conectado\":%s}", devs[i].connected ? "true" : "false");
    }
    buf_f(&b, "]}");
    if (send(CTRL_FD, b.p, b.n, MSG_DONTWAIT | MSG_NOSIGNAL) < 0 && errno != EAGAIN) {}
    free(b.p);
    dirty = 0;
    last_sent = ah;
}

static void orden_avrcp(const char *met) {
    const Dev *d = dev_activo();
    if (!d) return;
    const Player *pl = player_activo(d);
    if (pl && call_void("org.bluez", pl->path, "org.bluez.MediaPlayer1", met, NULL) == 0) return;
    call_void("org.bluez", d->path, "org.bluez.MediaControl1", met, NULL);
}

static int atiende_ctrl(void) {
    char m[256];
    for (;;) {
        ssize_t n = recv(CTRL_FD, m, sizeof m - 1, MSG_DONTWAIT);
        if (n < 0) return errno == EAGAIN || errno == EINTR;
        if (n == 0) return 0;
        m[n] = 0;
        if (!strcmp(m, "emparejar")) emparejar_pon(1);
        else if (!strcmp(m, "cerrar_emparejar")) emparejar_pon(0);
        else if (!strcmp(m, "desconectar")) {
            for (int i = 0; i < MAX_DEVS; i++)
                if (devs[i].usado && devs[i].connected) call_void("org.bluez", devs[i].path, "org.bluez.Device1", "Disconnect", NULL);
            dirty = 1;
        } else if (!strncmp(m, "olvidar ", 8) && *adapter) {
            const char *mac = m + 8;
            for (int i = 0; i < MAX_DEVS; i++)
                if (devs[i].usado && !strcasecmp(devs[i].mac, mac))
                    call_void("org.bluez", adapter, "org.bluez.Adapter1", "RemoveDevice", devs[i].path);
            dirty = 1;
        } else if (!strcmp(m, "play")) orden_avrcp("Play");
        else if (!strcmp(m, "pause")) orden_avrcp("Pause");
        else if (!strcmp(m, "next")) orden_avrcp("Next");
        else if (!strcmp(m, "prev")) orden_avrcp("Previous");
        else if (!strcmp(m, "estado")) dirty = 1;
    }
}

int main(void) {
    setvbuf(stderr, NULL, _IOLBF, 0);
    signal(SIGPIPE, SIG_IGN);
    signal(SIGTERM, sig_para);
    signal(SIGINT, sig_para);
    fcntl(PCM_FD, F_SETFL, O_NONBLOCK);

    int prev_aud = 0;
    while (!parar) {
        double ah = s_boot();
        if (!bus && ah >= next_retry) {
            if (!conecta_bus()) next_retry = ah + 3.0;
        } else if (bus && !dbus_connection_get_is_connected(bus)) {
            di("se perdió la conexión con D-Bus");
            desconecta_bus();
            next_retry = ah + 2.0;
        } else if (bus && !bt_ready && ah >= next_retry) {
            if (!prepara_adaptador()) next_retry = ah + 3.0;
        }

        if (bus) {
            while (dbus_connection_dispatch(bus) == DBUS_DISPATCH_DATA_REMAINS) {}
            dbus_connection_flush(bus);
            revisa_pcm();
            /* Si se emparejó y conectó un dispositivo nuevo durante la ventana, marcar Trusted y cerrar ventana */
            if (pair_until > 0) {
                int np = 0, hay_nuevo_con = 0;
                for (int i = 0; i < MAX_DEVS; i++) {
                    if (devs[i].usado && devs[i].paired) {
                        np++;
                        if (!devs[i].trusted) { set_bool("org.bluez", devs[i].path, "org.bluez.Device1", "Trusted", 1); devs[i].trusted = 1; }
                        if (devs[i].connected && np > paired_before) hay_nuevo_con = 1;
                    }
                }
                if (ah >= pair_until || hay_nuevo_con) emparejar_pon(0);
            }
        }

        int aud = atomic_load(&th_audible);
        if (aud != prev_aud) { prev_aud = aud; dirty = 1; }
        int emp = pair_until > 0 && ah < pair_until;
        if (dirty || (emp && ah - last_sent >= 3.0) || (aud && ah - last_sent >= 5.0) || !last_sent) envia_estado();

        int bfd = -1;
        if (bus) dbus_connection_get_unix_fd(bus, &bfd);
        struct pollfd p[2] = { { CTRL_FD, POLLIN, 0 }, { bfd, POLLIN, 0 } };
        if (poll(p, 2, 250) < 0 && errno != EINTR) break;
        if (p[0].revents && !atiende_ctrl()) break;
        if (bus && bfd >= 0 && (p[1].revents & (POLLIN | POLLHUP | POLLERR))) dbus_connection_read_write(bus, 0);
    }

    if (pair_until > 0) emparejar_pon(0);
    desconecta_bus();
    return 0;
}
