# Raíz del aparato simulado, en memoria y aparte de la de Rory.
B=/busybox; $B mkdir -p /var/run /var/lib/udhcpd /hw/alsps
echo 255 >/hw/max_brightness; [ -e /hw/brightness ] || echo 128 >/hw/brightness; : >/hw/alsps/alsdelay; : >/hw/alsps/alsactive
for p in /sys/class/virtio-ports/*; do [ "$($B cat $p/name)" = rory ] && P=/dev/${p##*/}; done
/aparato "$P" &
n=0; while [ ! -e /hw/listo ] && [ $n -lt 50 ]; do $B sleep 0.1; n=$((n+1)); done
[ -e /hw/sin_casa ] && { wait; exit; }
# La casa: punto de acceso, direcciones y hora, en una red aparte para que solo se llegue a Rory por el Wi-Fi
$B unshare -n $B sh /casa.sh &
wait
