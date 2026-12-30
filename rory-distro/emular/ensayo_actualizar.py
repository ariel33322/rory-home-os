"""Ensayo de las actualizaciones en la máquina emulada: de 0.2.3 a la actual con el instalador del cable USB; después, por la página web con un
paquete firmado (y todo lo que debe rechazar), y vuelta sola a la reserva cuando la nueva agota sus intentos. Necesita RORY_SALIDA y RORY_EMU. Con «reserva», solo lo último, sobre el disco que
dejó el ensayo anterior. Una ranura sin sbin/init gasta cada intento en el rescate del initramfs (15 min); aquí se dan ya por gastados."""
import base64, json, os, socket, subprocess, sys, tempfile, threading, time
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [D + '/emular', D + '/instalar']; SOLO = 'reserva' in sys.argv; sys.argv = ['x']
import pruebas as P, actualizar as A, por_red as W
V = P.V   # la versión que se ensaya
from pathlib import Path
dato = {'d': b''}; s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen()
def sirve():
    while True:
        c, _ = s.accept()
        try: c.sendall(dato['d']); c.shutdown(1); c.recv(1)
        except OSError: pass
        c.close()
threading.Thread(target=sirve, daemon=True).start()
EQ = dict(ESTABLE_SEGUNDOS=30)
if SOLO: m = P.Rory('actualiza', P.TRABAJO / 'actualiza.img', 'armv7', equipo=EQ, puerto=P.libre()); m.enciende()
else: m = P.maquina('actualiza', imagen=Path(D + '/salida/023b/rory-os-0.2.3.tar.gz'), rory='good', techo='', equipo=EQ)
(m.d / 'tuya1').write_text(f'127.0.0.1:{s.getsockname()[1]}')
NS = 'B=/run/sim/busybox; $B nsenter -t $(cat /run/sim/hw/casa.pid) -n $B nc'; I = '/run/rory-inst'
def trae(d, n): dato['d'] = d; m.sh(f'mkdir -p -m 700 {I}; {NS} 10.0.2.101 6668 </dev/null >{I}/{n}', 180); assert int(m.sh(f'stat -c %s {I}/{n}')) == len(d), n
def pide(linea, cab='', cuerpo='', plazo=300):
    m.sh(f"printf '{linea} HTTP/1.0\\r\\n{cab}\\r\\n' >{I}/p"); return m.sh(f'cat {I}/p {cuerpo} | ({NS} -w 200 192.168.77.20 80)', plazo, False).rsplit('\n', 1)[-1] if cuerpo else m.sh(f'({NS} -w 20 192.168.77.20 80) <{I}/p', 60, False)
def sube(d, n='paq', x='X-Rory: actualizar\\r\\n'): trae(d, n); return pide('POST /api/actualizar', f'{x}Content-Length: {len(d)}\\r\\n', f'{I}/{n}')
def donde(): return m.sh('cat /etc/rory-release /run/techo5/slot /data/rory/casa/marca /store/active; for x in a b; do cat /store/slots/$x.state 2>/dev/null || echo ninguno; done').split('\n')
def bien(c, q): print('BIEN ' if c else 'FALLA', q, flush=True); fallos.append(q) if not c else None
fallos = []
def arranca(que): m.vive(400); m.espera(lambda: 'la interfaz responde' in m.registro(), 400, que); m.espera(lambda: 'con dirección' in m.registro(), 300, 'sin Wi-Fi')
try:
    if not SOLO:
        arranca('0.2.3'); m.sh('mount -o remount,rw /store; mkdir -p /store/vendor/lib; rm -rf /store/slots/a; mount -o remount,ro /store; echo marca >/data/rory/casa/marca')
        img = Path(A.IMG).read_bytes(); a, c = A.sumas(); trae(img, 'rory-os.tar.gz'); trae(Path(D + '/sistema/raiz/usr/libexec/rory/actualizar').read_bytes(), 'actualizar.sh'); U = f'sh {I}/actualizar.sh {I}/rory-os.tar.gz'
        r = m.sh(f'{U} {"0" * 64} {c} 2>&1', 200, False); bien('dañada' in r and donde()[3] == 'b', f'USB, suma mala: {r}')
        r = m.sh(f'{U} {a} {"0" * 64} 2>&1', 300, False); bien('no coincide' in r and donde()[3] == 'b' and 'nueva' not in m.sh('ls /store/slots'), f'USB, contenido malo: {r}')
        r = m.sh(f'{U} {a} {c} 2>&1; grep " /store " /proc/mounts', 300, False); bien(f'instalada {V} en a; reserva en b: 0.2.3' in r and ' ro,' in r, f'USB, buena: {r}')
        m.sh(f'rm -rf {I}'); m.apaga(); m.enciende(); arranca(V); d = donde(); bien(d[:3] == [V, 'a', 'marca'], f'arranca la nueva: {d}')
        m.sh(f'mkdir -p -m 700 {I}'); r = pide('GET /basica'); bien('200 OK' in r and 'Actualizar' in r, 'la página abre'); r = pide('GET /api/estado'); bien(f'"version":"{V}"' in r, r.split('\n')[-1]); bien('404' in pide('GET /etc/passwd'), 'no entrega archivos')
        p = W.paquete(serie=2000)
        if 'trial 3' not in donde()[4]: r = sube(p); bien('cinco minutos' in r or 'trial 3' in donde()[4], f'antes de confirmarse: {r}')
        m.espera(lambda: 'trial 3' in m.sh('cat /store/slots/a.state'), 200, 'no se confirmó')
        bien('no admitida' in sube(p, x=''), 'sin la cabecera propia: rechazado')
        q = bytearray(p); q[20] ^= 1; r = sube(bytes(q)); bien('firma no es' in r, f'cabecera cambiada: {r}')
        with tempfile.TemporaryDirectory() as t: subprocess.run(['openssl', 'ecparam', '-name', 'prime256v1', '-genkey', '-noout', '-out', t + '/k'], check=True); r = sube(W.paquete(serie=3000, clave=t + '/k')); bien('firma no es' in r, f'otra clave: {r}')
        q = bytearray(p); q[-5000] ^= 1; r = sube(bytes(q)); bien('dañada' in r, f'imagen cambiada: {r}')
        r = sube(b'x' * 5000); bien('no es una' in r, f'otro archivo: {r}'); bien(donde()[:4] == [V, 'a', 'marca', 'a'], 'tras los rechazos, todo sigue igual')
        ps = m.sh('ps -o user,args | grep rory-web | grep -v grep'); bien('nobody' in ps and 'root' in ps, f'procesos: {ps.split(chr(10))}')
        t = time.time(); r = sube(p); bien(f'{{"version":"{V}"}}' in r, f'buena: {r} ({time.time() - t:.0f} s con la copia al emulador)')
        time.sleep(12); arranca('la instalada por la web'); d = donde(); bien(d[:4] == [V, 'b', 'marca', 'b'], f'se reinició sola en la nueva: {d}'); m.espera(lambda: 'trial 3' in m.sh('cat /store/slots/b.state'), 200, 'no se confirmó')
        r = sube(p); bien('más nuevo' in r, f'el mismo paquete otra vez: {r}')
    else: arranca('la que quedó'); m.sh(f'mkdir -p -m 700 {I}'); print(donde())
    m.quieto(5); m.sh('mount -o remount,rw /store; rm -f /store/slots/b/sbin/init; echo trial 0 >/store/slots/b.state; sync; mount -o remount,ro /store', 30, False); m.apaga(True); m.enciende(); arranca('la reserva'); d = donde(); bien(d[:3] == [V, 'a', 'marca'], f'nueva rota: vuelve a la reserva: {d}')
    m.espera(lambda: 'trial' not in m.sh('cat /store/slots/a.state') or 'trial 3' in m.sh('cat /store/slots/a.state'), 200, 'no se confirmó'); r = sube(W.paquete(serie=4000)); bien('{"version"' in r, f'desde la reserva también se actualiza: {r}'); time.sleep(12); arranca('tercera'); d = donde(); bien(d[:4] == [V, 'b', 'marca', 'b'], f'{d}')
finally:
    try: print(m.sh('grep -i "actualiza\\|ranura" /run/rory/registro.log; cat /run/rory/web.err', 20, False))
    except Exception as e: print(repr(e))
    m.apaga(True); print('FALLOS:', fallos or 'ninguno')
