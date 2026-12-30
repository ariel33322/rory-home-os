#!/usr/bin/env python3
"""rory-voz (compilado para la Dell con ASan y UBSan) controla los aparatos: la prueba hace de rory-hw y de Gemini. Sin red ni clave real. p_voz_aparatos.py CARPETA_COMPILADA SALIDA"""
import array, json, os, select, socket, subprocess, sys, tempfile, time
from pathlib import Path
P = Path(__file__).resolve().parents[1]; O, S = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(); S.mkdir(parents=True, exist_ok=True); n = 0
def ok(c, q):
    global n; n += 1
    if not c: sys.exit(f'FALLA: {q}')
B = O / 'src/device/mbedtls/mbedtls-4.1.2'; T = B / 'tf-psa-crypto'
(S / 'c.h').write_text('#define MBEDTLS_CONFIG_FILE "tls_config_cliente.h"\n#define TF_PSA_CRYPTO_CONFIG_FILE "crypto_config_cliente.h"\n#define FIXED_POINT 16\n')
PICO = []
for f in sorted((P / 'voz/local/pico').glob('*.c')): PICO.append(S / f'{f.stem}.o'); subprocess.run(['cc', '-O2', '-w', '-fno-strict-aliasing', '-fwrapv', '-c', f, '-o', PICO[-1]], check=True)
subprocess.run(['cc', '-std=gnu11', '-g', '-O1', '-w', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined', '-include', S / 'c.h', *(f'-I{x}' for x in (P, P / 'origen', P / 'servicios', P / 'servicios/tls', P / 'voz/echo', P / 'voz/local/pico', B / 'include', T / 'include', T / 'drivers/builtin/include', B / 'library', T / 'core', T / 'dispatch', T / 'platform', T / 'utilities', T / 'extras')),
                P / 'voz/echo/rory-voz.c', P / 'voz/echo/local.c', *PICO, P / 'pruebas/voz_falsa/falsos.c', P / 'servicios/comun.c', P / 'origen/engine/json.c', *(P / 'voz/echo/frontend').glob('*.c'), T / 'utilities/base64.c', T / 'utilities/constant_time.c', '-lm', '-o', S / 'rory-voz'], check=True)
A = lambda i, nom, **k: dict(dict(id=f'bf{i:018d}', n=nom, c='Sala', luz=1, on=0, ok=1, b=40, cb=1, cc=1), **k)
def main():
    casa = Path(tempfile.mkdtemp()); (casa / 'voz-clave').write_text('clave-de-mentira-0123456789\n'); (casa / 'modelo').write_text('x')
    hw, h2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); ws, w2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    p = subprocess.Popen(['sh', '-c', f'exec "$0" 3<&{h2.fileno()}', S / 'rory-voz'], pass_fds=[h2.fileno(), w2.fileno()], env=dict(PATH='/usr/bin', RORY_CASA=str(casa), WS_FD=str(w2.fileno()), VOZ_DETECTOR=str(casa / 'modelo'), VOZ_PERSONALIDAD=str(P / 'voz/personalidad-rory-armidel.txt'), VOZ_FRASES=str(casa / 'sin_frases'), ASAN_OPTIONS='detect_leaks=0'), stderr=open(S / 'voz.txt', 'w')); h2.close(); w2.close()
    pend = []
    def espera(que, s=12):
        """El siguiente mensaje que cumpla: ('hw', texto) o ('ws', json)."""
        fin = time.time() + s
        while True:
            for k, x in enumerate(pend):
                if que(*x): return pend.pop(k)[1]
            if time.time() > fin or p.poll() is not None: sys.exit(f'FALLA: no llegó lo esperado; salida {p.poll()}\n' + (S / 'voz.txt').read_text()[-1500:])
            for f in select.select([hw, ws], [], [], .2)[0]:
                b = f.recv(1 << 17)
                if f is hw: pend.append(('hw', b.decode()))
                elif b'realtimeInput"' not in b[:20]: pend.append(('ws', json.loads(b)))
    orden = lambda i='x': json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
    res = lambda: espera(lambda q, m: q == 'ws' and 'toolResponse' in m)['toolResponse']['functionResponses'][0]
    llama = lambda i, nom, **a: ws.send(json.dumps(dict(toolCall=dict(functionCalls=[dict(id=i, name=nom, args=a)]))).encode())
    lista = [A(1, 'Foco "uno"\\'), A(2, 'Refrigerador', luz=0, on=1, cb=0, cc=0), A(3, 'Tira', ok=0), A(4, 'Ventilador', luz=0, on=1, cc=0, b=67, v=2, vs=3), A(5, 'Foco Ventilador', cb=0, cc=0)]
    hw.send(b'{"weather":{"ok":true,"temp":27.5,"desc":"Soleado","hi":30,"lo":19,"humidity":40,"wind":12}}')
    hw.send(b'aparatos ' + json.dumps(dict(a=lista)).encode()); espera(lambda q, m: m == 'clave 1'); hw.send(b'ajustes {"umbral":86,"espera":8,"oido":10,"eco":-60,"p":[95,90,10,65,75,70,30,80,85,85]}'); hw.send(b'ajustes {mal'); hw.send(b'silencio 0'); espera(lambda q, m: m == 'micro')
    z = os.open('/dev/zero', os.O_RDONLY); hw.sendmsg([b'micro'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [z]))]); os.close(z)
    s = espera(lambda q, m: q == 'ws' and 'setup' in m)['setup']; t = s['systemInstruction']['parts'][0]['text']; f = {x['name']: x for x in s['tools'][0]['functionDeclarations']}
    ok({'recordar', 'ajustar_echo', 'poner_alarma', 'poner_temporizador', 'iniciar_charla', 'consultar_clima', 'controlar_musica', 'terminar_conversacion', 'controlar_aparato', 'ver_aparatos'} == set(f), list(f)); ok('- a1: Foco "uno"\\ (Sala), luz, apagado; admite brillo y color' in t and '- a2: Refrigerador (Sala), enchufe o aparato, encendido\n' in t and '- a3: Tira (Sala), luz, no responde' in t, t[-600:]); ok('bf0000' not in t, 'los identificadores no salen de casa'); ok('- a4: Ventilador (Sala), ventilador, encendido en velocidad 2; admite velocidad de 1 (baja) a 3 (alta)\n' in t and '- a5: Foco Ventilador (Sala), luz, apagado\n' in t, t[-600:])
    ok('- humor: 10 (80)\n' in t and '- curiosidad: 90 (90)\n' in t, 'personalidad del panel')
    ws.send(b'{"setupComplete":{}}')
    llama('tiempo', 'consultar_clima')
    ok('27.5 °C, Soleado' in res()['response']['resultado'], 'clima de pantalla')
    llama('c1', 'controlar_aparato', aparato='a1', encender=True, brillo=30, color='#FF0000'); o = orden(); ok(o == dict(n=1, id=lista[0]['id'], on=True, bri=30, color='#FF0000'), o); time.sleep(.5); ok(not select.select([ws], [], [], 0)[0] or all('toolResponse' not in m for q, m in pend if q == 'ws'), 'contestó antes de saber el resultado')
    hw.send(b'resultado {"n":1,"ok":true,"texto":"hecho"}'); r = res(); ok((r['id'], r['name'], r['response']) == ('c1', 'controlar_aparato', dict(resultado='hecho')), r)
    llama('v1', 'controlar_aparato', aparato='a4', velocidad=3); o = orden(); ok(o == dict(n=2, id=lista[3]['id'], vel=3), o); hw.send(b'resultado {"n":2,"ok":true}'); ok(res()['response']['resultado'] == 'hecho', 'velocidad')
    llama('m1', 'controlar_musica', accion='poner', tipo='artista', busca='Café "Tacvba"'); o = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('musica {'))[7:]); ok((o['accion'], o['tipo'], o['busca']) == ('poner', 'artista', 'Café "Tacvba"'), o); hw.send(json.dumps(dict(n=o['n'], ok=False, texto='sin cuenta')).join(['resultado ', '']).encode()); r = res(); ok(r['id'] == 'm1' and r['response']['resultado'] == 'sin cuenta', r)
    llama('m2', 'controlar_musica', accion='poner'); ok('falta' in res()['response']['resultado'], 'poner sin nombre')
    for nombre, args, cola in [('poner_alarma', dict(hora=6, minuto=30), 'a 6 30'), ('poner_temporizador', dict(segundos=300), 't 300 0')]:
        llama(nombre, nombre, **args)
        m = espera(lambda q, m: q == 'hw' and m.startswith('programar '))
        ok(m.endswith(' ' + cola), m)
        hw.send(('resultado ' + json.dumps(dict(n=int(m.split()[1]), ok=True))).encode())
        ok(res()['response']['resultado'] == 'hecho', nombre)
    for nombre, args in [('poner_alarma', dict(hora=24, minuto=0)), ('poner_alarma', dict(hora=7)), ('poner_temporizador', dict(segundos=0)), ('poner_temporizador', dict(segundos=1.5))]:
        llama(nombre, nombre, **args)
        ok('no válida' in res()['response']['resultado'], args)
    llama('c2', 'controlar_aparato', aparato='luces', encender=False); llama('c3', 'controlar_aparato', aparato='a2', encender=False); a, b = orden(), orden(); ok((a['id'], a['on'], b['id']) == ('luces', False, lista[1]['id']), (a, b))
    hw.send(f'resultado {{"n":{b["n"]},"ok":false,"texto":"Refrigerador: no responde"}}'.encode()); r = res(); ok(r['id'] == 'c3' and 'no responde' in r['response']['resultado'], r)      # cada respuesta, a su pregunta
    r = res(); ok(r['id'] == 'c2' and 'no se sabe' in r['response']['resultado'], r)                                                                          # la laptop no contestó en 8 s
    hw.send(b'resultado {"n":2,"ok":true,"texto":"hecho"}'); hw.send(b'resultado {"n":0,"ok":true}'); hw.send(b'resultado {mal'); hw.send(b'aparatos {mal')      # tarde o rotos: no pasa nada
    for k, a in enumerate((dict(aparato='a9', encender=True), dict(aparato='a0', encender=True), dict(aparato='a1x', encender=True), dict(aparato=lista[0]['id'], encender=True), dict(aparato='a1'), dict(aparato='a1', brillo=900), dict(aparato='a4', velocidad=9), dict(encender=True), dict(aparato='a1', color='x' * 5000))):
        llama(f'm{k}', 'controlar_aparato', **a); r = res(); ok(r['id'] == f'm{k}' and r['response']['resultado'] != 'hecho', (a, r)); ok(not any(q == 'hw' and m.startswith('aparato ') for q, m in pend), a)
    hw.send(b'aparatos ' + json.dumps(dict(a=[dict(lista[0], on=1)])).encode()); time.sleep(.3); llama('v', 'ver_aparatos'); r = res(); ok('a1: Foco' in r['response']['resultado'] and 'encendido al 40 %' in r['response']['resultado'] and 'a2' not in r['response']['resultado'], r)
    for k in range(10): llama(f'l{k}', 'controlar_aparato', aparato='a1', encender=True)
    r = [res() for _ in range(2)]; ok(all('demasiadas' in x['response']['resultado'] for x in r), r)
    hw.send(b'calla'); espera(lambda q, m: m == 'callada'); ok(p.poll() is None, 'se cerró'); hw.send(b'aparatos {"a":[' + b','.join(json.dumps(A(i, 'ñ' * 23, c='é' * 15), ensure_ascii=False, separators=(',', ':')).encode() for i in range(32)) + b']}')
    s = espera(lambda q, m: q == 'ws' and 'setup' in m)['setup']; ok('- a32: ' in s['systemInstruction']['parts'][0]['text'], 'la lista más larga')
    hw.send(b'calla'); hw.send(b'aparatos {"a":[]}'); s = espera(lambda q, m: q == 'ws' and 'setup' in m)['setup']; ok([x['name'] for x in s['tools'][0]['functionDeclarations']] == ['recordar', 'ajustar_echo', 'poner_alarma', 'poner_temporizador', 'iniciar_charla', 'consultar_clima', 'controlar_musica', 'terminar_conversacion'], 'sin aparatos no se ofrece la herramienta')
    ws.send(b'{"setupComplete":{}}')
    for a, modo, valor in [('brillo','nivel',45), ('volumen','cambio',-10), ('volumen','nivel',0)]:
        llama(a, 'ajustar_echo', ajuste=a, modo=modo, valor=valor)
        m = espera(lambda q, m: q == 'hw' and m.startswith('ajuste ')).split()
        ok(m[2:] == [a, str(int(modo == 'cambio')), str(valor)], m)
        hw.send(b'resultado ' + json.dumps(dict(n=int(m[1]), ok=True)).encode())
        ok(res()['response']['resultado'] == 'hecho', a)
    for a, valor in [('brillo',4), ('volumen',101), ('volumen',1.5), ('luz',50)]:
        llama(a, 'ajustar_echo', ajuste=a, modo='nivel', valor=valor)
        ok('no válido' in res()['response']['resultado'], a)
    # una sola petición: tras contestar cuelga solo, y solo «Armidel» vuelve a abrir; sin respuesta, también cuelga
    ws.send(b'{"serverContent":{"modelTurn":{"parts":[{"text":"x"}]}}}'); time.sleep(1); pend[:] = [x for x in pend if x[1] != 'voz 0']; ws.send(b'{"serverContent":{"turnComplete":true}}'); t0 = time.time(); espera(lambda q, m: m == 'voz 0'); ok(time.time() - t0 < 1, 'tardó en colgar')
    espera(lambda q, m: q == 'ws' and 'setup' in m); ws.send(b'{"setupComplete":{}}')
    llama('charla', 'iniciar_charla'); res()
    ws.send(b'{"serverContent":{"turnComplete":true}}')
    time.sleep(1)
    ws.send(b'{"serverContent":{"inputTranscription":{"text":"hola"}}}')
    t0 = time.monotonic(); espera(lambda q, m: m == 'voz 0')
    ok(4.9 < time.monotonic() - t0 < 6, 'charla: silencio desde la última voz')
    espera(lambda q, m: q == 'ws' and 'setup' in m); ws.send(b'{"setupComplete":{}}'); llama('fin', 'terminar_conversacion'); t0 = time.time(); espera(lambda q, m: m == 'voz 0'); ok(time.time() - t0 < 1, 'la despedida no colgó')
    espera(lambda q, m: q == 'ws' and 'setup' in m); ws.send(b'{"setupComplete":{}}'); t0 = time.time(); espera(lambda q, m: m == 'voz 0', 25); ok(15 < time.time() - t0 < 20, f'silencio: {time.time() - t0:.1f} s')
    p.terminate(); ok(p.wait(5) == 0, p.returncode); e = (S / 'voz.txt').read_text(); ok('ERROR' not in e and 'runtime error' not in e, e[-1500:])
    prueba_frases(casa, lista)
    prueba_tactil(casa, lista)
    prueba_ia(casa, lista)
    print(f'{n} comprobaciones, 0 fallos')


def prueba_tactil(casa, lista):
    """Activación táctil («activar»), fases (0/1/2/3) y señal «micro listo»."""
    hw, h2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); ws, w2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    log = S / 'voz-tactil.txt'
    p = subprocess.Popen(['sh', '-c', f'exec "$0" 3<&{h2.fileno()}', S / 'rory-voz'], pass_fds=[h2.fileno(), w2.fileno()],
                         env=dict(PATH='/usr/bin', RORY_CASA=str(casa), WS_FD=str(w2.fileno()), VOZ_DETECTOR=str(casa / 'modelo'),
                                  VOZ_PERSONALIDAD=str(P / 'voz/personalidad-rory-armidel.txt'), VOZ_FRASES=str(casa / 'sin_frases'), ASAN_OPTIONS='detect_leaks=0'),
                         stderr=open(log, 'w')); h2.close(); w2.close()
    pend = []
    def espera(que, s=12):
        fin = time.time() + s
        while True:
            for k, x in enumerate(pend):
                if que(*x): return pend.pop(k)[1]
            if time.time() > fin or p.poll() is not None: sys.exit(f'FALLA (táctil): no llegó lo esperado; salida {p.poll()}\n' + log.read_text()[-1500:])
            for f in select.select([hw, ws], [], [], .2)[0]:
                b = f.recv(1 << 17)
                if f is hw: pend.append(('hw', b.decode()))
                elif b'realtimeInput"' not in b[:20]: pend.append(('ws', json.loads(b)))
    hw.send(b'silencio 0'); espera(lambda q, m: q == 'hw' and m == 'micro')
    z = os.open('/dev/zero', os.O_RDONLY); hw.sendmsg([b'micro'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [z]))]); os.close(z)
    espera(lambda q, m: q == 'hw' and m == 'micro listo')
    # colgar la primera activación por detector y activar por toque durante el refractario (1,5 s)
    espera(lambda q, m: q == 'ws' and 'setup' in m)
    hw.send(b'calla'); espera(lambda q, m: q == 'hw' and m == 'callada')
    espera(lambda q, m: q == 'hw' and m == 'fase 1')
    pend.clear()
    hw.send(b'activar')
    espera(lambda q, m: q == 'hw' and m == 'voz 1')
    espera(lambda q, m: q == 'hw' and m == 'fase 2')
    espera(lambda q, m: q == 'ws' and 'setup' in m)
    ws.send(b'{"setupComplete":{}}')
    ws.send(b'{"serverContent":{"modelTurn":{"parts":[{"text":"x"}]}}}')
    espera(lambda q, m: q == 'hw' and m == 'fase 3')
    ws.send(b'{"serverContent":{"turnComplete":true}}')
    espera(lambda q, m: q == 'hw' and m == 'voz 0')
    espera(lambda q, m: q == 'hw' and m == 'fase 1')
    hw.send(b'silencio 1')
    espera(lambda q, m: q == 'hw' and m == 'fase 0')
    pend.clear()
    hw.send(b'activar'); time.sleep(0.3)
    ok(not any(q == 'hw' and m == 'voz 1' for q, m in pend), 'activó en silencio')
    p.terminate(); ok(p.wait(5) == 0, p.returncode)
    e = log.read_text(); ok('activación táctil' in e and 'ERROR' not in e and 'runtime error' not in e, e[-1500:])


def prueba_frases(casa, lista):
    """Respuestas pregrabadas locales: 5 por acción, sin repetir la anterior, sin pedir voz a Gemini y esperando todas las órdenes."""
    fdir = P / 'voz/echo/frases'
    cats = ('encender', 'apagar', 'velocidad', 'alarma', 'temporizador', 'fallo')
    for c in cats:
        for k in range(1, 6):
            f = fdir / f'{c}-{k}.pcm'
            ok(f.is_file() and f.stat().st_size >= 16000 and f.stat().st_size % 2 == 0, f'falta o tamaño raro: {f.name}')
    hw, h2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); ws, w2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    log = S / 'voz-frases.txt'
    p = subprocess.Popen(['sh', '-c', f'exec "$0" 3<&{h2.fileno()}', S / 'rory-voz'], pass_fds=[h2.fileno(), w2.fileno()],
                         env=dict(PATH='/usr/bin', RORY_CASA=str(casa), WS_FD=str(w2.fileno()), VOZ_DETECTOR=str(casa / 'modelo'),
                                  VOZ_PERSONALIDAD=str(P / 'voz/personalidad-rory-armidel.txt'), VOZ_FRASES=str(fdir), ASAN_OPTIONS='detect_leaks=0'),
                         stderr=open(log, 'w')); h2.close(); w2.close()
    pend = []
    def espera(que, s=12):
        fin = time.time() + s
        while True:
            for k, x in enumerate(pend):
                if que(*x): return pend.pop(k)[1]
            if time.time() > fin or p.poll() is not None: sys.exit(f'FALLA (frases): no llegó lo esperado; salida {p.poll()}\n' + log.read_text()[-1500:])
            for f in select.select([hw, ws], [], [], .2)[0]:
                b = f.recv(1 << 17)
                if f is hw: pend.append(('hw', b.decode()))
                elif b'realtimeInput"' not in b[:20]: pend.append(('ws', json.loads(b)))
    def abre():
        espera(lambda q, m: q == 'ws' and 'setup' in m); ws.send(b'{"setupComplete":{}}')
    def llama_varias(calls):
        ws.send(json.dumps(dict(toolCall=dict(functionCalls=calls))).encode())
    def recibe_local(cat_esp, idx_audio):
        espera(lambda q, m: q == 'hw' and m == 'altavoz')
        out = S / f'alt-{idx_audio}.pcm'; fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        hw.sendmsg([b'altavoz'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [fd]))]); os.close(fd)
        espera(lambda q, m: q == 'hw' and m == 'voz 0')
        ok(not any(q == 'ws' and 'toolResponse' in m for q, m in pend), f'envió toolResponse en {cat_esp}')
        pcm = out.read_bytes(); ok(len(pcm) >= 32000 and any(pcm), f'sin audio reproducido en {cat_esp}: {len(pcm)} B')
        lineas = [x for x in log.read_text().splitlines() if 'respuesta local: ' in x]
        ok(bool(lineas), 'sin registro de respuesta local')
        etiqueta = lineas[-1].split('respuesta local: ', 1)[1].split()[0]
        cat_real, num = etiqueta.rsplit('-', 1)
        ok(cat_real == cat_esp and 1 <= int(num) <= 5, f'esperaba {cat_esp}, salió {etiqueta}')
        return int(num)

    hw.send(b'{"weather":{"ok":true,"temp":27.5,"desc":"Soleado","hi":30,"lo":19,"humidity":40,"wind":12}}')
    hw.send(b'aparatos ' + json.dumps(dict(a=lista)).encode()); hw.send(b'silencio 0'); espera(lambda q, m: m == 'micro')
    z = os.open('/dev/zero', os.O_RDONLY); hw.sendmsg([b'micro'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [z]))]); os.close(z)
    # 1. Las 6 categorías: cada una reproduce audio local y cuelga sin responder a Gemini
    casos = [
        ('encender', 'controlar_aparato', dict(aparato='a1', encender=True), True),
        ('apagar', 'controlar_aparato', dict(aparato='a1', encender=False), True),
        ('velocidad', 'controlar_aparato', dict(aparato='a4', velocidad=3), True),
        ('alarma', 'poner_alarma', dict(hora=6, minuto=30), True),
        ('temporizador', 'poner_temporizador', dict(segundos=120), True),
        ('fallo', 'controlar_aparato', dict(aparato='a1', encender=True), False),
    ]
    aidx = 0
    for cat, nom, args, res_ok in casos:
        abre(); llama_varias([dict(id=f'f-{cat}', name=nom, args=args)])
        if nom == 'controlar_aparato':
            o = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:]); num = o['n']
        else:
            m = espera(lambda q, m: q == 'hw' and m.startswith('programar ')); num = int(m.split()[1])
        hw.send(('resultado ' + json.dumps(dict(n=num, ok=res_ok, texto='hecho' if res_ok else 'no responde'))).encode())
        recibe_local(cat, aidx); aidx += 1

    # 2. Varias órdenes en una petición: espera a todas antes de hablar y colgar
    abre()
    llama_varias([dict(id='m1', name='controlar_aparato', args=dict(aparato='a1', encender=True)),
                  dict(id='m2', name='controlar_aparato', args=dict(aparato='a4', velocidad=2))])
    o1 = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
    o2 = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
    hw.send(('resultado ' + json.dumps(dict(n=o1['n'], ok=True))).encode())
    time.sleep(0.5)
    while select.select([hw, ws], [], [], 0)[0]:
        for f in select.select([hw, ws], [], [], 0)[0]:
            b = f.recv(1 << 17)
            if f is hw: pend.append(('hw', b.decode()))
            elif b'realtimeInput"' not in b[:20]: pend.append(('ws', json.loads(b)))
    ok(not any(q == 'hw' and m in ('altavoz', 'voz 0') for q, m in pend), 'habló o colgó antes de terminar la segunda orden')
    ok(not any(q == 'ws' and 'toolResponse' in m for q, m in pend), 'mandó toolResponse al esperar segunda orden')
    hw.send(('resultado ' + json.dumps(dict(n=o2['n'], ok=True))).encode())
    recibe_local('velocidad', aidx); aidx += 1

    # 3. Varias órdenes y una falla: espera a todas y reproduce fallo
    abre()
    llama_varias([dict(id='mf1', name='controlar_aparato', args=dict(aparato='a1', encender=True)),
                  dict(id='mf2', name='controlar_aparato', args=dict(aparato='a2', encender=True))])
    o1 = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
    o2 = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
    hw.send(('resultado ' + json.dumps(dict(n=o1['n'], ok=True))).encode())
    time.sleep(0.4)
    ok(not any(q == 'hw' and m in ('altavoz', 'voz 0') for q, m in pend), 'no esperó a la segunda orden')
    hw.send(('resultado ' + json.dumps(dict(n=o2['n'], ok=False, texto='sin respuesta'))).encode())
    recibe_local('fallo', aidx); aidx += 1

    # 4. Orden local mezclada con ver_aparatos: sí responde a Gemini para que conteste todo
    abre()
    llama_varias([dict(id='mx1', name='controlar_aparato', args=dict(aparato='a1', encender=True)),
                  dict(id='mx2', name='ver_aparatos', args={})])
    o1 = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
    r2 = espera(lambda q, m: q == 'ws' and 'toolResponse' in m)['toolResponse']['functionResponses'][0]
    ok(r2['id'] == 'mx2', r2)
    hw.send(('resultado ' + json.dumps(dict(n=o1['n'], ok=True))).encode())
    r1 = espera(lambda q, m: q == 'ws' and 'toolResponse' in m)['toolResponse']['functionResponses'][0]
    ok(r1['id'] == 'mx1' and r1['response']['resultado'] == 'hecho', r1)
    ws.send(b'{"serverContent":{"turnComplete":true}}')
    espera(lambda q, m: q == 'hw' and m == 'voz 0')

    # 5. Sin repetición consecutiva al encender varias veces seguidas
    prev = None; vistos = set()
    for k in range(7):
        abre(); llama_varias([dict(id=f'rep{k}', name='controlar_aparato', args=dict(aparato='a1', encender=True))])
        o = json.loads(espera(lambda q, m: q == 'hw' and m.startswith('aparato '))[8:])
        hw.send(('resultado ' + json.dumps(dict(n=o['n'], ok=True))).encode())
        num = recibe_local('encender', aidx); aidx += 1
        ok(num != prev, f'repitió frase consecutiva: {num}')
        prev = num; vistos.add(num)
    ok(len(vistos) >= 2, f'poca variedad: {vistos}')

    p.terminate(); ok(p.wait(5) == 0, p.returncode)
    e = log.read_text(); ok('ERROR' not in e and 'runtime error' not in e, e[-1500:])

def prueba_ia(casa, lista):
    """IA y voz elegidas en el panel: Gemini u OpenAI, voz en línea o del Echo; y una orden que se confirma después de acabar el turno."""
    hw, h2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); ws, w2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); log = S / 'voz-ia.txt'
    p = subprocess.Popen(['sh', '-c', f'exec "$0" 3<&{h2.fileno()}', S / 'rory-voz'], pass_fds=[h2.fileno(), w2.fileno()], stderr=open(log, 'w'),
                         env=dict(PATH='/usr/bin', RORY_CASA=str(casa), WS_FD=str(w2.fileno()), VOZ_DETECTOR=str(casa / 'modelo'), VOZ_PERSONALIDAD=str(P / 'voz/personalidad-rory-armidel.txt'),
                                  VOZ_FRASES=str(P / 'voz/echo/frases'), VOZ_LOCAL=str(P / 'voz/local'), ASAN_OPTIONS='detect_leaks=0')); h2.close(); w2.close()
    pend, audio = [], []
    def espera(que, s=12, quien=None):
        fin = time.time() + s
        while True:
            for k, x in enumerate(pend):
                if (not quien or x[0] == quien) and que(x[1]): return pend.pop(k)[1]
            if time.time() > fin or p.poll() is not None: sys.exit(f'FALLA (IA): no llegó lo esperado; salida {p.poll()}\n' + log.read_text()[-2500:] + str(pend)[-1500:])
            for f in select.select([hw, ws], [], [], .2)[0]:
                b = f.recv(1 << 17)
                if f is hw: pend.append(('hw', b.decode()))
                else:
                    m = json.loads(b); (audio if 'realtimeInput' in m and 'audio' in m['realtimeInput'] or m.get('type') == 'input_audio_buffer.append' else pend).append(m if m.get('type') == 'input_audio_buffer.append' or 'realtimeInput' in m and 'audio' in m['realtimeInput'] else ('ws', m))
    def di(**m): ws.send(json.dumps(m).encode())
    def ajusta(**k): hw.send(b'ajustes ' + json.dumps(dict(dict(umbral=86, espera=8, oido=10, eco=-60, p=[95, 90, 80, 65, 75, 70, 30, 80, 85, 85], ia=0, tts=0, vel=100, tono=100, m=['', ''], v=['Kore', 'marin']), **k)).encode())
    def aparato(si=True): o = json.loads(espera(lambda m: m.startswith('aparato '), quien='hw')[8:]); return lambda: hw.send(json.dumps(dict(n=o['n'], ok=si)).join(['resultado ', '']).encode())
    def suena():
        espera(lambda m: m == 'altavoz', quien='hw'); pend[:] = [x for x in pend if x[1] != 'voz 0']; f = S / 'ia.pcm'; fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600); hw.sendmsg([b'altavoz'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [fd]))]); os.close(fd)
        espera(lambda m: m == 'voz 0', 20, 'hw'); a = array.array('h', f.read_bytes()); return len(a) / 96000, max(map(abs, a), default=0)
    encender = lambda i='e': dict(id=i, name='controlar_aparato', args=dict(aparato='a1', encender=True))
    setup = lambda: espera(lambda m: 'setup' in m, quien='ws')['setup']
    hw.send(b'aparatos ' + json.dumps(dict(a=lista)).encode()); ajusta(); hw.send(b'silencio 0'); espera(lambda m: m == 'micro', quien='hw')
    z = os.open('/dev/zero', os.O_RDONLY); hw.sendmsg([b'micro'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [z]))]); os.close(z)
    # 1. Gemini avisa que acabó su turno antes de que el aparato conteste: la grabación tiene que sonar igual
    s = setup(); ok('outputAudioTranscription' not in s and s['generationConfig']['speechConfig']['voiceConfig']['prebuiltVoiceConfig']['voiceName'] == 'Kore', s.keys()); di(setupComplete={}); di(toolCall=dict(functionCalls=[encender()])); r = aparato(); di(serverContent=dict(turnComplete=True)); time.sleep(.6); r(); d, a = suena(); ok(d > .5 and a > 500, ('grabación tras el fin de turno', d, a))
    # 2. Otra voz de Gemini y otro modelo: las grabaciones son de Kore, así que contesta la IA
    setup(); ajusta(m=['gemini-x-live', ''], v=['Puck', 'marin']); s = setup(); ok(s['model'] == 'models/gemini-x-live' and s['generationConfig']['speechConfig']['voiceConfig']['prebuiltVoiceConfig']['voiceName'] == 'Puck', s['generationConfig'])
    di(setupComplete={}); di(toolCall=dict(functionCalls=[encender('p1')])); r = aparato(); di(serverContent=dict(turnComplete=True)); time.sleep(.3); r(); ok(espera(lambda m: 'toolResponse' in m, quien='ws')['toolResponse']['functionResponses'][0]['id'] == 'p1', 'con Puck contesta la IA'); pend.clear(); time.sleep(.5)
    di(serverContent=dict(modelTurn=dict(parts=[dict(inlineData=dict(data='AAEC' * 8000))]))); di(serverContent=dict(turnComplete=True)); d, a = suena(); ok(d > .3, 'colgó antes de que la IA contestara')
    setup(); di(setupComplete={})
    di(toolCall=dict(functionCalls=[dict(id='meteo', name='consultar_clima', args={})]))
    espera(lambda m: 'toolResponse' in m, quien='ws')
    di(serverContent=dict(turnComplete=True)); time.sleep(.4)
    di(serverContent=dict(modelTurn=dict(parts=[dict(inlineData=dict(data='AAEC' * 8000))])))
    di(serverContent=dict(turnComplete=True)); d, a = suena()
    ok(d > .3, 'colgó antes del audio del clima')
    # 3. Voz del Echo con Gemini: se tira su audio y se lee su texto
    setup(); ajusta(tts=1); s = setup(); ok(s.get('outputAudioTranscription') == {}, 'falta pedir el texto'); di(setupComplete={})
    for x in ('Hola, son las ', 'tres de la tarde. Hace', ' calor'): di(serverContent=dict(modelTurn=dict(parts=[dict(inlineData=dict(data='/38A' * 100))]), outputTranscription=dict(text=x)))
    di(serverContent=dict(turnComplete=True)); d, a = suena(); ok(1.5 < d < 8 and a > 500, ('voz del Echo', d, a))
    setup(); di(setupComplete={}); di(toolCall=dict(functionCalls=[encender()])); aparato()(); d, a = suena(); ok(d > .4 and a > 300 and '(voz del Echo)' in log.read_text(), ('respuesta corta con la voz del Echo', d, a))
    # 4. OpenAI: clave propia, formato propio
    setup(); K = 'sk-proj-' + 'k' * 156; hw.send(b'clave-openai ' + K.encode()); espera(lambda m: m == 'clave 3', quien='hw'); ok((casa / 'voz-clave-openai').read_text() == K and (casa / 'voz-clave').exists(), 'clave de OpenAI'); setup(); ajusta(ia=1)
    ses = lambda: espera(lambda m: m.get('type') == 'session.update', quien='ws')['session']
    s = ses(); h = {x['name']: x for x in s['tools']}; ok(s['type'] == 'realtime' and s['output_modalities'] == ['audio'] and s['audio']['output']['voice'] == 'marin' and 'a1: Foco' in s['instructions'], s); ok(all(x['type'] == 'function' for x in s['tools']) and h['controlar_aparato']['parameters']['properties']['encender']['type'] == 'boolean' and h['poner_alarma']['parameters']['type'] == 'object' and 'Echo' in h['ajustar_echo']['description'], h)
    e = log.read_text(); ok('abre api.openai.com/v1/realtime?model=gpt-realtime (Authorization: B' in e and K not in e, e[-600:])
    audio.clear(); pend.clear(); di(type='session.updated'); time.sleep(.6); di(type='input_audio_buffer.speech_started'); di(type='input_audio_buffer.committed'); espera(lambda m: m == 'fase 3', quien='hw'); ok(audio and all(len(x['audio']) == 6400 for x in audio), ('audio a 24 kHz', [len(x.get('audio', '')) for x in audio][:4]))
    f = lambda i, nom, **a: dict(type='function_call', call_id=i, name=nom, arguments=json.dumps(a))
    di(type='response.done', response=dict(status='completed', output=[f('o1', 'consultar_clima'), f('o2', 'controlar_aparato', aparato='a1', encender=True)])); r = aparato(); time.sleep(.3); r()
    ids = [espera(lambda m: m.get('type') == 'conversation.item.create', quien='ws')['item']['call_id'] for _ in range(2)]; espera(lambda m: m.get('type') == 'response.create', quien='ws'); time.sleep(.3); ok(ids == ['o1', 'o2'] and not any(q == 'ws' and m.get('type') == 'response.create' for q, m in pend), (ids, pend))
    di(type='response.output_audio.delta', delta='AAEC' * 8000); di(type='response.done', response=dict(status='completed', output=[dict(type='message')])); d, a = suena(); ok(d > .3, d)
    ses(); di(type='session.updated'); di(type='response.done', response=dict(status='failed', status_details=dict(error=dict(message='Sin "saldo"\n en la cuenta')))); espera(lambda m: m == 'problema Sin  saldo   en la cuenta', quien='hw')
    ses(); di(type='error', error=dict(message='ñ' * 200)); m = espera(lambda m: m.startswith('problema ñ'), quien='hw'); ok(len(m.encode()) < 140, m)
    # 5. OpenAI con la voz del Echo: solo texto. En la charla, hablar más de 5 s sin transcripción no cuelga; callar 5 s, sí
    ses(); ajusta(ia=1, tts=1, m=['', 'gpt-x']); s = ses(); ok(s['output_modalities'] == ['text'] and 'output' not in s['audio'] and 'model=gpt-x ' in log.read_text(), s['audio']); di(type='session.updated')
    di(type='response.done', response=dict(status='completed', output=[f('c', 'iniciar_charla')])); espera(lambda m: m.get('type') == 'response.create', quien='ws'); di(type='response.output_text.delta', delta='Claro, platiquemos.'); pend.clear(); di(type='response.done', response=dict(status='completed', output=[]))
    espera(lambda m: m == 'altavoz', quien='hw'); fd = os.open('/dev/null', os.O_WRONLY); hw.sendmsg([b'altavoz'], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [fd]))]); os.close(fd); espera(lambda m: m == 'fase 2', quien='hw'); di(type='input_audio_buffer.speech_started'); pend.clear(); time.sleep(6.5); espera(lambda m: m == 'fase 2', quien='hw'); ok(('hw', 'voz 0') not in pend, 'cortó a quien hablaba'); di(type='input_audio_buffer.speech_stopped'); t0 = time.time(); espera(lambda m: m == 'voz 0', quien='hw'); ok(4.5 < time.time() - t0 < 6, time.time() - t0)
    p.terminate(); ok(p.wait(5) == 0, p.returncode); e = log.read_text(); ok('ERROR' not in e and 'runtime error' not in e, e[-1500:])
main()
