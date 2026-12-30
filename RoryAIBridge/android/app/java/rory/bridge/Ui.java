package rory.bridge;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Piezas visuales. Todos los textos usan sp y los botones miden al menos 48 dp. */
final class Ui {
    static final int FONDO = 0xFF10040A, TARJETA = 0xF01E0811, ALTA = 0xFF300C18, BORDE = 0xFF6B1F31, VINO = 0xFF9C1530, ELEGIDA = 0xFF470C1B, BORDE_VIVO = 0xFFE11F3B, TEXTO = 0xFFF5ECF1, TENUE = 0xFFC2AEB8,
            ROSA = 0xFFFF6B82, TURQUESA = 0xFF21C8DC, MORADO = 0xFFA98BF0, CODEX = 0xFF9AA5FF, CLAUDE = 0xFFE8896A, ANTIGRAVITY = 0xFF7FCFB4, RORY = 0xFFFF6B82, VERDE = 0xFF5CC98B, AMBAR = 0xFFF0B45A, ROJO = 0xFFFF7A7A;

    final Context c;
    Ui(Context c) { this.c = c; }

    int dp(float x) { return Math.round(x * c.getResources().getDisplayMetrics().density); }

    static GradientDrawable forma(int color, int borde, float radio, int grosor) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color); g.setCornerRadius(radio);
        if (borde != 0) g.setStroke(grosor, borde);
        return g;
    }

    Drawable pulsable(int color, int borde, float radio) {
        float c = dp(Math.min(radio, 10));
        return new RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), new Corte(color, borde, dp(1), c), new Corte(0xFFFFFFFF, 0, 0, c));
    }

    TextView texto(CharSequence t, float sp, int color) {
        TextView v = new TextView(c);
        v.setText(t); v.setTextSize(sp); v.setTextColor(color); v.setLineSpacing(0, 1.12f);
        return v;
    }

    TextView fuerte(CharSequence t, float sp, int color) { TextView v = texto(t, sp, color); v.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL)); return v; }

    /** Títulos con serifa, el toque gótico de la interfaz. */
    TextView titulo(CharSequence t, float sp) { TextView v = texto(t, sp, 0xFFFFE4E8); v.setTypeface(Typeface.create("serif", Typeface.BOLD)); return v; }

    TextView unaLinea(TextView v) { v.setSingleLine(true); v.setEllipsize(TextUtils.TruncateAt.END); return v; }

    TextView etiqueta(String t, int color) {
        TextView v = fuerte(t, 12, color);
        v.setPadding(dp(8), dp(3), dp(8), dp(3));
        v.setBackground(forma((color & 0xFFFFFF) | 0x22000000, 0, dp(6), 0));
        return v;
    }

    TextView boton(String t, boolean principal, Runnable r) {
        TextView v = fuerte(t, 15, TEXTO);
        v.setGravity(Gravity.CENTER); v.setMinHeight(dp(48)); v.setPadding(dp(18), dp(8), dp(18), dp(8));
        v.setBackground(pulsable(principal ? VINO : ALTA, principal ? BORDE_VIVO : BORDE, 12));
        v.setClickable(true); v.setFocusable(true);
        v.setAccessibilityDelegate(new View.AccessibilityDelegate() {
            @Override public void onInitializeAccessibilityNodeInfo(View h, android.view.accessibility.AccessibilityNodeInfo i) { super.onInitializeAccessibilityNodeInfo(h, i); i.setClassName("android.widget.Button"); }
        });
        v.setOnClickListener(x -> r.run());
        return v;
    }

    void habilitar(View v, boolean si) { v.setEnabled(si); v.setClickable(si); v.setAlpha(si ? 1 : .45f); }

    EditText campo(String pista, String valor, boolean varias) {
        EditText e = new EditText(c);
        e.setHint(pista); e.setText(valor); e.setTextColor(TEXTO); e.setHintTextColor(TENUE); e.setTextSize(16);
        e.setBackground(new Corte(TARJETA, BORDE, dp(1), dp(10))); e.setPadding(dp(14), dp(12), dp(14), dp(12)); e.setMinHeight(dp(48));
        if (varias) { e.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES); e.setGravity(Gravity.TOP); }
        else e.setSingleLine(true);
        return e;
    }

    LinearLayout columna() { LinearLayout l = new LinearLayout(c); l.setOrientation(LinearLayout.VERTICAL); return l; }
    LinearLayout fila() { LinearLayout l = new LinearLayout(c); l.setGravity(Gravity.CENTER_VERTICAL); return l; }

    LinearLayout tarjeta(Runnable r) {
        LinearLayout l = columna();
        l.setPadding(dp(16), dp(14), dp(16), dp(14));
        if (r == null) l.setBackground(new Corte(TARJETA, BORDE, dp(1), dp(10)));
        else { l.setBackground(pulsable(TARJETA, BORDE, 14)); l.setOnClickListener(v -> r.run()); }
        return l;
    }

    /** Añade con margen superior en dp. */
    <T extends View> T pon(LinearLayout l, T v, float arriba) {
        boolean h = l.getOrientation() == LinearLayout.HORIZONTAL;
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(h ? ViewGroup.LayoutParams.WRAP_CONTENT : ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        if (h) p.leftMargin = dp(arriba); else p.topMargin = dp(arriba);
        l.addView(v, p);
        return v;
    }

    /** Texto bajo fotos o archivos, a su mismo ancho: sin fijarlo, Android recorta las líneas de más. */
    <T extends View> T bajoArchivos(T v, org.json.JSONArray archivos) { if (archivos != null && archivos.length() > 0) v.getLayoutParams().width = dp(220); return v; }

    /** Como pon, sin estirar a lo ancho. */
    <T extends View> T suelto(LinearLayout l, T v, float arriba) { pon(l, v, arriba); v.getLayoutParams().width = ViewGroup.LayoutParams.WRAP_CONTENT; return v; }

    <T extends View> T crece(LinearLayout l, T v, float izq) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1);
        p.leftMargin = dp(izq);
        l.addView(v, p);
        return v;
    }

    /** El logo de Rory Armidel con su transparencia original. */
    android.widget.ImageView logo(int lado) {
        android.widget.ImageView v = new android.widget.ImageView(c);
        v.setImageResource(R.drawable.logo);
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(lado), dp(lado)));
        return v;
    }

    /** Icono de línea del color dado. */
    android.widget.ImageView icono(int recurso, int color, int lado) {
        android.widget.ImageView v = new android.widget.ImageView(c);
        v.setImageResource(recurso); v.setColorFilter(color);
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(lado), dp(lado)));
        return v;
    }

    /** Imagen con sus colores, sin teñir. */
    android.widget.ImageView imagen(int recurso, int ancho, int alto) {
        android.widget.ImageView v = new android.widget.ImageView(c);
        v.setImageResource(recurso);
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(ancho), dp(alto)));
        v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        return v;
    }

    /** El icono de cada programa. */
    android.widget.ImageView ia(String id, int lado) { return imagen("codex".equals(id) ? R.drawable.ia_codex : "claude".equals(id) ? R.drawable.ia_claude : "rory".equals(id) ? R.drawable.ia_rory : R.drawable.ia_antigravity, lado, lado); }

    View punto(int color) {
        View v = new View(c);
        v.setBackground(forma(color, 0, dp(5), 0));
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(10), dp(10)));
        return v;
    }

    ScrollView desliza(View v) { ScrollView s = new ScrollView(c); s.setClipToPadding(false); s.addView(v); return s; }
}
