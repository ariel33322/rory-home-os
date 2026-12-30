#!/bin/sh
# p_voz_local.sh [SALIDA.pcm]: compila la voz local para esta PC (lo propio con ASan y UBSan) y la prueba.
set -e; P=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
for f in "$P"/voz/local/pico/*.c; do echo "$f"; done | xargs -P 8 -I{} sh -c 'cc -O2 -w -fno-strict-aliasing -fwrapv -c "$1" -o "$2/$(basename "$1" .c).o"' _ {} "$T"
cc -std=gnu11 -g -O1 -Wall -Wextra -Wno-misleading-indentation -fsanitize=address,undefined -I"$P" -I"$P/voz/local/pico" "$P/voz/echo/local.c" "$P/pruebas/p_voz_local.c" "$T"/*.o -lm -o "$T/p"
ASAN_OPTIONS=detect_leaks=0 "$T/p" "$P/voz/local" "${1:-$T/s.pcm}"
