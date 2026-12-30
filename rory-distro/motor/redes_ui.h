/* Ajustes › Redes Wi-Fi: lista, ficha de cada red y teclado para la contraseña. Se incluye dentro de ui.c.
 * Aquí solo se dibuja y se pide: quien toca el Wi-Fi es rory-wifi, que lanza rory-hw. */
enum { WF_NADA, WF_BUSCA, WF_UNE, WF_OLVIDA };
enum { WA_BUSCA, WA_LISTA, WA_UNE, WA_CLAVE, WA_OLVIDA, WA_ABRE, WA_FILA = 20 };
enum { WK_MAYUS = 200, WK_BORRA, WK_SIMB, WK_UNE, WK_VER, WK_SALE };
#define PAG_REDES 9
static void wf_cierra(Rory *r) { UiRedes *w = &r->wf; w->det = w->tecl = 0; w->quita = 0; *w->aviso = 0; explicit_bzero(w->clave, sizeof w->clave); }
static void wf_pide(Rory *r, int fase) {
    UiRedes *w = &r->wf; if (w->fase && (w->fase != WF_BUSCA || fase == WF_BUSCA)) return; /* rory-hw guarda la petición hasta que acabe la búsqueda */
    w->fase = fase; w->pedido = r->now; if (fase != WF_BUSCA) *w->aviso = 0;
    if (fase == WF_BUSCA) event(r, "{\"ev\":\"wifi\",\"op\":\"busca\"}");
    else if (fase == WF_OLVIDA) event(r, "{\"ev\":\"wifi\",\"op\":\"olvida\",\"id\":\"%s\"}", w->s.id);
    else { Buf b = { 0 }; buf_q(&b, w->tecl ? w->clave : ""); event(r, "{\"ev\":\"wifi\",\"op\":\"une\",\"id\":\"%s\",\"abierta\":%s,\"clave\":%s}", w->s.id, !w->tecl && !w->s.seg && !w->s.guardada ? "true" : "false", b.p); explicit_bzero(b.p, b.n); free(b.p); }
    dirty(r);
}
static void wf_teclea(Rory *r) { UiRedes *w = &r->wf; w->tecl = 1; w->capa = w->mayus = w->ver = 0; *w->aviso = 0; explicit_bzero(w->clave, sizeof w->clave); }
static void wf_opt(Rory *r, int a) {
    UiRedes *w = &r->wf;
    if (a == WA_ABRE) { r->page = PAG_REDES; open_app(r, APP_SETTINGS); return; }
    if (a == WA_LISTA) { if (w->fase != WF_UNE) wf_cierra(r); }
    else if (w->fase > WF_BUSCA) return;
    else if (a == WA_BUSCA) { *w->aviso = 0; wf_pide(r, WF_BUSCA); }
    else if (a == WA_UNE) wf_pide(r, WF_UNE);
    else if (a == WA_CLAVE) wf_teclea(r);
    else if (a == WA_OLVIDA) { if (w->quita && r->now - w->quita < 4000) { w->quita = 0; wf_pide(r, WF_OLVIDA); } else w->quita = r->now; }
    else if (a >= WA_FILA && a < WA_FILA + w->n) { w->s = w->v[a - WA_FILA]; w->det = 1; w->quita = 0; *w->aviso = 0; if (w->s.seg == 1 && !w->s.guardada) wf_teclea(r); }
    dirty(r);
}
static void wf_tecla(Rory *r, int a) {
    UiRedes *w = &r->wf; size_t n = strlen(w->clave); dirty(r);
    if (a == WK_VER) { w->ver = !w->ver; return; }
    if (w->fase == WF_UNE) return;
    if (a == WK_SALE) { if (w->s.guardada) { wf_teclea(r); w->tecl = 0; } else wf_cierra(r); }
    else if (a == WK_MAYUS) { if (w->capa) w->capa = 3 - w->capa; else w->mayus = (w->mayus + 1) % 3; }
    else if (a == WK_SIMB) { w->capa = !w->capa; w->mayus = 0; }
    else if (a == WK_BORRA) { if (n) w->clave[n - 1] = 0; *w->aviso = 0; }
    else if (a == WK_UNE) { if (n < 8) snprintf(w->aviso, sizeof w->aviso, "La contraseña tiene al menos 8 caracteres."); else wf_pide(r, WF_UNE); }
    else if (a >= 32 && a < 127 && n < 64) { w->clave[n] = (char)a; w->clave[n + 1] = 0; *w->aviso = 0; if (w->mayus == 1) w->mayus = 0; }
}
static void wf_vacia(Rory *r, int a) { if (a == WK_BORRA && r->wf.fase != WF_UNE) explicit_bzero(r->wf.clave, sizeof r->wf.clave); r->mode = M_DEAD; dirty(r); }
static void wf_datos(Rory *r, const Json *o) {
    UiRedes *w = &r->wf; const Json *k = json_get(o, "lista"); const char *op = json_str(o, "op", ""), *m = json_str(o, "motivo", ""); char b[128] = "";
    int aqui = r->app.to > 0 && r->appid == APP_SETTINGS && r->page == PAG_REDES, uno = !strcmp(op, "une"); w->visto = 1; if (strcmp(op, "busca") || w->fase == WF_BUSCA) { w->fase = 0; w->pedido = r->now; }
    if (k) for (w->n = 0, k = k->kid; k && w->n < 20; k = k->next) { UiRed *q = &w->v[w->n++]; STR(q->id, k, "id"); STR(q->nombre, k, "nombre"); q->senal = CL((int)json_num(k, "senal", 0), 0, 4); q->seg = (int)json_num(k, "seg", 1); q->guardada = json_bool(k, "guardada", 0); q->actual = json_bool(k, "actual", 0); }
    if (w->det || w->tecl) for (int i = 0; i < w->n; i++) if (!strcmp(w->v[i].id, w->s.id)) w->s = w->v[i];
    if (uno && (!*m || !strcmp(m, "direccion") || !strcmp(m, "guardar"))) { /* conectó */
        snprintf(b, sizeof b, "Conectado a %.90s", w->s.nombre); wf_cierra(r); toast(r, b);
        if (*m) snprintf(w->aviso, sizeof w->aviso, "%s", *m == 'd' ? "Conectado, pero el router todavía no dio una dirección." : "Conectado, pero no se pudo guardar: se perderá al apagar.");
        return;
    }
    if (!strcmp(op, "olvida") && !*m) { wf_cierra(r); toast(r, "Red olvidada"); return; }
    if (!strcmp(m, "busqueda") && w->n) return; /* queda la lista de antes; se repite sola */
    if (!*m || w->fase) return;
    const char *q = !strcmp(m, "clave") ? "La contraseña no es correcta. Revísala e inténtalo otra vez." : !strcmp(m, "rechazo") ? "La red no aceptó la conexión. Revisa la contraseña." : !strcmp(m, "lejos") ? "Esa red no aparece. Acerca el Echo al router." : !strcmp(m, "tiempo") ? "La red no respondió. Inténtalo otra vez." : !strcmp(m, "sinclave") ? "Escribe la contraseña de esta red."
        : !strcmp(m, "sinwifi") ? "El Wi-Fi todavía no está listo. Espera unos segundos." : !strcmp(m, "busqueda") ? "No se pudo buscar. Se intentará de nuevo." : !strcmp(m, "guardar") ? "No se pudo guardar el cambio." : "No se pudo completar. Inténtalo otra vez.";
    if (uno && aqui && w->det && !w->tecl && w->s.seg == 1 && (!strcmp(m, "clave") || !strcmp(m, "sinclave"))) wf_teclea(r); /* la contraseña guardada ya no sirve */
    if (uno && !aqui) toast(r, "No se pudo conectar al Wi-Fi");
    snprintf(w->aviso, sizeof w->aviso, "%s", q);
}
static int wf_vieja(Rory *r) { int a = 0; for (int i = 0; i < r->wf.n; i++) a |= r->wf.v[i].actual; return a != !!r->sys.wifi; } /* la lista no dice lo mismo que la conexión: se unió o se cayó después de buscar */
static void wf_paso(Rory *r) { /* con la página abierta, la lista se renueva sola */
    UiRedes *w = &r->wf; if (w->fase && r->now - w->pedido > 140000) { w->fase = 0; snprintf(w->aviso, sizeof w->aviso, "No hubo respuesta. Inténtalo otra vez."); dirty(r); }
    if (r->sys.wifi && !strncmp(w->aviso, "Conectado, pero el router", 25)) { *w->aviso = 0; dirty(r); }
    if (w->quita && r->now - w->quita >= 4000) { w->quita = 0; dirty(r); }
    if (r->app.to > 0 && r->app.v >= .999f && r->appid == APP_SETTINGS && r->page == PAG_REDES && !w->tecl && !w->fase && !r->down && (!w->visto || r->now - w->pedido > (wf_vieja(r) ? 8000 : 20000))) wf_pide(r, WF_BUSCA);
}
static uint32_t wf_senal(int s) { static const uint32_t i[] = { 0xF092E, 0xF091F, 0xF0922, 0xF0925, 0xF0928 }; return i[CL(s, 0, 4)]; }
static void page_redes(Rory *r, float *y, float rx) {
    Gfx *g = &r->g; Th t = th(r); UiRedes *w = &r->wf; char b[160]; const uint32_t rojo = 0xffff8a80; const float y0 = *y;
    if (w->det) {
        UiRed *s = &w->s; button(r, 312, y0, 170, 42, "Todas las redes", 0xF0141, 0, wf_opt, WA_LISTA); g_icon(g, 340, y0 + 88, wf_senal(s->senal), 34, s->actual ? t.accent : t.text); txt(r, 372, y0 + 78, A_LEFT, s->nombre, 600, 22, rx - 380, t.text);
        if (w->fase == WF_UNE) strcpy(b, "Conectando…"); else if (w->fase == WF_OLVIDA) strcpy(b, "Olvidando la red…"); else if (s->actual) { char ip[64]; snprintf(ip, sizeof ip, "%s", r->sys.addr); ip[strcspn(ip, ":")] = 0; snprintf(b, sizeof b, *ip ? "Conectada · %s" : "Conectada", ip); }
        else snprintf(b, sizeof b, "%s%s", s->guardada ? "Guardada" : s->seg == 2 ? "No compatible" : s->seg ? "Con contraseña" : "Abierta", s->senal ? "" : " · fuera de alcance");
        txt(r, 372, y0 + 104, A_LEFT, b, 400, 15, rx - 380, t.sub); float x = 320, q = y0 + 140; int libre = w->fase != WF_UNE && w->fase != WF_OLVIDA;
        if (s->seg == 2 && !s->guardada) { txt(r, 320, q + 14, A_LEFT, "El Echo solo admite redes WPA2 con contraseña o abiertas.", 400, 16, rx - 330, t.sub); return; }
        if (libre) {
            if (s->guardada && s->seg == 1) { button(r, x, q, 200, 48, "Cambiar contraseña", 0, 0, wf_opt, WA_CLAVE); x += 212; }
            if (s->guardada) { button(r, x, q, 170, 48, w->quita ? "Toca otra vez" : "Olvidar red", w->quita ? 0 : 0xF01B4, w->quita > 0, wf_opt, WA_OLVIDA); x += 182; }
            if (!s->actual) button(r, x, q, 150, 48, "Conectar", 0, 1, wf_opt, WA_UNE); /* al final: si la red se conecta sola, los otros botones no cambian de sitio bajo el dedo */
        }
        if (*w->aviso) txt(r, 320, q + 78, A_LEFT, w->aviso, 500, 16, rx - 330, rojo);
        else if (s->actual) txt(r, 320, q + 78, A_LEFT, "Si olvidas esta red, el Echo se queda sin conexión hasta que elijas otra.", 400, 14, rx - 330, t.sub);
        else if (!s->seg && !s->guardada) txt(r, 320, q + 78, A_LEFT, "Red sin contraseña: otras personas cercanas pueden usarla.", 400, 14, rx - 330, t.sub);
        return;
    }
    const UiRed *a = NULL; for (int i = 0; i < w->n; i++) if (w->v[i].actual) a = &w->v[i];
    if (a) snprintf(b, sizeof b, "Conectado a %.100s", a->nombre); else strcpy(b, r->sys.wifi ? "Wi-Fi conectado" : "Sin conexión");
    txt(r, 320, y0 + 16, A_LEFT, b, 600, 19, 420, t.text); txt(r, 320, y0 + 40, A_LEFT, *w->aviso ? w->aviso : "Toca una red para conectar el Echo.", *w->aviso ? 500 : 400, 14, 430, *w->aviso ? rojo : t.sub);
    button(r, rx - 150, y0 + 6, 150, 42, w->fase == WF_BUSCA ? "Buscando…" : "Buscar", w->fase == WF_BUSCA ? 0 : 0xF0450, 0, wf_opt, WA_BUSCA); *y += 60;
    for (int i = 0; i < w->n; i++, *y += 56) {
        UiRed *q = &w->v[i]; float cy = *y + 26; g_rrect(g, 306, *y, rx - 296, 52, MIN(16, r->cfg.corner), q->actual ? t.card2 : t.card); if (pressed(r, 306, *y, rx - 296, 52)) g_rrect(g, 306, *y, rx - 296, 52, MIN(16, r->cfg.corner), rgba(t.text, .1f));
        g_icon(g, 334, cy, wf_senal(q->senal), 26, q->actual ? t.accent : q->senal ? t.text : t.sub); txt(r, 362, cy, A_LEFT, q->nombre, q->actual ? 600 : 500, 17, 330, q->seg == 2 ? t.sub : t.text);
        txt(r, rx - 38, cy, A_RIGHT, q->actual ? "Conectada" : q->seg == 2 ? "No compatible" : !q->senal ? "Fuera de alcance" : q->guardada ? "Guardada" : q->seg ? "" : "Abierta", q->actual ? 600 : 400, 14, 0, q->actual ? t.text : t.sub); if (q->seg) g_icon(g, rx - 14, cy, 0xF033E, 18, t.sub);
        hot(r, 306, *y, rx - 296, 54, wf_opt, WA_FILA + i);
    }
    if (!w->n) { txt(r, 608, y0 + 170, A_CENTER, w->visto && w->fase != WF_BUSCA ? "No se encontró ninguna red" : "Buscando redes…", 500, 18, 0, t.sub); }
}
static void wf_tc(Rory *r, float x, float y, float w, const char *s, uint32_t icono, int on, int a) { /* una tecla: el dibujo deja margen, el toque no */
    Th t = th(r); const float h = 60; uint32_t c = on ? t.onacc : t.text; g_rrect(&r->g, x + 3, y + 3, w - 6, h - 6, 11, on ? t.accent : a < 128 ? t.card2 : t.card); if (pressed(r, x, y, w, h)) g_rrect(&r->g, x + 3, y + 3, w - 6, h - 6, 11, rgba(t.accent, .55f));
    if (icono) g_icon(&r->g, x + w / 2, y + h / 2, icono, 26, c); else txt(r, x + w / 2, y + h / 2, A_CENTER, s, 500, strlen(s) > 2 ? 17 : 23, w - 10, c);
    hot(r, x, y, w, h, wf_tecla, a); if (a == WK_BORRA && r->hots && r->nhot) r->hot[r->nhot - 1].hold = wf_vacia;
}
static void wf_teclado(Rory *r) {
    static const char *const F[3][3] = { { "qwertyuiop", "asdfghjkl", "zxcvbnm" }, { "@#$%&-+()/", "*\"':;!?_.,", "=<>[]{}" }, { "~`|^\\", "", "" } };
    Gfx *g = &r->g; Th t = th(r); UiRedes *w = &r->wf; char b[260]; const float u = 91.2f, x0 = 24; float y = 160; size_t n = strlen(w->clave);
    g_icon(g, 36, 38, 0xF0141, 34, t.text); snprintf(b, sizeof b, "Contraseña de «%s»", w->s.nombre); txt(r, 60, 38, A_LEFT, b, 600, 23, W - 100, t.text); hot(r, 0, 0, 500, 68, wf_tecla, WK_SALE);
    g_rrect(g, 27, 70, W - 54, 54, 14, t.card2); g_stroke(g, 27, 70, W - 54, 54, 14, 1.5f, *w->aviso ? 0xffff8a80 : t.accent);
    if (!n) txt(r, 46, 97, A_LEFT, "Escribe la contraseña del Wi-Fi", 400, 18, 0, t.sub);
    else { const char *p = b; if (w->ver) { snprintf(b, sizeof b, "%s", w->clave); while (g_text_w(g, p, F_MONO, 400, 21) > W - 170) p++; } else { *b = 0; for (size_t i = 0; i < n; i++) strcat(b, "•"); } g_label(g, 46, 97, A_LEFT, p, w->ver ? F_MONO : r->cfg.font, 400, w->ver ? 21 : 22, 0, t.text); explicit_bzero(b, sizeof b); }
    g_icon(g, W - 62, 97, w->ver ? 0xF0209 : 0xF0208, 26, t.sub); hot(r, W - 104, 66, 84, 62, wf_tecla, WK_VER);
    txt(r, W / 2.f, 143, A_CENTER, w->fase == WF_UNE ? "Conectando… Puede tardar medio minuto." : w->aviso, 500, 16, W - 80, w->fase == WF_UNE ? t.text : 0xffff8a80);
    char k[2] = { 0, 0 }; for (int i = 0; i < 10; i++) { k[0] = "1234567890"[i]; wf_tc(r, x0 + i * u, y, u, k, 0, 0, k[0]); } y += 60;
    for (int f = 0; f < 3; f++, y += 60) {
        const char *s = F[w->capa][f]; int m = (int)strlen(s); float x = x0 + (10 - m) * u / 2;
        for (int i = 0; i < m; i++, x += u) { k[0] = s[i]; if (!w->capa && w->mayus) k[0] = (char)(k[0] - 32); wf_tc(r, x, y, u, k, 0, 0, k[0]); }
        if (f == 2) { wf_tc(r, x0, y, u * 1.5f, w->capa == 1 ? "1/2" : "2/2", w->capa ? 0 : w->mayus == 2 ? 0xF0632 : 0xF0636, !w->capa && w->mayus, WK_MAYUS); wf_tc(r, x0 + 8.5f * u, y, u * 1.5f, NULL, 0xF006E, 0, WK_BORRA); }
    }
    wf_tc(r, x0, y, u * 1.5f, w->capa ? "abc" : "#+=", 0, 0, WK_SIMB); wf_tc(r, x0 + 1.5f * u, y, u, "-", 0, 0, '-'); wf_tc(r, x0 + 2.5f * u, y, u * 4, "espacio", 0, 0, ' '); wf_tc(r, x0 + 6.5f * u, y, u, ".", 0, 0, '.');
    wf_tc(r, x0 + 7.5f * u, y, u * 2.5f, w->fase == WF_UNE ? "Conectando…" : "Conectar", 0, n >= 8 && w->fase != WF_UNE, WK_UNE);
}
