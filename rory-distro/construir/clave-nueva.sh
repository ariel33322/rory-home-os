#!/bin/sh
# clave-nueva.sh: crea tu propia clave para firmar actualizaciones y deja la parte pública en la imagen.
# La privada queda en ~/.config/rory-home/actualizar.pem, fuera del repositorio. Si ya existe, no la cambia.
set -eu
P=$(cd "$(dirname "$0")/.." && pwd); K=$HOME/.config/rory-home/actualizar.pem; S=$P/sistema/raiz/etc/rory/actualizar.pub
umask 077; mkdir -p "$(dirname "$K")"
[ -f "$K" ] || openssl ecparam -name prime256v1 -genkey -noout -out "$K"
umask 022; h=$(openssl ec -in "$K" -pubout -conv_form uncompressed -outform DER 2>/dev/null | tail -c 65 | od -An -v -tx1 | tr -d ' \n')
[ "${#h}" = 130 ] && [ "${h#04}" != "$h" ] || { echo 'La clave no es P-256' >&2; exit 1; }
printf '%s\n' "$h" >"$S"; echo "Clave pública escrita en $S"
