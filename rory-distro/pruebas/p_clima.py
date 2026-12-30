#!/usr/bin/env python3
"""rory-clima nativo con rory-hw de mentira. p_clima.py BINARIO real|certificado|sin_red|corte"""
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
P = Path(__file__).resolve().parents[1]; BIN, CASO = sys.argv[1:3]; CA = P / 'servicios/datos/autoridades.crt'
def lanza(casa, ca=CA, pre=(), **mas):
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); os.dup2(b.fileno(), 3) if b.fileno() != 3 else None
    env = dict(RORY_CASA=casa, CLIMA_CA=str(ca), CLIMA_LUGAR='Hermosillo, Sonora', CLIMA_COORDENADAS='29.09,-110.97', PATH='/usr/bin', ASAN_OPTIONS='detect_leaks=0', **mas); os.set_inheritable(3, True)
    p = subprocess.Popen([*pre, BIN], env=env, pass_fds=[3], stderr=subprocess.PIPE, text=True); b.close(); a.settimeout(45); return p, a
ZONAS = []  # la zona horaria del lugar, que rory-clima avisa a rory-hw
def hasta(a, f):
    while True:
        m = a.recv(6000)
        if m.startswith(b'zona '): ZONAS.append(m[5:].decode()); continue
        w = json.loads(m)['weather']
        if f(w): return w
if __name__ == '__main__':
    fd = os.open('/dev/null', os.O_RDONLY)  # reserva el 3
    casa = tempfile.mkdtemp(); 
    if CASO == 'real':
        p, a = lanza(casa); t = time.time(); w = hasta(a, lambda w: w['ok']); print(f'consulta real en {time.time()-t:.1f} s:', json.dumps(w, ensure_ascii=False)); assert not w['viejo'] and len(w['hours']) == 7 and len(w['days']) == 5
        a.send(json.dumps(dict(op='lugar', n='Guadalajara, Jalisco', lat=20.67, lon=-103.35)).encode()); w = hasta(a, lambda w: w['ok'] and 'Guad' in w['place']); print('otra ciudad:', w['place'], w['temp'], w['desc']); assert ZONAS[0] == 'America/Hermosillo' and ZONAS[-1] == 'America/Mexico_City', ZONAS; a.close(); p.wait(5)
        print(sorted(f'{f.name} {f.stat().st_mode & 0o777:o} {f.stat().st_size}' for f in Path(casa).iterdir())); p, a = lanza(casa, pre=('unshare', '-rn')); w = hasta(a, lambda w: True); print('reabierto sin red, con lo guardado:', w['ok'], w['place'], 'edad', w['edad']); assert w['ok'] and 'Guad' in w['place']; w = hasta(a, lambda w: w['motivo']); print('motivo:', w['motivo'], '| sigue mostrando datos:', w['ok']); a.close(); p.wait(5)
    elif CASO == 'certificado':
        ca = Path(casa) / 'otra.crt'; subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-keyout', '/dev/null', '-out', ca, '-days', '2', '-subj', '/CN=Otra'], check=True, capture_output=True); p, a = lanza(casa, ca); w = hasta(a, lambda w: 'Consultando' not in w['motivo']); print(w); assert 'comprobar' in w['motivo'] and not w['ok']; a.close(); p.wait(5)
    elif CASO == 'sin_red':
        p, a = lanza(casa, pre=('unshare', '-rn')); w = hasta(a, lambda w: 'Consultando' not in w['motivo']); print(w); assert not w['ok'] and 'Sin conexión' in w['motivo']; a.close(); p.wait(5)
    elif CASO == 'corte':  # el enlace Wi-Fi cae y vuelve; una sola consulta real y otra al volver
        en = Path(casa) / 'enlace'; en.write_text('up\n'); p, a = lanza(casa, CLIMA_ENLACE=str(en)); w = hasta(a, lambda w: w['ok']); assert (w['estado'], w['sinred']) == ('actual', False), w; temp = w['temp']
        en.write_text('down\n'); t = time.time(); w = hasta(a, lambda w: w['sinred']); d = time.time() - t; print(f"aviso {d:.1f} s después del corte:", w['estado'], time.strftime('%d/%m %H:%M', time.localtime(w['cuando'])), 'edad', w['edad'], w['motivo']); assert w['ok'] and w['estado'] == 'guardado' and w['temp'] == temp and w['edad'] == 0 and 8 < d < 20
        en.write_text('up\n'); t = time.time(); w = hasta(a, lambda w: w['estado'] == 'actual'); d = time.time() - t; print(f'al día {d:.1f} s después de volver'); assert not w['sinred'] and d < 25
        en.write_text('down\n'); time.sleep(4); en.write_text('up\n'); a.settimeout(14); vistos = []
        try:
            while True: vistos.append(json.loads(a.recv(6000))['weather']['estado'])
        except TimeoutError: pass
        assert set(vistos) <= {'actual'}, vistos; print('una caída de 4 s no cambia nada')
        a.close(); p.wait(5); p, a = lanza(casa, CLIMA_ENLACE=str(en), pre=('unshare', '-rn')); w = hasta(a, lambda w: True); print('recién arrancado, sin confirmar:', w['estado'], '·', w['motivo']); assert w['ok'] and w['estado'] == 'guardado' and not w['sinred']; w = hasta(a, lambda w: w['sinred']); assert w['ok'] and w['estado'] == 'guardado'; a.close(); p.wait(5)
        c = Path(casa) / 'cache.json'; l, r = c.read_text().split('\n', 1); t0, *q = l.split(); c.write_text(' '.join([str(int(t0) - 13 * 3600), *q]) + '\n' + r); p, a = lanza(casa, CLIMA_ENLACE=str(en), pre=('unshare', '-rn')); w = hasta(a, lambda w: w['sinred']); print('con 13 h:', w['estado'], time.strftime('%d/%m %H:%M', time.localtime(w['cuando']))); assert w['estado'] == 'antiguo' and w['ok']; a.close(); p.wait(5)
        [f.unlink() for f in Path(casa).glob('cache.json*')]; en.write_text('down\n'); p, a = lanza(casa, CLIMA_ENLACE=str(en), pre=('unshare', '-rn')); w = hasta(a, lambda w: w['sinred']); print('sin nada guardado:', w['estado']); assert not w['ok'] and w['estado'] == 'nada'; a.close(); p.wait(5)
    reg = p.stderr.read(); print('registro:', reg.split('\n')[:8]); assert 'ilegibles' not in reg and ('certificado' in reg) == (CASO == 'certificado')
