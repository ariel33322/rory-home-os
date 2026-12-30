package rory.bridge;

import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** El apartado de Rory Armidel: sus conversaciones de siempre, las mismas que en su chat de la PC. Nada se copia; se pide a la PC mientras se mira. */
final class Rory {
    private static final int MIA = 0xF25A0F22, SUYA = 0xF21E0811, META = 0xFFC2AEB8, MAXIMO = 20 << 20, ANCHO = 250;
    private static final Map<String, JSONObject> listas = new HashMap<>(), vistas = new LinkedHashMap<String, JSONObject>(16, .75f, true) {
        @Override protected boolean removeEldestEntry(Map.Entry<String, JSONObject> e) { return size() > 10; }
    };      // lo último visto, para no abrir en blanco

    private Rory() {}

    static ImageView retrato(Ui u, int lado) { return u.imagen(R.drawable.rory_retrato, lado, lado); }

    /** Lo que impide usarla ahora, o vacío. */
    private static String impide(Pc x) {
        return !x.enLinea() ? x.textoEnlace() : !x.tiene("rory") ? "Reinicia Armidel en la PC para hablar aquí con Rory." : "";
    }

    /** Pregunta a la PC cada cierto tiempo, solo con la pantalla a la vista. */
    private abstract static class Reloj implements Runnable {
        final Handler h = new Handler(Looper.getMainLooper());
        boolean cerrado, pidiendo, otra;
        abstract void pide(Red.Final f);
        abstract void llega(JSONObject r, String error);
        abstract int espera();
        @Override public void run() {
            h.removeCallbacks(this);
            if (cerrado) return;
            h.postDelayed(this, espera());
            if (pidiendo || !Red.de().visible) return;
            pidiendo = true;
            pide((r, e, i) -> {
                pidiendo = false;
                if (cerrado) return;
                llega(r, e);
                if (otra) { otra = false; run(); }
            });
        }
        void ya() { if (pidiendo) otra = true; else run(); }
        void cerrar() { cerrado = true; otra = false; h.removeCallbacks(this); }
    }

    // ---- estado de ánimo ----

    private static final Map<String, JSONObject> animos = new HashMap<>();      // el último de cada PC; sin él no se enseña nada

    /** Símbolo y color de cada estado, los mismos que en su chat de la PC. */
    private static Object[] aspecto(String estado) {
        switch (estado) {
            case "tranquila": return new Object[] {"◇", 0xFF9AA3B5};
            case "alegre": return new Object[] {"✦", 0xFFD9AD55};
            case "juguetona": return new Object[] {"❖", 0xFFD77AA3};
            case "curiosa": return new Object[] {"◉", 0xFF6FB0C4};
            case "aburrida": return new Object[] {"○", 0xFFA39AA2};
            case "impaciente": return new Object[] {"◔", 0xFFD4893C};
            case "irritada": return new Object[] {"▲", 0xFFE8735A};
            case "enfadada": return new Object[] {"✸", 0xFFFF4D66};
            case "cansada": return new Object[] {"☾", 0xFF9A9ECB};
            default: return new Object[] {"◆", Ui.TENUE};
        }
    }

    private static String flecha(JSONObject a) { String t = a.optString("trend"); return t.equals("aumentando") ? "↑" : t.equals("recuperandose") ? "↓" : "→"; }

    /** Como bajo su nombre en la PC: símbolo, estado, intensidad y tendencia. */
    private static String indicador(JSONObject a) {
        return a == null ? "" : aspecto(a.optString("state"))[0] + " " + a.optString("label") + " " + a.optInt("intensity") + " " + flecha(a) + (a.optBoolean("paused") ? " · en pausa" : "");
    }

    private static JSONObject animoDe(Pc x) { return x == null || !impide(x).isEmpty() ? null : animos.get(x.id); }

    /** Pregunta su ánimo mientras se mira la pantalla. cambio: solo si hay algo distinto que enseñar. */
    private static Reloj sigueAnimo(MainActivity m, MainActivity.Pantalla p, java.util.function.Supplier<Pc> pc, Runnable cambio) {
        return new Reloj() {
            String antes = "";
            @Override int espera() { return 4000; }
            @Override void pide(Red.Final f) {
                Pc x = pc.get();
                if (x == null || !impide(x).isEmpty() || !x.tiene("rory-mood") || !m.arriba(p)) { pidiendo = false; return; }
                Red.de().consultar(x, "/v1/rory/mood", (r, e, i) -> { if (e == null) animos.put(x.id, r); else animos.remove(x.id); f.listo(r, e, i); });
            }
            @Override void llega(JSONObject r, String error) {
                String h = error == null ? r.toString() : error;
                if (!h.equals(antes)) { antes = h; cambio.run(); }
            }
        };
    }

    private static String rato(long s) { return s < 90 ? s + " s" : s < 5400 ? Math.round(s / 60.0) + " min" : String.format(new java.util.Locale("es", "MX"), "%.1f h", s / 3600.0); }

    private static void barra(Ui u, LinearLayout k, String nombre, int valor, int color) {
        LinearLayout f = u.fila(), b = u.fila();
        TextView n = u.pon(f, u.unaLinea(u.texto(nombre, 14, Ui.TENUE)), 0);
        n.getLayoutParams().width = u.dp(132);
        b.setBackground(Ui.forma(Ui.ALTA, 0, u.dp(4), 0));
        View lleno = new View(u.c);
        lleno.setBackground(Ui.forma(color, 0, u.dp(4), 0));
        b.addView(lleno, new LinearLayout.LayoutParams(0, u.dp(8), valor));
        b.addView(new View(u.c), new LinearLayout.LayoutParams(0, u.dp(8), 100 - valor));
        u.crece(f, b, 6);
        TextView v = u.pon(f, u.fuerte(String.valueOf(valor), 14, Ui.TEXTO), 8);
        v.getLayoutParams().width = u.dp(30); v.setGravity(Gravity.END);
        u.pon(k, f, 10);
    }

    /** El detalle: motivo, desde cuándo, tendencia y todas sus emociones. Solo se mira; nada se cambia desde aquí. */
    static void animo(MainActivity m, Ui u, Pc x) {
        MainActivity.Pantalla p = m.lista("Estado de ánimo", l -> {
            JSONObject a = animoDe(x);
            if (a == null) {
                String no = impide(x);
                u.pon(l, u.texto(!no.isEmpty() ? no : !x.tiene("rory-mood") ? "Reinicia Armidel en la PC para ver aquí su ánimo." : "Rory no ha dicho cómo se siente. Comprueba que esté encendida en la PC.", 15, Ui.AMBAR), 16);
                return;
            }
            Object[] s = aspecto(a.optString("state"));
            LinearLayout k = u.pon(l, u.tarjeta(null), 10), f = u.fila(), d = u.columna();
            f.addView(retrato(u, 72));
            u.pon(d, u.fuerte(s[0] + " " + a.optString("label"), 22, (Integer) s[1]), 0);
            String t = a.optString("trend");
            u.pon(d, u.texto("Intensidad " + a.optInt("intensity") + " · " + flecha(a) + " " + (t.equals("recuperandose") ? "recuperándose" : t), 14, Ui.TEXTO), 2);
            u.crece(f, d, 14);
            u.pon(k, f, 0);
            u.pon(k, u.texto("Motivo: " + (a.optString("cause").isEmpty() ? "—" : a.optString("cause")) + "\nAsí desde hace " + (a.isNull("since") ? "un buen rato" : rato(a.optLong("since"))), 14, Ui.TENUE), 10);
            if (a.optBoolean("paused")) u.pon(k, u.fuerte("Sistema emocional en pausa", 14, Ui.AMBAR), 8);
            JSONArray v = a.optJSONArray("values"), o = a.optJSONArray("others");
            k = u.pon(l, u.tarjeta(null), 12);
            u.pon(k, u.fuerte("Lo que siente", 16, Ui.TEXTO), 0);
            for (int i = 0; v != null && i < v.length(); i++) barra(u, k, v.optJSONObject(i).optString("name"), Math.max(0, Math.min(100, v.optJSONObject(i).optInt("value"))), (Integer) s[1]);
            k = u.pon(l, u.tarjeta(null), 12);
            u.pon(k, u.fuerte("También está", 16, Ui.TEXTO), 0);
            if (o == null || o.length() == 0) u.pon(k, u.texto("Sin emociones secundarias.", 14, Ui.TENUE), 6);
            for (int i = 0; o != null && i < o.length(); i++) {
                Object[] y = aspecto(o.optJSONObject(i).optString("state"));
                u.pon(k, u.texto(y[0] + " " + o.optJSONObject(i).optString("label") + " " + o.optJSONObject(i).optInt("value"), 15, (Integer) y[1]), 6);
            }
        });
        Reloj r = sigueAnimo(m, p, () -> x, m::refrescar);
        p.cierra = r::cerrar;
        m.abrir(p);
        r.run();
    }

    // ---- lista ----

    static MainActivity.Pantalla lista(MainActivity m, Ui u) {
        Red red = Red.de();
        MainActivity.Pantalla p = m.new Pantalla();
        p.titulo = "Rory Armidel";
        LinearLayout todo = u.columna(), aviso = u.columna(), arriba = u.columna(), l = u.columna();
        l.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(28));
        aviso.setPadding(u.dp(16), 0, u.dp(16), 0);
        arriba.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(4));
        LinearLayout ella = u.fila(), d = u.columna();
        ella.addView(retrato(u, 72));
        u.pon(d, u.texto("Sigue aquí cualquier conversación. Son las mismas que en su chat de la PC.", 15, Ui.TENUE), 0);
        TextView siente = u.suelto(d, u.fuerte("", 14, Ui.TENUE), 4);
        siente.setGravity(Gravity.CENTER_VERTICAL); siente.setMinHeight(u.dp(40)); siente.setPadding(u.dp(12), 0, u.dp(12), 0);
        siente.setBackground(u.pulsable(Ui.ALTA, Ui.BORDE, 10)); siente.setVisibility(View.GONE);
        siente.setOnClickListener(z -> { Pc x = red.elegida(); if (x != null) animo(m, u, x); });
        u.crece(ella, d, 14);
        ImageView ajusta = boton(u, R.drawable.i_engranaje, "Opciones de Rory", () -> { Pc x = red.elegida(); if (x != null) ajustes(m, u, x); });
        ella.addView(ajusta);
        u.pon(arriba, ella, 0);
        u.pon(arriba, u.boton("Nueva conversación", true, () -> { Pc x = red.elegida(); if (x != null) abrir(m, u, x, 0, ""); }), 12);
        EditText busca = u.pon(arriba, u.campo("Buscar conversación", "", false), 10);
        todo.addView(aviso);
        todo.addView(arriba);
        todo.addView(u.desliza(l), new LinearLayout.LayoutParams(-1, 0, 1));
        p.vista = todo;
        String[] fallo = {""}, huella = {""}, sabe = {""};
        Runnable pinta = () -> {
            Pc x = red.elegida();
            JSONObject a0 = animoDe(x);
            siente.setVisibility(a0 == null ? View.GONE : View.VISIBLE);
            if (a0 != null) { siente.setText(indicador(a0)); siente.setTextColor((Integer) aspecto(a0.optString("state"))[1]); siente.setContentDescription("Estado de ánimo: " + a0.optString("label") + ", intensidad " + a0.optInt("intensity")); }
            JSONObject r = x == null ? null : listas.get(x.id);
            String no = x == null ? "" : impide(x), h = (x == null) + no + fallo[0] + r + busca.getText() + (x == null ? "" : red.ajustes.getAll().toString().hashCode());
            if (h.equals(huella[0])) return;
            huella[0] = h;
            aviso.removeAllViews(); l.removeAllViews();
            arriba.setVisibility(x == null ? View.GONE : View.VISIBLE);
            if (x == null) { m.conPc(l); return; }
            String malo = no.isEmpty() ? fallo[0] : no;
            if (!malo.isEmpty()) {
                TextView t = u.pon(aviso, u.texto(malo, 14, Ui.AMBAR), 6);
                t.setPadding(u.dp(14), u.dp(10), u.dp(14), u.dp(10)); t.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
            }
            if (r == null) { if (malo.isEmpty()) u.pon(l, u.texto("Buscando sus conversaciones…", 15, Ui.TENUE), 16); return; }
            JSONArray a = r.optJSONArray("conversations");
            String q = Chat.llano(busca.getText().toString().trim());
            int n = 0;
            for (int i = 0; a != null && i < a.length(); i++) {
                JSONObject c = a.optJSONObject(i);
                if (!q.isEmpty() && !Chat.llano(c.optString("title") + " " + c.optString("preview")).contains(q)) continue;
                n++;
                fila(m, u, x, l, c);
            }
            if (n == 0) m.vacio(l, q.isEmpty() ? "Todavía no han hablado" : "Sin resultados", q.isEmpty() ? "Empieza una conversación. También aparecerá en su chat de la PC." : "Se busca en el título y en el último mensaje de cada conversación.");
        };
        busca.addTextChangedListener(alCambiar(pinta));
        Reloj reloj = new Reloj() {
            @Override int espera() { return 5000; }
            @Override void pide(Red.Final f) {
                Pc x = red.elegida();
                if (x == null || !impide(x).isEmpty() || !m.arriba(p)) { pidiendo = false; return; }
                red.consultar(x, "/v1/rory", (r, e, i) -> { if (e == null) listas.put(x.id, r); f.listo(r, e, i); });
            }
            @Override void llega(JSONObject r, String error) { fallo[0] = error == null ? "" : error; pinta.run(); }
        };
        Reloj animo = sigueAnimo(m, p, red::elegida, pinta);
        p.cierra = () -> { reloj.cerrar(); animo.cerrar(); };
        p.pinta = () -> {
            pinta.run();
            Pc x = red.elegida();
            String s = x == null ? "" : x.id + impide(x) + m.pila();
            if (!s.equals(sabe[0])) { sabe[0] = s; reloj.run(); animo.run(); }      // al conectar o al volver de una conversación, ya
        };
        return p;
    }

    private static ImageView boton(Ui u, int icono, String dice, Runnable r) {
        ImageView v = u.icono(icono, Ui.ROSA, 48);
        v.setPadding(u.dp(11), u.dp(11), u.dp(11), u.dp(11));
        v.setContentDescription(dice); v.setBackground(u.pulsable(0, 0, 8)); v.setOnClickListener(z -> r.run());
        return v;
    }

    // ---- opciones ----

    static String avisa(Pc x) { return "rory_avisa/" + x.id; }

    private static final String[][] CEREBROS = {
        {"hybrid", "Primero en tu PC", "Usa la nube solo si la PC no puede contestar."},
        {"local", "Solo en tu PC", "Nada de lo que hablan sale a una IA de internet."},
        {"auto", "Primero en la nube", "Más capaz. Si falla o se acaba la cuota, sigue en tu PC."},
        {"cloud", "Solo en la nube", "Si la nube no está disponible, no contesta."}};

    /** Los ajustes de la PC se piden y se cambian allí; los del teléfono se guardan aquí. */
    static void ajustes(MainActivity m, Ui u, Pc x) {
        Red red = Red.de();
        JSONObject[] o = {null};
        String[] fallo = {""};
        boolean[] ocupada = {false}, viva = {true};
        MainActivity.Pantalla p = m.lista("Opciones de Rory", l -> {
            LinearLayout k = u.pon(l, u.tarjeta(null), 10);
            u.pon(k, u.fuerte("En este teléfono", 16, Ui.TEXTO), 0);
            boolean sabe = x.tiene("rory-options");
            if (sabe) interruptor(m, u, k, "Leer sus respuestas en voz alta", "Suena aquí, no en la PC, con la conversación abierta. También puedes tocar «Escuchar» en un mensaje.", red.ajustes.getBoolean(Voz.clave(x), false), true, si -> { red.ajustes.edit().putBoolean(Voz.clave(x), si).apply(); if (!si) Voz.parar(); });
            interruptor(m, u, k, "Avisarme cuando responda o me escriba", "Llega como notificación con la app cerrada si hay conexión con la PC.", red.ajustes.getBoolean(avisa(x), true), true, si -> red.ajustes.edit().putBoolean(avisa(x), si).apply());
            String no = impide(x);
            if (no.isEmpty() && !sabe) no = "Reinicia Armidel en la PC para cambiar desde aquí el resto de las opciones.";
            if (no.isEmpty()) no = fallo[0];
            if (!no.isEmpty()) {
                TextView t = u.pon(l, u.texto(no, 14, Ui.AMBAR), 12);
                t.setPadding(u.dp(14), u.dp(10), u.dp(14), u.dp(10)); t.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
            }
            if (o[0] == null) { if (no.isEmpty()) u.pon(l, u.texto("Consultando a la PC…", 15, Ui.TENUE), 16); return; }
            boolean puede = !ocupada[0] && impide(x).isEmpty();
            java.util.function.BiConsumer<String, Object> cambia = (que, valor) -> {
                try {
                    ocupada[0] = true;
                    red.enviar(x, "/v1/rory/options", new JSONObject().put(que, valor), 40000, (r, e, i) -> {
                        ocupada[0] = false;
                        if (e == null) o[0] = r;
                        if (!viva[0]) return;
                        if (e != null) m.aviso(e);
                        m.refrescar();
                    });
                    m.refrescar();
                } catch (JSONException e) { throw new IllegalStateException(e); }
            };
            JSONObject local = o[0].optJSONObject("local"), nube = o[0].optJSONObject("cloud");
            k = u.pon(l, u.tarjeta(null), 12);
            u.pon(k, u.fuerte("Dónde piensa", 16, Ui.TEXTO), 0);
            u.pon(k, u.texto("En tu PC: " + local.optString("name") + (local.optBoolean("ok") ? "" : " · no disponible") + "\nNube: " + nube.optString("name") + (nube.optBoolean("ok") ? "" : " · " + (nube.optString("reason").isEmpty() ? "no disponible" : nube.optString("reason"))), 13, Ui.TENUE), 4);
            for (String[] c : CEREBROS) {
                boolean s = c[0].equals(o[0].optString("mode"));
                LinearLayout f = u.columna();
                f.setPadding(u.dp(14), u.dp(10), u.dp(14), u.dp(10)); f.setMinimumHeight(u.dp(48));
                f.setBackground(u.pulsable(s ? Ui.ELEGIDA : Ui.ALTA, s ? Ui.BORDE_VIVO : Ui.BORDE, 10));
                u.pon(f, u.fuerte(c[1], 15, Ui.TEXTO), 0);
                u.pon(f, u.texto(c[2], 13, Ui.TENUE), 1);
                f.setSelected(s); f.setContentDescription(c[1] + (s ? ", elegido. " : ". ") + c[2]);
                f.setOnClickListener(z -> { if (!s) cambia.accept("mode", c[0]); });
                if (!puede) u.habilitar(f, false);
                u.pon(k, f, 8);
            }
            k = u.pon(l, u.tarjeta(null), 12);
            u.pon(k, u.fuerte("En la PC", 16, Ui.TEXTO), 0);
            interruptor(m, u, k, "Buscar en internet", "Noticias, enciclopedia, clima, cambio de moneda, páginas e imágenes, con sus fuentes.", o[0].optBoolean("web"), puede, si -> cambia.accept("web", si));
            interruptor(m, u, k, "Enseñarme lo que le interese", "De vez en cuando te manda algo que encontró, con su imagen." + (o[0].optBoolean("web") ? "" : " Necesita poder buscar en internet."), o[0].optBoolean("finds"), puede, si -> cambia.accept("finds", si));
            interruptor(m, u, k, "Voz en la PC", "Lee en voz alta lo que hablan en su chat de la PC. No afecta a este teléfono.", o[0].optBoolean("voice"), puede, si -> cambia.accept("voice", si));
        });
        p.cierra = () -> viva[0] = false;
        m.abrir(p);
        if (impide(x).isEmpty() && x.tiene("rory-options")) red.consultar(x, "/v1/rory/options", (r, e, i) -> { if (e == null) o[0] = r; else fallo[0] = e; if (viva[0]) m.refrescar(); });
    }

    private interface Cambia { void a(boolean si); }

    private static void interruptor(MainActivity m, Ui u, LinearLayout k, String titulo, String detalle, boolean si, boolean puede, Cambia c) {
        LinearLayout f = u.fila(), d = u.columna();
        f.setMinimumHeight(u.dp(56));
        u.pon(d, u.texto(titulo, 15, Ui.TEXTO), 0);
        u.pon(d, u.texto(detalle, 13, Ui.TENUE), 1);
        u.crece(f, d, 0);
        android.widget.Switch v = new android.widget.Switch(m);
        v.setChecked(si); v.setContentDescription(titulo); v.setMinHeight(u.dp(48));
        v.setThumbTintList(android.content.res.ColorStateList.valueOf(si ? Ui.ROSA : Ui.TENUE)); v.setTrackTintList(android.content.res.ColorStateList.valueOf(si ? Ui.VINO : Ui.BORDE));
        v.setOnCheckedChangeListener((z, n) -> { c.a(n); m.refrescar(); });
        if (puede) { f.setBackground(u.pulsable(0, 0, 8)); f.setOnClickListener(z -> v.toggle()); } else u.habilitar(v, false);
        u.pon(f, v, 10);
        u.pon(k, f, 10);
    }

    private static void fila(MainActivity m, Ui u, Pc x, LinearLayout l, JSONObject c) {
        long id = c.optLong("id"), visto = Red.de().ajustes.getLong(leido(x, id), Long.MAX_VALUE);
        boolean nueva = c.optLong("updated") > visto;
        LinearLayout k = u.fila(), d = u.columna(), h = u.columna();
        k.setPadding(u.dp(16), u.dp(12), u.dp(14), u.dp(12)); k.setMinimumHeight(u.dp(70));
        k.setBackground(u.pulsable(nueva ? Ui.ELEGIDA : Ui.TARJETA, nueva ? Ui.BORDE_VIVO : Ui.BORDE, 10));
        u.pon(d, u.unaLinea(u.titulo(c.optString("title"), 17)), 0);
        String v = c.optString("preview");
        u.pon(d, u.unaLinea(u.texto(v.isEmpty() ? "Sin mensajes todavía" : Textos.rico(v), 14, Ui.TENUE)), 1);
        u.crece(k, d, 0);
        u.pon(h, u.texto(Textos.corta(c.optLong("updated")), 13, nueva ? Ui.ROSA : Ui.TENUE), 0);
        if (nueva) u.pon(h, u.fuerte("Nuevo", 12, Ui.ROSA), 3);
        u.pon(k, h, 10);
        k.setOnClickListener(z -> abrir(m, u, x, id, c.optString("title")));
        k.setOnLongClickListener(z -> { m.menu(z, opciones(m, u, x, id, c.optString("title"), () -> {})); return true; });
        u.pon(l, k, 10);
    }

    private static String leido(Pc x, long id) { return "leido/rory/" + x.id + "/" + id; }

    private static Object[][] opciones(MainActivity m, Ui u, Pc x, long id, String titulo, Runnable alBorrar) {
        return new Object[][] {
            {R.drawable.i_documento, "Cambiar nombre", (Runnable) () -> {
                EditText e = u.campo("Nombre", titulo, false);
                FrameLayout f = new FrameLayout(m);
                f.setPadding(u.dp(20), u.dp(12), u.dp(20), 0); f.addView(e);
                new android.app.AlertDialog.Builder(m).setTitle("Cambiar nombre").setView(f).setNegativeButton("Cancelar", null).setPositiveButton("Guardar", (g, w) -> {
                    String n = e.getText().toString().trim();
                    if (!n.isEmpty()) orden(m, x, "rename", id, n, () -> m.aviso("Nombre cambiado"));
                }).show();
            }},
            {R.drawable.i_borrar, "Borrar conversación", (Runnable) () -> new android.app.AlertDialog.Builder(m).setTitle("¿Borrar «" + Textos.recorta(titulo, 60) + "»?")
                .setMessage("Se borra también de su chat de la PC y no se puede deshacer. Lo que Rory guardó en su memoria se conserva.")
                .setNegativeButton("Cancelar", null).setPositiveButton("Borrar", (g, w) -> orden(m, x, "delete", id, null, () -> {
                    vistas.remove(x.id + "/" + id);
                    m.aviso("Conversación borrada"); alBorrar.run();
                })).show()}};
    }

    private static void orden(MainActivity m, Pc x, String que, long id, String titulo, Runnable bien) { orden(m, x, que, id, titulo, bien, () -> {}); }

    private static void orden(MainActivity m, Pc x, String que, long id, String titulo, Runnable bien, Runnable mal) {
        String no = impide(x);
        if (!no.isEmpty()) { m.aviso(no); mal.run(); return; }
        try {
            JSONObject c = new JSONObject().put("conversation", id);
            if (titulo != null) c.put("title", titulo);
            Red.de().enviar(x, "/v1/rory/" + que, c, que.equals("retry") ? 180000 : 15000, (r, e, i) -> {
                if (e != null) { m.aviso(e); mal.run(); return; }
                JSONObject t = listas.get(x.id);
                JSONArray a = t == null ? null : t.optJSONArray("conversations");
                for (int k = 0; a != null && k < a.length(); k++) if (a.optJSONObject(k).optLong("id") == id) {      // la lista en pantalla no espera a la próxima consulta
                    if (que.equals("delete")) { a.remove(k); break; }
                    if (titulo != null) try { a.optJSONObject(k).put("title", titulo); } catch (JSONException z) { throw new IllegalStateException(z); }
                }
                bien.run(); m.refrescar();
            });
        } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    private static TextWatcher alCambiar(Runnable r) {
        return new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence a, int b, int c, int d) {}
            @Override public void onTextChanged(CharSequence a, int b, int c, int d) {}
            @Override public void afterTextChanged(Editable a) { r.run(); }
        };
    }

    // ---- conversación ----

    /** id 0: una conversación nueva, que empieza con el primer mensaje. */
    static void abrir(MainActivity m, Ui u, Pc x, long id, String titulo) {
        String no = impide(x);
        if (id == 0 && !no.isEmpty()) { m.aviso(no); return; }
        MainActivity.Pantalla p = m.new Pantalla();
        Charla c = new Charla(m, u, x, p, id, titulo);
        p.titulo = "Rory Armidel"; p.vista = c.vista; p.cabeza = c::cabecera; p.pinta = c::pinta; p.cierra = c::cerrar;
        m.abrir(p);
        c.reloj.run(); c.sigue.run();
        if (id != 0) Avisos.gestor(m).cancel(Avisos.deRory(x, id), 1);
    }

    private static final class Charla {
        final MainActivity m; final Ui u; final Pc x; final MainActivity.Pantalla p; final Red red = Red.de();
        final View vista;
        final LinearLayout l, tira, avisos;
        final ScrollView s;
        final EditText campo;
        final TextView enviar;
        final ImageView clip;
        long id;
        String titulo, huella = "", fallo = "", dia = "", clave;
        JSONObject datos, envio;                     // envio: lo mandado que la PC aún no confirma
        JSONArray adjuntos = new JSONArray();
        String repetir = "", repetirId = "";         // un reintento idéntico usa el mismo identificador y no se duplica
        int copiando;
        boolean abierta = true, primera = true, enterada;
        long hablado;                                // hasta qué mensaje no hay que leer en voz alta: lo de antes de entrar
        final Reloj sigue;
        final Reloj reloj = new Reloj() {
            @Override int espera() { return ocupada() ? 1200 : 4000; }
            @Override void pide(Red.Final f) {
                if (id == 0 || !impide(x).isEmpty() || !m.arriba(p)) { pidiendo = false; return; }
                long cual = id;
                red.consultar(x, "/v1/rory/conversation?id=" + id + (datos == null ? "" : "&mark=" + datos.optString("mark")), (r, e, i) -> { if (cual == id) f.listo(r, e, i); else pidiendo = false; });
            }
            @Override void llega(JSONObject r, String error) {
                fallo = error == null ? "" : error;
                if (r != null && !r.optBoolean("same")) {
                    datos = r;
                    vistas.put(x.id + "/" + id, r);
                    titulo = r.optJSONObject("conversation").optString("title");
                    enVoz(r.optJSONArray("messages"));
                }
                if (datos != null && error == null) {
                    long n = datos.optJSONObject("conversation").optLong("updated");
                    if (n != red.ajustes.getLong(leido(x, id), -1)) red.ajustes.edit().putLong(leido(x, id), n).apply();
                }
                m.refrescar();
            }
        };

        Charla(MainActivity m, Ui u, Pc x, MainActivity.Pantalla p, long id, String titulo) {
            this.m = m; this.u = u; this.x = x; this.p = p; this.id = id; this.titulo = titulo;
            sigue = sigueAnimo(m, p, () -> x, m::refrescar);
            clave = "rory/" + x.id + "/" + id;
            datos = vistas.get(x.id + "/" + id);
            LinearLayout todo = u.columna(), pie = u.columna(), f = u.fila();
            avisos = u.columna();
            avisos.setPadding(u.dp(12), 0, u.dp(12), 0);
            todo.addView(avisos);
            l = u.columna();
            l.setPadding(u.dp(8), u.dp(4), u.dp(8), u.dp(12));
            s = u.desliza(l);
            todo.addView(s, new LinearLayout.LayoutParams(-1, 0, 1));
            pie.setPadding(u.dp(8), u.dp(6), u.dp(8), u.dp(8));
            tira = u.fila();
            android.widget.HorizontalScrollView ht = new android.widget.HorizontalScrollView(m);
            ht.setHorizontalScrollBarEnabled(false); ht.addView(tira);
            u.pon(pie, ht, 0);
            try { adjuntos = new JSONArray(red.ajustes.getString("adjuntos/" + clave, "[]")); } catch (JSONException e) { /* sin borrador */ }
            repetir = red.ajustes.getString("repetir/" + clave, "");
            repetirId = red.ajustes.getString("repetir_id/" + clave, "");
            campo = u.campo("Habla con Rory", red.ajustes.getString("borrador/" + clave, ""), true);
            campo.setMaxLines(5); campo.setTextSize(16 * letra());
            campo.setBackground(new Corte(SUYA, Ui.BORDE, u.dp(1), u.dp(10)));
            campo.addTextChangedListener(alCambiar(this::validar));
            enviar = u.boton("➤", true, this::pulsado);
            enviar.setPadding(u.dp(3), 0, 0, 0);
            clip = u.icono(R.drawable.i_clip, Ui.ROSA, 48);
            clip.setPadding(u.dp(11), u.dp(11), u.dp(11), u.dp(11)); clip.setBackground(u.pulsable(SUYA, Ui.BORDE, 10));
            clip.setContentDescription("Adjuntar"); clip.setOnClickListener(this::adjuntar);
            f.addView(clip);
            u.crece(f, campo, 6);
            f.setGravity(Gravity.BOTTOM); f.setBaselineAligned(false);
            f.addView(enviar, new LinearLayout.LayoutParams(u.dp(48), u.dp(48)));
            ((LinearLayout.LayoutParams) enviar.getLayoutParams()).leftMargin = u.dp(6);
            u.pon(pie, f, 6);
            todo.addView(pie);
            vista = todo;
            pintarTira();
        }

        private float letra() { return red.ajustes.getFloat("letra", 1); }

        private boolean ocupada() { return envio != null || datos != null && datos.optBoolean("busy"); }

        void cerrar() { abierta = false; reloj.cerrar(); sigue.cerrar(); borrador(); Voz.parar(); }

        private boolean conVoz() { return x.tiene("rory-options") && red.ajustes.getBoolean(Voz.clave(x), false); }

        /** Lee en voz alta la respuesta que acaba de terminar, si la persona lo tiene activado. */
        private void enVoz(JSONArray a) {
            JSONObject y = a == null || a.length() == 0 ? null : a.optJSONObject(a.length() - 1);
            boolean estaba = enterada;
            enterada = true;
            if (y == null) return;
            long n = y.optLong("id");
            if (!estaba) { hablado = y.optString("status").equals("streaming") ? n - 1 : n; return; }
            if (n <= hablado || !y.optString("role").equals("assistant") || y.optString("status").equals("streaming")) return;
            hablado = n;
            if (conVoz() && y.optString("status").equals("ok") && !y.optString("text").isEmpty()) escuchar(n);
        }

        private void escuchar(long n) { Voz.leer(m, x, n, () -> { if (abierta) m.refrescar(); }, m::aviso); }

        /** Guarda lo que está sin enviar. Lo que va en camino no se borra hasta que la PC lo confirma. */
        private void borrador() {
            String t = envio != null ? envio.optString("text") : campo.getText().toString();
            JSONArray a = envio != null ? envio.optJSONArray("archivos") : adjuntos;
            android.content.SharedPreferences.Editor e = red.ajustes.edit();
            if (t.isEmpty()) e.remove("borrador/" + clave); else e.putString("borrador/" + clave, t);
            if (a.length() == 0) e.remove("adjuntos/" + clave); else e.putString("adjuntos/" + clave, a.toString());
            if (repetir.isEmpty()) e.remove("repetir/" + clave).remove("repetir_id/" + clave);
            else e.putString("repetir/" + clave, repetir).putString("repetir_id/" + clave, repetirId);
            e.apply();
        }

        void cabecera(LinearLayout c) {
            c.addView(retrato(u, 42));
            LinearLayout d = u.columna();
            u.pon(d, u.unaLinea(u.titulo(id == 0 ? "Rory Armidel" : titulo, 18)), 0);
            boolean va = impide(x).isEmpty() && fallo.isEmpty();
            JSONObject a = va ? animoDe(x) : null;
            String estado = !va ? "sin conexión con Rory" : ocupada() ? "escribiendo…" : id == 0 ? "conversación nueva" : a == null ? "Rory Armidel · en línea" : "en línea", siente = indicador(a);
            android.text.SpannableString t = new android.text.SpannableString(a == null ? estado : siente + " · " + estado);
            if (a != null) t.setSpan(new android.text.style.ForegroundColorSpan((Integer) aspecto(a.optString("state"))[1]), 0, siente.length(), 0);
            u.pon(d, u.unaLinea(u.texto(t, 13, va ? Ui.VERDE : Ui.AMBAR)), 0);
            if (a != null) {
                d.setMinimumHeight(u.dp(48)); d.setGravity(Gravity.CENTER_VERTICAL); d.setBackground(u.pulsable(0, 0, 8));
                d.setContentDescription(titulo + ". Estado de ánimo: " + a.optString("label") + ", intensidad " + a.optInt("intensity") + ". " + estado);
                d.setOnClickListener(z -> animo(m, u, x));
            }
            u.crece(c, d, 10);
            if (x.tiene("rory-options")) {
                boolean si = conVoz();
                ImageView w = boton(u, si ? R.drawable.i_voz : R.drawable.i_voz_no, si ? "Voz activada. Tocar para silenciar" : "Voz desactivada. Tocar para que lea sus respuestas", () -> {
                    red.ajustes.edit().putBoolean(Voz.clave(x), !si).apply();
                    if (si) Voz.parar();
                    m.aviso(si ? "Rory ya no leerá sus respuestas aquí" : "Rory leerá aquí sus próximas respuestas");
                    m.refrescar();
                });
                if (!si) w.setColorFilter(Ui.TENUE);
                c.addView(w);
            }
            ImageView v = boton(u, R.drawable.i_puntos, "Opciones de la conversación", () -> {});
            v.setOnClickListener(z -> {
                java.util.List<Object[]> o = new java.util.ArrayList<>();
                o.add(new Object[] {R.drawable.i_engranaje, "Opciones de Rory", (Runnable) () -> ajustes(m, u, x)});
                o.add(new Object[] {R.drawable.i_pulso, "Estado de ánimo", (Runnable) () -> animo(m, u, x)});
                if (id != 0) o.addAll(java.util.Arrays.asList(opciones(m, u, x, id, titulo, () -> { if (abierta) m.onBackPressed(); })));
                m.menu(z, o.toArray(new Object[0][]));
            });
            c.addView(v);
        }

        private void validar() {
            boolean para = ocupada() && envio == null;
            String t = campo.getText().toString();
            enviar.setText(para ? "■" : "➤"); enviar.setTextSize(20);
            enviar.setContentDescription(para ? "Detener" : "Enviar");
            u.habilitar(clip, envio == null);
            u.habilitar(enviar, impide(x).isEmpty() && envio == null && (para || copiando == 0 && (!t.trim().isEmpty() || adjuntos.length() > 0)));
        }

        private void pulsado() {
            if (envio != null) return;
            if (ocupada()) { orden(m, x, "stop", id, null, reloj::ya); return; }
            String t = campo.getText().toString().trim(), igual = t + adjuntos;
            try {
                if (!igual.equals(repetir) || repetirId.isEmpty()) { repetir = igual; repetirId = java.util.UUID.randomUUID().toString(); }
                JSONObject c = new JSONObject().put("id", repetirId).put("conversation", id == 0 ? JSONObject.NULL : id).put("text", t), e = new JSONObject().put("text", t).put("archivos", adjuntos);
                envio = e;
                Voz.parar();
                enterada = true;      // lo que conteste a esto ya es nuevo
                if (datos != null && hablado == 0) { JSONArray ya = datos.optJSONArray("messages"); if (ya.length() > 0) hablado = ya.optJSONObject(ya.length() - 1).optLong("id"); }
                adjuntos = new JSONArray();
                campo.setText("");
                pintarTira();
                borrador();
                red.rory(x, c, e.optJSONArray("archivos"), (r, error, incierto) -> llego(r, error, incierto, e));
            } catch (JSONException e) { throw new IllegalStateException(e); }
            huella = ""; m.refrescar(); abajo();
        }

        private void llego(JSONObject r, String error, boolean incierto, JSONObject e) {
            envio = null;
            JSONArray a = e.optJSONArray("archivos");
            if (error == null) {
                Adjuntos.borrar(m.getApplicationContext(), a);
                red.ajustes.edit().remove("borrador/" + clave).remove("adjuntos/" + clave).remove("repetir/" + clave).remove("repetir_id/" + clave).apply();
                repetir = ""; repetirId = "";
                if (id == 0) { id = r.optLong("conversation"); clave = "rory/" + x.id + "/" + id; titulo = Textos.recorta(e.optString("text").isEmpty() ? "Rory Armidel" : e.optString("text"), 60); }
                if (abierta) { borrador(); reloj.ya(); }
            } else {
                m.aviso(incierto ? "No se sabe si llegó: " + error + ". Puedes volver a enviarlo; no se duplicará." : error);
                if (!abierta) return;      // el borrador guardado (y su id de reintento) sigue ahí
                String nuevo = campo.getText().toString(), enviado = e.optString("text");
                for (int i = 0; i < adjuntos.length(); i++) a.put(adjuntos.opt(i));
                adjuntos = a;
                campo.setText(enviado.isEmpty() ? nuevo : nuevo.isEmpty() ? enviado : enviado + "\n" + nuevo); campo.setSelection(campo.length());
                pintarTira();
                borrador();
            }
            if (abierta) { huella = ""; m.refrescar(); }
        }

        // ---- adjuntos ----

        private void adjuntar(View v) {
            int quedan = Adjuntos.CUANTOS - adjuntos.length() - copiando;
            if (quedan <= 0) { m.aviso("Hasta " + Adjuntos.CUANTOS + " archivos por mensaje"); return; }
            m.menu(v, new Object[][] {
                {R.drawable.i_camara, "Tomar foto", (Runnable) () -> m.tomarFoto(this::recibe)},
                {R.drawable.i_imagen, "Fotos y videos", (Runnable) () -> m.elegirGaleria(quedan, this::recibe)},
                {R.drawable.i_documento, "Documento", (Runnable) () -> m.elegirDocumento(this::recibe)}});
        }

        private void recibe(List<android.net.Uri> lista) {
            int quedan = Adjuntos.CUANTOS - adjuntos.length() - copiando;
            if (lista.size() > quedan) m.aviso("Hasta " + Adjuntos.CUANTOS + " archivos por mensaje: se añaden los primeros " + quedan);
            android.content.Context c = m.getApplicationContext();
            for (android.net.Uri a : lista.subList(0, Math.min(quedan, lista.size()))) {
                copiando++;
                Adjuntos.hilo.execute(() -> {
                    JSONObject f = null; String error = null;
                    try {
                        f = Adjuntos.copiar(c, a);
                        String n = f.optString("name");
                        error = Adjuntos.tipo(f).equals("audio") ? "Rory todavía no puede escuchar audios" : f.optLong("size") > MAXIMO && !Adjuntos.tipo(f).equals("video") ? n + " pasa de 20 MB, lo máximo que admite Rory" : null;
                        if (error != null) { Adjuntos.saliente(c, f.optString("id")).delete(); f = null; }
                    } catch (java.io.IOException | JSONException e) { error = e.getMessage(); }
                    JSONObject r = f; String e = error;
                    m.runOnUiThread(() -> { copiando--; if (r != null) adjuntos.put(r); else m.aviso(e); pintarTira(); if (envio == null) borrador(); });
                });
            }
            pintarTira();
        }

        private void pintarTira() {
            tira.removeAllViews();
            for (int i = 0; i < adjuntos.length(); i++) {
                JSONObject f = adjuntos.optJSONObject(i);
                int cual = i;
                LinearLayout k = u.fila();
                k.setBackground(new Corte(SUYA, Ui.BORDE, u.dp(1), u.dp(8))); k.setPadding(u.dp(6), u.dp(6), 0, u.dp(6));
                if (Adjuntos.tipo(f).equals("document")) k.addView(u.icono(R.drawable.i_documento, Ui.ROSA, 40)); else k.addView(foto(f, 44, 44));
                u.pon(k, u.unaLinea(u.texto(f.optString("name"), 13, Ui.TEXTO)), 8).setMaxWidth(u.dp(130));
                TextView q = u.texto("✕", 16, Ui.TENUE);
                q.setGravity(Gravity.CENTER); q.setMinWidth(u.dp(44)); q.setMinHeight(u.dp(44)); q.setContentDescription("Quitar " + f.optString("name"));
                q.setOnClickListener(v -> { adjuntos.remove(cual); Adjuntos.saliente(m, f.optString("id")).delete(); pintarTira(); borrador(); });
                u.pon(k, q, 0);
                u.pon(tira, k, i == 0 ? 0 : 6);
            }
            if (copiando > 0) u.pon(tira, u.texto("Preparando archivo…", 13, Ui.TENUE), 8);
            validar();
        }

        private ImageView foto(JSONObject f, int ancho, int alto) {
            ImageView v = new ImageView(m);
            v.setScaleType(ImageView.ScaleType.CENTER_CROP); v.setBackgroundColor(Ui.FONDO);
            v.setContentDescription("Imagen " + f.optString("name"));
            v.setLayoutParams(new LinearLayout.LayoutParams(u.dp(ancho), u.dp(alto)));
            Adjuntos.miniatura(v, x, f);
            return v;
        }

        private void enlace(LinearLayout b, String t, String url, float arriba) {
            TextView v = u.pon(b, u.texto(t, 12, url.startsWith("https://") || url.startsWith("http://") ? Ui.TURQUESA : META), arriba);
            v.setMaxLines(2); v.setEllipsize(android.text.TextUtils.TruncateAt.END);
            if (!url.startsWith("https://") && !url.startsWith("http://")) return;
            v.setMinHeight(u.dp(36)); v.setGravity(Gravity.CENTER_VERTICAL);
            v.setOnClickListener(z -> {
                try { m.startActivity(new android.content.Intent(android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url)).addCategory(android.content.Intent.CATEGORY_BROWSABLE)); }
                catch (android.content.ActivityNotFoundException e) { m.aviso("No hay ningún navegador para abrirlo"); }
            });
        }

        private void archivos(LinearLayout b, JSONArray a, boolean abrir) {
            for (int i = 0; a != null && i < a.length(); i++) {
                JSONObject f = a.optJSONObject(i);
                if (!Adjuntos.tipo(f).equals("document")) {
                    boolean suya = f.has("credit");      // una imagen que ella encontró
                    ImageView v = suya ? foto(f, ANCHO, 188) : foto(f, 220, 165);
                    if (abrir) v.setOnClickListener(z -> m.abrirArchivo(x, f));
                    ((LinearLayout.LayoutParams) v.getLayoutParams()).topMargin = u.dp(4);
                    b.addView(v);
                    if (suya && !(f.optString("credit") + f.optString("page")).isEmpty()) { enlace(b, f.optString("credit").isEmpty() ? "Ver de dónde viene" : f.optString("credit"), f.optString("page"), 2); b.getChildAt(b.getChildCount() - 1).getLayoutParams().width = u.dp(ANCHO); }
                    continue;
                }
                LinearLayout k = u.fila();
                k.setPadding(u.dp(8), u.dp(8), u.dp(12), u.dp(8)); k.setBackground(new Corte(0x33000000, Ui.BORDE, u.dp(1), u.dp(8)));
                k.addView(u.icono(R.drawable.i_documento, Ui.ROSA, 28));
                TextView n = u.crece(k, u.texto(f.optString("name"), 14, Ui.TEXTO), 8);
                n.setMaxLines(2); n.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
                LinearLayout.LayoutParams q = new LinearLayout.LayoutParams(u.dp(220), -2);
                q.topMargin = u.dp(4);
                b.addView(k, q);
            }
        }

        // ---- pintar ----

        private void abajo() { s.post(() -> s.scrollTo(0, l.getHeight())); }

        void pinta() {
            validar();
            String no = impide(x), h = no + fallo + (datos == null ? "" : datos.optString("mark")) + (envio == null ? "" : envio) + letra() + id + "/" + Voz.leyendo() + x.tiene("rory-options");
            if (h.equals(huella)) return;      // sin cambios no se pierde la posición ni el texto seleccionado
            boolean fin = primera || l.getHeight() - s.getScrollY() - s.getHeight() < u.dp(120);
            huella = h;
            avisos.removeAllViews(); l.removeAllViews();
            dia = "";
            String malo = no.isEmpty() ? fallo : no;
            if (!malo.isEmpty()) {
                TextView t = u.pon(avisos, u.texto(malo, 14, Ui.AMBAR), 6);
                t.setPadding(u.dp(14), u.dp(10), u.dp(14), u.dp(10)); t.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
            }
            JSONArray a = datos == null ? null : datos.optJSONArray("messages");
            int ant = datos == null ? 0 : datos.optInt("earlier");
            if (ant > 0) nota(ant == 1 ? "Hay 1 mensaje anterior en su chat de la PC. Rory lo conserva." : "Hay " + ant + " mensajes anteriores en su chat de la PC. Rory los conserva.");
            for (int i = 0; a != null && i < a.length(); i++) mensaje(a.optJSONObject(i), i == a.length() - 1);
            if (envio != null) {
                LinearLayout b = burbuja(true, 0);
                archivos(b, envio.optJSONArray("archivos"), false);
                if (!envio.optString("text").isEmpty()) u.bajoArchivos(u.pon(b, u.texto(envio.optString("text"), 16 * letra(), Ui.TEXTO), 4), envio.optJSONArray("archivos"));
                boolean clip = false;
                for (int i = 0; i < envio.optJSONArray("archivos").length(); i++) clip |= Adjuntos.tipo(envio.optJSONArray("archivos").optJSONObject(i)).equals("video");
                meta(b, clip ? "Enviando y preparando el video…" : "Enviando…", Ui.TENUE);
            }
            if (id == 0 && envio == null) bienvenida();
            else if (l.getChildCount() == 0 && malo.isEmpty()) u.pon(l, u.texto(datos == null ? "Abriendo la conversación…" : "Esta conversación está vacía. Escribe para empezar.", 15, Ui.TENUE), 24).setGravity(Gravity.CENTER);
            if (l.getChildCount() > 0 && datos != null) primera = false;
            if (fin) abajo();
        }

        private void bienvenida() {
            LinearLayout c = u.pon(l, u.columna(), 28);
            c.setGravity(Gravity.CENTER_HORIZONTAL);
            c.addView(retrato(u, 132));
            JSONObject g = listas.get(x.id);
            boolean manos = g != null && g.optBoolean("hands");
            u.pon(c, u.titulo("Todavía no sé quién soy, pero sí sé escucharte.", 18), 14).setGravity(Gravity.CENTER);
            TextView t = u.pon(c, u.texto("Puedes mandarle fotos, videos, PDF y otros documentos, y pedirle que busque algo en internet." + (manos ? " También hace encargos sencillos en tu PC, como abrir un programa o poner música." : ""), 14, Ui.TENUE), 8);
            t.setGravity(Gravity.CENTER); t.setPadding(u.dp(24), 0, u.dp(24), 0);
        }

        private void nota(String t) {
            TextView v = u.suelto(l, u.texto(t, 12, META), 10);
            v.setPadding(u.dp(12), u.dp(4), u.dp(12), u.dp(4)); v.setBackground(new Corte(SUYA, 0, 0, u.dp(6))); v.setGravity(Gravity.CENTER);
            ((LinearLayout.LayoutParams) v.getLayoutParams()).gravity = Gravity.CENTER_HORIZONTAL;
        }

        private LinearLayout burbuja(boolean mia, long hora) {
            if (hora > 0 && !Textos.dia(hora).equals(dia)) { dia = Textos.dia(hora); nota(dia); }
            LinearLayout b = u.columna(), f = u.fila();
            b.setPadding(u.dp(12), u.dp(7), u.dp(12), u.dp(6));
            float r = u.dp(10);
            b.setBackground(mia ? new Corte(MIA, 0xFFA8213B, u.dp(1), r, 0, r, r) : new Corte(SUYA, Ui.BORDE, u.dp(1), 0, r, r, r));
            f.setGravity(mia ? Gravity.END : Gravity.TOP);
            if (!mia) f.addView(retrato(u, 34));
            LinearLayout.LayoutParams q = new LinearLayout.LayoutParams(-2, -2);
            q.leftMargin = u.dp(mia ? 56 : 6); q.rightMargin = u.dp(mia ? 0 : 28);
            f.addView(b, q);
            u.pon(l, f, 8);
            return b;
        }

        private void meta(LinearLayout b, String t, int color) { u.pon(b, u.texto(t, 11, color), 1).setGravity(Gravity.END); }

        private void mensaje(JSONObject y, boolean ultimo) {
            boolean mia = y.optString("role").equals("user"), escribe = y.optString("status").equals("streaming");
            String t = y.optString("text"), e = y.optString("status"), via = y.optString("via");
            LinearLayout b = burbuja(mia, y.optLong("time"));
            archivos(b, y.optJSONArray("files"), true);
            JSONArray g = y.optJSONArray("files"), w0 = y.optJSONArray("sources");
            boolean hallada = g != null && g.length() > 0 && g.optJSONObject(0).has("credit");
            if (!t.isEmpty()) {
                TextView v = u.pon(b, u.texto(mia ? t : Textos.rico(t), 16 * letra(), Ui.TEXTO), 1);
                v.setTextIsSelectable(true);
                if (hallada) v.getLayoutParams().width = u.dp(ANCHO); else u.bajoArchivos(v, g);
            }
            for (int i = 0; w0 != null && i < w0.length(); i++) {
                JSONObject q = w0.optJSONObject(i);
                String host = android.net.Uri.parse(q.optString("url")).getHost();
                enlace(b, "↗ " + Textos.recorta(q.optString("title"), 70) + (host == null ? "" : " · " + host.replaceFirst("^www\\.", "")), q.optString("url"), i == 0 ? 4 : 0);
                if (hallada) b.getChildAt(b.getChildCount() - 1).getLayoutParams().width = u.dp(ANCHO);      // sin fijarlo, Android recorta las líneas de más
            }
            if (escribe) {
                String w = y.optString("work");
                TextView v = u.pon(b, u.texto(w.isEmpty() ? t.isEmpty() ? "Rory medita…" : "…" : "Rory: " + w + "…", 14, Ui.ROSA), 1);
                v.setTypeface(v.getTypeface(), android.graphics.Typeface.ITALIC);
            }
            if (!y.optString("error").isEmpty()) u.pon(b, u.texto(y.optString("error"), 14, Ui.AMBAR), 3);
            else if (e.equals("stopped") || e.equals("interrupted")) u.pon(b, u.texto(e.equals("stopped") ? "Respuesta detenida" : "Respuesta interrumpida", 13, Ui.AMBAR), 3);
            if (!y.optString("note").isEmpty()) u.pon(b, u.texto(y.optString("note"), 12, META), 3);
            if (!mia && ultimo && !escribe && !e.equals("ok")) {
                TextView v = u.pon(b, u.fuerte("Reintentar", 13, Ui.ROSA), 0);
                v.setGravity(Gravity.CENTER_VERTICAL); v.setMinHeight(u.dp(40));
                v.setOnClickListener(z -> { u.habilitar(v, false); orden(m, x, "retry", id, null, reloj::ya, () -> u.habilitar(v, true)); });
            }
            if (!mia && !escribe && !t.isEmpty() && x.tiene("rory-options")) {
                long n = y.optLong("id");
                boolean suena = Voz.leyendo() == n;
                TextView v = u.pon(b, u.fuerte(suena ? "■ Detener" : "♪ Escuchar", 13, Ui.ROSA), 0);
                v.setGravity(Gravity.CENTER_VERTICAL); v.setMinHeight(u.dp(40)); v.setPadding(0, 0, u.dp(16), 0);
                v.setOnClickListener(z -> { if (Voz.leyendo() == n) Voz.parar(); else escuchar(n); });
            }
            meta(b, (via.equals("nube") ? "nube · " : via.equals("local") ? "en tu PC · " : "") + Textos.reloj(y.optLong("time")), META);
        }
    }
}
