package rory.bridge;

import android.app.Notification;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import org.json.JSONObject;

/** Decide una autorización directamente desde los botones de la notificación (nunca desde la pantalla bloqueada). */
public final class DecisionAviso extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) {
        if (i == null) return;
        String pcId = i.getStringExtra("pc"), id = i.getStringExtra("id"), dec = i.getStringExtra("decision"), tag = i.getStringExtra("etiqueta");
        if (pcId == null || id == null || !("approve".equals(dec) || "reject".equals(dec))) return;
        Red.iniciar(c);
        PendingResult pr = goAsync();
        new Thread(() -> {
            try {
                Red red = Red.de();
                Pc p = red.pc(pcId);
                if (p == null || p.pausada || p.enlace == Pc.Enlace.REVOCADA) {
                    avisoError(c, pcId, id, tag, "No hay conexión activa con esa computadora.");
                    return;
                }
                Api.pedir(p.url, p.pin, p.id, p.token, "/v1/decisions", new JSONObject().put("id", id).put("decision", dec), 15000);
                if (tag != null) Avisos.gestor(c).cancel(tag, 1);
                red.sincronizar(p, false);
            } catch (Exception e) {
                avisoError(c, pcId, id, tag, Red.causa(e));
            } finally {
                pr.finish();
            }
        }, "decision-aviso").start();
    }

    private static void avisoError(Context c, String pcId, String id, String tag, String msg) {
        if (tag == null || !Avisos.permitidas(c)) return;
        Intent abrir = new Intent(c, MainActivity.class).setAction(tag).putExtra("pc", pcId).putExtra("pantalla", "permiso").putExtra("id", id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(c, 0, abrir, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification publica = new Notification.Builder(c, Avisos.PERMISOS).setSmallIcon(R.drawable.aviso).setColor(Ui.ROSA).setContentTitle("Armidel").setContentText("No se pudo enviar tu decisión").build();
        Avisos.gestor(c).notify(tag, 1, new Notification.Builder(c, Avisos.PERMISOS).setSmallIcon(R.drawable.aviso).setColor(Ui.ROSA)
                .setContentTitle("No se envió la decisión").setContentText(msg).setStyle(new Notification.BigTextStyle().bigText(msg + " Toca para revisar."))
                .setContentIntent(pi).setAutoCancel(true).setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(publica).build());
    }
}
