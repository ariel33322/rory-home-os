"""Enlace con el Echo: memoria, revisiones, reconexión y lectura del gateway de verdad. Solo loopback y sockets locales."""
import asyncio, json, os, ssl, sys, tempfile, time, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R)); sys.dont_write_bytecode = True
from rory_gateway import enlace_echo as E
from rory_gateway.ajustes import Rutas


def av(i, tipo='fin', t=1000, estado=None, permiso=None, **k):
    return dict(dict(id=i, t=t, laptop='dell', agente='claude', sesion='s', proyecto='web', tipo=tipo, texto='SECRETO', nivel='x', estado=estado or ('pendiente' if permiso else 'informado'), leido=0, permiso=permiso, escritorio=''), **k)


class MemoriaT(unittest.TestCase):
    def setUp(self): self.m = E.Memoria(':memory:'); self.addCleanup(self.m.cerrar)
    def l(self, *a, ses=(), ahora=1100, **k): return list(self.m.lista(a, ses, ahora, **k).values())

    def test_revision_solo_sube_si_cambia(self):
        a = av(1, 'permiso', permiso=5); x = self.l(a)[0]; self.assertEqual(self.l(a)[0]['rev'], x['rev']); a['estado'] = 'resuelto'; y = self.l(a)[0]; self.assertGreater(y['rev'], x['rev']); self.assertEqual((y['id'], y['estado']), (x['id'], 'resuelto'))

    def test_un_permiso_es_un_aviso(self):
        self.assertEqual([x['tipo'] for x in self.l(av(1, 'permiso', permiso=5), av(2, 'permiso_vencido', permiso=5), av(3, 'permiso', permiso=6))], ['permiso', 'permiso_vencido'])

    def test_gateway_recreado_no_confunde_numeros(self):
        a = self.l(av(1))[0]; b = self.l(av(1, t=1050))[0]; self.assertNotEqual(a['id'], b['id'])

    def test_solo_sale_lo_acordado(self):
        x = self.l(av(1, proyecto='/home/Usuario/clientes/acme/'))[0]; self.assertEqual(set(x), {'id', 'rev', 'tipo', 'agente', 'proyecto', 'edad', 'estado', 'leido', 'mostrado'}); self.assertEqual(x['proyecto'], 'acme'); self.assertEqual(self.l(av(1), proyecto=False)[0]['proyecto'], '')

    def test_reposo_y_sesion_que_sigue(self):
        self.assertEqual(self.l(av(1), ahora=1001), []); t = [dict(laptop='dell', agente='claude', sesion='s', estado='trabajando', t=1001)]
        self.assertEqual(self.l(av(1), ses=t, ahora=1001), []); self.assertEqual(self.l(av(1), ahora=1200), [])          # no había terminado: no reaparece después
        self.assertFalse(self.l(av(2, t=1300), ahora=1310)[0]['leido']); t[0]['t'] = 1320; self.assertTrue(self.l(av(2, t=1300), ses=t, ahora=1330)[-1]['leido'])

    def test_limites_de_tamano(self):
        m = [av(i, proyecto='ñ' * 300) for i in range(1, 200)] + [av(i, 'permiso', permiso=i, proyecto='ñ' * 300) for i in range(200, 300)]; x = self.l(*m); self.assertEqual(len(x), E.HISTORIAL + E.PERMISOS); E.empaquetar(dict(m='instantanea', rev=9 ** 9, avisos=x)); self.assertEqual(self.l(av(900, t=1000), ahora=1000 + 90000), [])

    def test_recuerda_mostrado_y_leido(self):
        x = self.l(av(1), av(2)); self.m.mostrado(x[0]['rev']); y = {k['id']: k for k in self.l(av(1), av(2))}; self.assertEqual((y[x[0]['id']]['mostrado'], y[x[1]['id']]['mostrado']), (True, False)); self.m.leidos(99); self.assertTrue(all(k['leido'] for k in self.l(av(1), av(2))))


class Direcciones(unittest.TestCase):
    def test_solo_red_local(self):
        self.assertEqual(E.direccion('192.168.1.5'), ('192.168.1.5', 32650)); self.assertEqual(E.direccion(' 10.0.0.2:99 '), ('10.0.0.2', 99))
        for x in ('8.8.8.8', 'ejemplo.com', '', '192.168.1.5:99999', '0.0.0.0', '::1', 'http://192.168.1.2'):
            with self.subTest(x), self.assertRaises(E.ErrorEnlace): E.direccion(x)
        for x in ('', 'AAAA', 'AAAA-BBBB-CCC0', 'x' * 99):
            with self.subTest(x), self.assertRaises(E.ErrorEnlace): E.psk_registro(x)


class Esperas(unittest.IsolatedAsyncioTestCase):
    async def test_reintento_con_espera_creciente(self):
        with tempfile.TemporaryDirectory() as d:
            rutas, w = Rutas(d).crear(), []
            async def duerme(s):
                w.append(s)
                if len(w) == 9: raise asyncio.CancelledError
            e = E.Enlace(rutas, dict(direccion='127.0.0.1:9', id='0' * 16), b'k' * 32, azar=lambda: .5, dormir=duerme)
            with self.assertRaises(asyncio.CancelledError): await e.seguir()
            self.assertEqual(w, [2, 4, 8, 16, 32, 60, 60, 60, 60])


class GatewayReal(unittest.IsolatedAsyncioTestCase):
    """El Servicio de verdad, sin modificar, leído por su socket."""
    async def test_lee_y_se_entera(self):
        from rory_gateway.servicio import Servicio
        with tempfile.TemporaryDirectory() as d:
            rutas = Rutas(d); s = Servicio(rutas, codex=False); s.monitor.sonda = lambda *k: ('esperando', time.time()); s.ajustes.d['escritorio']['activo'] = False
            listo = asyncio.Event(); t = asyncio.create_task(s.correr(listo.set)); await asyncio.wait_for(listo.wait(), 5)
            m, mem, toca = E.Monitor(rutas.socket), E.Memoria(':memory:'), asyncio.Event(); v = asyncio.create_task(m.seguir(toca.set))
            async def ahora(): return list(mem.lista(*await m.leer(), time.time()).values())
            try:
                await asyncio.wait_for(toca.wait(), 5); toca.clear(); s.monitor.cfg['gracia_permiso_s'] = 0; s.monitor.suceso(dict(agente='claude', sesion='x', laptop=s.laptop, proyecto='web', tipo='permiso', herramienta='Bash', llamada='a')); await asyncio.wait_for(toca.wait(), 5)
                a, = await ahora(); self.assertEqual((a['tipo'], a['estado'], a['proyecto']), ('permiso', 'pendiente', 'web')); self.assertNotIn('Bash', json.dumps(a)); toca.clear()
                s.monitor.suceso(dict(agente='claude', sesion='x', laptop=s.laptop, proyecto='web', tipo='herramienta_fin', llamada='a')); await asyncio.wait_for(toca.wait(), 5); b, = await ahora(); self.assertEqual((b['id'], b['estado']), (a['id'], 'resuelto')); self.assertGreater(b['rev'], a['rev'])
            finally:
                v.cancel(); mem.cerrar(); s.parar(); await asyncio.gather(v, t, return_exceptions=True)


@unittest.skipIf(os.environ.get('SIN_CREDS'), 'necesita el systemd del usuario')
class ClaveT(unittest.TestCase):
    def test_cifrada(self):
        with tempfile.TemporaryDirectory() as d:
            r = Rutas(d).crear(); c = E.ClaveCifrada(r); k = os.urandom(32).hex().encode(); self.assertIsNone(c.leer()); c.guardar(k); self.assertEqual(c.leer(), k); self.assertNotIn(k, c.ruta.read_bytes()); self.assertEqual(c.ruta.stat().st_mode & 0o777, 0o600); c.borrar(); self.assertIsNone(c.leer())


if __name__ == '__main__': unittest.main()
