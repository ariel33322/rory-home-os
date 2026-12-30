"""Prototipo aislado del protocolo de voz Echo <-> Dell (fase 3, paso 4). Solo la Dell, sin red (unshare -rn, solo loopback), asistente simulado.
Echo (servidor TLS, como hoy los avisos: la Dell inicia la conexión) y Dell (cliente). TLS 1.3 mutuo con certificados fijados; ninguna clave de IA
viaja ni existe en el lado del Echo. Uso: python3 -I prototipo.py CERTS [kws CORPUS]"""
import asyncio, json, os, ssl, struct, sys, time
from collections import deque

TRAMA = 320                      # 10 ms a 16 kHz, 16 bits mono
PREVIO_MS = 2000                 # búfer en RAM antes de la activación; nunca sale del Echo sin activación
MAX_ORDEN_MS = 8000              # tope de grabación tras la activación
SILENCIO_FIN_MS = 800            # fin de la orden por silencio
PAUSA_TRAS_ACTIVACION_MS = 2000  # no se puede reactivar justo después
T_CONFIRMA, T_RESPUESTA, T_HABLA = 3.0, 20.0, 60.0   # límites de tiempo en la Dell, en segundos
MAX_MENSAJE = 64 * 1024          # mensajes de control; el audio va en tramas de tamaño fijo
ASIS = ('rory', 'gpt', 'claude', 'gemini')

def paquete(tipo, cuerpo=b''):   # 1 byte de tipo, 4 de longitud: J = JSON de control, A = audio
    return tipo + struct.pack('>I', len(cuerpo)) + cuerpo
async def lee(r):
    cab = await r.readexactly(5); t, n = cab[:1], struct.unpack('>I', cab[1:])[0]
    if t not in (b'J', b'A') or n > MAX_MENSAJE or (t == b'A' and n % 2): raise ValueError(f'mensaje no válido: {t!r} {n}')
    c = await r.readexactly(n); return t, (json.loads(c) if t == b'J' else c)

# ------------------------------------------------------------------ ECHO ------------------------------------------------------------------
class Echo:
    """Lo que haría `rory-oido` en el Echo: micrófono solo con el botón abierto, búfer previo en RAM, detector local, y nada enviado sin activación."""
    def __init__(s, detector, privacidad, abrir_micro):
        s.detector, s.privacidad, s.abrir_micro = detector, privacidad, abrir_micro
        s.estado = 'inactivo'; s.estados = []; s.enviado = 0; s.aperturas = 0; s.dell = None; s.sesion = 0; s.bloqueo = 0; s.cancelar = False; s.respuestas = []
        s.espera = T_CONFIRMA + T_RESPUESTA + 5; s.vigia = None   # el Echo no se fía de que la Dell conteste: vigilante propio
    def pon(s, e, **k):
        s.estado = e; s.estados.append((round(time.monotonic(), 2), e, k))   # aquí rory-shell dibujaría el indicador
    async def atiende(s, r, w):        # la Dell se conecta y se queda conectada
        s.dell = (r, w); s.pon('inactivo', dell=True)
        try:
            while True:
                t, m = await lee(r)
                if t == b'J':
                    if m.get('sesion') != s.sesion: continue                      # restos de una sesión anterior
                    if m.get('t') == 'estado': s.pon(m['e'], asistente=m.get('a'))
                    elif m.get('t') == 'texto': s.respuestas.append(m['x'])
                    elif m.get('t') == 'fin': s.vigia and s.vigia.cancel(); s.pon('inactivo', motivo=m.get('motivo'))
        except (asyncio.IncompleteReadError, ConnectionError, ValueError, ssl.SSLError) as e:
            s.pon('inactivo', dell=False, error=type(e).__name__)
        finally:
            s.dell = None; w.close()
    async def escucha(s, fuente, ritmo=0.0):
        """fuente: iterador de tramas (en el Echo, el PCM del micrófono). Con el botón de silencio puesto no se abre ni se lee nada."""
        previo = deque(maxlen=PREVIO_MS // 10); abierta = None
        for trama in fuente:
            if s.privacidad():
                if abierta: abierta = None; previo.clear(); s.pon('silenciado')     # se cierra el micrófono y se tira el búfer
                await asyncio.sleep(ritmo); continue
            if abierta is None: abierta = s.abrir_micro(); s.aperturas += 1
            previo.append(trama); a = s.detector(trama) if time.monotonic() >= s.bloqueo else None
            if a in ASIS: await s.activa(a, previo, fuente, ritmo); previo.clear(); s.bloqueo = time.monotonic() + PAUSA_TRAS_ACTIVACION_MS / 1000
            await asyncio.sleep(ritmo)
    async def activa(s, a, previo, fuente, ritmo):
        if not s.dell: s.pon('sin_dell', asistente=a); await asyncio.sleep(0); s.pon('inactivo'); return   # el resto de Rory sigue igual
        s.sesion += 1; r, w = s.dell; s.pon('escuchando', asistente=a); s.cancelar = False
        try: await s.envia(a, w, previo, fuente, ritmo)
        except (ConnectionError, ssl.SSLError, RuntimeError) as e: s.pon('inactivo', motivo='dell_caida', error=type(e).__name__); return
        s.pon('procesando', asistente=a); ses = s.sesion
        async def vigila():
            await asyncio.sleep(s.espera)
            if s.sesion == ses and s.estado in ('procesando', 'hablando'): s.sesion += 1; s.pon('inactivo', motivo='sin_respuesta')
        s.vigia = asyncio.create_task(vigila())
    async def envia(s, a, w, previo, fuente, ritmo):
        def manda(t, c):                       # con la Dell caída, asyncio+TLS da AttributeError al escribir: se comprueba antes
            if w.is_closing() or s.dell is None: raise ConnectionError('dell cerrada')
            w.write(paquete(t, c))
        manda(b'J', json.dumps(dict(t='activa', a=a, sesion=s.sesion, previo_ms=len(previo) * 10)).encode())
        for tr in previo: manda(b'A', tr); s.enviado += len(tr)
        silencio = 0; ms = 0
        for tr in fuente:                    # la orden, hasta silencio, tope o cancelación; el silencio del botón también corta
            if s.privacidad() or s.cancelar: break
            manda(b'A', tr); s.enviado += len(tr); ms += 10
            silencio = silencio + 10 if max(abs(int.from_bytes(tr[i:i + 2], 'little', signed=True)) for i in range(0, len(tr), 64)) < 300 else 0
            if silencio >= SILENCIO_FIN_MS or ms >= MAX_ORDEN_MS: break
            if ms % 200 == 0: await w.drain()
            await asyncio.sleep(ritmo)
        manda(b'J', json.dumps(dict(t='fin_audio', sesion=s.sesion, cancelado=s.cancelar or s.privacidad())).encode()); await w.drain()

# ------------------------------------------------------------------ DELL ------------------------------------------------------------------
class Dell:
    """Lo que haría `rory-puente` en la Dell: confirma el nombre, transcribe, pregunta al asistente y devuelve texto y voz. Las claves viven solo aquí."""
    def __init__(s, verificador, asistente, ajustes):
        s.verificador, s.asistente, s.aj = verificador, asistente, ajustes; s.registro = []; s.gasto = {a: 0 for a in ASIS}; s.ultimo_propio = -1e9; s.t_respuesta = T_RESPUESTA
    def oido_propio(s): s.ultimo_propio = time.monotonic()      # la Dell oyó «Oye Rory» con su propio micrófono
    async def conecta(s, puerto, ctx):
        r, w = await asyncio.open_connection('127.0.0.1', puerto, ssl=ctx, server_hostname='rory-echo'); return r, w
    async def sirve(s, r, w):
        audio = bytearray(); sesion = None
        try:
            while True:
                t, m = await lee(r)
                if t == b'A':
                    if sesion is None: raise ValueError('audio sin activación')
                    audio += m
                    if len(audio) > (PREVIO_MS + MAX_ORDEN_MS + 500) * 32: raise ValueError('audio demasiado largo')
                elif m.get('t') == 'activa': sesion = m; audio = bytearray(); s.registro.append(('activa', m['a']))
                elif m.get('t') == 'fin_audio':
                    await s.turno(sesion, bytes(audio), m.get('cancelado'), w); sesion = None
        except (asyncio.IncompleteReadError, ConnectionError, ValueError) as e:
            s.registro.append(('cerrado', type(e).__name__, str(e)[:60])); w.close()
    async def turno(s, ses, audio, cancelado, w):
        a = ses['a']; env = lambda **k: w.write(paquete(b'J', json.dumps(dict(k, sesion=ses['sesion'])).encode()))
        if cancelado: env(t='fin', motivo='cancelado'); s.registro.append(('cancelado', a)); return
        # prioridad entre dispositivos para «Rory»: si la Dell ya contesta con su micrófono, el Echo calla
        if a == 'rory' and s.aj['prioridad'] == 'dell' and time.monotonic() - s.ultimo_propio < 2.0:
            env(t='fin', motivo='responde_dell'); s.registro.append(('prioridad', 'dell')); return
        try:
            oido = await asyncio.wait_for(asyncio.to_thread(s.verificador, audio), T_CONFIRMA)
        except asyncio.TimeoutError: env(t='fin', motivo='tiempo_confirmacion'); s.registro.append(('tiempo', 'confirma')); return
        if oido != a: env(t='fin', motivo='no_confirmado'); s.registro.append(('rechazo', a, oido)); return
        if not s.aj['permitidos'].get(a): env(t='fin', motivo='asistente_desactivado'); s.registro.append(('bloqueado', a)); return
        if s.gasto[a] >= s.aj['tope_diario'].get(a, 0): env(t='fin', motivo='tope_diario'); s.registro.append(('tope', a)); return
        env(t='estado', e='procesando', a=a)
        try:
            async with asyncio.timeout(s.t_respuesta):
                partes = 0
                async for x in s.asistente(a, audio):
                    if partes == 0: env(t='estado', e='hablando', a=a)
                    env(t='texto', x=x); partes += 1; await w.drain()
            s.gasto[a] += 1; env(t='fin', motivo='ok'); s.registro.append(('ok', a, partes))
        except TimeoutError: env(t='fin', motivo='tiempo_respuesta'); s.registro.append(('tiempo', 'respuesta'))
        except Exception as e: env(t='fin', motivo='error_asistente'); s.registro.append(('error', type(e).__name__))

async def asistente_simulado(a, audio, lento=0.0, falla=False):
    """Sustituto sin red ni claves: responde frases fijas. Ningún proveedor real se llama en este prototipo."""
    for x in (f'[{a} simulado] te oí', f'{len(audio) // 32} ms de audio'):
        if falla: raise RuntimeError('fallo simulado')
        await asyncio.sleep(lento); yield x

# ---------------------------------------------------------------- PRUEBAS -----------------------------------------------------------------
def certs(d):
    os.makedirs(d, exist_ok=True)
    for n in ('echo', 'dell'):
        if not os.path.exists(f'{d}/{n}.pem'):
            os.system(f'openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 2 -subj /CN=rory-{n} -addext subjectAltName=DNS:rory-{n} '
                      f'-keyout {d}/{n}.key -out {d}/{n}.pem 2>/dev/null')
    e = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); e.minimum_version = ssl.TLSVersion.TLSv1_3; e.load_cert_chain(f'{d}/echo.pem', f'{d}/echo.key')
    e.verify_mode = ssl.CERT_REQUIRED; e.load_verify_locations(f'{d}/dell.pem')      # el Echo solo acepta a SU Dell
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); c.minimum_version = ssl.TLSVersion.TLSv1_3; c.load_cert_chain(f'{d}/dell.pem', f'{d}/dell.key')
    c.load_verify_locations(f'{d}/echo.pem')                                          # y la Dell solo habla con SU Echo
    return e, c

def tramas(plan):
    """plan: lista de (ms, 'voz'|'silencio', asistente|None). Devuelve tramas PCM sintéticas y la marca de activación por trama."""
    out = []
    for ms, tipo, a in plan:
        for i in range(ms // 10):
            v = (2000 if tipo == 'voz' else 0).to_bytes(2, 'little', signed=True); out.append((v * (TRAMA // 2), a if i == ms // 10 - 1 else None))
    return out
class Fuente:
    def __init__(s, plan): s.t = tramas(plan); s.i = 0; s.actual = None
    def __iter__(s): return s
    def __next__(s):
        if s.i >= len(s.t): raise StopIteration
        s.actual = s.t[s.i]; s.i += 1; return s.actual[0]

async def caso(nombre, ctxs, plan, espera=None, t_respuesta=None, ajustes=None, privado=lambda i: False, verif=None, asis=asistente_simulado, conectar=True, cortar_dell=None, propio=False, cancelar_en=None):
    e_ctx, d_ctx = ctxs; f = Fuente(plan); mic = {'abierto': 0}
    def abrir(): mic['abierto'] += 1; return True
    echo = Echo(lambda tr: f.actual[1], lambda: privado(f.i), abrir)
    aj = ajustes or dict(prioridad='echo', permitidos={a: True for a in ASIS}, tope_diario={a: 50 for a in ASIS})
    dell = Dell(verif or (lambda audio: echo_ultimo['a']), asis, aj); echo_ultimo = {}
    orig = echo.activa
    async def activa(a, *k): echo_ultimo['a'] = a; await orig(a, *k)
    echo.activa = activa
    if espera: echo.espera = espera
    if t_respuesta: dell.t_respuesta = t_respuesta
    srv = await asyncio.start_server(echo.atiende, '127.0.0.1', 0, ssl=e_ctx); puerto = srv.sockets[0].getsockname()[1]; tarea = None
    if conectar:
        r, w = await dell.conecta(puerto, d_ctx); tarea = asyncio.create_task(dell.sirve(r, w))
        for _ in range(100):
            if echo.dell: break
            await asyncio.sleep(0.01)
    if propio: dell.oido_propio()
    if cortar_dell is not None:
        async def corta():
            while echo.estado != 'escuchando': await asyncio.sleep(0.001)
            await asyncio.sleep(cortar_dell); tarea.cancel(); w.transport.abort()
        asyncio.create_task(corta())
    if cancelar_en is not None:
        async def cancela(): await asyncio.sleep(cancelar_en); echo.cancelar = True
        asyncio.create_task(cancela())
    t0 = time.monotonic(); await echo.escucha(f, ritmo=0.0005)
    for _ in range(400):
        if echo.estado in ('inactivo', 'sin_dell', 'silenciado'): break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05); srv.close()
    if tarea: tarea.cancel()
    return dict(caso=nombre, estados=[x[1] for x in echo.estados], motivo=[x[2].get('motivo') for x in echo.estados if x[2].get('motivo')], enviado=echo.enviado,
                aperturas=mic['abierto'], dell=dell.registro, respuestas=echo.respuestas, s=round(time.monotonic() - t0, 2))

async def pruebas(d):
    ctxs = certs(d); R = []; ok = lambda n, c: R.append((n, bool(c))) or print(('BIEN ' if c else 'MAL  ') + n, flush=True)
    # 1. Activación correcta por cada asistente, y nada enviado antes
    for a in ASIS:
        x = await caso(f'activa-{a}', ctxs, [(3000, 'silencio', None), (600, 'voz', a), (500, 'voz', None), (1000, 'silencio', None)])
        ok(f'{a}: responde su asistente y solo él', ('ok', a, 2) in x['dell'] and all(r[1] == a for r in x['dell'] if r[0] in ('activa', 'ok')))
        ok(f'{a}: envía como mucho 2 s previos + la orden', x['enviado'] <= (PREVIO_MS + MAX_ORDEN_MS) * 32 and x['enviado'] >= 1100 * 32)
        ok(f'{a}: estados escuchando → procesando → hablando → inactivo', [e for e in x['estados'] if e != 'inactivo'][:3] == ['escuchando', 'procesando', 'hablando'] or
           ['escuchando', 'procesando', 'hablando'] == [e for e in dict.fromkeys(e for e in x['estados'] if e != 'inactivo')][:3])
    # 2. Sin activación no sale ni un byte
    x = await caso('sin-activacion', ctxs, [(20000, 'voz', None)]); ok('20 s de voz sin frase de activación: 0 bytes enviados', x['enviado'] == 0 and not x['dell'])
    # 3. Confirmación en la Dell: si no coincide, no se llama a ningún asistente
    x = await caso('confirma-otro', ctxs, [(500, 'voz', 'claude'), (1000, 'silencio', None)], verif=lambda au: 'gemini')
    ok('El Echo dice Claude y la Dell oye Gemini: ninguno responde', ('rechazo', 'claude', 'gemini') in x['dell'] and not any(r[0] == 'ok' for r in x['dell']))
    x = await caso('confirma-nada', ctxs, [(500, 'voz', 'gpt'), (1000, 'silencio', None)], verif=lambda au: None)
    ok('La Dell no confirma ningún nombre: no se llama al asistente', ('rechazo', 'gpt', None) in x['dell'])
    # 4. Botón de silencio
    x = await caso('silencio-todo', ctxs, [(2000, 'voz', None), (600, 'voz', 'rory'), (1000, 'silencio', None)], privado=lambda i: True)
    ok('Micrófonos cortados: no se abre el micrófono, 0 bytes, ninguna activación', x['aperturas'] == 0 and x['enviado'] == 0 and not x['dell'])
    x = await caso('silencio-durante', ctxs, [(600, 'voz', 'claude'), (3000, 'voz', None), (1000, 'silencio', None)], privado=lambda i: i > 100)
    ok('Silencio pulsado a mitad de la orden: se corta el envío y no se llama al asistente', ('cancelado', 'claude') in x['dell'] and x['enviado'] < (600 + 500) * 32)
    x = await caso('silencio-antes', ctxs, [(1500, 'voz', None), (2000, 'silencio', None), (600, 'voz', 'gemini'), (1000, 'silencio', None)], privado=lambda i: 100 < i < 260)
    ok('Tras quitar el silencio, el búfer previo no contiene audio de antes', ('ok', 'gemini', 2) in x['dell'] and x['enviado'] <= (1500 + 900) * 32)
    # 5. Sin Dell: aviso discreto y Rory sigue
    x = await caso('sin-dell', ctxs, [(500, 'voz', 'rory'), (500, 'silencio', None)], conectar=False)
    ok('Dell apagada: estado «sin_dell», 0 bytes, la escucha sigue', 'sin_dell' in x['estados'] and x['enviado'] == 0)
    # 6. Fallos
    x = await caso('dell-cae', ctxs, [(600, 'voz', 'gpt'), (2000, 'voz', None), (1000, 'silencio', None)], cortar_dell=0.02, asis=lambda a, au: asistente_simulado(a, au, lento=1))
    ok('La Dell se cae a mitad de la orden: el Echo vuelve a «inactivo» y sigue escuchando', x['estados'][-1] == 'inactivo' and 'escuchando' in x['estados'] and x['s'] < 8)
    x = await caso('dell-muda', ctxs, [(500, 'voz', 'claude'), (1000, 'silencio', None)], espera=1.0, verif=lambda au: time.sleep(2) or 'claude')
    ok('La Dell no contesta: el vigilante del Echo vuelve a «inactivo» a 1 s, e ignora la respuesta tardía', 'sin_respuesta' in x['motivo'] and x['respuestas'] == [])
    x = await caso('asistente-lento', ctxs, [(500, 'voz', 'claude'), (1000, 'silencio', None)], t_respuesta=1.0, asis=lambda a, au: asistente_simulado(a, au, lento=2))
    ok(f'Asistente que no contesta: corte con «tiempo_respuesta» (aquí a 1 s; en uso real a {T_RESPUESTA:.0f} s)', ('tiempo', 'respuesta') in x['dell'] and 'tiempo_respuesta' in x['motivo'])
    x = await caso('asistente-falla', ctxs, [(500, 'voz', 'gemini'), (1000, 'silencio', None)], asis=lambda a, au: asistente_simulado(a, au, falla=True))
    ok('Asistente con error: aviso «error_asistente» y vuelta al reposo', ('error', 'RuntimeError') in x['dell'] and 'error_asistente' in x['motivo'])
    x = await caso('cancelar', ctxs, [(500, 'voz', 'rory'), (3000, 'voz', None), (1000, 'silencio', None)], cancelar_en=0.15)
    ok('Cancelar (toque en pantalla) durante la orden: nada llega al asistente', ('cancelado', 'rory') in x['dell'])
    # 7. Costes: proveedor desactivado y tope diario
    aj = dict(prioridad='echo', permitidos=dict(rory=True, gpt=False, claude=False, gemini=False), tope_diario=dict(rory=50))
    x = await caso('desactivado', ctxs, [(500, 'voz', 'gpt'), (1000, 'silencio', None)], ajustes=aj)
    ok('GPT sin autorizar: «asistente_desactivado» y ninguna llamada', ('bloqueado', 'gpt') in x['dell'] and not any(r[0] == 'ok' for r in x['dell']))
    aj = dict(prioridad='echo', permitidos={a: True for a in ASIS}, tope_diario=dict(claude=0))
    x = await caso('tope', ctxs, [(500, 'voz', 'claude'), (1000, 'silencio', None)], ajustes=aj)
    ok('Tope diario agotado: «tope_diario» y ninguna llamada', ('tope', 'claude') in x['dell'])
    # 8. Prioridad entre dispositivos
    aj = dict(prioridad='dell', permitidos={a: True for a in ASIS}, tope_diario={a: 50 for a in ASIS})
    x = await caso('prioridad-dell', ctxs, [(500, 'voz', 'rory'), (1000, 'silencio', None)], ajustes=aj, propio=True)
    ok('Prioridad «dell» y la Dell también oyó «Oye Rory»: el Echo calla', ('prioridad', 'dell') in x['dell'] and 'responde_dell' in x['motivo'])
    x = await caso('prioridad-echo', ctxs, [(500, 'voz', 'rory'), (1000, 'silencio', None)], propio=True)
    ok('Prioridad «echo»: responde el Echo aunque la Dell lo oyera', ('ok', 'rory', 2) in x['dell'])
    # 9. Enlace: un extraño no entra; mensajes dañados se rechazan
    e_ctx, _ = ctxs; srv = await asyncio.start_server(lambda r, w: w.close(), '127.0.0.1', 0, ssl=e_ctx); p = srv.sockets[0].getsockname()[1]
    otro = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); otro.check_hostname = False; otro.verify_mode = ssl.CERT_NONE
    try:
        r, w = await asyncio.open_connection('127.0.0.1', p, ssl=otro); w.write(b'J' + b'\0' * 4); await w.drain(); dato = await asyncio.wait_for(r.read(1), 2); entra = dato != b''
    except (ssl.SSLError, ConnectionError, asyncio.TimeoutError, OSError): entra = False
    srv.close(); ok('Una laptop sin el certificado de la Dell no puede conectarse al Echo', not entra)
    for mal in (b'X\0\0\0\1x', b'J' + struct.pack('>I', MAX_MENSAJE + 1), b'A\0\0\0\3abc'):
        rd = asyncio.StreamReader(); rd.feed_data(mal); rd.feed_eof()
        try: await lee(rd); bien = False
        except ValueError: bien = True
        ok(f'Mensaje dañado rechazado: {mal[:1]!r} de {struct.unpack(">I", mal[1:5])[0]} bytes', bien)
    print(f'{sum(c for _, c in R)}/{len(R)} comprobaciones'); return R

if __name__ == '__main__':
    asyncio.run(pruebas(sys.argv[1]))
