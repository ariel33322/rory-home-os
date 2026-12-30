package rory.bridge;

import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/** Un chat de un proyecto: el grupo («both», va a todas sus IA) o el individual con una de ellas. */
final class Chat {
    private static final class Fila {
        final boolean ordenada; final long orden; final Runnable pinta;
        Fila(long seq, long hora, Runnable r) { ordenada = seq > 0; orden = seq > 0 ? seq : hora; pinta = r; }
    }

    private final MainActivity m;
    private final Ui u;
    private final Red red = Red.de();
    private final LinearLayout enlace, l, pie;
    private final String tipo, clave;
    private final ScrollView s;
    private final EditText campo;
    private final TextView enviar, nota;
    private static final int LIENZO = Ui.FONDO, MIA = 0xF25A0F22, SUYA = 0xF21E0811, META = 0xFFC2AEB8;
    private String huella = "", grupo = "", autor = "", dia = "";
    private final LinearLayout busca;
    private final EditText aguja;
    private final TextView cuenta;
    private final List<TextView> hallados = new ArrayList<>();
    private int actual;
    private final LinearLayout tira, elige;      // elige: nombres que salen al escribir @
    private String ofrecidos = "";
    private final TextView hacia;
    private JSONArray adjuntos = new JSONArray();      // elegidos y todavía sin enviar
    private int copiando;
    private final android.os.Handler pulso = new android.os.Handler(android.os.Looper.getMainLooper());
    private final List<Runnable> relojes = new ArrayList<>();
    private final Runnable tic = new Runnable() {
        @Override public void run() {
            for (Runnable r : relojes) r.run();
            if (!relojes.isEmpty()) pulso.postDelayed(this, 1000);
        }
    };
    final View vista;

    Chat(MainActivity m, Ui u, Pc pc, String proyecto, String tipo) {
        this.m = m; this.u = u; this.tipo = tipo; clave = clave(pc, proyecto, tipo);
        LinearLayout todo = u.columna();
        enlace = u.columna();
        enlace.setPadding(u.dp(16), u.dp(8), u.dp(16), u.dp(8));
        todo.addView(enlace);
        busca = u.fila();
        busca.setPadding(u.dp(12), 0, u.dp(8), u.dp(8));
        aguja = u.campo("Buscar en este chat", "", false);
        cuenta = u.texto("", 13, Ui.TENUE);
        u.crece(busca, aguja, 0); u.pon(busca, cuenta, 8);
        for (int k = 0; k < 3; k++) {
            int paso = k;
            TextView b = u.boton(k == 0 ? "▲" : k == 1 ? "▼" : "✕", false, () -> { if (paso == 2) buscar(false); else ir(actual + (paso == 0 ? -1 : 1)); });
            b.setContentDescription(k == 0 ? "Coincidencia anterior" : k == 1 ? "Coincidencia siguiente" : "Cerrar búsqueda");
            b.setPadding(0, 0, 0, 0); b.setMinWidth(u.dp(42));
            u.pon(busca, b, 4);
        }
        busca.setVisibility(View.GONE);
        todo.addView(busca);
        aguja.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence a, int b, int c, int d) {}
            @Override public void onTextChanged(CharSequence a, int b, int c, int d) {}
            @Override public void afterTextChanged(Editable a) { huella = ""; Chat.this.m.refrescar(); ir(hallados.size() - 1); }
        });
        l = u.columna();
        l.setPadding(u.dp(8), u.dp(4), u.dp(8), u.dp(12));
        s = u.desliza(l);
        todo.addView(s, new LinearLayout.LayoutParams(-1, 0, 1));
        pie = u.columna();
        pie.setPadding(u.dp(8), u.dp(6), u.dp(8), u.dp(8));
        nota = u.pon(pie, u.texto("", 12, Ui.AMBAR), 0);
        elige = u.pon(pie, u.columna(), 0);
        elige.setBackground(new Corte(SUYA, Ui.BORDE, u.dp(1), u.dp(10))); elige.setVisibility(View.GONE);
        hacia = u.pon(pie, u.fuerte("", 13, Ui.TEXTO), 0);
        hacia.setGravity(Gravity.CENTER_VERTICAL); hacia.setMinHeight(u.dp(40)); hacia.setPadding(u.dp(12), 0, u.dp(12), 0);
        tira = u.fila();
        android.widget.HorizontalScrollView ht = new android.widget.HorizontalScrollView(m);
        ht.setHorizontalScrollBarEnabled(false); ht.addView(tira);
        u.pon(pie, ht, 0);
        try { adjuntos = new JSONArray(red.ajustes.getString("adjuntos/" + clave, "[]")); } catch (org.json.JSONException e) { /* sin borrador */ }
        LinearLayout f = u.fila();
        campo = u.campo("Mensaje", red.ajustes.getString("borrador/" + clave, ""), true);
        campo.setMaxLines(5);
        campo.setBackground(new Corte(SUYA, Ui.BORDE, u.dp(1), u.dp(10)));
        campo.setPadding(u.dp(16), u.dp(12), u.dp(16), u.dp(12));
        campo.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence a, int b, int c, int d) {}
            @Override public void onTextChanged(CharSequence a, int b, int c, int d) {}
            @Override public void afterTextChanged(Editable a) { validar(); }
        });
        campo.setTextSize(16 * letra());
        enviar = u.boton("➤", true, this::mandar);
        enviar.setTextSize(20); enviar.setContentDescription("Enviar"); enviar.setPadding(u.dp(3), 0, 0, 0);
        enviar.setBackground(u.pulsable(Ui.VINO, 0, 10));
        android.widget.ImageView clip = u.icono(R.drawable.i_clip, Ui.ROSA, 48);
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

    /** A qué chat pertenece una tarea: «both» (grupo) o una IA. Un traspaso se queda en el chat donde nació. */
    static String chatDe(Pc x, JSONObject t) {
        String c = t.optString("conversation", t.optString("id")), a = t.optString("agent");
        if (a.equals("both")) return a;
        JSONArray pr = x.lista("projects");
        for (int i = 0; i < pr.length(); i++) {
            JSONObject p = pr.optJSONObject(i), d = p.optJSONObject("direct");
            if (!p.optString("id").equals(t.optString("project"))) continue;
            if (c.equals(p.optString("conversation"))) return "both";
            if (d != null) for (java.util.Iterator<String> e = d.keys(); e.hasNext(); ) { String k = e.next(); if (c.equals(d.optString(k))) return k; }
        }
        JSONArray ta = x.lista("tasks");
        String dueno = a;
        for (int i = 0; i < ta.length(); i++) {
            JSONObject o = ta.optJSONObject(i);
            if (o.optString("id").equals(c)) dueno = o.optString("agent");
            else if (o.optString("conversation").equals(c) && !o.isNull("message") && o.optString("message").equals(c)) return "both";      // envío doble fuera del grupo
        }
        return dueno;
    }

    static boolean es(Pc x, JSONObject t, String proyecto, String tipo) { return t.optString("project").equals(proyecto) && chatDe(x, t).equals(tipo); }

    private static String clave(Pc x, String proyecto, String tipo) { return x.id + "/" + proyecto + (tipo.equals("both") ? "" : "/" + tipo); }

    /** Último número de orden de las respuestas de un chat, para saber si hay algo sin leer. */
    static long ultimo(Pc x, String proyecto, String tipo) {
        long n = 0;
        JSONArray a = x.lista("tasks");
        for (int i = 0; i < a.length(); i++) if (es(x, a.optJSONObject(i), proyecto, tipo)) n = Math.max(n, a.optJSONObject(i).optLong("replySeq"));
        return n;
    }

    static boolean nuevo(Pc x, String proyecto, String tipo) { return ultimo(x, proyecto, tipo) > Red.de().ajustes.getLong("leido/" + clave(x, proyecto, tipo), Long.MAX_VALUE); }

    void cerrar() {
        pulso.removeCallbacks(tic);
        relojes.clear();
        red.ajustes.edit().putString("borrador/" + clave, campo.getText().toString()).putString("adjuntos/" + clave, adjuntos.toString()).apply();
    }

    // ---- proyecto y destinatario ----

    private static String clave(Pc x) { return "proyecto/" + x.id; }

    static void elegirProyecto(Pc x, String id) { Red.de().ajustes.edit().putString(clave(x), id).apply(); }

    private JSONObject proyecto(Pc x) {
        JSONArray a = x.lista("projects");
        String id = red.ajustes.getString(clave(x), "");
        for (int i = 0; i < a.length(); i++) if (a.optJSONObject(i).optString("id").equals(id)) return a.optJSONObject(i);
        return a.optJSONObject(0);
    }

    /** Las llamadas con @ en un grupo. Vacío: el mensaje es para todas, o el chat es individual. */
    private List<String> llamadas() { return tipo.equals("both") ? Textos.para(campo.getText().toString()) : new ArrayList<>(); }

    /** A quién se dirige lo escrito. */
    private List<String> dirigido(Pc x) {
        if (!tipo.equals("both")) return new ArrayList<>(java.util.Collections.singletonList(tipo));
        return llamadas().isEmpty() ? grupo(x == null ? null : proyecto(x)) : llamadas();
    }

    /** Las IA que participan en el grupo. Una PC anterior no lo dice: son Codex y Claude. */
    static List<String> grupo(JSONObject p) {
        List<String> r = new ArrayList<>();
        JSONArray a = p == null ? null : p.optJSONArray("members");
        if (a == null) { r.add("codex"); r.add("claude"); } else for (int i = 0; i < a.length(); i++) r.add(a.optString(i));
        return r;
    }

    /** Elegir quién participa. La lista sale de lo que la PC sabe usar. */
    private void integrantes(Pc x) {
        JSONObject p = x == null ? null : proyecto(x);
        if (p == null || !x.enLinea()) { m.aviso("Conéctate a la PC para cambiar el grupo"); return; }
        if (!x.tiene("members")) { m.aviso("Reinicia Armidel en la PC para poder añadir IA"); return; }
        JSONArray a = x.lista("agents");
        List<String> ids = new ArrayList<>();
        for (int i = 0; i < a.length(); i++) {
            String id = a.optJSONObject(i).optString("id");
            if (!"rory".equals(id) || x.tiene("rory-group")) ids.add(id);      // una PC anterior no admite a Rory en grupos
        }
        String[] n = new String[ids.size()];
        boolean[] si = new boolean[n.length];
        List<String> hay = grupo(p);
        for (int i = 0; i < n.length; i++) {
            String id = ids.get(i);
            n[i] = Textos.agente(id) + (MainActivity.disponible(x, id) ? "" : " · apagada en la PC"); si[i] = hay.contains(id);
        }
        new android.app.AlertDialog.Builder(m).setTitle("IA de este grupo").setMultiChoiceItems(n, si, (d, i, v) -> si[i] = v)
                .setNegativeButton("Cancelar", null).setPositiveButton("Guardar", (d, w) -> {
            JSONArray q = new JSONArray();
            for (int i = 0; i < n.length; i++) if (si[i]) q.put(ids.get(i));
            if (q.length() == 0) { m.aviso("Deja al menos una IA en el grupo"); return; }
            if (q.length() == 1 && "rory".equals(q.optString(0))) { m.aviso("Rory acompaña al grupo: deja también a Codex, Claude o Antigravity"); return; }
            try {
                red.enviar(x, "/v1/members", new JSONObject().put("project", p.optString("id")).put("members", q), (r, e, i) -> m.aviso(e != null ? e : "Grupo actualizado"));
            } catch (org.json.JSONException e) { throw new IllegalStateException(e); }
        }).show();
    }

    /** Quién lo recibirá. Lo dirigido a todas va a las disponibles, avisando; si se llamó con @, van todas las llamadas o no sale. Vacío: no se puede. */
    private List<String> destino(Pc x) {
        List<String> r = dirigido(x), g = grupo(proyecto(x));
        boolean falta = r.removeIf(i -> !MainActivity.disponible(x, i) || tipo.equals("both") && !g.contains(i));
        return falta && !llamadas().isEmpty() ? new ArrayList<>() : r;
    }

    private static final java.util.regex.Pattern EMPIEZA = java.util.regex.Pattern.compile("(?:^|[\\s(\\[{,;:.¿?¡!/])@([a-z]*)$", java.util.regex.Pattern.CASE_INSENSITIVE);

    /** Al escribir @ en un grupo, enseña sus IA encima del cuadro. Tocar una la escribe. */
    private void sugerir(Pc x, List<String> grupo) {
        int fin = campo.getSelectionStart();
        String t = campo.getText().toString();
        java.util.regex.Matcher k = tipo.equals("both") && fin >= 0 && fin <= t.length() && (fin == t.length() || !t.substring(fin, fin + 1).matches("[\\w@-]")) ? EMPIEZA.matcher(t.substring(0, fin)) : null;
        List<String> r = new ArrayList<>();
        if (k != null && k.find()) {
            String q = k.group(1).toLowerCase(java.util.Locale.ROOT);
            r.addAll(grupo); r.add("todos");
            r.removeIf(i -> !i.startsWith(q) || i.equals(q));
        }
        StringBuilder h = new StringBuilder();
        for (String i : r) h.append(i).append(x != null && MainActivity.disponible(x, i)).append(' ');
        if (h.toString().equals(ofrecidos)) return;      // no rehacer la lista bajo el dedo
        ofrecidos = h.toString();
        elige.removeAllViews();
        for (String i : r) {
            boolean todas = i.equals("todos");
            LinearLayout f = u.fila();
            f.setMinimumHeight(u.dp(48)); f.setPadding(u.dp(12), 0, u.dp(12), 0); f.setBackground(u.pulsable(0, 0, 10));
            f.addView(todas ? u.icono(R.drawable.i_chat, Ui.ROSA, 28) : u.ia(i, 28));
            u.crece(f, u.texto(todas ? "Todas" : Textos.agente(i), 16, Ui.TEXTO), 12);
            if (!todas && (x == null || !MainActivity.disponible(x, i))) f.addView(u.texto("no disponible", 12, Ui.AMBAR));
            f.setOnClickListener(v -> {
                int b = campo.getSelectionStart(), a = campo.getText().toString().lastIndexOf('@', b - 1);
                if (a >= 0) { campo.getText().replace(a, b, "@" + i + " "); campo.setSelection(a + i.length() + 2); }
            });
            elige.addView(f);
        }
        elige.setVisibility(r.isEmpty() ? View.GONE : View.VISIBLE);
    }

    private void validar() {
        Pc x = red.elegida();
        List<String> grupo = grupo(x == null ? null : proyecto(x));
        sugerir(x, grupo);
        String t = campo.getText().toString();
        List<String> q = dirigido(x), solo = llamadas();
        hacia.setVisibility(solo.isEmpty() ? View.GONE : View.VISIBLE);
        if (!solo.isEmpty()) {
            hacia.setText("Solo para " + Textos.juntas(solo));
            hacia.setTextColor(solo.size() > 1 ? Ui.TEXTO : Textos.color(solo.get(0)));
        }
        u.habilitar(enviar, x != null && x.enLinea() && proyecto(x) != null && !destino(x).isEmpty() && copiando == 0 && (!t.trim().isEmpty() || adjuntos.length() > 0));
        String aviso = "";
        if (x != null && x.enLinea() && aviso.isEmpty()) {
            JSONArray a = x.lista("agents");
            for (int i = 0; i < a.length(); i++) {
                JSONObject y = a.optJSONObject(i);
                if (!solo.isEmpty() && solo.contains(y.optString("id")) && !grupo.contains(y.optString("id"))) aviso += (aviso.isEmpty() ? "" : "\n") + Textos.agente(y.optString("id")) + ": no está en este grupo";
                else if (q.contains(y.optString("id")) && !MainActivity.disponible(x, y.optString("id"))) aviso += (aviso.isEmpty() ? "" : "\n") + Textos.agente(y.optString("id")) + ": " + MainActivity.razon(y);
            }
            if (q.size() > 1 && !aviso.isEmpty() && !destino(x).isEmpty()) aviso += (destino(x).size() == 1 ? "\nPor ahora solo lo recibirá " : "\nPor ahora lo recibirán ") + Textos.juntas(destino(x)) + ".";
        }
        nota.setText(aviso);
        nota.setVisibility(aviso.isEmpty() ? View.GONE : View.VISIBLE);
    }

    private void mandar() {
        Pc x = red.elegida();
        JSONObject p = x == null ? null : proyecto(x);
        if (p == null) return;
        String t = campo.getText().toString(), c = p.optString("conversation");
        List<String> a = destino(x);
        if (a.isEmpty()) return;
        if (!tipo.equals("both")) { JSONObject d = p.optJSONObject("direct"); c = d == null ? "" : d.optString(tipo); }      // sin «direct», cada mensaje individual empieza de cero
        JSONArray f = adjuntos;
        adjuntos = new JSONArray();
        campo.setText("");
        pintarTira();
        cerrar();      // el borrador ya no guarda lo enviado
        red.instruir(x, p.optString("id"), a, c.isEmpty() ? null : c, t, f, (r, error, incierto) -> { if (error != null) m.aviso(error); });
        m.refrescar();
        abajo();
    }

    // ---- adjuntos ----

    private void adjuntar(View v) {
        Pc x = red.elegida();
        if (x == null) return;
        if (!x.tiene("files")) { m.aviso(x.enLinea() ? "Reinicia el puente en la computadora para poder enviar archivos" : "Conecta con la computadora para enviar archivos"); return; }
        int quedan = Adjuntos.CUANTOS - adjuntos.length() - copiando;
        if (quedan <= 0) { m.aviso("Hasta " + Adjuntos.CUANTOS + " archivos por mensaje"); return; }
        m.menu(v, new Object[][] {
            {R.drawable.i_camara, "Tomar foto", (Runnable) () -> m.tomarFoto(this::recibe)},
            {R.drawable.i_imagen, "Fotos y videos", (Runnable) () -> m.elegirGaleria(quedan, this::recibe)},
            {R.drawable.i_audio, "Audio", (Runnable) () -> m.elegirAudio(this::recibe)},
            {R.drawable.i_documento, "Documento", (Runnable) () -> m.elegirDocumento(this::recibe)}});
    }

    private void recibe(List<android.net.Uri> l) {
        int quedan = Adjuntos.CUANTOS - adjuntos.length() - copiando;
        if (l.size() > quedan) m.aviso("Hasta " + Adjuntos.CUANTOS + " archivos por mensaje: se añaden los primeros " + quedan);
        android.content.Context c = m.getApplicationContext();
        for (android.net.Uri a : l.subList(0, Math.min(quedan, l.size()))) {
            copiando++;
            Adjuntos.hilo.execute(() -> {
                JSONObject f = null; String error = null;
                try { f = Adjuntos.copiar(c, a); } catch (java.io.IOException | org.json.JSONException e) { error = e.getMessage(); }
                JSONObject r = f; String e = error;
                m.runOnUiThread(() -> { copiando--; if (r != null) adjuntos.put(r); else m.aviso(e); pintarTira(); cerrar(); });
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
            if (Adjuntos.tipo(f).equals("document")) k.addView(u.icono(R.drawable.i_documento, Ui.ROSA, 40));
            else if (Adjuntos.tipo(f).equals("audio")) k.addView(u.icono(R.drawable.i_audio, Ui.ROSA, 40));
            else k.addView(cuadro(red.elegida(), f, 44, 44));
            TextView n = u.pon(k, u.unaLinea(u.texto(f.optString("name"), 13, Ui.TEXTO)), 8);
            n.setMaxWidth(u.dp(130));
            TextView q = u.texto("✕", 16, Ui.TENUE);
            q.setGravity(Gravity.CENTER); q.setMinWidth(u.dp(44)); q.setMinHeight(u.dp(44)); q.setContentDescription("Quitar " + f.optString("name"));
            q.setOnClickListener(v -> { adjuntos.remove(cual); Adjuntos.saliente(m, f.optString("id")).delete(); pintarTira(); cerrar(); });
            u.pon(k, q, 0);
            u.pon(tira, k, i == 0 ? 0 : 6);
        }
        if (copiando > 0) u.pon(tira, u.texto("Preparando archivo…", 13, Ui.TENUE), 8);
        validar();
    }

    private View cuadro(Pc x, JSONObject f, int ancho, int alto) {
        android.widget.FrameLayout c = new android.widget.FrameLayout(m);
        android.widget.ImageView v = new android.widget.ImageView(m);
        v.setScaleType(android.widget.ImageView.ScaleType.CENTER_CROP); v.setBackgroundColor(LIENZO);
        if (x != null) Adjuntos.miniatura(v, x, f);
        c.addView(v, new android.widget.FrameLayout.LayoutParams(-1, -1));
        boolean video = Adjuntos.tipo(f).equals("video");
        if (video) {
            TextView t = u.fuerte("▶", ancho > 60 || ancho < 0 ? 22 : 12, 0xFFFFFFFF);
            int d = u.dp(ancho > 60 || ancho < 0 ? 46 : 22);
            t.setGravity(Gravity.CENTER); t.setBackground(Ui.forma(0xB3000000, 0, d, 0));
            c.addView(t, new android.widget.FrameLayout.LayoutParams(d, d, Gravity.CENTER));
        }
        c.setContentDescription((video ? "Video " : "Imagen ") + f.optString("name"));
        c.setLayoutParams(new LinearLayout.LayoutParams(ancho < 0 ? ancho : u.dp(ancho), u.dp(alto)));
        return c;
    }

    private View documento(Pc x, JSONObject f) {
        LinearLayout k = u.fila(), d = u.columna();
        k.setMinimumHeight(u.dp(52)); k.setPadding(u.dp(8), u.dp(6), u.dp(12), u.dp(6)); k.setBackground(u.pulsable(0x33000000, Ui.BORDE, 8));
        k.addView(u.icono(R.drawable.i_documento, Ui.ROSA, 32));
        TextView n = marcable(u.pon(d, u.texto(f.optString("name"), 14, Ui.TEXTO), 0));
        n.setMaxLines(2); n.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
        u.pon(d, u.texto(Adjuntos.tamano(f.optLong("size")), 12, META), 0);
        u.crece(k, d, 8);
        k.setOnClickListener(v -> m.abrirArchivo(x, f));
        return k;
    }

    /** Se oye aquí mismo; manteniéndolo pulsado se abre con otra app. */
    private View audio(Pc x, JSONObject f, boolean abrir) {
        Sonido.Tarjeta k = new Sonido.Tarjeta(u, x, f, META, m::aviso);
        marcable(k.nombre);
        if (abrir) k.setOnLongClickListener(v -> { Sonido.pausar(); m.abrirArchivo(x, f); return true; });
        return k;
    }

    private void pintarArchivos(LinearLayout b, Pc x, JSONArray a, boolean abrir) {
        for (int i = 0; a != null && i < a.length(); i++) {
            JSONObject f = a.optJSONObject(i);
            boolean son = Adjuntos.tipo(f).equals("audio"), doc = son || Adjuntos.tipo(f).equals("document");
            View v = son ? audio(x, f, abrir) : doc ? documento(x, f) : cuadro(x, f, 220, 165);
            LinearLayout.LayoutParams q = new LinearLayout.LayoutParams(u.dp(220), doc ? -2 : u.dp(165));
            q.topMargin = u.dp(4);
            if (!abrir) v.setOnClickListener(null); else if (!doc) v.setOnClickListener(z -> m.abrirArchivo(x, f));
            b.addView(v, q);
        }
    }

    /** Fotos y videos en cuadrícula y, debajo, los audios y los documentos. */
    private void multimedia(LinearLayout c, Pc x, String id) {
        List<JSONObject> tareas = new ArrayList<>(), fotos = new ArrayList<>(), audios = new ArrayList<>(), docs = new ArrayList<>();
        JSONArray ta = x.lista("tasks");
        for (int i = 0; i < ta.length(); i++) if (es(x, ta.optJSONObject(i), id, tipo)) tareas.add(ta.optJSONObject(i));
        tareas.sort((a, b) -> Long.compare(b.optLong("created"), a.optLong("created")));
        Set<String> vistos = new HashSet<>();
        for (JSONObject t : tareas) {
            for (String campoArr : new String[] {"attachments", "captures"}) {
                JSONArray a = t.optJSONArray(campoArr);
                for (int i = 0; a != null && i < a.length(); i++) { JSONObject f = a.optJSONObject(i); if (vistos.add(f.optString("id"))) (Adjuntos.tipo(f).equals("document") ? docs : Adjuntos.tipo(f).equals("audio") ? audios : fotos).add(f); }
            }
        }
        if (vistos.isEmpty()) { m.vacio(c, "Sin archivos todavía", "Las fotos, los videos, los audios y los documentos que envíes en este chat aparecerán aquí."); return; }
        if (!fotos.isEmpty()) u.pon(c, u.titulo("Fotos y videos", 16), 16);
        LinearLayout f = null;
        for (int i = 0; i < (fotos.size() + 2) / 3 * 3; i++) {
            if (i % 3 == 0) f = u.pon(c, u.fila(), i == 0 ? 8 : 4);
            View v = i < fotos.size() ? cuadro(x, fotos.get(i), -1, 112) : new View(m);
            JSONObject a = i < fotos.size() ? fotos.get(i) : null;
            if (a != null) v.setOnClickListener(z -> m.abrirArchivo(x, a));
            LinearLayout.LayoutParams q = new LinearLayout.LayoutParams(0, u.dp(112), 1);
            q.leftMargin = i % 3 == 0 ? 0 : u.dp(4);
            f.addView(v, q);
        }
        if (!audios.isEmpty()) u.pon(c, u.titulo("Audios", 16), 18);
        for (JSONObject d : audios) u.pon(c, audio(x, d, true), 8);
        if (!docs.isEmpty()) u.pon(c, u.titulo("Documentos", 16), 18);
        for (JSONObject d : docs) u.pon(c, documento(x, d), 8);
    }

    // ---- búsqueda ----

    private void buscar(boolean si) {
        busca.setVisibility(si ? View.VISIBLE : View.GONE);
        android.view.inputmethod.InputMethodManager t = m.getSystemService(android.view.inputmethod.InputMethodManager.class);
        if (si) { aguja.requestFocus(); t.showSoftInput(aguja, 0); }
        else { aguja.setText(""); aguja.clearFocus(); t.hideSoftInputFromWindow(aguja.getWindowToken(), 0); abajo(); }
    }

    /** Sin acentos ni mayúsculas, conservando la posición de cada letra. */
    static String llano(String t) {
        StringBuilder b = new StringBuilder(t.length());
        for (int i = 0; i < t.length(); i++) b.append(Character.toLowerCase(java.text.Normalizer.normalize(t.substring(i, i + 1), java.text.Normalizer.Form.NFD).charAt(0)));
        return b.toString();
    }

    private TextView marcable(TextView v) {
        String n = llano(aguja.getText().toString().trim()), t = llano(v.getText().toString());
        if (n.isEmpty() || !t.contains(n)) return v;
        android.text.SpannableString s = new android.text.SpannableString(v.getText());
        for (int i = t.indexOf(n); i >= 0; i = t.indexOf(n, i + n.length())) s.setSpan(new android.text.style.BackgroundColorSpan(0xFF8A5A12), i, i + n.length(), 0);
        v.setText(s);
        hallados.add(v);
        return v;
    }

    private void ir(int k) {
        int n = hallados.size();
        cuenta.setText(aguja.length() == 0 ? "" : n == 0 ? "0" : (actual = (k + n) % n) + 1 + " de " + n);
        if (n == 0) return;
        TextView v = hallados.get(actual);
        s.post(() -> {
            if (!v.isAttachedToWindow()) return;
            android.graphics.Rect r = new android.graphics.Rect(0, 0, v.getWidth(), v.getHeight());
            s.offsetDescendantRectToMyCoords(v, r);
            s.scrollTo(0, Math.max(0, r.top - s.getHeight() / 3));
        });
    }

    // ---- menú ----

    static boolean mudo(Pc x, JSONObject t) { return Red.de().ajustes.getBoolean("mudo/" + clave(x, t.optString("project"), chatDe(x, t)), false); }

    private void menu(View v) {
        Pc x = red.elegida();
        boolean mudo = red.ajustes.getBoolean("mudo/" + clave, false);
        List<Object[]> op = new ArrayList<>();
        if (tipo.equals("both")) op.add(new Object[] {R.drawable.i_mas, "Añadir o quitar IA", (Runnable) () -> integrantes(x)});
        op.addAll(java.util.Arrays.asList(new Object[][] {
            {R.drawable.i_lupa, "Buscar", (Runnable) () -> buscar(true)},
            {R.drawable.i_documento, "Contexto", (Runnable) () -> { ficha = null; pedida = ""; m.abrir(m.lista("Contexto", c -> contexto(c, x))); }},
            {R.drawable.i_reloj, "Historial y permisos", (Runnable) () -> m.abrir(m.lista("Historial", c -> historial(c, x)))},
            {R.drawable.i_campana, mudo ? "Activar avisos" : "Silenciar avisos", (Runnable) () -> {
                red.ajustes.edit().putBoolean("mudo/" + clave, !mudo).apply();
                m.aviso(mudo ? "Avisos activados en este chat" : "Este chat ya no avisa de respuestas. Las autorizaciones sí avisan.");
            }},
            {R.drawable.i_info, "Información", (Runnable) () -> m.abrir(m.lista("Información", c -> informacion(c, x)))},
            {R.drawable.i_borrar, "Vaciar chat", (Runnable) () -> m.borrar(x, proyecto(x), tipo, false)},
            {R.drawable.i_borrar, tipo.equals("both") ? "Eliminar grupo" : "Eliminar chat", (Runnable) () -> m.borrar(x, proyecto(x), tipo, true)}}));
        m.menu(v, op.toArray(new Object[0][]));
    }

    private JSONObject ficha;                    // contexto del chat abierto, tal como lo dio la PC
    private String pedida = "", fallo = "";

    /** Lo que las IA reciben con cada mensaje para continuar donde se quedaron. */
    private void contexto(LinearLayout c, Pc x) {
        if ("rory".equals(tipo)) { m.vacio(c, "Memoria propia de Rory", "Rory lleva su propia memoria en su chat del escritorio, aparte de las fichas de contexto de Armidel."); return; }
        JSONObject p = proyecto(x), todos = p == null ? null : p.optJSONObject("contexts"), d = p == null ? null : p.optJSONObject("direct");
        if (todos == null || d == null) { m.vacio(c, "Sin contexto", "Actualiza Armidel en la PC para usar el contexto."); return; }
        String conv = tipo.equals("both") ? p.optString("conversation") : d.optString(tipo), marca = conv + todos.optString(conv);
        if (!marca.equals(pedida) && x.enLinea()) { pedida = marca; trae(c, x, conv); }
        m.conPc(c);
        u.pon(c, u.texto("Las IA lo reciben con cada mensaje. Así continúan donde se quedaron aunque se llene su memoria.", 14, Ui.TENUE), 8);
        if (ficha == null) { u.pon(c, u.texto(fallo.isEmpty() ? x.enLinea() ? "Cargando…" : "Conéctate a la PC para verlo." : fallo, 15, Ui.AMBAR), 16); return; }
        String e = ficha.optString("state"), autor = ficha.optString("author"), texto = ficha.optString("text"), error = ficha.optString("error");
        boolean ocupada = !e.equals("ready");
        u.pon(c, u.fuerte(e.equals("writing") ? "Actualizando…" : ocupada ? "En espera de turno…" : !autor.isEmpty() ? "Actualizado por " + Textos.agente(autor) + " · " + Textos.hora(ficha.optLong("updated"))
                : texto.isEmpty() ? "Todavía sin resumen de este chat" : "Tomado de los documentos del proyecto", 14, ocupada ? Ui.AMBAR : autor.isEmpty() ? Ui.TENUE : Ui.VERDE), 14);
        if (!error.isEmpty() || !fallo.isEmpty()) u.pon(c, u.texto(fallo.isEmpty() ? error : fallo, 14, Ui.AMBAR), 6);
        TextView b = u.boton("Actualizar ahora", true, () -> cambia(c, x, conv, "refresh", true));
        u.habilitar(b, !ocupada && x.enLinea());
        u.pon(c, b, 12);
        boolean sola = ficha.optBoolean("auto");
        TextView a = u.boton(sola ? "Cada día, si hay cambios: activado" : "Cada día, si hay cambios: desactivado", false, () -> cambia(c, x, conv, "auto", !sola));
        u.habilitar(a, x.enLinea());
        u.pon(c, a, 8);
        u.pon(c, u.texto("Cada actualización usa un turno de tu cuota incluida.", 12, Ui.TENUE), 6);
        if (!texto.isEmpty()) parte(c, tipo.equals("both") ? "Contexto del proyecto" : "De este chat", texto);
        if (!ficha.optString("project").isEmpty()) parte(c, "Contexto del proyecto", ficha.optString("project"));
    }

    private void parte(LinearLayout c, String titulo, String texto) {
        u.pon(c, u.titulo(titulo, 18), 20);
        TextView v = u.texto(texto, 14, Ui.TEXTO);
        v.setTextIsSelectable(true);
        u.pon(u.pon(c, u.tarjeta(null), 8), v, 0);
    }

    private void trae(LinearLayout c, Pc x, String conv) { red.consultar(x, "/v1/context?conversation=" + conv, (r, error, i) -> llega(c, x, conv, r, error)); }

    private void cambia(LinearLayout c, Pc x, String conv, String que, boolean valor) {
        try { red.enviar(x, "/v1/context", new JSONObject().put("conversation", conv).put(que, valor), (r, error, i) -> llega(c, x, conv, r, error)); }
        catch (org.json.JSONException e) { throw new IllegalStateException(e); }
    }

    private void llega(LinearLayout c, Pc x, String conv, JSONObject r, String error) {
        if (!c.isAttachedToWindow()) return;
        fallo = error == null ? "" : error;
        if (r != null) ficha = r;
        m.refrescar();
        if (r != null && !r.optString("state").equals("ready")) c.postDelayed(() -> { if (c.isAttachedToWindow()) trae(c, x, conv); }, 2500);
    }

    private String filtro = "Todo";
    private int corrido;

    private void historial(LinearLayout c, Pc x) {
        JSONObject p = proyecto(x);
        if (p == null) return;
        String id = p.optString("id");
        LinearLayout f = u.fila();
        for (String n : new String[] {"Todo", "Multimedia", "Permisos", "Traspasos", "Errores"}) {
            boolean y = n.equals(filtro);
            TextView v = u.boton(n, y, () -> { filtro = n; m.refrescar(); });
            v.setTextSize(14); v.setPadding(u.dp(14), 0, u.dp(14), 0); v.setSelected(y);
            u.pon(f, v, f.getChildCount() == 0 ? 0 : 6);
        }
        android.widget.HorizontalScrollView hs = new android.widget.HorizontalScrollView(m);
        hs.setHorizontalScrollBarEnabled(false); hs.addView(f);
        u.pon(c, hs, 8);
        hs.post(() -> hs.scrollTo(corrido, 0));
        hs.setOnScrollChangeListener((v, a, b, e, g) -> corrido = a);
        if (filtro.equals("Multimedia")) { multimedia(c, x, id); return; }
        // hora, quién, texto, color, permiso, IA
        List<Object[]> L = new ArrayList<>();
        Set<String> vistos = new HashSet<>();
        JSONArray ta = x.lista("tasks"), ap = x.lista("approvals");
        for (int i = 0; i < ta.length(); i++) {
            JSONObject t = ta.optJSONObject(i);
            if (!es(x, t, id, tipo)) continue;
            String a = Textos.agente(t.optString("agent")), de = t.optString("sender"), e = t.optString("status");
            long h = t.optLong("created"), hr = h;
            for (int k = 0; k < x.eventos.length(); k++) { JSONObject v = x.eventos.optJSONObject(k); if (v.optString("task").equals(t.optString("id")) && v.optString("type").equals("response")) hr = v.optLong("time"); }
            boolean todo = filtro.equals("Todo");
            if (ia(de) ? todo || filtro.equals("Traspasos") : todo && vistos.add(t.isNull("message") ? t.optString("id") : t.optString("message", t.optString("id"))))
                L.add(new Object[] {h, ia(de) ? Textos.agente(de) + " entregó una tarea a " + a : "Tú", Textos.contenido(t), ia(de) ? Textos.color(de) : Ui.ROSA, null, ia(de) ? de : ""});
            if (todo && !t.optString("reply").isEmpty()) L.add(new Object[] {hr, a, t.optString("reply"), Textos.color(t.optString("agent")), null, t.optString("agent")});
            if ((todo || filtro.equals("Errores")) && (e.equals("failed") || e.equals("uncertain"))) L.add(new Object[] {hr, a + ": " + Textos.tarea(e).toLowerCase(java.util.Locale.ROOT), t.optString("progress"), Textos.colorTarea(e), null, t.optString("agent")});
            if (todo || filtro.equals("Permisos")) for (int k = 0; k < ap.length(); k++) {
                JSONObject q = ap.optJSONObject(k), d = q.optJSONObject("detail");
                if (!q.optString("task").equals(t.optString("id"))) continue;
                L.add(new Object[] {q.optLong("decided") > 0 ? q.optLong("decided") : hr, a + " · " + (viva(q) ? "Pendiente de tu decisión" : Textos.resultado(q)), d == null ? q.optString("action") : d.optString("summary"), viva(q) ? Ui.AMBAR : Textos.colorResultado(q), q.optString("id"), t.optString("agent")});
            }
        }
        L.sort((a, b) -> Long.compare((Long) b[0], (Long) a[0]));
        String d = "";
        for (Object[] o : L) {
            if (!Textos.dia((Long) o[0]).equals(d)) { d = Textos.dia((Long) o[0]); u.pon(c, u.fuerte(d, 14, Ui.TENUE), 16); }
            TextView v = u.texto((String) o[2], 15, Ui.TEXTO);
            v.setMaxLines(3); v.setEllipsize(android.text.TextUtils.TruncateAt.END);
            LinearLayout k = u.pon(c, u.tarjeta(o[4] != null ? () -> m.abrirPermiso(x, (String) o[4]) : () -> v.setMaxLines(v.getMaxLines() == 3 ? Integer.MAX_VALUE : 3)), 8), g = u.fila();
            boolean suyo = !((String) o[5]).isEmpty();
            if (suyo) g.addView(u.ia((String) o[5], 22));
            u.crece(g, u.fuerte((String) o[1], 13, (Integer) o[3]), suyo ? 8 : 0);
            u.pon(g, u.texto(Textos.reloj((Long) o[0]), 12, Ui.TENUE), 8);
            u.pon(k, g, 0);
            u.pon(k, v, 3);
            if (o[4] != null) u.pon(k, u.fuerte("Ver detalle", 13, Ui.ROSA), 5);
        }
        if (L.isEmpty()) m.vacio(c, "Nada que mostrar", filtro.equals("Permisos") ? "En este chat no se ha pedido ninguna autorización reciente." : "No hay elementos de este tipo en este chat.");
        else u.pon(c, u.texto("Se muestra lo más reciente que conserva la computadora: hasta 100 tareas y 70 permisos entre todos los chats.", 12, Ui.TENUE), 16);
    }

    private void informacion(LinearLayout c, Pc x) {
        JSONObject p = proyecto(x);
        if (p == null) return;
        String id = p.optString("id"), ruta = p.optString("path");
        int n = 0, permisos = 0;
        JSONArray ta = x.lista("tasks"), ap = x.lista("approvals");
        for (int i = 0; i < ta.length(); i++) if (es(x, ta.optJSONObject(i), id, tipo)) {
            n++;
            for (int k = 0; k < ap.length(); k++) if (ap.optJSONObject(k).optString("task").equals(ta.optJSONObject(i).optString("id"))) permisos++;
        }
        m.parrafo(c, "Participantes", tipo.equals("both") ? "Tú, " + Textos.juntas(grupo(p)) + ". Cada mensaje lo reciben todas. Con @codex, @claude, @antigravity o @rory contestan solo las que llames, en ese orden." : "Tú y " + Textos.agente(tipo) + (p.optJSONObject("direct") == null ? ".\nTodavía no recuerda los mensajes anteriores: cada uno se responde por separado." : "."));
        m.parrafo(c, "Proyecto", x.proyecto(id) + "\n" + (ruta.isEmpty() ? "Solo texto, sin carpeta" : ruta));
        int lvl = p.optInt("level", 2);
        m.parrafo(c, "Trabajo en la PC", p.optBoolean("work") ? "Permitido · Nivel " + lvl + " (" + Textos.nivel(lvl) + ").\n" + Textos.nivelDetalle(lvl) + "\nEl nivel de permisos se cambia desde la ventana de Armidel en la PC."
                : "No permitido. Actívalo con «Dejar que trabajen», arriba en el chat.");
        m.parrafo(c, "Computadora", x.alias + "\n" + x.textoEnlace() + (x.visto > 0 ? "\nÚltima conexión: " + Textos.hora(x.visto / 1000) : ""));
        m.parrafo(c, "Actividad reciente", n + (n == 1 ? " tarea" : " tareas") + " y " + permisos + (permisos == 1 ? " permiso" : " permisos"));
        if (!p.optString("summary").isEmpty()) m.parrafo(c, "Contexto compartido", p.optString("summary"));
    }

    private void abajo() { s.post(() -> s.scrollTo(0, l.getHeight())); }

    // ---- pintar ----

    void pinta() {
        Pc x = red.elegida();
        enlace.removeAllViews();
        pie.setVisibility(x == null ? View.GONE : View.VISIBLE);
        if (x == null) { huella = ""; l.removeAllViews(); m.conPc(l); return; }
        pintarEnlace(x);
        validar();
        JSONObject p = proyecto(x);
        String id = p == null ? "" : p.optString("id");
        long n = ultimo(x, id, tipo);
        if (n != red.ajustes.getLong("leido/" + clave, -1)) red.ajustes.edit().putLong("leido/" + clave, n).apply();
        // Solo se repinta si cambió algo: así no se pierden la posición ni el texto seleccionado.
        String h = x.id + id + x.enLinea() + x.lista("projects") + x.lista("tasks") + x.lista("approvals") + x.salida + x.eventos.length() + x.next + MainActivity.pendientes(x).size();
        if (h.equals(huella)) return;
        boolean otro = !grupo.equals(x.id + id), final_ = otro || l.getHeight() - s.getScrollY() - s.getHeight() < u.dp(120);
        huella = h; grupo = x.id + id;
        pintarMensajes(x, id);
        if (busca.getVisibility() != View.VISIBLE && final_) abajo();
    }

    /** Como en WhatsApp: imagen, nombre, estado debajo y el control de conexión a la derecha. */
    void cabecera(LinearLayout c) {
        Pc x = red.elegida();
        LinearLayout f = u.fila();
        f.setMinimumHeight(u.dp(48));
        f.setBackground(u.pulsable(0, 0, 12));
        LinearLayout d = u.columna();
        u.pon(d, u.unaLinea(u.titulo((tipo.equals("both") ? "" : Textos.agente(tipo) + " · ") + (proyecto(x) == null ? "Sin proyecto" : x.proyecto(proyecto(x).optString("id"))), 18)), 0);
        String e = x.enLinea() ? "en línea" : x.pausada ? "desconectada" : x.enlace == Pc.Enlace.CONECTANDO ? "conectando…" : "sin conexión";
        u.pon(d, u.unaLinea(u.texto(x.alias + " ▾ · " + e, 13, x.enLinea() ? Ui.VERDE : MainActivity.colorEnlace(x))), 0);
        u.crece(f, d, 0);
        f.setContentDescription("Computadora elegida: " + x.alias + ", " + e + ". Toca para cambiar o agregar");
        f.setOnClickListener(v -> m.elegirPc());
        u.crece(c, f, 0);
        android.widget.ImageView v = u.icono(R.drawable.i_puntos, Ui.ROSA, 48);
        v.setPadding(u.dp(11), u.dp(11), u.dp(11), u.dp(11));
        v.setContentDescription("Opciones del chat"); v.setBackground(u.pulsable(0, 0, 8));
        v.setOnClickListener(this::menu);
        c.addView(v);
    }

    private TextView pildora(String t, int color, Runnable r) {
        TextView v = u.boton(t, false, r);
        v.setTextSize(13); v.setTextColor(color); v.setPadding(u.dp(14), 0, u.dp(14), 0); v.setMinHeight(u.dp(40));
        v.setBackground(u.pulsable(tinte(color), 0, 8));
        return v;
    }

    private static int tinte(int color) { return color & 0xFFFFFF | 0x2E000000; }

    private void pintarEnlace(Pc x) {
        LinearLayout g = u.fila();
        JSONArray a = x.lista("agents");
        for (int i = 0; i < a.length(); i++) {
            JSONObject y = a.optJSONObject(i);
            String e = y.optString("status");
            if (tipo.equals("both") ? !grupo(proyecto(x)).contains(y.optString("id")) : !tipo.equals(y.optString("id"))) continue;
            if (g.getChildCount() > 0) u.pon(g, u.texto("·", 13, Ui.TENUE), 8);
            u.pon(g, u.punto(x.enLinea() ? Textos.colorAgente(e) : Ui.TENUE), g.getChildCount() == 0 ? 0 : 8);
            g.getChildAt(g.getChildCount() - 1).getLayoutParams().width = g.getChildAt(g.getChildCount() - 1).getLayoutParams().height = u.dp(8);
            u.pon(g, u.unaLinea(u.texto(Textos.agente(y.optString("id")) + " " + (!x.enLinea() ? "sin conexión" : e.equals("ready") && tipo.equals("both") && grupo(proyecto(x)).size() > 2 ? "" : Textos.estadoAgente(e).toLowerCase(java.util.Locale.ROOT)), 13, Ui.TENUE)), 6);
        }
        String visto = x.visto > 0 ? "Última conexión: " + Textos.hora(x.visto / 1000) : "Todavía sin conexión";
        LinearLayout izq = u.columna(), fila = u.fila();
        u.pon(izq, g, 0);
        if (x.enLinea()) u.pon(izq, u.texto(visto, 12, Ui.TENUE), 2);
        u.crece(fila, izq, 0);
        u.pon(fila, x.enlace == Pc.Enlace.REVOCADA ? pildora("Ver PC", Ui.TEXTO, () -> m.irPestana("pcs")) : x.pausada ? pildora("Conectar", Ui.VERDE, () -> red.conectar(x)) : pildora("Desconectar", Ui.TENUE, () -> red.desconectar(x)), 8);
        u.pon(enlace, fila, 0);
        JSONObject pr = proyecto(x);
        if (x.enLinea() && pr != null && pr.optBoolean("work")) {
            int lvl = pr.optInt("level", 2);
            LinearLayout k = u.pon(enlace, u.fila(), 6);
            k.setPadding(u.dp(12), u.dp(6), u.dp(12), u.dp(6));
            k.setBackground(u.pulsable(lvl >= 4 ? tinte(Ui.AMBAR) : Ui.ALTA, lvl >= 4 ? Ui.AMBAR : 0, 8));
            u.crece(k, u.unaLinea(u.fuerte("Permisos: nivel " + lvl + " · " + Textos.nivel(lvl), 12, lvl >= 4 ? Ui.AMBAR : Ui.TENUE)), 0);
            u.pon(k, u.texto("Ver", 12, Ui.ROSA), 8);
            k.setOnClickListener(v -> new android.app.AlertDialog.Builder(m).setTitle("Nivel " + lvl + " · " + Textos.nivel(lvl))
                    .setMessage(Textos.nivelDetalle(lvl) + "\n\nPor seguridad, el nivel de permisos solo se cambia desde la ventana de Armidel en la PC.")
                    .setPositiveButton("Entendido", null).show());
        } else if (x.enLinea() && pr != null && !pr.optBoolean("work") && x.tiene("projects")) {
            LinearLayout k = u.pon(enlace, u.fila(), 8);
            k.setPadding(u.dp(14), u.dp(8), u.dp(8), u.dp(8));
            k.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
            u.crece(k, u.texto("Aquí solo conversan: no pueden tocar tu PC.", 13, Ui.AMBAR), 0);
            u.pon(k, pildora("Dejar que trabajen", Ui.ROSA, () -> m.trabajar(x, pr)), 8);
        }
        if (!x.enLinea()) {
            LinearLayout k = u.pon(enlace, u.fila(), 8);
            k.setPadding(u.dp(14), u.dp(8), u.dp(8), u.dp(8));
            k.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
            LinearLayout d = u.columna();
            u.pon(d, u.texto(x.textoEnlace(), 13, MainActivity.colorEnlace(x)), 0);
            u.pon(d, u.texto(visto, 12, Ui.TENUE), 2);
            u.crece(k, d, 0);
            if (!x.pausada && x.enlace != Pc.Enlace.CONECTANDO && x.enlace != Pc.Enlace.REVOCADA) u.pon(k, pildora("Reintentar", Ui.ROSA, () -> red.conectar(x)), 8);
        }
    }

    private void pintarMensajes(Pc x, String proyecto) {
        pulso.removeCallbacks(tic);
        relojes.clear();
        l.removeAllViews();
        hallados.clear();
        autor = dia = "";
        List<JSONObject> tareas = new ArrayList<>();
        JSONArray a = x.lista("tasks"), ap = x.lista("approvals");
        for (int i = 0; i < a.length(); i++) if (es(x, a.optJSONObject(i), proyecto, tipo)) tareas.add(a.optJSONObject(i));
        tareas.sort((b, c) -> Long.compare(b.optLong("created"), c.optLong("created")));
        List<Fila> filas = new ArrayList<>();
        Set<String> vistos = new HashSet<>();
        for (JSONObject t : tareas) {
            long hora = t.optLong("created"), seq = t.optLong("sentSeq"), fin = t.optLong("replySeq");
            String msg = t.isNull("message") ? "" : t.optString("message");
            if (msg.isEmpty() || vistos.add(msg)) {
                int n = 0;
                if (!msg.isEmpty()) for (JSONObject o : tareas) if (o.optString("message").equals(msg)) n++;
                String para = n > 1 ? "both" : t.optString("agent");
                filas.add(new Fila(seq, hora, () -> envio(x, t, para, marcas(tareas, t, msg))));
            }
            for (int i = 0; i < ap.length(); i++) {
                JSONObject k = ap.optJSONObject(i);
                if (k.optString("task").equals(t.optString("id")) && !viva(k)) filas.add(new Fila(k.optLong("seq", seq), hora, () -> permiso(x, k)));
            }
            JSONArray caps = t.optJSONArray("captures");
            boolean tieneCaps = caps != null && caps.length() > 0;
            if (Textos.finales.contains(t.optString("status")) || !t.optString("reply").isEmpty() || tieneCaps || t.optJSONObject("changes") != null)
                filas.add(new Fila(fin > 0 ? fin : seq, hora, () -> respuesta(x, t)));
        }
        filas.sort((b, c) -> b.ordenada != c.ordenada ? (b.ordenada ? 1 : -1) : Long.compare(b.orden, c.orden));
        for (Fila f : filas) f.pinta.run();
        // Al final, lo que está ocurriendo ahora.
        for (JSONObject t : tareas) if (!Textos.finales.contains(t.optString("status"))) {
            enCurso(x, t);
            for (int i = 0; i < ap.length(); i++) if (ap.optJSONObject(i).optString("task").equals(t.optString("id")) && viva(ap.optJSONObject(i))) permiso(x, ap.optJSONObject(i));
        }
        if (!relojes.isEmpty()) pulso.postDelayed(tic, 1000);
        for (int i = 0; i < x.salida.length(); i++) if (es(x, x.salida.optJSONObject(i), proyecto, tipo)) salida(x, x.salida.optJSONObject(i));
        if (l.getChildCount() == 0) m.vacio(l, tipo.equals("both") ? "Grupo con " + Textos.juntas(grupo(proyecto(x))) : "Chat con " + Textos.agente(tipo), proyecto.isEmpty() ? "Esta computadora no tiene proyectos permitidos. Se eligen en la PC." : (tipo.equals("both") ? "Lo que escribas aquí lo reciben todas. Con @codex, @claude, @antigravity o @rory contestan solo las que llames, en ese orden." : "Lo que escribas aquí solo lo recibe " + Textos.agente(tipo) + ".") + (trabaja(x) ? " Pueden trabajar en la carpeta: antes de cada cambio te pedirán permiso." : " Para que trabajen en tu PC, pulsa «Dejar que trabajen»."));
    }

    private static boolean viva(JSONObject k) { return k.optString("status").equals("pending") && k.optLong("expires") > System.currentTimeMillis() / 1000; }

    /** Burbuja del ancho de su texto. quien: una IA o "" para los mensajes propios. Agrupa las seguidas del mismo autor. */
    private LinearLayout burbuja(String quien, long hora, int borde) {
        if (hora > 0 && !Textos.dia(hora).equals(dia)) {
            dia = Textos.dia(hora); autor = "";
            TextView v = u.suelto(l, u.fuerte(dia, 12, META), 10);
            v.setPadding(u.dp(12), u.dp(4), u.dp(12), u.dp(4)); v.setBackground(new Corte(SUYA, 0, 0, u.dp(6)));
            ((LinearLayout.LayoutParams) v.getLayoutParams()).gravity = Gravity.CENTER_HORIZONTAL;
        }
        boolean mia = quien.isEmpty(), nueva = !autor.equals("/" + quien);
        autor = "/" + quien;
        LinearLayout b = u.columna(), f = u.fila();
        b.setPadding(u.dp(12), u.dp(7), u.dp(12), u.dp(6));
        float r = u.dp(10), e = nueva ? 0 : r;      // la esquina recta señala al autor
        int orilla = borde != 0 ? borde : mia ? 0xFFA8213B : Ui.BORDE;
        b.setBackground(mia ? new Corte(MIA, orilla, u.dp(1), r, e, r, r) : new Corte(SUYA, orilla, u.dp(1), e, r, r, r));
        f.setGravity(mia ? Gravity.END : Gravity.TOP);
        if (!mia) {
            View a = nueva ? u.ia(quien, 32) : new View(m);
            f.addView(a, new LinearLayout.LayoutParams(u.dp(32), u.dp(32)));
        }
        LinearLayout.LayoutParams q = new LinearLayout.LayoutParams(-2, -2);
        q.leftMargin = u.dp(mia ? 56 : 6); q.rightMargin = u.dp(mia ? 0 : 32);
        f.addView(b, q);
        u.pon(l, f, nueva ? 10 : 3);
        if (!mia && nueva) u.pon(b, u.fuerte(Textos.agente(quien), 13, Textos.color(quien)), 0);
        return b;
    }

    /** Hora y marcas, abajo a la derecha. */
    private void meta(LinearLayout b, CharSequence t, int color) {
        TextView v = u.pon(b, u.texto(t, 11, color), 1);
        v.setGravity(Gravity.END);
    }

    private static boolean ia(String quien) { return !quien.isEmpty() && !Textos.agente(quien).equals(quien); }

    /** ✓ la PC lo recibió; ✓✓ lo recibieron todas las IA a las que iba. */
    private static String marcas(List<JSONObject> tareas, JSONObject t, String msg) {
        for (JSONObject o : tareas) if (o == t || !msg.isEmpty() && o.optString("message").equals(msg)) {
            String e = o.optString("status");
            if (o.optString("reply").isEmpty() && !e.equals("running") && !e.equals("completed") && !e.equals("awaiting_approval")) return " ✓";
        }
        return " ✓✓";
    }

    private void envio(Pc x, JSONObject t, String para, String marcas) {
        String de = t.optString("sender");
        boolean ia = ia(de);
        LinearLayout b = burbuja(ia ? de : "", t.optLong("created"), 0);
        if (ia) u.pon(b, u.fuerte("↪ Entregó una tarea a " + Textos.agente(para), 12, META), 1);
        else {
            String e = (de.equals(x.dispositivo) ? "" : "Otro dispositivo") + (para.equals(tipo) ? "" : de.equals(x.dispositivo) ? "Solo para " + Textos.agente(para) : ", solo para " + Textos.agente(para));
            if (!e.isEmpty()) u.pon(b, u.fuerte(e, 12, 0xFFFFA3B1), 0);
        }
        pintarArchivos(b, x, t.optJSONArray("attachments"), true);
        if (!t.optString("text").isEmpty()) marcable(u.bajoArchivos(u.pon(b, u.texto(t.optString("text"), 16 * letra(), Ui.TEXTO), 1), t.optJSONArray("attachments"))).setTextIsSelectable(true);
        android.text.SpannableString h = new android.text.SpannableString(Textos.reloj(t.optLong("created")) + (ia ? "" : marcas));
        if (!ia && marcas.length() > 2) h.setSpan(new android.text.style.ForegroundColorSpan(Ui.TURQUESA), h.length() - 2, h.length(), 0);
        meta(b, h, META);
    }

    private void respuesta(Pc x, JSONObject t) {
        String a = t.optString("agent"), e = t.optString("status"), r = t.optString("reply");
        JSONArray caps = t.optJSONArray("captures");
        boolean tieneCaps = caps != null && caps.length() > 0;
        JSONObject ch = t.optJSONObject("changes");
        if (r.isEmpty() && !tieneCaps && ch == null && e.equals("completed")) return;
        JSONObject ult = null;
        long hora = 0;
        for (int i = 0; i < x.eventos.length(); i++) {
            JSONObject v = x.eventos.optJSONObject(i);
            if (!v.optString("task").equals(t.optString("id"))) continue;
            ult = v;
            if (v.optString("type").equals("response")) hora = v.optLong("time");
        }
        boolean mal = Textos.finales.contains(e) && !e.equals("completed");
        if (r.isEmpty() && !tieneCaps && ch == null) {
            LinearLayout b = burbuja(a, ult == null ? 0 : ult.optLong("time"), 0);
            u.pon(b, u.texto(Textos.tarea(e) + (ult == null || ult.optString("message").isEmpty() ? "" : ". " + ult.optString("message")), 14, Textos.colorTarea(e)), 1);
            return;
        }
        LinearLayout b = burbuja(a, hora > 0 ? hora : t.optLong("created"), 0);
        if (tieneCaps) pintarArchivos(b, x, caps, true);
        if (!r.isEmpty()) marcable(u.pon(b, u.texto(Textos.rico(r), 16 * letra(), Ui.TEXTO), 1)).setTextIsSelectable(true);
        else if (!tieneCaps && ch != null) u.pon(b, u.texto(mal ? (t.optString("progress").isEmpty() ? Textos.tarea(e) : t.optString("progress")) : "Terminó sin mensaje.", 15, mal ? Textos.colorTarea(e) : Ui.TENUE), 1);
        if (ch != null) {
            int n = ch.optInt("files");
            boolean hecho = ch.optBoolean("undone");
            String txt = (hecho ? "Deshecho · " : "Ver cambios · ") + (n == 1 ? "1 archivo" : n + " archivos");
            TextView bc = u.pon(b, pildora(txt, hecho ? Ui.TENUE : Ui.ROSA, () -> m.abrirCambios(x, t.optString("id"))), 6);
            bc.setMinHeight(u.dp(38));
        }
        meta(b, (mal ? Textos.tarea(e) + " · " : "") + Textos.reloj(hora > 0 ? hora : t.optLong("created")), mal ? Textos.colorTarea(e) : META);
    }

    private void enCurso(Pc x, JSONObject t) {
        String a = t.optString("agent"), e = t.optString("status"), p = t.optString("progress");
        if (x.enLinea() && e.equals("awaiting_approval")) return;      // ya lo dice la solicitud que va debajo
        String n = Textos.agente(a) + " ";
        boolean propio = p.startsWith(n) && p.length() > n.length() + 1;      // «Claude recibió el mensaje»: el nombre ya encabeza la burbuja
        LinearLayout b = burbuja(a, 0, 0);
        TextView v = u.pon(b, u.texto((x.enLinea() ? "" : "Último estado conocido: ") + (propio ? p.substring(n.length(), n.length() + 1).toUpperCase(java.util.Locale.ROOT) + p.substring(n.length() + 1) : Textos.tarea(e)) + "…", 15, x.enLinea() ? Textos.colorTarea(e) : Ui.TENUE), 1);
        v.setTypeface(v.getTypeface(), android.graphics.Typeface.ITALIC);
        if (!p.isEmpty() && !propio) u.pon(b, u.texto(p, 12, META), 1);
        if (x.enLinea() && (e.equals("starting") || e.equals("running"))) {
            JSONArray pasos = t.optJSONArray("steps");
            boolean sabe = pasos != null && pasos.length() == 3;
            int act = sabe ? pasos.optInt(0) : 0, tot = sabe ? Math.max(1, pasos.optInt(1)) : 1;
            String desc = sabe ? pasos.optString(2) : "";
            long desde = t.optLong("started");
            if (sabe && !desc.isEmpty()) u.pon(b, u.texto(desc, 13, Ui.TEXTO), 4);
            android.widget.ProgressBar pb = new android.widget.ProgressBar(m, null, android.R.attr.progressBarStyleHorizontal);
            pb.setIndeterminate(!sabe);
            if (sabe) {
                pb.setMax(100);
                pb.setProgress(Math.max(4, Math.min(100, (act - 1) * 100 / tot)));
            }
            pb.setProgressTintList(android.content.res.ColorStateList.valueOf(Ui.ROSA));
            pb.setIndeterminateTintList(android.content.res.ColorStateList.valueOf(Ui.ROSA));
            pb.setProgressBackgroundTintList(android.content.res.ColorStateList.valueOf(Ui.FONDO));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(u.dp(220), u.dp(12));
            lp.topMargin = u.dp(6);
            b.addView(pb, lp);
            int pct = sabe ? (act - 1) * 100 / tot : 0;
            String pref = sabe ? "Paso " + act + " de " + tot + " · " + pct + " %" : "";
            TextView tv = u.pon(b, u.texto("", 12, META), 2);
            Runnable actualiza = () -> {
                long van = desde > 0 ? Math.max(0, System.currentTimeMillis() / 1000 - desde) : 0;
                String seg = desde > 0 ? Textos.duracion(van) : "";
                tv.setText(pref.isEmpty() ? seg : seg.isEmpty() ? pref : pref + " · " + seg);
                tv.setVisibility(tv.getText().length() == 0 ? View.GONE : View.VISIBLE);
            };
            actualiza.run();
            if (desde > 0) relojes.add(actualiza);
        }
        detener(b, x, t.optString("id"));
    }

    private boolean trabaja(Pc x) { JSONObject p = proyecto(x); return p != null && p.optBoolean("work"); }

    private void detener(LinearLayout b, Pc x, String tarea) {
        if (!x.enLinea() || !x.tiene("stop")) return;
        TextView v = u.pon(b, u.fuerte("Detener", 13, Ui.ROSA), 0);
        v.setGravity(Gravity.CENTER_VERTICAL); v.setMinHeight(u.dp(40));
        v.setOnClickListener(z -> {
            v.setEnabled(false); v.setAlpha(.5f);
            try { red.enviar(x, "/v1/stop", new JSONObject().put("id", tarea), (r, e, i) -> { if (e != null) m.aviso(e); }); }
            catch (org.json.JSONException e) { throw new IllegalStateException(e); }
        });
    }

    private void permiso(Pc x, JSONObject k) {
        boolean viva = viva(k);
        String a = k.optString("agent"), e = k.optString("status");
        LinearLayout b = burbuja(a, 0, viva ? Ui.AMBAR : 0);
        u.pon(b, u.fuerte(viva ? "Pide tu autorización" : "Pidió autorización", 12, viva ? Ui.AMBAR : META), 1);
        JSONObject d = k.optJSONObject("detail");
        u.pon(b, u.texto(Textos.recorta(d == null || d.optString("summary").isEmpty() ? k.optString("action") : d.optString("summary"), 240), 15, Ui.TEXTO), 4);
        if (d != null) {
            JSONArray f = d.optJSONArray("files"), c = d.optJSONArray("commands");
            for (int i = 0; f != null && i < f.length(); i++) u.pon(b, u.texto(Textos.cambio(f.optJSONObject(i).optString("change")) + ": " + f.optJSONObject(i).optString("path"), 13, Ui.TENUE), 2);
            for (int i = 0; c != null && i < c.length(); i++) u.pon(b, u.texto("Orden: " + Textos.recorta(c.optString(i), 120), 13, Ui.TENUE), 2);
        }
        if (!viva) u.pon(b, u.fuerte(Textos.resultado(k), 13, Textos.colorResultado(k)), 6);
        if (viva) { u.pon(b, u.boton("Revisar y decidir", true, () -> m.abrirPermiso(x, k.optString("id"))), 8).setBackground(u.pulsable(Ui.VINO, Ui.BORDE_VIVO, 10)); detener(b, x, k.optString("task")); return; }
        TextView v = u.pon(b, u.fuerte("Ver detalle", 13, Ui.ROSA), 0);
        v.setGravity(Gravity.CENTER_VERTICAL); v.setMinHeight(u.dp(40));
        v.setOnClickListener(z -> m.abrirPermiso(x, k.optString("id")));
    }

    /** Mensajes que la PC todavía no ha confirmado. Nunca se presentan como entregados. */
    private void salida(Pc x, JSONObject t) {
        boolean fallo = t.has("error");
        LinearLayout b = burbuja("", 0, fallo ? Ui.AMBAR : 0);
        pintarArchivos(b, x, t.optJSONArray("archivos"), false);
        if (!t.optString("text").isEmpty()) u.bajoArchivos(u.pon(b, u.texto(t.optString("text"), 15, Ui.TEXTO), 4), t.optJSONArray("archivos"));
        u.pon(b, u.texto(!fallo ? t.optString("progreso").isEmpty() ? "Enviando…" : t.optString("progreso") : (t.optBoolean("incierto") ? "Sin confirmar: no se sabe si llegó. " : "No se envió. ") + t.optString("error"), 12, fallo ? Ui.AMBAR : Ui.TENUE), 4);
        if (!fallo) return;
        LinearLayout f = u.fila();
        u.crece(f, u.boton("Descartar", false, () -> { red.quitarSalida(x, t.optString("id")); Adjuntos.borrar(m, t.optJSONArray("archivos")); red.guardar(); m.refrescar(); }), 0);
        TextView otra = u.crece(f, u.boton("Reintentar", true, () -> {
            t.remove("error"); t.remove("incierto");
            red.instruir(x, t, (r, e, inc) -> { if (e != null) m.aviso(e); });
            m.refrescar();
        }), 8);
        u.habilitar(otra, x.enLinea());
        u.pon(b, f, 10);
    }
}
