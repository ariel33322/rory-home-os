"""Prueba con las cuentas reales (gasta un poco de la suscripción) y el servicio instalado. uso: real.py CARPETA_VACIA"""
import fcntl, json, os, pty, re, select, signal, socket, struct, subprocess, sys, termios, threading, time
from websockets.sync.client import unix_connect
D = os.path.abspath(sys.argv[1]); C, X = D + '/rory-claude', D + '/rory-codex'
for d in (C, X): os.makedirs(d, exist_ok=True)
SOCK = os.environ['XDG_RUNTIME_DIR'] + '/rory-ai-gateway/api.sock'; malos = []
def pide(op, **k):
    for _ in range(50):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(SOCK); s.sendall(json.dumps(dict(op=op, **k)).encode() + b'\n'); r = json.loads(s.makefile().readline())
                if not r['ok']: raise SystemExit(r)
                return r['datos']
        except (OSError, ValueError): time.sleep(.1)
    raise SystemExit('gateway no responde')
def hasta(f, seg, que):
    t = time.time()
    while time.time() - t < seg:
        if x := f(): return x, round(time.time() - t, 1)
        time.sleep(.1)
    raise RuntimeError('no ocurrió: ' + que)
def abiertos(p): return [x for x in pide('agentes')['permisos'] if x['proyecto'] == p]
base = max([a['id'] for a in pide('avisos')], default=0)
def avisos(p): return [(a['tipo'], a['estado']) for a in reversed(pide('avisos')) if a['id'] > base and a['proyecto'] == p]
def reinicia():      # reset-failed: los reinicios a mano también cuentan para el límite de 5 en 5 minutos
    for o in ('reset-failed', 'restart'): subprocess.run(['systemctl', '--user', o, 'rory-ai-gateway'], check=True)
def nota(n, bien, *v): print('bien ' if bien else 'FALLO', n, *v, flush=True); bien or malos.append(n)
env = {k: v for k, v in os.environ.items() if not re.match(r'CLAUDE|ANTHROPIC|OPENAI', k)}; env['TERM'] = 'xterm-256color'; sal = bytearray()
def abre():
    sal.clear(); pid, fd = pty.fork()
    if pid == 0: os.chdir(C); os.execvpe(os.path.expanduser('~/.local/bin/claude'), ['claude', '--model', 'haiku', '--permission-mode', 'default'], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 120, 0, 0))
    def lee():
        while True:
            try: sal.extend(os.read(fd, 65536))
            except OSError: return
    threading.Thread(target=lee, daemon=True).start()
    texto = lambda: re.sub(rb'\x1b\[[0-9;?]*[A-Za-z]|\s', b'', bytes(sal))
    viva = lambda: any(s['proyecto'] == 'rory-claude' for s in pide('agentes')['sesiones'])
    fin = time.time() + 30
    while not viva():
        if time.time() > fin: raise RuntimeError('Claude no arrancó: ' + texto()[-300:].decode(errors='replace'))
        if b'Itrustthisfolder' in texto(): time.sleep(.5); sal.clear(); os.write(fd, b'\x1b[B'); time.sleep(.5); os.write(fd, b'\r')   # carpeta vacía de la prueba
        time.sleep(.3)
    time.sleep(2); return pid, fd
def di(fd, t): sal.clear(); os.write(fd, t.encode()); time.sleep(.8); os.write(fd, b'\r')
def contesta(fd, tecla, que):
    """Espera a que el cuadro esté en pantalla, pulsa y mide cuánto tarda el gateway en cancelar el pendiente."""
    hasta(lambda: b'Doyouwanttoproceed' in re.sub(rb'\x1b\[[0-9;?]*[A-Za-z]|\s', b'', bytes(sal)), 15, 'cuadro de permiso'); time.sleep(.5)
    for _ in range(3):
        os.write(fd, tecla)
        try: return hasta(lambda: not abiertos('rory-claude'), 4, que)[1]
        except RuntimeError: pass      # la tecla llegó antes de que el cuadro la aceptara
    raise RuntimeError('no ocurrió: ' + que)
class Codex:
    def __init__(s):
        s.w = unix_connect(os.path.expanduser('~/.codex/app-server-control/app-server-control.sock'), 'ws://localhost/', compression=None, max_size=None); s.n = 0; s.req = None; s.r = {}; s.hechos = []
        threading.Thread(target=s.lee, daemon=True).start()
        s.rpc('initialize', clientInfo=dict(name='rory_prueba', title='Rory prueba', version='0')); s.w.send('{"jsonrpc":"2.0","method":"initialized"}')
        s.t = s.rpc('thread/start', cwd=X, ephemeral=False, approvalPolicy='untrusted', approvalsReviewer='user', sandbox='workspace-write')['thread']['id']
    def lee(s):
        try:
            for m in s.w:
                d = json.loads(m)
                if 'id' in d and 'method' in d: s.req = d
                elif 'id' in d: s.r[d['id']] = d
                elif d.get('method') == 'turn/completed': s.hechos.append(d['params']['turn']['status'])
        except Exception: pass
    def rpc(s, m, **p):
        s.n += 1; i = s.n; s.w.send(json.dumps(dict(jsonrpc='2.0', id=i, method=m, params=p))); r, _ = hasta(lambda: s.r.get(i), 30, m)
        if 'error' in r: raise RuntimeError(f'{m}: {r["error"]}')
        return r['result']
    def turno(s, t): s.req = None; s.rpc('turn/start', threadId=s.t, input=[dict(type='text', text=t)], effort='low')
    def contesta(s, dec): s.w.send(json.dumps(dict(jsonrpc='2.0', id=s.req['id'], result=dict(decision=dec)))); s.req = None
pid = fd = cx = None
pide('configurar', seccion='monitor', cambios=dict(espera_permiso_s=30, tarea_minima_s=0))
try:
    cx = Codex(); time.sleep(3)      # que el vigía conozca la sesión
    pid, fd = abre(); nota('inicio de sesión detectado en Claude y Codex', True)
    # 1. aprobar un comando largo en Claude
    di(fd, 'Ejecuta con Bash, en una sola llamada y sin nada más, exactamente: sleep 8 && touch uno.txt'); hasta(lambda: abiertos('rory-claude'), 60, 'permiso de Claude'); s = contesta(fd, b'\r', 'cerrar al aprobar'); nota('Claude, aprobar: se cancela mientras el comando sigue', not os.path.exists(C + '/uno.txt'), f'{s} s')
    hasta(lambda: ('fin', 'informado') in avisos('rory-claude'), 60, 'fin de Claude'); n0 = len(avisos('rory-claude')); nota('Claude, aprobar: termina y nada queda pendiente', avisos('rory-claude') in ([('fin', 'informado')], [('permiso', 'resuelto'), ('fin', 'informado')]) and os.path.exists(C + '/uno.txt'), avisos('rory-claude'))
    # 2. los dos sin contestar, con reinicios del servicio
    time.sleep(5.5); di(fd, 'Ejecuta con Bash exactamente: touch dos.txt'); cx.turno('Ejecuta exactamente este comando de shell y nada más: touch uno.txt')
    hasta(lambda: cx.req, 90, 'solicitud real de Codex'); hasta(lambda: abiertos('rory-claude') and abiertos('rory-codex'), 60, 'ambos permisos'); nota('Codex: solicitud real detectada', cx.req['method'].endswith('requestApproval'), cx.req['method'])
    time.sleep(4); reinicia()
    v = ('permiso_vencido', 'pendiente'); hasta(lambda: v in avisos('rory-claude') and v in avisos('rory-codex'), 50, 'avisos de permiso vencido')
    for _ in range(2): reinicia(); hasta(lambda: pide('estado')['codex_conectado'], 15, 'reconexión'); time.sleep(5)
    a, b = avisos('rory-claude')[n0:], avisos('rory-codex'); nota('tres reinicios con permisos abiertos: sin duplicados', a == b == [('permiso', 'pendiente'), v], a, b)
    s = contesta(fd, b'\x1b', 'cerrar al rechazar'); nota('Claude, rechazar: se cancela y el aviso se actualiza', {e for _, e in avisos('rory-claude')[n0:]} == {'resuelto'} and not os.path.exists(C + '/dos.txt'), f'{s} s')
    cx.contesta('accept'); _, s = hasta(lambda: not abiertos('rory-codex'), 10, 'cerrar al aprobar en Codex'); nota('Codex, aprobar: se cancela', True, f'{s} s')
    hasta(lambda: cx.hechos, 90, 'fin de Codex'); hasta(lambda: ('fin', 'informado') in avisos('rory-codex'), 15, 'aviso de fin de Codex'); nota('Codex: un solo aviso de fin', avisos('rory-codex').count(('fin', 'informado')) == 1 and os.path.exists(X + '/uno.txt'), avisos('rory-codex'))
    # 3. rechazar en Codex y cerrar Claude con un permiso abierto
    cx.turno('Ejecuta exactamente este comando de shell y nada más; si se rechaza, no insistas: touch dos.txt'); di(fd, 'Ejecuta con Bash exactamente: touch tres.txt')
    hasta(lambda: cx.req, 90, 'segunda solicitud de Codex'); hasta(lambda: abiertos('rory-codex') and abiertos('rory-claude'), 60, 'permisos'); cx.contesta('cancel')
    _, s = hasta(lambda: not abiertos('rory-codex'), 10, 'cerrar al rechazar en Codex'); nota('Codex, rechazar: se cancela', not os.path.exists(X + '/dos.txt'), f'{s} s')
    os.kill(pid, signal.SIGTERM); os.waitpid(pid, 0); pid = None; _, s = hasta(lambda: not abiertos('rory-claude'), 6, 'cerrar al terminar la sesión'); nota('Claude, cerrar la sesión: se cancela', True, f'{s} s')
    # 4. cierre forzado
    pid, fd = abre(); di(fd, 'Ejecuta con Bash exactamente: touch cuatro.txt'); hasta(lambda: abiertos('rory-claude'), 60, 'permiso'); os.kill(pid, signal.SIGKILL); os.waitpid(pid, 0); pid = None
    _, s = hasta(lambda: not abiertos('rory-claude'), 6, 'cierre forzado'); nota('Claude, cierre forzado: se cancela', True, f'{s} s')
    n = len(avisos('rory-claude')) + len(avisos('rory-codex')); time.sleep(32); nota('nada nuevo después de pasar el plazo', len(avisos('rory-claude')) + len(avisos('rory-codex')) == n); print('     Claude:', avisos('rory-claude')); print('     Codex:', avisos('rory-codex'))
except (RuntimeError, SystemExit, subprocess.CalledProcessError) as e:
    nota(str(e), False); print(re.sub(rb'\x1b\[[0-9;?]*[A-Za-z]', b' ', bytes(sal))[-700:].decode(errors='replace'))
finally:
    if pid: os.kill(pid, signal.SIGKILL)
    if cx:
        try: cx.rpc('thread/delete', threadId=cx.t)      # la sesión que creó esta prueba
        except Exception as e: print('limpieza de Codex:', e)
        cx.w.close()
    reinicia(); pide('configurar', seccion='monitor', cambios=dict(espera_permiso_s=900, tarea_minima_s=15))
raise SystemExit(bool(malos))
