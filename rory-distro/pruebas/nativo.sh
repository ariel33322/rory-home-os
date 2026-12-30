#!/bin/sh
# nativo.sh CARPETA: rory-clima para la Dell, con comprobaciones de memoria, para probarlo con consultas reales.
P=$(cd "$(dirname "$0")/.." && pwd); X=$1; mkdir -p "$X/obj"; [ -d "$X/mbedtls-4.1.2" ] || tar -xjf "$P/origen/device/mbedtls/mbedtls-4.1.2.tar.bz2" -C "$X"
B=$X/mbedtls-4.1.2; T=$B/tf-psa-crypto; printf '#define MBEDTLS_CONFIG_FILE "tls_config_cliente.h"\n#define TF_PSA_CRYPTO_CONFIG_FILE "crypto_config_cliente.h"\n' >"$X/c.h"
MI="-I$P/servicios/tls -I$B/include -I$T/include -I$T/drivers/builtin/include"; MP="$MI -I$B/library -I$T/core -I$T/dispatch -I$T/platform -I$T/utilities -I$T/extras -I$T/drivers/builtin/src"
for f in $B/library/*.c $T/core/*.c $T/dispatch/*.c $T/platform/*.c $T/utilities/*.c $T/extras/*.c $T/drivers/builtin/src/*.c; do [ -f "$f" ] && echo "cc -std=c99 -D_GNU_SOURCE -O1 -include $X/c.h $MP -c $f -o $X/obj/$(basename "$f" .c).o"; done | xargs -P "$(nproc)" -I{} sh -c '{}' || exit 1
cc -std=gnu11 -g -O1 -fsanitize=address,undefined -Wall -Wextra -Wno-misleading-indentation -Wno-missing-field-initializers -include "$X/c.h" $MI -I"$P/origen" -I"$P/servicios" "$P"/servicios/rory-clima.c "$P"/servicios/clima.c "$P"/servicios/comun.c "$P"/origen/engine/json.c "$X"/obj/*.o -lm -o "$X/rory-clima"
