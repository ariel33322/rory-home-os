B=/busybox; phy=$($B basename "$($B readlink /sys/class/net/wlan1/phy80211)")
$B echo $$ >/hw/casa.pid
$B nsenter -t 1 -n /usr/sbin/iw phy $phy set netns $$; $B nsenter -t 1 -n $B ip link set eth0 netns $$
$B ip link set lo up; $B ip link set eth0 up; $B ip addr add 10.0.2.15/24 dev eth0; $B ip link set wlan1 up; $B ip addr add 192.168.77.1/24 dev wlan1
(while :; do /usr/sbin/hostapd /hostapd.conf; $B sleep 1; done) >/hw/hostapd.log 2>&1 &
/aparato dhcp wlan1 >/hw/dhcp.log 2>&1 &
$B ntpd -n -l -I wlan1 -p 127.0.0.1 >/dev/null 2>&1 &
/aparato relevo 192.168.77.20 32650 &
/aparato relevo 192.168.77.20 80 8080 &
/aparato relevo 192.168.77.20 443 8443 &
# «Internet»: una dirección pública de ejemplo que sale de la máquina por internet.py
$B ip addr add 203.0.113.10/32 dev lo; /aparato dns 203.0.113.10 &
/aparato relevo 10.0.2.100 443 &
wait
