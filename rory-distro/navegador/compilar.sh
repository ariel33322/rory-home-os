#!/bin/sh
# compilar.sh: YouTube para el Echo, en navegador/bin. Necesita red la primera vez: baja WebKitGTK, GStreamer y Xvfb de Alpine v3.24 (armv7). Con ARQ=aarch64,
# la de 64 bits, que el núcleo del Echo admite: en el emulador carga un 15 % antes, pero ocupa 115 MB más de memoria y no se ha probado en el Echo
# a navegador/cache; apk comprueba las firmas con las claves de construir/claves. No instala nada en el sistema. Se corre al cambiar rory-nav.c,
# gstrory.c, nav.h o recorta.py, o para renovar WebKit (con «nuevo»); pagina.js va aparte, en la imagen. Hace falta glib-compile-schemas y update-mime-database.
set -eu
A=$(cd "$(dirname "$0")" && pwd); P=$(dirname "$A"); ARQ=${ARQ:-armv7}; C=$A/cache; export LC_ALL=C; U=https://dl-cdn.alpinelinux.org/alpine/v3.24
case $ARQ in
aarch64) R=$C/raiz64; OBJ="--target=aarch64-alpine-linux-musl -march=armv8-a+crc";;
armv7) R=$C/raiz; OBJ="--target=armv7-alpine-linux-musleabihf -march=armv7-a -mfpu=neon -mfloat-abi=hard -mthumb";;
*) echo "ARQ: aarch64 o armv7" >&2; exit 2;;
esac
mkdir -p "$C" "$A/bin"; cd "$C"
if [ ! -x apk.static ]; then
	n=$(curl -sfL $U/main/x86_64/ | grep -o 'apk-tools-static-[0-9][^"<>]*\.apk' | head -1); curl -sfL -o apk.apk "$U/main/x86_64/$n"
	python3 -c "import sys; sys.argv=['x']; sys.path.insert(0,'$P/construir'); import descargar; print('apk-tools firmado por', descargar.firma_alpine(open('apk.apk','rb').read()))"
	tar -xzOf apk.apk sbin/apk.static >apk.static 2>/dev/null; chmod 755 apk.static
fi
[ "${1:-}" != nuevo ] || rm -rf "$R"
if [ ! -e "$R/listo" ]; then
	rm -rf "$R"; mkdir -p "$R/etc/apk/keys"; cp "$P"/construir/claves/* "$R/etc/apk/keys/"; printf '%s/main\n%s/community\n' $U $U >"$R/etc/apk/repositories"
	./apk.static --usermode --root "$R" --arch $ARQ --initdb --no-scripts add musl webkit2gtk-4.1-dev gstreamer-dev gst-plugins-base-dev gst-plugins-good gst-plugins-bad gst-libav xvfb xkbcomp glib-networking font-dejavu font-noto-emoji ca-certificates-bundle musl-dev gcc | tail -1
	glib-compile-schemas "$R/usr/share/glib-2.0/schemas"; update-mime-database "$R/usr/share/mime" 2>/dev/null; touch "$R/listo"
fi
I=; for d in webkitgtk-4.1 gtk-3.0 glib-2.0 pango-1.0 harfbuzz cairo gdk-pixbuf-2.0 atk-1.0 libsoup-3.0 freetype2 gstreamer-1.0 gio-unix-2.0; do I="$I -I$R/usr/include/$d"; done
B="clang $OBJ --sysroot=$R -mtune=cortex-a53 -ffile-prefix-map=$A=. -fuse-ld=lld -O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2 -Wall -Wno-unused-but-set-variable -Wno-unknown-warning-option -Wno-unused-but-set-global -Wno-deprecated-declarations -Wl,-s -Wl,-z,relro -Wl,-z,now -Wl,--build-id=none $I -I$R/usr/lib/glib-2.0/include -L$R/usr/lib"
rm -rf sale; mkdir sale
$B -fPIE -pie "$A/rory-nav.c" -o sale/rory-nav -lwebkit2gtk-4.1 -ljavascriptcoregtk-4.1 -lgtk-3 -lgdk-3 -lgio-2.0 -lgobject-2.0 -lglib-2.0
$B -shared -fPIC "$A/gstrory.c" -o sale/libgstrory.so -lgstvideo-1.0 -lgstaudio-1.0 -lgstbase-1.0 -lgstreamer-1.0 -lgobject-2.0 -lglib-2.0
python3 -I "$A/recorta.py" "$R" mini sale
cp sale/rory-nav mini/usr/bin/; cp sale/libgstrory.so mini/usr/lib/gstreamer-1.0/
python3 -I - "$R" "$A/bin/componentes.json" <<'F'
import json, sys
from pathlib import Path
R = Path(sys.argv[1]); b = next(p for p in (R / 'lib/apk/db/installed', R / 'usr/lib/apk/db/installed') if p.exists()); o = []
for t in b.read_text().split('\n\n'):
    f = dict(l.split(':', 1) for l in t.splitlines() if l[1:2] == ':' and l[0] in 'PVL')
    if 'P' in f and not f['P'].endswith('-dev'): o.append(dict(nombre=f['P'], version=f['V'], licencia=f.get('L', '')))
Path(sys.argv[2]).write_text(json.dumps(sorted(o, key=lambda x: x['nombre']), indent=1, ensure_ascii=False) + '\n')
F
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$(cat "$P/construir/FECHA")" -cf - -C mini . | gzip -9n >"$A/bin/raiz.tar.gz"
cd "$A/bin"; sha256sum raiz.tar.gz componentes.json | tee SHA256SUMS; ls -l raiz.tar.gz
