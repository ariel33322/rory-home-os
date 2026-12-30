package rory.bridge;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Locale;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONException;
import org.json.JSONObject;

/** Cliente de shared/API.md. Solo habla con direcciones de la red local y solo con el certificado cuya huella venía en el QR. */
final class Api {
    static final int MAXIMO = 4 << 20;

    /** Error que contestó el coordinador. */
    static class Rechazo extends IOException {
        final int codigo;
        Rechazo(int codigo, String m) { super(m); this.codigo = codigo; }
    }

    static class Identidad extends CertificateException {
        Identidad() { super("La identidad de la computadora no coincide con la del QR"); }
    }

    /** Devuelve la dirección normalizada o lanza IllegalArgumentException. */
    static String validar(String url) {
        URI u;
        try { u = URI.create(url); } catch (RuntimeException e) { throw new IllegalArgumentException("La dirección del QR no es válida"); }
        String h = u.getHost();
        if (!"https".equals(u.getScheme()) || h == null || u.getUserInfo() != null || u.getQuery() != null || u.getFragment() != null
                || !(u.getPath() == null || u.getPath().isEmpty() || u.getPath().equals("/")) || u.getPort() < 1 || u.getPort() > 65535)
            throw new IllegalArgumentException("La dirección del QR no es válida");
        if (!local(h)) throw new IllegalArgumentException("El QR apunta fuera de la red local. No se envió nada.");
        return "https://" + h + ":" + u.getPort();
    }

    static boolean local(String h) {
        String[] p = h.split("\\.", -1);
        if (p.length != 4) return false;
        int[] n = new int[4];
        for (int i = 0; i < 4; i++) {
            if (!p[i].matches("0|[1-9][0-9]{0,2}")) return false;
            n[i] = Integer.parseInt(p[i]);
            if (n[i] > 255) return false;
        }
        return n[0] == 10 || n[0] == 127 || n[0] == 192 && n[1] == 168 || n[0] == 172 && n[1] >= 16 && n[1] <= 31;
    }

    static String huella(byte[] der) throws Exception {
        StringBuilder s = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(der)) s.append(String.format(Locale.ROOT, "%02x", b));
        return s.toString();
    }

    private static SSLContext fijado(String pin) throws Exception {
        X509TrustManager t = new X509TrustManager() {
            @Override public void checkClientTrusted(X509Certificate[] c, String a) throws CertificateException { throw new CertificateException(); }
            @Override public void checkServerTrusted(X509Certificate[] c, String a) throws CertificateException {
                try {
                    if (c.length > 0 && MessageDigest.isEqual(huella(c[0].getEncoded()).getBytes(StandardCharsets.US_ASCII), pin.getBytes(StandardCharsets.US_ASCII))) return;
                } catch (Exception e) { /* se trata como identidad distinta */ }
                throw new Identidad();
            }
            @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }
        };
        SSLContext s = SSLContext.getInstance("TLS");
        s.init(null, new TrustManager[] {t}, null);
        return s;
    }

    /** Conexión con la huella ya fijada. token null solo al vincular. */
    private static HttpsURLConnection abrir(String url, String pin, String pc, String token, String ruta, int esperaMs) throws IOException {
        if (!pin.matches("[0-9a-f]{64}")) throw new IOException("Huella no válida");
        HttpsURLConnection h = (HttpsURLConnection) new URL(validar(url) + ruta).openConnection(java.net.Proxy.NO_PROXY);
        try { h.setSSLSocketFactory(fijado(pin).getSocketFactory()); } catch (Exception e) { throw new IOException("TLS no disponible", e); }
        h.setHostnameVerifier((a, b) -> true);      // la identidad es la huella exacta del certificado, no el nombre
        h.setInstanceFollowRedirects(false);
        h.setUseCaches(false);
        h.setConnectTimeout(5000);
        h.setReadTimeout(esperaMs);
        h.setRequestProperty("Accept", "application/json");
        if (token != null) {
            h.setRequestProperty("Authorization", "Bearer " + token);
            h.setRequestProperty("X-Rory-PC", pc);
        }
        return h;
    }

    private static void exigir200(HttpsURLConnection h) throws IOException {
        int c = h.getResponseCode();
        if (c == 200) return;
        InputStream in = c < 400 ? h.getInputStream() : h.getErrorStream();
        String t = in == null ? "" : leer(in), m = "El puente respondió con el error " + c;
        try { m = new JSONObject(t).optString("message", m); } catch (JSONException e) { /* se queda el mensaje genérico */ }
        throw new Rechazo(c, m);
    }

    private static JSONObject respuesta(HttpsURLConnection h) throws IOException {
        exigir200(h);
        try { return new JSONObject(leer(h.getInputStream())); } catch (JSONException e) { throw new IOException("Respuesta ilegible del puente"); }
    }

    /** cuerpo null = GET. */
    static JSONObject pedir(String url, String pin, String pc, String token, String ruta, JSONObject cuerpo, int esperaMs) throws IOException {
        HttpsURLConnection h = abrir(url, pin, pc, token, ruta, esperaMs);
        try {
            if (cuerpo != null) {
                byte[] b = cuerpo.toString().getBytes(StandardCharsets.UTF_8);
                h.setRequestMethod("POST");
                h.setDoOutput(true);
                h.setRequestProperty("Content-Type", "application/json");
                h.setFixedLengthStreamingMode(b.length);
                h.getOutputStream().write(b);
            }
            return respuesta(h);
        } finally {
            h.disconnect();
        }
    }

    /** Sube un archivo. La espera larga cubre la conversión de un video en la PC. */
    static JSONObject subir(Pc x, JSONObject f, File origen) throws IOException {
        return subir(x, f, origen, "/v1/files");
    }

    static JSONObject subir(Pc x, JSONObject f, File origen, String ruta) throws IOException {
        HttpsURLConnection h = abrir(x.url, x.pin, x.id, x.token, ruta + "?id=" + f.optString("id") + "&name=" + java.net.URLEncoder.encode(f.optString("name"), "UTF-8"), 300000);
        try (InputStream in = new java.io.FileInputStream(origen)) {
            h.setRequestMethod("POST");
            h.setDoOutput(true);
            h.setRequestProperty("Content-Type", f.optString("mime"));
            h.setFixedLengthStreamingMode(origen.length());
            java.io.OutputStream o = h.getOutputStream();
            byte[] b = new byte[65536];
            for (int n; (n = in.read(b)) > 0; ) o.write(b, 0, n);
            return respuesta(h);
        } finally {
            h.disconnect();
        }
    }

    /** Descarga a un archivo que solo aparece si llegó entero. */
    static void bajar(Pc x, String ruta, File destino) throws IOException { bajar(x, ruta, destino, 30000); }

    static void bajar(Pc x, String ruta, File destino, int esperaMs) throws IOException {
        HttpsURLConnection h = abrir(x.url, x.pin, x.id, x.token, ruta, esperaMs);
        File t = File.createTempFile("baja", null, destino.getParentFile());
        try {
            exigir200(h);
            long total = 0, falta = h.getContentLengthLong();
            try (InputStream in = h.getInputStream(); java.io.OutputStream o = new java.io.FileOutputStream(t)) {
                byte[] b = new byte[65536];
                for (int n; (n = in.read(b)) > 0; o.write(b, 0, n)) if ((total += n) > Adjuntos.MAXIMO) throw new IOException("Archivo demasiado grande");
            }
            if (total != falta || !t.renameTo(destino)) throw new IOException("La descarga se cortó");
        } finally {
            t.delete();
            h.disconnect();
        }
    }

    private static String leer(InputStream in) throws IOException {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        byte[] b = new byte[16384];
        for (int n; (n = in.read(b)) > 0; ) {
            o.write(b, 0, n);
            if (o.size() > MAXIMO) throw new IOException("Respuesta demasiado grande");
        }
        return new String(o.toByteArray(), StandardCharsets.UTF_8);
    }
}
