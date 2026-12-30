"""Aparatos Tuya: protocolo contra aparatos simulados, colores, órdenes y el camino completo por el enlace. Solo loopback."""
import asyncio, json, os, sys, tempfile, time, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R)); sys.dont_write_bytecode = True
from rory_gateway import enlace_echo as E, tuya as T
from rory_gateway.ajustes import Rutas
from tests.tuya_falso import Falso
K, ID = 'abcdefghij012345', 'bf0123456789abcdefgh'
FOCO = {'20': False, '21': 'white', '22': 500, '23': 0, '24': '000003e803e8'}


def dev(i=ID, clave=K, **k): return dict(dict(id=i, nombre='Foco', clave=clave, cat='dj', mapa={}, sub=False, cuarto='Sala'), **k)


async def hasta(f, s=8):
    fin = time.monotonic() + s
    while not f():
        if time.monotonic() > fin: raise AssertionError('no llegó a tiempo')
        await asyncio.sleep(.02)


class Casa:
    """Un Tuya conectado a los aparatos simulados."""
    def __init__(self, *pares): self.pares = pares
    async def __aenter__(self):
        async def corta(s): await asyncio.sleep(min(s, .05))
        self.t = T.Tuya([d for d, _ in self.pares], {d['id']: dict(ip='127.0.0.1', ver=f.ver) for d, f in self.pares}, red=lambda: None, dormir=corta)
        for a in self.t.ap: a.puerto = next(f.puerto for d, f in self.pares if d['id'] == a.id)
        self.c = asyncio.create_task(self.t.correr()); return self.t
    async def __aexit__(self, *_): self.c.cancel(); await asyncio.gather(self.c, return_exceptions=True)


class Protocolo(unittest.IsolatedAsyncioTestCase):
    async def test_las_tres_versiones(self):
        for v in T.VERSIONES:
            with self.subTest(v):
                async with Falso(v, K, dict(FOCO)) as f, Casa((dev(), f)) as t:
                    a = t.ap[0]; await hasta(lambda: a.en_linea); i, = t.estado()['items']; self.assertEqual((i['on'], i['bri'], i['can_color'], i['room']), (False, 50, True, 'Sala'))
                    self.assertEqual(await t.orden(dict(id=ID, on=True)), (True, 'hecho')); self.assertIs(f.dps['20'], True)
                    self.assertEqual(await t.orden(dict(id=ID, color='#FF0000', bri=40)), (True, 'hecho')); self.assertEqual((f.dps['21'], f.dps['24']), ('colour', '000003e80190')); i, = t.estado()['items']; self.assertEqual((i['color'], i['bri']), ('#FF0000', 40))
                    f.cambia({'20': False}); await hasta(lambda: not t.estado()['items'][0]['on'])                 # alguien lo apagó en la pared
                    f.corta(); await hasta(lambda: not a.en_linea or a.w is not None); await hasta(lambda: a.en_linea)      # y vuelve solo

    async def test_clave_equivocada_y_latido(self):
        for v in T.VERSIONES:
            async with Falso(v, K, dict(FOCO)) as f:
                a = T.Aparato(dev(clave='x' * 16)); a.puerto = f.puerto
                with self.subTest(v), self.assertRaises((T.ErrorTuya, OSError, EOFError, TimeoutError)): await a.abre('127.0.0.1', v)
                self.assertIsNone(a.w)
        async with Falso('3.4', K, dict(FOCO)) as f:
            a = T.Aparato(dev()); a.puerto, a.latido = f.puerto, .1; t = asyncio.create_task(a.vive(await a.abre('127.0.0.1', '3.4'))); await asyncio.sleep(.8); self.assertTrue(a.en_linea and not t.done()); t.cancel(); await asyncio.gather(t, return_exceptions=True)

    async def test_33_que_pide_la_lista_de_datos(self):
        async with Falso('3.3', K, {'1': True}, d22=True) as f, Casa((dev(cat='cz'), f)) as t:
            await hasta(lambda: t.ap[0].en_linea); self.assertEqual(await t.orden(dict(id=ID, on=False)), (True, 'hecho')); self.assertIs(f.dps['1'], False)

    async def test_no_dice_hecho_si_no_lo_confirma(self):
        async with Falso('3.3', K, dict(FOCO), terco=True) as f, Casa((dev(), f)) as t:
            await hasta(lambda: t.ap[0].en_linea); b, q = await t.orden(dict(id=ID, on=True)); self.assertFalse(b); self.assertIn('no confirmó', q)
            f.corta(); f.srv.close(); await hasta(lambda: not t.ap[0].en_linea); b, q = await t.orden(dict(id=ID, on=True)); self.assertFalse(b); self.assertIn('no responde', q); self.assertFalse(t.estado()['items'][0]['ok'])

    async def test_cada_clave_encuentra_su_aparato(self):
        async with Falso('3.4', K, dict(FOCO)) as f:
            g = {}; t = T.Tuya([dev()], guardar_sitios=g.update, red=lambda: None); a = t.ap[0]; a.puerto = f.puerto; t.abiertas, t.barrido = ['127.0.0.1'], time.monotonic(); c = asyncio.create_task(t.correr())
            try: await hasta(lambda: a.en_linea, 15); self.assertEqual(g, {ID: dict(ip='127.0.0.1', ver='3.4')})
            finally: c.cancel(); await asyncio.gather(c, return_exceptions=True)

    async def test_todas_las_luces_no_toca_enchufes(self):
        o = 'bf9999999999abcdefgh'
        async with Falso('3.5', K, dict(FOCO, **{'20': True})) as f, Falso('3.3', K, {'1': True}) as g, Casa((dev(), f), (dev(o, nombre='Refri', cat='cz', mapa={'switch_1': dict(dp=1, v={})}), g)) as t:
            await hasta(lambda: all(a.en_linea for a in t.ap)); self.assertEqual(await t.orden(dict(id='luces', on=False)), (True, 'hecho')); self.assertEqual((f.dps['20'], g.dps['1'], g.ordenes), (False, True, []))


class Mandos(unittest.TestCase):
    def test_mapa_oficial(self):
        m = T.importar([dict(id=ID, local_key=K, name='Regleta', category='pc', mapping={'1': dict(code='switch_1', values='{}'), '2': dict(code='switch_2', values='{}'), '9': dict(code='countdown_1', values='{"min":0,"max":9}')})])[0]
        self.assertEqual([(c['n'], c['sw'], c['tipo']) for c in T.canales(m, {})], [('1', 1, 'enchufe'), ('2', 2, 'enchufe')])
        m = T.importar([dict(id=ID, key=K, name='Foco', category='dj', mapping={'20': dict(code='switch_led', values={}), '21': dict(code='work_mode', values={}), '22': dict(code='bright_value_v2', values={'min': 10, 'max': 1000}), '24': dict(code='colour_data_v2', values={})})])[0]
        c, = T.canales(m, {}); self.assertEqual((c['sw'], c['bri'], c['rb'], c['col'], c['modo']), (20, 22, (10, 1000), 24, 21)); self.assertNotIn('temp', c)

    def test_ventilador_y_apagador_doble(self):
        v = dev(nombre='ventilador cuarto', cat='fs', mapa={'switch': dict(dp=1, v={}), 'fan_speed': dict(dp=3, v={}), 'light': dict(dp=9, v={})}); foco, fan = T.canales(v, {})
        self.assertEqual([(c['n'], c['sw'], c['tipo'], T.nombre_de(v, c)) for c in (foco, fan)], [('luz', 9, 'luz', 'Foco ventilador cuarto'), ('', 1, 'ventilador', 'ventilador cuarto')])
        for x, tres in (('1', '3'), (None, '3'), (2, 3), ('level_1', 'level_3'), ('low', 'high')): self.assertEqual(T.orden_a_dps(fan, {'1': False, '3': x}, vel=3), {'1': True, '3': tres})
        self.assertEqual([T.orden_a_dps(fan, {'3': '1'}, bri=b)['3'] for b in (33, 67, 100)], ['1', '2', '3']); self.assertEqual(T.orden_a_dps(fan, {}, on=False), {'1': False})
        for c, d, n in ((fan, {'3': '1'}, 4), (fan, {'3': 'turbo'}, 1), (foco, {}, 1)):
            with self.assertRaises(T.ErrorTuya): T.orden_a_dps(c, d, vel=n)
        d = dev(nombre='apagador sala/frente', cat='kg', mapa={f'switch_{k}': dict(dp=k, v={}) for k in (1, 2)}); self.assertEqual([T.nombre_de(d, c) for c in T.canales(d, {})], ['luz sala', 'luz frente'])
        a, b = T.para_echo([v, d], {}); self.assertEqual((a['mandos'][1]['vel'], a['mandos'][1]['vels'], a['mandos'][0]['luz'], b['mandos'][1]['nom']), (3, 3, 1, 'luz frente'))

    def test_qr_de_smart_life(self):
        """Contra una nube falsa que comprueba firma y cifrado como el SDK oficial."""
        import base64, hashlib, hmac
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        vistas, vueltas = [], []

        class Resp:
            def __init__(s, j): s.j = j
            def json(s): return s.j

        class Nube:
            def request(s, metodo, url, params=None, json=None, headers=None, **k):
                import json as J
                if 'apigw' in url:
                    if metodo == 'POST': return Resp(dict(success=True, result=dict(qrcode='tok')))
                    vueltas.append(url)
                    return Resp(dict(success=False) if len(vueltas) < 2 else dict(success=True, result=dict(access_token='A', refresh_token='R', terminal_id='T', endpoint='https://nube.falsa')))
                h = headers; llave = hashlib.md5((h['X-requestId'] + 'R').encode()).hexdigest()
                enc = (params or json or {}).get('encdata', '')
                texto = f"X-appKey={h['X-appKey']}||X-requestId={h['X-requestId']}||X-time={h['X-time']}||X-token=A{enc}"
                assert h['X-sign'] == hmac.new(llave.encode(), texto.encode(), hashlib.sha256).hexdigest()
                aes = AESGCM(hmac.new(h['X-requestId'].encode(), llave.encode(), hashlib.sha256).hexdigest()[:16].encode())
                if enc: c = base64.b64decode(enc); enc = J.loads(aes.decrypt(c[:12], c[12:], None))
                ruta = url.removeprefix('https://nube.falsa'); vistas.append((metodo, ruta, enc))
                r = {'/v1.0/m/life/users/homes': [dict(ownerId=7, name='Casa')], '/v1.0/m/life/ha/home/devices': [dict(id=ID, name='Foco', local_key=K, category='dj', sub=False)],
                     f'/v1.0/m/life/devices/{ID}/status': dict(productKey='p', dpStatusRelationDTOS=[dict(dpId=20, statusCode='switch_led', valueConvert='default', valueDesc='{}'), dict(dpId=22, statusCode='bright_value_v2', valueConvert='default', valueDesc='{"min":10,"max":1000}')])}.get(ruta, True)
                return Resp(dict(success=True, result=base64.b64encode(b'n' * 12 + aes.encrypt(b'n' * 12, J.dumps(r).encode(), None)).decode()))
        n = T.NubeQR('cod', Nube()); t, texto = n.qr(); self.assertEqual(texto, 'tuyaSmart--qrLogin?token=tok')
        n.entra(t, cada=0); d, = T.importar(n.aparatos()); n.sale()
        self.assertEqual((d['clave'], d['sub'], d['mapa']['bright_value_v2']), (K, False, dict(dp=22, v=dict(min=10, max=1000))))
        self.assertEqual((vistas[1][2], vistas[-1]), (dict(homeId='7'), ('POST', '/v1.0/m/token/terminal/expire', dict(accessToken='A', terminalId='T'))))

    def test_nada_de_seguridad(self):
        for c in ('ms', 'ckmkzq', 'mal'): self.assertEqual(T.canales(dev(cat=c), {'1': True}), []); self.assertEqual(T.Tuya([dev(cat=c)]).ap, [])
        x = T.importar([dict(id=ID, local_key='', name='Zigbee', sub=True), dict(id='../../x', key=K), 'x' and dict(id=ID, key=K)]); self.assertEqual([(d['sub'], d['clave']) for d in x], [(True, '')])

    def test_colores_ida_y_vuelta(self):
        for v2 in (True, False):
            for h, s, v in ((0, 1, 1), (.5, .4, .3), (.99, 0, .01)):
                for a, b in zip(T.color_lee(T.color_escribe(h, s, v, v2)), (h, s, v)): self.assertAlmostEqual(a, b, delta=.005)
        for x in (None, '', 'zz', 5, '0' * 13): self.assertIsNone(T.color_lee(x))

    def test_ordenes(self):
        c, = T.canales(dev(), FOCO); f = lambda d=FOCO, **k: T.orden_a_dps(c, d, **k); col = dict(FOCO, **{'21': 'colour'})
        self.assertEqual(f(on=False, bri=50), {'20': False}); self.assertEqual(f(bri=30), {'20': True, '22': 300}); self.assertEqual(f(col, bri=30), {'20': True, '24': '000003e8012c'})
        self.assertEqual(f(col, color='#E3EFFF'), {'20': True, '21': 'white', '23': 1000, '22': 1000}); s = dict(n='', sw=1, tipo='enchufe')
        for k in (dict(bri=5), dict(color='#FF0000'), dict(color='#FFD9A0')):
            with self.subTest(k), self.assertRaises(T.ErrorTuya): T.orden_a_dps(s, {'1': True}, **k)

    def test_ordenes_no_validas(self):
        t = T.Tuya([dev()]); t.ap[0].dps = dict(FOCO)
        for m in ({}, dict(on=1), dict(on='si'), dict(bri=101), dict(bri=True), dict(bri=5.5), dict(color='rojo'), dict(color='#12345')): self.assertFalse(asyncio.run(t.orden(dict(m, id=ID)))[0], m)
        self.assertEqual(asyncio.run(t.orden(dict(id='otro', on=True))), (False, 'ese aparato no existe'))

    def test_al_echo_no_llega_nada_secreto(self):
        t = T.Tuya([dev(f'bf{i:018d}', nombre='ñ' * 90, cuarto='ñ' * 40) for i in range(40)], {}); s = t.estado(); b = E.empaquetar(dict(m='luces', lights=s))
        for a in t.ap: a.dps = dict(FOCO)
        s = t.estado(); b = E.empaquetar(dict(m='luces', lights=s)); self.assertEqual(len(s['items']), T.MAX_ITEMS); self.assertNotIn(K.encode(), b); self.assertTrue(all(len(i['name'].encode()) < 48 and len(i['room'].encode()) < 32 and len(i['id']) < 40 for i in s['items']))

    def test_firma_de_la_nube(self):     # el texto que se firma, a la vista
        import hashlib, hmac
        t = 'IDtok1700000000000GET\n' + hashlib.sha256(b'').hexdigest() + '\n\n/v1.0/x?a=1'; self.assertEqual(T.firma('ID', 'S', 'tok', '1700000000000', 'GET', '/v1.0/x?a=1'), hmac.new(b'S', t.encode(), 'sha256').hexdigest().upper())


class PorElEnlace(unittest.IsolatedAsyncioTestCase):
    """Lo que hace el Echo: recibe la lista, manda una orden y espera el resultado."""
    async def test_ida_y_vuelta(self):
        with tempfile.TemporaryDirectory() as d:
            async with Falso('3.4', K, dict(FOCO)) as f, Casa((dev(), f)) as t:
                await hasta(lambda: t.ap[0].en_linea); e = E.Enlace(Rutas(d).crear(), {}, b'k' * 32, luces=t); sal, r = [], asyncio.StreamReader()
                class W:
                    def write(self, b): sal.append(json.loads(b[4:]))
                    async def drain(self): pass
                tareas = [asyncio.create_task(e._luces(W())), asyncio.create_task(e._escuchar(r, W()))]
                try:
                    await hasta(lambda: sal); self.assertFalse(sal[0]['lights']['items'][0]['on'])
                    r.feed_data(E.empaquetar(dict(m='luz', id=ID, on=True, bri=50, color='#FFD9A0', toque=1))); await hasta(lambda: any(x['m'] == 'luces' and x['lights']['items'][0]['on'] for x in sal)); self.assertEqual(f.ordenes, [{'20': True}])     # solo lo distinto
                    r.feed_data(E.empaquetar(dict(m='luz', n=7, id='nadie', on=True))); await hasta(lambda: any(x['m'] == 'luz_res' for x in sal)); x = next(x for x in sal if x['m'] == 'luz_res'); self.assertEqual((x['n'], x['ok']), (7, False))
                    r.feed_data(E.empaquetar(dict(m='abre_puerta')))
                    with self.assertRaises(E.ErrorEnlace): await asyncio.wait_for(tareas[1], 5)
                finally:
                    for x in tareas: x.cancel()
                    await asyncio.gather(*tareas, return_exceptions=True); e.mem.cerrar()


@unittest.skipIf(os.environ.get('SIN_CREDS'), 'necesita el systemd del usuario')
class ClavesT(unittest.TestCase):
    def test_cifradas(self):
        with tempfile.TemporaryDirectory() as d:
            a = T.Almacen(Rutas(d).crear()); self.assertEqual(a.leer(), []); a.guardar([dev()]); self.assertEqual(a.leer(), [dev()]); self.assertNotIn(K.encode(), a.cred.read_bytes()); self.assertEqual(a.cred.stat().st_mode & 0o777, 0o600); a.borrar(); self.assertFalse(a.hay())


if __name__ == '__main__': unittest.main()
