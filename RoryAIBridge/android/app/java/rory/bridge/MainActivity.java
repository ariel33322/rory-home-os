package rory.bridge;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public class MainActivity extends Activity {
    /** Una pantalla: contenido fijo y, aparte, lo que se vuelve a pintar al llegar datos. */
    final class Pantalla {
        String titulo = "", clave = "";
        View vista;
        Runnable pinta = () -> {}, cierra = () -> {};
        Pinta cabeza;                            // cabecera propia; null = la común
        boolean raiz;
    }

    private static final String[][] PESTANAS = {{"conversaciones", "Chats"}, {"rory", "Rory"}, {"proyectos", "Proyectos"}, {"actividad", "Actividad"}, {"pcs", "Conexión"}};
    private static final int[] ICONOS = {R.drawable.i_chat, 0, R.drawable.i_carpeta, R.drawable.i_pulso, R.drawable.i_enlace};
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final List<Pantalla> pila = new ArrayList<>();
    private final Runnable oyente = this::refrescar;
    private Ui u;
    private Red red;
    private LinearLayout raiz, cabecera, barra;
    private FrameLayout cuerpo;
    private String pestana = "conversaciones";
    private boolean contado;
    private Runnable alConceder;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        red = Red.de();
        u = new Ui(this);
        raiz = u.columna();
        raiz.setBackground(new Fondo(getResources()));
        cabecera = u.fila();
        cabecera.setPadding(u.dp(16), u.dp(8), u.dp(12), u.dp(8));
        cabecera.setMinimumHeight(u.dp(64));
        cabecera.setBackground(new Corte(Ui.TARJETA, Ui.BORDE, u.dp(1), 0, u.dp(10), 0, u.dp(10)));
        cuerpo = new FrameLayout(this);
        barra = u.fila();
        barra.setBackground(new Corte(Ui.TARJETA, Ui.BORDE, u.dp(1), u.dp(10), u.dp(10), 0, 0));
        raiz.addView(cabecera);
        android.widget.ImageView orla = u.imagen(R.drawable.g_orla, 238, 30);
        LinearLayout.LayoutParams o = (LinearLayout.LayoutParams) orla.getLayoutParams();
        o.gravity = Gravity.CENTER_HORIZONTAL; o.topMargin = u.dp(-12);
        orla.setTranslationZ(1);
        raiz.addView(orla);
        raiz.addView(cuerpo, new LinearLayout.LayoutParams(-1, 0, 1));
        raiz.addView(barra);
        raiz.setOnApplyWindowInsetsListener((v, i) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets s = i.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()), t = i.getInsets(WindowInsets.Type.ime());
                raiz.setPadding(s.left, s.top, s.right, Math.max(s.bottom, t.bottom));
                barra.setVisibility(t.bottom > s.bottom || pila.size() > 1 ? View.GONE : View.VISIBLE);
            } else raiz.setPadding(i.getSystemWindowInsetLeft(), i.getSystemWindowInsetTop(), i.getSystemWindowInsetRight(), i.getSystemWindowInsetBottom());
            return i;
        });
        setContentView(raiz);
        irPestana(b == null ? red.pcs.isEmpty() ? "pcs" : "conversaciones" : b.getString("pestana", "conversaciones"));
        if (b == null) abrirDesde(getIntent());
        if (!red.errorCofre.isEmpty()) aviso(red.errorCofre);
    }

    @Override protected void onSaveInstanceState(Bundle b) { super.onSaveInstanceState(b); b.putString("pestana", pestana); }

    @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); abrirDesde(i); }

    private void abrirDesde(Intent i) {
        Pc p = i == null || i.getStringExtra("pc") == null ? null : red.pc(i.getStringExtra("pc"));
        if (p == null || i.getStringExtra("id") == null) return;
        red.elegir(p.id);
        while (pila.size() > 1) quitar();
        if ("permiso".equals(i.getStringExtra("pantalla"))) { irPestana("conversaciones"); abrirPermiso(p, i.getStringExtra("id")); }
        else if ("conversacion".equals(i.getStringExtra("pantalla"))) abrirConversacion(p, i.getStringExtra("id"));
        else if ("rory".equals(i.getStringExtra("pantalla")) && i.getStringExtra("id").matches("[1-9][0-9]{0,14}")) { irPestana("rory"); Rory.abrir(this, u, p, Long.parseLong(i.getStringExtra("id")), "Rory Armidel"); }
    }

    @Override protected void onStart() {
        super.onStart();
        red.visible = true;
        red.oyentes.add(oyente);
        if (!contado) { contado = true; red.activar(true); }
        if (Conexion.activa(this) && red.alguna()) Conexion.activar(this, true);      // por si el sistema lo había detenido
        refrescar();
    }

    @Override protected void onStop() {
        red.visible = false;
        Sonido.pausar();
        red.oyentes.remove(oyente);
        if (contado) { contado = false; red.activar(false); }
        super.onStop();
    }

    @Override public void onBackPressed() {
        if (pila.size() > 1) { quitar(); mostrar(); }
        else if (!pestana.equals("conversaciones") && !red.pcs.isEmpty()) irPestana("conversaciones");
        else super.onBackPressed();
    }

    // ---- navegación ----

    private void quitar() { Pantalla p = pila.remove(pila.size() - 1); p.cierra.run(); }

    int pila() { return pila.size(); }

    boolean arriba(Pantalla p) { return !pila.isEmpty() && pila.get(pila.size() - 1) == p; }

    void abrir(Pantalla p) { pila.add(p); mostrar(); }

    void irPestana(String id) {
        while (!pila.isEmpty()) quitar();
        pestana = id;
        Pantalla p;
        switch (id) {
            case "rory": p = Rory.lista(this, u); break;
            case "actividad": p = lista("Actividad", this::pintarActividad); break;
            case "proyectos": p = lista("Proyectos", this::pintarProyectos); break;
            case "pcs": p = lista("Conexión", this::pintarPcs); break;
            default: p = conversaciones();
        }
        p.raiz = true;
        abrir(p);
    }

    private void mostrar() {
        Pantalla p = pila.get(pila.size() - 1);
        android.view.inputmethod.InputMethodManager m = getSystemService(android.view.inputmethod.InputMethodManager.class);
        m.hideSoftInputFromWindow(raiz.getWindowToken(), 0);
        cuerpo.removeAllViews();
        cuerpo.addView(p.vista);
        barra.setVisibility(p.raiz ? View.VISIBLE : View.GONE);
        refrescar();
    }

    void refrescar() {
        if (pila.isEmpty()) return;
        Pantalla p = pila.get(pila.size() - 1);
        pintarCabecera(p);
        if (p.raiz) pintarBarra();
        p.pinta.run();
    }

    private void pintarCabecera(Pantalla p) {
        cabecera.removeAllViews();
        if (!p.raiz) {
            TextView a = u.texto("‹", 30, Ui.TEXTO);
            a.setGravity(Gravity.CENTER); a.setMinWidth(u.dp(44)); a.setMinHeight(u.dp(48)); a.setContentDescription("Volver");
            a.setBackground(u.pulsable(0, 0, 8)); a.setOnClickListener(v -> onBackPressed());
            cabecera.addView(a);
        }
        if (p.cabeza != null && red.elegida() != null) { p.cabeza.en(cabecera); return; }
        if (p.raiz) cabecera.addView(u.logo(44));
        u.crece(cabecera, u.unaLinea(u.titulo(p.titulo, 22)), p.raiz ? 12 : 0);
        if (!p.raiz) return;
        Pc x = red.elegida();
        if (x != null && red.pcs.size() > 1) {
            LinearLayout b = u.fila();
            b.setMinimumHeight(u.dp(44)); b.setPadding(u.dp(10), 0, u.dp(10), 0);
            b.setBackground(u.pulsable(0, Ui.BORDE, 8));
            b.addView(u.punto(colorEnlace(x)));
            u.pon(b, u.unaLinea(u.texto(x.alias, 13, Ui.TEXTO)), 8).setMaxWidth(u.dp(100));
            b.setContentDescription("Computadora elegida: " + x.alias + ". " + x.textoEnlace());
            b.setOnClickListener(v -> elegirPc());
            cabecera.addView(b);
        }
        android.widget.ImageView menu = u.icono(R.drawable.i_puntos, Ui.ROSA, 48);
        menu.setPadding(u.dp(11), u.dp(11), u.dp(11), u.dp(11));
        menu.setContentDescription("Menú"); menu.setBackground(u.pulsable(0, 0, 8));
        menu.setOnClickListener(v -> menu(v, new Object[][] {
            {R.drawable.i_monitor, "Monitor de PC", (Runnable) () -> { if (red.elegida() == null) irPestana("pcs"); else abrirMonitor(red.elegida()); }},
            {R.drawable.i_casa, "Echo Show", (Runnable) () -> Echo.abrir(this, u)},
            {R.drawable.i_robot, "Administrar IAs", (Runnable) () -> abrir(lista("Administrar IAs", this::pintarIas))},
            {R.drawable.i_campana, "Notificaciones", (Runnable) () -> abrir(lista("Notificaciones", this::ajustesAvisos))},
            {R.drawable.i_engranaje, "Ajustes", (Runnable) () -> abrir(lista("Ajustes", this::pintarAjustes))},
            {R.drawable.i_ayuda, "Ayuda", (Runnable) () -> abrir(lista("Ayuda", this::pintarAyuda))}}));
        cabecera.addView(menu);
    }

    /** Cada opción: icono, texto y acción. */
    void menu(View ancla, Object[][] op) {
        LinearLayout l = u.columna();
        l.setPadding(0, u.dp(6), 0, u.dp(6));
        l.setBackground(new Corte(0xFF1B0B17, 0xFF964958, u.dp(1), u.dp(10)));
        android.widget.PopupWindow w = new android.widget.PopupWindow(l, u.dp(250), ViewGroup.LayoutParams.WRAP_CONTENT, true);
        w.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(0));      // para que se cierre al tocar fuera
        for (Object[] o : op) {
            LinearLayout f = u.fila();
            f.setMinimumHeight(u.dp(50)); f.setPadding(u.dp(18), 0, u.dp(18), 0); f.setBackground(u.pulsable(0, 0, 0));
            f.addView(u.icono((Integer) o[0], 0xFFF3CDC8, 24));
            u.crece(f, u.texto((String) o[1], 16, Ui.TEXTO), 18);
            f.setOnClickListener(v -> { w.dismiss(); ((Runnable) o[2]).run(); });
            u.pon(l, f, 0);
        }
        int[] donde = new int[2];
        ancla.getLocationInWindow(donde);
        boolean abajo = donde[1] > raiz.getHeight() / 2;      // junto al borde inferior se abre hacia arriba
        l.measure(View.MeasureSpec.makeMeasureSpec(u.dp(250), View.MeasureSpec.EXACTLY), 0);
        w.showAsDropDown(ancla, donde[0] < raiz.getWidth() / 2 ? 0 : u.dp(48 - 250), abajo ? -ancla.getHeight() - l.getMeasuredHeight() - u.dp(6) : 0);
    }

    static int colorEnlace(Pc p) {
        switch (p.enlace) { case EN_LINEA: return Ui.VERDE; case CONECTANDO: return Ui.MORADO; case DESCONECTADA: return Ui.TENUE; case IDENTIDAD: case REVOCADA: case ERROR: return Ui.ROJO; default: return Ui.AMBAR; }
    }

    void elegirPc() {
        if (red.pcs.size() < 2) { irPestana("pcs"); return; }
        String[] n = new String[red.pcs.size()];
        int s = 0;
        for (int i = 0; i < n.length; i++) { Pc p = red.pcs.get(i); n[i] = p.alias + " · " + (p.enLinea() ? "en línea" : p.pausada ? "desconectada" : "sin conexión"); if (p == red.elegida()) s = i; }
        new AlertDialog.Builder(this).setTitle("Elegir computadora").setSingleChoiceItems(n, s, (d, i) -> { red.elegir(red.pcs.get(i).id); d.dismiss(); if (pila.size() > 1) irPestana("conversaciones"); }).setNeutralButton("Agregar otra", (d, i) -> vincular()).setNegativeButton("Cerrar", null).show();
    }

    private void pintarBarra() {
        barra.removeAllViews();
        int n = 0;
        for (Pc p : red.pcs) n += pendientes(p).size();
        Pc pc = red.elegida();
        for (int i = 0; i < PESTANAS.length; i++) {
            String[] x = PESTANAS[i];
            boolean s = x[0].equals(pestana), badge = i == 0 && n > 0;
            int color = s ? Ui.ROSA : 0xFFD9C6CC;
            LinearLayout c = u.columna();
            c.setGravity(Gravity.CENTER); c.setMinimumHeight(u.dp(66)); c.setSelected(s);
            c.setBackground(s ? new Corte(Ui.ELEGIDA, Ui.BORDE_VIVO, u.dp(1), i == 0 ? u.dp(10) : u.dp(6), i == PESTANAS.length - 1 ? u.dp(10) : u.dp(6), 0, 0) : u.pulsable(0, 0, 0));
            LinearLayout f = u.fila();
            f.setGravity(Gravity.CENTER);
            f.addView(ICONOS[i] == 0 ? Rory.retrato(u, 26) : u.icono(ICONOS[i], color, 24));      // Rory lleva su retrato
            if (badge) u.pon(f, u.fuerte("" + n, 13, Ui.AMBAR), 5);
            if (i == PESTANAS.length - 1 && pc != null) { View q = u.punto(pc.enLinea() ? Ui.TURQUESA : colorEnlace(pc)); u.pon(f, q, 5); q.getLayoutParams().width = q.getLayoutParams().height = u.dp(7); }
            u.pon(c, f, 0);
            TextView t = u.pon(c, u.unaLinea(u.texto(x[1], 13, color)), 3);
            t.setGravity(Gravity.CENTER);
            c.setContentDescription(x[1] + (badge ? ", " + n + " autorizaciones pendientes" : ""));
            c.setOnClickListener(v -> irPestana(x[0]));
            u.crece(barra, c, 0);
        }
    }

    interface Pinta { void en(LinearLayout l); }

    Pantalla lista(String titulo, Pinta f) {
        Pantalla p = new Pantalla();
        p.titulo = titulo;
        LinearLayout l = u.columna();
        l.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(28));
        p.vista = u.desliza(l);
        p.pinta = () -> { l.removeAllViews(); f.en(l); };
        return p;
    }

    void aviso(String t) { Toast.makeText(this, t, Toast.LENGTH_LONG).show(); }

    void vacio(LinearLayout l, String titulo, String texto) {
        u.pon(l, u.titulo(titulo, 19), 36);
        u.pon(l, u.texto(texto, 15, Ui.TENUE), 8);
    }

    /** Devuelve la PC elegida; si no hay, explica cómo vincular. Si no está en línea, lo dice arriba. */
    Pc conPc(LinearLayout l) {
        Pc p = red.elegida();
        if (p == null) {
            u.suelto(l, u.logo(132), 32).getLayoutParams().height = u.dp(132);
            l.getChildAt(l.getChildCount() - 1).getLayoutParams().width = u.dp(132);
            vacio(l, "Vincula tu primera computadora", "Inicia el puente en tu PC, muestra el QR y escanéalo desde aquí. El teléfono y la PC deben estar en la misma red.");
            u.pon(l, u.boton("Vincular con QR", true, this::vincular), 20);
            return null;
        }
        if (!p.enLinea()) franja(l, p);
        return p;
    }

    private void franja(LinearLayout l, Pc p) {
        TextView t = u.texto(p.textoEnlace() + (p.visto > 0 ? "\nLo que ves es de " + Textos.hora(p.visto / 1000) : ""), 14, colorEnlace(p));
        t.setPadding(u.dp(14), u.dp(10), u.dp(14), u.dp(10));
        t.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
        u.pon(l, t, 6);
    }

    // ---- conversación ----

    /** Un chat por proyecto de la computadora elegida; el más reciente, arriba. */
    private Pantalla conversaciones() {
        Pantalla p = lista("Armidel", this::pintarChats);
        FrameLayout f = new FrameLayout(this);
        FrameLayout.LayoutParams hueco = new FrameLayout.LayoutParams(-1, -1);
        hueco.bottomMargin = u.dp(24);      // la versión, siempre abajo y sin tapar los chats
        f.addView(p.vista, hueco);
        TextView version = u.texto("Armidel " + version(), 11, Ui.TENUE);
        FrameLayout.LayoutParams abajo = new FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        abajo.bottomMargin = u.dp(5);
        f.addView(version, abajo);
        android.widget.ImageView mas = u.icono(R.drawable.i_mas, 0xFFFFFFFF, 76);
        mas.setPadding(u.dp(23), u.dp(23), u.dp(23), u.dp(23));
        mas.setBackgroundResource(R.drawable.g_rosa); mas.setContentDescription("Nuevo"); mas.setOnClickListener(v -> nuevo());
        FrameLayout.LayoutParams q = new FrameLayout.LayoutParams(u.dp(76), u.dp(76), Gravity.BOTTOM | Gravity.END);
        q.setMargins(0, 0, u.dp(16), u.dp(16));
        f.addView(mas, q);
        p.vista = f;
        Runnable antes = p.pinta;
        p.pinta = () -> { mas.setVisibility(red.pcs.isEmpty() ? View.GONE : View.VISIBLE); antes.run(); };
        return p;
    }

    /** El grupo y un chat individual por cada IA que conoce la PC. */
    private static List<String> tipos(JSONObject p) {
        List<String> r = new ArrayList<>();
        r.add("both");
        JSONObject d = p.optJSONObject("direct");
        if (d == null) { r.add("codex"); r.add("claude"); } else for (java.util.Iterator<String> e = d.keys(); e.hasNext(); ) r.add(e.next());
        return r;
    }

    private void pintarChats(LinearLayout l) {
        Pc x = conPc(l);
        if (x == null) return;
        pintarPermisos(l);
        JSONArray pr = x.lista("projects"), ta = x.lista("tasks");
        List<Object[]> filas = new ArrayList<>();
        for (int i = 0; i < pr.length(); i++) for (String tipo : tipos(pr.optJSONObject(i))) {
            String id = pr.optJSONObject(i).optString("id"), curso = "", pasoTxt = "";
            long hora = 0;
            java.util.Set<String> envios = new java.util.HashSet<>(), ias = new java.util.TreeSet<>(java.util.Comparator.reverseOrder());
            int n = 0;
            for (int k = 0; k < ta.length(); k++) {
                JSONObject t = ta.optJSONObject(k);
                if (!Chat.es(x, t, id, tipo)) continue;
                String a = t.optString("agent");
                ias.add(a);
                hora = Math.max(hora, t.optLong("created"));
                if (envios.add(t.isNull("message") ? t.optString("id") : t.optString("message", t.optString("id")))) n++;
                JSONArray caps = t.optJSONArray("captures");
                if (!t.optString("reply").isEmpty() || (caps != null && caps.length() > 0)) n++;
                String e = t.optString("status");
                if (!Textos.finales.contains(e) && !curso.equals("awaiting_approval")) {
                    curso = e;
                    JSONArray ps = t.optJSONArray("steps");
                    pasoTxt = e.equals("running") && ps != null && ps.length() == 3 ? Textos.agente(a) + ": paso " + ps.optInt(0) + " de " + ps.optInt(1) + "…" : "";
                }
            }
            if (n == 0 && (!tipo.equals("both") || id.equals("General"))) continue;      // los individuales aparecen cuando se usan
            String quien = tipo.equals("both") ? "" : x.proyecto(id);
            if (tipo.equals("both")) for (String a : ias) quien = quien.isEmpty() ? Textos.agente(a) : quien + ", " + Textos.agente(a);
            filas.add(new Object[] {hora, id, n == 0 ? "Sin mensajes todavía" : quien + " · " + n + (n == 1 ? " mensaje" : " mensajes"), curso, tipo, pasoTxt});
        }
        filas.sort((a, b) -> Long.compare((Long) b[0], (Long) a[0]));
        for (Object[] o : filas) {
            String id = (String) o[1], curso = (String) o[3], tipo = (String) o[4], pasoTxt = (String) o[5];
            boolean espera = curso.equals("awaiting_approval"), viva = Chat.nuevo(x, id, tipo) || !curso.isEmpty();
            LinearLayout k = u.fila();
            k.setPadding(u.dp(18), u.dp(13), u.dp(14), u.dp(13)); k.setMinimumHeight(u.dp(74));
            k.setBackground(u.pulsable(viva ? Ui.ELEGIDA : Ui.TARJETA, viva ? Ui.BORDE_VIVO : Ui.BORDE, 10));
            if (tipo.equals("both")) k.addView(u.icono(Textos.icono(x.proyecto(id)), viva ? 0xFFFF8FA3 : 0xFFF3CDC8, 34));
            else k.addView(u.ia(tipo, 34));
            LinearLayout d = u.columna();
            u.pon(d, u.unaLinea(u.titulo(tipo.equals("both") ? x.proyecto(id) : Textos.agente(tipo), 18)), 0);
            String sub = curso.isEmpty() || !x.enLinea() ? (String) o[2] : espera ? "Espera tu autorización" : !pasoTxt.isEmpty() ? pasoTxt : Textos.tarea(curso) + "…";
            u.pon(d, u.unaLinea(u.texto(sub, 14, curso.isEmpty() || !x.enLinea() ? Ui.TENUE : Textos.colorTarea(curso))), 1);
            u.crece(k, d, 18);
            LinearLayout h = u.columna();
            u.pon(h, u.texto(Textos.corta((Long) o[0]), 14, Chat.nuevo(x, id, tipo) ? Ui.ROSA : Ui.TENUE), 0);
            if (Chat.nuevo(x, id, tipo)) u.pon(h, u.fuerte("Nuevo", 12, Ui.ROSA), 3);
            u.pon(k, h, 8);
            k.setOnClickListener(v -> abrirChat(x, id, tipo));
            k.setOnLongClickListener(v -> {
                JSONObject p = null;
                for (int i = 0; i < pr.length(); i++) if (pr.optJSONObject(i).optString("id").equals(id)) p = pr.optJSONObject(i);
                JSONObject este = p;
                menu(v, new Object[][] {{R.drawable.i_borrar, "Vaciar chat", (Runnable) () -> borrar(x, este, tipo, false)},
                        {R.drawable.i_borrar, tipo.equals("both") ? "Eliminar grupo" : "Eliminar chat", (Runnable) () -> borrar(x, este, tipo, true)}});
                return true;
            });
            u.pon(l, k, 10);
        }
        if (filas.isEmpty()) vacio(l, "Sin proyectos", "Cada proyecto permitido en " + x.alias + " aparece aquí como un chat. Toca + para ver cómo añadirlo.");
        else u.pon(l, u.texto("", 1, 0), 70);      // que el botón + no tape el último
    }

    /** Vacía un chat o lo elimina. La carpeta del proyecto nunca se toca. */
    void borrar(Pc x, JSONObject p, String tipo, boolean eliminar) {
        if (p == null) return;
        if (!x.enLinea()) { aviso("Conéctate a la PC para borrar"); return; }
        if (!x.tiene("delete")) { aviso("Reinicia Armidel en la PC para poder borrar"); return; }
        String id = p.optString("id"), n = tipo.equals("both") ? x.proyecto(id) : Textos.agente(tipo) + " en " + x.proyecto(id);
        boolean grupo = eliminar && tipo.equals("both");
        new AlertDialog.Builder(this).setTitle((eliminar ? "¿Eliminar " : "¿Vaciar ") + n + "?")
                .setMessage((grupo ? "Se borran el grupo, sus chats individuales, su contexto y los archivos que enviaste." : "Se borran sus mensajes, su contexto y los archivos que enviaste.")
                        + " También desaparece de la PC y no se puede deshacer.\n\nLa carpeta del proyecto y sus archivos no se tocan.")
                .setNegativeButton("Cancelar", null).setPositiveButton(eliminar ? "Eliminar" : "Vaciar", (d, w) -> {
            try {
                JSONObject c = new JSONObject().put("conversation", tipo.equals("both") ? p.optString("conversation") : p.optJSONObject("direct").optString(tipo));
                if (grupo) c.put("group", true);
                red.enviar(x, "/v1/delete", c, (r, e, i) -> {
                    if (e != null) { aviso(e); return; }
                    aviso(eliminar ? "Eliminado" : "Chat vacío");
                    if (eliminar && pila.size() > 1) irPestana("conversaciones");
                });
            } catch (JSONException e) { throw new IllegalStateException(e); }
        }).show();
    }

    void abrirChat(Pc x, String proyecto, String tipo) {
        red.elegir(x.id);
        Chat.elegirProyecto(x, proyecto);
        Pantalla p = new Pantalla();
        p.titulo = "Chat";
        Chat c = new Chat(this, u, x, proyecto, tipo);
        p.vista = c.vista; p.cabeza = c::cabecera; p.pinta = c::pinta; p.cierra = c::cerrar;
        abrir(p);
    }

    private void nuevo() {
        Pc x = red.elegida();
        if (x == null) { vincular(); return; }
        JSONArray ag = x.lista("agents");
        int k = ag.length();
        String[] n = new String[k + 2];
        for (int i = 0; i < k; i++) n[i] = "Chat individual con " + Textos.agente(ag.optJSONObject(i).optString("id"));
        n[k] = "Nuevo proyecto…"; n[k + 1] = "Agregar otra computadora…";
        new AlertDialog.Builder(this).setTitle("Nuevo").setItems(n, (d, i) -> {
            if (i < k && ag.optJSONObject(i).optString("id").equals("rory") && x.tiene("rory")) { irPestana("rory"); Rory.abrir(this, u, x, 0, ""); }
            else if (i < k) individual(x, ag.optJSONObject(i).optString("id"));
            else if (i == k && x.enLinea() && x.tiene("projects")) empezar(x);
            else if (i == k) abrir(lista("Añadir un proyecto", this::pintarAnadir));
            else vincular();
        }).show();
    }

    private void individual(Pc x, String ia) {
        JSONArray pr = x.lista("projects");
        List<String> ids = new ArrayList<>(), n = new ArrayList<>();
        ids.add("General"); n.add("Sin proyecto");
        for (int i = 0; i < pr.length(); i++) {
            String id = pr.optJSONObject(i).optString("id");
            if (!id.equals("General")) { ids.add(id); n.add(x.proyecto(id)); }
        }
        if (ids.size() == 1) { suelto(x, ia); return; }
        new AlertDialog.Builder(this).setTitle("¿Sobre qué proyecto?").setItems(n.toArray(new String[0]), (d, i) -> { if (i == 0) suelto(x, ia); else abrirChat(x, ids.get(i), ia); }).show();
    }

    /** Chat individual sin proyecto. La primera vez, la PC crea la carpeta General. */
    private void suelto(Pc x, String ia) {
        JSONArray pr = x.lista("projects");
        for (int i = 0; i < pr.length(); i++) if (pr.optJSONObject(i).optString("id").equals("General")) { abrirChat(x, "General", ia); return; }
        if (!x.enLinea() || !x.tiene("projects")) { aviso(x.enLinea() ? "Reinicia Armidel en la PC" : "Conéctate a la PC para empezar un chat"); return; }
        pideCarpeta(x, "General", ia);
    }

    void parrafo(LinearLayout l, String titulo, String texto) {
        LinearLayout k = u.pon(l, u.tarjeta(null), 10);
        u.pon(k, u.titulo(titulo, 16), 0);
        u.pon(k, u.texto(texto, 15, Ui.TENUE), 4).setTextIsSelectable(true);
    }

    private void pintarAnadir(LinearLayout l) {
        parrafo(l, "Se añade desde la computadora", "Por seguridad, el teléfono no puede darse acceso a carpetas nuevas. Cada proyecto que permitas en la PC aparecerá como un chat.");
        parrafo(l, "Cómo hacerlo", "En la ventana de Armidel de la PC abre Proyectos. Ahí puedes importar los que ya tienes o crear uno nuevo, y marcar «Visible en» este teléfono.\n\nPara que las IA trabajen en la carpeta, activa «Trabajar en esta carpeta» en ese proyecto.");
    }

    private void pintarIas(LinearLayout l) {
        if (red.pcs.isEmpty()) { conPc(l); return; }
        for (Pc x : red.pcs) {
            LinearLayout k = u.pon(l, u.tarjeta(null), 10);
            u.pon(k, u.fuerte(x.alias, 18, Ui.TEXTO), 0);
            u.pon(k, u.texto(x.textoEnlace(), 13, x.enLinea() ? Ui.VERDE : colorEnlace(x)), 2);
            pintarAgentes(k, x);
        }
        parrafo(l, "Activar o apagar una IA", "Se hace en la ventana de Armidel de la PC, en Inteligencias. Allí confirmas que solo se use tu cuota incluida; el teléfono no puede cambiarlo.");
    }

    private void pintarAjustes(LinearLayout l) {
        LinearLayout k = u.pon(l, u.tarjeta(null), 10);
        u.pon(k, u.fuerte("Tamaño del texto en los chats", 16, Ui.TEXTO), 0);
        LinearLayout f = u.fila();
        float ahora = red.ajustes.getFloat("letra", 1);
        Object[][] op = {{"Pequeño", .875f}, {"Normal", 1f}, {"Grande", 1.2f}};
        for (Object[] o : op) {
            boolean s = ahora == (Float) o[1];
            TextView v = u.boton((String) o[0], s, () -> { red.ajustes.edit().putFloat("letra", (Float) o[1]).apply(); refrescar(); });
            v.setPadding(0, 0, 0, 0); v.setSelected(s);
            u.crece(f, v, f.getChildCount() == 0 ? 0 : 8);
        }
        u.pon(k, f, 10);
        u.pon(k, u.texto("Así se leerán los mensajes.", 16 * ahora, Ui.TEXTO), 12);
        String v = version();
        LinearLayout a = u.pon(l, u.tarjeta(null), 10);
        u.pon(a, u.fuerte("Armidel " + v, 16, Ui.TEXTO), 0);
        u.pon(a, u.boton("Ajustes de Android para esta app", false, () -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())))), 10);
    }

    private String version() {
        try { return getPackageManager().getPackageInfo(getPackageName(), 0).versionName; } catch (PackageManager.NameNotFoundException e) { return ""; }      // es esta misma app
    }

    private void pintarAyuda(LinearLayout l) {
        parrafo(l, "Mensajes", "En el grupo de un proyecto escribes a todas sus IA; con ⋮ añades o quitas. Con @codex, @claude, @antigravity o @rory contestan solo las que llames, en ese orden. Rory conversa y, si la llamas, hace encargos en el escritorio; no trabaja en los archivos. El nombre sin @ no filtra, y @todos es el grupo entero. Si les pides opinión o que decidan, lo debaten sin tocar nada hasta estar de acuerdo; si no lo logran, se detienen y decides tú. Para hablar aparte con una, toca + y abre un chat individual. Los mensajes no piden permiso.\n✓ lo recibió la computadora.\n✓✓ lo recibieron todas las IA a las que iba.");
        parrafo(l, "Rory Armidel", "En la pestaña Rory están todas sus conversaciones, las mismas que en su chat de la PC: puedes seguir cualquiera desde los dos sitios. Rory ve fotos, lee PDF y documentos de hasta 20 MB y entiende videos de hasta 100 MB y 10 minutos: mira seis momentos y escucha lo que se dice en los primeros tres minutos. En ⋮ → Opciones de Rory eliges si piensa en tu PC o en la nube, si busca en internet y si te lee sus respuestas en voz alta aquí. Lo que borres aquí se borra también en la PC.");
        parrafo(l, "Echo Show", "En Conexión, o en ⋮, abre Echo Show y vincúlalo con la dirección y la clave que aparecen en el Echo, en Ajustes → Rory Studio. Desde ahí cambias su fondo, sus alarmas y temporizadores, el volumen, el brillo y el botón «Hablar». El teléfono le habla directo por el Wi-Fi de casa, aunque la PC esté apagada; fuera de casa no funciona.");
        parrafo(l, "Autorizaciones", "Solo para cambios en la computadora. Abre «Revisar y decidir» para ver el detalle completo. Cada decisión vale para esa acción y caduca en 5 minutos.");
        parrafo(l, "Leer un archivo del proyecto", "Escribe /leer nota.txt para enviárselo a la IA.");
        parrafo(l, "Fotos, videos y documentos", "Toca el clip del chat: hasta 5 archivos de 100 MB por mensaje. De un video, las IA ven 6 fotogramas, sin sonido. De un documento leen los primeros 20 000 caracteres. Admite PDF, Word (.docx), .odt, texto, CSV y código. Los archivos se guardan en tu computadora, fuera de tus proyectos, y al preguntar se envían a la IA que responde.");
        parrafo(l, "Desconectar", "El teléfono deja de recibir mensajes y avisos de esa computadora. Las IA siguen con su trabajo y al conectar recuperas todo.");
        parrafo(l, "Sin respuesta", "Comprueba que la computadora esté encendida, en la misma red Wi-Fi y con el puente iniciado. Encenderlo se hace en la computadora.");
    }

    /** Abre el grupo del proyecto al que pertenece la conversación. */
    private void abrirConversacion(Pc x, String id) {
        red.elegir(x.id);
        JSONArray a = x.lista("tasks");
        irPestana("conversaciones");
        for (int i = 0; i < a.length(); i++) { JSONObject t = a.optJSONObject(i); if (t.optString("conversation", t.optString("id")).equals(id)) { abrirChat(x, t.optString("project"), Chat.chatDe(x, t)); return; } }
    }

    static boolean disponible(Pc x, String agente) {
        JSONArray a = x.lista("agents");
        for (int i = 0; i < a.length(); i++) if (a.optJSONObject(i).optString("id").equals(agente)) { String s = a.optJSONObject(i).optString("status"); return s.equals("ready") || s.equals("busy") || s.equals("waiting"); }
        return false;
    }

    static String razon(JSONObject a) { String r = a.optString("reason"); return r.isEmpty() ? Textos.estadoAgente(a.optString("status")) : r; }

    // ---- actividad ----

    private void pintarActividad(LinearLayout l) {
        Pc x = conPc(l);
        if (x == null) return;
        LinearLayout g = u.pon(l, u.tarjeta(null), 8);
        u.pon(g, u.fuerte("Estado de las IA", 15, Ui.TEXTO), 0);
        pintarAgentes(g, x);
        if (x.eventos.length() == 0) { vacio(l, "Sin actividad", "Aquí verás el progreso de las tareas de " + x.alias + "."); return; }
        for (int i = x.eventos.length() - 1; i >= 0; i--) {
            JSONObject e = x.eventos.optJSONObject(i), t = tarea(x, e.optString("task"));
            LinearLayout f = u.fila();
            f.setGravity(Gravity.TOP);
            TextView h = u.texto(Textos.hora(e.optLong("time")), 12, Ui.TENUE);
            h.setMinWidth(u.dp(52)); h.setPadding(0, u.dp(2), 0, 0);
            f.addView(h);
            LinearLayout d = u.columna();
            String m = e.optString("message");
            u.pon(d, u.texto(m.isEmpty() ? Textos.tarea(e.optString("type")) : m, 15, Ui.TEXTO), 0);
            if (t != null) u.pon(d, u.unaLinea(u.texto(Textos.agente(t.optString("agent")) + " · " + x.proyecto(t.optString("project")) + " · " + Textos.recorta(Textos.contenido(t), 60), 13, Textos.color(t.optString("agent")))), 2);
            u.crece(f, d, 8);
            f.setPadding(0, u.dp(8), 0, u.dp(8));
            if (t != null) { f.setBackground(u.pulsable(0, 0, 8)); f.setOnClickListener(v -> abrirConversacion(x, t.optString("conversation", t.optString("id")))); }
            u.pon(l, f, i == x.eventos.length() - 1 ? 14 : 0);
        }
    }

    private void pintarAgentes(LinearLayout g, Pc x) {
        JSONArray a = x.lista("agents");
        if (a.length() == 0) u.pon(g, u.texto("Sin datos todavía", 14, Ui.TENUE), 6);
        for (int i = 0; i < a.length(); i++) {
            JSONObject y = a.optJSONObject(i);
            String aid = y.optString("id");
            LinearLayout f = u.fila();
            f.addView(u.ia(aid, 26));
            u.pon(f, u.punto(x.enLinea() ? Textos.colorAgente(y.optString("status")) : Ui.TENUE), 10);
            f.getChildAt(1).getLayoutParams().width = f.getChildAt(1).getLayoutParams().height = u.dp(8);
            u.crece(f, u.texto(Textos.agente(aid), 15, Ui.TEXTO), 10);
            u.pon(f, u.texto(x.enLinea() ? Textos.estadoAgente(y.optString("status")) : "Desconocido", 14, Ui.TENUE), 8);
            u.pon(g, f, 10);
            JSONObject q = y.optJSONObject("quota");
            String qt = Textos.cuota(q);
            if (!qt.isEmpty()) {
                LinearLayout fq = u.fila();
                if (q.has("percent") && !q.isNull("percent")) {
                    int pct = Math.max(0, Math.min(100, q.optInt("percent")));
                    android.widget.ProgressBar pb = new android.widget.ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
                    pb.setMax(100); pb.setProgress(100 - pct);
                    pb.setProgressTintList(android.content.res.ColorStateList.valueOf(pct > 25 ? Ui.VERDE : pct > 10 ? Ui.AMBAR : Ui.ROJO));
                    pb.setProgressBackgroundTintList(android.content.res.ColorStateList.valueOf(Ui.FONDO));
                    fq.addView(pb, new LinearLayout.LayoutParams(u.dp(64), u.dp(10)));
                }
                u.crece(fq, u.texto(qt, 12, Ui.TENUE), fq.getChildCount() > 0 ? 8 : 0);
                u.pon(g, fq, 3);
            }
            if ("rory".equals(aid)) u.pon(g, u.texto("Tu asistente del escritorio. Abre programas y controla la música sin gastar tokens.", 12, Ui.TENUE), 2);
            if (!y.optString("reason").isEmpty()) u.pon(g, u.texto(y.optString("reason"), 13, Ui.AMBAR), 2);
        }
    }

    private static JSONObject tarea(Pc x, String id) {
        JSONArray a = x.lista("tasks");
        for (int i = 0; i < a.length(); i++) if (a.optJSONObject(i).optString("id").equals(id)) return a.optJSONObject(i);
        return null;
    }

    // ---- autorizaciones ----

    static List<JSONObject> pendientes(Pc x) {
        List<JSONObject> r = new ArrayList<>();
        JSONArray a = x.lista("approvals");
        long ahora = System.currentTimeMillis() / 1000;
        for (int i = 0; i < a.length(); i++) { JSONObject y = a.optJSONObject(i); if (y.optString("status").equals("pending") && y.optLong("expires") > ahora) r.add(y); }
        return r;
    }

    private void pintarPermisos(LinearLayout l) {
        for (Pc x : red.pcs) for (JSONObject a : pendientes(x)) {
            LinearLayout k = u.pon(l, u.tarjeta(() -> abrirPermiso(x, a.optString("id"))), 10);
            LinearLayout h = u.fila();
            h.addView(u.ia(a.optString("agent"), 22));
            u.pon(h, u.etiqueta(Textos.agente(a.optString("agent")), Textos.color(a.optString("agent"))), 8);
            u.crece(h, u.unaLinea(u.texto(x.alias + " · " + x.proyecto(a.optString("project")), 13, Ui.TENUE)), 8);
            u.pon(k, h, 0);
            u.pon(k, u.fuerte(Textos.recorta(a.optJSONObject("detail") != null ? a.optJSONObject("detail").optString("summary", a.optString("action")) : a.optString("action"), 220), 15, Ui.TEXTO), 8);
            u.pon(k, u.texto((x.enLinea() ? "" : "Sin conexión con esta PC. ") + "Toca para revisar y decidir", 13, Ui.AMBAR), 6);
        }
    }

    void abrirPermiso(Pc x, String id) {
        Pantalla p = new Pantalla();
        p.titulo = "Revisar autorización";
        LinearLayout todo = u.columna(), l = u.columna(), pie = u.columna();
        l.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(20));
        pie.setPadding(u.dp(16), u.dp(10), u.dp(16), u.dp(14));
        todo.addView(u.desliza(l), new LinearLayout.LayoutParams(-1, 0, 1));
        todo.addView(pie);
        p.vista = todo;
        TextView queda = u.fuerte("", 14, Ui.AMBAR);
        JSONObject[] a = {null};
        String[] hecho = {""};
        boolean[] enviando = {false};
        LinearLayout botones = u.fila();
        TextView no = u.boton("Rechazar", false, () -> {}), si = u.boton("Autorizar", true, () -> {});
        u.crece(botones, no, 0); u.crece(botones, si, 10);
        TextView res = u.texto("", 15, Ui.TEXTO);
        u.pon(pie, res, 0);
        Runnable estado = () -> {
            boolean viva = a[0] != null && a[0].optString("status").equals("pending"), aTiempo = viva && a[0].optLong("expires") > System.currentTimeMillis() / 1000;
            boolean puede = aTiempo && hecho[0].isEmpty() && !enviando[0] && x.enLinea(), entera = a[0] == null || a[0].optJSONObject("detail") == null || !a[0].optJSONObject("detail").optBoolean("truncated");
            u.habilitar(no, puede); u.habilitar(si, puede && entera);
            botones.setVisibility(aTiempo && hecho[0].isEmpty() ? View.VISIBLE : View.GONE);
            JSONObject ta = a[0] == null ? null : tarea(x, a[0].optString("task"));
            boolean fin = ta != null && Textos.finales.contains(ta.optString("status"));
            String m = !viva && a[0] != null && !enviando[0] ? Textos.resultado(a[0]) : fin && !enviando[0] ? "La tarea ya concluyó: " + Textos.tarea(ta.optString("status")).toLowerCase(java.util.Locale.ROOT) + "." : enviando[0] ? "Enviando tu decisión…" : !hecho[0].isEmpty() ? hecho[0] : a[0] == null ? "" : !viva ? Textos.permiso(a[0].optString("status")) : !aTiempo ? "Caducó. No se ha autorizado nada." : !x.enLinea() ? "Sin conexión con esta PC: no se puede decidir ahora." : !entera ? "El cambio no cabe entero en pantalla, así que solo puedes rechazarlo." : "";
            res.setText(m);
            res.setVisibility(m.isEmpty() ? View.GONE : View.VISIBLE);
            long s = a[0] == null ? 0 : a[0].optLong("expires") - System.currentTimeMillis() / 1000;
            if (s <= 10 || s % 5 == 0 || queda.length() == 0) queda.setText(viva && s > 0 && hecho[0].isEmpty() ? "Caduca en " + (s >= 60 ? s / 60 + " min " + s % 60 + " s" : s + " s") : "");
        };
        for (boolean ok : new boolean[] {false, true}) (ok ? si : no).setOnClickListener(v -> {
            enviando[0] = true;
            estado.run();
            try {
                red.enviar(x, "/v1/decisions", new JSONObject().put("id", id).put("decision", ok ? "approve" : "reject"), (r, error, inc) -> {
                    enviando[0] = false;
                    if (error == null) hecho[0] = r.optString("status").equals("rejected") ? "Rechazada. La acción no se ejecutará." : "Tu autorización llegó a " + x.alias + ". Falta que la IA confirme el resultado.";
                    else if (inc) hecho[0] = "No se sabe si tu decisión llegó (" + error + "). Comprueba el estado de la tarea antes de repetir nada.";
                    else aviso(error);
                    estado.run();
                });
            } catch (JSONException e) { throw new IllegalStateException(e); }
        });
        p.pinta = () -> {
            JSONArray L = x.lista("approvals");
            for (int i = 0; i < L.length(); i++) if (L.optJSONObject(i).optString("id").equals(id)) a[0] = L.optJSONObject(i);
            boolean falta = true;
            for (int i = 0; i < L.length(); i++) falta &= !L.optJSONObject(i).optString("id").equals(id);
            l.removeAllViews();
            if (a[0] == null) { vacio(l, "Solicitud no disponible", "Ya se decidió, caducó o la computadora la retiró."); estado.run(); return; }
            if (falta && hecho[0].isEmpty() && !enviando[0]) hecho[0] = "La computadora ya no la muestra como pendiente. Mira el estado de la tarea.";
            if (!x.enLinea()) franja(l, x);
            for (String[] f : new String[][] {{"Computadora", x.alias}, {"Proyecto", x.proyecto(a[0].optString("project")) + ruta(x, a[0])}, {"IA que lo pide", Textos.agente(a[0].optString("agent"))}}) {
                u.pon(l, u.fuerte(f[0], 13, Ui.TENUE), 12);
                u.pon(l, u.fuerte(f[1], 18, Ui.TEXTO), 2);
            }
            pintarDetalle(l, a[0]);
            if (queda.getParent() != null) ((ViewGroup) queda.getParent()).removeView(queda);
            u.pon(l, queda, 12);
            u.pon(l, botones, 12);
            JSONObject ta = tarea(x, a[0].optString("task"));
            if (ta != null) {
                u.pon(l, u.fuerte("Tarea", 13, Ui.TENUE), 16);
                u.pon(l, u.texto(ta.optString("text"), 15, Ui.TEXTO), 4);
                u.pon(l, u.fuerte(Textos.tarea(ta.optString("status")), 13, Textos.colorTarea(ta.optString("status"))), 6);
                u.pon(l, u.boton("Ver conversación", false, () -> abrirConversacion(x, ta.optString("conversation", ta.optString("id")))), 12);
            }
            estado.run();
        };
        Runnable reloj = new Runnable() { @Override public void run() { estado.run(); ui.postDelayed(this, 1000); } };
        ui.post(reloj);
        p.cierra = () -> ui.removeCallbacks(reloj);
        abrir(p);
    }

    private static String ruta(Pc x, JSONObject a) {
        JSONObject d = a.optJSONObject("detail");
        String r = d == null ? "" : d.optString("cwd");
        JSONArray p = x.lista("projects");
        for (int i = 0; r.isEmpty() && i < p.length(); i++) if (p.optJSONObject(i).optString("id").equals(a.optString("project")) && !p.optJSONObject(i).isNull("path")) r = p.optJSONObject(i).optString("path");
        return r.isEmpty() ? "" : "\n" + r;
    }

    /** Qué hará, efecto, órdenes y archivos con sus diferencias. Sin detalle estructurado, la acción tal cual. */
    private void pintarDetalle(LinearLayout l, JSONObject a) {
        JSONObject d = a.optJSONObject("detail");
        JSONArray f = d == null ? null : d.optJSONArray("files"), c = d == null ? null : d.optJSONArray("commands");
        int nf = f == null ? 0 : f.length(), nc = c == null ? 0 : c.length();
        if (d != null) for (String[] k : new String[][] {{"Qué hará", d.optString("summary")}, {"Efecto esperado", d.optString("effect")}}) {
            if (k[1].isEmpty()) continue;
            u.pon(l, u.fuerte(k[0], 13, Ui.TENUE), 16);
            u.pon(l, u.texto(k[1], 16, Ui.TEXTO), 2).setTextIsSelectable(true);
        }
        if (d != null) {
            u.pon(l, u.fuerte("Órdenes que se ejecutarán", 13, Ui.TENUE), 16);
            if (nc == 0) u.pon(l, u.texto("Ninguna", 15, Ui.TEXTO), 2);
            for (int i = 0; i < nc; i++) codigo(l, c.optString(i));
            u.pon(l, u.fuerte("Archivos que cambiarán", 13, Ui.TENUE), 16);
            if (nf == 0) u.pon(l, u.texto("Ninguno indicado", 15, Ui.TEXTO), 2);
            for (int i = 0; i < nf; i++) {
                JSONObject y = f.optJSONObject(i);
                u.pon(l, u.fuerte(Textos.cambio(y.optString("change")) + ": " + y.optString("path"), 15, Ui.TEXTO), i == 0 ? 2 : 12);
                if (!y.optString("diff").isEmpty()) codigo(l, Textos.diferencias(y.optString("diff")));
            }
        }
        if (nf + nc == 0) { u.pon(l, u.fuerte("Acción completa", 13, Ui.TENUE), 16); codigo(l, Textos.accion(a.optString("action"))); }
    }

    private void codigo(LinearLayout l, CharSequence s) {
        TextView t = u.texto(s, 13, Ui.TEXTO);
        t.setTypeface(android.graphics.Typeface.MONOSPACE); t.setTextIsSelectable(true);
        t.setPadding(u.dp(14), u.dp(12), u.dp(14), u.dp(12)); t.setBackground(new Corte(Ui.TARJETA, Ui.AMBAR, u.dp(1), u.dp(8)));
        u.pon(l, t, 6);
    }

    void abrirCambios(Pc x, String taskId) {
        Pantalla p = new Pantalla();
        p.titulo = "Cambios del turno";
        LinearLayout todo = u.columna(), l = u.columna(), pie = u.columna();
        l.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(20));
        pie.setPadding(u.dp(16), u.dp(10), u.dp(16), u.dp(14));
        todo.addView(u.desliza(l), new LinearLayout.LayoutParams(-1, 0, 1));
        todo.addView(pie);
        p.vista = todo;
        JSONObject[] datos = {null};
        String[] fallo = {""};
        boolean[] cargando = {true}, deshaciendo = {false};
        Runnable[] cargar = {null};
        Runnable pintar = () -> {
            l.removeAllViews();
            pie.removeAllViews();
            if (!x.enLinea()) franja(l, x);
            if (cargando[0] && datos[0] == null) { u.pon(l, u.texto("Cargando cambios…", 15, Ui.TENUE), 16); return; }
            if (!fallo[0].isEmpty() && datos[0] == null) { u.pon(l, u.texto(fallo[0], 15, Ui.AMBAR), 16); return; }
            JSONObject d = datos[0];
            if (d == null) return;
            int total = d.optInt("total");
            for (String[] f : new String[][] {{"Computadora", x.alias}, {"Proyecto", x.proyecto(d.optString("project"))}, {"IA", Textos.agente(d.optString("agent")) + " · " + total + (total == 1 ? " archivo" : " archivos")}}) {
                u.pon(l, u.fuerte(f[0], 13, Ui.TENUE), 10);
                u.pon(l, u.fuerte(f[1], 17, Ui.TEXTO), 2);
            }
            JSONArray fs = d.optJSONArray("files");
            if (fs == null || fs.length() == 0) u.pon(l, u.texto("No hay cambios registrados para esta tarea.", 15, Ui.TENUE), 14);
            for (int i = 0; fs != null && i < fs.length(); i++) {
                JSONObject y = fs.optJSONObject(i);
                boolean hecho = y.optBoolean("undone");
                u.pon(l, u.fuerte(Textos.cambioPasado(y.optString("change")) + (hecho ? " (deshecho)" : "") + ": " + y.optString("path"), 15, hecho ? Ui.TENUE : Ui.TEXTO), 14);
                if (!y.optString("note").isEmpty()) u.pon(l, u.texto(y.optString("note"), 13, Ui.AMBAR), 3);
                if (!y.optString("diff").isEmpty()) codigo(l, Textos.diferencias(y.optString("diff")));
            }
            if (d.optBoolean("can")) {
                TextView b = u.boton(deshaciendo[0] ? "Deshaciendo…" : "Deshacer cambios", true, () -> new AlertDialog.Builder(this)
                        .setTitle("¿Deshacer cambios?")
                        .setMessage("Los archivos volverán a como estaban antes de este turno. Lo que haya ahora se guarda aparte en la PC para no perder nada.")
                        .setNegativeButton("Cancelar", null)
                        .setPositiveButton("Deshacer", (dg, w) -> {
                            deshaciendo[0] = true;
                            refrescar();
                            try {
                                red.enviar(x, "/v1/undo", new JSONObject().put("id", taskId), (r, err, inc) -> {
                                    deshaciendo[0] = false;
                                    aviso(err != null ? err : r.optString("message", "Cambios deshechos"));
                                    cargar[0].run();
                                });
                            } catch (JSONException e) { throw new IllegalStateException(e); }
                        }).show());
                u.habilitar(b, x.enLinea() && !deshaciendo[0]);
                u.pon(pie, b, 0);
            } else {
                u.pon(pie, u.texto("No quedan cambios por deshacer en este turno.", 14, Ui.TENUE), 0);
            }
        };
        cargar[0] = () -> {
            cargando[0] = true;
            fallo[0] = "";
            red.consultar(x, "/v1/changes?id=" + taskId, (r, err, inc) -> {
                cargando[0] = false;
                if (err != null) fallo[0] = err; else datos[0] = r;
                if (todo.isAttachedToWindow()) pintar.run();
            });
        };
        p.pinta = pintar;
        abrir(p);
        cargar[0].run();
    }

    // ---- proyectos ----

    private void pintarProyectos(LinearLayout l) {
        Pc x = conPc(l);
        if (x == null) return;
        JSONArray a = x.lista("projects");
        if (a.length() == 0) vacio(l, "Sin proyectos permitidos", "Los proyectos a los que puede entrar el puente se eligen en la computadora.");
        for (int i = 0; i < a.length(); i++) {
            JSONObject y = a.optJSONObject(i);
            String id = y.optString("id");
            int activas = 0, total = 0;
            JSONArray t = x.lista("tasks");
            for (int k = 0; k < t.length(); k++) if (t.optJSONObject(k).optString("project").equals(id)) { total++; if (!Textos.finales.contains(t.optJSONObject(k).optString("status"))) activas++; }
            LinearLayout k = u.pon(l, u.tarjeta(() -> abrirChat(x, id, "both")), 10);
            u.pon(k, u.fuerte(x.proyecto(id), 18, Ui.TEXTO), 0);
            if (!y.optString("path").isEmpty()) u.pon(k, u.texto(y.optString("path"), 13, Ui.TENUE), 2);
            if (y.optBoolean("work")) {
                int lvl = y.optInt("level", 2);
                u.pon(k, u.fuerte("Permisos: nivel " + lvl + " · " + Textos.nivel(lvl), 13, lvl >= 4 ? Ui.AMBAR : Ui.VERDE), 3);
            }
            u.pon(k, u.texto(activas + (activas == 1 ? " tarea en curso · " : " tareas en curso · ") + total + " en el historial", 13, Ui.TENUE), 2);
            for (String[] c : new String[][] {{"summary", "Contexto compartido"}, {"codex", "Codex"}, {"claude", "Claude"}}) {
                String s = y.optString(c[0]);
                if (s.isEmpty() && !c[0].equals("summary")) continue;
                u.pon(k, u.fuerte(c[1], 13, c[0].equals("summary") ? Ui.ROSA : Textos.color(c[0])), 14);
                u.pon(k, u.texto(s.isEmpty() ? "Todavía no hay resumen." : s, 15, s.isEmpty() ? Ui.TENUE : Ui.TEXTO), 4).setTextIsSelectable(true);
            }
        }
    }

    // ---- computadoras ----

    private void pintarPcs(LinearLayout l) {
        Echo.tarjeta(this, u, l);
        if (red.pcs.isEmpty()) conPc(l);
        for (Pc x : red.pcs) {
            LinearLayout k = u.pon(l, u.tarjeta(() -> red.elegir(x.id)), 10);
            LinearLayout h = u.fila();
            h.addView(u.punto(colorEnlace(x)));
            u.crece(h, u.unaLinea(u.fuerte(x.alias, 18, Ui.TEXTO)), 10);
            if (x == red.elegida()) u.pon(h, u.etiqueta("Elegida", Ui.ROSA), 8);
            u.pon(k, h, 0);
            u.pon(k, u.texto(x.textoEnlace(), 14, x.enLinea() ? Ui.TENUE : colorEnlace(x)), 6);
            u.pon(k, u.texto(x.url.replace("https://", "") + (x.visto > 0 && !x.enLinea() ? " · vista " + Textos.hora(x.visto / 1000) : ""), 13, Ui.TENUE), 2);
            pintarAgentes(k, x);
            if (x.enLinea()) u.pon(k, u.boton("Monitor de PC", false, () -> abrirMonitor(x)), 14);
            LinearLayout b = u.fila();
            if (x.enlace != Pc.Enlace.REVOCADA) u.pon(k, u.boton(x.pausada ? "Conectar" : "Desconectar", x.pausada, () -> { if (x.pausada) red.conectar(x); else red.desconectar(x); }), 14);
            u.crece(b, u.boton("Renombrar", false, () -> renombrar(x)), 0);
            u.crece(b, u.boton(x.enlace == Pc.Enlace.REVOCADA ? "Quitar" : "Revocar", false, () -> revocar(x)), 10);
            u.pon(k, b, 14);
        }
        if (!red.pcs.isEmpty()) u.pon(l, u.boton("Agregar otra computadora", true, this::vincular), 16);
    }

    private void ajustesAvisos(LinearLayout l) {
        if (red.pcs.isEmpty()) { conPc(l); return; }
        if (!Avisos.permitidas(this)) {
            u.pon(l, u.texto("Android tiene bloqueadas las notificaciones de esta app.", 14, Ui.AMBAR), 6);
            u.pon(l, u.boton("Permitir notificaciones", true, this::pedirAvisos), 10);
        }
        boolean on = Conexion.activa(this);
        LinearLayout k = u.pon(l, u.tarjeta(null), 12);
        u.pon(k, u.fuerte("Conexión en segundo plano: " + (on ? "activada" : "desactivada"), 16, on ? Ui.VERDE : Ui.TEXTO), 0);
        u.pon(k, u.texto(on ? "Los avisos llegan con la app cerrada mientras el teléfono esté en la red de la PC. Android muestra una notificación fija."
                : "Ahora los avisos llegan con la app abierta. Con la app cerrada solo hay una revisión ocasional, cada 15 minutos o más, que Android puede retrasar.", 14, Ui.TENUE), 6);
        u.pon(k, u.boton(on ? "Desactivar" : "Activar…", !on, () -> {
            if (on) { Conexion.activar(this, false); refrescar(); return; }
            new AlertDialog.Builder(this).setTitle("Mantener la conexión activa")
                    .setMessage("Android exige una notificación fija para que una app siga conectada en segundo plano.\n\n• Gasta algo más de batería.\n• Solo funciona en la red de tu computadora.\n• Tras reiniciar el teléfono hay que abrir la app una vez.\n• En Xiaomi, además, conviene permitir el inicio automático y quitar las restricciones de batería de esta app; si no, el sistema puede cerrarla.\n\nPuedes desactivarlo cuando quieras.")
                    .setNegativeButton("Ahora no", null).setPositiveButton("Activar", (d, w) -> { if (!Avisos.permitidas(this)) pedirAvisos(); Conexion.activar(this, true); refrescar(); }).show();
        }), 12);
        if (on) u.pon(k, u.boton("Ajustes de batería de la app", false, () -> startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())))), 10);
    }

    private void pedirAvisos() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED && !red.ajustes.getBoolean("avisos_pedidos", false)) {
            red.ajustes.edit().putBoolean("avisos_pedidos", true).apply();
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 2);
        } else startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()));
    }

    /** Empieza un desarrollo desde el teléfono: la PC crea una carpeta nueva y las IA ya pueden trabajar en ella. */
    private void empezar(Pc x) {
        EditText e = u.campo("Nombre, por ejemplo Mi app", "", false);
        LinearLayout f = u.columna();
        f.setPadding(u.dp(20), u.dp(12), u.dp(20), 0);
        u.pon(f, e, 0);
        u.pon(f, u.texto("Se crea una carpeta nueva en Proyectos de " + x.alias + ". Las IA del grupo podrán trabajar en ella y te pedirán permiso para cada cambio y cada orden.", 14, Ui.TENUE), 10);
        new AlertDialog.Builder(this).setTitle("Nuevo proyecto").setView(f).setNegativeButton("Cancelar", null)
                .setPositiveButton("Crear", (d, w) -> pideCarpeta(x, e.getText().toString(), "both")).show();
    }

    void trabajar(Pc x, JSONObject p) {
        if (!p.optString("path").isEmpty()) {
            new AlertDialog.Builder(this).setTitle("Se activa en la PC").setMessage("Este proyecto ya tiene archivos tuyos. Para que las IA puedan leerlos, activa «Trabajar en esta carpeta» en la PC, en Proyectos.").setPositiveButton("Entendido", null).show();
            return;
        }
        String id = p.optString("id");
        new AlertDialog.Builder(this).setTitle("¿Dejar que trabajen?").setMessage("Se crea la carpeta Proyectos/" + id + " en " + x.alias + ". Las IA del grupo podrán cambiar archivos, ejecutar órdenes y abrir programas en tu PC. Cada acción te pedirá permiso.")
                .setNegativeButton("Cancelar", null).setPositiveButton("Permitir", (d, w) -> pideCarpeta(x, id, "both")).show();
    }

    private void pideCarpeta(Pc x, String nombre, String tipo) {
        try {
            red.enviar(x, "/v1/projects", new JSONObject().put("name", nombre), (r, error, inc) -> {
                if (error != null) { aviso(error); return; }
                if (tipo.equals("both")) aviso("Listo: ya pueden trabajar");
                if (pila.size() <= 1) abrirChat(x, r.optString("project"), tipo);
            });
        } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    private void renombrar(Pc x) {
        EditText e = u.campo("Nombre", x.alias, false);
        FrameLayout f = new FrameLayout(this);
        f.setPadding(u.dp(20), u.dp(12), u.dp(20), 0);
        f.addView(e);
        new AlertDialog.Builder(this).setTitle("Renombrar computadora").setView(f).setNegativeButton("Cancelar", null).setPositiveButton("Guardar", (d, w) -> {
            String n = Textos.recorta(e.getText().toString(), 40);
            if (!n.isEmpty()) red.renombrar(x, n);
        }).show();
    }

    private void revocar(Pc x) {
        AlertDialog.Builder b = new AlertDialog.Builder(this).setNegativeButton("Cancelar", null);
        if (x.enlace == Pc.Enlace.REVOCADA) b.setTitle("Quitar " + x.alias).setMessage("El vínculo ya no es válido. Se borrará de este teléfono.").setPositiveButton("Quitar", (d, w) -> red.olvidar(x)).show();
        else if (x.enLinea()) b.setTitle("Revocar " + x.alias).setMessage("La computadora anulará este teléfono y el vínculo se borrará de aquí. Para volver a usarla habrá que escanear otro QR.")
                .setPositiveButton("Revocar", (d, w) -> red.revocar(x, (r, error, inc) -> aviso(error == null ? "Vínculo revocado" : "No se pudo revocar: " + error))).show();
        else b.setTitle("Sin conexión con " + x.alias).setMessage("No se puede revocar en la computadora ahora. Puedes olvidarla en este teléfono, pero la computadora seguirá aceptando el vínculo hasta que lo revoques allí.")
                .setPositiveButton("Olvidar aquí", (d, w) -> red.olvidar(x)).show();
    }

    // ---- monitor ----

    /** Temperaturas y uso de una computadora. Solo pregunta mientras esta pantalla está a la vista. */
    private void abrirMonitor(Pc x) {
        JSONObject[] datos = {null};
        String[] fallo = {""};
        boolean[] pidiendo = {false}, cerrada = {false};
        Pantalla p = lista("Monitor de PC", l -> pintarMonitor(l, x, datos[0], fallo[0]));
        Runnable reloj = new Runnable() {
            @Override public void run() {
                if (cerrada[0]) return;
                ui.postDelayed(this, 3000);
                if (pidiendo[0] || !red.visible || !x.enLinea() || !x.tiene("monitor")) return;
                pidiendo[0] = true;
                red.consultar(x, "/v1/monitor", (r, e, i) -> {
                    pidiendo[0] = false;
                    if (cerrada[0]) return;
                    fallo[0] = e == null ? "" : e;
                    if (e == null) datos[0] = r;
                    if (pila.get(pila.size() - 1) == p) p.pinta.run();
                });
            }
        };
        p.cierra = () -> { cerrada[0] = true; ui.removeCallbacks(reloj); };
        abrir(p);
        reloj.run();
    }

    private static int colorTemp(JSONObject s) { return s.isNull("temp") ? Ui.TENUE : s.optInt("level") == 0 ? Ui.VERDE : s.optInt("level") == 1 ? Ui.AMBAR : Ui.ROJO; }

    private void controles(Pc x) {
        red.consultar(x, "/v1/controls", (datos, error, inc) -> {
            if (isFinishing() || isDestroyed()) return;
            if (error != null) { aviso(error); return; }
            if (!datos.has("volume") && !datos.has("brightness")) { aviso("Controles no disponibles en esta PC"); return; }
            LinearLayout panel = u.columna();
            panel.setPadding(u.dp(22), u.dp(12), u.dp(22), 0);
            JSONObject cambios = new JSONObject();
            for (String clave : new String[]{"volume", "brightness"}) {
                if (!datos.has(clave)) continue;
                boolean audio = clave.equals("volume");
                String nombre = audio ? "Volumen" : "Brillo";
                int min = audio ? 0 : 5, inicial = datos.optInt(clave);
                TextView etiqueta = u.pon(panel, u.fuerte(nombre + " · " + inicial + " %", 15, Ui.TEXTO), panel.getChildCount() == 0 ? 0 : 14);
                android.widget.SeekBar barra = u.pon(panel, new android.widget.SeekBar(this), 2);
                barra.setContentDescription(nombre);
                barra.setMinimumHeight(u.dp(48));
                barra.setMin(min);
                barra.setMax(100);
                barra.setProgress(Math.max(min, Math.min(100, inicial)));
                barra.setOnSeekBarChangeListener(new android.widget.SeekBar.OnSeekBarChangeListener() {
                    public void onStartTrackingTouch(android.widget.SeekBar b) {}
                    public void onStopTrackingTouch(android.widget.SeekBar b) {}
                    public void onProgressChanged(android.widget.SeekBar b, int valor, boolean usuario) {
                        if (!usuario) return;
                        etiqueta.setText(nombre + " · " + valor + " %");
                        try {
                            if (valor == inicial) cambios.remove(clave);
                            else cambios.put(clave, valor);
                        } catch (JSONException e) { throw new IllegalStateException(e); }
                    }
                });
                if (audio) {
                    android.widget.CheckBox silencio = u.pon(panel, new android.widget.CheckBox(this), 2);
                    silencio.setText("Silenciar");
                    silencio.setTextColor(Ui.TEXTO);
                    silencio.setTextSize(15);
                    silencio.setMinHeight(u.dp(48));
                    silencio.setChecked(datos.optBoolean("muted"));
                    silencio.setOnCheckedChangeListener((v, activo) -> {
                        try {
                            if (activo == datos.optBoolean("muted")) cambios.remove("muted");
                            else cambios.put("muted", activo);
                        } catch (JSONException e) { throw new IllegalStateException(e); }
                    });
                }
            }
            new AlertDialog.Builder(this).setTitle("Volumen y brillo · " + x.alias).setView(panel).setNegativeButton("Cancelar", null)
                .setPositiveButton("Aplicar", (dialog, which) -> {
                    if (cambios.length() > 0) red.enviar(x, "/v1/controls", cambios,
                        (r, e, i) -> aviso(e == null ? "Ajustes aplicados" : e));
                }).show();
        });
    }

    private void pintarMonitor(LinearLayout l, Pc x, JSONObject d, String fallo) {
        u.pon(l, u.texto(x.alias, 15, Ui.TENUE), 4);
        if (x.enLinea() && x.tiene("controls"))
            u.pon(l, u.boton("Volumen y brillo", false, () -> controles(x)), 10);
        if (!x.enLinea()) franja(l, x);
        else if (!x.tiene("monitor")) { vacio(l, "Falta actualizar la PC", "Reinicia Armidel en la computadora para ver aquí sus temperaturas."); return; }
        else if (!fallo.isEmpty()) u.pon(l, u.texto(fallo, 14, Ui.AMBAR), 6);
        if (d == null) { if (x.enLinea() && fallo.isEmpty()) u.pon(l, u.texto("Leyendo sensores…", 15, Ui.TENUE), 16); return; }
        if (!x.enLinea() || !fallo.isEmpty()) u.pon(l, u.texto("Última lectura: " + Textos.hora(d.optLong("time")), 13, Ui.AMBAR), 6);
        long segundos = d.optLong("uptime", -1);
        JSONObject bateria = d.optJSONObject("battery");
        if (segundos >= 0 || bateria != null) {
            LinearLayout resumen = u.pon(l, u.tarjeta(null), 10);
            if (bateria != null) {
                String estado = "";
                switch (bateria.optString("status")) {
                    case "Charging": estado = " · Cargando"; break;
                    case "Discharging": estado = " · En uso"; break;
                    case "Full": estado = " · Carga completa"; break;
                    case "Not charging": estado = " · Sin cargar"; break;
                }
                u.pon(resumen, u.fuerte("Batería: " + bateria.optInt("percent") + " %" + estado, 16, Ui.TEXTO), 0);
            }
            if (segundos >= 0) {
                String tiempo = segundos < 60 ? "< 1 min" : (segundos >= 86400 ? segundos / 86400 + " d " : "")
                        + segundos / 3600 % 24 + " h " + segundos / 60 % 60 + " min";
                u.pon(resumen, u.texto("Desde el arranque: " + tiempo, 15, Ui.TEXTO), 5);
            }
        }
        JSONArray s = d.optJSONArray("sensors");
        if (s == null || s.length() == 0) u.pon(l, u.texto("Esta computadora no muestra sensores de temperatura.", 15, Ui.TENUE), 14);
        for (int i = 0; s != null && i < s.length(); i++) {
            JSONObject y = s.optJSONObject(i);
            LinearLayout k = u.pon(l, u.tarjeta(null), 10), f = u.fila(), t = u.columna();
            u.pon(t, u.unaLinea(u.fuerte(y.optString("name"), 16, Ui.TEXTO)), 0);
            StringBuilder b = new StringBuilder(y.optBoolean("asleep") ? "En reposo para ahorrar energía" : y.optInt("level") == 0 ? "Normal" : y.optInt("level") == 1 ? "Caliente" : "Muy caliente");
            if (y.has("use") && !y.isNull("use")) b.append(" · uso ").append(y.optInt("use")).append(" %");
            if (y.has("hotspot") && !y.isNull("hotspot")) b.append(" · punto más caliente ").append(y.optInt("hotspot")).append(" °C");
            u.pon(t, u.texto(b, 13, y.optInt("level") == 0 ? Ui.TENUE : colorTemp(y)), 2);
            u.crece(f, t, 0);
            u.pon(f, u.fuerte(y.isNull("temp") ? "—" : y.optInt("temp") + " °C", 24, colorTemp(y)), 12);
            u.pon(k, f, 0);
        }
        JSONArray h = d.optJSONArray("history");
        if (h != null && h.length() > 0) {
            LinearLayout k = u.pon(l, u.tarjeta(null), 10), f = u.fila();
            u.pon(k, u.fuerte("Última hora", 16, Ui.TEXTO), 0);
            f.addView(u.punto(Ui.ROSA)); u.pon(f, u.texto("Procesador", 13, Ui.TENUE), 6);
            u.pon(f, u.punto(Ui.TURQUESA), 16); f.getChildAt(2).getLayoutParams().width = f.getChildAt(2).getLayoutParams().height = u.dp(10);
            u.pon(f, u.texto("Gráfica", 13, Ui.TENUE), 6);
            u.pon(k, f, 6);
            Grafica g = new Grafica(u, h, d.optInt("every", 30), Ui.ROSA, Ui.TURQUESA);
            g.setContentDescription("Gráfica de temperaturas de la última hora");
            u.pon(k, g, 8);
        }
        LinearLayout k = u.columna();
        JSONObject m = d.optJSONObject("memory");
        if (m != null) dato(k, "Memoria RAM", String.format(new java.util.Locale("es", "MX"), "%.1f de %.1f GB", m.optLong("used") / 1073741824.0, m.optLong("total") / 1073741824.0));
        JSONArray v = d.optJSONArray("fans");
        for (int i = 0; v != null && i < v.length(); i++) dato(k, "Ventilador · " + v.optJSONObject(i).optString("name"), v.optJSONObject(i).optInt("rpm") == 0 ? "Parado" : v.optJSONObject(i).optInt("rpm") + " rpm");
        if (k.getChildCount() == 0) return;
        LinearLayout c = u.pon(l, u.tarjeta(null), 10);
        u.pon(c, k, 0);
    }

    private void dato(LinearLayout l, String nombre, String valor) {
        LinearLayout f = u.fila();
        u.crece(f, u.texto(nombre, 15, Ui.TENUE), 0);
        u.pon(f, u.fuerte(valor, 15, Ui.TEXTO), 10);
        u.pon(l, f, l.getChildCount() == 0 ? 0 : 8);
    }

    // ---- vincular ----

    private void vincular() {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED && getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            alConceder = this::escanear;
            requestPermissions(new String[] {Manifest.permission.CAMERA}, 1);
        } else escanear();
    }

    // ---- archivos ----

    interface Elegidos { void con(List<Uri> u); }
    private Elegidos espera;
    private Uri foto;

    private void pedir(Intent i, Elegidos e) {
        espera = e;
        try { startActivityForResult(i, 2); } catch (android.content.ActivityNotFoundException x) { espera = null; aviso("Este teléfono no tiene una app para eso"); }
    }

    void elegirGaleria(int max, Elegidos e) {
        foto = null;
        Intent i;
        if (Build.VERSION.SDK_INT >= 33) { i = new Intent(android.provider.MediaStore.ACTION_PICK_IMAGES); if (max > 1) i.putExtra(android.provider.MediaStore.EXTRA_PICK_IMAGES_MAX, max); }
        else i = documentos("*/*").putExtra(Intent.EXTRA_MIME_TYPES, new String[] {"image/*", "video/*"});
        pedir(i, e);
    }

    /** Una sola imagen, sin videos. */
    void elegirImagen(Elegidos e) {
        foto = null;
        pedir(Build.VERSION.SDK_INT >= 33 ? new Intent(android.provider.MediaStore.ACTION_PICK_IMAGES).setType("image/*") : documentos("image/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false), e);
    }

    void elegirAudio(Elegidos e) { foto = null; pedir(documentos("*/*").putExtra(Intent.EXTRA_MIME_TYPES, new String[] {"audio/*", "application/ogg"}), e); }

    void elegirDocumento(Elegidos e) { foto = null; pedir(documentos("*/*"), e); }

    private static Intent documentos(String tipo) { return new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(tipo).putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true); }

    void tomarFoto(Elegidos e) {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            alConceder = () -> { if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) tomarFoto(e); else aviso("Sin permiso de cámara no se puede tomar la foto"); };
            requestPermissions(new String[] {Manifest.permission.CAMERA}, 1);
            return;
        }
        String nombre = "Foto " + new java.text.SimpleDateFormat("yyyy-MM-dd HH.mm.ss", java.util.Locale.ROOT).format(new java.util.Date()) + ".jpg";
        foto = Archivos.uri(this, "camara", java.util.UUID.randomUUID().toString(), nombre, "image/jpeg");
        Intent i = new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE).putExtra(android.provider.MediaStore.EXTRA_OUTPUT, foto).addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
        i.setClipData(android.content.ClipData.newRawUri("", foto));
        pedir(i, e);
    }

    @Override protected void onActivityResult(int c, int r, Intent i) {
        super.onActivityResult(c, r, i);
        Elegidos e = espera;
        espera = null;
        if (c != 2 || r != RESULT_OK || e == null) return;
        List<Uri> l = new ArrayList<>();
        if (foto != null) l.add(foto);
        else if (i != null && i.getClipData() != null) for (int k = 0; k < i.getClipData().getItemCount(); k++) l.add(i.getClipData().getItemAt(k).getUri());
        else if (i != null && i.getData() != null) l.add(i.getData());
        e.con(l);
    }

    /** Las imágenes se ven aquí; videos y documentos, con la app que elija la persona. */
    void abrirArchivo(Pc x, JSONObject f) {
        String mime = f.optString("mime"), nombre = f.optString("name");
        if (Adjuntos.tipo(f).equals("image")) {
            Pantalla p = new Pantalla();
            p.titulo = nombre;
            android.widget.ImageView v = new android.widget.ImageView(this);
            v.setBackgroundColor(0xFF000000); v.setContentDescription("Imagen " + nombre);
            p.vista = v;
            abrir(p);
            Adjuntos.miniatura(v, x, f);
            Adjuntos.traer(getApplicationContext(), x, f, (d, error) -> {
                if (error != null) { aviso(error); return; }
                Adjuntos.hilo.execute(() -> { android.graphics.Bitmap b = Adjuntos.leer(d, 2048); if (b != null) ui.post(() -> { v.setTag(""); v.setImageBitmap(b); }); });
            });
            return;
        }
        aviso("Abriendo " + nombre + "…");
        Adjuntos.traer(getApplicationContext(), x, f, (d, error) -> {
            if (error != null) { aviso(error); return; }
            if (!red.visible) return;
            Uri a = Archivos.uri(this, "abiertos", f.optString("id"), nombre, mime);
            try { startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(a, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)); }
            catch (android.content.ActivityNotFoundException e) { aviso("Este teléfono no tiene una app para abrir " + nombre); }
        });
    }

    @Override public void onRequestPermissionsResult(int c, String[] p, int[] g) {
        if (c == 1 && alConceder != null) { Runnable r = alConceder; alConceder = null; r.run(); }
        refrescar();
    }

    private void escanear() {
        Pantalla p = new Pantalla();
        p.titulo = "Vincular computadora";
        LinearLayout l = u.columna();
        l.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(16));
        u.pon(l, u.texto("Apunta al QR que muestra el puente en tu computadora. Sirve una sola vez y caduca en 2 minutos.", 15, Ui.TENUE), 0);
        FrameLayout caja = new FrameLayout(this);
        caja.setBackground(Ui.forma(Ui.TARJETA, 0, u.dp(16), 0));
        caja.setClipToOutline(true);
        LinearLayout.LayoutParams q = new LinearLayout.LayoutParams(-1, 0, 1);
        q.topMargin = u.dp(14);
        l.addView(caja, q);
        Escaner[] s = {null};
        Runnable quitarCam = () -> { if (s[0] != null) { s[0].cerrar(); s[0] = null; } caja.removeAllViews(); };
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            s[0] = new Escaner(this, t -> { quitarCam.run(); leido(t); }, e -> aviso(e));
            caja.addView(s[0]);
        } else {
            TextView t = u.texto("Sin permiso de cámara. Puedes permitirlo en los ajustes de la app o pegar el código.", 15, Ui.TENUE);
            t.setPadding(u.dp(20), u.dp(20), u.dp(20), u.dp(20));
            caja.addView(t);
        }
        u.pon(l, u.boton("Pegar el código", false, () -> {
            EditText e = u.campo("Contenido del QR", "", true);
            FrameLayout f = new FrameLayout(this);
            f.setPadding(u.dp(20), u.dp(12), u.dp(20), 0);
            f.addView(e);
            new AlertDialog.Builder(this).setTitle("Pegar el código").setView(f).setNegativeButton("Cancelar", null).setPositiveButton("Continuar", (d, w) -> { quitarCam.run(); leido(e.getText().toString().trim()); }).show();
        }), 14);
        p.vista = l;
        p.cierra = quitarCam;
        abrir(p);
    }

    private void leido(String t) {
        onBackPressed();
        JSONObject q;
        try { q = Red.leerQr(t); }
        catch (IllegalArgumentException e) { new AlertDialog.Builder(this).setTitle("No se puede vincular").setMessage(e.getMessage()).setPositiveButton("Entendido", null).show(); return; }
        String pin = q.optString("pin");
        new AlertDialog.Builder(this).setTitle("¿Vincular " + Textos.recorta(q.optString("name"), 40) + "?")
                .setMessage("Dirección: " + q.optString("url").replace("https://", "") + "\nIdentidad: " + pin.substring(0, 4) + " " + pin.substring(4, 8) + " … " + pin.substring(60) + "\n\nHazlo solo si acabas de generar este QR en tu computadora.")
                .setNegativeButton("Cancelar", null).setPositiveButton("Vincular", (d, w) -> {
                    aviso("Vinculando…");
                    red.vincular(q, (r, error, inc) -> {
                        if (error != null) { new AlertDialog.Builder(this).setTitle("No se vinculó").setMessage(error + "\n\nGenera un QR nuevo y vuelve a intentarlo.").setPositiveButton("Entendido", null).show(); return; }
                        irPestana("pcs");
                        if (!Avisos.permitidas(this)) pedirAvisos();
                    });
                }).show();
    }
}
