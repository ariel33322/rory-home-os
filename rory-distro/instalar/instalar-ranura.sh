#!/bin/sh
# Instala Rory Home OS en la ranura B desde TECHO5 (ranura A en marcha). Mismos pasos de escritura que slotctl. No toca A, vendor ni boot.
# Deja B activa con tres intentos: si Rory no llega a confirmarse (5 min) en ninguno, el initramfs vuelve a la ranura A.
set -eu
I=/run/rory-inst; S=/store; B=$S/slots/b
[ "$(cat /run/techo5/slot)" = a ] && [ "$(cat $S/active)" = a ] && [ "$(cat $S/slots/a.state)" = good ] || { echo "FALLA: la ranura A no es la que está en marcha y buena"; exit 1; }
[ -e $S/.techo5-store ] && [ -d $S/vendor/lib ] && [ "$(sha256sum <$I/rory-os.tar.gz | cut -d' ' -f1)" = "$1" ] || { echo "FALLA: almacén o suma"; exit 1; }
pon() { printf '%s\n' "$2" >"$1.tmp"; sync; mv -f "$1.tmp" "$1"; }
trap 'sync; mount -o remount,ro $S' EXIT
mount -o remount,rw $S
pon $S/slots/b.state bad; rm -rf $B; mkdir -p $B
tar -xzf $I/rory-os.tar.gz -C $B
[ -L $B/sbin/init ] && [ -x $B/usr/sbin/rory-hw ] && [ -x $B/usr/libexec/rory/arranque ] || { echo "FALLA: faltan archivos"; exit 1; }
sync; echo 3 >/proc/sys/vm/drop_caches
echo "suma $(cd $B && find . -type f | LC_ALL=C sort | while read -r f; do sha256sum "$f"; done | sha256sum | cut -d' ' -f1)"
cp $I/prueba-arranque $B/usr/libexec/rory/prueba-arranque; chmod 755 $B/usr/libexec/rory/prueba-arranque
echo '::once:/usr/libexec/rory/prueba-arranque' >>$B/etc/inittab
pon $S/slots/b.state "trial 3"; pon $S/active b
echo "instalada en B: $(cat $B/etc/techo5-release), $(cat $S/slots/b.state); activa: $(cat $S/active)"
