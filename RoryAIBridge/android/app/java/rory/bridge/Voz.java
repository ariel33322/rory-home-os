package rory.bridge;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.os.Handler;
import android.os.Looper;
import java.io.File;
import java.io.IOException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

/** La voz de Rory en el teléfono. La PC la prepara por partes; aquí suena una mientras se trae la siguiente. En la PC no se oye nada. */
final class Voz {
    interface Fallo { void con(String error); }

    private static final Handler ui = new Handler(Looper.getMainLooper());
    private static final ExecutorService hilo = Executors.newCachedThreadPool();
    private static final AudioAttributes HABLA = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
    private static volatile int turno;           // cada lectura nueva, o parar, deja sin efecto a la anterior
    private static long leyendo;
    private static MediaPlayer suena;
    private static CountDownLatch espera;
    private static AudioFocusRequest foco;
    private static Runnable cambio = () -> {};

    private Voz() {}

    static String clave(Pc x) { return "voz/" + x.id; }

    /** El mensaje que se está leyendo, o 0. */
    static long leyendo() { return leyendo; }

    /** Siempre desde el hilo de la interfaz. alCambiar se llama al empezar y al terminar. */
    static void leer(Context c, Pc x, long mensaje, Runnable alCambiar, Fallo mal) {
        parar();
        Sonido.parar();
        int t = turno;
        AudioManager a = c.getSystemService(AudioManager.class);
        AudioFocusRequest f = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(HABLA)
                .setOnAudioFocusChangeListener(n -> { if (n == AudioManager.AUDIOFOCUS_LOSS || n == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) parar(); }, ui).build();
        if (a.requestAudioFocus(f) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { mal.con("Otra app está usando el sonido, por ejemplo una llamada"); return; }
        foco = f; leyendo = mensaje; cambio = alCambiar;
        alCambiar.run();
        File d = Adjuntos.carpeta(c, "voz");
        hilo.execute(() -> {
            String error = null;
            Future<File> sigue = traer(x, mensaje, 0, d);
            try {
                for (int i = 0; ; i++) {
                    File w = sigue.get();
                    if (w == null) { if (i == 0) error = "Ese mensaje no tiene nada que leer"; break; }
                    if (t != turno) { w.delete(); break; }
                    sigue = traer(x, mensaje, i + 1, d);
                    CountDownLatch fin = new CountDownLatch(1);
                    ui.post(() -> tocar(a, w, fin, t));
                    fin.await();
                    w.delete();
                    if (t != turno) break;
                }
            } catch (ExecutionException e) { error = Red.causa(e.getCause()); }
            catch (InterruptedException e) { /* se cierra la app */ }
            Future<File> sobra = sigue;
            hilo.execute(() -> { try { File w = sobra.get(); if (w != null) w.delete(); } catch (ExecutionException | InterruptedException e) { /* no llegó a bajar */ } });
            String m = error;
            ui.post(() -> { if (t != turno) return; parar(); if (m != null) mal.con(m); });
        });
    }

    /** null cuando ya no hay más partes. */
    private static Future<File> traer(Pc x, long mensaje, int parte, File d) {
        return hilo.submit(() -> {
            File w = new File(d, java.util.UUID.randomUUID() + ".wav");
            try { Api.bajar(x, "/v1/rory/voice?message=" + mensaje + "&part=" + parte, w, 100000); return w; }
            catch (Api.Rechazo e) { if (e.codigo == 404) return null; throw e; }
        });
    }

    private static void tocar(AudioManager a, File w, CountDownLatch fin, int t) {
        if (t != turno) { fin.countDown(); return; }
        MediaPlayer p = new MediaPlayer();
        espera = fin; suena = p;
        p.setAudioAttributes(HABLA);
        p.setOnCompletionListener(z -> soltar());
        p.setOnErrorListener((z, q, e) -> { soltar(); return true; });
        try { p.setDataSource(w.getPath()); p.prepare(); p.start(); } catch (IOException | IllegalStateException e) { soltar(); }
    }

    private static void soltar() {
        if (suena != null) { suena.release(); suena = null; }
        if (espera != null) { espera.countDown(); espera = null; }
    }

    static void parar() {
        turno++;
        soltar();
        if (foco != null) { Red.de().ctx.getSystemService(AudioManager.class).abandonAudioFocusRequest(foco); foco = null; }
        if (leyendo == 0) return;
        leyendo = 0;
        Runnable r = cambio;
        cambio = () -> {};
        r.run();
    }
}
