package rory.bridge;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;

/** Presta un archivo del chat a la cámara o al visor que elija la persona. Solo con permiso temporal y nunca fuera de esas dos carpetas. */
public class Archivos extends ContentProvider {
    /** carpeta: «camara» (se puede escribir) o «abiertos» (solo lectura). */
    static Uri uri(android.content.Context c, String carpeta, String id, String nombre, String mime) {
        return new Uri.Builder().scheme("content").authority(c.getPackageName() + ".archivos").appendPath(carpeta).appendPath(id).appendQueryParameter("n", nombre).appendQueryParameter("m", mime).build();
    }

    private File archivo(Uri u) throws FileNotFoundException {
        java.util.List<String> p = u.getPathSegments();
        if (p.size() != 2 || !p.get(0).matches("camara|abiertos") || !p.get(1).matches("[0-9a-f-]{36}")) throw new FileNotFoundException();
        return new File(Adjuntos.carpeta(getContext(), p.get(0)), p.get(1));
    }

    @Override public ParcelFileDescriptor openFile(Uri u, String modo) throws FileNotFoundException {
        File f = archivo(u);
        if (!modo.equals("r") && !f.getParentFile().getName().equals("camara")) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.parseMode(modo));
    }

    @Override public Cursor query(Uri u, String[] c, String s, String[] a, String o) {
        MatrixCursor r = new MatrixCursor(new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE});
        try { r.addRow(new Object[] {u.getQueryParameter("n"), archivo(u).length()}); } catch (FileNotFoundException e) { /* sin filas */ }
        return r;
    }

    @Override public String getType(Uri u) { return u.getQueryParameter("m"); }
    @Override public boolean onCreate() { return true; }
    @Override public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri u, String s, String[] a) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { throw new UnsupportedOperationException(); }
}
