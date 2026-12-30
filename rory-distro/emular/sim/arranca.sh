# Se ejecuta (con «.») dentro del init real, justo antes de entregar el mando a la ranura: las herramientas del aparato simulado
# viven en su propia raíz en memoria y sobreviven al cambio.
mkdir -p /run/sim; $BB mount -t tmpfs -o mode=0755 tmpfs /run/sim; cp -a /sim/raiz/. /run/sim/
mkdir -p /run/sim/dev /run/sim/proc /run/sim/sys /run/sim/hw /run/sim/tmp
for d in dev proc sys; do $BB mount --bind /$d /run/sim/$d; done
$BB mkdir -p /dev/snd; $BB mdev -s
if [ -e /newroot/etc/rory/equipo.conf ]; then $BB mount --bind /run/sim/hw/equipo.conf /newroot/etc/rory/equipo.conf; fi
$BB setsid $BB chroot /run/sim /busybox sh /sim.sh </dev/null >/dev/console 2>&1 &
