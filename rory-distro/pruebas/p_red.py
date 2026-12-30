#!/usr/bin/env python3
"""El guion «red» de verdad con un Wi-Fi de mentira y el reloj acelerado: cuánto tarda en volver y cuántas veces lo intenta.
p_red.py [GUION]. Compara con otro guion si se le da. No toca la red de este equipo: todas las órdenes son funciones."""
import re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
P = Path(__file__).resolve().parents[1]
# Modelo: K=reloj. AP=1 si hay router. Tipos de corte: router (wpa busca solo), suelto (DISCONNECTED: solo «reconnect» o reinicio), atascado (solo reinicio)
FALSO = r'''
D=$Z; HORA=prueba; L() { read -r K <$Z/K; }
reg() { L; echo "$K $*" >>$Z/reg; }
di() { reg "di $*"; }
w() { # estado de wpa_supplicant según el modelo, en $S
	L; if [ $K -ge $CORTE ] && [ ! -e $Z/cortado ]; then : >$Z/cortado; : >$Z/une; [ $TIPO = router ] || : >$Z/mudo; fi
	U=; read -r U <$Z/une
	if [ $K -ge $CORTE ] && [ $K -lt $VUELVE ]; then S=SCANNING; [ -z "$U" ] || : >$Z/une; [ ! -e $Z/mudo ] || S=DISCONNECTED; return; fi
	if [ -e $Z/mudo ]; then S=DISCONNECTED; return; fi
	[ -n "$U" ] || { U=$((K + ASOCIA)); echo $U >$Z/une; }
	S=SCANNING; [ $K -lt $U ] || S=COMPLETED; }
sleep() { L; K=$((K + ${1%.*})); echo $K >$Z/K; w; O=down; [ $S = SCANNING ] || [ $S = DISCONNECTED ] || O=up; echo $O >$Z/net/wlan0/operstate; [ $K -lt $FIN ] || kill -9 $YO; }
wpa_cli() { case "$*" in *reconnect) reg reconnect; [ $TIPO != suelto ] || rm -f $Z/mudo;; *status) w; echo "wpa_state=$S";; esac; }
wpa_supplicant() { reg arranca_wpa; : >$Z/p.wpa_supplicant; : >$Z/une; [ ! -e $Z/mudo ] || rm -f $Z/mudo; }
udhcpc() { : >$Z/p.udhcpc; }; ntpd() { : >$Z/p.ntpd; }
pidof() { [ -e $Z/p.$1 ]; }
killall() { if [ "$1" = -USR1 ]; then reg renueva; else [ ! -e $Z/p.$1 ] || rm -f $Z/p.$1; fi; return 0; }
ip() { case "$*" in *"addr show"*) w; [ $S = COMPLETED ] && [ $K -ge $((U + DHCP)) ] && echo "    inet 10.0.0.9/24";; esac; return 0; }
'''
def corre(guion, tipo, corte, vuelve, fin, asocia=4, dhcp=3):
    z = Path(tempfile.mkdtemp()); (z / 'net/wlan0').mkdir(parents=True); (z / 'red').mkdir(); (z / 'red/wifi.conf').write_text('network={\n}\n'); (z / 'K').write_text('0\n'); (z / 'une').write_text(''); (z / 'net/wlan0/operstate').write_text('down\n')
    s = guion.read_text(); s = s.replace('. /usr/libexec/rory/comun.sh', FALSO).replace('/run/rory', str(z)).replace('/sys/class/net', str(z / 'net')).replace('/usr/libexec/rory/cortafuegos', 'true'); s, n = re.subn(r'ahora\(\) \{.*?\}\n', 'ahora() { L; echo $K; }\n', s); assert n == 1
    subprocess.run(['sh', '-c', f'YO=$$; {s}'], env=dict(PATH='/usr/bin:/bin', Z=str(z), TIPO=tipo, CORTE=str(corte), VUELVE=str(vuelve), FIN=str(fin), ASOCIA=str(asocia), DHCP=str(dhcp)), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    r = [(int(l.split(' ', 1)[0]), l.split(' ', 1)[1]) for l in (z / 'reg').read_text().splitlines()]; subprocess.run(['rm', '-rf', str(z)])
    con = [t for t, q in r if 'con dirección' in q]; return dict(r=r, vuelve=next((t for t in con if t > corte), None), reconecta=sum(q == 'reconnect' and t >= corte for t, q in r), reinicia=sum(q == 'arranca_wpa' and t >= corte for t, q in r), con=con)
if __name__ == '__main__':
    G = P / 'sistema/raiz/usr/libexec/rory/red'; H = 7200
    # nombre: (tipo, corte, vuelve el router, fin)
    C = {'desconectado del todo (como en el Echo)': ('suelto', 100, 100, 500), 'router apagado 60 s': ('router', 100, 160, 700), 'router apagado 10 min': ('router', 100, 700, 1000), 'wpa atascado': ('atascado', 100, 100, 600), 'router apagado 2 h': ('router', 100, 100 + H, 100 + H + 200)}
    with ThreadPoolExecutor(5) as e:
        N = dict(zip(C, e.map(lambda c: corre(G, *c), C.values()))); V = dict(zip(C, e.map(lambda c: corre(Path(sys.argv[1]), *c), C.values()))) if len(sys.argv) > 1 else {}
    for k, (tipo, c, v, f) in C.items():
        for q, X in (('nuevo', N), ('antes', V)):
            if k in X: x = X[k]; print(f'{k:40} {q}: vuelve {x["vuelve"] - v if x["vuelve"] else "nunca"} s después de haber red; reconnect {x["reconecta"]}, reinicios {x["reinicia"]}')
    d = lambda k: N[k]['vuelve'] - C[k][2]
    assert d('desconectado del todo (como en el Echo)') <= 20 and N['desconectado del todo (como en el Echo)']['reinicia'] == 0
    assert d('router apagado 60 s') <= 15 and N['router apagado 60 s']['reinicia'] == 0 and d('router apagado 10 min') <= 20 and d('wpa atascado') <= 145
    l = N['router apagado 2 h']; assert l['vuelve'] and l['reinicia'] <= H / 600 + 3 and l['reconecta'] <= H / 60 + 6; t = [t for t, q in l['r'] if q == 'arranca_wpa' and t > 100]; assert all(b - a >= 230 for a, b in zip(t, t[1:])), t
    print('todo bien; en 2 h sin router los reinicios caen a los', [x - 100 for x in t][:6], '… s')
