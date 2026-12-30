import sys,os; os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../emular')); sys.path.insert(0,os.getcwd()); sys.argv=['x']
import time; from pruebas import *
d=TRABAJO/'cl'; d.mkdir(parents=True,exist_ok=True); (d/'internet').write_text('real'); m=maquina('cl')
def p(n,c):
    t=time.time()
    try: r=m.sh(c,60,False)
    except Exception as x: r=repr(x)
    print(f'--{n} ({time.time()-t:.1f}s): {r}',flush=True)
try:
    m.lista(300); m.espera(lambda:'con dirección' in m.hw(),300); print('red',round(time.time()-m.t0),flush=True); B='/run/sim/busybox'
    N=f'{B} nsenter -t $(cat /run/sim/hw/casa.pid) -n {B}'; q=f'{B} timeout 3 {B} nslookup -type=a api.open-meteo.com 192.168.77.1 2>&1 | grep -c 203.0.113.10'
    IW=f'{B} nsenter -t $(cat /run/sim/hw/casa.pid) -n {B} nsenter -m -t $(cat /run/sim/hw/casa.pid) /usr/sbin/iw dev wlan1 station dump 2>&1 | grep -E "inactive|tx packets|tx retries|tx failed|authorized|signal:|connected"'
    est=f'{N} ip neigh | grep 77; ip neigh | grep 77; {N} cat /proc/net/udp | grep 0035 | cut -c30-60'
    p('ahorro','cat /run/sim/hw/ahorro.log; cat /run/sim/hw/dhcp.log | tail -5; tail -12 /run/sim/hw/hostapd.log; tail -15 /run/rory/wpa.log; cat /proc/net/wireless'); p('iw',IW)
    for k in range(14):
        t=time.time()
        try: r=m.sh(f'cat /proc/uptime; echo dns; {q}; {est}',40,False)
        except Exception as x: r=repr(x)
        print(k,round(time.time()-t,1),r.replace('\n',' | '),flush=True)
        if k==9: p('vecino fijo',f'{N} ip neigh replace 192.168.77.20 lladdr $(cat /sys/class/net/wlan0/address) dev wlan1 nud permanent')
    p('iw',IW); p('dmesg','dmesg | tail -25'); p('red','grep -E "red:|clima" /run/rory/registro.log')
finally: m.apaga(True)
