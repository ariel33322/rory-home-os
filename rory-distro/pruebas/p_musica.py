#!/usr/bin/env python3
"""rory-musica en la Dell (ASan y UBSan): la prueba hace de rory-hw, de go-librespot y de su API. Sin red ni cuenta. p_musica.py SALIDA"""
import array, json, math, os, socket, struct, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
P = Path(__file__).resolve().parents[1]; S = Path(sys.argv[1]).resolve(); S.mkdir(parents=True, exist_ok=True); n = 0
def ok(c, q):
    global n; n += 1
    if not c: sys.exit(f'FALLA: {q}\n' + (S / 'musica.txt').read_text()[-1500:])
inc = S / 'inc'; inc.mkdir(exist_ok=True); (inc / 'voz').exists() or (inc / 'voz').symlink_to(P / 'voz/echo')
subprocess.run(['cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Wno-misleading-indentation', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined', f'-I{inc}', f'-I{P}/origen', f'-I{P}/servicios', P / 'servicios/rory-musica.c', P / 'servicios/comun.c', P / 'origen/engine/json.c', P / 'voz/echo/audio.c', '-lm', '-lpthread', '-o', S / 'rory-musica'], check=True)
E = dict(sesion=True, sonando=False, pos=0); H = []
class Api(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def r(self, c, d=None):
        self.send_response(c); self.end_headers(); d is not None and self.wfile.write(json.dumps(d).encode())
    def do_GET(self):
        u = urlparse(self.path)
        if not E['sesion']: return self.r(204)
        if u.path == '/status': return self.r(200, dict(stopped=False, paused=not E['sonando'], track=dict(name='Canción "ñ"', artist_names=['Ártista'], position=1500, duration=200000)))
        H.append((u.path, parse_qs(u.query))); self.r(200, dict(items=[] if 'nada' in self.path else [dict(uri='spotify:artist:1', name='Café Tacvba')]))
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers['Content-Length'])) or b'{}'); H.append((self.path, b))
        if self.path == '/player/pause': E['sonando'] = False
        if self.path in ('/player/resume', '/player/next', '/player/prev'): E['sonando'] = True
        if self.path == '/player/play': E['sonando'] = not b['paused']
        self.r(200)
srv = HTTPServer(('127.0.0.1', 0), Api); threading.Thread(target=srv.serve_forever, daemon=True).start()
casa = Path(tempfile.mkdtemp()); (S / 'falso').write_text(f'#!/bin/sh\necho "$@" >{S}/args; env >{S}/env; ls /proc/self/fd >{S}/fds; exec sleep 1000\n'); (S / 'falso').chmod(0o755)
hw, h2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
p = subprocess.Popen(['sh', '-c', f'exec "$0" 3<&{h2.fileno()}', S / 'rory-musica'], pass_fds=[h2.fileno()], env=dict(PATH='/usr/bin:/bin', RORY_CASA=str(casa), MUSICA_API=str(srv.server_port), MUSICA_PROGRAMA=str(S / 'falso'), MUSICA_PRUEBA='1', ASAN_OPTIONS='detect_leaks=0'), stderr=open(S / 'musica.txt', 'w')); h2.close(); M = []
def espera(que, s=8):
    fin = time.time() + s
    while True:
        for k, x in enumerate(M):
            if que(x): return M.pop(k)
        if time.time() > fin or p.poll() is not None: ok(False, f'no llegó lo esperado; hay {M[-6:]}; salida {p.poll()}')
        hw.settimeout(.2)
        try: b = hw.recv(8192).decode(); b and M.append(b)
        except (TimeoutError, OSError): pass
def pide(**k): hw.send(b'musica ' + json.dumps(k).encode()); return json.loads(espera(lambda m: m.startswith('resultado '), 12)[10:])
def hasta(f, q, s=6):
    fin = time.time() + s
    while not f(): ok(time.time() < fin, q); time.sleep(.05)
try:
    hw.send(b'volumen 100'); x = json.loads(espera(lambda m: '"media"' in m)); ok(x['media']['title'] == 'Canción "ñ"' and x['media']['artist'] == 'Ártista' and x['media']['pos'] == 1.5 and not x['media']['playing'], x)
    hasta(lambda: (S / 'fds').exists() and (S / 'fds').read_text(), 'no abrió go-librespot'); ok((S / 'args').read_text().strip() == f'--config_dir {casa}', 'argumentos'); ok(set((S / 'fds').read_text().split()) <= {'0', '1', '2', '3'}, 'hereda descriptores'); c = (casa / 'config.yml').read_text(); ok('persist_credentials: true' in c and 'address: 127.0.0.1' in c and str(casa / 'sonido') in c, c); ok(oct((casa / 'sonido').stat().st_mode & 0o777) == '0o600', 'permisos de la tubería')
    f = os.open(casa / 'sonido', os.O_WRONLY); tono = b''.join(struct.pack('<hh', int(8000 * math.sin(2 * math.pi * 1000 * i / 44100)), int(4000 * math.sin(2 * math.pi * 1000 * i / 44100))) for i in range(44100 * 2)); corta = threading.Event()
    def toca():
        i = 0
        while not corta.is_set(): i += os.write(f, tono[i % len(tono):i % len(tono) + 4096])
    h = threading.Thread(target=toca, daemon=True); h.start(); espera(lambda m: m == 'altavoz')
    def da():
        r, w = os.pipe(); hw.sendmsg([b'altavoz'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [w]))]); os.close(w); return r
    r = da(); b = b''
    while len(b) < 48000 * 4: b += os.read(r, 65536)
    v = array.array('h', b[9600:len(b) // 4 * 4]); L, R = v[::2], v[1::2]; cr = sum(1 for a, z in zip(L, L[1:]) if a < 0 <= z) / (len(L) / 48000); ok(abs(cr - 1000) < 3, f'1 kHz salió a {cr:.1f} Hz'); ok(abs(max(L) - 8000) < 200 and abs(max(R) - 4000) < 120, (max(L), max(R)))
    k = 2 * math.pi * 1000 / 48000; N = 9600; X = L[:N]; a = 2 / N * sum(x * math.sin(k * i) for i, x in enumerate(X)); z = 2 / N * sum(x * math.cos(k * i) for i, x in enumerate(X)); err = math.sqrt(sum((x - a * math.sin(k * i) - z * math.cos(k * i)) ** 2 for i, x in enumerate(X)) / N); snr = 20 * math.log10(math.hypot(a, z) / math.sqrt(2) / err); ok(snr > 60, f'conversión con {snr:.0f} dB')
    E['sonando'] = True; t0 = time.time(); hw.send(b'voz 1'); espera(lambda m: m == 'altavoz 0', 1); ok(time.time() - t0 < .3, 'tardó en soltar el altavoz'); hasta(lambda: ('/player/pause', {}) in H, 'no pausó'); M.clear(); time.sleep(.6); ok('altavoz' not in M, 'pidió el altavoz durante la conversación')
    x = pide(n=1, accion='poner', tipo='artista', busca='Café Tacvba & más'); ok(x['ok'] and 'Café Tacvba' in x['texto'], x); ok(('/search/artists', dict(limit=['1'], q=['Café Tacvba & más'])) in H and ('/player/play', dict(uri='spotify:artist:1', paused=True)) in H, H)
    H.clear(); hw.send(b'voz 0'); hasta(lambda: ('/player/resume', {}) in H, 'no siguió'); espera(lambda m: m == 'altavoz'); hw.send(b'altavoz no'); espera(lambda m: m == 'altavoz'); r = da()
    hw.send(b'voz 1'); espera(lambda m: m == 'altavoz 0'); hasta(lambda: not E['sonando'], 'no pausó'); x = pide(n=2, accion='pausar'); ok(x['ok'], x); H.clear(); hw.send(b'voz 0'); time.sleep(1); ok(('/player/resume', {}) not in H, 'siguió sonando pese a pedir pausa')
    x = pide(n=3, accion='poner', busca='nada'); ok(not x['ok'] and 'no se encontró' in x['texto'], x); x = pide(n=4, accion='volar'); ok(not x['ok'], x); x = pide(n=5, accion='que_suena'); ok(x['texto'] == 'Canción "ñ", de Ártista', x)
    hw.send(b'media toggle'); hasta(lambda: E['sonando'], 'botón de la pantalla'); hw.send(b'media next'); hasta(lambda: ('/player/next', {}) in H, 'siguiente')
    E['sesion'] = False; x = pide(n=6, accion='seguir'); ok(not x['ok'] and 'Rory Echo' in x['texto'], x); x = pide(n=7, accion='poner', busca='algo'); ok(not x['ok'] and 'Rory Echo' in x['texto'], x); espera(lambda m: m == '{"media":{"ok":false}}')
    hw.send(b'musica {mal'); hw.send(b'nada'); hw.send(b'suelta'); time.sleep(.3); ok(p.poll() is None, 'se cerró'); hw.close(); p.wait(6); ok(p.returncode == 0, p.returncode); ok('ERROR' not in (S / 'musica.txt').read_text() and 'runtime error' not in (S / 'musica.txt').read_text(), 'ASan')
finally: p.poll() is None and p.kill()
print(f'p_musica: {n} comprobaciones, conversión a {snr:.0f} dB')
sys.stdout.flush(); os._exit(0)
