"""Maneja la ventana real con el puente real e IA SIMULADAS, en un HOME temporal. Uso: prueba_ventana.py CARPETA_CAPTURAS chats|trabajo (se pueden correr a la vez)"""
import os, subprocess, sys, tempfile, time
from pathlib import Path
AQUI = Path(__file__).resolve(); R = AQUI.parents[2]; S = Path(sys.argv[1]); S.mkdir(exist_ok=True); PARTE = sys.argv[2]
H = tempfile.mkdtemp(prefix='armidel-'); os.environ.update(HOME=H, PATH=f"{R/'android/pruebas/ia_simulada'}:{os.environ['PATH']}", QT_QPA_PLATFORM='offscreen', XDG_RUNTIME_DIR=H)
sys.path.insert(0, str(AQUI.parents[1])); import armidel
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Q_ARG, QObject, QtMsgType, qInstallMessageHandler
quejas = []; qInstallMessageHandler(lambda t, c, m: quejas.append(m) if t != QtMsgType.QtDebugMsg else None)
aj = armidel.modelo.Ajustes(armidel.RAIZ/'ventana.json'); armidel.RAIZ.mkdir(parents=True); aj.d.update(puerto=18755 + (PARTE == 'trabajo'), nombre='Dell-prueba', proyectos=[dict(id='demo', ruta=H), dict(id='Rory-Thermal', ruta='')], ofrecido=False); aj.guardar()
for n in ('SuperP', 'PID1', 'OtraCosa', '.oculta'): (Path(H)/'Proyectos'/n).mkdir(parents=True)
(Path(H)/'Proyectos/SuperP/LEEME.md').write_text('# Corto\nEstado: final en 1080p\nclave: abc123456789\n'); (Path(H)/'ESTADO.md').write_text('# Demo\nFalta el informe azul')
app = QApplication([])
try: v, motor = armidel.crear(app)
except SystemExit: print(*quejas, sep='\n'); raise
w = motor.rootObjects()[0]; avisos = []; v.aviso.connect(avisos.append)
def espera(f, s=20):
    fin = time.time() + s
    while not f():
        app.processEvents(); time.sleep(.01)
        if time.time() > fin: raise AssertionError(('tiempo', v.estado, v.detalle, avisos, v.msj.l[-3:]))
def foto(n):
    espera(lambda f=time.time() + .5: time.time() > f); w.grabWindow().save(str(S/(n + '.png')))
paso = lambda *a: print(time.strftime('%X'), *a, flush=True)
hay = lambda clase, n=1: sum(m['clase'] == clase for m in v.msj.l) >= n
def manda(t): v.escribe(t); assert v.envio['puede'], v.envio; assert v.mandar()
try:
    v.arrancar(); espera(lambda: v.estado == 'encendido' and v.chats); v.delante(True); foto('0-importar'); t = w.findChild(QObject, 'traer'); assert t.property('visible') and [p['id'] for p in v.importables()] == ['Super-P', 'Permiso-de-despegue', 'Otra-Cosa'], v.importables(); t.setProperty('visible', False)
    v.importar(['Super-P'], True); espera(lambda: any(c['titulo'] == 'Super P' for c in v.chats)); v.abrir('Super-P', 'both'); assert 'final en 1080p' in v.ficha['texto'] and 'abc123' not in v.ficha['texto'], v.ficha; v.actualizarFicha(); assert 'Enciende' in avisos[-1]; w.setProperty('pagina', 'chats'); w.setProperty('panel', 'contexto'); foto('1b-contexto'); w.setProperty('panel', ''); v.abrir('demo', 'both'); paso('IMPORTAR y contexto sin gastar cuota'); foto('1-inicio')
    from PySide6.QtTest import QTest; from PySide6.QtCore import Qt, QPoint
    def items(o): yield o; yield from (y for x in o.childItems() for y in items(x))
    def pulsa(texto, boton=Qt.LeftButton, en=None):
        """Clic de ratón de verdad sobre lo que se ve."""
        espera(lambda f=time.time() + .4: time.time() > f)
        o = next((o for o in items(en or w.contentItem()) if o.isVisible() and o.property('text') == texto and o.width() > 0 and not o.childItems()), None); assert o, ('no se ve', texto)
        c = o.mapToScene(o.boundingRect().center()); QTest.mouseClick(w, boton, Qt.NoModifier, QPoint(int(c.x()), int(c.y())))
    assert v.anadirProyecto('Borrame', '') == ''; espera(lambda: any(c['titulo'] == 'Borrame' for c in v.chats)); w.setProperty('pagina', 'chats')
    w.metaObject().invokeMethod(w, 'nuevo', Q_ARG('QVariant', 'claude')); pulsa('Sin proyecto'); espera(lambda: v.clave == 'General/claude' and v.chat and v.chat['trabajo']); assert not any(c['proyecto'] == 'General' for c in v.chats); foto('8-suelto'); paso('INDIVIDUAL sin proyecto')
    B = Path.home()/'Proyectos/Borrame'; assert B.is_dir() and v.chats and next(p for p in v.proyectos if p['id'] == 'Borrame')['trabajo']
    v.nucleo.bridge.pc('add_project', 'Charla', None); aj.d['proyectos'].append(dict(id='Charla', ruta='')); espera(lambda: any(c['titulo'] == 'Charla' for c in v.chats)); v.abrir('Charla', 'both'); foto('7-solo-conversan'); pulsa('Dejar que trabajen'); espera(lambda: v.chat['trabajo']); assert (Path.home()/'Proyectos/Charla').is_dir(); paso('DEJAR QUE TRABAJEN con un clic'); v.borrarChat('Charla', 'both', True)
    pulsa('Borrame', Qt.RightButton); foto('6-clic-derecho'); pulsa('Eliminar grupo'); foto('6b-confirmar'); pulsa('Eliminar'); espera(lambda: not any(c['titulo'] == 'Borrame' for c in v.chats)); assert B.is_dir(); paso('CLIC DERECHO y eliminar con el ratón')
    v.abrir('demo', 'both'); v.escribe('hola'); assert not v.envio['puede'] and 'apagada' in v.envio['nota']; paso('IA apagadas: no se envía')
    w.setProperty('pagina', 'ias'); d = w.findChild(QObject, 'cuota'); d.setProperty('ia', 'claude'); d.setProperty('nombre', 'Claude'); d.setProperty('visible', True); foto('2-ias'); d.setProperty('visible', False)
    v.confirmarIa('rory', True); espera(lambda: any('Rory no está en marcha' in x for x in avisos)); assert not v.ias[3]['encendida']      # HOME temporal: aquí no hay núcleo
    import rory; dichos = []; rory.available = lambda: True; rory.run = lambda prompt, home, s, emit, stop, im, role, *_: (dichos.append((__import__('json').loads(prompt)['instruction'], role)), 'Listo, ahí tienes dolphin.')[1]
    for i in armidel.modelo.IAS: v.confirmarIa(i, True)
    espera(lambda: all(i['encendida'] for i in v.ias)); v.abrir('demo', 'both')
    if PARTE == 'chats':
        w.setProperty('pagina', 'ias'); foto('9-ias'); w.setProperty('pagina', 'chats'); w.metaObject().invokeMethod(w, 'nuevo', Q_ARG('QVariant', 'rory')); pulsa('Sin proyecto'); espera(lambda: v.clave == 'General/rory' and v.chat); foto('9b-rory-vacio')
        manda('abre dolphin'); espera(lambda: hay('respuesta')); assert dichos == [('abre dolphin', 'work')] and v.msj.l[-1]['quien'] == 'rory', (dichos, v.msj.l[-1]); foto('9c-rory'); v.abrir('demo', 'both'); assert 'rory' not in v.chat['grupo']; paso('RORY en su chat')
        v.participa('demo', 'rory', True); espera(lambda: 'rory' in v.chat['grupo']); w.setProperty('panel', 'info'); foto('9d-rory-grupo'); w.setProperty('panel', ''); n0 = len(v.msj.l); manda('@rory hola'); espera(lambda: any(m['clase'] == 'respuesta' for m in v.msj.l[n0:])); assert v.msj.l[-1]['quien'] == 'rory'; foto('9e-rory-responde')
        for i in v.chat['grupo'][:-2]: v.participa('demo', i, False)
        espera(lambda: len(v.chat['grupo']) == 2); v.participa('demo', v.chat['grupo'][0], False); assert 'Rory acompaña' in avisos[-1], avisos; v.participa('demo', 'codex', True); espera(lambda: len(v.chat['grupo']) == 3); v.participa('demo', 'rory', False); espera(lambda: v.chat['grupo'] == ['codex', 'claude']); v.borrarChat('demo', 'both', False); espera(lambda: not v.msj.l); paso('RORY en un grupo')
    if PARTE == 'trabajo':
        T = Path.home()/'Taller'; T.mkdir(); assert v.anadirProyecto('Taller', str(T)) == ''; espera(lambda: any(c['titulo'] == 'Taller' for c in v.chats)); v.abrir('Taller', 'both'); assert not v.chat['trabajo']
        v.trabajar('Taller', True); espera(lambda: v.chat['trabajo']); d = w.findChild(QObject, 'permitir'); w.setProperty('pagina', 'proyectos'); d.setProperty('p', next(p for p in v.proyectos if p['id'] == 'Taller')); d.setProperty('visible', True); foto('5c-trabajar'); d.setProperty('visible', False); w.setProperty('pagina', 'chats')
        viva = lambda: next((m for m in reversed(v.msj.l) if m['permiso'] and m['permiso']['viva']), None)
        w.setProperty('pagina', 'proyectos'); assert v.chat['nivel'] == 2; foto('5c2-proyectos'); d = next(o for o in w.findChildren(QObject, 'niveles-Taller')); d.setProperty('visible', True); foto('5c3-niveles'); pulsa('Sin preguntar nada', en=d.property('contentItem')); foto('5c4-nivel5'); assert v.chat['nivel'] == 2; pulsa('Editar archivos', en=d.property('contentItem')); pulsa('Poner nivel 3', en=d.property('contentItem')); assert v.nucleo.args.level['Taller'] == v.chat['nivel'] == 3 and armidel.modelo.Ajustes(armidel.RAIZ/'ventana.json').d['proyectos'][-1]['nivel'] == 3; w.setProperty('pagina', 'chats'); w.setProperty('panel', 'info'); foto('5c5-panel'); w.setProperty('panel', ''); manda('@codex CREA libre'); espera(lambda: hay('respuesta')); assert 'Creé' in v.msj.l[-1]['texto'] and not any(m['permiso'] for m in v.msj.l), v.msj.l[-1]; next(T.glob('codex-*')).unlink(); v.ponerNivel('Taller', 2); espera(lambda: all(i['estado'] == 'ready' for i in v.ias)); paso('EDITAR sin preguntar')
        manda('CREA una nota'); espera(viva); assert viva()['quien'] == 'codex' and not list(T.iterdir()); v.decidir(viva()['permiso']['id'], True); espera(lambda: hay('respuesta', 3)); assert len(list(T.iterdir())) == 1 and 'Reviso lo anterior: Creé' in v.msj.l[-1]['texto'], v.msj.l[-1]; paso('TRABAJO en grupo: una hace, otra revisa')
        f = next(T.iterdir()); c = next(m['cambios'] for m in reversed(v.msj.l) if m['cambios']); assert c['texto'] == 'Ver cambios · 1 archivo', c; pulsa(c['texto']); d = w.findChild(QObject, 'cambios'); espera(lambda: d.property('visible')); pulsa('Cerrar', en=d.property('contentItem')); espera(lambda: not d.property('visible')); d.metaObject().invokeMethod(d, 'muestra', Q_ARG('QVariant', c['tarea'])); foto('5f2-cambios'); y = f.read_bytes(); pulsa('Deshacer cambios', en=d.property('contentItem')); assert not f.exists(), avisos[-1]; espera(lambda: any(m['cambios'] and m['cambios']['hecho'] for m in v.msj.l)); foto('5f3-deshecho'); f.write_bytes(y); paso('COMPARAR y deshacer con el ratón')
        w.setProperty('panel', 'info'); foto('5g-integrantes'); pulsa('Añadir'); espera(lambda: v.chat['grupo'] == ['codex', 'claude', 'antigravity']); foto('5h-tres'); w.setProperty('panel', ''); n0 = len(v.msj.l)
        manda('hola a todas'); espera(lambda: sum(m['clase'] == 'respuesta' for m in v.msj.l[n0:]) == 3); assert v.msj.l[-1]['quien'] == 'antigravity' and 'Reviso' in v.msj.l[-1]['texto']; foto('5i-tres'); paso('TRES en el grupo')
        n0 = len(v.msj.l); manda('ROLES: cada una lo suyo'); espera(lambda: any('Probado' in m['texto'] for m in v.msj.l[n0:])); y = [m for m in v.msj.l[n0:] if m['clase'] == 'respuesta']; assert [m['quien'] for m in y] == ['codex', 'claude', 'antigravity'] and y[0]['texto'].endswith('→ Claude: el diseño') and y[2]['texto'].endswith('codex, claude'), y; assert '&lt;img' in y[1]['rico'] and '<b>Listo:</b>' in y[1]['rico']; foto('5j-relevo'); paso('RELEVO entre las tres')
        manda('@antigravity CREA algo'); espera(viva); assert viva()['quien'] == 'antigravity' and len(list(T.iterdir())) == 1; v.decidir(viva()['permiso']['id'], True); espera(lambda: 'Creé anti-' in v.msj.l[-1]['texto']); f = next(T.glob('anti-*')); f.unlink(); paso('ANTIGRAVITY trabaja con permiso')
        v.confirmarIa('codex', False); espera(lambda: not v.ias[0]['encendida']); v.escribe('sin codex'); assert 'recibirán Claude y Antigravity' in v.envio['nota'], v.envio; n0 = len(v.msj.l); assert v.mandar(); espera(lambda: sum(m['clase'] == 'respuesta' for m in v.msj.l[n0:]) == 2); v.confirmarIa('codex', True); espera(lambda: v.ias[0]['encendida']); v.participa('Taller', 'antigravity', False); assert v.chat['grupo'] == ['codex', 'claude'] or espera(lambda: v.chat['grupo'] == ['codex', 'claude']) is None; paso('SIN UNA siguen las demás'); base = sum(m['clase'] == 'respuesta' for m in v.msj.l)
        manda('@claude haz la ORDEN'); espera(viva); x = viva()['permiso']; assert 'administrador' in x['efecto'] and x['ordenes'] == ['sudo rm -r /tmp/ejemplo']; d = w.findChild(QObject, 'permiso'); d.setProperty('p', x); d.setProperty('visible', True); foto('5d-orden'); d.setProperty('visible', False); v.decidir(x['id'], False); espera(lambda: hay('respuesta', base + 1)); assert v.msj.l[-1]['texto'] == 'No ejecuté la orden.'; foto('5e-taller'); paso('ORDEN rechazada')
        manda('@claude haz los PASOS'); espera(lambda: v.msj.l[-1]['barra']); assert v.msj.l[-1]['pasos'] == []; foto('5e-barra-sin-pasos'); espera(lambda: v.msj.l[-1]['pasos'][:2] == [2, 3]); assert v.msj.l[-1]['desde']; foto('5e-barra'); espera(lambda: v.msj.l[-1]['clase'] == 'respuesta'); assert v.msj.l[-1]['texto'] == 'Terminé los tres pasos.', v.msj.l[-1]; paso('BARRA de avance')
        manda('@claude LENTA'); espera(lambda: v.msj.l[-1]['tarea']); n0 = sum(m['clase'] == 'respuesta' for m in v.msj.l); manda('@codex ¿sigues ahí?'); espera(lambda: hay('respuesta', n0 + 1)); assert v.msj.l[-1]['clase'] == 'curso' and v.msj.l[-1]['quien'] == 'claude'; foto('5e2-a-la-vez'); paso('A LA VEZ: Codex contesta mientras Claude trabaja'); v.borrarChat('Taller', 'both', False); assert 'Detenla' in avisos[-1]; v.detener(v.msj.l[-1]['tarea']); espera(lambda: hay('fallo')); assert v.ias[1]['encendida']; paso('DETENER')
        v.abrir('Taller', 'claude'); espera(lambda: all(i['estado'] == 'ready' for i in v.ias)); manda('solo tu'); espera(lambda: hay('respuesta')); v.borrarChat('Taller', 'claude', True); espera(lambda: not any(c['clave'] == 'Taller/claude' for c in v.chats)); assert v.clave == '' and any(c['clave'] == 'Taller/both' for c in v.chats)
        d = w.findChild(QObject, 'borrado'); [d.setProperty(a, b) for a, b in dict(proyecto='Taller', tipo='both', nombre='Taller', eliminar=True, visible=True).items()]; foto('5f-borrar'); d.setProperty('visible', False); v.borrarChat('Taller', 'both', True); espera(lambda: not any(p['id'] == 'Taller' for p in v.proyectos) and not any(c['proyecto'] == 'Taller' for c in v.chats)); assert len(list(T.iterdir())) == 1; paso('BORRAR sin tocar la carpeta')
    else:
        from PySide6.QtGui import QKeyEvent
        def teclea(t):
            for x in t: [app.sendEvent(w, QKeyEvent(k, 0, Qt.NoModifier, x)) for k in (QKeyEvent.KeyPress, QKeyEvent.KeyRelease)]
        q = w.findChild(QObject, 'campo'); w.setProperty('pagina', 'chats'); w.requestActivate(); q.forceActiveFocus(); nom = lambda: [x['id'] for x in q.property('nombres').toVariant()]
        v.escribe(''); teclea('oye @'); assert nom() == ['codex', 'claude', 'todos'], nom(); foto('3a-arroba'); QTest.keyClick(w, Qt.Key_Down); QTest.keyClick(w, Qt.Key_Return); assert v.borrador == 'oye @claude ' and v.envio['solo'] == 'Claude' and nom() == [], v.borrador
        teclea('y @co'); assert nom() == ['codex']; pulsa('Codex', en=w.findChild(QObject, 'elige')); assert v.borrador == 'oye @claude y @codex ' and v.envio['solo'] == 'Claude y Codex', v.borrador; teclea('a@b @'); assert nom(); QTest.keyClick(w, Qt.Key_Escape); assert not nom(); v.escribe(''); paso('ARROBA: lista, teclado y ratón')
        manda('hola a las dos'); espera(lambda: hay('respuesta', 2)); paso('GRUPO')
        v.escribe('era solo una prueba claude'); assert not v.envio['solo']; v.escribe('hola @antigravity y @claude'); assert not v.envio['puede'] or v.envio['solo'] == 'Antigravity y Claude'; v.escribe('era solo una prueba @claude'); assert v.envio['solo'] == 'Claude'; foto('3-nombrada'); assert v.mandar(); espera(lambda: hay('respuesta', 3)); assert v.msj.l[-1]['quien'] == 'claude'; paso('NOMBRADA')
        manda('DEBATE TERCO: ¿qué opinan?'); espera(lambda: any('Debate congelado' in m.get('texto', '') for m in v.msj.l), 40); espera(lambda: all(i['estado'] == 'ready' for i in v.ias)); foto('3b-debate'); assert v.nucleo.store.one("SELECT status FROM debates")['status'] == 'frozen'; paso('DEBATE congelado'); base = sum(m['clase'] == 'respuesta' for m in v.msj.l)
        img = Path(H)/'foto.png'; subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=640x400', '-frames:v', '1', str(img)], check=True); (Path(H)/'notas.txt').write_text('Presupuesto')
        v.adjuntar([img.as_uri(), (Path(H)/'notas.txt').as_uri()]); espera(lambda: len(v.adjuntos) == 2 and not v.subiendo); foto('4-adjuntos'); manda('@codex mira esto')
        espera(lambda: hay('respuesta', base + 1)); assert 'Recibi 2 archivos y 1 imagenes' in v.msj.l[-1]['texto']; paso('ARCHIVOS')
        import files; k = '11111111-1111-4111-8111-111111111111'; nu = v.nucleo; files.receive(nu.store.files, k, 'Pantalla.png', 'image/png', img.stat().st_size, img.open('rb')); t = nu.store.one("SELECT * FROM tasks WHERE reply LIKE '%Recibi 2%'")
        with nu.bridge.cv, nu.store.db: nu.store.send(t, [(k, 'Pantalla.png', 'image/png', img.stat().st_size)]); nu.store.event(t, 'progress', 'x', 'codex'); nu.bridge.cv.notify_all()
        espera(lambda: v.msj.l[-1]['adjuntos']); assert v.msj.l[-1]['quien'] == 'codex' and v.msj.l[-1]['adjuntos'][0]['mini'] and any(f['nombre'] == 'Pantalla.png' for f in v.chat['archivos']); foto('4b-captura'); paso('CAPTURA en la respuesta')
        aud = Path(H)/'nota.wav'; subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2', str(aud)], check=True)
        v.adjuntar([aud.as_uri()]); espera(lambda: len(v.adjuntos) == 1 and v.adjuntos[0]['tipo'] == 'audio' and not v.subiendo); aid = v.adjuntos[0]['id']; n0 = sum(m['clase'] == 'respuesta' for m in v.msj.l); manda('@codex escucha esto')
        espera(lambda: hay('respuesta', n0 + 1)); assert any(f['id'] == aid and f['tipo'] == 'audio' and not f['mini'] for f in v.chat['archivos']), v.chat['archivos']
        v.reproducirAudio(aid, 'nota.wav'); espera(lambda: v.audio['id'] == aid and v.audio['sonando']); foto('4c-audio'); v.reproducirAudio(aid, 'nota.wav'); espera(lambda: v.audio['id'] == aid and not v.audio['sonando']); v.pararAudio(); assert v.audio['id'] == ''; paso('AUDIO en el chat')
        for si in (False, True):
            antes = set(os.listdir(H)); manda('@claude CREA un archivo'); espera(lambda: v.msj.l[-1]['permiso'] and v.msj.l[-1]['permiso']['viva']); assert set(os.listdir(H)) == antes
            if si: d = w.findChild(QObject, 'permiso'); d.setProperty('p', v.msj.l[-1]['permiso']); d.setProperty('visible', True); foto('5-permiso'); assert d.property('puede') and 290 < d.property('queda') <= 300; d.setProperty('visible', False)
            v.decidir(v.msj.l[-1]['permiso']['id'], si); espera(lambda: not any(m['permiso'] and m['permiso']['viva'] for m in v.msj.l)); assert (set(os.listdir(H)) != antes) == si
        paso('PERMISOS'); assert 'informe azul' in v.ficha['texto']; v.actualizarFicha(); espera(lambda: v.ficha['estado'] == 'writing'); espera(lambda: v.ficha['autor'] == 'Claude' and v.ficha['estado'] == 'ready'); assert v.ficha['texto'].startswith('QUÉ ES') and 'hola a las dos' in v.ficha['texto'], v.ficha; v.fichaSola(False); assert not v.ficha['sola']; v.fichaSola(True); w.setProperty('panel', 'contexto'); foto('5b-contexto'); paso('CONTEXTO actualizado')
        w.setProperty('panel', 'multimedia'); foto('6-multimedia'); w.setProperty('panel', 'historial'); foto('7-historial'); w.setProperty('panel', '')
        v.abrir('Rory-Thermal', 'claude'); manda('en privado'); espera(lambda: hay('respuesta')); v.abrir('demo', 'both'); assert not any(m['texto'] == 'en privado' for m in v.msj.l); paso('INDIVIDUAL aparte')
        assert v.anadirProyecto('Home OS', '') == '' and v.anadirProyecto('Home OS', '') and v.anadirProyecto('ñu', ''); espera(lambda: len(v.proyectos) == 5 and any(c['titulo'] == 'Home OS' for c in v.chats)); w.setProperty('pagina', 'proyectos'); foto('8-proyectos')
        n = v.nucleo; n.args.bind = '192.168.0.1'; v.pedirQr(['demo']); assert v.qr.startswith('data:image/png;base64,iVBOR'); w.setProperty('pagina', 'telefonos')
        with n.bridge.cv: cod = n.store.issue()
        r = n.bridge.dispatch('POST', '/v1/pair', {}, dict(name='Xiaomi', code=cod)); h = {'X-Rory-PC': r['pc'], 'Authorization': 'Bearer ' + r['token']}
        e = n.bridge.dispatch('GET', '/v1/state', h, {}); assert [p['id'] for p in e['projects']] == ['demo'] and any(t['text'] == 'hola a las dos' for t in e['tasks']); espera(lambda: v.telefonos and not v.qr); foto('9-telefonos'); paso('TELÉFONO ve los chats de la PC')
        w.setProperty('pagina', 'chats'); v.delante(False); n.bridge.dispatch('POST', '/v1/tasks', h, dict(id=armidel.uid(), project='demo', agent='codex', text='desde el telefono', conversation=e['projects'][0]['conversation']))
        espera(lambda: any(m['texto'] == 'desde el telefono' for m in v.msj.l) and any(c['nuevas'] for c in v.chats)); foto('10-sin-leer'); v.delante(True); assert not any(c['nuevas'] for c in v.chats if c['clave'] == 'demo/both'); paso('PC ve lo del teléfono')
        assert subprocess.run([sys.executable, str(R/'linux/bridge.py'), 'serve'], capture_output=True, text=True).stderr.startswith('Detén primero'); paso('UN SOLO PUENTE')
        v.apagar(); espera(lambda: v.estado == 'apagado'); v.arrancar(); espera(lambda: v.estado == 'encendido' and v.est and hay('respuesta')); espera(lambda: all(i['encendida'] for i in v.ias)); v.confirmarIa('codex', False); v._recibe(dict(v.est, agents=[dict(a, reason=armidel.bridge.DOUBT + '.' if a['id'] == 'claude' else '') for a in v.est['agents']]), v.resp, v.gente); assert sorted(armidel.modelo.Ajustes(armidel.RAIZ/'ventana.json').d['encendidas']) == ['antigravity', 'rory']
        v.apagar(); espera(lambda: v.estado == 'apagado'); v.arrancar(); espera(lambda: v.estado == 'encendido' and v.est and v.ias[2]['encendida']); assert not v._encendiendo and not v.ias[0]['encendida'] and not v.ias[1]['encendida']; paso('REINICIO: siguen las encendidas; apagada o con dudas de cuota, no')
finally:
    v.cerrar_todo(); print('AVISOS', avisos); print('QUEJAS QML', len(quejas), *dict.fromkeys(quejas), sep='\n')
