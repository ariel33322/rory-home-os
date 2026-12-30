package rory.bridge;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** Revisión ocasional sin servicio permanente. Android decide el momento: 15 minutos es el mínimo, no una promesa. */
public class Revision extends JobService {
    static void programar(Context c) {
        JobScheduler j = c.getSystemService(JobScheduler.class);
        if (j.getPendingJob(1) == null)
            j.schedule(new JobInfo.Builder(1, new ComponentName(c, Revision.class)).setPeriodic(15 * 60 * 1000).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build());
    }

    static void quitar(Context c) { c.getSystemService(JobScheduler.class).cancel(1); }

    private Thread hilo;

    @Override public boolean onStartJob(JobParameters p) {
        if (Conexion.activa(this) || Red.de().visible) return false;
        hilo = new Thread(() -> {
            for (Pc x : Red.de().pcs) if (!x.pausada && x.enlace != Pc.Enlace.REVOCADA && !Thread.currentThread().isInterrupted()) Red.de().sincronizar(x, false);
            jobFinished(p, false);
        });
        hilo.start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters p) { if (hilo != null) hilo.interrupt(); return false; }
}
