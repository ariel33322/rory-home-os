"""Gateway real + receptor y emergente reales de Quickshell, en un bus D-Bus privado. No toca el escritorio en uso.
uso: dbus-run-session -- .venv/bin/python tests/escritorio_real.py CARPETA_QML CARPETA_SALIDA"""
import hashlib, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
R = Path(__file__).resolve().parents[1]; Q, O = map(Path, sys.argv[1:3]); H = Path(tempfile.mkdtemp(prefix='rory-esc-')); malos = []
for f in ('RoryNotificationSource.qml', 'RoryAgentToast.qml'): shutil.copy(Q / f, H)
shutil.copy(R / 'tests/escritorio.qml', H / 'shell.qml'); env = dict(os.environ, RORY_GATEWAY_RAIZ=str(H / 'gw'), PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(R), XDG_CACHE_HOME=str(H))
def hasta(f, seg, que):
    fin = time.time() + seg
    while time.time() < fin:
        try:
            if x := f(): return x
        except (OSError, ValueError): pass
        time.sleep(.1)
    raise RuntimeError('no ocurrió: ' + que)
def qs(*a): return subprocess.run(['qs', 'ipc', '-p', str(H / 'shell.qml'), 'call', 'p', *a], capture_output=True, text=True, env=env).stdout
def ve(): return json.loads(qs('estado'))
def pide(op, **k):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(H / 'gw/ejecucion/api.sock')); s.sendall(json.dumps(dict(op=op, **k)).encode() + b'\n'); r = json.loads(s.makefile().readline())
        if not r['ok']: raise RuntimeError(r['mensaje'])
        return r['datos']
def ev(tipo, sesion='s', **k): pide('evento', evento=dict(agente=k.pop('agente', 'codex'), sesion=sesion, proyecto=k.pop('proyecto', 'mi-web'), tipo=tipo, **k))
def gw(): p = subprocess.Popen([sys.executable, '-c', "import asyncio\nfrom rory_gateway.servicio import Servicio\nasyncio.run(Servicio(codex=False).correr())"], env=env); hasta(lambda: pide('estado'), 8, 'gateway'); return p
def nota(n, b, v=''): print('bien ' if b else 'FALLO', n, v if not b else '', flush=True); b or malos.append(n)
def foto(n): time.sleep(.4); subprocess.run(['grim', '-g', f'{ancho - 400},30 400x150', str(O / (n + '.png'))])
mon = json.loads(subprocess.run(['hyprctl', 'monitors', '-j'], capture_output=True, text=True).stdout)[0]; ancho = int(mon['width'] / mon['scale']); O.mkdir(exist_ok=True)
P = G = None
try:
    G = gw(); pide('configurar', seccion='escritorio', cambios=dict(volumen=.03, segundos=3)); ev('fin', 'antes', proyecto='previo'); time.sleep(3)
    nota('sin escritorio: espera sin perderlo', pide('avisos')[0]['escritorio'] == '')
    P = subprocess.Popen(['qs', '--no-color', '-p', str(H / 'shell.qml')], env=env, stdout=open(H / 'qs.log', 'w'), stderr=subprocess.STDOUT)
    hasta(lambda: ve()['receptor'] == 'ready', 15, 'receptor'); nota('el receptor corregido arranca', True)
    v = hasta(lambda: (x := ve())['visible'] and x, 12, 'aviso previo'); nota('aviso anterior al arranque del escritorio', 'terminó una tarea' in v['visible'], v)
    hasta(lambda: not ve()['visible'], 6, 'ocultar'); nota('se oculta solo y queda en la campana', len(ve()['campana']) == 1)
    tonos = {}
    for tipo, ses, agente, txt, k in (('fin', 'a', 'claude', 'Claude Code terminó una tarea', {}), ('fallo', 'b', 'codex', 'Codex se detuvo por un error', {}), ('limite', 'c', 'claude', 'Claude Code alcanzó su límite de uso', {}), ('fin', 'd', 'codex', 'Codex espera tu respuesta', dict(pregunta=True))):
        ev(tipo, ses, agente=agente, **k); v = hasta(lambda: (x := ve())['visible'] and x, 8, txt); tonos[txt] = v['tono']; b = v['campana'][-1]
        nota('aviso: ' + txt, v['visible'] == txt and 'Proyecto: mi-web' in b[2] and socket.gethostname() in b[2] and v['volumen'] == .03, v); foto(ses); qs('limpiar'); hasta(lambda: not ve()['visible'], 4, 'cerrar')
    ti = list(tonos.values()); nota('tonos distintos por grupo', ti[1] == ti[2] and len({ti[0], ti[1], ti[3]}) == 3, tonos)
    # permiso de más de 15 minutos: solicitud con fecha de hace 14:57, confirmada por un archivo de sesión real de este proceso
    n = ve()['popups']; ev('permiso', 'p', agente='gemini'); time.sleep(5); nota('un permiso reciente no interrumpe', ve()['popups'] == n)
    pide('configurar', seccion='monitor', cambios=dict(espera_permiso_s=30)); pide('configurar', seccion='escritorio', cambios=dict(tipos=dict(permiso_incierto=True)))
    v = hasta(lambda: (x := ve())['visible'] and x, 40, 'permiso'); nota('permiso vencido sin confirmar', 'pidió autorización' in v['visible'], v); foto('p')
    G.terminate(); G.wait(); G = gw(); time.sleep(4); n2 = ve()['popups']; G.kill(); G.wait(); (H / 'gw/ejecucion/api.sock').unlink(missing_ok=True); G = gw(); time.sleep(4); nota('dos reinicios (uno forzado): sin repetir', ve()['popups'] == n2 == n + 1, (n, n2, ve()['popups']))
    ev('turno', 'p', agente='gemini'); hasta(lambda: not ve()['campana'], 5, 'retirar'); nota('al contestar, se retira de pantalla y campana', True)
    n = ve(); ev('turno', 'q'); ev('fin', 'q', duracion=4); ev('turno', 'r', agente='claude'); ev('fin', 'r', agente='claude'); ev('inicio', 'u'); ev('cierre', 'u'); time.sleep(4); x = ve(); nota('respuestas cortas, inicio y cierre no avisan', x['popups'] == n['popups'] and not x['campana'], x)
    ev('fin', 'w'); ev('turno', 'w'); time.sleep(4); nota('si sigue trabajando, no dice que terminó', ve()['popups'] == n['popups'])
    qs('silencio', 'true'); ev('fin', 'x'); hasta(lambda: ve()['campana'], 6, 'campana'); time.sleep(.5); x = ve(); nota('No molestar: solo campana, sin emergente ni sonido', (x['popups'], x['sonidos']) == (n['popups'], n['sonidos']), x); qs('silencio', 'false'); qs('limpiar')
    for g, t in (('fin', 'fin'), ('error', 'fallo'), ('permiso', 'permiso_vencido')):
        pide('configurar', seccion='escritorio', cambios=dict(sonidos={g: False})); s0 = ve()['sonidos']; pide('probar', tipo=t); x = hasta(lambda: (x := ve())['visible'] and x, 5, t); nota(f'sonido «{g}» desactivado: se ve pero no suena', x['sonidos'] == s0, x); qs('limpiar'); hasta(lambda: not ve()['visible'], 4, 'cerrar')
    pide('configurar', seccion='escritorio', cambios=dict(tipos=dict(fallo=False))); n = ve()['popups']; ev('fallo', 'y'); time.sleep(1.5); pide('configurar', seccion='escritorio', cambios=dict(activo=False)); ev('fin', 'z'); time.sleep(3.5); nota('tipo apagado y notificaciones apagadas', ve()['popups'] == n)
    log = (H / 'qs.log').read_text(); import re; m = re.findall(r'.*(?:TypeError|ReferenceError|Binding loop|Cannot).*', log); nota('sin errores de QML', not m, m[:3])
except RuntimeError as e: nota(str(e), False, (H / 'qs.log').read_text()[-900:] if (H / 'qs.log').exists() else '')
finally:
    for p in (P, G):
        if p: p.terminate(); p.wait()
    shutil.rmtree(H)
raise SystemExit(bool(malos))
