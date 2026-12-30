import importlib.machinery, importlib.util, json, os, sys, tempfile, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R)); sys.dont_write_bytecode = True
from rory_gateway.ajustes import INICIALES
from rory_gateway.monitor import Monitor
from rory_gateway.sondas import SondaClaude, id_sesion
import copy
l = importlib.machinery.SourceFileLoader('hook', str(R / 'bin/rory-agente-evento'))
hook = importlib.util.module_from_spec(importlib.util.spec_from_loader('hook', l)); l.exec_module(hook)


class Permisos(unittest.TestCase):
    def setUp(self):
        self.t, self.est, self.sal = 1000.0, None, []
        self.m = Monitor(':memory:', copy.deepcopy(INICIALES['monitor']), lambda *k: self.est, self.sal.append, lambda: self.t)
        self.addCleanup(self.m.cerrar)

    def ev(self, tipo, agente='claude', **k): self.m.suceso(dict(agente=agente, sesion='s', laptop='dell', proyecto='web', tipo=tipo, **k))
    def pasa(self, s, est='igual'):
        if est != 'igual': self.est = est
        for _ in range(int(s)):
            self.t += 1; self.m.revisar()
    def nuevos(self): return [a['tipo'] for a in self.sal if a['cambio'] == 'nuevo']
    def estado(self): return self.m.db.execute('SELECT estado FROM permisos').fetchall()[0][0]

    def test_pendiente_de_verdad_avisa_una_vez(self):
        self.ev('permiso', herramienta='Bash', llamada='a'); self.pasa(890, ('esperando', 1000.1))
        self.assertEqual(self.nuevos(), ['permiso'])
        self.pasa(500)
        self.assertEqual(self.nuevos(), ['permiso', 'permiso_vencido'])
        self.assertIn('15 min', self.sal[-1]['texto']); self.assertEqual(self.sal[-1]['nivel'], 'alta')
        self.pasa(1, ('ocupada', None))
        self.assertEqual(self.estado(), 'resuelto_tarde')
        self.assertEqual({a['estado'] for a in self.m.avisos()}, {'resuelto'})

    def test_aprobado_con_comando_largo_no_avisa(self):
        self.ev('permiso', llamada='a'); self.pasa(5, ('esperando', 1000.1)); self.pasa(3000, ('ocupada', 1005))
        self.assertEqual(self.nuevos(), ['permiso']); self.assertEqual(self.estado(), 'resuelto')

    def test_respuesta_rapida_no_molesta(self):
        self.ev('permiso', llamada='a'); self.pasa(1, ('esperando', 1000.1)); self.ev('herramienta_fin', llamada='a'); self.pasa(1000)
        self.assertEqual(self.nuevos(), [])

    def test_negado_y_otros_cierres(self):
        for tipo in ('interrupcion', 'fin', 'fallo', 'turno', 'cierre'):
            with self.subTest(tipo):
                self.ev('permiso', llamada=tipo); self.t += 1; self.ev(tipo); self.assertEqual(self.m.abiertos(), [])

    def test_otra_herramienta_no_lo_cierra(self):
        self.ev('permiso', llamada='a'); self.ev('herramienta_fin', llamada='b'); self.assertEqual(len(self.m.abiertos()), 1)

    def test_el_retraso_del_estado_no_lo_descarta(self):
        self.ev('permiso', llamada='a'); self.pasa(1, ('ocupada', 999)); self.assertEqual(len(self.m.abiertos()), 1)

    def test_cierre_forzado(self):
        self.ev('permiso', llamada='a'); self.pasa(5, ('esperando', 1000)); self.pasa(1000, ('muerta', None))
        self.assertNotIn('permiso_vencido', self.nuevos())

    def test_segunda_solicitud_descarta_la_primera(self):
        self.ev('permiso', llamada='a'); self.pasa(60, ('esperando', 1000.1)); self.ev('permiso', llamada='b'); self.pasa(850, ('esperando', 1060.1))
        self.assertNotIn('permiso_vencido', self.nuevos()); self.assertEqual([p['llamada'] for p in self.m.abiertos()], ['b'])
        self.pasa(60); self.assertEqual(self.nuevos().count('permiso_vencido'), 1)

    def test_sin_confirmacion_es_aviso_bajo(self):
        self.ev('permiso', 'gemini'); self.pasa(1000)
        self.assertEqual(self.nuevos(), ['permiso', 'permiso_incierto']); self.assertEqual(self.sal[-1]['nivel'], 'baja')

    def test_inactividad_no_es_permiso(self):
        self.ev('inicio'); self.ev('turno'); self.pasa(5000, ('ocupada', 1)); self.pasa(5000, ('libre', 1)); self.assertEqual(self.nuevos(), [])

    def test_dos_vias_un_permiso_y_un_aviso(self):
        self.ev('permiso', 'codex'); self.ev('permiso', 'codex', herramienta='Bash', llamada='x'); self.assertEqual(len(self.m.abiertos()), 1)
        self.ev('fin', 'codex'); self.ev('fin', 'codex'); self.assertEqual(self.nuevos(), ['fin'])

    def test_espera_configurable_y_avisos_apagados(self):
        self.m.cfg['espera_permiso_s'] = 60; self.m.cfg['avisos']['permiso'] = False
        self.ev('permiso', llamada='a'); self.pasa(61, ('esperando', 1000)); self.assertEqual(self.nuevos(), ['permiso_vencido'])

    def test_reinicio_conserva_pendientes(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); r = Path(d.name) / 'm.db'; cfg = INICIALES['monitor']
        m = Monitor(r, cfg, lambda *k: None, reloj=lambda: 1000.0); m.suceso(dict(agente='claude', sesion='s', tipo='permiso', llamada='a')); m.cerrar()
        sal = []; m = Monitor(r, cfg, lambda *k: ('esperando', 1000), sal.append, lambda: 1901.0); m.revisar()
        self.assertEqual([a['tipo'] for a in sal], ['permiso', 'permiso_vencido']); m.cerrar()

    def test_tarea_no_es_respuesta(self):
        def turno(usos, seg, agente='claude', **k):
            self.sal.clear(); self.ev('turno', agente); self.t += seg
            for _ in range(usos): self.ev('herramienta_fin', agente)
            self.ev('fin', agente, **k); self.t += 10; return self.nuevos()
        self.assertEqual(turno(2, 60), ['fin']); self.assertEqual(turno(2, 60, pregunta=True), ['pregunta']); self.assertEqual(self.m.sesiones['dell', 'claude', 's']['estado'], 'espera tu respuesta')
        self.assertEqual(turno(0, 60), []); self.assertEqual(turno(1, 5), []); self.assertEqual(turno(0, 5, pregunta=True), []); self.assertEqual(self.m.sesiones['dell', 'claude', 's']['estado'], 'espera instrucciones')
        self.assertEqual(turno(0, 60, 'codex', duracion=4), []); self.assertEqual(turno(0, 1, 'codex', duracion=40), ['fin'])

    def test_trabajo_en_segundo_plano_cuenta_desde_el_principio(self):
        self.ev('turno'); self.ev('herramienta_fin'); self.t += 14; self.ev('turno'); self.t += 14; self.ev('fin'); self.assertEqual(self.nuevos(), ['fin'])

    def test_base_de_datos_anterior(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d) / 'm.db'; m = Monitor(r, INICIALES['monitor'], lambda *k: None); m.db.execute('ALTER TABLE avisos DROP COLUMN escritorio')
            m.db.execute("INSERT INTO avisos(t,laptop,agente,sesion,proyecto,tipo,texto,nivel,estado) VALUES(1,'d','claude','s','w','fin','x','normal','informado')"); m.cerrar()
            m = Monitor(r, INICIALES['monitor'], lambda *k: None); self.assertEqual(m.avisos()[0]['escritorio'], 'omitido'); m.cerrar()

    def test_suceso_malo(self):
        for e in ({}, dict(agente='otro', sesion='s', tipo='fin'), dict(agente='claude', sesion='s', tipo='rm')):
            self.assertRaises(ValueError, self.m.suceso, e)


class Hook(unittest.TestCase):
    base = dict(session_id='abc', cwd='/home/x/web')
    def c(self, e, agente='claude', **k): return hook.convertir(agente, dict(self.base, hook_event_name=e, **k))

    def test_privacidad(self):
        s = json.dumps([self.c('PermissionRequest', tool_name='Bash', tool_input=dict(command='SECRETO')), self.c('UserPromptSubmit', prompt='SECRETO'),
                        self.c('Stop', last_assistant_message='SECRETO'), self.c('StopFailure', error='server_error', last_assistant_message='SECRETO')])
        self.assertNotIn('SECRETO', s); self.assertNotIn('/home', s); self.assertNotIn('abc"', s)

    def test_tipos(self):
        self.assertEqual(self.c('StopFailure', error='rate_limit')['tipo'], 'limite')
        self.assertEqual(self.c('StopFailure', error='server_error')['tipo'], 'fallo')
        self.assertEqual(self.c('Stop', background_tasks=[1])['tipo'], 'turno')
        for t, b in (('Listo.', False), ('¿Sigo?', True), ('**¿Me autorizas?**\n', True), ('¿Qué hice? Esto.', False), (None, False)): self.assertIs(self.c('Stop', last_assistant_message=t)['pregunta'], b)
        self.assertIsNone(self.c('Stop', agent_id='x')); self.assertIsNone(self.c('Notification', notification_type='idle_prompt'))
        self.assertEqual(self.c('Notification', 'gemini', notification_type='ToolPermission')['tipo'], 'permiso')
        k = dict(tool_name='Bash', tool_input=dict(command='ls'))
        self.assertEqual(self.c('PermissionRequest', **k)['llamada'], self.c('PostToolUse', **k)['llamada'])
        self.assertEqual(self.c('Stop')['sesion'], id_sesion('claude', 'abc'))


class Sonda(unittest.TestCase):
    def test_estados(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, 'sessions'); p.mkdir(); s, i = SondaClaude(p), id_sesion('claude', 'x')
            ini = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19]
            def pon(**k): (p / '1.json').write_text(json.dumps(dict(dict(sessionId='x', pid=os.getpid(), procStart=ini, status='waiting', statusUpdatedAt=5000), **k)))
            self.assertIsNone(SondaClaude(p / 'no')(i)); self.assertEqual(s(i)[0], 'muerta'); pon(); self.assertEqual(s(id_sesion('claude', 'otra'))[0], 'muerta'); self.assertEqual(s(i), ('esperando', 5.0))
            pon(procStart='1'); self.assertEqual(s(i)[0], 'muerta')
            pon(status='futuro'); self.assertIsNone(s(i)); (p / '1.json').write_text('{'); self.assertIsNone(s(i))


if __name__ == '__main__':
    unittest.main()
