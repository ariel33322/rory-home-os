package rory.bridge;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.res.ColorStateList;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import java.io.File;
import java.io.IOException;
import java.util.HashSet;
import java.util.Set;
import org.json.JSONObject;

/** Los audios del chat. Suena uno a la vez y sigue aunque el chat se vuelva a pintar; al salir del chat se detiene. Todo en el hilo de la interfaz. */
final class Sonido {
    interface Fallo { void con(String error); }

    private static final Handler ui = new Handler(Looper.getMainLooper());
    private static final AudioAttributes MEDIOS = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build();
    private static final Set<Tarjeta> vistas = new HashSet<>();
    private static final AudioFocusRequest foco = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(MEDIOS)
            .setOnAudioFocusChangeListener(n -> { if (n == AudioManager.AUDIOFOCUS_LOSS || n == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) pausar(); }, ui).build();
    private static final BroadcastReceiver sinAuriculares = new BroadcastReceiver() { @Override public void onReceive(Context c, Intent i) { pausar(); } };
    private static final Runnable tic = Sonido::late;
    private static String cual = "";             // el archivo elegido: se prepara, suena o está en pausa
    private static MediaPlayer p;                // null mientras se prepara
    private static boolean sonando;
    private static int turno, ausente;           // cada elección nueva, o parar, deja sin efecto a la anterior

    private Sonido() {}

    private static AudioManager audio() { return Red.de().ctx.getSystemService(AudioManager.class); }

    static void tocar(Pc x, JSONObject f, Fallo mal) {
        String id = f.optString("id"), nombre = f.optString("name");
        if (id.equals(cual)) { if (p == null) parar(); else if (sonando) pausar(); else seguir(mal); return; }
        parar();
        cual = id; ausente = 0;
        int t = turno;
        ui.postDelayed(tic, 250);
        pintar();
        File s = Adjuntos.saliente(Red.de().ctx, id);      // recién elegido: aún está en el teléfono
        if (s.exists()) preparar(s, nombre, t, mal);
        else Adjuntos.traer(Red.de().ctx, x, f, (d, error) -> {
            if (t != turno) return;
            if (error != null) { parar(); mal.con(error); } else preparar(d, nombre, t, mal);
        });
    }

    private static void preparar(File d, String nombre, int t, Fallo mal) {
        MediaPlayer n = new MediaPlayer();
        Runnable no = () -> { if (t == turno) { parar(); mal.con("Este teléfono no puede reproducir " + nombre + ". Mantenlo pulsado para abrirlo con otra app"); } };
        n.setAudioAttributes(MEDIOS);
        n.setOnPreparedListener(z -> { if (t != turno) { n.release(); return; } p = n; seguir(mal); });
        n.setOnCompletionListener(z -> { if (t == turno) parar(); });
        n.setOnErrorListener((z, q, e) -> { if (p != n) n.release(); no.run(); return true; });
        try { n.setDataSource(d.getPath()); n.prepareAsync(); } catch (IOException | RuntimeException e) { n.release(); no.run(); }
    }

    private static void seguir(Fallo mal) {
        if (!Red.de().visible) { pintar(); return; }      // terminó de bajar con la app fuera de la vista: queda en pausa
        Voz.parar();
        if (audio().requestAudioFocus(foco) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { pintar(); mal.con("Otra app está usando el sonido, por ejemplo una llamada"); return; }
        Red.de().ctx.registerReceiver(sinAuriculares, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY));
        sonando = true;
        p.start();
        pintar();
    }

    static void pausar() {
        if (!sonando) return;
        sonando = false;
        p.pause();
        Red.de().ctx.unregisterReceiver(sinAuriculares);
        audio().abandonAudioFocusRequest(foco);
        pintar();
    }

    static void parar() {
        pausar();
        turno++;
        if (p != null) { p.release(); p = null; }
        cual = "";
        ui.removeCallbacks(tic);
        pintar();
    }

    private static void late() {
        boolean esta = false;
        for (Tarjeta v : vistas) esta |= v.id.equals(cual);
        ausente = esta ? 0 : ausente + 1;
        if (ausente > 4) { parar(); return; }      // ya no se ve: salió del chat
        pintar();
        ui.postDelayed(tic, 250);
    }

    private static void pintar() { for (Tarjeta v : vistas) v.pinta(); }

    static String reloj(int ms) { int s = ms / 1000; return s < 3600 ? String.format(java.util.Locale.ROOT, "%d:%02d", s / 60, s % 60) : String.format(java.util.Locale.ROOT, "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60); }

    /** Un audio en el chat: botón, nombre, barra para adelantar y tiempo. */
    static final class Tarjeta extends LinearLayout {
        final TextView nombre;
        private final String id, tamano, titulo;
        private final ImageView boton;
        private final SeekBar barra;
        private final TextView tiempo;
        private boolean arrastra;
        private int icono;

        Tarjeta(Ui u, Pc x, JSONObject f, int tenue, Fallo mal) {
            super(u.c);
            id = f.optString("id"); titulo = f.optString("name"); tamano = Adjuntos.tamano(f.optLong("size"));
            setGravity(Gravity.CENTER_VERTICAL); setPadding(u.dp(4), u.dp(6), u.dp(8), u.dp(6));
            setBackground(u.pulsable(0x33000000, Ui.BORDE, 8));
            boton = u.icono(R.drawable.i_tocar, Ui.ROSA, 48);
            boton.setPadding(u.dp(9), u.dp(9), u.dp(9), u.dp(9));
            boton.setOnClickListener(v -> tocar(x, f, mal));
            addView(boton);
            LinearLayout d = u.columna();
            nombre = u.pon(d, u.texto(titulo, 14, Ui.TEXTO), 0);
            nombre.setMaxLines(2); nombre.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE); nombre.setPadding(u.dp(6), 0, 0, 0);
            barra = u.pon(d, new SeekBar(u.c), 0);
            barra.setPadding(u.dp(10), u.dp(8), u.dp(10), u.dp(8)); barra.setContentDescription("Posición de " + titulo);
            barra.setProgressTintList(ColorStateList.valueOf(Ui.ROSA)); barra.setThumbTintList(ColorStateList.valueOf(Ui.ROSA));
            barra.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
                @Override public void onStartTrackingTouch(SeekBar b) { arrastra = true; }
                @Override public void onStopTrackingTouch(SeekBar b) { arrastra = false; salta(b.getProgress()); }
                @Override public void onProgressChanged(SeekBar b, int n, boolean persona) { if (persona && !arrastra) salta(n); }
            });
            tiempo = u.pon(d, u.texto("", 12, tenue), 0);
            tiempo.setPadding(u.dp(6), 0, 0, 0);
            u.crece(this, d, 0);
            pinta();
        }

        private void salta(int n) { if (id.equals(cual) && p != null) { p.seekTo(n); pinta(); } }

        @Override protected void onAttachedToWindow() { super.onAttachedToWindow(); vistas.add(this); pinta(); }
        @Override protected void onDetachedFromWindow() { vistas.remove(this); super.onDetachedFromWindow(); }

        private void pinta() {
            boolean mia = id.equals(cual), lista = mia && p != null, suena = mia && sonando;
            int i = suena || mia && !lista ? R.drawable.i_pausa : R.drawable.i_tocar;
            if (i != icono) { icono = i; boton.setImageResource(i); boton.setContentDescription((suena ? "Pausar " : mia && !lista ? "Cancelar " : "Reproducir ") + titulo); }
            if (getKeepScreenOn() != suena) setKeepScreenOn(suena);
            if (barra.isEnabled() != lista) barra.setEnabled(lista);
            int total = lista ? Math.max(0, p.getDuration()) : 0;
            if (!arrastra) { barra.setMax(Math.max(1, total)); barra.setProgress(lista ? p.getCurrentPosition() : 0); }
            String t = lista ? reloj(arrastra ? barra.getProgress() : p.getCurrentPosition()) + " / " + reloj(total) : mia ? "Preparando…" : tamano;
            if (!t.contentEquals(tiempo.getText())) tiempo.setText(t);
        }
    }
}
