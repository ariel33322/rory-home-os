package rory.bridge;

import android.app.Notification;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/** Servicio en primer plano, apagado por defecto. Mantiene la conexión con la PC para avisar con la app cerrada. */
public class Conexion extends Service {
    static boolean activa(Context c) { return Red.de().ajustes.getBoolean("segundo_plano", false); }

    static void activar(Context c, boolean si) {
        Red.de().ajustes.edit().putBoolean("segundo_plano", si).apply();
        Intent i = new Intent(c, Conexion.class);
        if (si) c.startForegroundService(i); else c.stopService(i);
    }

    /** Para el servicio sin cambiar la preferencia: vuelve al conectar una computadora. */
    static void detener(Context c) { c.stopService(new Intent(c, Conexion.class)); }

    private boolean contado;
    private final Runnable cambio = this::pintar;

    @Override public int onStartCommand(Intent i, int f, int id) {
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, aviso(), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE); else startForeground(1, aviso());
        if (!activa(this) || !Red.de().alguna()) { stopSelf(); return START_NOT_STICKY; }
        if (!contado) { contado = true; Red.de().activar(true); Red.de().oyentes.add(cambio); }
        return START_STICKY;
    }

    private Notification aviso() {
        int en = 0, n = 0;
        for (Pc p : Red.de().pcs) if (!p.pausada) { n++; if (p.enLinea()) en++; }
        return new Notification.Builder(this, Avisos.CONEXION).setSmallIcon(R.drawable.aviso).setColor(Ui.ROSA).setOngoing(true).setOnlyAlertOnce(true)
                .setContentTitle("Conexión con tus computadoras").setContentText(en + " de " + n + " en línea")
                .setContentIntent(PendingIntent.getActivity(this, 1, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE)).build();
    }

    private void pintar() { if (Avisos.permitidas(this) && activa(this) && Red.de().alguna()) Avisos.gestor(this).notify(1, aviso()); }

    @Override public void onDestroy() {
        if (contado) { Red.de().oyentes.remove(cambio); Red.de().activar(false); }
        super.onDestroy();
        Avisos.gestor(this).cancel(1);      // un cambio de última hora pudo volver a publicarla
    }

    @Override public IBinder onBind(Intent i) { return null; }
}
