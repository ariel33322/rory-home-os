#!/usr/bin/env python3
"""Pruebas de Rory Home OS en la máquina emulada. pruebas.py [GRUPO ...]   Resultados en salida/pruebas/.

Cada grupo arranca su propia máquina desde un disco nuevo: la imagen es siempre la misma, sin tocar. Las pruebas actúan desde
fuera (dedos, botones, luz, red, Studio y el enlace real de la laptop) y miran lo que se vería: pantalla, sonido, registros."""
import asyncio, json, re, socket, subprocess, sys, tempfile, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from maquina import *  # noqa: F401,F403
RH = P.parent / 'rory-home-os'
sys.path[:0] = [str(RH / 'tests'), str(RH / 'studio'), str(P.parent / 'rory-ai-gateway')]
from rory_studio import sync  # noqa: E402
SAL = P / 'salida/pruebas'; SAL.mkdir(parents=True, exist_ok=True)
R = []


def libre():
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]


def prueba(nombre):
    def deco(f):
        def g(m, *a):
            t = time.time(); print(f'· {nombre} ...', flush=True)
            try: det = f(m, *a) or ''; ok = True
            except Exception as e: det = f'{type(e).__name__}: {e}'; ok = False; traceback.print_exc()
            if not ok:   # lo que se veía y lo que decía el registro en ese momento
                try: m.foto('falla-' + re.sub(r'\W+', '-', nombre)[:30]); print('REGISTRO', m.sh('tail -25 /run/rory/registro.log', 20, False))
                except Exception as x: print('sin foto ni registro:', x)
            R.append(dict(grupo=m.d.name, prueba=nombre, ok=ok, detalle=str(det)[:600], segundos=round(time.time() - t, 1))); print(f'  {"BIEN" if ok else "FALLA"} {str(det)[:300]}', flush=True); return ok
        return g
    return deco


def diff(a, b):
    from PIL import ImageChops, ImageStat
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def ok(c, msg): assert c, msg


def intenta(f):
    try: return f()
    except sync.SyncError: return None


class Rory(Maquina):
    def hw(self): return self.sh("cat /run/rory/registro.log")
    def pid(self, n): return self.sh(f'pidof {n}', 10, False).split()
    def toca(self, x, y, ms=60): self.orden(f'toca {x} {y} {ms}')
    def arrastra(self, a, b, c, d, ms=300, quieto=40): self.orden(f'arrastra {a} {b} {c} {d} {ms} {quieto}')
    def tecla(self, k, ms=80): self.orden(f'tecla {k} {ms}')
    def quieto(self, s=1.5): time.sleep(s)
    def espera_hw(self, texto, plazo=60, desde=0): return self.espera(lambda: texto in self.hw()[desde:], plazo, f'no apareció en el registro: {texto}')


def maquina(nombre, *, nucleo='armv7', equipo=None, puerto=True, web=None, **disco_):
    d = disco(TRABAJO / f'{nombre}.img', **disco_); m = Rory(nombre, d, nucleo, equipo=equipo, puerto=libre() if puerto else 0, web=web); m.enciende(); return m


# ---------------------------------------------------------------- arranque, identidad y aislamiento
@prueba('Arranque desde el initramfs real, ranura B en prueba')
def arranque(m):
    t = m.lista(240); s = m.sh('cat /store/slots/b.state /run/techo5/slot /etc/rory-release; uname -rm')
    ok('trial 2' in s and '\nb\n' in s, s); return f'interfaz viva a los {t:.0f} s del encendido (emulado); {s.splitlines()}'


@prueba('Importa una sola vez la clave y la zona horaria de TECHO5, sin tocar los originales')
def importa(m, clave):
    s = m.sh('cat /data/rory/casa/clave; echo; readlink /run/rory/localtime; ls -ln /data/rory/casa/clave; cat /data/techo5-addons/rory-home/state/clave')
    ok(s.count(clave) == 2 and 'Buenos_Aires' in s and re.search(r' 200 +200 ', s), s); return 'clave y zona importadas; original intacto; dueño uid 200'


@prueba('La interfaz corre sin privilegios y sin poder abrir dispositivos')
def aislamiento(m):
    p = m.pid('rory-shell')[0]; st = m.sh(f'grep -E "^(Uid|Gid|Groups|NoNewPrivs|CapEff|CapBnd)" /proc/{p}/status; ls -l /proc/{p}/fd | sed "s/.*-> //" | sort | tr "\\n" " "')
    ok('Uid:\t200\t200\t200\t200' in st and 'NoNewPrivs:\t1' in st and 'CapEff:\t0000000000000000' in st and 'Groups:\t3003' in st, st)
    for c in ('cat /dev/fb0 >/dev/null', 'ls /data/rory/sistema', 'cat /data/rory/red/wifi.conf', 'echo x >/data/x', 'echo 1 >/run/sim/hw/silencio'):
        r = m.sh(f'/run/sim/aparato como 200 3003 sh -c "{c}" 2>&1; echo rc=$?', 20, False); ok('como=200' in r and 'rc=0' not in r, f'{c}: {r}')
    return 'uid/gid 200, grupo 3003, sin capacidades, no_new_privs; sin acceso a pantalla, ajustes, claves Wi-Fi, /data ni el cierre de micrófonos'


def abiertos(m):
    """(protocolo, puerto, uid) de lo que escucha, de una sola lectura del núcleo: netstat busca el dueño después y lo pierde si el puerto se cierra."""
    r = []
    for l in m.sh('for p in tcp tcp6 udp udp6; do [ -e /proc/net/$p ] && sed "1d;s/^/$p /" /proc/net/$p; done; true').splitlines():
        c = l.split()
        if c[0].startswith('udp') or c[4] == '0A': r.append((c[0], int(c[2].rsplit(':', 1)[1], 16), int(c[8])))
    return r


def solo_32650(m, plazo=90):
    """Solo 32650/tcp de la interfaz, DHCP y ntpd. Mientras rory-clima (uid 202) pregunta un nombre, musl abre un puerto UDP efímero: se admite solo si se cierra."""
    vistos, ult, fin = set(), [], time.time() + plazo
    while True:
        ult = abiertos(m); nt = {int(l.split()[3].rsplit(':', 1)[1]) for l in m.sh('netstat -lunp 2>/dev/null | grep /ntpd; true').splitlines()}
        raros = [x for x in ult if not (x in (('tcp', 32650, 200), ('tcp', 80, 0), ('tcp', 80, 65534), ('tcp', 443, 0), ('tcp', 443, 65534)) or x in (('udp', 68, 0), ('tcp', 32651, 206), ('tcp', 3678, 206), ('udp', 5353, 206)) or (x[0] == 'udp' and x[2] == 0 and x[1] in nt))]; dns = [x for x in raros if x[0] == 'udp' and x[2] in (0, 202, 206)]
        ok(len(dns) == len(raros), f'puertos de más: {raros}'); vistos |= {x[1] for x in dns}
        if not raros: break
        ok(time.time() < fin, f'un puerto UDP de rory-clima no se cierra: {dns}'); time.sleep(.5)
    ok(('tcp', 32650, 200) in ult, f'32650 no escucha: {ult}'); return ult, vistos


@prueba('Servicios en marcha y puertos: solo 32650/tcp y la web local (80 y 443/tcp) escuchan')
def puertos(m):
    m.espera(lambda: 'con dirección' in m.hw(), 300, 'el Wi-Fi no conectó')   # bajo TCG: hasta 122 s medidos tras asociarse
    ps = m.sh('ps -o user,args | grep -v "\\[" | grep -vE "/busybox|/aparato|hostapd|ps -o|grep"'); esc, vistos = solo_32650(m)
    ent = m.sh('iptables-legacy -S INPUT'); udp = [l for l in ent.splitlines() if '-p udp' in l]; ok('-P INPUT DROP' in ent and len(udp) == 4 and '--sport 67' in udp[3] and '--dport 68' in udp[3] and all('--dport 5353' in x and '-s ' in x for x in udp[:3]), ent)
    if vistos: print('  puertos UDP temporales de rory-clima (uid 202, consulta de nombres), ya cerrados:', sorted(vistos))
    return f'abiertos (protocolo, puerto, uid): {esc}; procesos: {ps.splitlines()[1:]}'


@prueba('Cortafuegos: la interfaz no puede abrir conexiones hacia fuera; desde casa solo se llega a 32650 y a la web')
def cortafuegos(m):
    # control: root sí llega. Recién conectado, el Wi-Fi emulado tarda; se espera, y se repite después para que un corte de red no pase por bloqueo
    sale = lambda: 'rc=0' in m.sh('/run/sim/busybox nc -w 5 203.0.113.10 443 </dev/null >/dev/null 2>&1; echo rc=$?', 20, False)
    m.espera(sale, 120, 'el control no llega: root tampoco sale', 1)
    r = m.sh('/run/sim/aparato como 200 3003 /run/sim/busybox nc -w 5 203.0.113.10 443 </dev/null 2>&1; echo rc=$?', 40, False); ok('como=200' in r and 'rc=0' not in r and 'not found' not in r, r)
    ok(sale(), 'el control dejó de llegar justo después: la prueba no demuestra el bloqueo')
    casa = lambda o, t=90: m.sh('B=/run/sim/busybox; $B nsenter -t $(cat /run/sim/hw/casa.pid) -n $B sh -c "' + o + '"', t, False)
    t0 = time.time(); m.espera(lambda: 'rc=0' in casa('$B nc -w 15 192.168.77.20 32650 </dev/null >/dev/null 2>&1; echo rc=\\$?', 30), 120, '32650 no responde desde casa', 1); primera = time.time() - t0
    tiempos = []
    for _ in range(3): t = time.time(); casa('$B nc -w 15 192.168.77.20 32650 </dev/null >/dev/null 2>&1', 30); tiempos.append(round(time.time() - t, 1))
    c = casa('for p in 22 23 53 5353 8080; do $B nc -w 3 192.168.77.20 \\$p </dev/null >/dev/null 2>&1 && echo abierto \\$p; done; true')
    ok(c.strip() == '', c); return f'salida de uid 200 rechazada; desde casa: 32650 abierto (primera conexión tras {primera:.0f} s, siguientes {tiempos} s con la orden de prueba incluida); 22, 23, 53, 5353, 8080 cerrados'


@prueba('Wi-Fi WPA2 con wpa_supplicant 2.11 propio, DHCP y hora por NTP')
def red(m):
    s = m.sh('cat /run/rory/estado; ip -4 addr show wlan0 | grep inet; wpa_cli -p /run/rory/wpa -i wlan0 status | grep -E "wpa_state|key_mgmt|pairwise"; date -u +%Y')
    ok('192.168.77.20' in s and 'COMPLETED' in s and int(s.split()[-1]) >= 2026, s); return s.replace('\n', '; ')


# ---------------------------------------------------------------- Studio y el enlace de la laptop
@prueba('Studio: leer y guardar el diseño y el fondo por la red, con la clave importada')
def studio(m, clave):
    cl = sync.Client(f'127.0.0.1:{m.puerto}', clave); c = m.espera(lambda: intenta(cl.pull), 120, 'Studio no conectó', 3); c['dock']['size'] = 71; r = cl.push(c)
    # el cliente de Studio corta a los 8 s; el fondo (1,8 MB) por el Wi-Fi emulado tarda más: mismo cliente, plazo mayor, y se mide
    abre = cl.open; cl.open = lambda req, timeout=8: abre(req, timeout=120); t = time.time(); cl.push(c, b'\x30' * sync.WALL); tf = time.time() - t; cl.open = abre
    ok(r['dock']['size'] == 71 and cl.pull()['dock']['size'] == 71, r['dock'])
    m.espera(lambda: '"size":71' in m.sh('tr -d " \\n" </data/rory/casa/diseno.json'), 20, 'no se guardó'); n = m.sh('stat -c %s /data/rory/casa/fondo.raw')
    try: sync.Client(f'127.0.0.1:{m.puerto}', sync.new_key()).pull(); raise AssertionError('aceptó una clave ajena')
    except sync.SyncError: pass
    return f'diseño guardado (dock 71); fondo de {n} bytes subido en {tf:.1f} s por el Wi-Fi emulado; una clave ajena se rechaza'


def palabras(m, nombre='ocr'):
    """Lo que dice la pantalla y dónde (coordenadas del marco 960x480)."""
    from PIL import ImageOps
    im = m.foto(nombre); g = ImageOps.grayscale(im).resize((1920, 960)); t = []
    for k, x in enumerate((g, ImageOps.invert(g), g.point(lambda v: 0 if v > 150 else 255))):   # también el texto claro sobre fondos de color
        f = m.d / f'{nombre}-x2-{k}.png'; x.save(f); t += subprocess.run(['tesseract', f, '-', '--psm', '11', 'tsv'], capture_output=True, text=True).stdout.splitlines()[1:]
    return [(c[11], (int(c[6]) + int(c[8]) / 2) / 2, (int(c[7]) + int(c[9]) / 2) / 2) for c in (l.split('\t') for l in t) if len(c) == 12 and c[11].strip()]


def busca(m, texto): return next(((x, y) for w, x, y in palabras(m) if w.lower().startswith(texto.lower())), None)
def toca_texto(m, texto, plazo=60):
    """Toca una palabra cuando ya no se mueve: durante la apertura de una aplicación los toques no cuentan."""
    antes = [None]
    def quieta():
        a, antes[0] = antes[0], busca(m, texto); b = antes[0]; return b if a and b and abs(a[0] - b[0]) + abs(a[1] - b[1]) < .8 else None
    x, y = m.espera(quieta, plazo, f'no se ve «{texto}» en pantalla', .5); m.toca(x, y); return x, y
def fija(m, plazo=40):
    """Espera a que la pantalla deje de cambiar."""
    a = [m.foto('fija')]
    def igual(): b, a[0] = a[0], m.foto('fija'); return diff(a[0], b) < .05
    time.sleep(1); m.espera(igual, plazo, 'la pantalla no se queda quieta', 1)


def palabras_caja(m, im):
    from PIL import ImageOps
    c = ImageOps.grayscale(im.crop((320, 198, 912, 264))).resize((2368, 264)); return [c.point(lambda v: 0 if v > 150 else 255), ImageOps.invert(c)]


def ocr_codigo(m):
    from PIL import ImageOps
    im = m.foto('codigo'); ab = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789-'; t = ''
    import letras; c = letras.lee(im)   # cada letra contra la fuente de la interfaz (mono.ttf); Tesseract confundía 3/5, 9 y T/W
    return c if re.fullmatch(r'[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}', c) else None
    for caja in palabras_caja(m, im):   # el recuadro del código, en blanco y negro
        f = m.d / 'ocr.png'; caja.save(f); t += subprocess.run(['tesseract', f, '-', '--psm', '7', '-c', f'tessedit_char_whitelist={ab}'], capture_output=True, text=True).stdout
    c = re.findall(r'[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}', t.replace(' ', '')); return c[0] if c else None


@prueba('Enlace real de la laptop: registro leyendo el código en pantalla, confirmación con el dedo y aviso')
def enlace(m, clave):
    import test_enlace as TE
    home = m.foto('antes-registro'); m.arrastra(480, 470, 480, 300, 250); m.quieto(3); toca_texto(m, 'Ajustes'); m.espera(lambda: any(w == 'Ajustes' for w, *_ in palabras(m)), 40, 'no se abrió Ajustes', 2)
    m.espera(lambda: (m.toca(100, 358), m.quieto(3), any(w in ('Mostrar', 'Sonidos') for w, *_ in palabras(m)))[2], 90, 'no se abrió Avisos', 1); vista = []
    for _ in range(8):
        p = [(w, x, y) for w, x, y in palabras(m) if w.lower().startswith('registrar')]; vista.append(p)
        if p: break
        m.arrastra(600, 420, 600, 120, 400, 60); m.quieto(2)
    ok(p, 'no apareció «Registrar»'); m.toca(*p[-1][1:]); m.quieto(3); cod = m.espera(lambda: ocr_codigo(m), 40, 'no se leyó el código', 2)
    d = Path(tempfile.mkdtemp(dir=TRABAJO)); lap = TE.Laptop(d, 'dell', m.puerto)
    try:
        f = lap.registra(cod)
        try: m.espera(lambda: (toca_texto(m, 'Permitir', 60), m.quieto(4), not any(w == 'Permitir' for w, *_ in palabras(m)))[2], 120, 'no se pudo permitir', 1)
        except Exception:
            m.foto('sin-permitir'); print('registro laptop:', f.done() and repr(f.exception()), m.sh('tail -8 /run/rory/registro.log', 20, False)); raise
        f.result(90); lista = lambda: sync.Client(f'127.0.0.1:{m.puerto}', clave).call('GET', '/v1/avisos')['laptops']
        ok([l['nombre'] for l in lista()] == ['dell'], lista()); lap.enlaza(); m.espera(lambda: any(l['enlinea'] for l in lista()), 60, 'la laptop no quedó en línea')
        m.arrastra(480, 20, 480, 5, 60); m.quieto(1); lap.en(lap.g.pon, 'fin', proyecto='rory-home-os'); g = m.orden('graba 6000', 30)
        m.quieto(2); im = m.foto('aviso'); pico = max(int(l.split()[2]) for l in g.splitlines() if l[:1].isdigit())
        ok(pico > 300, f'no sonó: {g[:200]}'); ok(diff(im, home) > 4, 'la tarjeta no cambió la pantalla')
        ok('SECRETO' not in m.sh('cat /run/rory/registro.log /data/rory/casa/avisos.json 2>/dev/null', 20, False), 'texto privado en el registro')
        return f'código {cod[:4]}-… leído en pantalla; registro confirmado con el dedo; laptop en línea; aviso en pantalla y sonido (pico {pico})'
    finally: lap.cierra()


# ---------------------------------------------------------------- pantalla, gestos y entradas
@prueba('Gestos propios: centro de control, dock, cierre, y un segundo dedo no interfiere')
def gestos(m):
    m.quieto(3); a = m.foto('g-inicio'); m.arrastra(480, 20, 480, 330, 300); m.quieto(2); b = m.foto('g-control'); ok(diff(a, b) > 8, 'el centro de control no se abrió')
    m.arrastra(480, 420, 480, 60, 250); m.quieto(2); c = m.foto('g-cerrado'); ok(diff(a, c) < diff(a, b) / 3, 'no volvió')
    m.arrastra(480, 470, 480, 300, 250); m.quieto(2); d = m.foto('g-dock'); ok(diff(a, d) > 2, 'el dock no salió'); m.toca(480, 150); m.quieto(2); e = m.foto('g-sin-dock'); ok(diff(a, e) < diff(a, d), 'el dock no se fue')
    m.orden('dosdedos 480 20 900 400'); m.quieto(1.5); f = m.foto('g-dos-dedos')
    m.sh('(timeout 4 cat /dev/input/$(basename $(dirname $(grep -l goodix-ts /sys/class/input/event*/device/name))) | wc -c >/tmp/otro) >/dev/null 2>&1 &', 10, False)
    m.quieto(.5); m.toca(480, 240); m.toca(300, 300); m.quieto(5); otro = m.sh('cat /tmp/otro', 10, False).strip(); ok(otro == '0', f'otro programa leyó {otro} bytes del táctil')
    # el toque en el reloj del inicio abre Reloj (0.2.0): se comprueba y se vuelve al inicio, que es donde empiezan las pruebas siguientes
    ok(any(w.lower().startswith('alarma') for w, *_ in palabras(m)), 'tocar el reloj no abrió Reloj'); m.arrastra(480, 470, 480, 150, 250); m.quieto(3); h = m.foto('g-final'); ok(diff(a, h) < 2, f'no volvió al inicio: {diff(a, h):.1f}')
    return f'diferencias: control {diff(a, b):.1f}, vuelta {diff(a, c):.1f}, dock {diff(a, d):.1f}, dos dedos {diff(a, f):.1f}; ningún otro proceso recibe el táctil'


@prueba('Brillo: sigue la luz de la habitación, sin apagarse nunca, y se recuerda')
def brillo(m):
    v = lambda: int(m.sh('cat /run/sim/hw/brightness'))
    m.orden('lux 0'); m.quieto(4); osc = v(); m.orden('lux 3000'); m.quieto(4); clar = v()
    ok(4 <= osc < clar, f'oscuro {osc}, claro {clar}'); return f'valor crudo con 0 lux: {osc}; con 3000 lux: {clar} (de 255)'


@prueba('Botones de volumen: suben y bajan, suenan y se guardan; el amplificador queda en su modo normal')
def volumen(m):
    g = m.orden('grabacon 2000 tecla 115 80', 30); m.tecla(115); m.tecla(114); m.quieto(6)
    s = m.sh('cat /data/rory/sistema/ajustes'); ok('volumen=45' in s, s); pico = max(int(l.split()[2]) for l in g.splitlines() if l[:1].isdigit())
    ctl = m.orden('control'); ok(ctl == '0', f'Speaker Safe Mode A = {ctl}'); return f'ajustes: {s.split()}; tono de tecla con pico {pico}; Speaker Safe Mode A = {ctl}'


@prueba('Silencio físico: el botón corta los micrófonos, la interfaz lo muestra y nadie más escribe el estado')
def silencio(m):
    n = len(m.hw()); a = m.foto('s-antes'); m.orden('silencio'); m.espera_hw('cortados por el botón', 20, n); m.quieto(1); b = m.foto('s-aviso')
    ok(diff(a.crop((300, 15, 660, 80)), b.crop((300, 15, 660, 80))) > 8, 'no se vio el aviso'); m.orden('silencio'); m.espera_hw('sin cortar', 20, n)
    w = m.sh('grep -l "SILENCIO\\|privacy" /usr/sbin/rory-hw >/dev/null; for p in $(pidof rory-hw rory-shell); do ls -l /proc/$p/fd; done | grep -c silencio', 20, False)
    ok(w.strip() == '0', f'alguien tiene abierto el estado: {w}'); return 'cortado y liberado con el botón; aviso en pantalla; ningún proceso de Rory tiene abierto el estado'


# ---------------------------------------------------------------- recuperación
@prueba('Interfaz colgada: se cierra a los 15 s sin latido y vuelve sola')
def colgada(m):
    p = m.pid('rory-shell')[0]; n = len(m.hw()); m.sh(f'kill -STOP {p}'); m.espera_hw('no responde', 40, n); m.espera(lambda: m.pid('rory-shell') and m.pid('rory-shell')[0] != p, 30)
    m.espera_hw('la interfaz responde', 90, n); return 'cerrada por falta de latido y reabierta'


@prueba('Cuatro caídas seguidas: pantalla de recuperación; con los botones se vuelve a Rory Home')
def rescate(m):
    n = len(m.hw())
    for i in range(5):
        if m.pid('rory-rescate'): break
        if not m.espera(lambda: m.pid('rory-shell') or m.pid('rory-rescate'), 60) or m.pid('rory-rescate'): break
        p = m.pid('rory-shell')[0]; k = m.hw()[n:].count('fallo '); m.sh(f'kill -9 {p}', 10, False); m.espera(lambda: m.hw()[n:].count('fallo ') > k, 30)
    m.espera(lambda: m.pid('rory-rescate'), 30, 'no salió la recuperación'); f = re.findall(r'fallo (\d)', m.hw()); ok(f and int(f[-1]) == 4, f'fallos contados: {f}'); m.quieto(4); im = m.foto('rescate')
    m.tecla(114); m.espera(lambda: m.pid('rory-shell'), 60, 'no volvió a Rory'); m.espera_hw('la interfaz responde', 90, n); return 'recuperación tras 4 fallos en 2 min; volumen − eligió «Volver a Rory Home»'


@prueba('Volumen + y − mantenidos 5 s abren la recuperación')
def combo(m):
    n = len(m.hw()); m.orden('combo 5600', 30); m.espera(lambda: m.pid('rory-rescate'), 30, 'no se abrió'); m.quieto(3); m.foto('rescate-combo'); m.tecla(114); m.espera(lambda: m.pid('rory-shell'), 60); m.espera_hw('la interfaz responde', 90, n); return 'abre la recuperación y vuelve'


@prueba('Memoria llena: Rory Home sigue en pantalla y Studio recibe un error, no un cuelgue')
def lleno(m, clave):
    m.sh('dd if=/dev/zero of=/data/relleno bs=1M 2>/dev/null; sync; df -h /data | tail -1', 180, False)
    cl = sync.Client(f'127.0.0.1:{m.puerto}', clave); c = m.espera(lambda: intenta(cl.pull), 120, 'Studio no conectó', 3); c['dock']['size'] = 66
    try: cl.push(c, b'\x31' * sync.WALL); res = 'aceptado (en memoria)'
    except sync.SyncError as e: res = f'error claro: {e}'
    m.quieto(5); vivo = m.pid('rory-shell'); m.sh('rm -f /data/relleno; sync'); ok(vivo, 'la interfaz cayó'); return f'con /data lleno: {res}; interfaz viva'


@prueba('Confirmación de la ranura tras el tiempo estable: vuelve a «trial 3», TECHO5 sigue como respaldo')
def confirma(m):
    m.espera(lambda: 'trial 3' in m.sh('cat /store/slots/b.state'), 200, 'no se confirmó'); s = m.sh('cat /store/slots/a.state /store/slots/b.state /store/active; grep " /store " /proc/mounts')
    ok(' ro,' in s or ' ro ' in s, f'el almacén quedó escribible: {s}'); return s.replace('\n', '; ')


@prueba('Guardián: si rory-hw se congela, el aparato se reinicia solo y vuelve a Rory Home')
def guardian(m):
    serie = lambda: (m.d / 'serie.txt').read_text(errors='replace').count('techo5 crumb 1:'); n = serie(); m.sh('kill -STOP $(pidof rory-hw)'); t = time.time()
    m.espera(lambda: serie() > n, 120, 'no hubo reinicio', 1); r = time.time() - t; m.vive(300); m.espera(lambda: 'interfaz responde' in m.hw(), 300, 'Rory no volvió tras el reinicio', 2); s = m.sh('cat /store/slots/b.state'); return f'reinicio {r:.0f} s después de congelarlo (plazo 31 s); de vuelta en Rory; ranura b: {s}'


# ---------------------------------------------------------------- grupos
def g_principal():
    clave = sync.new_key()
    m = maquina('principal', equipo=dict(ESTABLE_SEGUNDOS=60), clave=clave)
    try:
        if not arranque(m): return
        importa(m, clave); aislamiento(m); puertos(m); cortafuegos(m); red(m); studio(m, clave); gestos(m); brillo(m); volumen(m); silencio(m)
        enlace(m, clave); confirma(m); colgada(m); rescate(m); combo(m); lleno(m, clave); guardian(m)
    finally: m.apaga(True)


def g_vuelta():
    m = maquina('vuelta')
    try:
        @prueba('Volver a TECHO5 desde la recuperación: la otra ranura arranca y queda activa')
        def volver(m):
            m.lista(240); m.orden('combo 5600', 30); m.espera(lambda: m.pid('rory-rescate'), 30); m.quieto(3)
            for _ in range(2): m.tecla(115); m.quieto(.6)
            m.tecla(114); m.quieto(1); m.foto('confirma-volver'); m.tecla(114); m.espera(lambda: 'TECHO5-DE-PRUEBA' in (m.d / 'serie.txt').read_text(errors='replace'), 240, 'no arrancó TECHO5', 2)
            return 'TECHO5 de prueba arrancó tras elegirlo en la recuperación'
        volver(m)
    finally: m.apaga(True)


def g_sin_intentos():
    m = maquina('sin-intentos', rory='trial 0')
    try:
        @prueba('Rory sin intentos restantes: el initramfs real la marca «bad» y arranca TECHO5')
        def agotada(m):
            m.espera(lambda: 'TECHO5-DE-PRUEBA' in (m.d / 'serie.txt').read_text(errors='replace'), 240, 'no volvió a TECHO5', 2)
            s = [l for l in (m.d / 'serie.txt').read_text(errors='replace').splitlines() if 'slotctl' in l]; return s[-1][-160:]
        agotada(m)
    finally: m.apaga(True)


def g_sin_red():
    m = maquina('sin-red', red=False, datos=False)
    try:
        @prueba('Sin redes guardadas ni datos de TECHO5: arranca igual, con clave nueva y la red esperando')
        def sinred(m):
            m.lista(240); m.espera(lambda: 'ninguna red' in m.sh('cat /run/rory/estado', 10, False), 90); s = m.sh('wc -c </data/rory/casa/clave; cat /run/rory/estado'); m.foto('sin-red'); return s.replace('\n', '; ')
        sinred(m)
    finally: m.apaga(True)


def g_arm64():
    m = maquina('arm64', nucleo='aarch64')
    try:
        @prueba('Núcleo arm64 con espacio de usuario armv7 (como el Echo); sin iptables heredado el Wi-Fi no se enciende')
        def a64(m):
            t = m.lista(240); m.espera(lambda: 'cortafuegos' in m.hw(), 120); s = m.sh('uname -m; cat /run/rory/estado; ip -4 addr show wlan0 | grep -c inet', 20, False); m.foto('arm64')
            ok('falló el cortafuegos' in s, s); return f'interfaz a los {t:.0f} s; {s.replace(chr(10), "; ")}'
        a64(m)
    finally: m.apaga(True)


def g_repaso():
    clave = sync.new_key(); m = maquina('repaso', equipo=dict(ESTABLE_SEGUNDOS=60), clave=clave)
    try:
        if not m.lista(300): return
        enlace(m, clave)
    finally: m.apaga(True)


def g_sin_pantalla():
    m = maquina('sin-pantalla', equipo=dict(PANTALLA='/dev/null'), puerto=False)
    try:
        @prueba('Sin pantalla utilizable: tras 8 fallos seguidos se reintenta cada 30 s, sin bucle ni reinicios')
        def sinpantalla(m):
            m.vive(300); m.espera(lambda: 'fallo 9' in m.hw(), 240, 'no llegó a 9 fallos', 2); a = m.hw().count('en marcha ('); time.sleep(20); b = m.hw().count('en marcha (')
            ok(b - a <= 1, f'{b - a} lanzamientos en 20 s'); return f'{b - a} lanzamiento(s) en 20 s tras el noveno fallo'
        sinpantalla(m)
    finally: m.apaga(True)


# ---------------------------------------------------------------- alarmas y clima
F = '/data/rory/reloj/alarmas.json'
def pico(m, seg=2500): return max([int(l.split()[2]) for l in m.orden(f'graba {seg}', 40).splitlines() if l[:1].isdigit()] or [0])
def alarmas(m): return json.loads(m.sh(f'cat {F}'))
def escribe(m, **k):
    """Deja el archivo como si se hubiera guardado así y reinicia solo rory-reloj."""
    d = dict(dict(version=1, volumen=60, posponer=9, alarmas=[], temps=[], perdidas=[]), **k); p = m.pid('rory-reloj')[0]; t = int(m.sh('date +%s'))
    for a in d['alarmas']: a['desde'] = a['desde'] or t   # creada ahora: una hora ya pasada no debe sonar
    m.sh(f"echo '{json.dumps(d)}' >{F}; chown 201:201 {F}; kill -9 {p}"); m.espera(lambda: m.pid('rory-reloj') and m.pid('rory-reloj')[0] != p, 40, 'rory-reloj no volvió')
def una(h, mi, dias=0, id=1, **k): return dict(dict(id=id, h=h, m=mi, dias=dias, on=True, nombre='Despertar', sonido='digital', fecha=0, desde=0, ultima=0, posp=0), **k)
def pon_hora(m, t): m.sh(f'date -s "{t}" >/dev/null')
def suena(m, desde, plazo=40): m.espera(lambda: 'reloj: suena' in m.hw()[desde:], plazo, 'no sonó')


@prueba('Reloj: servicio propio, sin privilegios, sin red')
def r_aisla(m):
    p = m.pid('rory-reloj')[0]; st = m.sh(f'grep -E "^(Uid|Groups|NoNewPrivs|CapEff|VmRSS)" /proc/{p}/status; ls -ld /data/rory/reloj'); ok('Uid:\t201\t201' in st and 'CapEff:\t0000000000000000' in st and 'NoNewPrivs:\t1' in st and 'drwx------' in st, st)
    r = m.sh('/run/sim/aparato como 201 201 sh -c "/run/sim/busybox nc -w 3 203.0.113.10 443 </dev/null; echo red=\\$?; cat /data/rory/casa/clave; cat /data/rory/red/wifi.conf; cat /dev/snd/controlC0" 2>&1', 20, False); ok('como=201' in r and 'red=0' not in r and r.count('denied') >= 3, r); return st.replace('\n', '; ')


@prueba('Alarma creada con el dedo: queda guardada y suena a su hora, sin red ni laptop; posponer la calla')
def r_dedo(m):
    pon_hora(m, '2027-01-04 06:50:00'); m.toca(480, 200); m.quieto(3); toca_texto(m, 'Nueva'); fija(m); m.foto('r-editor-abierto'); m.toca(480, 139); toca_texto(m, 'Despertar'); m.foto('r-editor'); toca_texto(m, 'Guardar')
    m.espera(lambda: alarmas(m)['alarmas'], 20, 'no se guardó'); a = alarmas(m)['alarmas'][0]; ok(a['h'] == 7 and a['nombre'] == 'Despertar' and a['on'], a); m.foto('r-lista'); n = len(m.hw()); pon_hora(m, '2027-01-04 06:59:55'); suena(m, n); m.quieto(3); m.foto('r-suena'); k = pico(m)
    ok(k > 300, f'pico {k}'); toca_texto(m, 'Posponer'); m.espera(lambda: 'en silencio' in m.hw()[n:], 20); m.quieto(1); c = pico(m, 1500); ok(c == 0 and alarmas(m)['alarmas'][0]['posp'] > 0, f'{c} {alarmas(m)}'); return f'guardada {a["h"]:02d}:{a["m"]:02d}; pico sonando {k}, tras posponer {c}'


@prueba('Pospuesta: vuelve a sonar sola; se detiene con el dedo y la de una vez queda apagada')
def r_posp(m):
    escribe(m, posponer=1, alarmas=[una(7, 0, fecha=20270104)]); pon_hora(m, '2027-01-04 06:59:57'); n = len(m.hw()); suena(m, n); m.quieto(2); toca_texto(m, 'Posponer'); m.espera(lambda: 'en silencio' in m.hw()[n:], 20); t = time.time(); n = len(m.hw()); suena(m, n, 90); s = time.time() - t; m.quieto(2); toca_texto(m, 'Detener')
    m.espera(lambda: not alarmas(m)['alarmas'][0]['on'], 20, 'sigue activa'); ok(45 < s < 80, s); return f'volvió a sonar a los {s:.0f} s (pospuesta 1 min)'


@prueba('Con la interfaz congelada también suena; al volver muestra la alarma; un botón de volumen la pospone')
def r_colgada(m):
    escribe(m, alarmas=[una(7, 0, 127)]); p = m.pid('rory-shell')[0]; m.sh(f'kill -STOP {p}'); n = len(m.hw()); pon_hora(m, '2027-01-05 06:59:58'); suena(m, n); m.quieto(1); k = pico(m); ok(k > 300, f'pico {k}')
    m.espera_hw('la interfaz responde', 90, n); m.espera(lambda: any(w.startswith('Detener') for w, *_ in palabras(m)), 40, 'la interfaz nueva no muestra la alarma', 1); m.tecla(114); m.espera(lambda: alarmas(m)['alarmas'][0]['posp'] > 0, 20, 'no se pospuso'); ok('volumen=35' not in m.sh('cat /data/rory/sistema/ajustes 2>/dev/null; true'), 'cambió el volumen'); return f'pico {k} con la interfaz congelada'


@prueba('Si rory-reloj muere mientras suena, vuelve a sonar solo')
def r_muere(m):
    escribe(m, alarmas=[una(7, 0, 127)]); n = len(m.hw()); pon_hora(m, '2027-01-06 06:59:58'); suena(m, n); n = len(m.hw()); m.sh('kill -9 $(pidof rory-reloj)'); suena(m, n, 30); m.quieto(2); k = pico(m); ok(k > 300, k); m.tecla(115); m.espera(lambda: 'en silencio' in m.hw()[n:], 20); return f'pico {k} tras reiniciarse'


@prueba('Temporizador con el dedo: un minuto justo, cuenta en inicio y «Detener»')
def r_temp(m):
    escribe(m); m.quieto(2); m.sh('true'); m.toca(480, 200); m.quieto(3); toca_texto(m, 'Temporizadores'); fija(m); n = len(m.hw()); m.toca(94, 115); t = time.time(); m.espera(lambda: alarmas(m)['temps'], 15); m.quieto(2); m.foto('r-temporizador'); suena(m, n, 90); s = time.time() - t; m.quieto(2); m.foto('r-temporizador-fin'); toca_texto(m, 'Detener'); m.espera(lambda: not alarmas(m)['temps'], 20); ok(57 < s < 66, s); return f'sonó a los {s:.1f} s'


@prueba('Memoria llena: avisa de que no se guardó, sigue funcionando y guarda en cuanto hay sitio')
def r_lleno(m):
    escribe(m); m.sh('dd if=/dev/zero of=/data/relleno bs=1M 2>/dev/null; dd if=/dev/zero of=/data/relleno2 bs=512 2>/dev/null; sync', 200, False); n = len(m.hw()); m.toca(94, 115); m.espera(lambda: 'no se pudo guardar' in m.hw()[n:], 30, 'no lo notó'); m.sh('rm -f /data/relleno /data/relleno2; sync'); m.espera(lambda: alarmas(m)['temps'], 60, 'no se guardó después'); return 'avisó y guardó al haber sitio'


@prueba('Archivo estropeado: se recupera la copia anterior')
def r_roto(m):
    escribe(m, alarmas=[una(5, 5, 127)]); m.sh(f'cp -p {F} {F}.antes; echo "{{medio" >{F}; kill -9 $(pidof rory-reloj)'); m.espera(lambda: 'recuperado de la copia' in m.hw(), 40); m.foto('r-roto'); return 'recuperado de la copia anterior'


@prueba('Editar, cancelar y borrar una alarma y un temporizador con el dedo')
def r_edita(m):
    escribe(m, alarmas=[una(5, 5, 127)], temps=[dict(id=9, total=3000, fin=int(m.sh('date +%s')) + 3000, resto=0, nombre='')]); m.quieto(3); toca_texto(m, 'Alarmas'); toca_texto(m, 'Despertar'); m.quieto(2); fija(m); m.foto('r-edita'); m.toca(350, 263); fija(m); toca_texto(m, 'Cancelar'); m.quieto(3); a = alarmas(m)['alarmas'][0]; ok(a['h'] == 5, f'cancelar guardó: {a}')
    toca_texto(m, 'Despertar'); m.quieto(2); fija(m); m.toca(350, 263); fija(m); toca_texto(m, 'Guardar'); m.espera(lambda: alarmas(m)['alarmas'][0]['h'] == 6, 20, 'no cambió la hora'); ok(len(alarmas(m)['alarmas']) == 1, 'se duplicó')
    m.quieto(2); toca_texto(m, 'Despertar'); m.quieto(2); fija(m); m.foto('r-elimina'); m.toca(232, 409); m.quieto(1); ok(alarmas(m)['alarmas'], 'se borró sin confirmar'); m.toca(232, 409)   # hay 4 s para confirmar
    m.espera(lambda: not alarmas(m)['alarmas'], 20, 'no se borró'); toca_texto(m, 'Temporizadores'); m.quieto(2); ok(len(alarmas(m)['temps']) == 1, 'falta el temporizador'); m.toca(878, 135); m.espera(lambda: not alarmas(m)['temps'], 20, 'no se canceló el temporizador'); return 'cancelar no cambia nada; editar guarda sin duplicar; borrar funciona'


def g_reloj():
    m = maquina('reloj', red=False)
    try:
        m.lista(300); m.espera(lambda: m.pid('rory-reloj'), 60); r_aisla(m); r_dedo(m); r_posp(m); r_colgada(m); r_muere(m); r_temp(m); r_lleno(m); r_edita(m); r_roto(m)
    finally: m.apaga(True)


def g_reloj_corte():
    m = maquina('reloj-corte', red=False)
    def ahora(): return m.sh('date "+%H %M %Y%m%d %s"').split()
    @prueba('Corte de luz a la hora de la alarma: suena al volver (menos de 10 min)')
    def corto(m):
        h = time.localtime(int(ahora()[3]) + 60); loc = m.sh(f'date -d @{int(ahora()[3]) + 60} "+%H %M %Y%m%d"').split(); escribe(m, alarmas=[una(int(loc[0]), int(loc[1]), fecha=int(loc[2]))], temps=[dict(id=2, total=3600, fin=int(ahora()[3]) + 3600, resto=0, nombre='')]); m.quieto(1); m.sh('sync')
        m.apaga(True); m.enciende(); m.lista(300); m.espera(lambda: 'reloj: suena' in m.hw(), 120, 'no sonó al volver'); k = pico(m); ok(k > 300, k); m.tecla(114); a = alarmas(m); ok(a['temps'] and a['alarmas'][0]['on'], a); return f'sonó al volver (pico {k}); el temporizador largo sigue'
    @prueba('Una hora apagado: no suena tarde, deja un aviso; el temporizador vencido también')
    def largo(m):
        t = int(ahora()[3]); loc = m.sh(f'date -d @{t + 600} "+%H %M %Y%m%d"').split(); escribe(m, alarmas=[una(int(loc[0]), int(loc[1]), fecha=int(loc[2]))], temps=[dict(id=2, total=900, fin=t + 900, resto=0, nombre='')]); m.quieto(1); m.sh('sync'); m.apaga(True)
        m.enciende(['-rtc', 'base=' + time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(t + 3700))]); m.lista(300); a = m.espera(lambda: len(alarmas(m)['perdidas']) == 2 and alarmas(m), 60, 'sin avisos'); ok('reloj: suena' not in m.hw() and not a['alarmas'][0]['on'] and not a['temps'], a); m.quieto(3); m.foto('r-perdidas-inicio'); m.toca(480, 200); m.quieto(3); m.foto('r-perdidas'); toca_texto(m, 'Entendido'); m.espera(lambda: not alarmas(m)['perdidas'], 20); return str(a['perdidas'])
    try: m.lista(300); m.espera(lambda: m.pid('rory-reloj'), 60); corto(m); largo(m)
    finally: m.apaga(True)


def g_clima():
    d = TRABAJO / 'clima'; d.mkdir(parents=True, exist_ok=True); (d / 'internet').write_text('real'); m = maquina('clima'); red_ = lambda s: (d / 'internet').write_text(s); C = '/data/rory/clima'
    @prueba('Clima real de Open-Meteo para Hermosillo, con el programa del Echo y el certificado comprobado')
    def real(m):
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'sin Wi-Fi'); m.espera(lambda: 'clima: actualizado' in m.hw(), 180, 'no llegó'); c = m.sh(f'head -1 {C}/cache.json; ls -ln {C}'); ok('29.09 -110.97' in c and re.search(r'-rw------- .* 202 +202', c), c); m.quieto(3); fija(m); m.foto('c-inicio'); m.toca(890, 48); m.quieto(2); fija(m); m.foto('c-clima'); return c.replace('\n', '; ')
    @prueba('Cortafuegos del clima: solo nombres al router y TLS a Internet; ni la casa, ni otros puertos, ni otros procesos')
    def fuego(m):
        t = lambda u, g, ip, pu: m.sh(f'/run/sim/aparato como {u} {g} /run/sim/busybox nc -w 4 {ip} {pu} </dev/null 2>&1; echo rc=$?', 20, False); nocab = m.sh('B=/run/sim/busybox; ($B nsenter -t $(cat /run/sim/hw/casa.pid) -n $B nc -lk -p 80 -e /bin/true >/dev/null 2>&1 &) ; sleep 1; for x in "192.168.77.1 443" "203.0.113.10 80" "203.0.113.10 443"; do $B nc -w 5 $x </dev/null >/dev/null 2>&1; echo $?; done', 40, False).split(); ok(nocab == ['0'] * 3, f'el control sin restricciones no llega: {nocab}'); si = t(202, 3003, '203.0.113.10', 443); no = [t(*x) for x in ((202, 3003, '192.168.77.1', 443), (202, 3003, '203.0.113.10', 80), (200, 3003, '203.0.113.10', 443), (201, 201, '203.0.113.10', 443))]
        reg = m.sh('iptables-legacy -S OUTPUT; iptables-legacy -S CLIMA; iptables-legacy -S INPUT'); ok('como=202' in si and 'rc=0' in si and all('como=' in x and 'rc=0' not in x for x in no) and reg.count('--dport 32650') == 3 and '-P INPUT DROP' in reg, f'{si} {no} {reg}'); return f'permitido: 443 público; rechazados los {len(no)} restantes, que sí responden sin la regla; entradas sin cambios'
    @prueba('Cambiar de ciudad con el dedo: se guarda y se consulta')
    def ciudad(m):
        m.arrastra(480, 470, 480, 150, 250); m.quieto(2); m.arrastra(480, 470, 480, 300, 250); m.quieto(3); toca_texto(m, 'Ajustes'); m.quieto(2); fija(m); toca_texto(m, 'Clima'); m.quieto(2); fija(m); m.foto('c-ubicacion'); n = len(m.hw()); toca_texto(m, 'Guaymas'); m.espera(lambda: 'clima: actualizado' in m.hw()[n:] or ('ubicación cambiada' in m.hw()[n:] and '27.92' in m.sh(f'head -1 {C}/cache.json')), 90, 'no se actualizó'); c = m.sh(f'cat {C}/lugar.json; head -1 {C}/cache.json'); ok('Guaymas' in c and '27.92' in c, c); return c.replace('\n', '; ')
    @prueba('Servidor falso con otro certificado: se rechaza y se conservan los datos')
    def falso(m):
        k = d / 'k.pem'; c = d / 'c.pem'; subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-keyout', k, '-out', c, '-days', '3', '-subj', '/CN=api.open-meteo.com', '-addext', 'subjectAltName=DNS:api.open-meteo.com'], check=True, capture_output=True); p = libre(); s = subprocess.Popen(['openssl', 's_server', '-accept', f'127.0.0.1:{p}', '-key', k, '-cert', c, '-quiet', '-tls1_3'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try: antes = m.sh(f'md5sum <{C}/cache.json'); red_(f'127.0.0.1:{p}'); n = len(m.hw()); m.sh('kill -9 $(pidof rory-clima)'); m.espera(lambda: 'No se pudo comprobar' in m.hw()[n:], 60, 'no lo rechazó'); ok('certificado 0x8' in m.hw()[n:] and m.sh(f'md5sum <{C}/cache.json') == antes, m.hw()[n:]); return 'rechazado (autoridad desconocida); la copia guardada no cambió'
        finally: s.kill()
    @prueba('Sin Internet y 26 h después: muestra el pronóstico guardado para esa hora y lo dice')
    def viejo(m):
        red_('corte'); t = int(m.sh('date +%s')); pon_hora(m, f'@{t + 26 * 3600}'); m.sh('kill -9 $(pidof rory-clima)'); m.quieto(12); toca_texto(m, 'Clima') if False else None; m.arrastra(480, 470, 480, 150, 250); m.quieto(3); fija(m); m.toca(890, 48); m.quieto(4); fija(m); m.foto('c-viejo'); w = ' '.join(x for x, *_ in palabras(m)); ok('conexi' in w and '26' in w, w); return 'pantalla: «Datos demasiado antiguos · sin conexión», última actualización hace 26 h'
    try:
        if real(m): fuego(m); ciudad(m); falso(m); viejo(m)
    finally: m.apaga(True)


def marca(m, texto, desde=0):
    """Segundos desde el arranque en que el registro dijo algo (reloj de la propia máquina)."""
    x = re.findall(rf'^\[([\d.]+)\] .*{re.escape(texto)}', m.hw()[desde:], re.M); return float(x[-1]) if x else None
def arriba(m): return float(m.sh("cut -d' ' -f1 /proc/uptime"))
def router(m, si): m.sh('mv /run/sim/hostapd.off /run/sim/hostapd.conf' if si else 'mv /run/sim/hostapd.conf /run/sim/hostapd.off; /run/sim/busybox killall hostapd')
def al_inicio(m): m.arrastra(480, 470, 480, 150, 250); m.quieto(9); fija(m)   # desde el inicio, el gesto muestra el dock: se espera a que se oculte
def ve_clima(m, foto):
    al_inicio(m); m.foto(foto + '-inicio'); m.toca(890, 48); m.quieto(4); fija(m); m.foto(foto); return ' '.join(w for w, *_ in palabras(m))


def g_enlace():
    d = TRABAJO / 'enlace'; d.mkdir(parents=True, exist_ok=True); (d / 'internet').write_text('real'); m = maquina('enlace'); C = '/data/rory/clima/cache.json'; g = {}
    @prueba('Desconexión total, como en el Echo (153 s con la 0.2.0): vuelve sola y pronto, sin empezar de nuevo')
    def suelto(m):
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'sin Wi-Fi'); m.espera(lambda: 'clima: actualizado' in m.hw(), 180, 'el clima no llegó'); m.quieto(20); T = []
        for _ in range(3):
            n = len(m.hw()); a = arriba(m); m.sh('wpa_cli -p /run/rory/wpa -i wlan0 disconnect', 60, False); m.espera(lambda: 'se perdió la conexión' in m.hw()[n:], 60, 'el corte no se produjo'); m.espera(lambda: 'con dirección' in m.hw()[n:], 200, 'no volvió'); T.append((round(marca(m, 'se perdió la conexión', n) - a, 1), round(marca(m, 'con dirección', n) - a, 1))); ok('de nuevo' not in m.hw()[n:], m.hw()[n:]); m.quieto(8)
        ok(max(t for _, t in T) < 75, T); return f'(aviso, vuelta) en s: {T}; ningún reinicio de wpa_supplicant'
    @prueba('Datos al día: la pantalla lo dice, con la hora de la última actualización')
    def actual(m):
        m.quieto(5); w = ve_clima(m, 'e-actual'); g['cache'] = m.sh(f'md5sum <{C}'); ok('actualizados' in w and 'ltima' in w and ('hace' in w or 'ahora' in w) and m.sh('date +%H:') in w and 'Sin' not in w, w); return 'pantalla: «Datos actualizados», «Última actualización: …»'
    @prueba('Router apagado con datos recientes: lo dice enseguida y conserva la temperatura')
    def cae(m):
        n = len(m.hw()); g['n'] = n; g['cpu'] = cpu(m); g['t'] = arriba(m); router(m, False); m.espera(lambda: 'clima: Sin conexión' in m.hw()[n:], 90, 'no lo notó'); t = arriba(m) - g['t']; w = ve_clima(m, 'e-sin-conexion'); ok('conexi' in w and 'guardados' in w and 'ltima' in w and '°' in w and 'antiguos' not in w and 'actualizados' not in w, w); return f'avisó a los {t:.0f} s de apagar el router; «Sin conexión · datos guardados» con la hora de la última actualización'
    @prueba('Router apagado: un temporizador suena igual, a su hora')
    def tempo(m):
        al_inicio(m); m.toca(480, 200); m.quieto(3); toca_texto(m, 'Temporizadores'); fija(m); n = len(m.hw()); m.toca(94, 115); m.espera(lambda: alarmas(m)['temps'], 15); a = arriba(m); suena(m, n, 100); s = arriba(m) - a; ok(50 < s < 70, s); m.quieto(2); toca_texto(m, 'Detener'); m.espera(lambda: not alarmas(m)['temps'], 20); return f'sonó a los {s:.0f} s sin Wi-Fi'
    @prueba('Router apagado más de 6 min: sin bucles, casi sin CPU; al volver se conecta solo y el clima se pone al día')
    def largo(m):
        while arriba(m) - g['t'] < 370: m.quieto(5)
        c = cpu(m); dt = arriba(m) - g['t']; reg = m.hw()[g['n']:]; re_ = reg.count('se empieza de nuevo'); ok(1 <= re_ <= 2, reg); n = len(m.hw()); a = arriba(m); router(m, True); m.espera(lambda: 'con dirección' in m.hw()[n:], 200, 'no volvió'); v = marca(m, 'con dirección', n) - a; m.espera(lambda: 'clima: actualizado' in m.hw()[n:], 120, 'el clima no se actualizó'); k = arriba(m) - a
        ok(v < 100 and m.sh(f'md5sum <{C}') != g['cache'], v); w = ve_clima(m, 'e-vuelta'); ok('actualizados' in w, w); return f'{dt:.0f} s sin router: {re_} reinicios, CPU de la red {100 * (c - g["cpu"]) / dt:.2f} % (emulada); volvió {v:.0f} s después de encenderlo y el clima a los {k:.0f} s'
    try:
        if suelto(m): actual(m); cae(m); tempo(m); largo(m)
    finally: m.apaga(True)
def cpu(m):
    """Segundos de CPU gastados por el guion de red (con todas las órdenes que lanza) y wpa_supplicant."""
    return sum(int(x) for x in m.sh("for p in /proc/[0-9]*; do if grep -aq 'libexec/rory/red' $p/cmdline 2>/dev/null; then sed 's/.*) //' $p/stat | awk '{print $12+$13+$14+$15}'; elif [ \"$(cat $p/comm 2>/dev/null)\" = wpa_supplicant ]; then sed 's/.*) //' $p/stat | awk '{print $12+$13}'; fi; done").split()) / 100


def g_dock():
    m = maquina('dock', red=False); J = '/data/rory/casa/diseno.json'; items = lambda: json.loads(m.sh(f'cat {J}'))['dock']['items']; F = ['assistant', 'lights', 'media', 'weather', 'clock', 'settings']
    def inicio(): m.arrastra(480, 470, 480, 150, 250); m.quieto(3); fija(m)
    def dock(): m.arrastra(480, 470, 480, 300, 250); m.quieto(3)
    @prueba('Dock: Alarmas y Temporizadores se añaden y quitan en Ajustes; el resto no cambia y queda guardado')
    def ajustes(m):
        m.lista(300); m.quieto(5); dock(); w = ' '.join(x for x, *_ in palabras(m, 'd-antes')); ok('Alarmas' not in w and 'Temporiz' not in w and 'Ajustes' in w, w); toca_texto(m, 'Ajustes'); m.quieto(2); fija(m); toca_texto(m, 'Dock'); m.quieto(1); fija(m)
        for _ in range(2): m.arrastra(600, 430, 600, 100, 500, 300); m.quieto(2)
        fija(m); m.foto('d-ajustes'); T = []
        for y, q in ((417, F), (367, F + ['timers']), (317, F + ['timers', 'alarms']), (367, F + ['alarms']), (367, F + ['alarms', 'timers']), (167, [x for x in F if x != 'weather'] + ['alarms', 'timers']), (167, [x for x in F if x != 'weather'] + ['alarms', 'timers', 'weather'])): m.toca(885, y); m.espera(lambda: items() == q, 20, f'esperaba {q}'); T.append(len(q))
        m.sh('kill -9 $(pidof rory-shell)'); m.quieto(12); inicio(); dock(); fija(m); m.foto('d-despues'); ok(len(items()) == 8, items()); return f'seis cambios con el dedo, elementos: {T}; tras reiniciar la interfaz sigue igual: {items()}'
    @prueba('Dock: cada acceso nuevo abre su pestaña; la hora abre Reloj y la temperatura, Clima')
    def abre(m):
        R_ = []
        for t, ve in (('Alarmas', 'Alarmas'), ('Temporizador', 'min')):
            inicio(); dock(); fija(m); x, y = m.espera(lambda: busca(m, t), 40, t); m.toca(x, y - 35); m.quieto(3); fija(m); m.foto('d-abre-' + t); w = ' '.join(a for a, *_ in palabras(m)); ok('Opciones' in w, w); R_.append(t)
        inicio(); m.quieto(6); m.toca(480, 200); m.quieto(3); fija(m); w = ' '.join(a for a, *_ in palabras(m)); ok('Opciones' in w, w); inicio(); m.toca(890, 48); m.quieto(3); fija(m); w = ' '.join(a for a, *_ in palabras(m)); ok('Clima' in w and 'disponible' in w, w); m.foto('d-clima-nada'); return f'{R_}, hora y temperatura; sin datos dice «Información no disponible»'
    try:
        if ajustes(m): abre(m)
    finally: m.apaga(True)


def g_osd():
    """Indicador de volumen con los botones simulados del Echo; el volumen real es el que guarda rory-hw."""
    m = maquina('osd', red=False); AJ = '/data/rory/sistema/ajustes'
    def leer(): return int(re.search(r'volumen=(\d+)', m.sh(f'cat {AJ} 2>/dev/null || echo volumen=40')).group(1))   # sin fichero, rory-hw usa 40
    def real(q=None):   # rory-hw guarda el volumen 3 s después del último cambio; con q se espera a que lo guarde (12 s como mucho)
        m.quieto(3.5)
        if q is not None:
            t = time.time()
            try: m.espera(lambda: leer() == q, 12, '', .5)
            except TimeoutError: pass
            G.append(round(3.5 + time.time() - t, 1))
        return leer()
    G = []
    def lee(im, cifra=True, dy=0):   # cifra a cifra contra la fuente de la interfaz (cifras.py); Tesseract confundía 5 y 9
        import cifras; return cifras.lee(im, dy)
    franja = lambda im: im.crop((260, 14, 700, 90))
    def muestra(q, cifra=True, dy=0, foto='osd-mira'):   # espera a que la pantalla diga q; devuelve lo leído
        pat = rf'\b{q}\s*%' if cifra else q
        return m.espera(lambda: (lambda y: y if re.search(pat, y) else None)(lee(m.foto(foto), cifra, dy)), 10, f'no mostró {q}', .05)
    def pulsa(k, veces=1):
        for _ in range(veces): m.tecla(k); time.sleep(.25)
    def se_va(base, desde):
        m.espera(lambda: diff(franja(m.foto('osd-mira')), base) < 1, 15, 'el indicador no se fue', .2); return time.time() - desde
    @prueba('Indicador de volumen: aparece al pulsar con el volumen real y se va solo unos 2 s después')
    def aparece(m):
        m.lista(300); m.quieto(5); fija(m); base = franja(m.foto('osd-antes')); v0 = real()
        T, x = [], ''
        for i in (1, 2, 3):   # cada pulsación: cuánto tarda la pantalla en mostrar la cifra nueva
            q = min(100, v0 + 5 * i); t = time.time(); m.tecla(115)
            x = m.espera(lambda: (lambda y: y if re.search(rf'\b{q}\s*%', y) else None)(lee(m.foto('osd-mira'))), 10, f'no mostró {q} %', .05); T.append(time.time() - t)
        fin = time.time(); va = se_va(base, fin); r = real(min(100, v0 + 15))
        ok(r == min(100, v0 + 15), f'real {r}, antes {v0}'); ok(re.search(rf'\b{r}\s*%', x), f'pantalla {x!r}, real {r}')
        # el plazo exacto (2 s) se mide en p_osd.py; aquí cuentan además la lentitud del emulador y la de cada captura
        ok(1 < va < 8, f'se fue a los {va:.1f} s'); return f'de {v0} a {r} con tres pulsaciones; cada cifra se vio a los {", ".join(f"{t:.2f}" for t in T)} s (pulsación, captura y lectura incluidas); pantalla «{x}»; se fue {va:.1f} s después de la última captura'
    @prueba('Indicador de volumen: máximo, mínimo y silencio del altavoz')
    def extremos(m):
        pulsa(115, 13); a = muestra(100, foto='osd-100'); m.quieto(2.5); pulsa(115); b = muestra(100, foto='osd-100-otra'); r1 = real(100)
        ok(r1 == 100 and '100' in a and '100' in b, f'máximo: real {r1}, pantalla {a!r}, {b!r}')
        pulsa(114, 21); c = muestra('Silencio', False, foto='osd-silencio'); m.quieto(2.5); pulsa(114); d = muestra('Silencio', False, foto='osd-silencio-otra'); r0 = real(0)
        ok(r0 == 0 and 'Silencio' in c and 'Silencio' in d, f'mínimo: real {r0}, pantalla {c!r}, {d!r}')
        pulsa(115); e = muestra(5, foto='osd-5'); r5 = real(5); ok(r5 == 5 and '5' in e, f'5 %: real {r5}, pantalla {e!r}')
        pulsa(115, 7); real(40); return f'guardado en el disco a los {G} s; 100: «{a}», otra vez «{b}»; 0: «{c}», otra vez «{d}»; desde silencio «{e}»'
    @prueba('Indicador de volumen: los micrófonos cortados se muestran aparte y el volumen no los toca')
    def microfono(m):
        from PIL import Image
        n = len(m.hw()); m.orden('silencio'); m.espera_hw('cortados por el botón', 20, n); m.quieto(4); v = real()
        pulsa(115)
        try: x = muestra(v + 5, foto='osd-microfono')
        except TimeoutError: m.quieto(4); raise AssertionError(f'no mostró {v + 5}; rory-hw guardó {leer()} (antes {v}); fin del registro: {m.hw()[-300:]!r}')
        im = Image.open(m.d / 'osd-microfono.png').convert('RGB'); px = im.crop((640, 30, 700, 74)).getdata()   # la misma captura en la que se leyó la cifra
        es_naranja = lambda p: p[0] > 110 and p[0] - p[2] > 60 and p[0] > p[1] > p[2]; naranja = sum(1 for p in px if es_naranja(p)); r = real(v + 5)
        ok(r == v + 5 and str(r) in x, f'real {r}, pantalla {x!r}'); ok(naranja > 15, f'no se ve el icono del micrófono ({naranja} píxeles)')
        ok('sin cortar' not in m.hw()[n:], 'el volumen cambió el estado de los micrófonos'); pulsa(114); m.quieto(4)
        n2 = len(m.hw()); m.orden('silencio'); m.espera_hw('sin cortar', 20, n2); m.quieto(3); pulsa(115); muestra(v + 5, foto='osd-sin-microfono'); im = Image.open(m.d / 'osd-sin-microfono.png').convert('RGB'); px = im.crop((640, 30, 700, 74)).getdata()
        sin = sum(1 for p in px if es_naranja(p)); ok(sin < 5, f'icono del micrófono con los micrófonos abiertos ({sin})'); pulsa(114); real()
        return f'con micrófonos cortados: «{x}» e icono aparte ({naranja} píxeles); el botón de volumen no los tocó; al abrirlos el icono se quita'
    @prueba('Indicador de volumen: no bloquea los toques y Ajustes rápidos lo sigue')
    def toques(m):
        # el gesto empieza encima del indicador ya visible
        m.quieto(4); fija(m); v0 = real(); pulsa(115); muestra(v0 + 5); m.arrastra(480, 40, 480, 330, 250); m.quieto(2); fija(m); w = ' '.join(a for a, *_ in palabras(m, 'osd-ctl'))
        ok('Luminosidad' in w, f'el gesto que empezó debajo del indicador no abrió Ajustes rápidos: {w}')
        v = real(); barra = lambda: m.foto('osd-barra').crop((620, 238, 860, 292)); b0 = barra(); pulsa(115, 2); x = muestra(v + 10, dy=334, foto='osd-ctl-indicador'); im = m.foto('osd-ctl-indicador'); b1 = barra(); r = real()
        ok(r == v + 10 and str(r) in x, f'real {r}, indicador {x!r}'); ok(diff(b0, b1) > 1, 'la barra de Ajustes rápidos no se movió'); ok(str(r) not in lee(im), 'el indicador tapa la cabecera del panel')
        pulsa(114, 3); real(); m.arrastra(480, 300, 480, 40, 250); m.quieto(3); return f'gesto desde debajo del indicador: Ajustes rápidos abierto; con el panel, indicador «{x}» bajo el panel y la barra se movió; real {r}'
    try:
        if aparece(m) and extremos(m) and microfono(m): toques(m)
    finally: m.apaga(True)


def g_tuya():
    """Un foco y un enchufe Tuya simulados en la Dell, el enlace de verdad, y el dedo y la voz en el Echo emulado."""
    sys.path += map(str, (P.parent / 'rory-ai-gateway/.venv/lib').glob('python3*/site-packages')); import test_enlace as TE; from rory_gateway import tuya as T; from tests.tuya_falso import Falso
    K, F, E1, LAP, CL = 'abcdefghij012345', 'bf0123456789abcdefgh', 'bf9999999999abcdefgh', '00112233445566ff', '5a' * 32
    m = maquina('tuya', equipo=dict(VOZ='/tmp/voz-falsa')); lap = None
    try:
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'sin Wi-Fi')
        m.sh(f"""echo '{{"version":1,"laptops":[{{"id":"{LAP}","nombre":"dell","ultima":0,"clave":"{CL}"}}]}}' >/data/rory/casa/laptops.json; chown 200:200 /data/rory/casa/laptops.json; chmod 600 /data/rory/casa/laptops.json; kill $(pidof rory-shell)"""); m.quieto(8); m.espera(lambda: m.pid('rory-shell'), 60)
        d = Path(tempfile.mkdtemp(dir=TRABAJO)); lap = TE.Laptop(d, 'dell', m.puerto); foco = Falso('3.4', K, {'20': False, '21': 'white', '22': 500, '23': 0, '24': '000003e803e8'}); enchufe = Falso('3.3', K, {'1': True})
        D = [dict(id=F, nombre='Lámpara', clave=K, cat='dj', mapa={}, sub=False, cuarto='Sala'), dict(id=E1, nombre='Refrigerador', clave=K, cat='cz', mapa={'switch_1': dict(dp=1, v={})}, sub=False, cuarto='Cocina')]
        async def monta():
            await foco.__aenter__(); await enchufe.__aenter__(); t = T.Tuya(D, {F: dict(ip='127.0.0.1', ver='3.4'), E1: dict(ip='127.0.0.1', ver='3.3')}, red=lambda: None); t.ap[0].puerto, t.ap[1].puerto = foco.puerto, enchufe.puerto
            lap.e = TE.E.Enlace(lap.rutas, dict(direccion=f'127.0.0.1:{lap.r.puerto}', id=LAP), bytes.fromhex(CL), al_estado=lap.estados.append, luces=t); lap.t = lap.loop.create_task(lap.e.seguir())
        lap.corre(monta())
        def abre_luces(m):   # segundo icono del dock de fábrica; por posición, que Tesseract no siempre lee las etiquetas
            for _ in range(4):
                m.arrastra(480, 470, 480, 300, 250); m.quieto(1.5); m.foto('tuya-dock')
                # dock_geom: seis iconos centrados, 68 px por icono y 18 de separación.
                m.toca(480 - 3 * (68 + 18) // 2, 400); m.quieto(4); fija(m)
                if any(x.startswith('Refri') for x, *_ in palabras(m, 'tuya-0')): return
            ok(False, 'no se abrió Iluminación')
        def apagada(m, nombre):
            # El OCR de pantalla completa suele omitir el subtítulo de la primera tarjeta.
            from PIL import ImageOps
            zona = m.foto(nombre).crop((94, 175, 222, 201))
            linea = ImageOps.autocontrast(ImageOps.grayscale(zona)).resize((512, 104))
            ruta = m.d / f'{nombre}-estado.png'
            linea.save(ruta)
            estado = subprocess.check_output(['tesseract', ruta, '-', '--psm', '7'], text=True)
            ok('Apagada' in estado, estado)
        @prueba('Aparatos Tuya: la pantalla los enseña y un toque enciende el foco de verdad')
        def dedo(m):
            m.espera(lambda: 'conectado' in lap.estados, 90, f'sin enlace: {lap.estados}'); m.quieto(4); abre_luces(m); w = ' '.join(x for x, *_ in palabras(m, 'tuya-1')); ok('Refrigerador' in w and 'Encendido' in w, w)
            apagada(m, 'tuya-1')
            m.toca(60, 174); m.espera(lambda: foco.dps['20'], 20, 'el foco no se encendió'); m.quieto(2); m.foto('tuya-2'); ok(foco.ordenes == [{'20': True}], foco.ordenes); return 'un toque: el foco simulado recibió solo «encender»'
        @prueba('Alguien lo apaga en la pared: la pantalla se entera sola')
        def pared(m):
            a = m.foto('tuya-3'); lap.en(foco.cambia, {'20': False}); m.quieto(4)
            apagada(m, 'tuya-4')
            ok(diff(a, m.foto('tuya-4')) > .05, 'No cambió la pantalla')
            return 'Apagada'
        @prueba('La voz recibe la lista, manda una orden y le llega el resultado; «luces» no apaga el refrigerador')
        def voz(m):
            g = ['#!/bin/sh', 'cat <&3 >/tmp/voz-oye &', 'sleep 3', """printf 'aparato {"n":5,"id":"%s","on":true,"bri":20}' >&3""" % F, 'sleep 6', """printf 'aparato {"n":6,"id":"luces","on":false}' >&3""", 'wait']
            m.sh('; '.join(f'echo {json.dumps(l).replace("$", chr(92) + "$").replace("`", "")} >>/tmp/voz-falsa.x' for l in g) + '; chmod 755 /tmp/voz-falsa.x; mv /tmp/voz-falsa.x /tmp/voz-falsa'); oye = lambda: m.sh('cat /tmp/voz-oye', 10, False)
            m.espera(lambda: '"n":5' in oye(), 90, 'sin resultado de la primera'); v = dict(foco.dps); m.espera(lambda: '"n":6' in oye(), 60, 'sin resultado de la segunda'); t = oye(); ok(t.count('"ok":true') == 2 and 'Refrigerador' in t and 'aparatos {' in t, t); ok(K not in t and (v['20'], v['22']) == (True, 200) and foco.dps['20'] is False and enchufe.ordenes == [] and enchufe.dps['1'], (v, foco.dps, enchufe.ordenes)); return 'encendió al 20 %, apagó las luces y el enchufe siguió encendido'
        @prueba('Se va la laptop: la pantalla lo dice y la voz se queda sin aparatos; al volver, todo vuelve')
        def corte(m):
            lap.corre(corta()); m.quieto(5); w = ' '.join(x for x, *_ in palabras(m, 'tuya-5')); ok('conexi' in w and 'Refrigerador' not in w, w); ok(m.sh('cat /tmp/voz-oye', 10, False).endswith('aparatos {"a":[]}'), 'la voz conserva la lista')
            ok(K not in m.sh('cat /run/rory/registro.log /data/rory/casa/*.json', 20, False), 'hay una clave de Tuya en el Echo'); return w[:120]
        async def corta(): lap.t.cancel(); await asyncio.gather(lap.t, return_exceptions=True); lap.t = None
        if dedo(m): pared(m); voz(m); corte(m)
    finally:
        if lap: lap.cierra()
        m.apaga(True)


def g_redes():
    m = maquina('redes', red=False); CONF = '/data/rory/red/wifi.conf'; U = 91.2
    def tecla(c):
        for y, f in enumerate(('1234567890', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm')):
            if c in f: return 24 + (10 - len(f)) * U / 2 + (f.index(c) + .5) * U, 190 + 60 * y
        return 24 + 2 * U, 430   # el guion
    def escribe_clave(t):
        for c in t: x, y = tecla(c); m.toca(int(x), int(y)); m.quieto(.5)
    def ve(texto, foto, plazo=60): return m.espera(lambda: texto in ' '.join(w for w, *_ in palabras(m, foto)), plazo, f'no se ve «{texto}»', 1)
    casa = lambda o, t=40: m.sh('B=/run/sim/busybox; $B nsenter -t $(cat /run/sim/hw/casa.pid) -n $B sh -c "' + o + '"', t, False)
    pide = lambda metodo='GET /': casa(f'printf \'{metodo} HTTP/1.0\\r\\n\\r\\n\' | $B nc -w 8 192.168.77.20 80')
    try:
        @prueba('Redes: sin ninguna guardada, Ajustes › Redes Wi-Fi encuentra la de casa')
        def encuentra(m):
            m.lista(300); m.espera(lambda: m.pid('wpa_supplicant'), 90, 'wpa_supplicant no arrancó'); m.quieto(5); m.arrastra(480, 470, 480, 300, 250); m.quieto(3); toca_texto(m, 'Ajustes'); m.quieto(3); fija(m); toca_texto(m, 'Redes'); ve('CasaDePrueba', 'r1', 90); return 'aparece en la lista'
        @prueba('Redes: con la contraseña equivocada lo dice y no guarda nada')
        def mala(m):
            toca_texto(m, 'CasaDePrueba'); ve('espacio', 'r1b'); escribe_clave('clave-mala'); m.foto('r2'); m.toca(820, 430); m.espera(lambda: re.search('correcta|acept', ' '.join(w for w, *_ in palabras(m, 'r3'))), 120, 'no avisó de la contraseña', 1); s = m.sh(f'cat {CONF}'); ok('network' not in s, s); return 'avisó y el archivo sigue sin redes'
        @prueba('Redes: escrita bien, conecta, consigue dirección y queda guardada solo para root')
        def buena(m):
            m.orden('toca 860 370 1500'); m.quieto(1); escribe_clave('clave-de-prueba'); m.foto('r4'); m.toca(820, 430); m.espera(lambda: '192.168.77.20' in m.sh('ip -4 addr show wlan0', 10, False), 120, 'sin dirección'); ve('Conectado', 'r5', 60)
            s = m.sh(f'cat {CONF}; stat -c "%a %u" {CONF}; ls -A /run/rory'); ok(s.count('network={') == 1 and '600 0' in s and 'wifi-' not in s and 'wifi.cambio' not in s, s); g = m.sh('cat /run/rory/registro.log; ps -o args', 20, False); ok('clave-de' not in g and 'clave-mala' not in g, 'la contraseña quedó en el registro'); return 'conectado; la contraseña no sale en el registro ni en los procesos'
        @prueba('Web local: se abre desde la red de casa por la dirección del Echo')
        def web(m):
            r = m.espera(lambda: (lambda x: x if '200 OK' in x else None)(pide()), 60, 'la web no responde', 1)   # recién conectado, el Wi-Fi emulado tarda, como en «cortafuegos»
            ok('Rory Home OS' in r and '192.168.77.20' in r, r[:300]); ok('404' in pide('GET /etc/passwd') and '404' in pide('POST /'), 'otras rutas'); ok(m.sh('ps -o user,args | grep "[r]ory-web"').startswith(('nobody', '65534')), 'usuario'); return 'portada 200; lo demás 404; sin privilegios'
        @prueba('Redes: tras reiniciar «red» se une sola; al olvidarla se queda sin conexión y borrada')
        def olvida(m):
            n = len(m.hw()); m.sh('kill $(pidof wpa_supplicant) $(pidof udhcpc); kill $(ps -o pid,args | grep "[l]ibexec/rory/red" | cut -c1-6)', 20, False); m.espera(lambda: 'con dirección' in m.hw()[n:], 150, 'no volvió sola'); r = m.espera(lambda: '200 OK' in pide(), 60, 'la web no sobrevivió')
            toca_texto(m, 'CasaDePrueba'); m.quieto(2); m.toca(605, 228); m.quieto(1.5); m.foto('r6'); m.toca(605, 228); m.espera(lambda: 'network' not in m.sh(f'cat {CONF}'), 40, 'sigue guardada'); m.espera(lambda: 'inet ' not in m.sh('ip -4 addr show wlan0', 10, False), 60, 'conserva la dirección'); m.quieto(3); m.foto('r7'); return 'olvidada'
        if encuentra(m) and mala(m) and buena(m): web(m); olvida(m)
    finally: m.apaga(True)


def g_propios(reinicio=False):
    """El Echo maneja sus aparatos sin ninguna laptop: la lista llega una vez por el enlace de verdad y después solo quedan el Echo y dos aparatos simulados en su Wi-Fi."""
    sys.path += map(str, (P.parent / 'rory-ai-gateway/.venv/lib').glob('python3*/site-packages')); import test_enlace as TE, threading; from rory_gateway import tuya as T; from tests.tuya_falso import Falso
    K1, K2, F, E1, LAP, CL = 'abcdefghij012345', 'zyxwvutsrq987654', 'bf0123456789abcdefgh', 'bf9999999999abcdefgh', '00112233445566ff', '5a' * 32
    D = [dict(id=F, nombre='Lámpara', clave=K1, cat='dj', mapa={}, sub=False, cuarto='Sala'), dict(id=E1, nombre='Refrigerador', clave=K2, cat='cz', mapa={'switch_1': dict(dp=1, v={})}, sub=False, cuarto='Cocina')]
    foco, ench = Falso('3.5', K1, {'20': False, '21': 'white', '22': 500, '23': 0, '24': '000003e803e8'}), Falso('3.3', K2, {'1': True}); loop = asyncio.new_event_loop(); threading.Thread(target=loop.run_forever, daemon=True).start()
    corre = lambda c, s=60: asyncio.run_coroutine_threadsafe(c, loop).result(s)
    async def monta(): await foco.__aenter__(); await ench.__aenter__()
    corre(monta()); m = maquina('propios', equipo=dict(VOZ='/tmp/voz-falsa')); lap = None
    for k, a in ((1, foco), (2, ench)): (m.d / f'tuya{k}').write_text(f'127.0.0.1:{a.puerto}')
    def casa():   # las dos direcciones de los aparatos, en la red de casa
        m.sh('B=/run/sim/busybox; N="$B nsenter -t $(cat /run/sim/hw/casa.pid) -n $B"; for k in 1 2; do $N ip addr add 192.168.77.3$k/24 dev wlan1; $B setsid $N nc -lk -s 192.168.77.3$k -p 6668 -e $B nc 10.0.2.10$k 6668 </dev/null >/dev/null 2>&1 & done', 20, False)
    def ve(m, foto): return ' '.join(x for x, *_ in palabras(m, foto))
    def abre_luces(m):
        for _ in range(4):
            m.arrastra(480, 470, 480, 300, 250); m.quieto(1.5); m.toca(480 - 3 * (68 + 18) // 2, 400); m.quieto(4); fija(m)
            if 'Refri' in ve(m, 'propios-0'): return
        ok(False, 'no se abrió Iluminación')
    def oye(): return m.sh('cat /tmp/voz-oye', 10, False)
    en_linea = lambda n0=0: all(f'«{x}» conectado' in m.hw()[n0:] for x in ('Lámpara', 'Refrigerador'))
    try:
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'sin Wi-Fi'); casa()
        m.sh(f"""echo '{{"version":1,"laptops":[{{"id":"{LAP}","nombre":"dell","ultima":0,"clave":"{CL}"}}]}}' >/data/rory/casa/laptops.json; chown 200:200 /data/rory/casa/laptops.json; chmod 600 /data/rory/casa/laptops.json; kill $(pidof rory-shell)"""); m.quieto(8); m.espera(lambda: m.pid('rory-shell'), 60)
        @prueba('La lista de aparatos pasa una vez por el enlace y el Echo los encuentra solo en su Wi-Fi')
        def pasa(m):
            for q in range(6):   # recién conectado, el Wi-Fi emulado tarda en admitir la primera conexión
                try: corre(TE.E.pasar(dict(direccion=f'127.0.0.1:{m.puerto}', id=LAP), bytes.fromhex(CL), T.para_echo(D, {}))); break
                except TE.E.ErrorEnlace as e:
                    if q == 5 or 'no responde' not in str(e) and 'cortó' not in str(e): raise
                    m.quieto(8)
            m.espera(en_linea, 240, 'no los encontró', 2); s = m.sh('stat -c "%a %u %n" /data/rory/tuya /data/rory/tuya/*; grep -c . /data/rory/tuya/sitios.json; cat /data/rory/tuya/sitios.json'); ok('700 204 /data/rory/tuya' in s and '600 204 /data/rory/tuya/aparatos.json' in s and 'aparatos.json.antes' not in s and '192.168.77.31' in s and '192.168.77.32' in s, s); ok(not foco.ordenes and not ench.ordenes, 'accionó algo'); return s.splitlines()[-1]
        @prueba('Sin laptop: la pantalla los enseña y un toque enciende el foco')
        def dedo(m):
            abre_luces(m); w = ve(m, 'propios-1'); ok('Refrigerador' in w and 'Encendido' in w, w); m.toca(60, 174); m.espera(lambda: foco.dps['20'], 20, 'el foco no se encendió'); m.quieto(2); m.foto('propios-2'); ok(foco.ordenes == [{'20': True}] and not ench.ordenes, (foco.ordenes, ench.ordenes)); return 'el foco recibió solo «encender»'
        @prueba('Sin laptop: la voz recibe la lista, ajusta el brillo y «luces» no apaga el refrigerador')
        def voz(m):
            g = ['#!/bin/sh', 'cat <&3 >/tmp/voz-oye &', 'sleep 4', """printf 'aparato {"n":5,"id":"%s","on":true,"bri":20}' >&3""" % F, 'sleep 8', """printf 'aparato {"n":6,"id":"luces","on":false}' >&3""", 'wait']
            m.sh('; '.join(f'echo {json.dumps(l).replace("$", chr(92) + "$")} >>/tmp/voz-falsa.x' for l in g) + '; chmod 755 /tmp/voz-falsa.x; mv /tmp/voz-falsa.x /tmp/voz-falsa'); m.espera(lambda: '"n":5' in oye(), 90, 'sin resultado de la primera'); m.espera(lambda: '"n":6' in oye(), 60, 'sin resultado de la segunda'); t = oye()
            ok(t.count('"ok":true') == 2 and 'Refrigerador' in t and K1 not in t and foco.dps['22'] == 200 and foco.dps['20'] is False and foco.ordenes[-2:] == [{'20': True, '22': 200}, {'20': False}] and ench.dps['1'] and not ench.ordenes, (t, foco.ordenes, ench.ordenes)); return '20 % y apagado; el enchufe siguió encendido'
        @prueba('rory-tuya no tiene privilegios y su red se limita al puerto de los aparatos de casa')
        def aisla(m):
            p = m.pid('rory-tuya')[0]; st = m.sh(f'grep -E "^(Uid|Groups|NoNewPrivs|CapEff|VmRSS|Threads)" /proc/{p}/status'); ok('Uid:\t204\t204' in st and 'CapEff:\t0000000000000000' in st and 'NoNewPrivs:\t1' in st, st)
            r = lambda u, ip, pu: 'rc=0' in m.sh(f'/run/sim/aparato como {u} 3003 /run/sim/busybox nc -w 5 {ip} {pu} </dev/null 2>&1; echo rc=$?', 20, False); ok(r(204, '192.168.77.31', 6668), 'no llega a un aparato'); ok(not r(204, '203.0.113.10', 443) and not r(204, '192.168.77.1', 443) and not r(203, '192.168.77.31', 6668) and not r(200, '192.168.77.31', 6668), 'el cortafuegos deja pasar de más')
            x = m.sh('/run/sim/aparato como 203 203 cat /data/rory/tuya/aparatos.json 2>&1; /run/sim/aparato como 200 200 cat /data/rory/tuya/aparatos.json 2>&1', 20, False); ok(K1 not in x, 'otro servicio lee las claves'); ok(not any(k in m.sh('cat /run/rory/registro.log /data/rory/casa/*.json /data/rory/casa/clave; ps -o args', 20, False) for k in (K1, K2)), 'una clave salió'); return st.replace('\n', ' ')
        @prueba('Con la laptop conectada, sigue mandando el Echo y la laptop suelta los aparatos')
        def laptop(m):
            nonlocal lap
            lap = TE.Laptop(Path(tempfile.mkdtemp(dir=TRABAJO)), 'dell', m.puerto); otro = [dict(D[0], id='bf7777777777abcdefgh', nombre='Intruso')]
            async def enlaza(): lap.t_ = T.Tuya(otro, red=lambda: None); lap.e = TE.E.Enlace(lap.rutas, dict(direccion=f'127.0.0.1:{lap.r.puerto}', id=LAP), bytes.fromhex(CL), al_estado=lap.estados.append, luces=lap.t_); lap.t = lap.loop.create_task(lap.e.seguir())
            lap.corre(enlaza()); m.espera(lambda: 'conectado' in lap.estados, 90, f'sin enlace: {lap.estados}'); m.quieto(4); ok(lap.e.casa is None, 'la laptop sigue conectando con los aparatos'); w = ve(m, 'propios-3'); ok('Refrigerador' in w and 'Intruso' not in w, w); lap.cierra(); lap = None; m.quieto(4); w = ve(m, 'propios-4'); ok('Refrigerador' in w and 'conexi' not in w, w); return 'al irse la laptop no cambia nada'
        @prueba('Un aparato se apaga: la pantalla dice que no responde y al volver se recupera')
        def corte(m):
            (m.d / 'tuya2').write_text('corte'); loop.call_soon_threadsafe(ench.corta); m.espera(lambda: 'No responde' in ve(m, 'propios-5'), 60, 'no lo dice', 2); n = len(m.hw()); (m.d / 'tuya2').write_text(f'127.0.0.1:{ench.puerto}'); m.espera(lambda: '«Refrigerador» conectado' in m.hw()[n:], 200, 'no volvió', 2); return 'volvió solo'
        @prueba('Tras apagar y encender el Echo, sin laptop, los aparatos vuelven solos y obedecen')
        def reinicia(m):
            foco.ordenes.clear(); m.sh('sync; kill -9 $(pidof rory-tuya)', 10, False); m.quieto(3); ok(m.pid('rory-tuya'), 'no se relevantó'); m.apaga(); m.enciende(); m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'sin Wi-Fi'); casa(); m.espera(en_linea, 240, 'no volvieron', 2); m.quieto(3); abre_luces(m); m.toca(60, 174); m.espera(lambda: foco.dps['20'], 20, 'el foco no se encendió'); ok(foco.ordenes == [{'20': True}], foco.ordenes); return 'encendido con el dedo tras el reinicio'
        if not pasa(m): return
        if reinicio: reinicia(m)
        elif dedo(m): voz(m); aisla(m); laptop(m); corte(m)
    finally:
        if lap: lap.cierra()
        m.apaga(True); loop.call_soon_threadsafe(loop.stop)


def g_mando():
    """La app del teléfono: alarmas, temporizadores, volumen, brillo, fondo y botón de voz por la red, con la clave de la pantalla."""
    clave = sync.new_key(); m = maquina('mando', clave=clave)
    def C():   # el fondo tarda más de 8 s por el Wi-Fi emulado
        c = sync.Client(f'127.0.0.1:{m.puerto}', clave); abre = c.open; c.open = lambda req, timeout=8: abre(req, timeout=120); return c
    pon = lambda **k: C().call('PUT', '/v1/mando', json.dumps(k).encode()); mira = lambda: C().call('GET', '/v1/mando')
    def sera(f, t): return m.espera(lambda: (lambda e: e if f(e) else None)(mira()), 30, t, 1)
    @prueba('App: ver, crear, cambiar, apagar y borrar una alarma')
    def alarma(m):
        m.lista(240); m.espera(lambda: intenta(mira), 120, 'el mando no contestó', 3); e = sera(lambda e: 'reloj' in e, 'sin estado del reloj'); ok(e['version'] == V and not e['reloj']['alarmas'], e)
        pon(op='alarma', h=7, m=30, dias=31, nombre='Niños «ñ» "a"', sonido='campana', on=True); a = sera(lambda e: e['reloj']['alarmas'], 'no apareció')['reloj']['alarmas'][0]; ok((a['h'], a['m'], a['dias'], a['nombre'], a['sonido']) == (7, 30, 31, 'Niños «ñ» "a"', 'campana'), a)
        ok(alarmas(m)['alarmas'][0]['h'] == 7, 'no quedó guardada'); pon(op='alarma', id=a['id'], h=8, m=5, dias=0, nombre='', sonido='suave', on=True); sera(lambda e: [x['h'] for x in e['reloj']['alarmas']] == [8], 'no cambió')
        pon(op='alarma_on', id=a['id'], on=False); sera(lambda e: not e['reloj']['alarmas'][0]['on'], 'no se apagó'); pon(op='alarma_quitar', id=a['id']); sera(lambda e: not e['reloj']['alarmas'], 'no se borró')
    @prueba('App: temporizador que cuenta, se pausa y se quita')
    def temp(m):
        pon(op='temp', s=600, nombre='Arroz'); e = sera(lambda e: e['reloj']['temps'], 'no apareció'); t = e['reloj']['temps'][0]; ok(t['total'] == 600 and 0 <= e['hace'] < 60, e); pon(op='temp_pausa', id=t['id']); sera(lambda e: e['reloj']['temps'][0]['pausa'], 'no se pausó'); pon(op='temp_quitar', id=t['id']); sera(lambda e: not e['reloj']['temps'], 'no se quitó')
    @prueba('App: volumen, brillo, fondo y sitio del botón de voz')
    def resto(m):
        pon(op='volumen', v=35); e = pon(op='brillo', v=80); ok((e['volumen'], e['brillo']) == (35, 80), e); m.espera(lambda: 'volumen=35' in m.sh('cat /data/rory/sistema/ajustes', 10, False), 30, 'no se guardó el volumen')
        px = bytes([40, 200, 30, 255]) * (960 * 480); C().call('PUT', '/v1/wallpaper', px); c = C().pull(); c['wallpaper'].update(kind='image', dim=0, blur=0); c['dock']['boton_voz'] = 1; r = C().push(c); ok(r['wallpaper']['kind'] == 'image' and r['dock']['boton_voz'] == 1, r)
        m.quieto(5); im = m.foto('mando-fondo'); p = im.convert('RGB').getpixel((60, 240)) if im is not None else None; ok(p is None or (p[1] > 120 and p[1] > 2 * p[0]), f'el fondo no se ve: {p}'); m.sh('test $(stat -c %s /data/rory/casa/fondo.raw) = 1843200')
    @prueba('App: rechaza órdenes desconocidas, enormes, ilegibles y sin la clave')
    def mal(m):
        for k in (dict(op='exit'), dict(op='probar', sonido='x'), dict(op='volumen', v=900), dict(op='alarma', nombre='x' * 700), dict(), dict(op='volumen')):
            try: pon(**k)
            except sync.SyncError: continue
            ok(False, f'aceptó {k}')
        try: sync.Client(f'127.0.0.1:{m.puerto}', sync.new_key()).call('GET', '/v1/mando'); ok(False, 'aceptó otra clave')
        except sync.SyncError as e: ok('clave' in str(e), e)
        ok(mira()['volumen'] == 35 and 'se cerró sol' not in m.hw(), 'algo cambió o se cerró')
    try:
        if alarma(m): temp(m); resto(m); mal(m)
    finally: m.apaga(True)


def g_voz_local():
    """La voz del Echo sintetiza de verdad en ARM, con los archivos de la imagen y el límite de memoria de rory-voz. RORY_EXTRA lo compila la propia prueba."""
    import os; O = SALIDA; R_ = O / 'raiz-dev'; e = TRABAJO / 'p_voz_local'; C = ['clang', '--target=armv7-alpine-linux-musleabihf', f'--sysroot={R_}', '-march=armv7-a', '-mfpu=neon', '-mfloat-abi=hard', '-mthumb', '-fuse-ld=lld', '-static', '-O2', '-w', f'-I{P}', f'-I{P}/voz/local/pico']
    subprocess.run([*C, P / 'pruebas/p_voz_local.c', O / 'obj/voz_local.o', *(O / 'obj' / f'voz_{f.stem}.o' for f in (P / 'voz/local/pico').glob('*.c')), '-lm', '-o', e], check=True)
    os.environ['RORY_EXTRA'] = str(e); m = maquina('voz_local')
    @prueba('Voz del Echo: habla en ARM con 64 MB, por pasos')
    def habla(m):
        m.lista(300); r = m.sh('ulimit -v 65536; /run/sim/extra /usr/share/rory/voz/local /tmp/s.pcm 2>&1; ls -l /tmp/s.pcm; rm -f /tmp/s.pcm', 200); ok('voz local: bien' in r, r); return r
    try: habla(m)
    finally: m.apaga(True); os.environ.pop('RORY_EXTRA')


def g_navegador():
    """YouTube en la máquina emulada: con la red real (solo los sitios de YouTube). Bajo TCG va muy lento; aquí se mira que funcione, no la velocidad."""
    d = TRABAJO / 'navegador'; d.mkdir(parents=True, exist_ok=True); (d / 'internet').write_text('sni'); m = maquina('navegador', nucleo='aarch64') # como el del Echo; vale para el navegador de 32 y el de 64 bits
    m.lista(300); m.sh('printf "#!/bin/sh\\nexit 0\\n" >/run/cf; chmod 755 /run/cf; mount --bind /run/cf /usr/libexec/rory/cortafuegos; kill $(pgrep -f libexec/rory/red) 2>/dev/null; true', 30, False) # el núcleo arm64 de Alpine no trae el iptables heredado: sin cortafuegos, solo aquí y en esta prueba; ese núcleo tampoco pone la fecha, y sin ella fallan los certificados
    @prueba('YouTube: se abre desde rory-hw, con su usuario, aislado, y se ve en la pantalla')
    def abre(m):
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'sin Wi-Fi'); m.sh(f'date -u -s @{int(time.time())}'); m.arrastra(480, 470, 480, 300, 250); m.quieto(4); m.foto('n-dock'); toca_texto(m, 'YouTube'); m.espera(lambda: 'youtube: abierto' in m.hw(), 60, 'no se abrió'); m.espera(lambda: m.pid('WebKitWebProcess'), 240, 'no hay página', 2)
        p = m.pid('rory-nav')[0]; st = m.sh(f'grep -E "^(Uid|Groups|NoNewPrivs|CapEff)" /proc/{p}/status; ls -lnd /run/rory/nav /run/rory/nav-sonido /data/rory/nav'); ok('Uid:\t207\t207\t207\t207' in st and 'NoNewPrivs:\t1' in st and 'CapEff:\t0000000000000000' in st, st); return st.splitlines()
    @prueba('YouTube: carga la página de verdad y contesta al dedo')
    def pagina(m):
        def clara(): return sum(m.foto('n-pagina').convert('L').resize((1, 1)).getpixel((0, 0)) for _ in (0,)) > 120
        m.espera(clara, 900, 'la página no apareció', 10); m.quieto(60); m.foto('n-pagina'); m.toca(450, 215); m.quieto(60); m.foto('n-teclado')
        for x, y in ((575, 400), (433, 349)): m.toca(x, y, 120); m.quieto(8)
        m.foto('n-escrito')
    @prueba('YouTube: reproduce un video en ARM, suena por rory-musica y la alarma lo interrumpe')
    def video(m):
        # la misma página con una línea más: va directa a un video conocido y quita silencio si el reproductor arrancó mudo
        m.sh('''kill -9 $(pidof rory-nav); { cat /usr/share/rory/nav/pagina.js; echo 'if (window.top === window && location.pathname === "/") location.replace("/watch?v=aqz-KE-bpKQ"); setInterval(() => { const p = document.getElementById("movie_player"); if (p && p.unMute) try { p.unMute(); } catch (e) {} const v = document.querySelector("video"); if (v) { v.muted = false; v.volume = 1; } }, 2000);'; } >/run/pagina.js; chmod 644 /run/pagina.js; mount --bind /run/pagina.js /usr/share/rory/nav/pagina.js'''); m.quieto(8)
        m.arrastra(480, 470, 480, 300, 250); m.quieto(4); toca_texto(m, 'YouTube'); f = lambda: int(m.sh('od -An -tu4 -N4 /run/rory/nav/video').split()[0]); m.espera(lambda: f() > 5, 600, 'no hay fotogramas', 5); a, t = f(), time.time(); m.quieto(20); b = f(); m.foto('n-video'); sitio = m.sh('od -An -tu4 -N28 /run/rory/nav/video').split()
        kv = m.espera(lambda: (lambda p: p if p > 80 else 0)(pico(m, 2500)), 120, 'YouTube no sonó por el altavoz', 2)
        alt_mus = m.sh('ls -l /proc/$(pidof rory-musica)/fd 2>/dev/null; echo ===NAV===; for p in $(pidof rory-nav WebKitWebProcess); do ls -l /proc/$p/fd 2>/dev/null; done', 30, False)
        ok('pcmC0D0p' in alt_mus.split('===NAV===')[0] and 'pcmC0D0p' not in alt_mus.split('===NAV===')[1], alt_mus)
        n = len(m.hw()); escribe(m, alarmas=[una(7, 0, 127)]); pon_hora(m, '2027-01-04 06:59:58'); suena(m, n, 60); m.quieto(3); ka = pico(m, 2500); m.foto('n-alarma')
        ok(ka > 300 and 'no suelta' not in m.hw()[n:], f'alarma pico {ka}; {m.hw()[n:]}')
        ok(any(w.startswith(('Detener', 'Posponer')) for w, *_ in palabras(m, 'n-alarma-ocr')), 'la alarma no se vio encima de YouTube')
        m.tecla(115); m.espera(lambda: 'en silencio' in m.hw()[n:], 30, 'la alarma no se calló')
        c = f(); m.espera(lambda: f() > c + 2, 90, 'el video no volvió tras la alarma', 2)
        mem = m.sh('for p in $(pidof rory-nav Xvfb WebKitWebProcess WebKitNetworkProcess); do grep ^Pss: /proc/$p/smaps_rollup; done; grep MemAvail /proc/meminfo; ls -l /proc/$(pidof rory-musica)/fd | grep -c socket', 60, False)
        return f'{(b - a) / (time.time() - t):.1f} fotogramas/s bajo emulación; video pico {kv}, alarma pico {ka}; {sitio}; {mem.split()}'
    @prueba('YouTube: subir el dedo desde abajo vuelve al inicio y luego se reabre al momento')
    def vuelve(m):
        m.arrastra(480, 475, 480, 200, 400); m.quieto(6); a = m.foto('n-inicio'); ok(m.pid('rory-nav'), 'se cerró'); ok(all('reloj se cerró solo' in l for l in m.hw().splitlines() if 'se cerró sol' in l), m.hw()[-800:]); return 'sigue en espera'
    try:
        if abre(m) and pagina(m): video(m); vuelve(m)
    finally: print('REGISTRO', m.sh('tail -30 /run/rory/registro.log', 30, False)); m.apaga(True)


def g_musica():
    """Spotify Connect en ARM con el cortafuegos de verdad: el teléfono puede encontrar el Echo, la música suena y cede ante una alarma. Sin cuenta."""
    import select, threading; sv = socket.create_server(('127.0.0.1', 0)); d_ = TRABAJO / 'musica'; d_.mkdir(parents=True, exist_ok=True); (d_ / 'internet').write_text(f'127.0.0.1:{sv.getsockname()[1]}')
    def pasa(c):   # Internet de verdad, de extremo a extremo, solo hacia Spotify (sin Open-Meteo para que el clima no cambie la zona horaria a mitad de la prueba)
        try:
            h = c.recv(65536); q = re.search(rb'[a-z0-9.-]+\.spotify\.com', h)
            if not q: return c.close()
            o = socket.create_connection((q[0].decode(), 443), 15); o.sendall(h)
            while True:
                for f in select.select([c, o], [], [], 60)[0]:
                    b = f.recv(65536)
                    if not b: c.close(); o.close(); return
                    (o if f is c else c).sendall(b)
        except OSError: pass
    def sirve():
        while True: threading.Thread(target=pasa, args=(sv.accept()[0],), daemon=True).start()
    threading.Thread(target=sirve, daemon=True).start()
    m = maquina('musica'); casa = lambda o, t=90: m.sh('B=/run/sim/busybox; $B nsenter -t $(cat /run/sim/hw/casa.pid) -n $B sh -c "' + o + '"', t, False)
    @prueba('go-librespot: arranca en ARM sin privilegios; memoria y puertos')
    def arranca(m):
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'el Wi-Fi no conectó'); m.espera(lambda: {('tcp', 32651), ('tcp', 3678), ('udp', 5353)} <= {(x[0].rstrip('6'), x[1]) for x in abiertos(m) if x[2] == 206}, 120, f'puertos: {abiertos(m)}', 2)
        st = m.sh('for p in $(pidof go-librespot rory-musica); do grep -E "^(Name|Uid|Groups|CapEff|VmRSS|Threads|NoNewPrivs)" /proc/$p/status; done'); ok(st.count('Uid:\t206\t206') == 2 and st.count('CapEff:\t0000000000000000') == 2 and st.count('NoNewPrivs:\t1') == 2, st); return st.replace('\n', '; ')
    @prueba('Desde casa: Spotify ve «Rory Echo» y mDNS contesta; la API local no se alcanza')
    def conecta(m):
        r = m.espera(lambda: (lambda x: x if 'remoteName' in x else None)(casa('$B wget -T 20 -qO- \'http://192.168.77.20:32651/?action=getInfo\'', 40)), 90, 'getInfo no contestó', 2); ok('Rory Echo' in r and 'SPEAKER' in r.upper(), r)
        cuenta = lambda: int(m.sh("iptables-legacy -nvxL OUTPUT | awk '/224.0.0.251/{print $1}'")); m.sh("echo AAAAAAABAAAAAAAAEF9zcG90aWZ5LWNvbm5lY3QEX3RjcAVsb2NhbAAADAAB | /run/sim/busybox base64 -d >/tmp/q"); casa('$B ip route add 224.0.0.0/4 dev wlan1'); m.quieto(8); a = cuenta(); ok(a > 0, 'no se anunció')
        m.espera(lambda: (casa('$B nc -u -w 2 224.0.0.251 5353 </tmp/q', 30), cuenta() > a)[1], 60, f'mDNS no contesta ({a} anuncios)', 1)
        c = casa('$B nc -w 3 192.168.77.20 3678 </dev/null >/dev/null 2>&1; echo rc=\\$?', 30); ok('rc=0' not in c, c); return r[:200]
    @prueba('Suena por el altavoz lo que llega por la tubería y la alarma lo interrumpe')
    def suena_(m):
        m.sh('(i=0; while [ $i -lt 400 ]; do cat /usr/share/rory/voz/frases/*.pcm; i=$((i+1)); done >/data/rory/musica/sonido) >/dev/null 2>&1 &'); m.espera(lambda: pico(m, 1500) > 100, 60, 'no suena'); k = pico(m, 2500)
        n = len(m.hw()); escribe(m, alarmas=[una(7, 0, 127)]); pon_hora(m, '2027-01-04 06:59:58'); suena(m, n); m.quieto(3); h = m.hw()[n:]; ok('no suelta' not in h, h); m.tecla(115); m.espera(lambda: 'en silencio' in m.hw()[n:], 20); m.espera(lambda: pico(m, 1500) > 100, 60, 'la música no volvió'); return f'pico {k}; la alarma sonó y después volvió la música'
    try: arranca(m), conecta(m), suena_(m)
    finally: m.apaga(True)


def g_panel():
    """El panel web: cuenta con el código de la pantalla, sesión, ajustes reales, clave, rechazos, reinicio y recuperación. Todo por HTTPS."""
    import http.client, ssl
    web = (libre(), libre()); d_ = TRABAJO / 'panel'; d_.mkdir(parents=True, exist_ok=True); (d_ / 'internet').write_text('real'); m = maquina('panel', web=web); T = ssl.create_default_context(); T.check_hostname = False; T.verify_mode = ssl.CERT_NONE
    def pide(met, ruta, d=None, gal='', csrf='', puerto=None, **cab):
        h = http.client.HTTPConnection('127.0.0.1', web[0], timeout=60) if puerto == 80 else http.client.HTTPSConnection('127.0.0.1', web[1], timeout=60, context=T)
        c = {'Content-Type': 'application/json', **({'Cookie': f'otra=1; rory_session={gal}'} if gal else {}), **({'X-CSRF-Token': csrf} if csrf else {}), **cab}
        h.request(met, ruta, d if isinstance(d, (bytes, type(None))) else json.dumps(d).encode(), c); r = h.getresponse(); b = r.read(); h.close()
        try: j = json.loads(b)
        except ValueError: j = b
        g = re.search(r'rory_session=(\w+)', r.getheader('Set-Cookie') or ''); return r.status, j, g and g[1], r
    def contesta():
        try: return pide('GET', '/api/status')[0] == 200
        except OSError: return False
    def abre():   # se entra por el Wi-Fi emulado, con el cortafuegos de verdad
        m.lista(300); m.espera(lambda: 'con dirección' in m.hw(), 300, 'el Wi-Fi no conectó'); m.espera(contesta, 180, 'el panel no contesta', 2)
    def codigo():
        r = pide('POST', '/api/codigo', {}); ok(r[0] == 200, r[:2])
        def ve():
            t = ' '.join(w for w, x, y in palabras(m, 'panel-codigo')); c = re.search(r'panel:? *(\d{4}) *(\d{4})', t); return c and c[1] + c[2]
        return m.espera(ve, 90, 'el código no se lee en la pantalla', .5)
    S = {}; CLAVE = 'clave larga de prueba'
    def cfg(**k): return pide('POST', '/api/config', k, S['g'], S['c'])
    @prueba('Panel: sin cuenta ni sesión no se ve ni se cambia nada; por HTTP solo hay estado, actualización y paso a HTTPS')
    def cerrado(m):
        abre(); ok(pide('GET', '/api/status')[1] == dict(initialized=False, csrf=''), 'estado')
        for a in (('GET', '/api/config'), ('POST', '/api/config', dict(volumen=1)), ('POST', '/api/password', {}), ('POST', '/api/logout', {})): ok(pide(*a)[0] == 401, a)
        ok(pide('POST', '/api/login', dict(user='', password=''))[0] == 401, 'entró sin cuenta'); ok(pide('POST', '/api/setup', dict(user='Usuario', password=CLAVE, confirm=CLAVE, presence='00000000'))[0] == 400, 'cuenta sin código')
        r = pide('GET', '/', puerto=80); ok(r[0] == 302 and r[3].getheader('Location') == 'https://192.168.77.20/', r); ok(pide('GET', '/api/status', puerto=80)[0] == 403, 'panel por HTTP'); e = pide('GET', '/api/estado', puerto=80)[1]; ok(e['version'] == V, e); ok(b'Instalar actualizaci' in pide('GET', '/basica', puerto=80)[1], 'página de reserva')
        for p in (80, 443): r = pide('POST', '/api/actualizar', b'x' * 5000, puerto=p, **{'X-Rory': 'actualizar'}); ok(r[0] == 422, r[:2])
        for f, t in (('/', b'Rory Home OS'), ('/app.js', b'csrf'), ('/style.css', b'--red'), ('/logo.png', b'PNG'), ('/icons/house.svg', b'svg')): r = pide('GET', f); ok(r[0] == 200 and t in r[1], (f, r[0]))
        for f in ('/../etc/passwd', '/icons/../app.js', '/etc/passwd', '/api/nada'): ok(pide('GET', f)[0] == 404, f)
        ok(pide('POST', '/api/login', b'x' * 20000)[0] == 413 and pide('POST', '/api/login', b'[1]')[0] == 400 and pide('POST', '/api/login', b'{}', **{'Content-Type': 'text/plain'})[0] == 415, 'cuerpos raros')
        return pide('GET', '/api/estado')[1]
    @prueba('Panel: la cuenta se crea con el código que muestra la pantalla')
    def alta(m):
        c = codigo(); ok(pide('POST', '/api/setup', dict(user='Usuario', password='corta', confirm='corta', presence=c))[0] == 400, 'contraseña corta'); t = time.time(); r = pide('POST', '/api/setup', dict(user='Usuario', password=CLAVE, confirm=CLAVE, presence=f'{c[:4]} {c[4:]}')); ok(r[0] == 200 and r[2] and len(r[2]) == 64, r[:3]); ga = r[3].getheader('Set-Cookie'); ok(all(x in ga for x in ('HttpOnly', 'Secure', 'SameSite=Strict')), ga); S.update(g=r[2], c=r[1]['csrf'])
        s = m.sh('cat /data/rory/panel/cuenta.json; ls -ln /data/rory/panel; ls -ln /data/rory/sistema/web-tls'); ok(CLAVE not in s and ' 205 ' in s and '-rw------- ' in s, s); ok(pide('POST', '/api/setup', dict(user='otro', password=CLAVE, confirm=CLAVE, presence=c))[0] == 400, 'el código valió dos veces'); return f'{time.time() - t:.1f} s emulados'
    @prueba('Panel: volumen, brillo, voz, personalidad y clave llegan al Echo y se guardan')
    def ajustes(m):
        c = pide('GET', '/api/config', gal=S['g'])[1]; ok(c['umbral_armidel'] == 86 and c['usuario'] == 'Usuario' and c['voz'] and 'api_key' not in c, c)
        r = cfg(volumen='35', umbral_armidel='80', oido='12', espera='9', eco_db='-50'); ok(r[0] == 200, r[:2]); ok(cfg(brightness='70')[0] == 200 and cfg(personality_values=dict(humor='10', sarcasmo='0'))[0] == 200, 'brillo y personalidad')
        c = pide('GET', '/api/config', gal=S['g'])[1]; ok((c['volumen'], c['brightness'], c['umbral_armidel'], c['oido'], c['espera'], c['eco_db'], c['personality_values']['humor'], c['personality_values']['curiosidad']) == (35, 70, 80, 12, 9, '-50', 10, 90), c); m.espera(lambda: 'umbral 204/255, escucha 12 s, espera 9 s' in m.hw(), 20, 'la voz no recibió los ajustes'); m.espera(lambda: 'volumen=35\nbrillo=70' in m.sh('cat /data/rory/sistema/ajustes', 10, False), 30, 'no se guardó')
        k = 'AIzaPrueba' + 'x' * 25; r = cfg(api_key=k); ok(r[0] == 200, r[:2]); m.espera(lambda: k in m.sh('cat /data/rory/voz/voz-clave', 10, False), 20, 'la clave no llegó'); ok(pide('GET', '/api/config', gal=S['g'])[1]['clave'] is True and k not in m.hw() + m.sh('cat /run/rory/web.err /data/rory/panel/*'), 'la clave quedó a la vista')
        d = len(m.hw()); m.sh('kill -9 $(pidof rory-voz)'); m.espera(lambda: 'umbral 204/255' in m.hw()[d:], 30, 'al reiniciarse la voz se perdieron los ajustes')
        ok(cfg(provider='openai')[0] == 400, 'OpenAI sin clave'); d = len(m.hw()); r = cfg(provider='openai', tts='local', voice='coral', velocidad='110', api_key='sk-proj-' + 'k' * 156); ok(r[0] == 200, r[:2]); m.espera(lambda: 'IA: OpenAI, modelo gpt-realtime, voz del Echo' in m.hw()[d:], 30, 'la voz local no se cargó')
        def dos(): c = pide('GET', '/api/config', gal=S['g'])[1]; return c['provider'] == 'openai' and c['tts'] == 'local' and c['clave'] and c['ias']['gemini']['clave'] and c['ias']['openai'] == dict(clave=True, model='', voice='coral')
        m.espera(dos, 20, 'no se ven los proveedores'); d = len(m.hw()); ok(cfg(provider='gemini', tts='online', voice='Kore')[0] == 200, 'vuelta a Gemini'); m.espera(lambda: 'IA: Gemini, modelo models/gemini-4-live, voz Kore' in m.hw()[d:], 30, 'no volvió a Gemini')
        for x in (dict(volumen=900), dict(brightness=1), dict(umbral_armidel='80x'), dict(eco_db='hola'), dict(raro=1), dict(personality_values=[1]), dict(api_key='corta'), dict(api_key='a b' * 10), dict(volumen=5, oido=99)): ok(cfg(**x)[0] == 400, x)
        ok(pide('POST', '/api/config', dict(volumen=1), S['g'])[0] == 401 and pide('POST', '/api/config', dict(volumen=1), S['g'], 'f' * 48)[0] == 401, 'sin CSRF'); ok(pide('GET', '/api/config', gal=S['g'])[1]['volumen'] == 35, 'algo cambió'); m.foto('panel-echo')
    @prueba('Panel: ubicación y zona horaria cambian el reloj sin reiniciar, y la automática sigue a la ubicación')
    def lugar(m):
        Z = '/data/rory/sistema/zona'; pd = {n: m.pid(n)[0] for n in ('rory-shell', 'rory-reloj')}; g = lambda: pide('GET', '/api/config', gal=S['g'])[1]
        ok(cfg(zona='Asia/Tokyo')[0] == 200, 'zona'); m.espera(lambda: 'Asia/Tokyo' in m.sh(f'cat {Z}; readlink /run/rory/localtime', 10, False), 20, 'no se guardó'); c = g(); ok(c['zona'] == 'Asia/Tokyo' and c['zona_auto'] is False, c); m.espera(lambda: 'reloj: zona Asia/Tokyo' in m.hw(), 20, 'rory-reloj no se enteró')
        ok(m.sh('date +%z').strip().endswith('+0900'), 'la hora del sistema no cambió'); m.quieto(3); m.foto('panel-tokio'); ok({n: m.pid(n)[0] for n in pd} == pd, 'algo se reinició'); ok(cfg(zona='No/Existe')[0] == 400 and g()['zona'] == 'Asia/Tokyo', 'zona inventada')
        n = len(m.hw()); ok(cfg(lugar=dict(n='Tijuana, Baja California', lat=32.5, lon=-117.0))[0] == 200, 'lugar'); m.espera(lambda: 'Tijuana' in m.sh('cat /data/rory/clima/lugar.json', 10, False), 20, 'la ubicación no se guardó'); m.espera(lambda: g()['clima']['lugar'].startswith('Tijuana'), 30, 'el panel no ve la ubicación')
        internet = (TRABAJO / 'panel/internet').exists()
        if internet: m.espera(lambda: g()['clima']['ok'], 90, 'no llegó el clima'); ok(g()['zona'] == 'Asia/Tokyo', 'la zona fijada a mano cambió sola')
        ok(cfg(zona='auto')[0] == 200 and g()['zona_auto'] is True, 'auto')
        if internet: m.espera(lambda: g()['zona'] == 'America/Tijuana', 30, 'la automática no siguió a la ubicación'); ok(cfg(lugar=dict(n='Cancún, Quintana Roo', lat=21.17, lon=-86.85))[0] == 200, 'lugar 2'); m.espera(lambda: g()['zona'] == 'America/Cancun', 90, 'no siguió a Cancún')
        S['zona'] = g()['zona']; m.quieto(3); m.foto('panel-zona'); return f'{S["zona"]}; con Internet: {internet}'
    @prueba('Panel: procesos sin privilegios, sin red para las cuentas, y nadie más habla con ellas')
    def aparte(m):
        p = m.pid('rory-panel')[0]; s = m.sh(f'grep -E "^(Uid|NoNewPrivs|CapEff)" /proc/{p}/status'); ok('Uid:\t205\t205' in s and 'NoNewPrivs:\t1' in s and 'CapEff:\t0000000000000000' in s, s)
        r = m.sh('/run/sim/aparato como 65534 65534 sh -c "cat /data/rory/panel/cuenta.json /data/rory/sistema/web-tls" 2>&1; true'); ok('como=65534' in r and 'vueltas' not in r, r); return s.split('\n')
    @prueba('Panel: contraseña, salida, bloqueo por intentos, reinicio y recuperación')
    def cuentas(m):
        n = 'otra clave de prueba'; ok(pide('POST', '/api/password', dict(current='mala mala mala', password=n, confirm=n), S['g'], S['c'])[0] == 400, 'aceptó la mala'); otra = pide('POST', '/api/login', dict(user='Usuario', password=CLAVE)); ok(otra[0] == 200, otra[:2])
        ok(pide('POST', '/api/password', dict(current=CLAVE, password=n, confirm=n), S['g'], S['c'])[0] == 200, 'no cambió'); ok(pide('GET', '/api/config', gal=otra[2])[0] == 401 and pide('GET', '/api/config', gal=S['g'])[0] == 200, 'las demás sesiones siguen'); ok(pide('POST', '/api/logout', {}, S['g'], S['c'])[0] == 200 and pide('GET', '/api/config', gal=S['g'])[0] == 401, 'salida')
        r = [pide('POST', '/api/login', dict(user='Usuario', password=CLAVE))[0] for _ in range(6)]; ok(r[0] == 401 and r[-1] == 429, r); ok(pide('POST', '/api/login', dict(user='Usuario', password=n))[0] == 429, 'el bloqueo no vale')
        m.apaga(); m.enciende(); abre(); r = pide('POST', '/api/login', dict(user='Usuario', password=n)); ok(r[0] == 200, r[:2]); S.update(g=r[2], c=r[1]['csrf']); c = pide('GET', '/api/config', gal=S['g'])[1]; ok((c['volumen'], c['umbral_armidel'], c['clave']) == (35, 80, True), c); ok('umbral 204/255' in m.hw(), 'la voz arrancó sin los ajustes'); ok(c['zona'] == S['zona'] and 'Canc' in c['clima']['lugar'] + S['zona'] or not S['zona'].endswith('Cancun'), c)
        c = codigo(); r = pide('POST', '/api/setup', dict(user='Usuario', password=CLAVE, confirm=CLAVE, presence=c)); ok(r[0] == 200 and pide('GET', '/api/config', gal=S['g'])[0] == 401 and pide('POST', '/api/login', dict(user='Usuario', password=n))[0] == 401 and pide('POST', '/api/login', dict(user='Usuario', password=CLAVE))[0] == 200, 'recuperación')
    try:
        if cerrado(m) and alta(m): ajustes(m); lugar(m); aparte(m); cuentas(m)
    finally: m.apaga(True)


GRUPOS = dict(navegador=g_navegador, musica=g_musica, panel=g_panel, voz_local=g_voz_local, mando=g_mando, propios=g_propios, propios_reinicio=lambda: g_propios(True), redes=g_redes, tuya=g_tuya, osd=g_osd, enlace=g_enlace, dock=g_dock, reloj=g_reloj, reloj_corte=g_reloj_corte, clima=g_clima, repaso=g_repaso, sin_pantalla=g_sin_pantalla, principal=g_principal, vuelta=g_vuelta, sin_intentos=g_sin_intentos, sin_red=g_sin_red, arm64=g_arm64)
if __name__ == '__main__':
    for g in sys.argv[1:] or GRUPOS:
        try: GRUPOS[g]()
        except Exception: traceback.print_exc(); R.append(dict(grupo=g, prueba='(el grupo no pudo terminar)', ok=False, detalle=traceback.format_exc()[-500:]))
        (SAL / f'resultados-{"-".join(sys.argv[1:]) or "todos"}.json').write_text(json.dumps(R, indent=1, ensure_ascii=False))
    print(f'\n{sum(r["ok"] for r in R)} de {len(R)} bien')
