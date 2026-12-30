#!/bin/bash
# panel_nativo.sh: rory-web y rory-panel para la Dell, con ASan y UBSan, en /tmp/nat. Después: python3 pruebas/p_panel_firefox.py
mkdir -p /tmp/nat/obj /tmp/nat/data /tmp/nat/arch; cp "$(dirname "$0")"/../panel/echo/*.* "$(dirname "$0")"/../panel/echo/icons/* /tmp/nat/arch/
printf '#define MBEDTLS_CONFIG_FILE "tls_config_web.h"\n#define TF_PSA_CRYPTO_CONFIG_FILE "crypto_config_web.h"\n#define RORY_VERSION "0.2.8"\n' >/tmp/nat/c.h
set -e; P=$(cd "$(dirname "$0")/.." && pwd); cd $P
B=$(ls -d $P/salida/*a/src/device/mbedtls/mbedtls-4.1.2 | tail -1); : $P/salida/src/device/mbedtls/mbedtls-4.1.2; T=$B/tf-psa-crypto
MI="-I$P/servicios/tls -I$B/include -I$T/include -I$T/drivers/builtin/include"; MP="$MI -I$B/library -I$T/core -I$T/dispatch -I$T/platform -I$T/utilities -I$T/extras -I$T/drivers/builtin/src"
[ -f /tmp/nat/obj/ssl_tls.o ] || for f in $B/library/*.c $T/core/*.c $T/dispatch/*.c $T/platform/*.c $T/utilities/*.c $T/extras/*.c $T/drivers/builtin/src/*.c; do [ -f $f ] && echo "cc -std=c99 -D_GNU_SOURCE -O1 -include /tmp/nat/c.h $MP -c $f -o /tmp/nat/obj/$(basename $f .c).o"; done | xargs -P 12 -I{} sh -c '{}'
W="-std=gnu11 -g -O1 -fsanitize=address,undefined -Wall -Wextra -Wno-misleading-indentation -Wno-missing-field-initializers"
cc $W -include /tmp/nat/c.h -DRORY_TEST -DPUERTO_HTTP=28080 -DPUERTO_TLS=28443 -DUID_WEB=1000 -DUID_PANEL=$(id -u) '-DARCHIVOS="/tmp/nat/arch/"' '-DCLAVE_TLS="/tmp/nat/data/web-tls"' '-DDISCO="/tmp"' $MI servicios/rory-web.c /tmp/nat/obj/*.o -o /tmp/nat/rory-web
cc $W -Iorigen -Iservicios servicios/rory-panel.c servicios/comun.c origen/engine/json.c origen/device/sha256.c -lm -o /tmp/nat/rory-panel
