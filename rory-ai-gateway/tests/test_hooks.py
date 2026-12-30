import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
R = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R)); sys.dont_write_bytecode = True
from rory_gateway import hooks_claude as H
from rory_gateway.ajustes import INICIALES, Rutas
from rory_gateway.monitor import Monitor


class Hooks(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.d = Path(d.name)
        t = self.d / 'p.json'; t.write_text(H.PLANTILLA.read_text().replace('$HOME/rory-home/rory-ai-gateway', str(R)))
        p = mock.patch.object(H, 'PLANTILLA', t); p.start(); self.addCleanup(p.stop)
        self.s = self.d / 'settings.json'; self.rutas = Rutas(self.d / 'r').crear(); self.h = H.HooksClaude(self.rutas, self.s)
    def pon(self, d): self.s.write_text(d if isinstance(d, str) else json.dumps(d)); self.s.chmod(0o600)

    def test_ida_y_vuelta_exacta(self):
        for txt in ('{\n "statusLine": {"command": "x"},\n\t"theme":"dark"}', '{"permissions":{"allow":["Bash(ls:*)"]},"hooks":{"Stop":[{"hooks":[{"type":"command","command":"mio"}]}],"Vacio":[]}}\n'):
            self.pon(txt); self.h.instalar(); n = json.loads(self.s.read_text()); o = json.loads(txt)
            self.assertEqual({k: v for k, v in n.items() if k != 'hooks'}, {k: v for k, v in o.items() if k != 'hooks'}); self.assertEqual(self.h._sin(n), o)
            self.assertEqual(self.s.stat().st_mode & 0o777, 0o600); self.assertRaises(ValueError, self.h.instalar)
            self.assertTrue(self.h.quitar()); self.assertEqual(self.s.read_text(), txt); self.assertFalse(self.h.quitar())

    def test_conserva_cambios_posteriores(self):
        self.pon({'theme': 'dark'}); self.h.instalar(); n = json.loads(self.s.read_text()); n['theme'] = 'light'; n['hooks']['Stop'].append({'hooks': [{'type': 'command', 'command': 'mio'}]}); self.pon(n)
        self.h.quitar(); self.assertEqual(json.loads(self.s.read_text()), {'theme': 'light', 'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'mio'}]}]}})

    def test_hook_defectuoso_se_retira_solo(self):
        for malo in ('echo hola', 'exit 2', 'echo x >&2', 'sleep 9'):
            with self.subTest(malo):
                t = self.d / 'm.json'; t.write_text(json.dumps({'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': malo + ' # rory-agente-evento'}]}]}}))
                self.pon('{"a":1}')
                with mock.patch.object(H, 'PLANTILLA', t), mock.patch.object(H, 'LIMITE', .5): self.assertRaises(ValueError, self.h.instalar)
                self.assertEqual(self.s.read_text(), '{"a":1}')

    def test_json_roto_no_se_toca(self):
        self.pon('{roto'); self.assertRaises(ValueError, self.h.instalar); self.assertEqual(self.s.read_text(), '{roto')


class Vigilancia(unittest.IsolatedAsyncioTestCase):
    async def test_retira_tras_tres_fallos(self):
        import asyncio
        from rory_gateway import servicio as S
        with tempfile.TemporaryDirectory() as d:
            sv = S.Servicio(Rutas(d), codex=False); h = mock.Mock(); h.instalados.return_value = True; h.comprobar.return_value = 'mal'; h.quitar.side_effect = lambda: fin.set(); fin = asyncio.Event()
            dormir, real = [], asyncio.sleep
            async def rapido(s): dormir.append(s); await real(0)
            with mock.patch.object(S, 'HooksClaude', return_value=h), mock.patch.object(S.asyncio, 'sleep', rapido), self.assertLogs('rory.servicio'):
                t = asyncio.create_task(sv._vigilar_hooks()); await asyncio.wait_for(fin.wait(), 5); t.cancel(); await asyncio.gather(t, return_exceptions=True)
            self.assertEqual(h.comprobar.call_count, 3); self.assertEqual(dormir[:2], [10, 10]); sv.chats.cerrar(); sv.monitor.cerrar()


class Reinicio(unittest.TestCase):
    def test_sin_duplicados(self):
        with tempfile.TemporaryDirectory() as d:
            t, sal, est = [1000.0], [], [('esperando', 1000.0)]
            def abre(): return Monitor(Path(d) / 'm.db', INICIALES['monitor'], lambda *k: est[0], sal.append, lambda: t[0])
            m = abre(); m.suceso(dict(agente='codex', sesion='s', tipo='permiso'))
            for paso in (4, 10, 900, 10, 10):      # reinicio después de cada paso; Codex vuelve a declarar el permiso al conectar
                t[0] += paso; m.revisar(); m.cerrar(); m = abre(); m.suceso(dict(agente='codex', sesion='s', tipo='permiso')); m.revisar()
            self.assertEqual([a['tipo'] for a in sal], ['permiso', 'permiso_vencido'])
            est[0] = ('libre', None); t[0] += 1; m.revisar(); m.cerrar(); m = abre(); m.revisar(); self.assertEqual(m.abiertos(), []); self.assertEqual({a['estado'] for a in m.avisos()}, {'resuelto'}); m.cerrar()

    def test_resuelto_con_el_servicio_apagado(self):
        with tempfile.TemporaryDirectory() as d:
            t, sal, est = [1000.0], [], [None]
            def abre(): return Monitor(Path(d) / 'm.db', INICIALES['monitor'], lambda *k: est[0], sal.append, lambda: t[0])
            m = abre(); m.suceso(dict(agente='codex', sesion='s', tipo='permiso')); m.cerrar(); t[0] = 3000.0; m = abre(); m.revisar(); t[0] += 5; m.revisar()
            self.assertEqual(sal, []); est[0] = ('libre', 2000.0); m.revisar(); self.assertEqual((sal, m.abiertos()), ([], [])); m.cerrar()


if __name__ == '__main__':
    unittest.main()
