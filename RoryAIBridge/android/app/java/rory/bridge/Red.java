package rory.bridge;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.os.Handler;
import android.os.Looper;
import java.io.IOException;
import java.net.ConnectException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Estado compartido de la app: computadoras vinculadas, sincronización y envíos. */
final class Red {
    interface Final { void listo(JSONObject r, String error, boolean incierto); }

    private static Red yo;
    static Red de() { return yo; }
    static void iniciar(Context c) { if (yo == null) yo = new Red(c.getApplicationContext()); }

    final Context ctx;
    final SharedPreferences ajustes;
    final List<Pc> pcs = new CopyOnWriteArrayList<>();
    final List<Runnable> oyentes = new CopyOnWriteArrayList<>();
    private final Cofre cofre;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService envios = Executors.newCachedThreadPool();
    private final Map<String, Thread> hilos = new HashMap<>();
    private int activos;
    volatile boolean visible;                    // con la app delante no hace falta notificar
    String errorCofre = "";

    private Red(Context c) {
        ctx = c;
        ajustes = c.getSharedPreferences("ajustes", Context.MODE_PRIVATE);      // solo preferencias, nunca credenciales
        cofre = new Cofre(c, "vinculos");
        try {
            String t = cofre.leer();
            if (t != null) {
                JSONArray a = new JSONArray(t);
                for (int i = 0; i < a.length(); i++) pcs.add(Pc.de(a.getJSONObject(i)));
            }
        } catch (Exception e) {
            errorCofre = "No se pudieron abrir los vínculos guardados. Vuelve a vincular tus computadoras.";
        }
        StringBuilder uso = new StringBuilder(ajustes.getAll().toString());
        for (Pc p : pcs) uso.append(p.salida);
        Adjuntos.limpiar(c, uso.toString());
    }

    // ---- computadoras ----

    Pc pc(String id) { for (Pc p : pcs) if (p.id.equals(id)) return p; return null; }

    Pc elegida() {
        Pc p = pc(ajustes.getString("pc", ""));
        return p != null ? p : pcs.isEmpty() ? null : pcs.get(0);
    }

    void elegir(String id) { ajustes.edit().putString("pc", id).apply(); avisar(); }

    void renombrar(Pc p, String alias) { p.alias = alias; guardar(); avisar(); }

    synchronized boolean guardar() {
        try {
            JSONArray a = new JSONArray();
            for (Pc p : pcs) synchronized (p) { a.put(p.json()); }
            cofre.guardar(a.toString());
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    void avisar() { ui.post(() -> { for (Runnable r : oyentes) r.run(); }); }

    /** qr ya validado con leerQr. */
    void vincular(JSONObject qr, Final f) {
        envios.execute(() -> {
            String error = null;
            try {
                JSONObject r = Api.pedir(qr.getString("url"), qr.getString("pin"), null, null, "/v1/pair",
                        new JSONObject().put("code", qr.getString("code")).put("name", android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL), 15000);
                if (!r.getString("pc").equals(qr.getString("pc"))) throw new IOException("La computadora que contestó no es la del QR");
                Pc previa = pc(qr.getString("pc")), p = new Pc();
                p.id = r.getString("pc"); p.dispositivo = r.getString("device"); p.token = r.getString("token");
                p.url = Api.validar(qr.getString("url")); p.pin = qr.getString("pin"); p.alias = previa != null ? previa.alias : qr.getString("name");
                if (previa != null) { parar(previa.id); pcs.remove(previa); }
                pcs.add(p);
                if (!guardar()) {
                    try { Api.pedir(p.url, p.pin, p.id, p.token, "/v1/revoke", new JSONObject(), 8000); } catch (IOException e) { /* ya se informa abajo */ }
                    pcs.remove(p);
                    throw new IOException("El teléfono no pudo guardar el vínculo de forma segura, así que se canceló");
                }
                elegir(p.id);
                arrancarHilos();
                Revision.programar(ctx);
            } catch (Exception e) { error = causa(e); }
            String m = error;
            ui.post(() -> f.listo(null, m, false));
        });
    }

    static JSONObject leerQr(String t) {
        try {
            JSONObject q = new JSONObject(t);
            if (q.getInt("v") != 1) throw new IllegalArgumentException("Este QR es de otra versión del puente");
            for (String k : new String[] {"pc", "name", "pin", "code"}) if (q.getString(k).isEmpty() || q.getString(k).length() > 512) throw new IllegalArgumentException("QR incompleto");
            if (!q.getString("pin").matches("[0-9a-f]{64}")) throw new IllegalArgumentException("QR incompleto");
            q.put("url", Api.validar(q.getString("url")));
            return q;
        } catch (JSONException e) {
            throw new IllegalArgumentException("Ese código no es del puente de tu computadora");
        }
    }

    /** Pide a la PC que anule este teléfono y solo entonces lo borra. */
    void revocar(Pc p, Final f) {
        enviar(p, "/v1/revoke", new JSONObject(), (r, error, incierto) -> { if (error == null) olvidar(p); f.listo(r, error, incierto); });
    }

    void olvidar(Pc p) {
        parar(p.id);
        pcs.remove(p);
        guardar();
        Avisos.quitar(ctx, p);
        if (pcs.isEmpty()) { Conexion.activar(ctx, false); Revision.quitar(ctx); }
        avisar();
    }

    boolean alguna() { for (Pc p : pcs) if (!p.pausada && p.enlace != Pc.Enlace.REVOCADA) return true; return false; }

    /** Solo corta la app: no toca el vínculo, los agentes ni las conversaciones de la PC. */
    void desconectar(Pc p) {
        synchronized (p) { p.pausada = p.callada = true; p.enlace = Pc.Enlace.DESCONECTADA; p.detalle = ""; }
        parar(p.id);
        guardar();
        Avisos.quitar(ctx, p);
        if (Conexion.activa(ctx) && !alguna()) Conexion.detener(ctx);
        avisar();
    }

    /** Recupera la sesión con el mismo vínculo; también sirve para reintentar ya, sin esperar. */
    void conectar(Pc p) {
        parar(p.id);
        synchronized (p) { p.pausada = false; p.enlace = Pc.Enlace.CONECTANDO; p.detalle = ""; }
        guardar();
        arrancarHilos();
        if (Conexion.activa(ctx)) Conexion.activar(ctx, true);
        avisar();
    }

    // ---- envíos ----

    private interface Paso { JSONObject hacer(boolean[] mandado) throws IOException; }

    private void ejecutar(Pc p, Paso paso, Final f) {
        envios.execute(() -> {
            JSONObject r = null; String error = null; boolean incierto = false;
            boolean[] mandado = {false};
            try { r = paso.hacer(mandado); }
            catch (Api.Rechazo e) { error = e.getMessage(); if (e.codigo == 401) marcar(p, Pc.Enlace.REVOCADA, ""); }
            catch (IOException e) { error = causa(e); incierto = mandado[0] && !(raiz(e, ConnectException.class) || raiz(e, Api.Identidad.class)); }
            JSONObject x = r; String m = error; boolean i = incierto;
            ui.post(() -> f.listo(x, m, i));
        });
    }

    void enviar(Pc p, String ruta, JSONObject cuerpo, Final f) { enviar(p, ruta, cuerpo, 15000, f); }

    void enviar(Pc p, String ruta, JSONObject cuerpo, int esperaMs, Final f) {
        ejecutar(p, h -> { h[0] = true; return Api.pedir(p.url, p.pin, p.id, p.token, ruta, cuerpo, esperaMs); }, f);
    }

    void consultar(Pc p, String ruta, Final f) { ejecutar(p, h -> Api.pedir(p.url, p.pin, p.id, p.token, ruta, null, 15000), f); }

    /** Sube lo que falte y después manda el mensaje. Si falla un archivo, el mensaje no sale. */
    private JSONObject conArchivos(Pc p, JSONObject t, boolean[] mandado) throws IOException {
        JSONArray a = t.optJSONArray("archivos"), ids = new JSONArray();
        try {
            for (int i = 0; a != null && i < a.length(); i++) {
                JSONObject f = a.getJSONObject(i);
                ids.put(f.getString("id"));
                if (f.getBoolean("subido")) continue;
                java.io.File o = Adjuntos.saliente(ctx, f.getString("id"));
                if (!o.exists()) throw new IOException("Ya no está el archivo " + f.getString("name"));
                t.put("progreso", "Subiendo " + (i + 1) + " de " + a.length() + "…");      // estas claves ya existen: solo cambia su valor
                avisar();
                Api.subir(p, f, o);
                f.put("subido", true);
            }
            if (a != null) t.put("progreso", "Enviando…");
            JSONObject c = new JSONObject();
            for (String k : new String[] {"id", "project", "agent", "text", "conversation"}) if (t.has(k)) c.put(k, t.get(k));
            if (ids.length() > 0) c.put("attachments", ids);
            mandado[0] = true;
            return Api.pedir(p.url, p.pin, p.id, p.token, "/v1/tasks", c, 15000);
        } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    /** Entrega los archivos a Rory y después el mensaje. Si falla un archivo, el mensaje no sale. */
    void rory(Pc p, JSONObject c, JSONArray archivos, Final f) {
        ejecutar(p, h -> {
            try {
                JSONArray a = new JSONArray();
                for (int i = 0; i < archivos.length(); i++) {
                    JSONObject y = archivos.getJSONObject(i);
                    java.io.File o = Adjuntos.saliente(ctx, y.getString("id"));
                    if (!o.exists()) throw new IOException("Ya no está el archivo " + y.getString("name"));
                    a.put(Api.subir(p, y, o, "/v1/rory/files"));
                }
                if (a.length() > 0) c.put("attachments", a);
            } catch (JSONException e) { throw new IllegalStateException(e); }
            h[0] = true;
            return Api.pedir(p.url, p.pin, p.id, p.token, "/v1/rory/send", c, 180000);
        }, f);
    }

    /** Guarda la instrucción antes de enviarla: un reintento usa el mismo identificador y no se duplica. */
    void instruir(Pc p, String proyecto, java.util.List<String> ias, String conversacion, String texto, JSONArray archivos, Final f) {
        try {
            JSONObject t = new JSONObject().put("id", UUID.randomUUID().toString()).put("project", proyecto).put("agent", ias.size() > 1 ? "both" : ias.get(0)).put("text", texto);
            if (ias.size() > 1 && p.tiene("members")) t.put("agents", new JSONArray(ias));
            if (archivos.length() > 0) t.put("archivos", archivos).put("progreso", "");
            if (conversacion != null) t.put("conversation", conversacion);
            instruir(p, t, f);
        } catch (JSONException e) { throw new IllegalStateException(e); }
    }

    void instruir(Pc p, JSONObject t, Final f) {
        quitarSalida(p, t.optString("id"));
        synchronized (p) { p.salida.put(t); }
        guardar();
        ejecutar(p, h -> conArchivos(p, t, h), (r, error, incierto) -> {
            if (error == null) { quitarSalida(p, t.optString("id")); Adjuntos.borrar(ctx, t.optJSONArray("archivos")); }
            else {
                try { t.put("error", error).put("incierto", incierto); } catch (JSONException e) { throw new IllegalStateException(e); }
            }
            guardar();
            avisar();
            f.listo(r, error, incierto);
        });
    }

    void quitarSalida(Pc p, String id) {
        synchronized (p) {
            JSONArray a = new JSONArray();
            for (int i = 0; i < p.salida.length(); i++) if (!p.salida.optJSONObject(i).optString("id").equals(id)) a.put(p.salida.optJSONObject(i));
            p.salida = a;
        }
    }

    // ---- sincronización ----

    /** Cada pantalla visible o servicio en marcha cuenta como un interesado; sin ninguno no hay conexión. */
    synchronized void activar(boolean si) {
        activos += si ? 1 : -1;
        if (activos > 0) arrancarHilos(); else for (String id : new ArrayList<>(hilos.keySet())) parar(id);
    }

    private synchronized void arrancarHilos() {
        if (activos <= 0) return;
        for (Pc p : pcs) if (!hilos.containsKey(p.id) && !p.pausada && p.enlace != Pc.Enlace.REVOCADA) {
            Thread t = new Thread(() -> bucle(p), "pc");
            hilos.put(p.id, t);
            t.start();
        }
    }

    private synchronized void parar(String id) { Thread t = hilos.remove(id); if (t != null) t.interrupt(); }

    private void bucle(Pc p) {
        int fallos = 0;
        while (!Thread.currentThread().isInterrupted() && !p.pausada && p.enlace != Pc.Enlace.REVOCADA) {
            long t = System.currentTimeMillis(), antes = p.next;
            boolean bien = sincronizar(p, p.enLinea());
            fallos = bien ? 0 : Math.min(fallos + 1, 5);
            long pausa = !bien ? Math.min(30000, 2000L << fallos) : p.next != antes || System.currentTimeMillis() - t > 2000 ? 300 : visible ? 3000 : 10000;
            try { Thread.sleep(pausa); } catch (InterruptedException e) { return; }
        }
    }

    /** true si la PC contestó. */
    boolean sincronizar(Pc p, boolean esperar) {
        try {
            boolean mas;
            do {
                boolean primera = p.next < 0;
                long desde = Math.max(0, p.next);
                JSONObject r = Api.pedir(p.url, p.pin, p.id, p.token, "/v1/state?after=" + desde + "&captures=1" + (esperar && !primera ? "&wait=25" : ""), null, esperar ? 40000 : 12000);
                if (Thread.currentThread().isInterrupted() || pc(p.id) != p) return true;      // dejó de interesar durante la espera
                if (!p.id.equals(r.getString("pc"))) throw new IOException("Contestó otra computadora");
                long next = r.getLong("next");
                mas = r.optBoolean("more") && next > desde;
                if (!aplicar(p, r, next, primera, mas)) return true;
                esperar = false;
            } while (mas);
            return true;
        } catch (Api.Rechazo e) {
            if (Thread.currentThread().isInterrupted()) return false;
            marcar(p, e.codigo == 401 ? Pc.Enlace.REVOCADA : Pc.Enlace.ERROR, e.getMessage());
        } catch (IOException e) {
            if (Thread.currentThread().isInterrupted()) return false;
            marcar(p, !hayRed() ? Pc.Enlace.SIN_RED : raiz(e, Api.Identidad.class) ? Pc.Enlace.IDENTIDAD : rechazada(e) || cortada(e) ? Pc.Enlace.PUENTE_DETENIDO
                    : raiz(e, java.net.SocketException.class) || raiz(e, java.net.SocketTimeoutException.class) ? Pc.Enlace.SIN_RESPUESTA : Pc.Enlace.ERROR, causa(e));
        } catch (JSONException e) {
            marcar(p, Pc.Enlace.ERROR, "El puente envió datos que esta versión no entiende");
        }
        return false;
    }

    /** false si se desconectó mientras llegaba la respuesta: entonces no se guarda ni se avisa. */
    private boolean aplicar(Pc p, JSONObject r, long next, boolean primera, boolean mas) throws JSONException {
        List<Avisos.Uno> avisos = new ArrayList<>();
        boolean cambio;
        synchronized (p) {
            if (p.pausada || Thread.currentThread().isInterrupted()) return false;
            Map<String, String> antes = new HashMap<>();
            for (String k : new String[] {"tasks", "approvals"}) { JSONArray a = p.lista(k); for (int i = 0; i < a.length(); i++) antes.put(k + a.getJSONObject(i).getString("id"), a.getJSONObject(i).getString("status")); }
            JSONArray ev = r.getJSONArray("events"), todos = new JSONArray();
            for (int i = 0; i < p.eventos.length(); i++) todos.put(p.eventos.getJSONObject(i));
            for (int i = 0; i < ev.length(); i++) todos.put(ev.getJSONObject(i));
            JSONArray ult = new JSONArray();
            for (int i = Math.max(0, todos.length() - 200); i < todos.length(); i++) ult.put(todos.getJSONObject(i));
            r.remove("events");
            String viejo = p.estado.toString();
            JSONObject previo = p.estado;
            p.estado = r;
            try {      // se comprueba la forma antes de aceptar la instantánea
                JSONArray T = r.getJSONArray("tasks"), A = r.getJSONArray("approvals");
                r.getJSONArray("projects"); r.getJSONArray("agents");
                for (int i = 0; i < T.length(); i++) {
                    JSONObject t = T.getJSONObject(i);
                    String a = antes.get("tasks" + t.getString("id")), b = t.getString("status");
                    quitarSalida(p, t.getString("id"));
                    boolean vacia = b.equals("completed") && t.optString("reply").isEmpty() && (t.optJSONArray("captures") == null || t.optJSONArray("captures").length() == 0);
                    if (!primera && !p.callada && !b.equals(a) && Textos.finales.contains(b) && !vacia && !Chat.mudo(p, t)) avisos.add(Avisos.tarea(p, t));
                }
                for (int i = 0; i < A.length(); i++) {
                    JSONObject a = A.getJSONObject(i);
                    if (a.getString("status").equals("pending") && !antes.containsKey("approvals" + a.getString("id"))) avisos.add(Avisos.permiso(p, a));
                }
                JSONObject n = r.optJSONObject("rory");
                String k = "rory_ultimo/" + p.id;
                if (n != null && !n.optString("id").equals(ajustes.getString(k, ""))) {
                    ajustes.edit().putString(k, n.optString("id")).apply();
                    if (!primera && !p.callada && ajustes.getBoolean(Rory.avisa(p), true)) avisos.add(Avisos.rory(p, n));
                }
            } catch (JSONException e) { p.estado = previo; throw e; }
            cambio = primera || ev.length() > 0 || next != p.next || !viejo.equals(r.toString()) || !p.enLinea();
            if (!mas) p.callada = false;
            p.eventos = ult;
            p.next = next;
            p.visto = System.currentTimeMillis();
            p.enlace = Pc.Enlace.EN_LINEA;
            p.detalle = "";
        }
        if (cambio) guardar();
        Avisos.limpiar(ctx, p);
        synchronized (p) {
            if (!p.pausada && !Thread.currentThread().isInterrupted())
                for (Avisos.Uno a : avisos) Avisos.mostrar(ctx, a, visible);
        }
        if (cambio) avisar();
        return true;
    }

    private void marcar(Pc p, Pc.Enlace e, String detalle) {
        if (pc(p.id) != p || p.pausada && e != Pc.Enlace.REVOCADA) return;
        boolean cambia = p.enlace != e || !p.detalle.equals(detalle == null ? "" : detalle);
        p.enlace = e;
        p.detalle = detalle == null ? "" : detalle;
        if (e == Pc.Enlace.REVOCADA) guardar();
        if (cambia) avisar();
    }

    private boolean hayRed() {
        ConnectivityManager m = ctx.getSystemService(ConnectivityManager.class);
        return m.getActiveNetwork() != null;
    }

    private static boolean raiz(Throwable e, Class<?> c) { for (; e != null; e = e.getCause()) if (c.isInstance(e)) return true; return false; }

    private static boolean rechazada(Throwable e) {
        for (; e != null; e = e.getCause()) if (e instanceof android.system.ErrnoException && ((android.system.ErrnoException) e).errno == android.system.OsConstants.ECONNREFUSED) return true;
        return false;
    }

    /** Alguien aceptó la conexión y la cerró sin responder. */
    private static boolean cortada(Throwable e) { return raiz(e, javax.net.ssl.SSLException.class) || raiz(e, java.io.EOFException.class); }

    static String causa(Throwable e) {
        if (raiz(e, Api.Identidad.class)) return "La identidad de la computadora no coincide con la del QR. No se envió nada.";
        if (e instanceof Api.Rechazo || e instanceof IllegalArgumentException) return e.getMessage();
        if (rechazada(e) || cortada(e)) return "La computadora responde, pero el puente está detenido o no contesta";
        if (raiz(e, ConnectException.class) || raiz(e, java.net.NoRouteToHostException.class)) return "No se pudo conectar con la computadora";
        if (raiz(e, java.net.SocketTimeoutException.class)) return "La computadora no respondió a tiempo";
        return e.getMessage() == null || !(e.getClass() == IOException.class) ? "Se cortó la conexión con la computadora" : e.getMessage();
    }
}
