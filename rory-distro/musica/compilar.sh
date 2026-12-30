#!/bin/sh
# compilar.sh: go-librespot (GPL-3.0) para el Echo, en musica/bin. Necesita red la primera vez: baja su código, Go y sus módulos
# (comprobados con go.sum) a musica/cache. No instala nada en el sistema. Se corre solo al cambiar de versión.
set -eu
A=$(cd "$(dirname "$0")" && pwd); P=$(dirname "$A"); C=$A/cache; V=0.10.8; G=go1.26.12.linux-amd64.tar.gz; export LC_ALL=C
mkdir -p "$C" "$A/bin"; cd "$C"
baja() { [ -f "$1" ] || curl -sfL -o "$1" "$2"; echo "$3  $1" | sha256sum --quiet -c -; }
baja gl.tar.gz "https://github.com/devgianlu/go-librespot/archive/refs/tags/v$V.tar.gz" aca6152722d8ee218466f41b9d4436f62fb25b42a86a4170cce41ccb5071ed96
baja "$G" "https://go.dev/dl/$G" 625e6b3f7170876645a980a9c5813c1bba8b3182ba2d06f002b8dcbb599b9f1f
[ -x go/bin/go ] || { mkdir -p go; tar -xzf "$G" -C go --strip-components=1; }
rm -rf src raiz; mkdir -p src raiz pc; tar -xzf gl.tar.gz -C src --strip-components=1
python3 "$P/construir/descargar.py"; python3 -I "$P/construir/sacar.py" compilar "$P/construir/cache" raiz
# Sin ALSA: el sonido sale por una tubería hacia rory-musica, que es quien tiene el altavoz
sed -i '1s/$/ \&\& !sinalsa/' src/output/driver-alsa.go src/output/mixer-alsa.go; sed -i '1s/$/ || sinalsa/' src/output/driver-alsa-stub.go
export GOROOT="$C/go" GOPATH="$C/gopath" GOCACHE="$C/gocache" GOTOOLCHAIN=local GOFLAGS=-modcacherw GOENV=off GOTELEMETRY=off
export CGO_ENABLED=1 GOOS=linux GOARCH=arm GOARM=7 PKG_CONFIG_LIBDIR="$C/raiz/usr/lib/pkgconfig" PKG_CONFIG_SYSROOT_DIR="$C/raiz"
export CC="clang --target=armv7-alpine-linux-musleabihf --sysroot=$C/raiz -march=armv7-a -mfpu=neon -mfloat-abi=hard" CGO_CFLAGS="-O2 -w" CGO_CFLAGS_ALLOW='.*' CGO_LDFLAGS_ALLOW='.*'
cd src; "$C/go/bin/go" build -buildmode=pie -trimpath -buildvcs=false -tags sinalsa -ldflags "-s -w -buildid= -linkmode external -extldflags '-fuse-ld=lld -Wl,-z,relro -Wl,--build-id=none' -X github.com/devgianlu/go-librespot.version=$V" -o "$A/bin/go-librespot" ./cmd/daemon
mkdir -p "$P/licencias/go-librespot"; cp LICENSE "$P/licencias/go-librespot/COPYING"
printf 'go-librespot %s, https://github.com/devgianlu/go-librespot, GPL-3.0. Compilado sin ALSA con musica/compilar.sh; el código es el de esa versión más la etiqueta «sinalsa».\n' "$V" >"$P/licencias/go-librespot/ORIGEN"
cd "$A/bin"; ls -l go-librespot; sha256sum go-librespot | tee SHA256SUMS; llvm-readelf -d go-librespot | grep NEEDED
