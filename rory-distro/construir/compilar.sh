#!/bin/sh
# compilar.sh CARPETA: compila todo para el Echo (armv7, musl, estático) dentro de CARPETA. Sin red. No usa nada fuera del
# proyecto salvo clang/lld, make y patch de este equipo.
set -e
P=$(cd "$(dirname "$0")/.." && pwd); O=$(mkdir -p "$1" && cd "$1" && pwd); C=$P/construir/cache; export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=$(cat "$P/construir/FECHA")
V=$(cat "$P/VERSION"); python3 "$P/construir/descargar.py"
(cd "$P/origen" && sha256sum --quiet -c SUMAS)
rm -rf "$O/src" "$O/obj" "$O/bin" "$O/raiz-dev"; mkdir -p "$O/src" "$O/obj" "$O/bin" "$O/raiz-dev"; cd "$O"
python3 -I "$P/construir/sacar.py" compilar "$C" raiz-dev
cp -r "$P"/origen/engine "$P"/origen/device "$P"/shell "$P"/hw "$P"/servicios src/; mkdir -p src/voz && for f in rory-voz.c local.c local.h ws.c ws.h audio.c audio.h mww.c mww.h; do cp "$P/voz/echo/$f" src/voz/; done && cp -r "$P"/voz/echo/frontend "$P"/voz/local/pico src/voz/; cp "$P"/motor/*.h src/engine/; cp "$P/navegador/nav.h" src/shell/
for p in "$P"/parches/0*.patch; do patch -s -p0 -F0 -d src <"$p"; done
R=$O/raiz-dev
BASE="--target=armv7-alpine-linux-musleabihf --sysroot=$R -march=armv7-a -mfpu=neon -mfloat-abi=hard -mthumb -mtune=cortex-a53 -ffile-prefix-map=$O=. -ffunction-sections -fdata-sections -fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIE"
LD="--target=armv7-alpine-linux-musleabihf --sysroot=$R -fuse-ld=lld -static-pie -Wl,--gc-sections -Wl,-z,noexecstack -Wl,-z,relro -Wl,-z,now -Wl,--build-id=none"
LD_DYN="--target=armv7-alpine-linux-musleabihf --sysroot=$R -fuse-ld=lld -pie -Wl,--gc-sections -Wl,-z,noexecstack -Wl,-z,relro -Wl,-z,now -Wl,--build-id=none"
# mbedTLS, sin modificar
M=src/device/mbedtls; echo "392215e5e4846df04e2f4c4516079303bd73edde837d8f3e68fb4d4d7ddf0126  $M/mbedtls-4.1.2.tar.bz2" | sha256sum --quiet -c -; tar -xjf $M/mbedtls-4.1.2.tar.bz2 -C $M
B=$M/mbedtls-4.1.2; T=$B/tf-psa-crypto; CFG="-include src/compila.h"
printf '#define MBEDTLS_CONFIG_FILE "tls_config_rory.h"\n#define TF_PSA_CRYPTO_CONFIG_FILE "crypto_config_rory.h"\n#define RORY_VERSION "%s"\n#define RORY_FECHA %s\n' "$V" "$SOURCE_DATE_EPOCH" >src/compila.h
printf '#define MBEDTLS_CONFIG_FILE "tls_config_cliente.h"\n#define TF_PSA_CRYPTO_CONFIG_FILE "crypto_config_cliente.h"\n#define RORY_FECHA %s\n' "$SOURCE_DATE_EPOCH" >src/compila_cliente.h
sed 's/_cliente\.h/_web.h/' src/compila_cliente.h >src/compila_web.h; printf '#define RORY_VERSION "%s"\n' "$V" >>src/compila_web.h
MI="-I$M -I$B/include -I$T/include -I$T/drivers/builtin/include"; MP="$MI -I$B/library -I$T/core -I$T/dispatch -I$T/platform -I$T/utilities -I$T/extras -I$T/drivers/builtin/src"
{
  MC=$(echo "$MP" | sed "s#-I$M #-Isrc/servicios/tls #"); IC=$(echo "$MI" | sed "s#-I$M #-Isrc/servicios/tls #") # la misma biblioteca, como cliente, solo para rory-clima
  for f in $B/library/*.c $T/core/*.c $T/dispatch/*.c $T/platform/*.c $T/utilities/*.c $T/extras/*.c $T/drivers/builtin/src/*.c; do [ -f "$f" ] && echo "clang -std=c99 -D_GNU_SOURCE -O2 $BASE -include src/compila_cliente.h $MC -c $f -o obj/mcli_$(basename $f .c).o"; done
  for f in $B/library/*.c $T/core/*.c $T/dispatch/*.c $T/platform/*.c $T/utilities/*.c $T/extras/*.c $T/drivers/builtin/src/*.c; do [ -f "$f" ] && echo "clang -std=c99 -D_GNU_SOURCE -O2 $BASE -include src/compila_web.h $MC -c $f -o obj/mweb_$(basename $f .c).o"; done # y como servidor con certificado, solo para rory-web
  for f in $B/library/*.c $T/core/*.c $T/dispatch/*.c $T/platform/*.c $T/utilities/*.c $T/extras/*.c $T/drivers/builtin/src/*.c; do [ -f "$f" ] && echo "clang -std=c99 -D_GNU_SOURCE -O2 $BASE $CFG $MP -c $f -o obj/mbed_$(basename $f .c).o"; done
  N="-std=gnu11 -O2 -Wall -Wextra -Werror -Wno-missing-field-initializers -Wno-misleading-indentation $CFG -Isrc -I$R/usr/include/freetype2"
  for f in engine/gfx engine/ui; do echo "clang $BASE $(echo "$N" | sed 's/-O2/-O3/') -ffast-math -c src/$f.c -o obj/$(basename $f).o"; done
  for f in engine/json engine/config engine/avisos device/fb device/sync device/enlace device/sha256 device/compat shell/tactil shell/rory-shell shell/rescate hw/aparato hw/sonido hw/rory-hw servicios/alarmas servicios/comun servicios/rory-reloj servicios/rory-panel servicios/rory-wifi servicios/clima servicios/rory-musica servicios/rory-btbridge; do echo "clang $BASE $N $MI -c src/$f.c -o obj/$(basename $f).o"; done
  echo "clang $BASE $N -I$R/usr/include/dbus-1.0 -I$R/usr/lib/dbus-1.0/include -c src/servicios/rory-bt.c -o obj/rory-bt.o"
  echo "clang $BASE $(echo "$N" | sed 's/compila.h/compila_web.h/') $IC -c src/servicios/rory-web.c -o obj/rory-web.o"
  echo "clang $BASE $(echo "$N" | sed 's/compila.h/compila_cliente.h/') $IC -c src/servicios/rory-clima.c -o obj/rory-clima.o"
  echo "clang $BASE $(echo "$N" | sed 's/compila.h/compila_cliente.h/') $IC -c src/servicios/rory-tuya.c -o obj/rory-tuya.o"
  echo "clang $BASE $(echo "$N" | sed 's/compila.h/compila_cliente.h/') $IC -c src/servicios/rory-actualiza.c -o obj/rory-actualiza.o"
  # rory-voz: detector local (microfrontend y kissfft de TensorFlow, Apache 2.0) y Gemini Live por TLS, con la biblioteca cliente
  VN="$(echo "$N" | sed 's/compila.h/compila_cliente.h/; s/-Werror//') -O2 -DFIXED_POINT=16 -Isrc/servicios -Isrc/voz -Isrc/voz/pico -Wno-unused-parameter -Wno-sign-compare"
  for f in src/voz/*.c src/voz/frontend/*.c; do echo "clang $BASE $VN $IC -c $f -o obj/voz_$(basename $f .c).o"; done
  for f in src/voz/pico/*.c; do echo "clang -std=gnu11 -O2 $BASE -w -fno-strict-aliasing -fwrapv -c $f -o obj/voz_$(basename $f .c).o"; done # voz local, sin modificar
} | xargs -P "$(nproc)" -I{} sh -c '{}'
llvm-ar rcsD obj/libmbed.a $(ls obj/mbed_*.o); llvm-ar rcsD obj/libmcli.a $(ls obj/mcli_*.o); llvm-ar rcsD obj/libmweb.a $(ls obj/mweb_*.o)
une() { s=$1; shift; clang $LD $(for o; do case $o in -*|*.a) echo "$o";; *) echo "obj/$o.o";; esac; done) -o "obj/$s.sim"; llvm-strip "obj/$s.sim" -o "bin/$s"; }
une rory-web rory-web obj/libmweb.a &
une rory-panel rory-panel comun json sha256 -lm &
une rory-actualiza rory-actualiza obj/libmcli.a &
une rory-wifi rory-wifi json -lm &
une rory-hw rory-hw aparato sonido -lm &
une rory-reloj rory-reloj alarmas comun json -lm &
une rory-clima rory-clima clima comun json obj/libmcli.a -lm &
une rory-tuya rory-tuya comun json obj/libmcli.a -lm &
une rory-voz $(cd obj && ls voz_*.o | sed "s/\.o$//") comun json obj/libmcli.a -lm &
une rory-musica rory-musica voz_audio comun json -lm &
une rory-btbridge rory-btbridge -lpthread &
(clang $LD_DYN obj/rory-bt.o obj/comun.o obj/json.o -L$R/usr/lib -ldbus-1 -lpthread -o obj/rory-bt.sim && llvm-strip obj/rory-bt.sim -o bin/rory-bt) &
une rory-shell rory-shell tactil gfx ui json config avisos fb sync enlace sha256 compat obj/libmbed.a -lfreetype -lpng16 -lbz2 -lz -lm &
une rory-rescate rescate tactil gfx fb compat -lfreetype -lpng16 -lbz2 -lz -lm &
wait
# wpa_supplicant 2.11: solo WPA2-PSK, criptografía propia, sin OpenSSL, EAP, WPS, P2P ni D-Bus
tar -xzf "$C/wpa_supplicant-2.11.tar.gz" -C src; w=src/wpa_supplicant-2.11
for p in "$C"/wpa-*.patch "$P"/parches/wpa-*.patch; do patch -s -p1 -d $w <"$p"; done
cp "$P/construir/wpa.config" $w/wpa_supplicant/.config
make -s -C $w/wpa_supplicant -j"$(nproc)" CC="clang $BASE -DRORY_SIN_CONTADORES_WMM" EXTRA_CFLAGS="-O2 -Wno-error -I$R/usr/include/libnl3" LDFLAGS="$LD" PKG_CONFIG=false LIBS_c= wpa_supplicant wpa_cli >obj/wpa.txt 2>&1 || { tail -40 obj/wpa.txt; exit 1; }
for b in wpa_supplicant wpa_cli; do llvm-strip $w/wpa_supplicant/$b -o bin/$b; done
ls -l bin; sha256sum bin/* >binarios.txt
