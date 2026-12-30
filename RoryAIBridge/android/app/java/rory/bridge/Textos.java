package rory.bridge;

import java.text.SimpleDateFormat;
import java.util.Arrays;
import java.util.Date;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

/** Traducción de los estados del contrato. Lo desconocido se muestra tal cual, nunca como éxito. */
final class Textos {
    static final Set<String> finales = new HashSet<>(Arrays.asList("completed", "failed", "rejected", "uncertain", "cancelled"));

    static String agente(String id) { return "codex".equals(id) ? "Codex" : "claude".equals(id) ? "Claude" : "antigravity".equals(id) ? "Antigravity" : "rory".equals(id) ? "Rory" : id; }

    /** «Codex, Claude y Antigravity» */
    static String juntas(java.util.List<String> ias) {
        StringBuilder r = new StringBuilder();
        for (int i = 0; i < ias.size(); i++) r.append(i == 0 ? "" : i == ias.size() - 1 ? " y " : ", ").append(agente(ias.get(i)));
        return r.toString();
    }

    static int color(String id) { return "codex".equals(id) ? Ui.CODEX : "claude".equals(id) ? Ui.CLAUDE : "antigravity".equals(id) ? Ui.ANTIGRAVITY : "rory".equals(id) ? Ui.RORY : Ui.TENUE; }

    private static final java.util.regex.Pattern ARROBA = java.util.regex.Pattern.compile("(?:^|(?<=[\\s(\\[{,;:.¿?¡!/]))@(codex|claude|antigravity|rory|todos|todas)(?![\\p{L}\\p{N}_@-]|\\.[\\p{L}\\p{N}_])", java.util.regex.Pattern.CASE_INSENSITIVE);
    private static final java.util.regex.Pattern CITADO = java.util.regex.Pattern.compile("```.*?(?:```|\\z)|`[^`\\n]*`|^[ \\t]*>.*?$|«[^»]*»|“[^”]*”|\"[^\"\\n]*\"", java.util.regex.Pattern.DOTALL | java.util.regex.Pattern.MULTILINE);

    /** Las IA llamadas con @, en orden y sin repetir. Vacío: todo el grupo. Un nombre sin @ no filtra. Misma regla que el puente, que es quien decide. */
    static java.util.List<String> para(String t) {
        java.util.List<String> r = new java.util.ArrayList<>();
        java.util.regex.Matcher m = ARROBA.matcher(CITADO.matcher(t).replaceAll(" "));
        while (m.find()) {
            String i = m.group(1).toLowerCase(java.util.Locale.ROOT);
            if (i.startsWith("tod")) return new java.util.ArrayList<>();
            if (!r.contains(i)) r.add(i);
        }
        return r;
    }

    /** Negritas, código, títulos y viñetas de una respuesta. */
    static CharSequence rico(String t) {
        android.text.SpannableStringBuilder s = new android.text.SpannableStringBuilder(t.replaceAll("(?m)^(\\s*)[-*] ", "$1• "));
        marca(s, "(?m)^(#{1,6} )(.+)()$", false);
        marca(s, "(`)([^`\\n]+)(`)", true);
        marca(s, "(\\*\\*)(\\S(?:.*?\\S)?)(\\*\\*)", false);
        return s;
    }

    private static void marca(android.text.SpannableStringBuilder s, String patron, boolean codigo) {
        java.util.regex.Pattern p = java.util.regex.Pattern.compile(patron);
        java.util.regex.Matcher m = p.matcher(s.toString());
        for (int i = 0; m.find(i); m = p.matcher(s.toString())) {
            int a = m.start(), b = m.end(2) - m.end(1) + a;
            if (!codigo && s.getSpans(m.start(), m.end(), android.text.style.TypefaceSpan.class).length > 0 && s.getSpanStart(s.getSpans(m.start(), m.end(), android.text.style.TypefaceSpan.class)[0]) < m.start()) { i = m.end(); continue; }
            s.delete(m.start(3), m.end(3)); s.delete(m.start(1), m.end(1));
            s.setSpan(codigo ? new android.text.style.TypefaceSpan("monospace") : new android.text.style.StyleSpan(android.graphics.Typeface.BOLD), a, b, 0);
            if (codigo) s.setSpan(new android.text.style.ForegroundColorSpan(0xFFFFB3BF), a, b, 0);
            i = b;
        }
    }

    /** El texto de un mensaje o, si solo lleva archivos, sus nombres. */
    static String contenido(org.json.JSONObject t) {
        org.json.JSONArray a = t.optJSONArray("attachments");
        StringBuilder b = new StringBuilder(t.optString("text"));
        for (int i = 0; a != null && i < a.length(); i++) b.append(b.length() == 0 ? "" : "\n").append("📎 ").append(a.optJSONObject(i).optString("name"));
        return b.toString();
    }

    static String tarea(String s) {
        switch (s) {
            case "queued": return "En cola";
            case "starting": return "Iniciando";
            case "running": return "Trabajando";
            case "awaiting_approval": return "Espera tu autorización";
            case "rejected": return "Rechazada";
            case "completed": return "Terminada";
            case "failed": return "Falló";
            case "uncertain": return "Resultado incierto";
            case "cancelled": return "Cancelada";
            default: return s;
        }
    }

    static int colorTarea(String s) {
        switch (s) {
            case "completed": return Ui.VERDE;
            case "failed": return Ui.ROJO;
            case "rejected": case "uncertain": case "awaiting_approval": return Ui.AMBAR;
            case "queued": case "starting": case "running": return Ui.MORADO;
            default: return Ui.TENUE;
        }
    }

    static String estadoAgente(String s) {
        switch (s) {
            case "ready": return "Lista";
            case "busy": return "Trabajando";
            case "waiting": return "Espera tu permiso";
            case "disabled": return "Desactivada";
            case "unavailable": return "No disponible";
            default: return s;
        }
    }

    static int colorAgente(String s) { return "ready".equals(s) ? Ui.VERDE : "busy".equals(s) ? Ui.MORADO : "waiting".equals(s) ? Ui.AMBAR : "unavailable".equals(s) ? Ui.ROJO : Ui.TENUE; }

    static String permiso(String s) {
        switch (s) {
            case "pending": return "Pendiente";
            case "submitted": return "Autorizada";
            case "approved": return "Aceptada";
            case "rejected": return "Rechazada";
            case "expired": return "Caducada";
            default: return s;
        }
    }

    /** Decisión y, si la PC ya lo dijo, qué pasó después. */
    static String resultado(org.json.JSONObject a) {
        String s = a.optString("status"), r = a.optString("result");
        if (s.equals("pending")) return "Caducó. No se ha autorizado nada.";
        if (r.equals("done")) return "Autorizada y hecha";
        if (r.equals("failed")) return "Autorizada, pero falló";
        return s.equals("rejected") ? "Rechazada. No se ejecutó" : s.equals("expired") ? "Caducó. No se ejecutó" : permiso(s);
    }

    static int colorResultado(org.json.JSONObject a) { return a.optString("result").equals("done") || a.optString("status").equals("submitted") && a.optString("result").isEmpty() ? Ui.VERDE : a.optString("result").equals("failed") ? Ui.ROJO : Ui.AMBAR; }

    static String cambio(String s) { return s.equals("create") ? "Crear" : s.equals("modify") ? "Modificar" : s.equals("delete") ? "Borrar" : s; }

    static String cambioPasado(String s) { return s.equals("create") ? "Creado" : s.equals("modify") ? "Modificado" : s.equals("delete") ? "Borrado" : s; }

    static String nivel(int n) {
        switch (n) {
            case 1: return "Pregunta todo";
            case 2: return "Solo lo sencillo";
            case 3: return "Editar archivos";
            case 4: return "Trabajo normal";
            case 5: return "Sin preguntar nada";
            default: return "Solo lo sencillo";
        }
    }

    static String nivelDetalle(int n) {
        switch (n) {
            case 1: return "Solo leen sin preguntar. Cada cambio, cada orden y hasta abrir un programa espera tu permiso.";
            case 2: return "Sin preguntar: abrir o cerrar un programa que nombraste, la música y mirar. Cada cambio de archivos y las demás órdenes preguntan.";
            case 3: return "Además crean y modifican archivos de tus proyectos, guardando antes una copia. Preguntan para borrar, tocar archivos ocultos y ejecutar órdenes.";
            case 4: return "Además ejecutan órdenes corrientes en tus proyectos. Preguntan si ven que borran, instalan, usan internet, piden administrador, tocan servicios o claves, o salen de tus proyectos.";
            case 5: return "Hacen cualquier cosa sin tu permiso: borrar, instalar, usar internet y cambiar cualquier archivo tuyo.";
            default: return nivelDetalle(2);
        }
    }

    static String duracion(long seg) {
        if (seg < 0) seg = 0;
        return seg < 60 ? seg + " s" : (seg / 60) + " min";
    }

    static String cuota(org.json.JSONObject q) {
        if (q == null) return "";
        String t = q.optString("text");
        if (t.isEmpty()) return "";
        if (!q.isNull("percent")) {
            java.util.regex.Matcher m = java.util.regex.Pattern.compile("(\\d+) %(?: disponible)?").matcher(t);
            StringBuffer used = new StringBuffer("Usado · ");
            while (m.find()) m.appendReplacement(used, (100 - Integer.parseInt(m.group(1))) + " %");
            t = m.appendTail(used).toString();
        }
        StringBuilder b = new StringBuilder(t);
        long r = q.optLong("reset"), u = q.optLong("updated");
        if (r > System.currentTimeMillis() / 1000) b.append(" · renueva ").append(corta(r));
        if (u > 0) b.append(" · vista ").append(corta(u));
        return b.toString();
    }

    /** Colorea las líneas añadidas y quitadas, sin alterar el texto. */
    static CharSequence diferencias(String d) {
        android.text.SpannableString s = new android.text.SpannableString(d);
        for (int i = 0; i < d.length(); ) {
            int j = d.indexOf('\n', i); if (j < 0) j = d.length();
            char c = i < d.length() ? d.charAt(i) : ' ';
            if ((c == '+' || c == '-') && j > i) s.setSpan(new android.text.style.ForegroundColorSpan(c == '+' ? Ui.VERDE : Ui.ROJO), i, j, 0);
            i = j + 1;
        }
        return s;
    }

    /** Muestra la acción completa; si termina en datos JSON, solo cambia los espacios para que se lea. */
    static String accion(String a) {
        int i = a.indexOf('{');
        if (i >= 0) try { return a.substring(0, i).trim() + "\n\n" + new org.json.JSONObject(a.substring(i)).toString(2).replace("\\/", "/"); } catch (org.json.JSONException e) { /* se muestra tal cual */ }
        return a;
    }

    static String hora(long segundos) {
        if (segundos <= 0) return "";
        Date d = new Date(segundos * 1000);
        SimpleDateFormat dia = new SimpleDateFormat("yyyyMMdd", Locale.ROOT);
        Locale es = new Locale("es");
        return new SimpleDateFormat(dia.format(d).equals(dia.format(new Date())) ? "HH:mm" : "d MMM HH:mm", es).format(d);
    }

    static String reloj(long segundos) { return segundos <= 0 ? "" : new SimpleDateFormat("HH:mm", Locale.ROOT).format(new Date(segundos * 1000)); }

    static String dia(long segundos) {
        SimpleDateFormat f = new SimpleDateFormat("yyyyMMdd", Locale.ROOT);
        Date d = new Date(segundos * 1000);
        java.util.Calendar ayer = java.util.Calendar.getInstance();
        ayer.add(java.util.Calendar.DATE, -1);
        return f.format(d).equals(f.format(new Date())) ? "Hoy" : f.format(d).equals(f.format(ayer.getTime())) ? "Ayer" : new SimpleDateFormat("d 'de' MMMM", new Locale("es")).format(d);
    }

    /** Los identificadores no admiten espacios: «Rory-Thermal» se lee «Rory Thermal». */
    static String nombre(String id) { return id.replace('-', ' ').replace('_', ' ').trim(); }

    static int icono(String proyecto) {
        String p = proyecto.toLowerCase(Locale.ROOT);
        return p.contains("alexa") || p.contains("home") || p.contains("casa") ? R.drawable.i_casa : p.contains("iso") || p.matches(".*\\bos\\b.*") ? R.drawable.i_monitor : R.drawable.i_laptop;
    }

    /** Para la lista: hora si es de hoy, «Ayer», día de la semana o fecha. */
    static String corta(long segundos) {
        if (segundos <= 0) return "";
        String d = dia(segundos);
        if (d.equals("Hoy")) return reloj(segundos);
        if (d.equals("Ayer")) return d;
        String t = new SimpleDateFormat(System.currentTimeMillis() / 1000 - segundos < 6 * 86400 ? "EEE" : "d MMM", new Locale("es")).format(new Date(segundos * 1000)).replace(".", "");
        return t.substring(0, 1).toUpperCase(Locale.ROOT) + t.substring(1);
    }

    static String recorta(String t, int n) { t = t.replaceAll("\\s+", " ").trim(); return t.length() <= n ? t : t.substring(0, n - 1) + "…"; }
}
