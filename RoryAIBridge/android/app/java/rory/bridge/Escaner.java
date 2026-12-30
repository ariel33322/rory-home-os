package rory.bridge;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.hardware.Camera;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.LuminanceSource;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.util.Collections;
import java.util.List;
import java.util.function.Consumer;

/** Vista previa y lectura de QR en el propio teléfono. Las imágenes no se guardan ni salen de aquí. */
@SuppressWarnings("deprecation")      // la API sencilla de cámara basta para leer un QR y funciona desde Android 8
final class Escaner extends FrameLayout implements SurfaceHolder.Callback {
    private final Consumer<String> leido, fallo;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final SurfaceView vista;
    private HandlerThread hilo;
    private Handler lector;
    private Camera camara;
    private boolean hecho;
    private int ancho, alto;

    Escaner(Context c, Consumer<String> leido, Consumer<String> fallo) {
        super(c);
        this.leido = leido; this.fallo = fallo;
        vista = new SurfaceView(c);
        vista.getHolder().addCallback(this);
        addView(vista);
        addView(new View(c) {
            final Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
            @Override protected void onDraw(Canvas k) {
                float d = getResources().getDisplayMetrics().density, l = Math.min(getWidth(), getHeight()) * .68f, x = (getWidth() - l) / 2, y = (getHeight() - l) / 2;
                p.setStyle(Paint.Style.STROKE); p.setStrokeWidth(3 * d); p.setColor(Ui.ROSA);
                k.drawRoundRect(new RectF(x, y, x + l, y + l), 18 * d, 18 * d, p);
            }
        });
    }

    @Override protected void onLayout(boolean ch, int l, int t, int r, int b) {
        super.onLayout(ch, l, t, r, b);
        if (ancho == 0) return;
        // la imagen llena el recuadro sin deformarse
        float e = Math.max((r - l) / (float) alto, (b - t) / (float) ancho);
        int w = Math.round(alto * e), h = Math.round(ancho * e);
        vista.layout((r - l - w) / 2, (b - t - h) / 2, (r - l + w) / 2, (b - t + h) / 2);
    }

    @Override public void surfaceCreated(SurfaceHolder s) {
        try {
            int id = 0;
            Camera.CameraInfo info = new Camera.CameraInfo();
            for (int i = 0; i < Camera.getNumberOfCameras(); i++) { Camera.getCameraInfo(i, info); if (info.facing == Camera.CameraInfo.CAMERA_FACING_BACK) { id = i; break; } }
            Camera.getCameraInfo(id, info);
            camara = Camera.open(id);
            Camera.Parameters p = camara.getParameters();
            Camera.Size m = null;
            for (Camera.Size z : p.getSupportedPreviewSizes()) if (z.width <= 1920 && z.height >= 480 && (m == null || Math.abs(z.width - 1280) < Math.abs(m.width - 1280))) m = z;
            if (m != null) p.setPreviewSize(m.width, m.height);
            List<String> f = p.getSupportedFocusModes();
            if (f != null && f.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE)) p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            camara.setParameters(p);
            ancho = p.getPreviewSize().width; alto = p.getPreviewSize().height;
            int rot = ((WindowManager) getContext().getSystemService(Context.WINDOW_SERVICE)).getDefaultDisplay().getRotation();
            int g = rot == Surface.ROTATION_90 ? 90 : rot == Surface.ROTATION_180 ? 180 : rot == Surface.ROTATION_270 ? 270 : 0;
            camara.setDisplayOrientation((info.orientation - g + 360) % 360);
            camara.setPreviewDisplay(s);
            camara.startPreview();
            hilo = new HandlerThread("qr"); hilo.start();
            lector = new Handler(hilo.getLooper());
            requestLayout();
            pedir();
        } catch (Exception e) { cerrar(); fallo.accept("No se pudo abrir la cámara"); }
    }

    private void pedir() {
        Camera c = camara; Handler l = lector;
        if (c == null || hecho) return;
        c.setOneShotPreviewCallback((b, k) -> l.post(() -> {
            String t = decodifica(b, ancho, alto);
            ui.post(() -> { if (hecho || camara == null) return; if (t == null) pedir(); else { hecho = true; leido.accept(t); } });
        }));
    }

    static String decodifica(byte[] yuv, int w, int h) {
        LuminanceSource f = new PlanarYUVLuminanceSource(yuv, w, h, 0, 0, w, h, false);
        for (LuminanceSource x : new LuminanceSource[] {f, f.invert()}) {
            try { return new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(x)), Collections.singletonMap(DecodeHintType.TRY_HARDER, true)).getText(); }
            catch (ReaderException e) { /* sin QR en esta imagen */ }
        }
        return null;
    }

    void cerrar() {
        if (camara != null) { camara.setPreviewCallback(null); camara.stopPreview(); camara.release(); camara = null; }
        if (hilo != null) { hilo.quitSafely(); hilo = null; }
    }

    @Override public void surfaceChanged(SurfaceHolder s, int f, int w, int h) {}
    @Override public void surfaceDestroyed(SurfaceHolder s) { cerrar(); }
}
