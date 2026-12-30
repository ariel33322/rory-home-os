package rory.bridge;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Outline;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.drawable.Drawable;

/** Rectángulo con las esquinas cortadas, la forma de toda la interfaz. */
final class Corte extends Drawable {
    private final Paint relleno = new Paint(Paint.ANTI_ALIAS_FLAG), linea = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path p = new Path();
    private final float[] c;
    private final boolean conLinea;

    /** Cortes en píxeles: arriba izquierda, arriba derecha, abajo derecha, abajo izquierda. borde 0 = sin línea. */
    Corte(int color, int borde, float grosor, float... cortes) {
        c = cortes.length == 1 ? new float[] {cortes[0], cortes[0], cortes[0], cortes[0]} : cortes;
        relleno.setColor(color);
        conLinea = borde != 0;
        linea.setColor(borde); linea.setStyle(Paint.Style.STROKE); linea.setStrokeWidth(grosor);
    }

    @Override protected void onBoundsChange(Rect b) {
        float m = conLinea ? linea.getStrokeWidth() / 2 : 0, x = b.left + m, y = b.top + m, z = b.right - m, w = b.bottom - m, t = Math.min(z - x, w - y) / 2;
        float i = Math.min(c[0], t), j = Math.min(c[1], t), k = Math.min(c[2], t), n = Math.min(c[3], t);
        p.reset();
        p.moveTo(x + i, y); p.lineTo(z - j, y); p.lineTo(z, y + j); p.lineTo(z, w - k); p.lineTo(z - k, w); p.lineTo(x + n, w); p.lineTo(x, w - n); p.lineTo(x, y + i);
        p.close();
    }

    @Override public void draw(Canvas l) { l.drawPath(p, relleno); if (conLinea) l.drawPath(p, linea); }
    @Override public void getOutline(Outline o) { o.setEmpty(); }
    @Override public void setAlpha(int a) { }
    @Override public void setColorFilter(ColorFilter f) { }
    @Override public int getOpacity() { return PixelFormat.TRANSLUCENT; }
}
