package rory.bridge;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.View;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** El Echo Show con Rory Home OS, directo por el Wi-Fi de casa: no pasa por ninguna computadora.
 *  Habla el mismo protocolo que Rory Home Studio: cada petición y cada respuesta van firmadas con la clave que enseña el Echo,
 *  que nunca viaja. El contenido no va cifrado, y por aquí no pasa ningún secreto. */
final class Echo {
    static final int PUERTO = 32650, ANCHO = 960, ALTO = 480;
    private static final String LETRAS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    private static final ExecutorService hilo = Executors.newSingleThreadExecutor();
    private static final Handler ui = new Handler(Looper.getMainLooper());
    private static String ip, clave;      // null: sin vincular
    private static boolean leido;

    /** Lo que se le enseña tal cual a la persona. */
    static final class Fallo extends IOException { Fallo(String t) { super(t); } }
    interface Trabajo<T> { T haz() throws Exception; }
    interface Final<T> { void con(T r, String error); }

    private Echo() {}

    // ---- vínculo, cifrado en el teléfono ----

    private static Cofre cofre(Context c) { return new Cofre(c, "echo"); }

    static synchronized boolean vinculado(Context c) {
        if (!leido) {
            leido = true;
            try { String t = cofre(c).leer(); if (t != null && !t.isEmpty()) { JSONObject j = new JSONObject(t); ip = j.getString("ip"); clave = j.getString("clave"); } }
            catch (Exception e) { ip = clave = null; }      // ilegible: se vuelve a vincular
        }
        return clave != null;
    }

    private static synchronized void guarda(Context c, String i, String k) throws Exception {
        cofre(c).guardar(k == null ? "" : new JSONObject().put("ip", i).put("clave", k).toString());
        ip = i; clave = k; leido = true;
    }

    /** Sin guiones ni espacios, o null si no es una clave. */
    static String limpia(String t) {
        StringBuilder b = new StringBuilder();
        for (char x : t.toUpperCase(Locale.ROOT).toCharArray()) if (Character.isLetterOrDigit(x)) { if (LETRAS.indexOf(x) < 0) return null; b.append(x); }
        return b.length() == 16 ? b.toString() : null;
    }

    /** Solo direcciones de una red de casa. */
    static boolean privada(String t) {
        if (!t.matches("(\\d{1,3}\\.){3}\\d{1,3}")) return false;
        String[] p = t.split("\\.");
        int[] n = new int[4];
        for (int i = 0; i < 4; i++) if ((n[i] = Integer.parseInt(p[i])) > 255) return false;
        return n[0] == 10 || n[0] == 192 && n[1] == 168 || n[0] == 172 && n[1] >= 16 && n[1] < 32;
    }

    // ---- protocolo ----

    private static byte[] hmac(byte[] k, String t) throws Exception { Mac m = Mac.getInstance("HmacSHA256"); m.init(new SecretKeySpec(k, "HmacSHA256")); return m.doFinal(t.getBytes(StandardCharsets.UTF_8)); }
    private static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte x : b) s.append(String.format(Locale.ROOT, "%02x", x)); return s.toString(); }
    static String firma(String clave, String... partes) throws Exception { return hex(hmac(hmac("rory-home-sync v1".getBytes(StandardCharsets.US_ASCII), clave), String.join("\n", partes))); }
    private static String suma(byte[] b) throws Exception { return hex(MessageDigest.getInstance("SHA-256").digest(b)); }

    private static final class Resp { int codigo; String firma = ""; byte[] cuerpo; }

    private static Resp cruda(String ip, String metodo, String ruta, byte[] cuerpo, String cabeceras, int conectar, int leer) throws IOException {
        try (Socket s = new Socket()) {
            s.connect(new InetSocketAddress(InetAddress.getByName(ip), PUERTO), conectar);
            s.setSoTimeout(leer);
            java.io.OutputStream o = s.getOutputStream();
            o.write((metodo + " " + ruta + " HTTP/1.0\r\nHost: " + ip + "\r\n" + cabeceras + (cuerpo == null ? "" : "Content-Length: " + cuerpo.length + "\r\n") + "\r\n").getBytes(StandardCharsets.US_ASCII));
            if (cuerpo != null) o.write(cuerpo);
            o.flush();
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            InputStream in = s.getInputStream();
            byte[] t = new byte[8192];
            for (int n; (n = in.read(t)) > 0; ) { b.write(t, 0, n); if (b.size() > 200000) throw new Fallo("La respuesta del Echo no se entiende"); }
            byte[] r = b.toByteArray();
            String todo = new String(r, StandardCharsets.ISO_8859_1);
            int fin = todo.indexOf("\r\n\r\n");
            if (fin < 0 || !todo.matches("(?s)HTTP/1\\.[01] \\d{3}.*")) throw new Fallo("La respuesta del Echo no se entiende");
            Resp x = new Resp();
            x.codigo = Integer.parseInt(todo.substring(9, 12));
            for (String l : todo.substring(0, fin).split("\r\n")) if (l.toLowerCase(Locale.ROOT).startsWith("x-rory-sign:")) x.firma = l.substring(12).trim();
            x.cuerpo = java.util.Arrays.copyOfRange(r, fin + 4, r.length);
            return x;
        }
    }

    private static JSONObject json(byte[] b) throws Fallo {
        try { return new JSONObject(new String(b, StandardCharsets.UTF_8)); } catch (JSONException e) { throw new Fallo("La respuesta del Echo no se entiende"); }
    }

    private static JSONObject pide(String ip, String clave, String metodo, String ruta, byte[] cuerpo) throws Exception {
        try {
            Resp h = cruda(ip, "GET", "/v1/hello", null, "", 5000, 8000);
            if (h.codigo == 429) throw new Fallo("Demasiados intentos con otra clave. Espera un minuto.");
            String reto = json(h.cuerpo).optString("challenge");
            byte[] b = cuerpo == null ? new byte[0] : cuerpo;
            Resp r = cruda(ip, metodo, ruta, cuerpo, "X-Rory-Challenge: " + reto + "\r\nX-Rory-Sign: " + firma(clave, metodo, ruta, reto, suma(b)) + "\r\n", 5000, 30000);
            if (r.codigo == 401) throw new Fallo("La clave no coincide con la del Echo.");
            if (r.codigo == 404) throw new Fallo("Tu Echo necesita Rory Home OS 0.2.5 o posterior.");
            if (!MessageDigest.isEqual(r.firma.getBytes(StandardCharsets.US_ASCII), firma(clave, "reply", reto, "" + r.codigo, suma(r.cuerpo)).getBytes(StandardCharsets.US_ASCII))) throw new Fallo("La respuesta no está firmada por tu Echo. No se hizo caso.");
            JSONObject j = json(r.cuerpo);
            if (r.codigo != 200) throw new Fallo("El Echo contestó: " + j.optString("error", "error " + r.codigo) + ".");
            return j;
        } catch (Fallo e) { throw e; }
        catch (IOException e) { throw new Fallo("El Echo no responde en " + ip + ". Comprueba que esté encendido y que el teléfono use el mismo Wi-Fi."); }
    }

    private static JSONObject pide(String metodo, String ruta, byte[] cuerpo) throws Exception {
        String i, k;
        synchronized (Echo.class) { i = ip; k = clave; }
        if (k == null) throw new Fallo("El Echo no está vinculado.");
        return pide(i, k, metodo, ruta, cuerpo);
    }

    private static byte[] bytes(JSONObject j) { return j.toString().getBytes(StandardCharsets.UTF_8); }

    private static <T> void corre(Trabajo<T> t, Final<T> f) {
        hilo.execute(() -> {
            T r = null; String e = null;
            try { r = t.haz(); } catch (Fallo x) { e = x.getMessage(); } catch (Exception | OutOfMemoryError x) { e = "No se pudo completar (" + x.getClass().getSimpleName() + ")."; }
            T a = r; String b = e;
            ui.post(() -> f.con(a, b));
        });
    }

    /** Pregunta a todas las direcciones de la red del teléfono cuál es un Echo con Rory. */
    private static String busca() throws Exception {
        ExecutorService p = Executors.newFixedThreadPool(48);
        try {
            java.util.List<Future<String>> l = new java.util.ArrayList<>();
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!n.isUp() || n.isLoopback()) continue;
                for (InetAddress a : Collections.list(n.getInetAddresses())) {
                    String mia = a.getHostAddress();
                    if (mia == null || !privada(mia)) continue;
                    String red = mia.substring(0, mia.lastIndexOf('.') + 1);
                    for (int i = 1; i < 255; i++) {
                        String x = red + i;
                        if (!x.equals(mia)) l.add(p.submit(() -> { try { return json(cruda(x, "GET", "/v1/hello", null, "", 1500, 3000).cuerpo).optString("name").equals("Rory Home") ? x : null; } catch (IOException e) { return null; } }));
                    }
                }
            }
            if (l.isEmpty()) throw new Fallo("El teléfono no está conectado a un Wi-Fi.");
            for (Future<String> f : l) if (f.get() != null) return f.get();
            throw new Fallo("No encontré el Echo en esta red. Escribe la dirección que aparece en su pantalla.");
        } finally { p.shutdownNow(); }
    }

    // ---- pantallas ----

    static void abrir(MainActivity m, Ui u) { if (vinculado(m)) new Mando(m, u).abre(); else vincular(m, u); }

    /** Tarjeta de la pestaña Conexión. */
    static void tarjeta(MainActivity m, Ui u, LinearLayout l) {
        LinearLayout k = u.pon(l, u.tarjeta(() -> abrir(m, u)), 10), f = u.fila();
        f.addView(u.icono(R.drawable.i_casa, 0xFFF3CDC8, 28));
        LinearLayout d = u.columna();
        u.pon(d, u.fuerte("Echo Show", 18, Ui.TEXTO), 0);
        u.pon(d, u.texto(vinculado(m) ? "Fondo, alarmas, temporizadores y ajustes" : "Toca para vincularlo", 14, Ui.TENUE), 2);
        u.crece(f, d, 14);
        u.pon(k, f, 0);
    }

    private static void vincular(MainActivity m, Ui u) {
        MainActivity.Pantalla p = m.new Pantalla();
        p.titulo = "Vincular el Echo";
        LinearLayout l = u.columna();
        l.setPadding(u.dp(16), u.dp(4), u.dp(16), u.dp(28));
        p.vista = u.desliza(l);
        u.pon(l, u.texto("En el Echo abre Ajustes › Rory Studio. Ahí aparecen su dirección y su clave. El teléfono debe usar el mismo Wi-Fi.", 15, Ui.TENUE), 12);
        u.pon(l, u.fuerte("Dirección", 15, Ui.TEXTO), 18);
        EditText dir = u.pon(l, u.campo("192.168.1.50", ip == null ? "" : ip, false), 6);
        dir.setInputType(InputType.TYPE_CLASS_PHONE); dir.setContentDescription("Dirección del Echo");
        TextView[] b = new TextView[2];
        b[0] = u.pon(l, u.boton("Buscar en mi red", false, () -> {
            u.habilitar(b[0], false); b[0].setText("Buscando…");
            corre(Echo::busca, (r, e) -> { u.habilitar(b[0], true); b[0].setText("Buscar en mi red"); if (e != null) m.aviso(e); else dir.setText(r); });
        }), 10);
        u.pon(l, u.fuerte("Clave", 15, Ui.TEXTO), 18);
        EditText cl = u.pon(l, u.campo("XXXX-XXXX-XXXX-XXXX", "", false), 6);
        cl.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS); cl.setContentDescription("Clave del Echo");
        b[1] = u.pon(l, u.boton("Vincular", true, () -> {
            String i = dir.getText().toString().trim().replaceAll(":" + PUERTO + "$", ""), k = limpia(cl.getText().toString());
            if (!privada(i)) { m.aviso("Escribe la dirección como aparece en el Echo, por ejemplo 192.168.1.50"); return; }
            if (k == null) { m.aviso("La clave tiene 16 letras y números, como aparece en el Echo. No lleva 0, 1, I ni O."); return; }
            u.habilitar(b[1], false); b[1].setText("Comprobando…");
            corre(() -> { pide(i, k, "GET", "/v1/mando", null); guarda(m, i, k); return true; }, (r, e) -> {
                u.habilitar(b[1], true); b[1].setText("Vincular");
                if (e != null) { m.aviso(e); return; }
                m.aviso("Echo vinculado");
                if (m.arriba(p)) { m.irPestana("pcs"); new Mando(m, u).abre(); }
            });
        }), 20);
        m.abrir(p);
    }

    /** El Echo ya vinculado. Pregunta cada pocos segundos, solo con la pantalla a la vista. */
    private static final class Mando {
        private static final String[] DIAS = {"L", "M", "X", "J", "V", "S", "D"}, DIAS_L = {"Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"},
                SONIDOS = {"amanecer", "campana", "digital", "suave"}, SONIDOS_L = {"Amanecer", "Campana", "Digital", "Suave"}, SITIOS = {"Derecha", "Izquierda", "Centro", "Oculto"};
        final MainActivity m;
        final Ui u;
        final MainActivity.Pantalla p;
        JSONObject d, cfg;      // cfg: el diseño del Echo, para el fondo y el botón de voz
        long llego;
        String fallo = "";
        boolean cerrada, pidiendo, tocando;
        int versiones;          // cada orden deja viejas las respuestas pedidas antes

        Mando(MainActivity m, Ui u) {
            this.m = m; this.u = u;
            p = m.lista("Echo Show", this::pinta);
            p.cierra = () -> { cerrada = true; ui.removeCallbacks(reloj); };
        }

        final Runnable reloj = new Runnable() {
            @Override public void run() {
                ui.removeCallbacks(this);
                if (cerrada) return;
                ui.postDelayed(this, 4000);
                if (pidiendo || !m.arriba(p) || !Red.de().visible) return;
                pidiendo = true;
                int v = versiones;
                boolean falta = cfg == null;
                corre(() -> new JSONObject[] {pide("GET", "/v1/mando", null), falta ? pide("GET", "/v1/config", null) : null}, (r, e) -> {
                    pidiendo = false;
                    if (cerrada || v != versiones) return;
                    fallo = e == null ? "" : e;
                    if (e == null) { d = r[0]; llego = android.os.SystemClock.elapsedRealtime(); if (r[1] != null) cfg = r[1]; }
                    if (!tocando && m.arriba(p)) p.pinta.run();
                });
            }
        };

        void abre() { m.abrir(p); reloj.run(); }

        void orden(JSONObject o) {
            versiones++;
            corre(() -> pide("PUT", "/v1/mando", bytes(o)), (r, e) -> {
                if (e != null) m.aviso(e);
                if (!cerrada) ui.postDelayed(reloj, 350);      // el reloj del Echo tarda un instante en publicar el cambio
            });
        }

        static JSONObject o(String op, Object... kv) {
            try { JSONObject j = new JSONObject().put("op", op); for (int i = 0; i < kv.length; i += 2) j.put((String) kv[i], kv[i + 1]); return j; } catch (JSONException e) { throw new IllegalStateException(e); }
        }

        interface Cambio { void a(JSONObject c) throws JSONException; }

        /** Lee el diseño vigente, cambia solo lo pedido y lo devuelve: así no se pierde lo que se haya editado en el Echo. */
        void diseno(byte[] fondo, Cambio x, String hecho) {
            versiones++;
            corre(() -> {
                if (fondo != null) pide("PUT", "/v1/wallpaper", fondo);
                JSONObject c = pide("GET", "/v1/config", null);
                x.a(c);
                return pide("PUT", "/v1/config", bytes(c));
            }, (r, e) -> {
                m.aviso(e != null ? e : hecho);
                if (e == null) cfg = r;
                if (!cerrada) { if (m.arriba(p)) p.pinta.run(); reloj.run(); }
            });
        }

        LinearLayout seccion(LinearLayout l, String t) { LinearLayout k = u.pon(l, u.tarjeta(null), 12); u.pon(k, u.titulo(t, 18), 0); return k; }

        void pinta(LinearLayout l) {
            if (!fallo.isEmpty()) {
                TextView t = u.texto(fallo, 14, Ui.AMBAR);
                t.setPadding(u.dp(14), u.dp(10), u.dp(14), u.dp(10)); t.setBackground(new Corte(Ui.ALTA, 0, 0, u.dp(8)));
                u.pon(l, t, 8);
            }
            if (d == null) { if (fallo.isEmpty()) u.pon(l, u.texto("Conectando con el Echo…", 15, Ui.TENUE), 24); }
            else { alarmas(l); temporizadores(l); fondo(l); ajustes(l); }
            u.pon(l, u.texto("Rory Home OS " + (d == null ? "" : d.optString("version") + " · ") + ip, 13, Ui.TENUE), 18);
            u.pon(l, u.boton("Desvincular este Echo", false, () -> new AlertDialog.Builder(m).setTitle("¿Desvincular el Echo?").setMessage("Se borra la clave de este teléfono. En el Echo no cambia nada.")
                    .setNegativeButton("Cancelar", null).setPositiveButton("Desvincular", (q, i) -> { try { guarda(m, ip, null); } catch (Exception e) { m.aviso("No se pudo borrar"); return; } m.irPestana("pcs"); }).show()), 10);
        }

        // ---- alarmas ----

        JSONArray lista(String k) { JSONObject r = d.optJSONObject("reloj"); JSONArray a = r == null ? null : r.optJSONArray(k); return a == null ? new JSONArray() : a; }

        static String dias(int b) {
            if (b == 0) return "Una vez";
            if (b == 127) return "Todos los días";
            if (b == 31) return "De lunes a viernes";
            if (b == 96) return "Fines de semana";
            StringBuilder s = new StringBuilder();
            for (int i = 0; i < 7; i++) if ((b >> i & 1) == 1) s.append(s.length() == 0 ? "" : " ").append(DIAS[i]);
            return s.toString();
        }

        void alarmas(LinearLayout l) {
            LinearLayout k = seccion(l, "Alarmas");
            JSONObject r = d.optJSONObject("reloj");
            JSONArray a = lista("alarmas");
            if (r == null || r.optBoolean("caido")) { u.pon(k, u.texto("El reloj del Echo no contesta ahora mismo.", 14, Ui.AMBAR), 8); return; }
            if (!r.optBoolean("fiable", true)) u.pon(k, u.texto("El Echo aún no tiene la hora: las alarmas esperan a que se conecte.", 14, Ui.AMBAR), 8);
            if (r.has("suena")) {
                LinearLayout f = u.fila();
                u.crece(f, u.boton("Detener", true, () -> orden(o("parar"))), 0);
                if (r.optJSONObject("suena").optInt("tipo") == 1) u.crece(f, u.boton("Posponer", false, () -> orden(o("posponer"))), 10);
                u.pon(k, u.fuerte("Está sonando", 15, Ui.ROSA), 8); u.pon(k, f, 8);
            }
            if (a.length() == 0) u.pon(k, u.texto("No hay ninguna.", 14, Ui.TENUE), 8);
            for (int i = 0; i < a.length(); i++) {
                JSONObject x = a.optJSONObject(i);
                String hora = String.format(Locale.ROOT, "%d:%02d", x.optInt("h"), x.optInt("m"));
                boolean si = x.optBoolean("on");
                LinearLayout f = u.fila(), c = u.columna();
                f.setMinimumHeight(u.dp(60)); f.setBackground(u.pulsable(0, 0, 8)); f.setOnClickListener(v -> alarma(x));
                u.pon(c, u.fuerte(hora, 22, si ? Ui.TEXTO : Ui.TENUE), 0);
                u.pon(c, u.unaLinea(u.texto(dias(x.optInt("dias")) + (x.optString("nombre").isEmpty() ? "" : " · " + x.optString("nombre")), 14, Ui.TENUE)), 0);
                u.crece(f, c, 0);
                android.widget.Switch s = new android.widget.Switch(m);
                s.setChecked(si); s.setMinHeight(u.dp(48)); s.setContentDescription("Alarma de las " + hora);
                s.setThumbTintList(android.content.res.ColorStateList.valueOf(si ? Ui.ROSA : Ui.TENUE)); s.setTrackTintList(android.content.res.ColorStateList.valueOf(si ? Ui.VINO : Ui.BORDE));
                s.setOnCheckedChangeListener((v, n) -> orden(o("alarma_on", "id", x.optInt("id"), "on", n)));
                u.pon(f, s, 10);
                u.pon(k, f, 8);
            }
            if (a.length() < 12) u.pon(k, u.boton("Nueva alarma", true, () -> alarma(null)), 12);
        }

        /** x null: una nueva. */
        void alarma(JSONObject x) {
            java.util.Calendar t = java.util.Calendar.getInstance();
            new android.app.TimePickerDialog(m, (v, h, mi) -> detalles(x, h, mi), x == null ? t.get(java.util.Calendar.HOUR_OF_DAY) : x.optInt("h"), x == null ? 0 : x.optInt("m"), android.text.format.DateFormat.is24HourFormat(m)).show();
        }

        void detalles(JSONObject x, int h, int mi) {
            int[] b = {x == null ? 0 : x.optInt("dias")}, son = {Math.max(0, java.util.Arrays.asList(SONIDOS).indexOf(x == null ? "" : x.optString("sonido")))};
            LinearLayout l = u.columna(), f = u.fila();
            l.setPadding(u.dp(22), u.dp(8), u.dp(22), 0);
            u.pon(l, u.texto("Repetir (sin días: suena una vez)", 14, Ui.TENUE), 0);
            for (int i = 0; i < 7; i++) {
                int n = i;
                TextView q = u.fuerte(DIAS[i], 15, Ui.TEXTO);
                q.setGravity(android.view.Gravity.CENTER); q.setMinHeight(u.dp(48));
                Runnable pon = () -> { boolean s = (b[0] >> n & 1) == 1; q.setBackground(u.pulsable(s ? Ui.VINO : Ui.ALTA, s ? Ui.BORDE_VIVO : Ui.BORDE, 8)); q.setSelected(s); q.setContentDescription(DIAS_L[n] + (s ? ", elegido" : "")); };
                q.setOnClickListener(v -> { b[0] ^= 1 << n; pon.run(); });
                pon.run();
                u.crece(f, q, i == 0 ? 0 : 5);
            }
            u.pon(l, f, 8);
            EditText nombre = u.pon(l, u.campo("Nombre (opcional)", x == null ? "" : x.optString("nombre"), false), 14);
            nombre.setFilters(new android.text.InputFilter[] {new android.text.InputFilter.LengthFilter(30)});
            TextView[] s = new TextView[1];
            s[0] = u.pon(l, u.boton("Sonido: " + SONIDOS_L[son[0]], false, () -> { son[0] = (son[0] + 1) % SONIDOS.length; s[0].setText("Sonido: " + SONIDOS_L[son[0]]); }), 12);
            AlertDialog.Builder q = new AlertDialog.Builder(m).setTitle(String.format(Locale.ROOT, "Alarma a las %d:%02d", h, mi)).setView(u.desliza(l)).setNegativeButton("Cancelar", null)
                    .setPositiveButton("Guardar", (v, i) -> {
                        JSONObject j = o("alarma", "h", h, "m", mi, "dias", b[0], "on", true, "nombre", nombre.getText().toString().trim(), "sonido", SONIDOS[son[0]]);
                        if (x != null) try { j.put("id", x.optInt("id")); } catch (JSONException e) { throw new IllegalStateException(e); }
                        orden(j);
                    });
            if (x != null) q.setNeutralButton("Borrar", (v, i) -> orden(o("alarma_quitar", "id", x.optInt("id"))));
            q.show();
        }

        // ---- temporizadores ----

        void temporizadores(LinearLayout l) {
            LinearLayout k = seccion(l, "Temporizadores");
            JSONArray a = lista("temps");
            double hace = d.optDouble("hace", 0) + (android.os.SystemClock.elapsedRealtime() - llego) / 1000.;
            for (int i = 0; i < a.length(); i++) {
                JSONObject x = a.optJSONObject(i);
                boolean pausa = x.optBoolean("pausa");
                int s = (int) Math.max(0, Math.ceil(x.optDouble("resta") - (pausa ? 0 : hace))), id = x.optInt("id");
                LinearLayout f = u.fila(), c = u.columna();
                u.pon(c, u.fuerte(s >= 3600 ? String.format(Locale.ROOT, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : String.format(Locale.ROOT, "%d:%02d", s / 60, s % 60), 22, pausa ? Ui.TENUE : Ui.TEXTO), 0);
                u.pon(c, u.unaLinea(u.texto((pausa ? "En pausa · " : "") + (x.optString("nombre").isEmpty() ? "de " + tiempo(x.optInt("total")) : x.optString("nombre")), 14, Ui.TENUE)), 0);
                u.crece(f, c, 0);
                u.pon(f, u.boton(pausa ? "Seguir" : "Pausa", false, () -> orden(o("temp_pausa", "id", id))), 8);
                u.pon(f, u.boton("Quitar", false, () -> orden(o("temp_quitar", "id", id))), 8);
                u.pon(k, f, 10);
            }
            if (a.length() >= 8) return;
            LinearLayout f = u.fila();
            for (int n : new int[] {5, 10, 30}) { TextView v = u.boton(n + " min", false, () -> orden(o("temp", "s", n * 60))); v.setPadding(0, 0, 0, 0); u.crece(f, v, f.getChildCount() == 0 ? 0 : 8); }
            TextView v = u.boton("Otro", true, this::temporizador); v.setPadding(0, 0, 0, 0); u.crece(f, v, 8);
            u.pon(k, f, 12);
        }

        static String tiempo(int s) { return s % 3600 == 0 ? s / 3600 + " h" : s % 60 == 0 ? s / 60 + " min" : s / 60 + " min " + s % 60 + " s"; }

        void temporizador() {
            LinearLayout l = u.columna();
            l.setPadding(u.dp(22), u.dp(12), u.dp(22), 0);
            EditText min = u.pon(l, u.campo("Minutos", "", false), 0), nombre = u.pon(l, u.campo("Nombre (opcional)", "", false), 12);
            min.setInputType(InputType.TYPE_CLASS_NUMBER);
            nombre.setFilters(new android.text.InputFilter[] {new android.text.InputFilter.LengthFilter(30)});
            new AlertDialog.Builder(m).setTitle("Nuevo temporizador").setView(l).setNegativeButton("Cancelar", null).setPositiveButton("Empezar", (q, i) -> {
                String t = min.getText().toString();
                int n = t.matches("\\d{1,4}") ? Integer.parseInt(t) : 0;
                if (n < 1 || n > 1440) m.aviso("Escribe de 1 a 1440 minutos"); else orden(o("temp", "s", n * 60, "nombre", nombre.getText().toString().trim()));
            }).show();
        }

        // ---- fondo ----

        void fondo(LinearLayout l) {
            LinearLayout k = seccion(l, "Fondo de pantalla");
            JSONObject w = cfg == null ? null : cfg.optJSONObject("wallpaper");
            boolean foto = w != null && w.optString("kind").equals("image");
            u.pon(k, u.texto(foto ? "Ahora muestra una imagen tuya." : "Elige una foto del teléfono. El original no sale de aquí: se envía ya recortada.", 14, Ui.TENUE), 6);
            u.pon(k, u.boton("Elegir una foto", true, () -> m.elegirImagen(x -> { if (!x.isEmpty()) encuadra(x.get(0)); })), 12);
            if (foto) u.pon(k, u.boton("Volver al fondo de Rory", false, () -> diseno(null, c -> c.getJSONObject("wallpaper").put("kind", "scene"), "Fondo cambiado")), 10);
        }

        void encuadra(Uri x) { corre(() -> lee(m, x), (b, e) -> { if (e != null) { m.aviso("No se pudo abrir esa imagen"); return; } if (!cerrada) vistaPrevia(b); }); }

        void vistaPrevia(Bitmap b) {
            Bitmap[] r = {recorta(b, .5f)};
            LinearLayout l = u.columna();
            l.setPadding(u.dp(16), u.dp(12), u.dp(16), 0);
            ImageView v = new ImageView(m);
            v.setAdjustViewBounds(true); v.setImageBitmap(r[0]); v.setContentDescription("Así se verá en el Echo");
            u.pon(l, v, 0);
            if (Math.abs(b.getWidth() * (long) ALTO - b.getHeight() * (long) ANCHO) > b.getHeight() * 8L) {
                u.pon(l, u.texto("Desliza para mover el encuadre", 14, Ui.TENUE), 12);
                SeekBar s = u.pon(l, new SeekBar(m), 4);
                s.setMax(100); s.setProgress(50); s.setContentDescription("Encuadre"); s.setMinimumHeight(u.dp(48));
                s.setOnSeekBarChangeListener(new Mueve(n -> v.setImageBitmap(r[0] = recorta(b, n / 100f)), null));
            }
            new AlertDialog.Builder(m).setTitle("Fondo del Echo").setView(u.desliza(l)).setNegativeButton("Cancelar", null).setPositiveButton("Usar este", (q, i) -> {
                m.aviso("Enviando…");
                diseno(pixeles(r[0]), c -> c.getJSONObject("wallpaper").put("kind", "image").put("image", "telefono"), "Fondo cambiado");
            }).show();
        }

        // ---- ajustes ----

        void ajustes(LinearLayout l) {
            LinearLayout k = seccion(l, "Pantalla y voz");
            barra(k, "Volumen", "volumen", 0);
            barra(k, "Brillo", "brillo", 5);
            JSONObject c = cfg == null ? null : cfg.optJSONObject("dock");
            if (c == null || !c.has("boton_voz")) return;
            u.pon(k, u.texto("Botón «Hablar» en la pantalla", 15, Ui.TEXTO), 14);
            LinearLayout f = null;
            for (int i = 0; i < SITIOS.length; i++) {
                int n = i;
                boolean s = c.optInt("boton_voz") == i;
                TextView v = u.boton(SITIOS[i], s, () -> diseno(null, x -> x.getJSONObject("dock").put("boton_voz", n), n == 3 ? "Botón oculto" : "Botón cambiado"));
                v.setPadding(0, 0, 0, 0); v.setSelected(s);
                if (i % 2 == 0) { f = u.fila(); u.pon(k, f, 8); }
                u.crece(f, v, i % 2 == 0 ? 0 : 8);
            }
        }

        void barra(LinearLayout k, String t, String op, int min) {
            TextView q = u.pon(k, u.texto(t + ": " + d.optInt(op) + " %", 15, Ui.TEXTO), 14);
            SeekBar s = u.pon(k, new SeekBar(m), 2);
            s.setMax(100 - min); s.setProgress(d.optInt(op) - min); s.setMinimumHeight(u.dp(48)); s.setContentDescription(t);
            s.setOnSeekBarChangeListener(new Mueve(n -> { tocando = true; q.setText(t + ": " + (n + min) + " %"); }, n -> {
                tocando = false;
                try { d.put(op, n + min); } catch (JSONException e) { throw new IllegalStateException(e); }
                orden(o(op, "v", n + min));
            }));
        }
    }

    private interface Numero { void a(int n); }

    private static final class Mueve implements SeekBar.OnSeekBarChangeListener {
        private final Numero mueve, suelta;
        private boolean dedo;
        Mueve(Numero mueve, Numero suelta) { this.mueve = mueve; this.suelta = suelta; }
        @Override public void onProgressChanged(SeekBar s, int n, boolean persona) { if (!persona) return; mueve.a(n); if (!dedo && suelta != null) suelta.a(n); }      // sin dedo: con el lector de pantalla
        @Override public void onStartTrackingTouch(SeekBar s) { dedo = true; }
        @Override public void onStopTrackingTouch(SeekBar s) { dedo = false; if (suelta != null) suelta.a(s.getProgress()); }
    }

    // ---- imagen ----

    /** Abre la foto derecha y sin cargarla más grande de lo necesario. */
    private static Bitmap lee(Context c, Uri x) throws IOException {
        if (Build.VERSION.SDK_INT >= 28) return android.graphics.ImageDecoder.decodeBitmap(android.graphics.ImageDecoder.createSource(c.getContentResolver(), x), (d, i, s) -> {
            d.setAllocator(android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE);
            d.setTargetSampleSize(muestra(i.getSize().getWidth(), i.getSize().getHeight()));
        });
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        try (InputStream in = c.getContentResolver().openInputStream(x)) { BitmapFactory.decodeStream(in, null, o); }
        o.inSampleSize = muestra(o.outWidth, o.outHeight); o.inJustDecodeBounds = false;
        try (InputStream in = c.getContentResolver().openInputStream(x)) { Bitmap b = BitmapFactory.decodeStream(in, null, o); if (b == null) throw new IOException(); return b; }
    }

    private static int muestra(int w, int h) { int n = 1; while (w / (n * 2) >= ANCHO && h / (n * 2) >= ALTO) n *= 2; return n; }

    /** Llena la pantalla del Echo; lo que sobra se reparte según «donde», de 0 a 1. */
    static Bitmap recorta(Bitmap b, float donde) {
        float e = Math.max(ANCHO / (float) b.getWidth(), ALTO / (float) b.getHeight());
        int w = Math.min(b.getWidth(), Math.round(ANCHO / e)), h = Math.min(b.getHeight(), Math.round(ALTO / e)), x = Math.round((b.getWidth() - w) * donde), y = Math.round((b.getHeight() - h) * donde);
        Bitmap r = Bitmap.createBitmap(ANCHO, ALTO, Bitmap.Config.ARGB_8888);
        Canvas c = new Canvas(r);
        c.drawColor(0xFF000000);
        c.drawBitmap(b, new Rect(x, y, x + w, y + h), new Rect(0, 0, ANCHO, ALTO), new Paint(Paint.FILTER_BITMAP_FLAG | Paint.DITHER_FLAG));
        return r;
    }

    /** Como los guarda el Echo: azul, verde, rojo y relleno. */
    static byte[] pixeles(Bitmap b) {
        int[] p = new int[ANCHO * ALTO];
        b.getPixels(p, 0, ANCHO, 0, 0, ANCHO, ALTO);
        ByteBuffer r = ByteBuffer.allocate(p.length * 4).order(ByteOrder.LITTLE_ENDIAN);
        r.asIntBuffer().put(p);
        return r.array();
    }
}
