#!/usr/bin/env python3
"""Pruebas en la Dell (ASan/UBSan) de rory-btbridge y la integración Bluetooth en rory-musica. Sin hardware ni red. p_bt.py SALIDA"""
import array, json, math, os, pty, select, socket, struct, subprocess, sys, tempfile, termios, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

P = Path(__file__).resolve().parents[1]
S = Path(sys.argv[1]).resolve()
S.mkdir(parents=True, exist_ok=True)
n = 0


def ok(c, q):
    global n
    n += 1
    if not c:
        sys.exit(f'FALLA: {q}')


def raw_pty():
    m, sl = pty.openpty()
    attrs = termios.tcgetattr(sl)
    attrs[0] = attrs[1] = attrs[3] = 0
    attrs[2] |= termios.CS8
    attrs[6][termios.VMIN] = 1
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(sl, termios.TCSANOW, attrs)
    os.set_blocking(m, False)
    return m, sl, os.ttyname(sl)


def lee_exacto(fd, cuantos, seg=3.0):
    buf = bytearray()
    fin = time.time() + seg
    while len(buf) < cuantos and time.time() < fin:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                d = os.read(fd, cuantos - len(buf))
                if d:
                    buf.extend(d)
            except BlockingIOError:
                pass
    return bytes(buf)


def prueba_btbridge():
    exe = S / 'rory-btbridge'
    subprocess.run([
        'cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
        '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
        P / 'servicios/rory-btbridge.c', '-lpthread', '-o', exe,
    ], check=True)

    stp_m, stp_s, stp_name = raw_pty()
    vhci_m, vhci_s, vhci_name = raw_pty()
    log = S / 'btbridge.txt'
    proc = subprocess.Popen(
        [exe],
        env=dict(PATH='/usr/bin:/bin', BT_STP=stp_name, BT_VHCI=vhci_name, BT_BDADDR='a1b2c3d4e5f6', ASAN_OPTIONS='detect_leaks=0'),
        stderr=open(log, 'w'),
    )
    try:
        # 1. Comando MediaTek 0xFC1A con MAC en little-endian
        cmd = lee_exacto(stp_m, 10)
        ok(cmd == bytes([0x01, 0x1a, 0xfc, 0x06, 0xf6, 0xe5, 0xd4, 0xc3, 0xb2, 0xa1]), f'0xFC1A: {cmd.hex()}')
        os.write(stp_m, bytes([0x04, 0x0e, 0x04, 0x01, 0x1a, 0xfc, 0x00]))

        # 2. Registro de controlador virtual en vhci
        reg = lee_exacto(vhci_m, 2)
        ok(reg == b'\xff\x00', f'vhci create: {reg.hex()}')

        # 3. Paquete vendor 0xff desde vhci no se reenvía; comando HCI 0x01 sí
        os.write(vhci_m, b'\xff\x01\x00\x00')
        time.sleep(0.05)
        os.write(vhci_m, b'\x01\x03\x0c\x00')
        fwd = lee_exacto(stp_m, 4)
        ok(fwd == b'\x01\x03\x0c\x00', f'vhci->stp: {fwd.hex()}')

        # 4. Read Local Supported Commands fragmentado: rellena octetos LE 25-28
        pkt = bytes([0x04, 0x0e, 68, 0x01, 0x02, 0x10, 0x00]) + bytes(64)
        os.write(stp_m, pkt[:20])
        time.sleep(0.05)
        os.write(stp_m, pkt[20:])
        got = lee_exacto(vhci_m, 71)
        ok(len(got) == 71 and got[7 + 25:7 + 29] == bytes([0xf7, 0xff, 0xff, 0x7f]), f'LE cmds: {got[7+25:7+29].hex()}')

        # 5. Clave de enlace P-256 (0x08 -> 0x05 y 0x07 -> 0x04)
        for orig, esp in ((0x08, 0x05), (0x07, 0x04)):
            lk = bytes([0x04, 0x18, 0x17]) + bytes(range(22)) + bytes([orig])
            os.write(stp_m, lk)
            g = lee_exacto(vhci_m, 26)
            ok(len(g) == 26 and g[25] == esp, f'p192 {orig}->{g[25] if len(g)==26 else g.hex()}')

        # 6. Byte basura delante de un paquete ACL válido
        acl = bytes([0x02, 0x01, 0x20, 0x04, 0x00, 0xaa, 0xbb, 0xcc, 0xdd])
        os.write(stp_m, b'\x99' + acl)
        g = lee_exacto(vhci_m, len(acl))
        ok(g == acl, f'acl tras basura: {g.hex()}')

        proc.terminate()
        proc.wait(5)
        txt = log.read_text()
        ok('ERROR' not in txt and 'runtime error' not in txt, txt)
    finally:
        if proc.poll() is None:
            proc.kill()
        for fd in (stp_m, stp_s, vhci_m, vhci_s):
            os.close(fd)


def prueba_musica_bt():
    inc = S / 'inc'
    inc.mkdir(exist_ok=True)
    (inc / 'voz').exists() or (inc / 'voz').symlink_to(P / 'voz/echo')
    exe = S / 'rory-musica'
    subprocess.run([
        'cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Wno-misleading-indentation',
        '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
        f'-I{inc}', f'-I{P}/origen', f'-I{P}/servicios',
        P / 'servicios/rory-musica.c', P / 'servicios/comun.c', P / 'origen/engine/json.c', P / 'voz/echo/audio.c',
        '-lm', '-lpthread', '-o', exe,
    ], check=True)

    sp_estado = dict(sesion=False, sonando=False)
    sp_hits = []

    class Api(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def r(self, c, d=None):
            self.send_response(c); self.end_headers()
            if d is not None: self.wfile.write(json.dumps(d).encode())
        def do_GET(self):
            if not sp_estado['sesion']: return self.r(204)
            self.r(200, dict(stopped=False, paused=not sp_estado['sonando'], track=dict(name='SpSong', artist_names=['SpArt'], position=0, duration=120000)))
        def do_POST(self):
            sp_hits.append(self.path)
            if self.path == '/player/pause': sp_estado['sonando'] = False
            if self.path == '/player/resume': sp_estado['sonando'] = True
            self.r(200)

    srv = HTTPServer(('127.0.0.1', 0), Api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    casa = Path(tempfile.mkdtemp(dir=S))
    falso_sp = S / 'falso_sp'
    falso_sp.write_text('#!/bin/sh\nexec sleep 1000\n')
    falso_sp.chmod(0o755)

    bt_cmds_log = S / 'bt_cmds.txt'
    bt_ctrl_fifo = S / 'bt_in'
    os.path.exists(bt_ctrl_fifo) and os.unlink(bt_ctrl_fifo)
    os.mkfifo(bt_ctrl_fifo)

    falso_bt = S / 'falso_bt.py'
    falso_bt.write_text(f"""#!/usr/bin/env python3
import json, math, os, select, socket, struct, sys, threading, time
s = socket.fromfd(3, socket.AF_UNIX, socket.SOCK_SEQPACKET)
pcm = 4
log = open({str(bt_cmds_log)!r}, 'w', buffering=1)
est = dict(listo=True, emparejando=False, restante=0, conectado=True, sonando=True, audible=True, pausa=False, rate=48000,
           dispositivo='Demo Note 13', mac='02:00:00:DD:EE:FF', titulo='Bohemian Rhapsody', artista='Queen', pos=10.0, dur=355.0,
           emparejados=[dict(mac='02:00:00:DD:EE:FF', nombre='Demo Note 13', conectado=True)])
def manda():
    s.send(b'bt_estado ' + json.dumps(est).encode())
manda()
blq48 = b''.join(struct.pack('<hh', int(8000 * math.sin(2 * math.pi * 1000 * i / 48000)), int(4000 * math.sin(2 * math.pi * 1000 * i / 48000))) for i in range(48000))
blq44 = b''.join(struct.pack('<hh', int(8000 * math.sin(2 * math.pi * 1000 * i / 44100)), int(4000 * math.sin(2 * math.pi * 1000 * i / 44100))) for i in range(44100))
play_rate = [48000]
play_on = [False]
def audio():
    while True:
        if not play_on[0]:
            time.sleep(0.02); continue
        sr = play_rate[0]
        blq = blq48 if sr == 48000 else blq44
        off = 0
        while off < len(blq) and play_on[0] and play_rate[0] == sr:
            try:
                w = os.write(pcm, blq[off:off + 4096])
                off += w
            except BlockingIOError:
                time.sleep(0.005)
threading.Thread(target=audio, daemon=True).start()
ctl = os.open({str(bt_ctrl_fifo)!r}, os.O_RDWR | os.O_NONBLOCK)
while True:
    r, _, _ = select.select([s, ctl], [], [], 0.2)
    if s in r:
        d = s.recv(4096)
        if not d: break
        m = d.decode()
        log.write(m + '\\n')
        if m == 'emparejar': est['emparejando'] = True; est['restante'] = 180; manda()
        elif m == 'cerrar_emparejar': est['emparejando'] = False; est['restante'] = 0; manda()
        elif m == 'pause': est['sonando'] = False; est['audible'] = False; est['pausa'] = True; play_on[0] = False; manda()
        elif m == 'play': est['sonando'] = True; est['audible'] = True; est['pausa'] = False; play_on[0] = True; manda()
        elif m == 'desconectar': est['conectado'] = False; est['sonando'] = False; est['audible'] = False; play_on[0] = False; manda()
    if ctl in r:
        for line in os.read(ctl, 4096).decode().splitlines():
            if line == 'start48': play_rate[0] = 48000; est['rate'] = 48000; est['conectado'] = True; est['sonando'] = True; est['audible'] = True; manda(); play_on[0] = True
            elif line == 'start44': play_rate[0] = 44100; est['rate'] = 44100; est['conectado'] = True; est['sonando'] = True; est['audible'] = True; manda(); play_on[0] = True
            elif line == 'stop': play_on[0] = False
""")
    falso_bt.chmod(0o755)

    hw, h2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    log_m = S / 'musica_bt.txt'
    p = subprocess.Popen(
        ['sh', '-c', f'exec "$0" 3<&{h2.fileno()}', exe],
        pass_fds=[h2.fileno()],
        env=dict(
            PATH='/usr/bin:/bin', RORY_CASA=str(casa), MUSICA_API=str(srv.server_port),
            MUSICA_PROGRAMA=str(falso_sp), MUSICA_BT_PROGRAMA=str(falso_bt),
            MUSICA_PRUEBA='1', ASAN_OPTIONS='detect_leaks=0',
        ),
        stderr=open(log_m, 'w'),
    )
    h2.close()
    M = []

    def espera(que, s=8):
        fin = time.time() + s
        while True:
            for k, x in enumerate(M):
                if que(x):
                    return M.pop(k)
            if time.time() > fin or p.poll() is not None:
                ok(False, f'no llegó lo esperado; hay {M[-8:]}; salida {p.poll()}\n{log_m.read_text()[-1000:]}')
            hw.settimeout(0.2)
            try:
                b = hw.recv(8192).decode()
                if b: M.append(b)
            except (TimeoutError, OSError):
                pass

    def pide(**k):
        hw.send(b'musica ' + json.dumps(k).encode())
        return json.loads(espera(lambda m: m.startswith('resultado '), 10)[10:])

    def da_altavoz():
        r, w = os.pipe()
        hw.sendmsg([b'altavoz'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [w]))])
        os.close(w)
        return r

    def mide_1khz(r):
        b = b''
        while len(b) < 48000 * 4:
            b += os.read(r, 65536)
        os.close(r)
        v = array.array('h', b[9600:len(b) // 4 * 4])
        L, R = v[::2], v[1::2]
        cr = sum(1 for a, z in zip(L, L[1:]) if a < 0 <= z) / (len(L) / 48000)
        ok(abs(cr - 1000) < 4, f'1 kHz salió a {cr:.1f} Hz')
        ok(abs(max(L) - 8000) < 250 and abs(max(R) - 4000) < 150, (max(L), max(R)))
        k = 2 * math.pi * 1000 / 48000
        N = 9600
        X = L[:N]
        a = 2 / N * sum(x * math.sin(k * i) for i, x in enumerate(X))
        z = 2 / N * sum(x * math.cos(k * i) for i, x in enumerate(X))
        err = math.sqrt(sum((x - a * math.sin(k * i) - z * math.cos(k * i)) ** 2 for i, x in enumerate(X)) / N)
        snr = 20 * math.log10(math.hypot(a, z) / math.sqrt(2) / max(err, 1e-9))
        ok(snr > 60, f'SNR bajo: {snr:.1f} dB')
        return snr

    ctl_w = os.open(bt_ctrl_fifo, os.O_RDWR)
    try:
        hw.send(b'volumen 100')
        # 1. Recibe bt_estado y publica metadatos AVRCP en Multimedia
        be = espera(lambda m: m.startswith('bt_estado '))
        bj = json.loads(be[10:])
        ok(bj['listo'] and bj['dispositivo'] == 'Demo Note 13', bj)
        me = json.loads(espera(lambda m: '"media"' in m and 'Bohemian' in m))
        ok(me['media']['title'] == 'Bohemian Rhapsody' and me['media']['artist'] == 'Queen' and me['media']['playing'], me)

        # 2. Audio BT a 48 kHz directo (pausa Spotify si estaba sonando)
        sp_estado['sesion'] = True; sp_estado['sonando'] = True
        os.write(ctl_w, b'start48\n')
        espera(lambda m: m == 'altavoz')
        r = da_altavoz()
        snr48 = mide_1khz(r)
        ok('/player/pause' in sp_hits, f'no pausó Spotify al entrar BT: {sp_hits}')

        # 3. Voz interrumpe BT y reanuda al terminar
        t0 = time.time()
        hw.send(b'voz 1')
        espera(lambda m: m == 'altavoz 0', 2)
        ok(time.time() - t0 < 0.4, 'tardó en soltar altavoz')
        time.sleep(0.2)
        ok('pause' in bt_cmds_log.read_text().splitlines(), 'no pausó BT con voz 1')
        hw.send(b'voz 0')
        espera(lambda m: m == 'altavoz', 6)
        ok('play' in bt_cmds_log.read_text().splitlines(), 'no reanudó BT con voz 0')
        r = da_altavoz()
        os.close(r)

        # 4. Audio BT a 44.1 kHz remuestreado
        os.write(ctl_w, b'stop\n')
        hw.send(b'voz 1')
        espera(lambda m: m == 'altavoz 0', 2)
        time.sleep(0.15)
        os.write(ctl_w, b'start44\n')
        espera(lambda m: m.startswith('bt_estado ') and '"rate": 44100' in m or '"rate":44100' in m, 3)
        hw.send(b'voz 0')
        espera(lambda m: m == 'altavoz', 6)
        r = da_altavoz()
        snr44 = mide_1khz(r)
        os.write(ctl_w, b'stop\n')

        # 5. Controles de pantalla y voz (AVRCP + bluetooth_emparejar + bluetooth_estado + bluetooth_desconectar)
        x = pide(n=1, accion='que_suena')
        ok(x['ok'] and 'Bohemian Rhapsody' in x['texto'] and 'Queen' in x['texto'], x)
        hw.send(b'media next')
        hw.send(b'media prev')
        x = pide(n=2, accion='bluetooth_emparejar')
        ok(x['ok'] and 'Rory Echo' in x['texto'], x)
        x = pide(n=3, accion='bluetooth_estado')
        ok(x['ok'] and 'Demo Note 13' in x['texto'], x)
        hw.send(b'bt olvidar 02:00:00:DD:EE:FF')
        hw.send(b'bt olvidar invalida')
        time.sleep(0.3)
        cmds = bt_cmds_log.read_text().splitlines()
        ok('next' in cmds and 'prev' in cmds and 'emparejar' in cmds, cmds)
        ok('olvidar 02:00:00:DD:EE:FF' in cmds and not any('invalida' in c for c in cmds), cmds)

        x = pide(n=4, accion='bluetooth_desconectar')
        ok(x['ok'], x)
        time.sleep(0.2)
        x = pide(n=5, accion='bluetooth_desconectar')
        ok(not x['ok'], x)

        hw.close()
        p.wait(6)
        ok(p.returncode == 0, p.returncode)
        txt = log_m.read_text()
        ok('ERROR' not in txt and 'runtime error' not in txt, txt)
        print(f'p_bt: {n} comprobaciones (48 kHz {snr48:.0f} dB, 44.1 kHz {snr44:.0f} dB)')
    finally:
        os.close(ctl_w)
        if p.poll() is None:
            p.kill()


prueba_btbridge()
prueba_musica_bt()
sys.stdout.flush()
os._exit(0)
