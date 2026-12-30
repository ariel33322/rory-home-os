/* Alarmas, temporizadores y ubicación del clima. Se incluye dentro de ui.c: usa sus botones, deslizadores y colores.
 * Aquí solo se dibuja y se pide: quien cuenta el tiempo y hace sonar es rory-reloj, aunque esta interfaz se cierre. */
#include "lugares.h"
#define NLUG ((int)(sizeof lugares / sizeof *lugares))
enum { K_PEST, K_NUEVA = 10, K_CANCELA, K_GUARDA, K_BORRA, K_VISTAS, K_PARAR, K_POSPONER, K_TSUMA, K_TRESTA, K_TINICIA, K_MIN10, K_MIN1, K_MAS1, K_MAS10, K_HMENOS, K_HMAS, K_NADA,
    K_DIA = 40, K_NOMBRE = 50, K_SONIDO = 60, K_SNOOZE = 70, K_RAPIDO = 80, K_EDITA = 100, K_ON = 120, K_TPAUSA = 140, K_TMAS = 150, K_TQUITA = 160, K_ZONAS = 180, K_ZONA, K_LUGAR = 200 };
static const char *rj_nombres[] = { "Despertar", "Trabajo", "Escuela", "Medicina", "Recordatorio" }, *rj_sonidos[] = { "amanecer", "campana", "digital", "suave" }, *rj_son_n[] = { "Amanecer", "Campana", "Digital", "Suave" };
static const int rj_rapido[] = { 1, 3, 5, 10, 15, 20, 30, 45, 60 }, rj_snooze[] = { 5, 9, 10, 15 };
static const struct { const char *id, *n; } rj_zonas[] = { { "auto", "Automática, según la ubicación" }, { "America/Mexico_City", "Centro (Ciudad de México)" }, { "America/Hermosillo", "Sonora (Hermosillo)" }, { "America/Mazatlan", "Pacífico (Mazatlán, La Paz)" }, { "America/Tijuana", "Noroeste (Tijuana)" }, { "America/Cancun", "Sureste (Cancún)" }, { "America/Chihuahua", "Chihuahua" }, { "America/Ciudad_Juarez", "Ciudad Juárez" }, { "America/Matamoros", "Frontera noreste (Matamoros)" } };
#define NZON ((int)(sizeof rj_zonas / sizeof *rj_zonas))
static void rj_op(Rory *r, const char *op, int id) { event(r, "{\"ev\":\"reloj\",\"op\":\"%s\",\"id\":%d}", op, id); dirty(r); }
static void rj_dias(int d, char *o, size_t n) {
    static const char *c[] = { "lun", "mar", "mié", "jue", "vie", "sáb", "dom" }; if (!d) { snprintf(o, n, "Una vez"); return; } if (d == 127) { snprintf(o, n, "Todos los días"); return; } if (d == 31) { snprintf(o, n, "Lunes a viernes"); return; } if (d == 96) { snprintf(o, n, "Fin de semana"); return; }
    *o = 0; for (int i = 0; i < 7; i++) if (d >> i & 1) { size_t k = strlen(o); snprintf(o + k, n - k, "%s%s", k ? ", " : "", c[i]); }
}
static double rj_resta(Rory *r, const UiTemp *t) { return t->pausa ? t->resta : MAX(0, (t->fin - r->now) / 1000); }
static void rj_cuenta(double s, char *o, size_t n) { int k = (int)ceil(s - .05); if (k >= 3600) snprintf(o, n, "%d:%02d:%02d", k / 3600, k / 60 % 60, k % 60); else snprintf(o, n, "%02d:%02d", k / 60, k % 60); }
static void rj(Rory *r, int a) {
    UiReloj *u = &r->rj; UiAlarma *e = &u->e; int id;
    if (a < K_PEST + 3) { u->pest = a; r->scroll[APP_CLOCK] = 0; }
    else if (a == K_NUEVA) { if (u->na >= 12) { toast(r, "Ya hay 12 alarmas"); return; } memset(e, 0, sizeof *e); e->h = 7; e->on = 1; strcpy(e->sonido, "amanecer"); u->edita = 1; u->confirma = 0; }
    else if (a == K_CANCELA) u->edita = 0;
    else if (a == K_GUARDA) {
        Buf b = { 0 }, c = { 0 }; buf_q(&b, e->nombre); buf_f(&c, "{\"ev\":\"reloj\",\"op\":\"alarma\",\"id\":%d,\"h\":%d,\"m\":%d,\"dias\":%d,\"on\":true,\"sonido\":\"%s\",\"nombre\":%s}", e->id, e->h, e->m, e->dias, e->sonido, b.p); event(r, "%s", c.p); free(b.p); free(c.p); u->edita = 0;
        int h = r->tm.tm_hour * 60 + r->tm.tm_min, f = e->h * 60 + e->m - h; char m[80]; if (f <= 0) f += 1440; if (e->dias) snprintf(m, sizeof m, "Alarma guardada"); else snprintf(m, sizeof m, "Sonará dentro de %d h %02d min", f / 60, f % 60); toast(r, m);
    } else if (a == K_BORRA) { if (u->confirma && r->now - u->confirma < 4000) { rj_op(r, "alarma_quitar", e->id); u->edita = 0; toast(r, "Alarma eliminada"); } else u->confirma = r->now; }
    else if (a == K_HMENOS || a == K_HMAS) e->h = (e->h + (a == K_HMAS ? 1 : 23)) % 24;
    else if (a >= K_MIN10 && a <= K_MAS10) { static const int d[] = { -10, -1, 1, 10 }; e->m = (e->m + d[a - K_MIN10] + 60) % 60; }
    else if (a >= K_DIA && a < K_DIA + 7) e->dias ^= 1 << (a - K_DIA);
    else if (a >= K_NOMBRE && a < K_NOMBRE + 5) { const char *n = rj_nombres[a - K_NOMBRE]; if (!strcmp(e->nombre, n)) *e->nombre = 0; else snprintf(e->nombre, sizeof e->nombre, "%s", n); }
    else if (a >= K_SONIDO && a < K_SONIDO + 4) { strcpy(e->sonido, rj_sonidos[a - K_SONIDO]); event(r, "{\"ev\":\"reloj\",\"op\":\"probar\",\"sonido\":\"%s\"}", e->sonido); }
    else if (a >= K_SNOOZE && a < K_SNOOZE + 4) { u->posponer = rj_snooze[a - K_SNOOZE]; event(r, "{\"ev\":\"reloj\",\"op\":\"ajustes\",\"posponer\":%d}", u->posponer); }
    else if (a >= K_RAPIDO && a < K_RAPIDO + 9) { if (u->nt >= 8) toast(r, "Ya hay 8 temporizadores"); else event(r, "{\"ev\":\"reloj\",\"op\":\"temp\",\"s\":%d}", rj_rapido[a - K_RAPIDO] * 60); }
    else if (a == K_TSUMA) u->minutos = MIN(720, u->minutos + (u->minutos >= 60 ? 15 : u->minutos >= 20 ? 5 : 1)); else if (a == K_TRESTA) u->minutos = MAX(1, u->minutos - (u->minutos > 60 ? 15 : u->minutos > 20 ? 5 : 1));
    else if (a == K_TINICIA) { if (u->nt >= 8) toast(r, "Ya hay 8 temporizadores"); else event(r, "{\"ev\":\"reloj\",\"op\":\"temp\",\"s\":%d}", u->minutos * 60); }
    else if (a >= K_EDITA && a < K_EDITA + u->na) { *e = u->a[a - K_EDITA]; u->edita = 1; u->confirma = 0; }
    else if (a >= K_ON && a < K_ON + u->na) { UiAlarma *q = &u->a[a - K_ON]; q->on = !q->on; event(r, "{\"ev\":\"reloj\",\"op\":\"alarma_on\",\"id\":%d,\"on\":%s}", q->id, q->on ? "true" : "false"); }
    else if (a >= K_TPAUSA && a < K_TPAUSA + u->nt) rj_op(r, "temp_pausa", u->t[a - K_TPAUSA].id);
    else if (a >= K_TMAS && a < K_TMAS + u->nt) { id = u->t[a - K_TMAS].id; event(r, "{\"ev\":\"reloj\",\"op\":\"temp_mas\",\"id\":%d,\"s\":60}", id); }
    else if (a >= K_TQUITA && a < K_TQUITA + u->nt) rj_op(r, "temp_quitar", u->t[a - K_TQUITA].id);
    else if (a == K_VISTAS) { u->np = 0; rj_op(r, "vistas", 0); } else if (a == K_PARAR) rj_op(r, "parar", 0); else if (a == K_POSPONER) rj_op(r, "posponer", 0);
    else if (a == K_ZONAS) u->zonas = !u->zonas;
    else if (a >= K_ZONA && a < K_ZONA + NZON) { event(r, "{\"ev\":\"clima\",\"op\":\"zona\",\"n\":\"%s\"}", rj_zonas[a - K_ZONA].id); u->zonas = 0; toast(r, "Zona horaria cambiada"); }
    else if (a >= K_LUGAR && a < K_LUGAR + NLUG) { int i = a - K_LUGAR; LOC; event(r, "{\"ev\":\"clima\",\"op\":\"lugar\",\"n\":\"%s\",\"lat\":%.2f,\"lon\":%.2f}", lugares[i].n, lugares[i].la, lugares[i].lo); UNLOC; snprintf(r->wx.place, sizeof r->wx.place, "%s", lugares[i].n); toast(r, "Ubicación cambiada"); }
    dirty(r);
}
static void rj_vol(Rory *r, int a, float v, int done) { (void)a; r->rj.volumen = 25 + (int)(CL(v, 0, 1) * 75 + .5f); dirty(r); if (done) { event(r, "{\"ev\":\"reloj\",\"op\":\"ajustes\",\"volumen\":%d}", r->rj.volumen); event(r, "{\"ev\":\"reloj\",\"op\":\"probar\",\"sonido\":\"amanecer\"}"); } }

static void rj_editor(Rory *r) {
    UiReloj *u = &r->rj; UiAlarma *e = &u->e; Th t = th(r); char b[32]; float x = 456, w = W - x - 32;
    g_icon(&r->g, 36, 42, 0xF0141, 34, t.text); float tw = txt(r, 60, 42, A_LEFT, e->id ? "Editar alarma" : "Nueva alarma", 600, 25, 0, t.text); hot(r, 0, 0, 74 + tw, 78, rj, K_CANCELA);
    g_rrect(&r->g, 32, 84, 400, 370, r->cfg.corner, t.card); snprintf(b, sizeof b, "%02d:%02d", e->h, e->m); txt(r, 232, 160, A_CENTER, b, 300, 110, 0, t.text);
    txt(r, 56, 262, A_LEFT, "Hora", 500, 17, 0, t.sub); button(r, 150, 234, 120, 56, NULL, 0xF0374, 0, rj, K_HMENOS); button(r, 290, 234, 120, 56, NULL, 0xF0415, 0, rj, K_HMAS);
    txt(r, 56, 332, A_LEFT, "Minuto", 500, 17, 0, t.sub); static const char *q[] = { "−10", "−1", "+1", "+10" }; for (int i = 0; i < 4; i++) button(r, 150 + i * 66, 304, 60, 56, q[i], 0, 0, rj, K_MIN10 + i);
    if (e->id) { int c = u->confirma && r->now - u->confirma < 4000; button(r, 56, 384, 352, 50, c ? "Toca otra vez para eliminar" : "Eliminar alarma", 0xF01B4, c, rj, K_BORRA); }
    txt(r, x, 98, A_LEFT, "Repetir", 500, 15, 0, t.sub); static const char *d[] = { "L", "M", "X", "J", "V", "S", "D" }; for (int i = 0; i < 7; i++) button(r, x + i * (w + 8) / 7, 114, (w + 8) / 7 - 8, 50, d[i], 0, e->dias >> i & 1, rj, K_DIA + i);
    txt(r, x, 188, A_LEFT, "Nombre", 500, 15, 0, t.sub); for (int i = 0; i < 5; i++) { float bw = i < 3 ? (w - 16) / 3 : (w - 8) / 2, bx = i < 3 ? x + i * (bw + 8) : x + (i - 3) * (bw + 8); button(r, bx, i < 3 ? 204 : 256, bw, 46, rj_nombres[i], 0, !strcmp(e->nombre, rj_nombres[i]), rj, K_NOMBRE + i); }
    txt(r, x, 322, A_LEFT, "Sonido (toca para oírlo)", 500, 15, 0, t.sub); for (int i = 0; i < 4; i++) { float bw = (w - 24) / 4; button(r, x + i * (bw + 8), 338, bw, 46, rj_son_n[i], 0, !strcmp(e->sonido, rj_sonidos[i]), rj, K_SONIDO + i); }
    button(r, x, 402, (w - 8) / 2, 52, "Cancelar", 0, 0, rj, K_CANCELA); button(r, x + (w + 8) / 2, 402, (w - 8) / 2, 52, "Guardar", 0xF012C, 1, rj, K_GUARDA);
}
static void app_reloj(Rory *r) {
    UiReloj *u = &r->rj; Gfx *g = &r->g; Th t = th(r); char b[160], d[80]; if (u->edita) { rj_editor(r); return; }
    header(r, "Reloj", NULL); static const char *p[] = { "Alarmas", "Temporizadores", "Opciones" }; segment(r, 250, 22, 500, p, 3, u->pest, rj, K_PEST);
    if (u->caido || !u->hay) { empty(r, 0xF0020, u->caido ? "El servicio de alarmas no responde" : "Preparando las alarmas", u->caido ? "Se está intentando reiniciar. Mientras tanto no sonará ninguna alarma." : ""); return; }
    Clip o = clip(r, 0, 78, W, H - 78 - 18); float y0 = 88 - r->scroll[APP_CLOCK], y = y0;
    if (u->pest == 0) {
        if (!u->fiable) { txt(r, 40, y + 14, A_LEFT, "Todavía no se sabe la hora: las alarmas esperan a la hora de la red.", 500, 16, 0, 0xffffc65c); y += 38; }
        if (!u->guardado) { txt(r, 40, y + 14, A_LEFT, "No se pudo guardar: los cambios se perderían al apagar.", 500, 16, 0, 0xffff7b80); y += 38; }
        if (u->np) { float h = 28 + u->np * 26; g_rrect(g, 32, y, W - 64, h, r->cfg.corner, t.card2); for (int i = 0; i < u->np; i++) txt(r, 56, y + 27 + i * 26, A_LEFT, u->per[i], 500, 16, 700, t.text); button(r, W - 32 - 146, y + h / 2 - 22, 130, 44, "Entendido", 0, 1, rj, K_VISTAS); y += h + 10; }
        button(r, 32, y, W - 64, 54, "Nueva alarma", 0xF0024, 0, rj, K_NUEVA); y += 64;
        for (int i = 0; i < u->na; i++, y += 84) {
            UiAlarma *a = &u->a[i]; uint32_t c = a->on ? t.text : t.sub; g_rrect(g, 32, y, W - 64, 74, r->cfg.corner, t.card); if (pressed(r, 32, y, W - 190, 74)) g_rrect(g, 32, y, W - 64, 74, r->cfg.corner, rgba(t.text, .08f));
            snprintf(b, sizeof b, "%02d:%02d", a->h, a->m); txt(r, 56, y + 37, A_LEFT, b, 400, 42, 0, c); rj_dias(a->dias, d, sizeof d); txt(r, 210, y + 26, A_LEFT, *a->nombre ? a->nombre : "Alarma", 600, 18, 560, c); snprintf(b, sizeof b, "%s%s", a->posp ? "Pospuesta · " : "", d); txt(r, 210, y + 50, A_LEFT, b, 400, 15, 560, t.sub);
            hot(r, 32, y, W - 190, 74, rj, K_EDITA + i); toggle(r, W - 32 - 78, y + 37, a->on, rj, K_ON + i);
        }
        if (!u->na) txt(r, W / 2.f, y + 60, A_CENTER, "No hay alarmas. Suenan aunque no haya Internet ni laptop.", 400, 17, 0, t.sub);
    } else if (u->pest == 1) {
        for (int i = 0; i < 9; i++) { snprintf(b, sizeof b, "%d min", rj_rapido[i]); button(r, 32 + i % 3 * 132, y + i / 3 * 62, 124, 54, b, 0, 0, rj, K_RAPIDO + i); }
        float q = y + 200; if (!u->minutos) u->minutos = 25;
        g_rrect(g, 32, q, 388, 136, r->cfg.corner, t.card); button(r, 48, q + 12, 74, 54, NULL, 0xF0374, 0, rj, K_TRESTA); button(r, 330, q + 12, 74, 54, NULL, 0xF0415, 0, rj, K_TSUMA); if (u->minutos >= 60) snprintf(b, sizeof b, "%d h %02d min", u->minutos / 60, u->minutos % 60); else snprintf(b, sizeof b, "%d min", u->minutos); txt(r, 226, q + 39, A_CENTER, b, 600, 26, 200, t.text); button(r, 48, q + 76, 356, 48, "Iniciar", 0xF040A, 1, rj, K_TINICIA);
        for (int i = 0; i < u->nt; i++, y += 112) {
            UiTemp *k = &u->t[i]; double s = rj_resta(r, k); float x = 440, w = W - x - 32, f = k->total ? CL((float)(s / k->total), 0, 1) : 0; g_rrect(g, x, y, w, 102, r->cfg.corner, t.card); rj_cuenta(s, b, sizeof b); txt(r, x + 24, y + 42, A_LEFT, b, 400, 44, 0, k->pausa ? t.sub : t.text);
            if (k->total >= 3600) snprintf(b, sizeof b, "%s de %d h %02d min", *k->nombre ? k->nombre : "Temporizador", k->total / 3600, k->total / 60 % 60); else snprintf(b, sizeof b, "%s de %d min", *k->nombre ? k->nombre : "Temporizador", MAX(1, k->total / 60)); txt(r, x + 24, y + 76, A_LEFT, b, 400, 14, 200, t.sub); g_rrect(g, x + 20, y + 92, w - 40, 4, 2, t.card2); if (f > 0) g_rrect(g, x + 20, y + 92, MAX(4, (w - 40) * f), 4, 2, t.accent);
            button(r, x + w - 226, y + 20, 64, 54, NULL, k->pausa ? 0xF040A : 0xF03E4, 0, rj, K_TPAUSA + i); button(r, x + w - 154, y + 20, 64, 54, "+1", 0, 0, rj, K_TMAS + i); button(r, x + w - 82, y + 20, 64, 54, NULL, 0xF0156, 0, rj, K_TQUITA + i);
        }
        if (!u->nt) txt(r, 684, 250, A_CENTER, "Ningún temporizador en marcha", 400, 17, 0, t.sub); y = MAX(y, y0 + 350);
    } else {
        g_rrect(g, 32, y, W - 64, 250, r->cfg.corner, t.card); txt(r, 60, y + 44, A_LEFT, "Volumen de las alarmas", 500, 18, 0, t.text); slider(r, 470, y + 22, 430, 46, (u->volumen - 25) / 75.f, 0xF0020, 0, rj_vol, 0);
        txt(r, 60, y + 76, A_LEFT, "Empieza bajo y sube durante medio minuto. Nunca queda en silencio.", 400, 14, 0, t.sub); static const char *n[] = { "5 min", "9 min", "10 min", "15 min" }; int k = -1; for (int i = 0; i < 4; i++) if (rj_snooze[i] == u->posponer) k = i;
        txt(r, 60, y + 134, A_LEFT, "Posponer", 500, 18, 0, t.text); segment(r, 470, y + 114, 430, n, 4, k, rj, K_SNOOZE); txt(r, 60, y + 182, A_LEFT, "Los botones de volumen posponen la alarma que suena; para apagarla, toca «Detener».", 400, 14, 0, t.sub); txt(r, 60, y + 208, A_LEFT, "Si nadie contesta, deja de sonar a los 10 minutos y queda un aviso.", 400, 14, 0, t.sub); y += 260;
    }
    r->g.clip = o; r->smax = MAX(0, y - y0 + 10 - (H - 78 - 28));
}
static void draw_suena(Rory *r) { /* por encima de todo; ningún otro toque llega a la interfaz */
    UiReloj *u = &r->rj; if (!u->s.tipo) return;
    Gfx *g = &r->g; Th t = th(r); char b[96]; int al = u->s.tipo == 1; float k = .5f + .5f * sinf((float)((r->now - u->s.desde) * .004)); r->nhot = 0; g_glass(g, 0, 0, W, H, 0, rgba(t.tint, .86f)); hot(r, 0, 0, W, H, rj, K_NADA);
    g_icon(g, W / 2.f, 84, al ? 0xF0020 : 0xF13AB, 64 + 8 * k, t.accent); if (al) snprintf(b, sizeof b, "%02d:%02d", r->tm.tm_hour, r->tm.tm_min); else snprintf(b, sizeof b, "Listo"); txt(r, W / 2.f, 184, A_CENTER, b, 300, 112, 0, t.text);
    if (al) snprintf(b, sizeof b, "%s de las %02d:%02d", *u->s.nombre ? u->s.nombre : "Alarma", u->s.h, u->s.m); else if (u->s.total >= 60) snprintf(b, sizeof b, "Temporizador de %d min", u->s.total / 60); else snprintf(b, sizeof b, "Temporizador"); txt(r, W / 2.f, 270, A_CENTER, b, 500, 24, 860, t.text);
    if (al) { snprintf(b, sizeof b, "Posponer %d min", u->posponer); button(r, 60, 326, 410, 110, b, 0xF068E, 0, rj, K_POSPONER); button(r, 490, 326, 410, 110, "Detener", 0xF012C, 1, rj, K_PARAR); } else button(r, 240, 326, 480, 110, "Detener", 0xF012C, 1, rj, K_PARAR);
}
static void rj_abre(Rory *r, int a) { r->rj.edita = 0; r->rj.pest = a; open_app(r, APP_CLOCK); }
static void draw_reloj_marca(Rory *r) { /* en inicio: el temporizador más cercano, la próxima alarma o un aviso de alarma perdida */
    UiReloj *u = &r->rj; if (r->edit || r->studio || !u->hay) return;
    Gfx *g = &r->g; Th t = th(r); char b[40]; uint32_t ic = 0xF13AB; int pe = 1; double s = 1e18; for (int i = 0; i < u->nt; i++) if (!u->t[i].pausa) s = MIN(s, rj_resta(r, &u->t[i]));
    if (s < 1e17) rj_cuenta(s, b, sizeof b); else if (u->np) { snprintf(b, sizeof b, "No sonó"); ic = 0xF0020; pe = 0; } else if (u->prox && u->prox - r->epoca < 86400) { time_t q = (time_t)u->prox; struct tm k; localtime_r(&q, &k); snprintf(b, sizeof b, "%02d:%02d", k.tm_hour, k.tm_min); ic = 0xF0020; pe = 0; } else return;
    float w = txt_w(r, b, 600, 18) + 62; const float px[] = { 24, W - 24 - w, 24, W - 24 - w }, py[] = { 412, 412, 26, 26 };
    for (int i = 0; i < 4; i++) if (hueco(r, px[i], py[i], w, 44)) { g_glass(g, px[i], py[i], w, 44, 22, rgba(t.tint, .7f)); g_icon(g, px[i] + 25, py[i] + 22, ic, 22, u->np && !pe ? 0xffffc65c : t.text); txt(r, px[i] + 44, py[i] + 22, A_LEFT, b, 600, 18, 0, t.text); hot(r, px[i] - 10, py[i] - 8, w + 20, 60, rj_abre, pe); return; }
}
static void rj_datos(Rory *r, const Json *o) {
    UiReloj *u = &r->rj; const Json *k; if (json_bool(o, "caido", 0)) { u->caido = 1; u->s.tipo = 0; return; }
    int antes = u->s.tipo; u->hay = 1; u->caido = 0; u->fiable = json_bool(o, "fiable", 0); u->guardado = json_bool(o, "guardado", 1); u->volumen = (int)json_num(o, "volumen", 60); u->posponer = (int)json_num(o, "posponer", 9); u->prox = json_num(o, "proxima", 0); u->na = u->nt = u->np = 0;
    if ((k = json_get(o, "alarmas"))) for (k = k->kid; k && u->na < 12; k = k->next) { UiAlarma *a = &u->a[u->na++]; a->id = (int)json_num(k, "id", 0); a->h = (int)json_num(k, "h", 0); a->m = (int)json_num(k, "m", 0); a->dias = (int)json_num(k, "dias", 0); a->on = json_bool(k, "on", 0); a->posp = json_bool(k, "posp", 0); a->prox = json_num(k, "prox", 0); STR(a->nombre, k, "nombre"); STR(a->sonido, k, "sonido"); }
    if ((k = json_get(o, "temps"))) for (k = k->kid; k && u->nt < 8; k = k->next) { UiTemp *a = &u->t[u->nt++]; a->id = (int)json_num(k, "id", 0); a->total = (int)json_num(k, "total", 0); a->pausa = json_bool(k, "pausa", 0); a->resta = json_num(k, "resta", 0); a->fin = r->now + a->resta * 1000; STR(a->nombre, k, "nombre"); }
    if ((k = json_get(o, "perdidas"))) for (k = k->kid; k && u->np < 4; k = k->next) if (k->t == 's') snprintf(u->per[u->np++], sizeof u->per[0], "%s", k->s);
    memset(&u->s, 0, sizeof u->s); if ((k = json_get(o, "suena"))) { u->s.tipo = (int)json_num(k, "tipo", 0); u->s.h = (int)json_num(k, "h", 0); u->s.m = (int)json_num(k, "m", 0); u->s.total = (int)json_num(k, "total", 0); STR(u->s.nombre, k, "nombre"); u->s.desde = r->now; }
    if (u->s.tipo && !antes) { r->down = 0; r->mode = M_NONE; if (r->ctl.v < 1) r->ctl.to = 0; }
}
static void zona_datos(Rory *r, const Json *o) { STR(r->rj.zona, o, "n"); r->rj.zona_auto = json_bool(o, "auto", 1); r->base_dirty = 1; }
static void clima_ajustes(Rory *r, float *y) {
    Th t = th(r); char b[160]; UiReloj *u = &r->rj;
    snprintf(b, sizeof b, "%s", *u->zona ? u->zona : "Sin datos"); for (int i = 1; i < NZON; i++) if (!strcmp(u->zona, rj_zonas[i].id)) snprintf(b, sizeof b, "%s", rj_zonas[i].n);
    txt(r, 320, *y + 22, A_LEFT, "Zona horaria", 600, 19, 0, t.text); txt(r, W - 82, *y + 22, A_RIGHT, b, 500, 16, 380, t.sub); g_icon(&r->g, W - 58, *y + 22, u->zonas ? 0xF0143 : 0xF0140, 24, t.sub); hot(r, 300, *y, W - 340, 62, rj, K_ZONAS);
    txt(r, 320, *y + 48, A_LEFT, u->zona_auto ? "Automática: sigue a la ubicación. Toca para cambiarla." : "Elegida a mano. Toca para cambiarla.", 400, 14, W - 370, t.sub); *y += 72;
    for (int i = 0; u->zonas && i < NZON; i++) { float cy = *y + 22; int si = i ? !u->zona_auto && !strcmp(u->zona, rj_zonas[i].id) : u->zona_auto; if (si) g_rrect(&r->g, 306, *y, W - 346, 44, MIN(16, r->cfg.corner), t.card2); g_icon(&r->g, 332, cy, 0xF0150, 20, si ? t.accent : t.sub); txt(r, 356, cy, A_LEFT, rj_zonas[i].n, si ? 600 : 400, 16, 500, t.text); hot(r, 300, *y, W - 340, 44, rj, K_ZONA + i); *y += 44; }
    if (u->zonas) *y += 16;
    txt(r, 320, *y + 22, A_LEFT, "Ubicación", 600, 19, 0, t.text); txt(r, W - 48, *y + 22, A_RIGHT, *r->wx.place ? r->wx.place : "Sin elegir", 500, 16, 380, t.sub);
    if (*r->wx.motivo) snprintf(b, sizeof b, "%s", r->wx.motivo); else snprintf(b, sizeof b, "Se consulta cada diez minutos en Open-Meteo, con la ubicación aproximada."); txt(r, 320, *y + 50, A_LEFT, b, 400, 14, W - 370, t.sub); *y += 70;
    for (int i = 0; i < NLUG; i++) { float cy = *y + 22; int si = !strcmp(r->wx.place, lugares[i].n); if (si) g_rrect(&r->g, 306, *y, W - 346, 44, MIN(16, r->cfg.corner), t.card2); g_icon(&r->g, 332, cy, 0xF034E, 20, si ? t.accent : t.sub); txt(r, 356, cy, A_LEFT, lugares[i].n, si ? 600 : 400, 16, 500, t.text); hot(r, 300, *y, W - 340, 44, rj, K_LUGAR + i); *y += 44; }
}
