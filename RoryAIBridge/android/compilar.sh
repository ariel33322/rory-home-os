#!/usr/bin/env bash
# Compila la APK sin Gradle: solo usa el SDK de Android y un JDK 17 o posterior. Uso: ./compilar.sh
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
SDK=${ANDROID_HOME:-$HOME/Android/Sdk}; BT=$SDK/build-tools/36.1.0; PLAT=$SDK/platforms/android-36/android.jar
VERSION=$(cat ../VERSION); CODIGO=25; MIN=26; OBJ=36
S=salida; rm -rf $S/tmp "$S/Armidel-$VERSION.apk" "$S/Armidel-$VERSION.apk.idsig"; mkdir -p $S/tmp/{gen,clases,dex}
"$BT/aapt2" compile --dir app/res -o $S/tmp/res.zip
"$BT/aapt2" link -o $S/tmp/base.apk -I "$PLAT" --manifest app/AndroidManifest.xml --java $S/tmp/gen \
    --rename-manifest-package armidel.app --min-sdk-version $MIN --target-sdk-version $OBJ --version-name $VERSION --version-code $CODIGO $S/tmp/res.zip
javac -nowarn -Xlint:-options -encoding UTF-8 -source 17 -target 17 -cp "$PLAT:libs/zxing-core-3.6.0.jar" -d $S/tmp/clases $(find app/java $S/tmp/gen -name '*.java')
"$BT/d8" --release --min-api $MIN --lib "$PLAT" --output $S/tmp/dex $(find $S/tmp/clases -name '*.class') libs/zxing-core-3.6.0.jar
(cd $S/tmp/dex && python3 -c "
import zipfile
z=zipfile.ZipFile('../base.apk','a',zipfile.ZIP_DEFLATED); z.write('classes.dex')")
"$BT/zipalign" -f 4 $S/tmp/base.apk $S/tmp/alineada.apk
# Clave de pruebas propia de esta PC, fuera del código fuente. Sin ella no se pueden instalar actualizaciones encima.
K=${XDG_DATA_HOME:-$HOME/.local/share}/rory-ai-bridge/firma-android; umask 077; mkdir -p "$K"
if [ ! -f "$K/clave.p12" ]; then
    head -c 24 /dev/urandom | base64 > "$K/clave.txt"
    keytool -genkeypair -keystore "$K/clave.p12" -storetype PKCS12 -storepass:file "$K/clave.txt" -alias rory -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Rory AI Bridge pruebas"
fi
"$BT/apksigner" sign --ks "$K/clave.p12" --ks-key-alias rory --ks-pass file:"$K/clave.txt" --min-sdk-version $MIN --out $S/Armidel-$VERSION.apk $S/tmp/alineada.apk
"$BT/apksigner" verify --min-sdk-version $MIN $S/Armidel-$VERSION.apk
rm -rf $S/tmp; ls -la $S/Armidel-$VERSION.apk; sha256sum $S/Armidel-$VERSION.apk
