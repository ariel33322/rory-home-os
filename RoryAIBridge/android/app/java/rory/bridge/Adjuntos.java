package rory.bridge;

import android.content.Context;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.util.LruCache;
import android.widget.ImageView;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Fotos, videos, audios y documentos del chat: copia lo elegido, enseña miniaturas y abre lo recibido. */
final class Adjuntos {
    static final long MAXIMO = 100L << 20;
    static final int CUANTOS = 5;
    static final ExecutorService hilo = Executors.newFixedThreadPool(2);
    private static final Handler ui = new Handler(Looper.getMainLooper());
    private static final LruCache<String, Bitmap> minis = new LruCache<String, Bitmap>(24 << 20) {
        @Override protected int sizeOf(String k, Bitmap b) { return b.getByteCount(); }
    };

    /** «salientes» no es caché: guarda lo que aún no confirma la PC. */
    static File carpeta(Context c, String nombre) {
        File f = new File(nombre.equals("salientes") ? c.getFilesDir() : c.getCacheDir(), nombre);
        f.mkdirs();
        return f;
    }

    static File saliente(Context c, String id) { return new File(carpeta(c, "salientes"), id); }

    static String tamano(long n) { return n < 1000 ? n + " B" : n < 1000000 ? n / 1000 + " kB" : String.format(java.util.Locale.ROOT, "%.1f MB", n / 1e6); }

    static String tipo(JSONObject f) { String k = f.optString("kind"), m = f.optString("mime"); return !k.isEmpty() ? k : m.startsWith("image/") ? "image" : m.startsWith("video/") ? "video" : m.startsWith("audio/") ? "audio" : "document"; }

    /** Muchas apps entregan un audio sin decir que lo es: manda la extensión, igual que en la PC (files.AUDIO). */
    private static String sonido(String nombre) {
        switch (nombre.substring(nombre.lastIndexOf('.') + 1).toLowerCase(java.util.Locale.ROOT)) {
            case "mp3": return "audio/mpeg";
            case "wav": return "audio/wav";
            case "ogg": case "oga": case "opus": return "audio/ogg";
            case "m4a": return "audio/mp4";
            case "aac": return "audio/aac";
            case "flac": return "audio/flac";
            case "amr": return "audio/amr";
            default: return null;
        }
    }

    /** Copia lo elegido para poder reintentar el envío aunque el original cambie. El mensaje de error se enseña tal cual. */
    static JSONObject copiar(Context c, Uri u) throws IOException, JSONException {
        String nombre = "archivo", mime = c.getContentResolver().getType(u);
        try (Cursor q = c.getContentResolver().query(u, new String[] {OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (q != null && q.moveToFirst() && q.getString(0) != null) nombre = q.getString(0);
        } catch (RuntimeException e) { /* se queda el nombre genérico */ }
        if (mime == null) mime = "application/octet-stream";
        if (sonido(nombre) != null) mime = sonido(nombre);
        String id = UUID.randomUUID().toString();
        File f = saliente(c, id);
        try {
            if (mime.matches("image/hei[cf].*") && Build.VERSION.SDK_INT >= 28) {      // la PC recibe un formato que cualquier programa abre
                Bitmap b = android.graphics.ImageDecoder.decodeBitmap(android.graphics.ImageDecoder.createSource(c.getContentResolver(), u), (d, i, s) -> d.setAllocator(android.graphics.ImageDecoder.ALLOCATOR_SOFTWARE));
                try (OutputStream o = new FileOutputStream(f)) { b.compress(Bitmap.CompressFormat.JPEG, 90, o); }
                mime = "image/jpeg"; nombre = nombre.replaceAll("\\.[^.]*$", "") + ".jpg";
            } else try (InputStream in = c.getContentResolver().openInputStream(u); OutputStream o = new FileOutputStream(f)) {
                if (in == null) throw new IOException("No se pudo leer " + nombre);
                byte[] b = new byte[65536];
                long total = 0;
                for (int n; (n = in.read(b)) > 0; o.write(b, 0, n)) if ((total += n) > MAXIMO) throw new IOException(nombre + " supera los 100 MB");
            }
            if (f.length() == 0) throw new IOException(nombre + " está vacío");
        } catch (IOException | RuntimeException e) {
            f.delete();
            throw e instanceof IOException && e.getMessage() != null && e.getMessage().startsWith(nombre) ? (IOException) e : new IOException("No se pudo leer " + nombre);
        }
        return new JSONObject().put("id", id).put("name", nombre).put("mime", mime).put("size", f.length()).put("subido", false);
    }

    static void borrar(Context c, JSONArray a) { for (int i = 0; a != null && i < a.length(); i++) saliente(c, a.optJSONObject(i).optString("id")).delete(); }

    /** Quita copias que ya no pertenecen a ningún borrador ni envío pendiente. */
    static void limpiar(Context c, String enUso) {
        File[] a = carpeta(c, "salientes").listFiles();
        if (a != null) for (File f : a) if (!enUso.contains(f.getName())) f.delete();
        for (String n : new String[] {"camara", "voz"}) {
            a = carpeta(c, n).listFiles();
            if (a != null) for (File f : a) f.delete();
        }
    }

    static Bitmap leer(File f, int lado) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(f.getPath(), o);
        o.inSampleSize = 1;
        while (Math.max(o.outWidth, o.outHeight) / (o.inSampleSize * 2) >= lado) o.inSampleSize *= 2;
        o.inJustDecodeBounds = false;
        Bitmap b = BitmapFactory.decodeFile(f.getPath(), o);
        if (b == null) return null;
        int giro = 0;
        try { giro = new android.media.ExifInterface(f.getPath()).getAttributeInt(android.media.ExifInterface.TAG_ORIENTATION, 1); } catch (IOException e) { /* sin giro */ }
        giro = giro == 6 ? 90 : giro == 3 ? 180 : giro == 8 ? 270 : 0;
        if (giro == 0) return b;
        android.graphics.Matrix m = new android.graphics.Matrix();
        m.postRotate(giro);
        return Bitmap.createBitmap(b, 0, 0, b.getWidth(), b.getHeight(), m, true);
    }

    /** Miniatura de una foto o un video: del propio teléfono si aún está, o la vista previa de la PC. */
    static void miniatura(ImageView v, Pc x, JSONObject f) {
        String id = f.optString("id");
        v.setTag(id);
        Bitmap ya = minis.get(id);
        if (ya != null) { v.setImageBitmap(ya); return; }
        Context c = v.getContext().getApplicationContext();
        hilo.execute(() -> {
            Bitmap b = null;
            try {
                File s = saliente(c, id), p = new File(carpeta(c, "previas"), id);
                if (s.exists()) b = tipo(f).equals("video") ? cuadro(s) : leer(s, 640);
                else {
                    if (!p.exists()) Api.bajar(x, f.has("ruta") ? f.optString("ruta") + "&preview=1" : "/v1/files/" + id + "?preview=1", p);
                    b = leer(p, 640);
                }
            } catch (IOException | RuntimeException e) { /* queda el hueco con su nombre */ }
            Bitmap r = b;
            if (r == null) return;
            minis.put(id, r);
            ui.post(() -> { if (id.equals(v.getTag())) v.setImageBitmap(r); });
        });
    }

    private static Bitmap cuadro(File f) throws IOException {
        android.media.MediaMetadataRetriever m = new android.media.MediaMetadataRetriever();
        try { m.setDataSource(f.getPath()); return m.getFrameAtTime(-1); } finally { m.release(); }
    }

    interface Listo { void con(File f, String error); }

    /** Trae el archivo completo una sola vez y lo deja en la caché. */
    static void traer(Context c, Pc x, JSONObject f, Listo l) {
        hilo.execute(() -> {
            File d = new File(carpeta(c, "abiertos"), f.optString("id"));
            String error = null;
            try { if (!d.exists()) Api.bajar(x, f.optString("ruta", "/v1/files/" + f.optString("id")), d); } catch (IOException e) { error = Red.causa(e); }
            String m = error;
            ui.post(() -> l.con(d, m));
        });
    }
}
