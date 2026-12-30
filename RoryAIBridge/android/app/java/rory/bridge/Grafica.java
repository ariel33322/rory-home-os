package rory.bridge;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;
import org.json.JSONArray;

/** Temperaturas de la última hora: una línea por columna de los datos. Lo más reciente, a la derecha. */
final class Grafica extends View {
    private static final int HORA = 3600;
    private final Ui u;
    private final JSONArray puntos;
    private final int[] colores;
    private final int cada;
    private final Paint linea = new Paint(Paint.ANTI_ALIAS_FLAG), letra = new Paint(Paint.ANTI_ALIAS_FLAG);

    Grafica(Ui u, JSONArray puntos, int cada, int... colores) {
        super(u.c);
        this.u = u; this.puntos = puntos; this.cada = cada; this.colores = colores;
        letra.setColor(Ui.TENUE); letra.setTextSize(u.c.getResources().getDisplayMetrics().scaledDensity * 11);
        setMinimumHeight(u.dp(150));
    }

    @Override protected void onMeasure(int a, int h) { setMeasuredDimension(MeasureSpec.getSize(a), u.dp(150)); }

    @Override protected void onDraw(Canvas c) {
        int min = 40, max = 80;
        for (int i = 0; i < puntos.length(); i++) for (int k = 1; k <= colores.length; k++) if (!puntos.optJSONArray(i).isNull(k)) {
            int v = puntos.optJSONArray(i).optInt(k);
            min = Math.min(min, v / 10 * 10); max = Math.max(max, (v + 9) / 10 * 10);
        }
        float izq = letra.measureText("100°") + u.dp(6), der = getWidth() - u.dp(2), arriba = u.dp(8), abajo = getHeight() - u.dp(20);
        linea.setStyle(Paint.Style.STROKE); linea.setStrokeWidth(u.dp(1)); linea.setColor(Ui.BORDE);
        for (int g = min; g <= max; g += 20) {
            float y = abajo - (abajo - arriba) * (g - min) / (max - min);
            c.drawLine(izq, y, der, y, linea);
            c.drawText(g + "°", 0, y + letra.getTextSize() / 3, letra);
        }
        c.drawText("hace 1 h", izq, getHeight() - u.dp(3), letra);
        c.drawText("ahora", der - letra.measureText("ahora"), getHeight() - u.dp(3), letra);
        if (puntos.length() == 0) return;
        long fin = puntos.optJSONArray(puntos.length() - 1).optLong(0);
        linea.setStrokeWidth(u.dp(2)); linea.setStrokeCap(Paint.Cap.ROUND); linea.setStrokeJoin(Paint.Join.ROUND);
        for (int k = 1; k <= colores.length; k++) {
            Path p = new Path();
            long antes = Long.MIN_VALUE / 2;
            for (int i = 0; i < puntos.length(); i++) {
                JSONArray d = puntos.optJSONArray(i);
                long t = d.optLong(0);
                if (d.isNull(k) || fin - t > HORA) continue;
                float x = der - (der - izq) * (fin - t) / HORA, y = abajo - (abajo - arriba) * (d.optInt(k) - min) / (max - min);
                if (t - antes > cada * 3L) { p.moveTo(x, y); p.lineTo(x, y); } else p.lineTo(x, y);      // un hueco (PC suspendida) no se une
                antes = t;
            }
            linea.setColor(colores[k - 1]);
            c.drawPath(p, linea);
        }
    }
}
