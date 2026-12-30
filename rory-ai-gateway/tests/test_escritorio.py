import copy, sys, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R)); sys.dont_write_bytecode = True
from rory_gateway.ajustes import INICIALES, validar
from rory_gateway.escritorio import Escritorio
from rory_gateway.monitor import Monitor


class Entrega(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.t, self.dueno, self.falla, self.env, self.cer = 1000.0, ':1.5', None, [], []
        self.m = Monitor(':memory:', copy.deepcopy(INICIALES['monitor']), lambda *k: ('esperando', 1000.0), reloj=lambda: self.t); self.addCleanup(self.m.cerrar); self.cfg = copy.deepcopy(INICIALES['escritorio'])
        async def bus(*a):
            if 'GetNameOwner' in a:
                if not self.dueno: raise OSError
                return [self.dueno]
            if 'CloseNotification' in a: self.cer.append(a[-1]); return []
            self.env.append(a[8])
            if self.falla: raise self.falla
            return [len(self.env)]
        self.bus = bus; self.e = Escritorio(self.m, self.cfg, lambda: self.t, bus)
    def ev(self, tipo, s='s', **k): self.m.suceso(dict(agente='codex', sesion=s, laptop='dell', tipo=tipo, **k))
    async def pasa(self, n=1):
        for _ in range(n): self.t += 1; self.m.revisar(); await self.e.pasada()

    async def test_una_sola_vez_aunque_falle(self):
        for f in (None, TimeoutError(), OSError()):
            self.falla = f; self.env.clear(); self.t += 10; self.ev('fin'); await self.pasa(6); self.e = Escritorio(self.m, self.cfg, lambda: self.t, self.bus); await self.pasa(6); self.assertEqual(len(self.env), 1)

    async def test_sin_escritorio_espera_y_caduca(self):
        self.dueno = None; self.ev('fin'); await self.pasa(60); self.dueno = ':1.9'; await self.pasa(6); self.assertEqual(len(self.env), 1)
        self.dueno = None; self.t += 10; self.ev('fin', 'b'); await self.pasa(3); self.t += 700; self.dueno = ':1.9'; await self.pasa(6); self.assertEqual(len(self.env), 1)

    async def test_permiso_15_minutos(self):
        self.ev('permiso'); await self.pasa(890); self.assertEqual(self.env, []); await self.pasa(30); self.assertEqual(self.env, ['Codex sigue esperando tu autorización (15 min)'])
        await self.pasa(100); self.assertEqual((len(self.env), self.cer), (1, [])); self.ev('interrupcion'); await self.pasa(); self.assertEqual(self.cer, ['1'])

    async def test_cierra_solo_lo_propio(self):
        self.ev('fin'); await self.pasa(4); self.dueno = ':1.8'; self.ev('turno'); await self.pasa(2); self.assertEqual(self.cer, [])

    async def test_el_nuevo_reemplaza_al_anterior(self):
        self.ev('fin'); await self.pasa(10); self.ev('fallo'); await self.pasa(4); self.assertEqual((len(self.env), self.cer), (2, ['1']))

    def test_ajustes(self):
        for k, v in (('tono_fin', '../../../etc/passwd'), ('tono_fin', '/etc/passwd'), ('volumen', 2), ('segundos', 0)): self.assertRaises(ValueError, validar, k, v, INICIALES['escritorio'][k])
        self.assertEqual(validar('tono_fin', 'freedesktop/complete', ''), 'freedesktop/complete')


if __name__ == '__main__':
    unittest.main()
