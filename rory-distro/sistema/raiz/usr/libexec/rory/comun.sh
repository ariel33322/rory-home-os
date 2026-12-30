PATH=/usr/sbin:/usr/bin:/sbin:/bin; export PATH; umask 022
D=/data/rory; . /etc/rory/equipo.conf
di() { echo "<14>rory: $*" >/dev/kmsg 2>/dev/null; echo "[$(cut -d' ' -f1 /proc/uptime)] $(basename "$0"): $*" >>/run/rory/registro.log; }
