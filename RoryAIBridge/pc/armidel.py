#!/usr/bin/env python3
"""Armidel para la PC. Contiene el puente de linux/: mientras está abierta, el teléfono se conecta a ella y los dos ven los mismos chats."""
import argparse, base64, fcntl, io, json, mimetypes, os, re, shutil, socket, subprocess, sys, threading, time
from pathlib import Path
from urllib.parse import urlencode

AQUI = Path(__file__).resolve().parent
sys.path[:0] = [str(AQUI), str(AQUI.parent/'linux')]
from PySide6.QtCore import Property, QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
import agents, bridge, files, modelo, native, proyectos as hallados
from store import Error, Store, uid

RAIZ = Path.home()/'.local/state/rory-ai-bridge'


def ip_local():
    """La dirección de esta PC en la red. connect en UDP no envía nada."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(('192.168.255.255', 1))
            ip = s.getsockname()[0]
            return ip if bridge.private(ip) else '127.0.0.1'
        except OSError: return '127.0.0.1'


def nivel(p):
    """Nivel de permisos guardado. Hasta la 0.15 solo existía «Editar sin preguntar», que es el 3."""
    n = p.get('nivel')
    return n if type(n) is int and 1 <= n <= 5 else 3 if p.get('libre') else native.LEVEL


class Ocupado(Exception):
    """Otro puente tiene el candado."""


class Nucleo:
    """El puente en marcha: candado, red y cola. Las IA empiezan apagadas; la ventana vuelve a encender las que se dejaron encendidas."""
    def __init__(self, aj, olvida=lambda p: None, creado=lambda p, r: None):
        RAIZ.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.candado = (RAIZ/'lock').open('a')
        try: fcntl.flock(self.candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: self.candado.close(); raise Ocupado from None
        self.store = None
        try:
            (RAIZ/'codex').mkdir(exist_ok=True, mode=0o700)
            contexto, self.pin = bridge.tls(RAIZ)
            self.store = Store(RAIZ/'bridge.sqlite')
            args = bridge.options(['serve'])
            limite = lambda k, a, b, n: max(a, min(b, aj[k])) if type(aj.get(k)) is int else n
            args.debate_turns, args.debate_seconds = limite('debate_mensajes', 2, 30, bridge.MAX_DEBATE_TURNS), limite('debate_segundos', 30, 3600, bridge.MAX_DEBATE_SECONDS)
            args.copy_days = limite('purga_copias_dias', 0, 3650, 30)
            args.file_days = limite('purga_archivos_dias', 0, 3650, 90)
            args.copy_mb = limite('purga_copias_mb', 0, 102400, 2048)
            args.file_mb = limite('purga_archivos_mb', 0, 102400, 1536)
            args.name, args.bind, args.port, args.project, args.paths = aj['nombre'][:60], ip_local(), aj['puerto'], [], {}
            for p in aj['proyectos']:
                args.project.append(p['id'])
                if p['ruta'] and bridge.usable(p['ruta']):
                    args.paths[p['id']] = Path(p['ruta'])
                    if p.get('trabajo') and native.allowed(p['ruta']):
                        args.work.add(p['id'])
                        args.level[p['id']] = nivel(p)
            self.bridge = bridge.Bridge(self.store, RAIZ)
            self.servidor = bridge.Server((args.bind, args.port), self.bridge, contexto)
            self.store.forget, self.store.created = olvida, creado
            self.store.configure(args, dict.fromkeys(modelo.IAS, False))
        except BaseException:
            if self.store: self.store.db.close()
            self.candado.close()
            raise
        self.args = args
        self.url = f'https://{args.bind}:{args.port}'
        self.hilos = [*self.bridge.workers(), threading.Thread(target=self.servidor.serve_forever)]
        for h in self.hilos: h.start()

    def cerrar(self):
        self.servidor.shutdown()
        with self.bridge.cv:
            self.store.stopping = True
            self.bridge.cv.notify_all()
        for h in self.hilos: h.join()
        self.servidor.server_close()      # espera a los teléfonos que estuvieran consultando
        self.store.db.close()
        self.candado.close()


class Mensajes(QAbstractListModel):
    """Lista de mensajes que solo toca lo que cambió, para no mover la lectura."""
    def __init__(self, padre): super().__init__(padre); self.l = []
    def rowCount(self, _=QModelIndex()): return len(self.l)
    def data(self, i, rol): return self.l[i.row()] if i.isValid() else None
    def roleNames(self): return {Qt.UserRole + 1: QByteArray(b'm')}

    def poner(self, nueva):
        n = 0
        while n < min(len(nueva), len(self.l)) and nueva[n]['id'] == self.l[n]['id']: n += 1
        for i in range(n):
            if nueva[i] != self.l[i]: self.l[i] = nueva[i]; self.dataChanged.emit(self.index(i), self.index(i))
        if n < len(self.l): self.beginRemoveRows(QModelIndex(), n, len(self.l) - 1); del self.l[n:]; self.endRemoveRows()
        if n < len(nueva): self.beginInsertRows(QModelIndex(), n, len(nueva) - 1); self.l += nueva[n:]; self.endInsertRows()


class Ventana(QObject):
    cambia = Signal()
    cambiaBorrador = Signal()
    cambiaQr = Signal()
    cambiaFicha = Signal()
    cambiaAudio = Signal()
    ofrecerImportar = Signal()
    aviso = Signal(str)
    mostrar = Signal()
    salir = Signal()
    abrirChatPedido = Signal()
    _llega = Signal(object, object, object)
    _hecho = Signal(object)

    def __init__(self):
        super().__init__()
        self.aj = modelo.Ajustes(RAIZ/'ventana.json')
        self.nucleo = None
        self.est, self.resp, self.gente, self.partes = None, {}, [], {}
        self._estado, self._detalle, self._clave = 'apagado', '', ''
        self._chats, self._adj, self._subiendo, self._encendiendo = [], [], 0, []
        self._qr, self._qr_hasta = '', 0
        self._ficha, self._compartido = {}, ''
        self._espacio = dict(copias='—', archivos='—')
        self._repro = self._salida_audio = None
        self._audio_id = self._audio_nombre = ''
        self._audio_sonando = False
        self._audio_pos = self._audio_dur = 0
        self.activa = False      # la ventana está delante
        self.avisados = None
        self.msj = Mensajes(self)
        self._llega.connect(self._recibe)
        self._hecho.connect(lambda f: f())
        self.reintento = QTimer(self, interval=3000, timeout=self.arrancar)
        self.pulso = QTimer(self, interval=1000, timeout=self._segundo)
        self.pulso.start()

    # ---- encender y apagar ----

    def _fondo(self, f, luego=lambda r, e: None):
        def h():
            r = e = None
            try: r = f()
            except Exception as x: e = x
            self._hecho.emit(lambda: luego(r, e))
        threading.Thread(target=h, daemon=True).start()

    @Slot()
    def arrancar(self):
        if self.nucleo or self._estado in ('arrancando', 'cerrando'): return
        if self._estado != 'ocupado': self._pon('arrancando', 'Preparando el puente…')
        if self.aj.nuevo: self._primera_vez()
        def luego(n, e):
            if e is None:
                self.reintento.stop()
                self.nucleo = n
                for x in self.est['agents'] if self.est else (): x.update(status='disabled', reason='')      # hasta que llegue el estado nuevo
                self._pon('encendido', n.url)
                threading.Thread(target=self._vigila, args=(n,), daemon=True).start()
                for ia in list(self.aj.d['encendidas']): self.confirmarIa(ia, True)
            elif isinstance(e, Ocupado):
                self._pon('ocupado', 'El puente ya está abierto en una terminal. Ciérralo allí con Ctrl+C y esta ventana tomará su lugar sola.')
                self.reintento.start()
            else:
                self.reintento.stop()
                self._pon('error', 'El puerto está ocupado por otro programa.' if isinstance(e, OSError) else 'No se pudo iniciar el puente: ' + str(e))
        self._fondo(lambda: Nucleo(self.aj.d, lambda p: self._hecho.emit(lambda: self._olvida(p)), lambda p, r: self._hecho.emit(lambda: self._creado(p, r))), luego)

    def _primera_vez(self):
        """Los proyectos que ya usaba el teléfono siguen ahí, como chats de texto hasta que se elija su carpeta."""
        self.aj.nuevo = False
        if (RAIZ/'bridge.sqlite').exists() and not self.aj.d['proyectos']:
            import sqlite3
            with sqlite3.connect(f'file:{RAIZ}/bridge.sqlite?mode=ro', uri=True) as d:
                self.aj.d['proyectos'] = [dict(id=r[0], ruta='') for r in d.execute('SELECT id FROM context')][:16]
        self.aj.guardar()

    @Slot()
    def apagar(self):
        n, self.nucleo = self.nucleo, None
        self.reintento.stop()
        if not n: self._pon('apagado', ''); return
        self._pon('cerrando', 'Cerrando el puente…')
        self._fondo(n.cerrar, lambda r, e: self._pon('apagado', ''))

    def cerrar_todo(self):
        self.pararAudio()
        self.aj.guardar()
        n, self.nucleo = self.nucleo, None
        if n: n.cerrar()

    def _pon(self, e, d): self._estado, self._detalle = e, d; self.cambia.emit()

    def _vigila(self, n):
        """Espera cambios en el puente y los pasa a la ventana sin reconstruir state() cuando no cambió nada."""
        antes = None
        while not n.store.stopping:
            try:
                with n.bridge.cv:
                    if n.store.stopping: return
                    yo = n.bridge.pc('me', self.aj.d['telefono'])
                    marca = n.bridge.pc('stamp', yo)
                    if marca != antes:
                        antes = marca
                        seq = marca[1]
                        e = n.bridge.pc('state', yo, seq or 0)
                        gente = n.bridge.pc('people')
                        self._llega.emit(e, n.bridge.pc('replied', yo), gente)
                    n.bridge.cv.wait(.5)
            except Exception as x:
                if not n.store.stopping: self._hecho.emit(lambda x=x: self._pon('error', 'El puente dejó de responder: ' + str(x)))
                return

    def _recibe(self, e, resp, gente):
        if not self.nucleo: return
        self.est, self.resp, self.gente = e, resp, gente
        for a in e['agents']:      # con dudas sobre la cuota no se vuelve a encender sola: hay que confirmarla otra vez
            if (a['reason'] or '').startswith(bridge.DOUBT): self._recuerda(a['id'], False)
        if 'iniciado' not in self.aj.d:      # al estrenar la ventana, lo anterior cuenta como leído
            self.aj.d['iniciado'] = True
            self.aj.d['leidos'] = {c['clave']: c['seq'] for c in modelo.chats(e, modelo.repartir(e), resp, {})}
        self._avisa()
        self._repinta()
        if not self.aj.d.get('ofrecido'):      # una sola vez, al estrenar esta función
            self.aj.d['ofrecido'] = True; self.aj.guardar()
            if self.importables(): self.ofrecerImportar.emit()

    def _repinta(self):
        e = self.est
        if not e: return
        self.partes = modelo.repartir(e)
        c = self._actual()
        if c and self.activa: self._lee(c)
        self._chats = modelo.chats(e, self.partes, self.resp, self.aj.d['leidos'])
        self.msj.poner(modelo.mensajes(e, self.partes.get((c['proyecto'], c['tipo']), []), c['tipo'], self.resp, RAIZ/'files') if c else [])
        self._pide_ficha()
        self.cambia.emit()

    def _lee(self, c):
        seq = max((t['replySeq'] or 0 for t in self.partes.get((c['proyecto'], c['tipo']), [])), default=0)
        if self.aj.d['leidos'].get(self._clave, 0) < seq: self.aj.d['leidos'][self._clave] = seq; self.aj.guardar()

    def _avisa(self):
        """Avisa de respuestas y permisos nuevos cuando la ventana no está delante. Al abrir no repite lo antiguo."""
        ahora = {t['id']: t for t in self.est['tasks'] if t['reply']} | {a['id']: a for a in self.est['approvals'] if modelo.viva(a)}
        if self.avisados is not None and not self.activa:
            for k in ahora.keys() - self.avisados:
                x = ahora[k]
                if 'detail' in x: self.notifica(modelo.ia(x['agent']) + ' pide tu autorización', x['detail']['summary'])
                elif x['status'] == 'completed': self.notifica(modelo.ia(x['agent']) + ' · ' + modelo.nombre(x['project']), x['reply'][:180])
        self.avisados = set(ahora)

    def notifica(self, titulo, texto):
        if getattr(self, 'bandeja', None): self.bandeja.showMessage(titulo, texto, QIcon(str(AQUI/'recursos/logo.png')))

    def _segundo(self):
        if self._qr:
            if time.time() > self._qr_hasta or self.nucleo and self.nucleo.store.code is None: self._cierra_qr()
            else: self.cambiaQr.emit()

    def _haz(self, accion, *args):
        """Operación de la persona sobre el puente. Devuelve False y avisa si no procede."""
        if not self.nucleo: self.aviso.emit('El puente está apagado'); return False
        try: self.nucleo.bridge.pc(accion, *args); return True
        except Error as e: self.aviso.emit(e.message); return False

    # ---- IA ----

    def _recuerda(self, ia, si):
        l = self.aj.d['encendidas']
        if si != (ia in l): l.append(ia) if si else l.remove(ia); self.aj.guardar()

    @Slot(str, bool)
    def confirmarIa(self, ia, si):
        """si solo llega tras confirmar en pantalla que la cuenta no tiene pagos adicionales. Queda encendida en los próximos arranques hasta que se apague."""
        n = self.nucleo
        if not n or ia not in modelo.IAS: return
        if not si:
            self._recuerda(ia, False)
            with n.bridge.cv:
                n.args.agent = [a for a in n.args.agent if a != ia]
                n.store.ready[ia] = False
                n.store.reasons.pop(ia, None); n.store.resume.pop(ia, None)
                n.bridge.cv.notify_all()
            return
        if ia in self._encendiendo: return
        self._encendiendo.append(ia); self.cambia.emit()
        def luego(hay, e):
            self._encendiendo.remove(ia)
            if hay and self.nucleo is n:
                self._recuerda(ia, True)
                with n.bridge.cv:
                    if ia not in n.args.agent: n.args.agent.append(ia)
                    n.store.ready[ia] = True
                    n.store.reasons.pop(ia, None); n.store.resume.pop(ia, None)
                    n.bridge.cv.notify_all()
                if ia == 'antigravity':
                    self._fondo(lambda: agents.quota(ia, RAIZ/'codex'), lambda q, _: q and self.nucleo is n and n.bridge.pc('set_quota', ia, q))
            elif not hay and ia == 'rory': self.aviso.emit('Rory no está en marcha, o le falta reiniciarse para tener manos')
            elif not hay: self.aviso.emit(modelo.ia(ia) + ' no tiene una sesión de suscripción iniciada en esta PC')
            self.cambia.emit()
        self._fondo(lambda: agents.available(ia, RAIZ/'codex'), luego)

    # ---- chats ----

    def _actual(self):
        if not self._clave or not self.est: return None
        p, tipo = self._clave.rsplit('/', 1)
        return dict(proyecto=p, tipo=tipo) if any(x['id'] == p for x in self.est['projects']) else None

    @Slot(str, str)
    def abrir(self, proyecto, tipo):
        self.pararAudio()
        self._clave, self._adj = proyecto + '/' + tipo, []
        self._ficha = {}; self.cambiaFicha.emit()
        self.msj.poner([])
        self._repinta(); self.cambiaBorrador.emit(); self.abrirChatPedido.emit()
        if self._compartido and self._actual(): f, self._compartido = self._compartido, ''; self.adjuntar([QUrl.fromLocalFile(f).toString()])

    def compartir(self, ruta):
        """Otra aplicación Rory deja un archivo: se adjunta al chat que abra el usuario. Enviarlo sigue siendo cosa suya."""
        self.mostrar.emit()
        if not Path(ruta).is_file(): return
        self._compartido = ruta; self.aviso.emit(f'Elige un chat para adjuntar {Path(ruta).name}')

    @Slot(bool)
    def delante(self, si):
        self.activa = si
        if si: self._repinta()

    @Slot(str)
    def escribe(self, t):
        if not self._clave: return
        self.aj.d['borradores'][self._clave] = t
        self.cambiaBorrador.emit()

    def _dirigido(self):
        c = self._actual()
        if not c or c['tipo'] != 'both': return [c['tipo']] if c else []
        return modelo.para(self.borrador) or list(self._grupo())

    def _grupo(self):
        c = self._actual()
        if c and c['tipo'] != 'both': return [c['tipo']]
        return next((x['members'] for x in self.est['projects'] if c and x['id'] == c['proyecto']), modelo.EQUIPO) if self.est else modelo.EQUIPO

    def _disponibles(self): return [a['id'] for a in self.est['agents'] if a['status'] in ('ready', 'busy', 'waiting')] if self.est and self.nucleo else []

    def _destino(self):
        """Quiénes lo recibirán. Si se llamó a alguien con @, o van todas las llamadas o no sale."""
        q, d, g = self._dirigido(), self._disponibles(), self._grupo()
        a = [i for i in q if i in d and i in g]
        return a if len(a) == len(q) or not modelo.para(self.borrador) else []

    @Slot(result=bool)
    def mandar(self):
        c, a, t = self._actual(), self._destino(), self.borrador
        if not c or not a or self._subiendo or not (t.strip() or self._adj): return False
        p = next(x for x in self.est['projects'] if x['id'] == c['proyecto'])
        d = dict(id=uid(), project=c['proyecto'], agent='both' if len(a) > 1 else a[0], text=t if t.strip() else '', conversation=p['conversation'] if c['tipo'] == 'both' else p['direct'][c['tipo']], attachments=[f['id'] for f in self._adj])
        if len(a) > 1: d['agents'] = a
        if not self._haz('create', self.est['device'], d): return False
        self._adj = []
        self.aj.d['borradores'].pop(self._clave, None)
        self.aj.guardar()
        self.cambiaBorrador.emit()
        return True

    @Slot(str)
    def detener(self, id): self._haz('stop_task', self.est['device'], dict(id=id))

    @Slot(str, result='QVariantMap')
    def verCambios(self, id):
        """Lo que cambió una IA en un turno, para compararlo."""
        if not self.nucleo: self.aviso.emit('El puente está apagado'); return {}
        try: c = self.nucleo.bridge.pc('view_changes', self.est['device'], id)
        except Error as e: self.aviso.emit(e.message); return {}
        return dict(id=id, quien=c['agent'], proyecto=modelo.nombre(c['project']), puede=c['can'], total=c['total'],
                    archivos=[dict(ruta=f['path'], cambio=dict(create='Creado', modify='Modificado', delete='Borrado')[f['change']] + (' (deshecho)' if f['undone'] else ''), diff=f['diff'], nota=f['note']) for f in c['files']])

    @Slot(str, result=bool)
    def deshacer(self, id):
        if not self.nucleo: self.aviso.emit('El puente está apagado'); return False
        try: self.aviso.emit(self.nucleo.bridge.pc('undo', self.est['device'], dict(id=id))['message']); return True
        except Error as e: self.aviso.emit(e.message); return False

    @Slot(str, str, bool)
    def participa(self, proyecto, ia, si):
        """Añade una IA a un grupo o la quita. Sus mensajes anteriores se conservan."""
        p = next((x for x in self.est['projects'] if x['id'] == proyecto), None) if self.est else None
        if p and self._haz('set_members', self.est['device'], dict(project=proyecto, members=[i for i in modelo.EQUIPO if (si if i == ia else i in p['members'])])): self.cambiaBorrador.emit()

    @Slot(str)
    def enTodos(self, ia):
        for p in self.est['projects'] if self.est else []:
            if ia not in p['members']: self.participa(p['id'], ia, True)

    @Slot(str, str, bool)
    def borrarChat(self, proyecto, tipo, eliminar):
        """Vacía el chat o lo elimina; en un grupo, eliminar quita el proyecto de Armidel. La carpeta no se toca."""
        p = next((x for x in self.est['projects'] if x['id'] == proyecto), None)
        if not p: return
        d = dict(conversation=p['conversation'] if tipo == 'both' else p['direct'][tipo])
        if eliminar and tipo == 'both': d['group'] = True
        if not self._haz('delete_chat', self.est['device'], d): return
        if self._clave.rsplit('/', 1)[0] == proyecto and (tipo == 'both' or self._clave.endswith('/' + tipo)): self.pararAudio()
        self.aj.d['borradores'].pop(proyecto + '/' + tipo, None); self.aj.d['leidos'].pop(proyecto + '/' + tipo, None); self.aj.guardar()
        if eliminar and self._clave.rsplit('/', 1)[0] == proyecto and (tipo == 'both' or self._clave.endswith('/' + tipo)): self._cierra_chat()
        self.aviso.emit('Eliminado' if eliminar else 'Chat vacío')

    def _cierra_chat(self):
        self.pararAudio()
        self._clave, self._adj, self._ficha = '', [], {}
        self.msj.poner([]); self.cambiaFicha.emit(); self.cambiaBorrador.emit(); self.cambia.emit()

    def _creado(self, p, ruta):
        """Se empezó un proyecto, desde aquí o desde el teléfono."""
        x = next((x for x in self.aj.d['proyectos'] if x['id'] == p), None)
        if not x: x = dict(id=p); self.aj.d['proyectos'].append(x)
        x.update(ruta=ruta, trabajo=True); self.aj.guardar(); self.cambia.emit()

    @Slot(str)
    def suelto(self, ia):
        """Chat individual sin proyecto."""
        e = '' if any(p['id'] == 'General' for p in self.aj.d['proyectos']) else self.anadirProyecto('General', '', True)
        if e: self.aviso.emit(e)
        else: self.abrir('General', ia)

    @Slot(str)
    def empezar(self, id):
        if self._haz('start_project', self.est['device'], dict(name=id)): self.aviso.emit('Ya pueden trabajar. Carpeta nueva: Proyectos/' + id)

    def _olvida(self, p):
        """El grupo se eliminó, desde aquí o desde el teléfono."""
        d = self.aj.d
        d['proyectos'] = [x for x in d['proyectos'] if x['id'] != p]
        for k in ('leidos', 'borradores'): d[k] = {c: v for c, v in d[k].items() if c.rsplit('/', 1)[0] != p}
        self.aj.guardar()
        if self._clave.rsplit('/', 1)[0] == p: self._cierra_chat()
        else: self.cambia.emit()

    @Slot(str, bool)
    def decidir(self, id, si): self._haz('decide', self.est['device'], dict(id=id, decision='approve' if si else 'reject'))

    # ---- contexto ----

    def _conversacion(self):
        c = self._actual()
        if not c: return ''
        p = next(x for x in self.est['projects'] if x['id'] == c['proyecto'])
        return p['conversation'] if c['tipo'] == 'both' else p['direct'][c['tipo']]

    def _pide_ficha(self):
        """Lee la ficha del chat abierto. No consulta a ninguna IA."""
        k, n = self._conversacion(), self.nucleo
        if not k or not n: return
        try: f = n.bridge.pc('view_sheet', self.est['device'], k)
        except Error: return
        f = dict(texto=f['text'], proyecto=f['project'], estado=f['state'], autor=modelo.ia(f['author']) if f['author'] else '', cuando=modelo.corta(f['updated']), sola=f['auto'], error=f['error'])
        if f != self._ficha: self._ficha = f; self.cambiaFicha.emit()

    @Slot()
    def actualizarFicha(self):
        if self._conversacion() and self._haz('change_sheet', self.est['device'], dict(conversation=self._conversacion(), refresh=True)): self._pide_ficha()

    @Slot(bool)
    def fichaSola(self, si):
        if self._conversacion() and self._haz('change_sheet', self.est['device'], dict(conversation=self._conversacion(), auto=si)): self._pide_ficha()

    # ---- archivos ----

    @Slot(list)
    def adjuntar(self, urls):
        for u in urls:
            r = Path(QUrl(u).toLocalFile())
            if r.is_file():
                mime = files.AUDIO.get(r.suffix.lower()) or mimetypes.guess_type(r.name)[0] or 'application/octet-stream'
                self._sube(r.name, mime, r.stat().st_size, lambda r=r: r.open('rb'))
            else: self.aviso.emit('Solo se pueden adjuntar archivos, no carpetas')

    @Slot(result=bool)
    def pegar(self):
        """Ctrl+V con una imagen o archivos copiados. False: que se pegue como texto."""
        d = QApplication.clipboard().mimeData()
        locales = [u for u in d.urls() if u.isLocalFile()]
        if locales: self.adjuntar(locales); return True
        if not d.hasImage(): return False
        from PySide6.QtCore import QBuffer
        b = QBuffer(); b.open(QBuffer.WriteOnly); QApplication.clipboard().image().save(b, 'PNG')
        datos = bytes(b.data())
        self._sube('Imagen pegada ' + time.strftime('%H.%M.%S') + '.png', 'image/png', len(datos), lambda: io.BytesIO(datos))
        return True

    def _sube(self, nombre, mime, tam, abre):
        n, clave = self.nucleo, self._clave
        if not n or not self._actual(): self.aviso.emit('Abre un chat con el puente encendido para adjuntar'); return
        if len(self._adj) + self._subiendo >= 5: self.aviso.emit('Hasta 5 archivos por mensaje'); return
        self._subiendo += 1; self.cambiaBorrador.emit()
        yo = self.est['device']
        def sube():
            with abre() as f: return n.bridge.upload('/v1/files?' + urlencode(dict(id=uid(), name=nombre)), {'Content-Type': mime, 'Content-Length': str(tam)}, f, yo)
        def luego(r, e):
            self._subiendo -= 1
            if e: self.aviso.emit(e.message if isinstance(e, Error) else 'No se pudo leer ' + nombre)
            elif clave == self._clave: self._adj += modelo.adjuntos([r], RAIZ/'files')
            self.cambiaBorrador.emit()
        self._fondo(sube, luego)

    @Slot(int)
    def quitarAdjunto(self, i): self._adj = self._adj[:i] + self._adj[i+1:]; self.cambiaBorrador.emit()

    def _copia_archivo(self, id, nombre):
        """Prepara una copia privada con su nombre: el original del chat no se toca."""
        if not files.ID.fullmatch(id): return None
        d = Path(os.environ.get('XDG_RUNTIME_DIR', RAIZ))/'armidel'/id
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        r = d/files.clean(nombre)
        try:
            if not r.exists(): shutil.copyfile(RAIZ/'files'/id/'original', r)
            return r
        except OSError: self.aviso.emit('Ese archivo ya no está en la PC'); return None

    @Slot(str, str)
    def abrirArchivo(self, id, nombre):
        r = self._copia_archivo(id, nombre)
        if r: QDesktopServices.openUrl(QUrl.fromLocalFile(str(r)))

    def _reproductor(self):
        if self._repro is None:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            self._salida_audio = QAudioOutput(self)
            p = self._repro = QMediaPlayer(self)
            p.setAudioOutput(self._salida_audio)
            p.playbackStateChanged.connect(self._audio_estado)
            p.positionChanged.connect(self._audio_posicion)
            p.durationChanged.connect(self._audio_duracion)
            p.mediaStatusChanged.connect(self._audio_medio)
            p.errorOccurred.connect(self._audio_error)
        return self._repro

    def _audio_estado(self, st):
        self._audio_sonando = bool(self._audio_id) and st == self._repro.PlaybackState.PlayingState
        self.cambiaAudio.emit()

    def _audio_posicion(self, ms):
        if self._audio_id and int(ms) != self._audio_pos:
            self._audio_pos = int(ms); self.cambiaAudio.emit()

    def _audio_duracion(self, ms):
        if self._audio_id and int(ms) != self._audio_dur:
            self._audio_dur = max(0, int(ms)); self.cambiaAudio.emit()

    def _audio_medio(self, st):
        if st == self._repro.MediaStatus.EndOfMedia: self.pararAudio()

    def _audio_error(self, err, _texto=''):
        if not self._repro or err == self._repro.Error.NoError: return
        nom = self._audio_nombre
        self.pararAudio()
        if nom: self.aviso.emit(f'No se pudo reproducir {nom}. Ábrelo en otro programa')

    @Slot(str, str)
    def reproducirAudio(self, id, nombre):
        p = self._reproductor()
        if id == self._audio_id and p.source().isValid():
            if p.playbackState() == p.PlaybackState.PlayingState: p.pause()
            else: p.play()
            return
        r = self._copia_archivo(id, nombre)
        if not r: return
        self.pararAudio()
        self._audio_id, self._audio_nombre, self._audio_sonando, self._audio_pos, self._audio_dur = id, nombre, False, 0, 0
        p.setSource(QUrl.fromLocalFile(str(r)))
        p.play()
        self.cambiaAudio.emit()

    @Slot(str, int)
    def moverAudio(self, id, ms):
        if id == self._audio_id and self._repro and self._audio_dur > 0:
            pos = max(0, min(self._audio_dur, int(ms)))
            self._repro.setPosition(pos)
            self._audio_pos = pos
            self.cambiaAudio.emit()

    @Slot()
    def pararAudio(self):
        habia = bool(self._audio_id or self._audio_sonando)
        self._audio_id = self._audio_nombre = ''
        self._audio_sonando = False
        self._audio_pos = self._audio_dur = 0
        if self._repro:
            self._repro.stop()
            self._repro.setSource(QUrl())
        if habia: self.cambiaAudio.emit()

    # ---- proyectos y teléfonos ----

    @Slot(str, str, result=str)
    @Slot(str, str, bool, result=str)
    def anadirProyecto(self, nombre, carpeta, movil=False):
        """Devuelve el error, o vacío. Sin carpeta se crea una nueva, donde las IA ya pueden trabajar."""
        id = re.sub(r'\s+', '-', nombre.strip())
        ruta = QUrl(carpeta).toLocalFile() if carpeta.startswith('file:') else carpeta
        if not re.fullmatch('[a-zA-Z0-9_-]{1,48}', id): return 'Usa solo letras sin acento, números, espacios y guiones'
        if any(p['id'] == id for p in self.aj.d['proyectos']): return 'Ya existe un proyecto con ese nombre'
        if len(self.aj.d['proyectos']) >= 40: return 'Máximo 40 proyectos'
        if ruta and not bridge.usable(ruta): return 'Esa carpeta no se puede usar'
        if not self.nucleo: return 'El puente está apagado'
        if not ruta:
            try: self.nucleo.bridge.pc('start_project', self.est['device'], dict(name=id))
            except Error as e: return e.message
        else:
            self._haz('add_project', id, Path(ruta)); self.aj.d['proyectos'].append(dict(id=id, ruta=ruta)); self.aj.guardar()
        for g in self.gente:
            if movil and g['phone']: self._haz('allow', g['id'], id, True)
        return ''

    @Slot(result='QVariantList')
    def importables(self): return [p | dict(nombre=modelo.nombre(p['id']), corta=p['ruta'].replace(str(Path.home()), '~', 1)) for p in hallados.buscar(self.aj.d['proyectos'])]

    @Slot(list, bool)
    @Slot(list, bool, bool)
    def importar(self, ids, telefonos, trabajo=False):
        """Añade los elegidos con su carpeta y, si se pidió, los muestra en los teléfonos vinculados."""
        bien = [p for p in hallados.buscar(self.aj.d['proyectos']) if p['id'] in ids and not self.anadirProyecto(p['id'], p['ruta'])]
        for p in bien if trabajo else []: self.trabajar(p['id'], True)
        if telefonos:
            for g in self.gente:
                if g['phone']:
                    for p in bien: self._haz('allow', g['id'], p['id'], True)
        self.aviso.emit(f'{len(bien)} proyectos importados' if len(bien) != 1 else '1 proyecto importado')

    @Slot(str, str)
    def cambiarCarpeta(self, id, carpeta):
        ruta = QUrl(carpeta).toLocalFile() if carpeta else ''
        if ruta and not bridge.usable(ruta): self.aviso.emit('Esa carpeta no se puede usar'); return
        if self._haz('add_project', id, Path(ruta) if ruta else None):
            next(p for p in self.aj.d['proyectos'] if p['id'] == id).update(ruta=ruta, trabajo=False, libre=False, nivel=native.LEVEL); self.aj.guardar()

    @Slot(str, bool)
    def trabajar(self, id, si):
        if self._haz('let_work', id, si): next(p for p in self.aj.d['proyectos'] if p['id'] == id).update(dict(trabajo=True) if si else dict(trabajo=False, libre=False, nivel=native.LEVEL)); self.aj.guardar()
        self.cambia.emit()

    @Slot(str, int)
    def ponerNivel(self, id, n):
        """Cuánto pueden hacer sin preguntar en ese proyecto, de 1 a 5."""
        if self._haz('set_level', id, n): next(p for p in self.aj.d['proyectos'] if p['id'] == id).update(nivel=n, libre=n == 3); self.aj.guardar()
        self.cambia.emit()

    @Slot(str, str, bool)
    def permitir(self, telefono, proyecto, si): self._haz('allow', telefono, proyecto, si)

    @Slot(str)
    def desvincular(self, telefono): self._haz('revoke', telefono)

    @Slot(str)
    def compartirCon(self, telefono): self.aj.d['telefono'] = telefono; self.aj.guardar()

    @Slot(list)
    def pedirQr(self, proyectos):
        n = self.nucleo
        if not n: self.aviso.emit('El puente está apagado'); return
        if n.args.bind == '127.0.0.1': self.aviso.emit('Conecta la PC a tu red Wi-Fi para vincular un teléfono'); return
        with n.bridge.cv: n.store.sharing = [p for p in proyectos if p in n.args.project]; codigo = n.store.issue()
        d = dict(v=1, url=n.url, pc=n.store.pc, name=n.args.name, pin=n.pin, code=codigo)
        r = subprocess.run(['qrencode', '-t', 'PNG', '-s', '8', '-m', '2', '-o', '-'], input=json.dumps(d, separators=(',', ':')).encode(), capture_output=True)
        self._qr, self._qr_hasta = 'data:image/png;base64,' + base64.b64encode(r.stdout).decode(), time.time() + 120
        self.cambiaQr.emit()

    @Slot()
    def medirEspacio(self):
        n = self.nucleo
        if not n: return
        def luego(r, e):
            if e or not r: return
            self._espacio = dict(copias=f"{modelo.tamano(r['copies_bytes'])} ({r['copies_count']})", archivos=f"{modelo.tamano(r['files_bytes'])} ({r['files_count']})")
            self.cambia.emit()
        self._fondo(lambda: n.bridge.pc('usage'), luego)

    @Slot(int, int, int, int)
    def guardarPurga(self, copiasDias, archivosDias, copiasMb, archivosMb):
        c_d, f_d = max(0, min(3650, copiasDias)), max(0, min(3650, archivosDias))
        c_m, f_m = max(0, min(102400, copiasMb)), max(0, min(102400, archivosMb))
        self.aj.d.update(purga_copias_dias=c_d, purga_archivos_dias=f_d, purga_copias_mb=c_m, purga_archivos_mb=f_m)
        self.aj.guardar()
        if self.nucleo:
            with self.nucleo.bridge.cv:
                self.nucleo.args.copy_days, self.nucleo.args.file_days = c_d, f_d
                self.nucleo.args.copy_mb, self.nucleo.args.file_mb = c_m, f_m
        self.cambia.emit()
        self.aviso.emit('Límites de limpieza guardados')

    @Slot()
    def limpiarAhora(self):
        n = self.nucleo
        if not n: self.aviso.emit('El puente está apagado'); return
        def luego(r, e):
            if e: self.aviso.emit('No se pudo limpiar: ' + str(e)); return
            self.medirEspacio()
            if r['copies'] or r['files']: self.aviso.emit(f"Limpiado: {r['copies']} copias, {r['files']} adjuntos ({modelo.tamano(r['freed'])})")
            else: self.aviso.emit('Nada antiguo ni excedido que limpiar')
        self._fondo(lambda: n.bridge.pc('purge'), luego)

    @Slot()
    def cancelarQr(self):
        if self.nucleo:
            with self.nucleo.bridge.cv: self.nucleo.store.code = None
        self._cierra_qr()

    def _cierra_qr(self): self._qr = ''; self.cambiaQr.emit()

    # ---- lo que lee la ventana ----

    estado = Property(str, lambda s: s._estado, notify=cambia)
    detalle = Property(str, lambda s: s._detalle, notify=cambia)
    chats = Property('QVariantList', lambda s: s._chats, notify=cambia)
    mensajes = Property(QObject, lambda s: s.msj, constant=True)
    clave = Property(str, lambda s: s._clave, notify=cambia)
    qr = Property(str, lambda s: s._qr, notify=cambiaQr)
    qrQueda = Property(int, lambda s: max(0, int(s._qr_hasta - time.time())), notify=cambiaQr)
    adjuntos = Property('QVariantList', lambda s: s._adj, notify=cambiaBorrador)
    subiendo = Property(int, lambda s: s._subiendo, notify=cambiaBorrador)
    borrador = Property(str, lambda s: s.aj.d['borradores'].get(s._clave, ''), notify=cambiaBorrador)
    telefono = Property(str, lambda s: s.est['device'] if s.est else '', notify=cambia)
    ficha = Property('QVariantMap', lambda s: s._ficha, notify=cambiaFicha)
    audio = Property('QVariantMap', lambda s: dict(id=s._audio_id, sonando=s._audio_sonando, posicion=s._audio_pos, duracion=s._audio_dur), notify=cambiaAudio)
    version = Property(str, lambda s: modelo.VERSION, constant=True)
    nombrePc = Property(str, lambda s: s.aj.d['nombre'], constant=True)
    espacio = Property('QVariantMap', lambda s: s._espacio, notify=cambia)
    purga = Property('QVariantMap', lambda s: dict(copiasDias=s.aj.d.get('purga_copias_dias', 30), archivosDias=s.aj.d.get('purga_archivos_dias', 90),
                                                   copiasMb=s.aj.d.get('purga_copias_mb', 2048), archivosMb=s.aj.d.get('purga_archivos_mb', 1536)), notify=cambia)

    @Property('QVariantMap', notify=cambia)
    def chat(self):
        c = self._actual()
        if not c: return {}
        p = next(x for x in self.est['projects'] if x['id'] == c['proyecto'])
        ts = self.partes.get((c['proyecto'], c['tipo']), [])
        return dict(proyecto=c['proyecto'], tipo=c['tipo'], titulo=modelo.nombre(c['proyecto']) if c['tipo'] == 'both' else modelo.ia(c['tipo']),
                    sub=modelo.juntas(p['members']) + ' y tú' if c['tipo'] == 'both' else modelo.nombre(c['proyecto']), carpeta=p['path'], trabajo=p['work'], nivel=self.nucleo.store.level(c['proyecto']) if self.nucleo else native.LEVEL, grupo=p['members'], integrantes=modelo.juntas(p['members']), resumen=p['summary'], tareas=len(ts),
                    archivos=modelo.adjuntos({f['id']: f for t in reversed(ts) for f in t['attachments'] + t.get('captures', [])}.values(), RAIZ/'files'),
                    permisos=[modelo.permiso(a) | dict(reloj=modelo.corta(a['decided'])) for a in self.est['approvals'] if a['task'] in {t['id'] for t in ts}])

    @Property('QVariantList', notify=cambia)
    def ias(self):
        d = {a['id']: a for a in self.est['agents']} if self.est and self.nucleo else {}
        r = []
        for i in modelo.IAS:
            a = d.get(i, dict(status='disabled', reason=''))
            on = a['status'] != 'disabled'
            fuera = sum(i not in p['members'] for p in self.est['projects']) if self.est and i in modelo.EQUIPO else 0
            q = a.get('quota') if isinstance(a.get('quota'), dict) else None
            pct = int(round(q['percent'])) if q and isinstance(q.get('percent'), (int, float)) else -1
            r.append(dict(id=i, nombre=modelo.ia(i), fuera=fuera, encendida=on, estado=a['status'], texto='Comprobando sesión…' if i in self._encendiendo else modelo.AGENTE[a['status']], razon=a['reason'] if on else '', espera=i in self._encendiendo, cuota=modelo.cuota_texto(q) if q else '', cuotaPct=pct))
        return r

    @Property('QVariantList', notify=cambia)
    def proyectos(self):
        return [dict(id=p['id'], nombre=modelo.nombre(p['id']), ruta=p['ruta'], trabajo=bool(p.get('trabajo')), nivel=nivel(p), falta=bool(p['ruta'] and not bridge.usable(p['ruta'])),
                     telefonos=[g['id'] for g in self.gente if p['id'] in g['projects']]) for p in self.aj.d['proyectos']]

    @Property('QVariantList', notify=cambia)
    def telefonos(self): return [dict(id=g['id'], nombre=g['name'], proyectos=len(g['projects'])) for g in self.gente if g['phone']]

    @Property('QVariantMap', notify=cambiaBorrador)
    def envio(self):
        """Avisos junto al cuadro de texto y si se puede enviar."""
        c, t = self._actual(), self.borrador
        if not c: return dict(puede=False, solo='', nota='')
        solo = modelo.para(t) if c['tipo'] == 'both' else []
        q, a, g = self._dirigido(), self._destino(), self._grupo()
        faltan = [i for i in q if i not in self._disponibles() or i in solo and i not in g]
        nota = ''
        if faltan:
            razones = {x['id']: x for x in self.ias}
            nota = ' · '.join(modelo.ia(i) + ': ' + ('no está en este grupo' if c['tipo'] == 'both' and i not in g else razones[i]['razon'] or razones[i]['texto'].lower()) for i in faltan)
            if len(q) > 1 and a: nota += f'. Por ahora solo lo recibirá {modelo.juntas(a)}' if len(a) == 1 else f'. Por ahora lo recibirán {modelo.juntas(a)}'
        return dict(puede=bool(a) and not self._subiendo and bool(t.strip() or self._adj), solo=modelo.juntas(solo), nota=nota)


def principal():
    os.umask(0o077)
    if os.getuid() == 0: sys.exit('Usa tu sesión normal')
    a = argparse.ArgumentParser(description=__doc__); a.add_argument('--compartir', metavar='ARCHIVO', help='lo adjunta al chat que elijas'); ruta = a.parse_args().compartir
    ruta = str(Path(ruta).resolve()) if ruta else ''
    app = QApplication(sys.argv[:1])
    app.setApplicationName('armidel'); app.setApplicationDisplayName('Armidel'); app.setDesktopFileName('armidel')
    app.setWindowIcon(QIcon(str(AQUI/'recursos/logo.png'))); app.setQuitOnLastWindowClosed(False)
    canal = f'armidel-{os.getuid()}'
    s = QLocalSocket(); s.connectToServer(canal)
    if s.waitForConnected(300): s.write(('compartir ' + ruta if ruta else 'abrir').encode()); s.waitForBytesWritten(500); s.disconnectFromServer(); return 0      # ya está abierta: que se muestre
    QLocalServer.removeServer(canal)
    una = QLocalServer(app); una.setSocketOptions(QLocalServer.UserAccessOption); una.listen(canal)
    v, motor = crear(app)
    def llaman():
        c = una.nextPendingConnection()
        hecho = []
        def lee():
            if hecho: return
            hecho.append(1); t = bytes(c.readAll()).decode('utf-8', 'replace'); c.deleteLater()
            v.compartir(t[10:]) if t.startswith('compartir ') else v.mostrar.emit()
        c.disconnected.connect(lee)
        if c.state() == QLocalSocket.UnconnectedState: lee()
    una.newConnection.connect(llaman)
    import signal
    for x in (signal.SIGINT, signal.SIGTERM): signal.signal(x, lambda *a: app.quit())
    v.arrancar()
    if ruta: QTimer.singleShot(1500, lambda: v.compartir(ruta))
    r = app.exec()
    v.cerrar_todo()
    return r


def crear(app):
    QQuickStyle.setStyle('Basic')
    v = Ventana()
    motor = QQmlApplicationEngine()
    motor.rootContext().setContextProperty('app', v)
    motor.load(QUrl.fromLocalFile(str(AQUI/'qml/Main.qml')))
    if not motor.rootObjects(): sys.exit('No se pudo abrir la ventana')
    v.salir.connect(app.quit)
    hay = QSystemTrayIcon.isSystemTrayAvailable()
    motor.rootObjects()[0].setProperty('conBandeja', hay)
    if hay:
        b = v.bandeja = QSystemTrayIcon(app.windowIcon(), app)
        m = v.menu = QMenu()
        m.addAction('Abrir Armidel', v.mostrar.emit); m.addAction('Salir', app.quit)
        b.setContextMenu(m); b.setToolTip('Armidel')
        b.activated.connect(lambda r: v.mostrar.emit() if r == QSystemTrayIcon.Trigger else None); b.messageClicked.connect(v.mostrar.emit)
        b.show()
    return v, motor


if __name__ == '__main__': sys.exit(principal())
