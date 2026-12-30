#!/bin/sh
# Con Rory confirmada en la ranura B: quita TECHO5 (ranura A y sus datos) y el paso de instalación. Deja vendor/ (controladores), boot (initramfs) y la red del rescate.
set -eu
S=/store
[ "$(cat /run/techo5/slot)" = b ] && [ "$(cat $S/active)" = b ] && [ "$(cat $S/slots/b.state)" = "trial 3" ] && [ "$(cut -d. -f1 /proc/uptime)" -gt 306 ] && [ -e $S/.techo5-store ] || { echo "FALLA: Rory no está confirmada en B"; exit 1; }
[ -f $S/vendor/lib/modules/mt76x8_wlan.ko ] && grep -q '^network={' /data/rory/red/wifi.conf || { echo "FALLA: faltan controladores o red propia"; exit 1; }
trap 'sync; mount -o remount,ro $S' EXIT
mount -o remount,rw $S
sed -i '/prueba-arranque/d' $S/slots/b/etc/inittab; rm -f $S/slots/b/usr/libexec/rory/prueba-arranque
echo good >$S/slots/b.state.tmp; sync; mv -f $S/slots/b.state.tmp $S/slots/b.state; sync
rm -f $S/slots/a.state; rm -rf $S/slots/a
rm -rf /data/techo5-addons /data/misc/techo5
for f in /data/techo5-linux/* /data/techo5-linux/.[!.]*; do case "$f" in */wpa_supplicant.conf) ;; *) rm -rf "$f";; esac; done
sync; echo "TECHO5 borrado"
