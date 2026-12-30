import sys
D=sys.argv[1]
def ed(f,*R):
    s=open(D+f).read()
    for a,b in R:
        assert s.count(a)==1,(s.count(a),a[:90]); s=s.replace(a,b)
    open(D+f,'w').write(s)
ed('/engine/config.h',('APP_WEATHER, APP_SETTINGS','APP_WEATHER, APP_CLOCK, APP_SETTINGS'))
ed('/engine/config.c',('"media", "weather", "settings"','"media", "weather", "clock", "settings"'),('"Multimedia", "Clima", "Ajustes"','"Multimedia", "Clima", "Reloj", "Ajustes"'),('{ 0xF015F, 0xF0163 },','{ 0xF015F, 0xF0163 }, { 0xF0020, 0xF13AB },'),('0xff3b9ee0, 0xff69717f','0xff3b9ee0, 0xff2fa58a, 0xff69717f'),
 ('c->dock.n = 4; c->dock.items[0] = APP_ASSISTANT; c->dock.items[1] = APP_LIGHTS; c->dock.items[2] = APP_MEDIA; c->dock.items[3] = APP_SETTINGS;','c->dock.n = 6; c->dock.items[0] = APP_ASSISTANT; c->dock.items[1] = APP_LIGHTS; c->dock.items[2] = APP_MEDIA; c->dock.items[3] = APP_WEATHER; c->dock.items[4] = APP_CLOCK; c->dock.items[5] = APP_SETTINGS;'))
ed('/engine/ui.c',('#include "avisos.h"\n','#include "avisos.h"\n#include "reloj.h"\n'),('#define PAGES 8','#define PAGES 9'),
 ('char icon[16], desc[40], place[40];','char icon[16], desc[40], place[64], motivo[96]; int viejo, edad;'),
 ('    Light lights[MAX_LIGHTS];','    UiReloj rj; double epoca;\n    Light lights[MAX_LIGHTS];'),
 ('#define LOC locale_t','/* LOC y UNLOC: arriba */\n#define LOC_ locale_t'),('#define UNLOC uselocale(old_loc)\n',''),
 ('#define STR(d, j, k) snprintf(d, sizeof d, "%s", json_str(j, k, ""))\n',''),
 ('/* ---------- utilidades ---------- */\n','/* ---------- utilidades ---------- */\n#define LOC locale_t old_loc = uselocale(r->c_loc)\n#define UNLOC uselocale(old_loc)\n#define STR(d, j, k) snprintf(d, sizeof d, "%s", json_str(j, k, ""))\n'),
 ('"Elige tu ubicación en Rory Home Studio."','*r->wx.motivo ? r->wx.motivo : "Elige tu ubicación en Ajustes › Clima."'),
 ('txt(r, 52, 390, A_LEFT, b, 400, 15, 300, t.sub);','txt(r, 52, 390, A_LEFT, b, 400, 15, 300, t.sub);\n    if (!r->wx.demo) { if (r->wx.viejo) snprintf(b, sizeof b, "Pronóstico de hace %d h · sin conexión", MAX(1, r->wx.edad / 60)); else if (r->wx.edad < 1) snprintf(b, sizeof b, "Actualizado ahora"); else snprintf(b, sizeof b, "Actualizado hace %d min", r->wx.edad); txt(r, 52, 420, A_LEFT, b, 500, 13, 310, r->wx.viejo ? 0xffffc65c : t.sub); txt(r, 52, 442, A_LEFT, "Datos: Open-Meteo.com (CC BY 4.0)", 400, 12, 310, t.sub); }'),
 ('"Sistema", "Avisos" }','"Sistema", "Avisos", "Clima" }'),('0xF02FD, 0xF009A };\n    static const int orden','0xF02FD, 0xF009A, 0xF0595 };\n    static const int orden'),('{ 0, 1, 2, 3, 4, 7, 5, 6 }','{ 0, 1, 2, 3, 4, 8, 7, 5, 6 }'),
 ('float y = 80 + q * 47;','float y = 80 + q * 41.5f;'),('g_rrect(g, 24, y, 246, 45,','g_rrect(g, 24, y, 246, 40,'),('g_icon(g, 50, y + 22.5f, pi[i], 24,','g_icon(g, 50, y + 20, pi[i], 24,'),('txt(r, 76, y + 22.5f, A_LEFT, pg[i],','txt(r, 76, y + 20, A_LEFT, pg[i],'),('hot(r, 24, y, 246, 47, opt, O_PAGE + i)','hot(r, 24, y, 246, 41.5f, opt, O_PAGE + i)'),
 ('    case 7: page_avisos(','    case 8: clima_ajustes(r, &y); break;\n    case 7: page_avisos('),
 ('static void app_settings(Rory *r) {','#include "reloj_ui.h"\nstatic void app_settings(Rory *r) {'),
 ('case APP_WEATHER: app_weather(r); break; case APP_AVISOS','case APP_WEATHER: app_weather(r); break; case APP_CLOCK: app_reloj(r); break; case APP_AVISOS'),
 ('draw_marca(r); draw_dock(r);','draw_marca(r); draw_reloj_marca(r); draw_dock(r);'),
 ('draw_ctl(r); draw_sheet(r);','draw_ctl(r); draw_sheet(r); draw_suena(r);'),
 ('if (r->mode == M_PEND && type == 1 &&','if (r->mode == M_PEND && type == 1 && !r->rj.s.tipo &&'),
 ('else if (home && !r->press.w) { r->dock.to = 0; r->dockedit = 0; }','else if (home && !r->press.w) {\n            int in = r->dock.to > 0 || r->dock.v > .02f || r->edit || r->studio ? -1 : 0; r->dock.to = 0; r->dockedit = 0; /* tocar el reloj o el clima de inicio abre su aplicación */\n            if (!in) for (int i = 0; i < r->cfg.nel; i++) { El *e = &r->cfg.el[i]; if (!e->visible || !in_el(e, x, y, 6)) continue; if (e->type == E_CLOCK) { rj_abre(r, 0); break; } if (e->type == E_WEATHER || e->type == E_FORECAST) { open_app(r, APP_WEATHER); break; } }\n        }'),
 ('r->wx.nh = r->wx.nd = 0;','STR(r->wx.motivo, o, "motivo"); r->wx.viejo = json_bool(o, "viejo", 0); r->wx.edad = (int)json_num(o, "edad", 0); r->wx.nh = r->wx.nd = 0;'),
 ('    if ((o = json_get(j, "laptops")))','    if ((o = json_get(j, "reloj"))) rj_datos(r, o);\n    if ((o = json_get(j, "laptops")))'),
 ('localtime_r(&t, &r->tm); avisos_paso(r, epoch);\n','localtime_r(&t, &r->tm); r->epoca = epoch; avisos_paso(r, epoch);\n'),
 ('    if (r->confirm && r->now - r->confirm_t > 4000) dirty(r);\n','    if (r->confirm && r->now - r->confirm_t > 4000) dirty(r);\n    if (r->rj.s.tipo) dirty(r);\n    else if (r->tm.tm_sec != r->last_sec && ((r->app.v < 1 && r->rj.nt) || (r->app.v > 0 && r->appid == APP_CLOCK && (r->rj.nt || r->rj.confirma)))) dirty(r);\n'),
 ('return rory_busy(r) ? 0 :','return r->rj.s.tipo ? 60 : rory_busy(r) ? 0 :'))
