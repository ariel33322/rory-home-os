package rory.bridge;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Guarda texto cifrado con AES-GCM. La clave vive en Android Keystore y no puede salir del teléfono. */
final class Cofre {
    private static final String CLAVE = "rory-bridge-1";
    private final AtomicFile archivo;

    Cofre(Context c, String nombre) { archivo = new AtomicFile(new File(c.getNoBackupFilesDir(), nombre)); }

    private static SecretKey clave() throws Exception {
        KeyStore k = KeyStore.getInstance("AndroidKeyStore");
        k.load(null);
        SecretKey s = (SecretKey) k.getKey(CLAVE, null);
        if (s != null) return s;
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(CLAVE, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
        return g.generateKey();
    }

    synchronized void guardar(String texto) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, clave());
        byte[] iv = c.getIV(), datos = c.doFinal(texto.getBytes(StandardCharsets.UTF_8));
        FileOutputStream f = archivo.startWrite();
        try {
            f.write(iv.length);
            f.write(iv);
            f.write(datos);
            archivo.finishWrite(f);
        } catch (Exception e) {
            archivo.failWrite(f);
            throw e;
        }
    }

    /** null si no hay nada guardado. */
    synchronized String leer() throws Exception {
        if (!archivo.getBaseFile().exists()) return null;
        byte[] b = archivo.readFully();
        int n = b[0];
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, clave(), new GCMParameterSpec(128, Arrays.copyOfRange(b, 1, 1 + n)));
        return new String(c.doFinal(b, 1 + n, b.length - 1 - n), StandardCharsets.UTF_8);
    }
}
