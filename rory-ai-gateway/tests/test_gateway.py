import asyncio, contextlib, json, logging, os, sqlite3, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R)); sys.dont_write_bytecode = True
from rory_gateway import proveedores as P
from rory_gateway.ajustes import Ajustes, ASISTENTES, Rutas
from rory_gateway.chats import Chats
from rory_gateway.claves import Claves, ErrorClave
from rory_gateway.servicio import Servicio
from rory_gateway.sondas import VigiaCodex, id_sesion

logging.getLogger('asyncio').setLevel(logging.ERROR)


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.d = Path(d.name); self.rutas = Rutas(self.d).crear()


async def todo(g): return [x async for x in g]


class ChatsT(Base):
    def setUp(self):
        super().setUp(); self.aj = Ajustes(self.rutas); self.c = Chats(self.rutas, self.aj, Claves(self.rutas)); self.addCleanup(self.c.cerrar)

    async def test_historiales_separados(self):
        conv = {a: (await todo(self.c.enviar(a, f'secreto de {a}')))[0]['conversacion'] for a in ASISTENTES}
        for a in ASISTENTES:
            with contextlib.closing(sqlite3.connect(self.d / f'datos/chats/{a}.db')) as b: crudo = '\n'.join(b.iterdump())
            for b in ASISTENTES:
                self.assertEqual(f'secreto de {b}' in crudo, a == b)
                if a != b:
                    with self.assertRaises(ValueError): await todo(self.c.enviar(a, 'hola', conv[b]))
                    self.assertEqual(self.c.h[a].mensajes(conv[b]), [])

    async def test_contexto_solo_propio(self):
        vistos = {}
        class Espia:
            def __init__(s, a): s.a = a
            async def transmitir(s, nombre, mensajes, **k):
                vistos[s.a] = (mensajes, k); yield 'r-' + s.a; yield P.Uso(3, 2)
        self.c.elegir = lambda a, *_: Espia(a)
        for a in ASISTENTES:
            c = (await todo(self.c.enviar(a, 'uno ' + a)))[0]['conversacion']; await todo(self.c.enviar(a, 'dos ' + a, c))
        for a in ASISTENTES:
            self.assertEqual(vistos[a][0], [('user', 'uno ' + a), ('assistant', 'r-' + a), ('user', 'dos ' + a)])
            self.assertIn(self.aj.d['asistentes'][a]['nombre'], vistos[a][1]['sistema'])

    async def test_sin_autorizacion_no_se_crea_cliente(self):
        for a in ASISTENTES: self.aj.cambiar(a, dict(modo='api', modelo='m'))
        with mock.patch.dict(P.REALES, {a: mock.Mock(side_effect=AssertionError('¡cliente real!')) for a in ASISTENTES}):
            for a in ASISTENTES:
                with self.assertRaises(P.ErrorIA) as e: await todo(self.c.enviar(a, 'hola'))
                self.assertEqual(e.exception.tipo, 'sin_autorizacion'); self.assertEqual(self.c.h[a].lista(), [])
            self.aj.d['facturacion']['autorizada'] = True
            with self.assertRaises(P.ErrorIA) as e: await todo(self.c.enviar('gpt', 'hola'))
            self.assertEqual(e.exception.tipo, 'sin_clave')
        with self.assertRaises(ValueError): self.aj.cambiar('facturacion', dict(autorizada=True))

    async def test_tope_error_y_parcial(self):
        class Falla:
            async def transmitir(s, *a, **k):
                yield 'a medias'; raise P.error('red')
        self.aj.cambiar('gemini', dict(modo='api', tope_diario_tokens=10)); self.c.elegir = lambda *a: Falla()
        with self.assertRaises(P.ErrorIA): await todo(self.c.enviar('gemini', 'x'))
        m = self.c.h['gemini'].mensajes(self.c.h['gemini'].lista()[0]['id']); self.assertEqual([x['estado'] for x in m], ['completo', 'interrumpido'])
        self.c.h['gemini'].sumar_uso(6, 5)
        with self.assertRaises(P.ErrorIA) as e: await todo(self.c.enviar('gemini', 'x'))
        self.assertEqual(e.exception.tipo, 'tope')

    def test_ajustes(self):
        self.aj.cambiar('gpt', dict(voz_velocidad=1.2)); self.assertEqual(Ajustes(self.rutas).d['asistentes']['gpt']['voz_velocidad'], 1.2)
        self.assertEqual(os.stat(self.aj.ruta).st_mode & 0o777, 0o600)
        for x in (dict(modo='libre'), dict(nada=1), dict(voz_volumen=3), dict(max_tokens=True), dict(clave='x')):
            with self.assertRaises(ValueError): self.aj.cambiar('gpt', x)
        self.aj.ruta.write_text('{roto'); self.assertEqual(Ajustes(self.rutas).d['facturacion'], dict(autorizada=False))


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        s = self.server; d = json.loads(self.rfile.read(int(self.headers['Content-Length']))); s.visto = (self.path, d, dict(self.headers))
        cod, cuerpo = s.resp
        sse = isinstance(cuerpo, list)
        b = ''.join((f'event: {x["type"]}\n' if 'type' in x else '') + f'data: {json.dumps(x)}\n\n' for x in cuerpo).encode() if sse else json.dumps(cuerpo).encode()
        self.send_response(cod); self.send_header('x-should-retry', 'false'); self.send_header('retry-after', '7')
        self.send_header('Content-Type', 'text/event-stream' if sse else 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)


def oai(tipo='response.completed', **k): return dict(type=tipo, sequence_number=9, response=dict(dict(id='r', object='response', created_at=0, model='m', output=[], status='completed', parallel_tool_calls=False, tool_choice='auto', tools=[], usage=dict(input_tokens=4, output_tokens=2, total_tokens=6, input_tokens_details=dict(cached_tokens=0), output_tokens_details=dict(reasoning_tokens=0))), **k))
def ant(fin): return [dict(type='message_start', message=dict(id='m', type='message', role='assistant', model='x', content=[], stop_reason=None, stop_sequence=None, usage=dict(input_tokens=4, output_tokens=1))),
    dict(type='content_block_start', index=0, content_block=dict(type='text', text='')), dict(type='content_block_delta', index=0, delta=dict(type='text_delta', text='Hola ')), dict(type='content_block_delta', index=0, delta=dict(type='text_delta', text='Usuario')),
    dict(type='content_block_stop', index=0), dict(type='message_delta', delta=dict(stop_reason=fin, stop_sequence=None), usage=dict(output_tokens=2)), dict(type='message_stop')]
def gem(t, fin=None): return dict(candidates=[dict(index=0, content=dict(role='model', parts=[dict(text=t)] if t else []), **(dict(finishReason=fin) if fin else {}))], usageMetadata=dict(promptTokenCount=4, candidatesTokenCount=2))


class Proveedores(unittest.IsolatedAsyncioTestCase):
    """Los SDK oficiales de verdad, contra un servidor falso en 127.0.0.1."""
    def setUp(self):
        self.s = ThreadingHTTPServer(('127.0.0.1', 0), Falso); threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close); self.addCleanup(self.s.shutdown); self.base = f'http://127.0.0.1:{self.s.server_port}'

    async def pide(self, a, resp, modelo='claude-opus-5-5'):
        self.s.resp = resp; ia = P.REALES[a]('clave-falsa', self.base + ('/v1' if a == 'gpt' else ''))
        r = await todo(ia.transmitir('N', [('user', 'a'), ('assistant', 'b'), ('user', 'c')], sistema='S', modelo=modelo, max_tokens=500, esfuerzo='low'))
        return ''.join(x for x in r if isinstance(x, str)), r[-1]

    async def test_texto(self):
        bien = dict(gpt=[dict(type='response.output_text.delta', delta=x, item_id='i', output_index=0, content_index=0, sequence_number=1, logprobs=[]) for x in ('Hola ', 'Usuario')] + [oai()], claude=ant('end_turn'), gemini=[gem('Hola '), gem('Usuario', 'STOP')])
        for a, ev in bien.items():
            with self.subTest(a):
                self.assertEqual(await self.pide(a, (200, ev)), ('Hola Usuario', P.Uso(4, 2)))
                ruta, d, h = self.s.visto
                if a == 'gpt': self.assertEqual((ruta, d['store'], d['instructions'], [m['role'] for m in d['input']]), ('/v1/responses', False, 'S', ['user', 'assistant', 'user']))
                if a == 'claude':
                    self.assertEqual((d['system'], d['output_config'], d['fallbacks'], len(d['messages'])), ('S', dict(effort='low'), 'default', 3)); self.assertNotIn('temperature', d)
                if a == 'gemini': self.assertEqual([c['role'] for c in d['contents']], ['user', 'model', 'user'])
        await self.pide('claude', (200, ant('end_turn')), 'claude-haiku-5-5'); self.assertNotIn('fallbacks', self.s.visto[1])

    async def test_errores(self):
        cuerpo = dict(gpt=lambda c, m: dict(error=dict(message=m, type='x', code=m, param=None)), claude=lambda c, m: dict(type='error', error=dict(type='x', message=m)), gemini=lambda c, m: dict(error=dict(code=c, message=m, status='X')))
        for a in ASISTENTES:
            for cod, msg, tipo in ((401, 'mal', 'clave'), (403, 'no', 'permiso'), (404, 'no', 'modelo'), (429, 'rapido', 'limite'), (429, 'insufficient_quota', 'saldo'), (400, 'Your credit balance is too low', 'saldo'), (400, 'x', 'peticion'), (503, 'x', 'servidor')):
                with self.subTest(a=a, cod=cod, msg=msg):
                    with self.assertRaises(P.ErrorIA) as e: await self.pide(a, (cod, cuerpo[a](cod, msg)))
                    self.assertEqual(e.exception.tipo, tipo); self.assertNotIn('clave-falsa', str(e.exception))
                    if tipo == 'limite': self.assertEqual(e.exception.espera_s, 7)

    async def test_rechazo(self):
        for a, ev in dict(claude=ant('refusal'), gemini=[gem('', 'SAFETY')]).items():
            with self.assertRaises(P.ErrorIA) as e: await self.pide(a, (200, ev))
            self.assertEqual(e.exception.tipo, 'rechazo')

    async def test_sin_red(self):
        self.base = 'http://127.0.0.1:9'
        for a in ASISTENTES:
            with self.subTest(a), self.assertRaises(P.ErrorIA) as e: await self.pide(a, (200, []))
            self.assertEqual(e.exception.tipo, 'red')


class ServicioT(Base):
    async def asyncSetUp(self):
        self.sv, listo = Servicio(self.rutas, codex=False), asyncio.Event()
        self.t = asyncio.create_task(self.sv.correr(listo.set)); await asyncio.wait((self.t, asyncio.create_task(listo.wait())), return_when=asyncio.FIRST_COMPLETED)
    async def asyncTearDown(self): self.sv.parar(); await asyncio.wait_for(self.t, 5); self.assertFalse(self.rutas.socket.exists())
    @contextlib.asynccontextmanager
    async def con(self):
        r, w = await asyncio.open_unix_connection(str(self.rutas.socket))
        async def di(**p): w.write(json.dumps(p).encode() + b'\n'); await w.drain()
        async def oye(): return json.loads(await asyncio.wait_for(r.readline(), 5))
        try: yield di, oye
        finally: w.close()

    async def test_flujo(self):
        self.assertEqual(os.stat(self.rutas.socket).st_mode & 0o777, 0o600)
        async with self.con() as (di, oye):
            await di(op='chat', asistente='claude', texto='hola'); x = await oye(); self.assertTrue(x['simulado'])
            while x['tipo'] != 'fin': x = await oye()
            await di(op='mensajes', asistente='claude', conversacion=x['conversacion']); self.assertEqual(len((await oye())['datos']), 2)
            await di(op='mensajes', asistente='gpt', conversacion=x['conversacion']); self.assertEqual((await oye())['datos'], [])
            for malo in (dict(op='x'), dict(op='chat', asistente='otro', texto='a'), dict(op='configurar', seccion='facturacion', cambios=dict(autorizada=True)), dict(op='mensajes', asistente='gpt'), dict(op='evento', evento=3)):
                await di(**malo); self.assertFalse((await oye())['ok'], malo)
            await di(op='estado'); e = (await oye())['datos']; self.assertFalse(e['facturacion'])

    async def test_interrumpir(self):
        class Lento:
            async def transmitir(s, *a, **k):
                yield 'uno'; await asyncio.Event().wait()
        self.sv.chats.elegir = lambda *a: Lento()
        async with self.con() as (di, oye), self.con() as (di2, oye2):
            await di(op='chat', asistente='gemini', texto='cuenta'); c = (await oye())['conversacion']; await oye()
            await di2(op='cancelar', asistente='gemini'); self.assertEqual((await oye2())['datos'], 1); self.assertEqual((await oye())['tipo'], 'cancelado')
            self.assertEqual(self.sv.chats.h['gemini'].mensajes(c)[-1]['estado'], 'interrumpido')
            await di(op='estado'); self.assertTrue((await oye())['ok'])

    async def test_hook_real_y_suscripcion(self):
        async with self.con() as (di, oye):
            await di(op='suscribir'); await oye()
            p = await asyncio.create_subprocess_exec(str(R / 'bin/rory-agente-evento'), 'claude', stdin=-1, stdout=-1, stderr=-1, env=dict(os.environ, RORY_GATEWAY_RAIZ=str(self.d)))
            o = await p.communicate(json.dumps(dict(hook_event_name='StopFailure', error='rate_limit', session_id='s', cwd='/a/web')).encode()); self.assertEqual((o, p.returncode), ((b'', b''), 0))
            a = await oye(); self.assertEqual((a['tipo'], a['proyecto'], a['nivel']), ('limite', 'web', 'alta'))

    def test_hook_sin_gateway(self):
        for ent in (b'{"hook_event_name":"Stop","session_id":"s"}', b'basura'):
            p = subprocess.run([str(R / 'bin/rory-agente-evento'), 'claude'], input=ent, capture_output=True, env=dict(RORY_GATEWAY_RAIZ='/no/existe'), timeout=5); self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b'', b''))


class Codex(Base):
    async def test_vigia(self):
        from websockets.asyncio.server import unix_serve
        est, metodos, ev = dict(st=dict(type='idle'), turno=dict(id='1', status='completed')), set(), []
        async def srv(w):
            async for m in w:
                d = json.loads(m); metodos.add(d['method'])
                if 'id' not in d: continue
                r = {'thread/loaded/list': dict(data=['h'] if est['st'] else []), 'thread/read': dict(thread=dict(status=est['st'], cwd='/a/api')), 'thread/turns/list': dict(data=[est['turno']] if est['turno'] else [])}.get(d['method'], {})
                await w.send(json.dumps(dict(id=d['id'], result=r)))
        from websockets.asyncio.client import unix_connect
        v = VigiaCodex(ev.append, self.d / 's.sock')
        async with unix_serve(srv, str(self.d / 's.sock')), unix_connect(str(self.d / 's.sock'), 'ws://localhost/') as w:
            async def paso(st, **t): est.update(st=st); est['turno'].update(t); ev.clear(); await v.pasada(w); return [(e['tipo'], e.get('detalle', '')) for e in ev]
            v.conectado = True; i = id_sesion('codex', 'h')
            self.assertEqual(await paso(dict(type='idle')), [])
            self.assertEqual(await paso(dict(type='active', activeFlags=[]), id='2', status='inProgress'), [('turno', '')])
            self.assertEqual(await paso(dict(type='active', activeFlags=['waitingOnApproval'])), [('permiso', '')]); self.assertEqual(v(i)[0], 'esperando')
            self.assertEqual(await paso(dict(type='active', activeFlags=['waitingOnUserInput'])), [('pregunta', '')]); self.assertEqual(v(i)[0], 'pregunta')   # Codex espera una respuesta
            self.assertEqual(await paso(dict(type='idle'), status='failed', error=dict(codexErrorInfo='usageLimitExceeded')), [('limite', 'usageLimitExceeded')])
            self.assertEqual(await paso(dict(type='idle'), id='3', status='completed', error=None), [('fin', '')])
            bueno = est['turno']; est['turno'] = None
            async def sin(st): est['st'] = st; ev.clear(); await v.pasada(w); return [e['tipo'] for e in ev]
            self.assertEqual(await sin(dict(type='idle')), []); est['turno'] = bueno; self.assertEqual(await paso(dict(type='idle')), [])      # un fallo de lectura no repite «terminó»
            est['turno'] = None; self.assertEqual(await sin(dict(type='active', activeFlags=[])), ['turno']); self.assertEqual(await sin(dict(type='idle')), ['reposo']); est['turno'] = bueno
            self.assertEqual(await paso(None), [('cierre', '')]); self.assertEqual(v(i)[0], 'muerta'); v.conectado = False; self.assertIsNone(v(i))
            with self.assertRaises(AssertionError): await v._rpc(w, 'turn/start', {})
        self.assertLessEqual(metodos, set(VigiaCodex.PERMITIDOS))


@unittest.skipIf(os.environ.get('SIN_CREDS'), 'necesita systemd de usuario')
class ClavesT(Base):
    def test_cifrado(self):
        k = Claves(self.rutas); k.guardar('gemini', 'clave-de-prueba-123'); self.assertTrue(k.tiene('gemini')); f = self.d / 'config/claves/gemini.cred'
        self.assertNotIn(b'clave-de-prueba', f.read_bytes()); self.assertEqual(f.stat().st_mode & 0o777, 0o600); self.assertEqual(k.leer('gemini'), 'clave-de-prueba-123')
        f.rename(f.with_name('openai.cred')); self.assertRaises(ErrorClave, k.leer, 'openai'); self.assertIsNone(k.leer('anthropic'))
        for malo in ('', 'con espacios dentro'): self.assertRaises(ErrorClave, k.guardar, 'gemini', malo)


if __name__ == '__main__':
    unittest.main()
