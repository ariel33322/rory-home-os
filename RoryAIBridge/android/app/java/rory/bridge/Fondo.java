package rory.bridge;

import android.content.res.Resources;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.RadialGradient;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.drawable.Drawable;

/** Fondo gótico carmesí: resplandor, filigrana y rosa de los demás proyectos Rory, tenues para que el texto se lea. */
final class Fondo extends Drawable {
    private final Paint base = new Paint(), luz = new Paint(), tenue = new Paint(Paint.FILTER_BITMAP_FLAG), flor = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Bitmap rosa, filigrana;
    private final float d;

    Fondo(Resources r) {
        rosa = BitmapFactory.decodeResource(r, R.drawable.g_rosa);
        filigrana = BitmapFactory.decodeResource(r, R.drawable.g_filigrana);
        d = r.getDisplayMetrics().density;
        tenue.setAlpha(46); flor.setAlpha(82);
    }

    @Override protected void onBoundsChange(Rect b) {
        base.setShader(new LinearGradient(0, b.top, 0, b.bottom, new int[] {0xFF22060F, 0xFF10040A, 0xFF1A050D}, new float[] {0, .55f, 1}, Shader.TileMode.CLAMP));
        luz.setShader(new RadialGradient(b.exactCenterX(), b.top, Math.max(1, b.width() * .95f), 0x66A3122E, 0x00A3122E, Shader.TileMode.CLAMP));
    }

    @Override public void draw(Canvas c) {
        Rect b = getBounds();
        c.drawRect(b, base); c.drawRect(b, luz);
        float h = 300 * d, w = h * filigrana.getWidth() / filigrana.getHeight(), y = b.top + b.height() * .42f, lado = 250 * d;
        c.drawBitmap(filigrana, null, new RectF(b.left - 6 * d, y - h / 2, b.left - 6 * d + w, y + h / 2), tenue);
        c.save(); c.scale(-1, 1, b.exactCenterX(), 0);
        c.drawBitmap(filigrana, null, new RectF(b.left - 6 * d, y - h / 2, b.left - 6 * d + w, y + h / 2), tenue);
        c.restore();
        c.drawBitmap(rosa, null, new RectF(b.left - lado * .3f, b.bottom - lado * .95f, b.left + lado * .7f, b.bottom + lado * .05f), flor);
    }

    @Override public void setAlpha(int a) { }
    @Override public void setColorFilter(ColorFilter f) { }
    @Override public int getOpacity() { return PixelFormat.OPAQUE; }
}
