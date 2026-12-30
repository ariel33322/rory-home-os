"""Claude Code real + hook real + gateway real, sin red externa ni cuenta, con una carpeta personal de usar y tirar.

uso: unshare -rn .venv/bin/python -I tests/extremo_a_extremo.py ~/.local/bin/claude
"""
import fcntl, glob, json, os, pty, select, signal, socket, struct, subprocess, sys, tempfile, termios, threading, time
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); BIN = os.path.abspath(sys.argv[1]); ESPERA = 8
subprocess.run(['ip', 'link', 'set', 'lo', 'up'], check=True)
tmp = tempfile.TemporaryDirectory(); H = tmp.name; proj, cfg = H + '/web', H + '/.claude'; os.makedirs(proj); os.makedirs(cfg)
KEY = 'sk-ant-prueba-falsa-000000000000'
ganchos = json.load(open(R + '/integracion/claude-hooks.json')); json.dump(json.loads(json.dumps(ganchos).replace('$HOME/rory-home/rory-ai-gateway', R)), open(cfg + '/settings.json', 'w'))
json.dump({'hasCompletedOnboarding': True, 'theme': 'dark', 'customApiKeyResponses': {'approved': [KEY[-20:]], 'rejected': []}, 'projects': {proj: {'hasTrustDialogAccepted': True, 'hasCompletedProjectOnboarding': True}}}, open(cfg + '/.claude.json', 'w'))
env = dict(HOME=H, CLAUDE_CONFIG_DIR=cfg, RORY_GATEWAY_RAIZ=H + '/gw', PATH='/usr/bin:/bin', TERM='xterm-256color', LANG='es_MX.UTF-8', ANTHROPIC_API_KEY=KEY, ANTHROPIC_BASE_URL='http://127.0.0.1:9911',
           CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_AUTOUPDATER='1', PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=R)
srv = [subprocess.Popen([sys.executable, '-I', R + '/tests/claude_falso.py']),
       subprocess.Popen([sys.executable, '-c', f"import asyncio\nfrom rory_gateway.servicio import Servicio\ns=Servicio(codex=False); s.monitor.cfg.update(espera_permiso_s={ESPERA}, tarea_minima_s=0); asyncio.run(s.correr(lambda: print('listo',flush=True)))"], env=env, stdout=subprocess.PIPE)]
srv[1].stdout.readline()
def pide(op, **k):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(H + '/gw/ejecucion/api.sock'); s.sendall(json.dumps(dict(op=op, **k)).encode() + b'\n'); return json.loads(s.makefile().readline())['datos']
pid, fd = pty.fork()
if pid == 0: os.chdir(proj); os.execve(BIN, ['claude', '--permission-mode', 'default'], env)
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 120, 0, 0))
def lee():
    while True:
        try: os.read(fd, 65536)
        except OSError: return
threading.Thread(target=lee, daemon=True).start()
def hasta(f, seg, que):
    fin = time.time() + seg
    while time.time() < fin:
        if x := f(): return x
        time.sleep(.1)
    raise SystemExit('FALLO: no ocurrió: ' + que)
desde = 0
def tipos(): return [(a['tipo'], a['estado']) for a in reversed(pide('avisos')) if a['id'] > desde]
def caso(n):
    global desde
    desde = max([a['id'] for a in pide('avisos')], default=0); os.write(fd, ('CASO_' + n).encode()); time.sleep(.6); os.write(fd, b'\r')
def permiso(): hasta(lambda: pide('agentes')['permisos'], 15, 'solicitud de permiso')
def comprueba(n, bien, v): print(('bien  ' if bien else 'FALLO ') + n, v, flush=True); malos.append(n) if not bien else None
malos = []
try:
    hasta(lambda: pide('agentes')['sesiones'], 20, 'inicio de sesión'); hasta(lambda: glob.glob(cfg + '/sessions/*.json'), 5, 'archivo de sesión'); time.sleep(2)   # la caja de texto tarda en aceptar teclas
    caso('APROBAR'); permiso(); time.sleep(1); os.write(fd, b'\r'); hasta(lambda: not pide('agentes')['permisos'], 4, 'detectar la aprobación antes de que acabe el comando')
    hasta(lambda: ('fin', 'informado') in tipos(), 20, 'fin'); comprueba('aprobado, con un comando de 12 s: sin aviso de pendiente', tipos() == [('fin', 'informado')], tipos())
    caso('ESPERAR'); permiso(); hasta(lambda: ('permiso_vencido', 'pendiente') in tipos(), ESPERA + 4, 'aviso de pendiente')
    os.write(fd, b'\x1b'); hasta(lambda: not pide('agentes')['permisos'], 4, 'detectar la negativa'); comprueba('ignorado y luego negado: avisa y después se actualiza', tipos() == [('permiso', 'resuelto'), ('permiso_vencido', 'resuelto')], tipos())
    caso('DOBLE'); permiso(); time.sleep(1); os.write(fd, b'\r'); hasta(lambda: (p := pide('agentes')['permisos']) and len(p) == 1 and p[0]['id'] > 3, 5, 'segunda solicitud'); time.sleep(1); os.write(fd, b'\r')
    hasta(lambda: ('fin', 'informado') in tipos(), 10, 'fin'); comprueba('dos permisos seguidos, contestados: sin avisos', tipos() == [('fin', 'informado')], tipos())
    caso('LIMITE'); hasta(lambda: tipos(), 10, 'límite'); comprueba('límite de uso', tipos() == [('limite', 'informado')], tipos())
    caso('MATAR'); permiso(); os.kill(pid, signal.SIGKILL); os.waitpid(pid, 0); hasta(lambda: not pide('agentes')['permisos'], 5, 'detectar el cierre forzado'); time.sleep(ESPERA + 1)
    comprueba('cierre forzado con permiso abierto: no queda pendiente', all(t != 'permiso_vencido' for t, _ in tipos()), tipos())
finally:
    for p in srv: p.terminate(); p.wait()
    try: os.kill(pid, signal.SIGKILL)
    except OSError: pass
raise SystemExit(1 if malos else 0)
