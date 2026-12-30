#!/bin/sh
# compilar.sh laptop|arm: deja libmbed.a en build/mbedtls-ESO/. Código oficial de mbedTLS 4.1.2 sin modificar.
set -e
cd "$(dirname "$0")"; V=mbedtls-4.1.2; DEV=$PWD/..; T=$PWD/$V/tf-psa-crypto
[ -d $V ] || { echo "392215e5e4846df04e2f4c4516079303bd73edde837d8f3e68fb4d4d7ddf0126  $V.tar.bz2" | sha256sum -c - && tar -xjf $V.tar.bz2; }
O=$DEV/../build/mbedtls-$1; rm -rf "$O"; mkdir -p "$O"
I="-I$PWD -I$PWD/$V/include -I$PWD/$V/library -I$T/include -I$T/core -I$T/dispatch -I$T/platform -I$T/utilities -I$T/extras -I$T/drivers/builtin/include -I$T/drivers/builtin/src"
D="-DMBEDTLS_CONFIG_FILE=\"tls_config_rory.h\" -DTF_PSA_CRYPTO_CONFIG_FILE=\"crypto_config_rory.h\""
if [ "$1" = arm ]; then
    ROOT=$DEV/toolchain/sysroot; AR=llvm-ar
    CC="clang --target=armv7-alpine-linux-musleabihf --sysroot=$ROOT -march=armv7-a -mfpu=neon -mfloat-abi=hard -mthumb -mtune=cortex-a53 -D_FORTIFY_SOURCE=2"
else CC=gcc; AR=ar; fi
export CC I D O CFLAGS
ls $V/library/*.c $T/core/*.c $T/dispatch/*.c $T/platform/*.c $T/utilities/*.c $T/extras/*.c $T/drivers/builtin/src/*.c 2>/dev/null |
    xargs -P "$(nproc)" -I{} sh -c '$CC -std=c99 -D_GNU_SOURCE -O2 -fstack-protector-strong -ffunction-sections -fdata-sections $CFLAGS $D $I -c "$1" -o "$O/$(basename "$1").o"' _ {}
$AR rcs "$O/libmbed.a" "$O"/*.o; rm "$O"/*.o; ls -l "$O/libmbed.a"
