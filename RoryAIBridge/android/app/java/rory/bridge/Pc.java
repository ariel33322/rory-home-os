package rory.bridge;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Una computadora vinculada y lo último que se supo de ella. */
final class Pc {
    enum Enlace { CONECTANDO, EN_LINEA, SIN_RED, SIN_RESPUESTA, PUENTE_DETENIDO, IDENTIDAD, REVOCADA, ERROR, DESCONECTADA }

    String id, url, pin, alias, dispositivo, token;
    long next = -1, visto;                       // next -1: todavía sin historial
    JSONObject estado = new JSONObject();        // última instantánea, sin eventos
    JSONArray eventos = new JSONArray();         // los últimos 200
    JSONArray salida = new JSONArray();          // instrucciones enviadas sin confirmación de la PC
    volatile boolean pausada, callada;           // desconectada a mano; callada: al volver no se avisa de lo atrasado
    volatile Enlace enlace = Enlace.CONECTANDO;
    volatile String detalle = "";

    JSONObject json() throws JSONException {
        return new JSONObject().put("id", id).put("url", url).put("pin", pin).put("alias", alias).put("dispositivo", dispositivo).put("token", token)
                .put("next", next).put("visto", visto).put("estado", estado).put("eventos", eventos).put("salida", salida).put("revocada", enlace == Enlace.REVOCADA).put("pausada", pausada);
    }

    static Pc de(JSONObject j) throws JSONException {
        Pc p = new Pc();
        p.id = j.getString("id"); p.url = j.getString("url"); p.pin = j.getString("pin"); p.alias = j.getString("alias");
        p.dispositivo = j.getString("dispositivo"); p.token = j.getString("token"); p.next = j.getLong("next"); p.visto = j.getLong("visto");
        p.estado = j.getJSONObject("estado"); p.eventos = j.getJSONArray("eventos"); p.salida = j.getJSONArray("salida");
        for (int i = 0; i < p.salida.length(); i++) if (!p.salida.getJSONObject(i).has("error")) p.salida.getJSONObject(i).put("error", "La app se cerró durante el envío.").put("incierto", true);
        p.pausada = p.callada = j.optBoolean("pausada");
        if (j.optBoolean("revocada")) p.enlace = Enlace.REVOCADA;
        else if (p.pausada) p.enlace = Enlace.DESCONECTADA;
        return p;
    }

    boolean enLinea() { return enlace == Enlace.EN_LINEA; }
    JSONArray lista(String k) { JSONArray a = estado.optJSONArray(k); return a == null ? new JSONArray() : a; }

    /** Funciones que anuncia el puente. */
    boolean tiene(String f) { JSONArray a = lista("features"); for (int i = 0; i < a.length(); i++) if (f.equals(a.optString(i))) return true; return false; }

    String proyecto(String id) {
        JSONArray a = lista("projects");
        for (int i = 0; i < a.length(); i++) if (id.equals(a.optJSONObject(i).optString("id"))) { String n = a.optJSONObject(i).optString("name", id); return n.equals(id) ? Textos.nombre(id) : n; }
        return Textos.nombre(id);
    }

    /** Solo afirma lo que el teléfono puede comprobar. */
    String textoEnlace() {
        switch (enlace) {
            case EN_LINEA: return "En línea";
            case DESCONECTADA: return "Desconectada por ti. La PC sigue con lo suyo";
            case SIN_RED: return "El teléfono no tiene red";
            case SIN_RESPUESTA: return "Sin respuesta: apagada, suspendida o fuera de esta red";
            case PUENTE_DETENIDO: return "La computadora responde, pero el puente está detenido o no contesta";
            case IDENTIDAD: return "La identidad no coincide con la vinculada. No se envió nada";
            case REVOCADA: return "Vínculo revocado en la computadora";
            case ERROR: return detalle.isEmpty() ? "Error de conexión" : detalle;
            default: return "Conectando…";
        }
    }
}
