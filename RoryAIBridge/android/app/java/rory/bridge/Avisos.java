package rory.bridge;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.service.notification.StatusBarNotification;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;

/** Notificaciones. En la pantalla bloqueada no se enseña el contenido ni acciones; desbloqueado permite Autorizar o Rechazar si el detalle cabe entero. */
final class Avisos {
    static final String PERMISOS = "permisos", RESPUESTAS = "respuestas", ERRORES = "errores", CONEXION = "conexion";

    static final class Uno {
        String canal, etiqueta, titulo, texto, publico, pantalla, id, pc;
        boolean recortada;
    }

    static NotificationManager gestor(Context c) { return c.getSystemService(NotificationManager.class); }

    static void canales(Context c) {
        NotificationManager g = gestor(c);
        g.createNotificationChannel(new NotificationChannel(PERMISOS, "Solicitudes de autorización", NotificationManager.IMPORTANCE_HIGH));
        g.createNotificationChannel(new NotificationChannel(RESPUESTAS, "Respuestas de las IA", NotificationManager.IMPORTANCE_DEFAULT));
        g.createNotificationChannel(new NotificationChannel(ERRORES, "Errores y resultados inciertos", NotificationManager.IMPORTANCE_HIGH));
        g.createNotificationChannel(new NotificationChannel(CONEXION, "Conexión en segundo plano", NotificationManager.IMPORTANCE_LOW));
    }

    static Uno tarea(Pc p, JSONObject t) {
        String e = t.optString("status"), a = Textos.agente(t.optString("agent"));
        Uno u = new Uno();
        u.pc = p.id; u.id = t.optString("conversation", t.optString("id")); u.pantalla = "conversacion"; u.etiqueta = p.id + "/t/" + t.optString("id");
        u.canal = e.equals("completed") ? RESPUESTAS : ERRORES;
        u.titulo = (e.equals("completed") ? a + " respondió" : a + ": " + Textos.tarea(e).toLowerCase(java.util.Locale.ROOT)) + " · " + p.alias;
        String r = Textos.rico(t.optString("reply")).toString();
        u.texto = Textos.recorta(r.isEmpty() ? t.optString("text") : r, 300);
        u.publico = e.equals("completed") ? "Una IA respondió" : "Una tarea necesita tu atención";
        return u;
    }

    /** Respuesta de Rory con la app cerrada, o algo que escribió por su cuenta. */
    static Uno rory(Pc p, JSONObject n) {
        String k = n.optString("kind", "notice");
        Uno u = new Uno();
        u.pc = p.id; u.id = "" + n.optLong("conversation"); u.pantalla = "rory"; u.etiqueta = deRory(p, n.optLong("conversation"));
        u.canal = k.equals("error") ? ERRORES : RESPUESTAS;
        u.titulo = (k.equals("error") ? "Rory no pudo responder · " : k.equals("reply") ? "Rory respondió · " : "Rory Armidel · ") + p.alias;
        u.texto = Textos.recorta(Textos.rico(n.optString("text")).toString(), 300);
        u.publico = k.equals("error") ? "Rory tuvo un problema" : k.equals("reply") ? "Rory respondió" : "Rory te escribió";
        return u;
    }

    static String deRory(Pc p, long conversacion) { return p.id + "/r/" + conversacion; }

    static Uno permiso(Pc p, JSONObject a) {
        Uno u = new Uno();
        JSONObject d = a.optJSONObject("detail");
        u.pc = p.id; u.id = a.optString("id"); u.pantalla = "permiso"; u.etiqueta = p.id + "/a/" + u.id; u.canal = PERMISOS;
        u.recortada = d != null && d.optBoolean("truncated");
        u.titulo = "Autorización pendiente · " + Textos.agente(a.optString("agent")) + " · " + p.alias;
        StringBuilder b = new StringBuilder(p.proyecto(a.optString("project"))).append(": ")
                .append(d != null ? d.optString("summary", a.optString("action")) : a.optString("action"));
        if (d != null) {
            JSONArray cmds = d.optJSONArray("commands"), files = d.optJSONArray("files");
            if (cmds != null && cmds.length() > 0) b.append("\nOrden: ").append(cmds.optString(0));
            if (files != null && files.length() > 0) {
                b.append("\nArchivos: ");
                for (int i = 0; i < Math.min(files.length(), 3); i++) b.append(i == 0 ? "" : ", ").append(files.optJSONObject(i).optString("path"));
                if (files.length() > 3) b.append(" y ").append(files.length() - 3).append(" más");
            }
        }
        u.texto = Textos.recorta(b.toString(), 380);
        u.publico = "Hay una autorización pendiente";
        return u;
    }

    static boolean permitidas(Context c) {
        return (Build.VERSION.SDK_INT < 33 || c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) && gestor(c).areNotificationsEnabled();
    }

    /** Con la app delante solo se avisa de autorizaciones: lo demás ya se ve en pantalla. */
    static void mostrar(Context c, Uno u, boolean visible) {
        if (!permitidas(c) || visible && !u.canal.equals(PERMISOS)) return;
        Intent i = new Intent(c, MainActivity.class).setAction(u.etiqueta).putExtra("pc", u.pc).putExtra("pantalla", u.pantalla).putExtra("id", u.id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(c, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification publica = new Notification.Builder(c, u.canal).setSmallIcon(R.drawable.aviso).setColor(Ui.ROSA).setContentTitle("Armidel").setContentText(u.publico).build();
        Notification.Builder b = new Notification.Builder(c, u.canal).setSmallIcon(R.drawable.aviso).setColor(Ui.ROSA).setContentTitle(u.titulo).setContentText(u.texto)
                .setStyle(new Notification.BigTextStyle().bigText(u.texto)).setContentIntent(pi).setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(publica);
        if (u.canal.equals(PERMISOS)) {
            if (!u.recortada) b.addAction(accion(c, u, "approve", "Autorizar"));
            b.addAction(accion(c, u, "reject", "Rechazar"));
        }
        gestor(c).notify(u.etiqueta, 1, b.build());
    }

    private static Notification.Action accion(Context c, Uno u, String dec, String titulo) {
        Intent i = new Intent(c, DecisionAviso.class).setAction(u.etiqueta + "/" + dec)
                .putExtra("pc", u.pc).putExtra("id", u.id).putExtra("decision", dec).putExtra("etiqueta", u.etiqueta);
        PendingIntent pi = PendingIntent.getBroadcast(c, (u.etiqueta + "/" + dec).hashCode(), i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Action.Builder(null, titulo, pi).build();
    }

    /** Retira los avisos de autorizaciones que ya no están pendientes. */
    static void limpiar(Context c, Pc p) {
        Set<String> vivas = new HashSet<>();
        JSONArray a = p.lista("approvals");
        for (int i = 0; i < a.length(); i++) if (a.optJSONObject(i).optString("status").equals("pending")) vivas.add(p.id + "/a/" + a.optJSONObject(i).optString("id"));
        for (StatusBarNotification n : gestor(c).getActiveNotifications())
            if (n.getTag() != null && n.getTag().startsWith(p.id + "/a/") && !vivas.contains(n.getTag())) gestor(c).cancel(n.getTag(), n.getId());
    }

    static void quitar(Context c, Pc p) {
        for (StatusBarNotification n : gestor(c).getActiveNotifications()) if (n.getTag() != null && n.getTag().startsWith(p.id + "/")) gestor(c).cancel(n.getTag(), n.getId());
    }
}
