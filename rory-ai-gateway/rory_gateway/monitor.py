"""Estado de los agentes y avisos. Lógica pura: recibe sucesos y una sonda; no lee procesos ni redes.

Un permiso solo se da por pendiente si lo dice el propio cliente. La inactividad nunca cuenta como permiso.
"""
import logging
import sqlite3
import time

REG = logging.getLogger('rory.monitor')
MARGEN = 2.0     # el estado del cliente puede tardar un instante en reflejar la solicitud
REPETIDO = 5.0   # el mismo aviso por dos vías (hook y servidor local) cuenta una vez
ARRANQUE = 15.0  # al arrancar, tiempo para reconectar antes de dar algo por incierto
CIERRAN = ('turno', 'fin', 'fallo', 'limite', 'interrupcion', 'interrumpida', 'cierre', 'inicio', 'reposo')
TIPOS = CIERRAN + ('permiso', 'herramienta_fin', 'pregunta', 'progreso')
NOMBRES = dict(claude='Claude Code', codex='Codex', gemini='Gemini CLI', antigravity='Antigravity')
ESTADO = dict(pregunta='espera tu respuesta', respuesta='espera instrucciones', inicio='en reposo', reposo='en reposo', turno='trabajando', herramienta_fin='trabajando', permiso='espera autorización', fin='terminó', fallo='falló', limite='sin cuota',
              interrupcion='interrumpido', interrumpida='interrumpido', cierre='cerrado')
ESQUEMA = '''
CREATE TABLE IF NOT EXISTS avisos(id INTEGER PRIMARY KEY, t REAL NOT NULL, laptop TEXT NOT NULL, agente TEXT NOT NULL, sesion TEXT NOT NULL, proyecto TEXT NOT NULL,
  tipo TEXT NOT NULL, texto TEXT NOT NULL, nivel TEXT NOT NULL, estado TEXT NOT NULL, leido INTEGER NOT NULL DEFAULT 0, permiso INTEGER);
CREATE TABLE IF NOT EXISTS permisos(id INTEGER PRIMARY KEY, t REAL NOT NULL, laptop TEXT NOT NULL, agente TEXT NOT NULL, sesion TEXT NOT NULL, proyecto TEXT NOT NULL,
  herramienta TEXT NOT NULL, llamada TEXT NOT NULL, estado TEXT NOT NULL, avisado INTEGER NOT NULL DEFAULT 0, vencido INTEGER NOT NULL DEFAULT 0, t_fin REAL, motivo TEXT NOT NULL DEFAULT '');
'''


class Monitor:
    """sonda(laptop, agente, sesion) -> ('esperando', desde) | ('ocupada'|'libre'|'muerta', desde) | None si no se sabe."""

    def __init__(self, ruta, cfg, sonda, emitir=lambda a: None, reloj=time.time):
        self.cfg, self.sonda, self.emitir, self.reloj = cfg, sonda, emitir, reloj
        self.db = sqlite3.connect(ruta, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(ESQUEMA)
        if str(ruta) != ':memory:':
            ruta.chmod(0o600)
        if 'escritorio' not in [c[1] for c in self.db.execute('PRAGMA table_info(avisos)')]:
            self.db.execute("ALTER TABLE avisos ADD COLUMN escritorio TEXT NOT NULL DEFAULT 'omitido'")      # lo anterior no se vuelve a mostrar
        if 'restablece' not in [c[1] for c in self.db.execute('PRAGMA table_info(avisos)')]:
            self.db.execute('ALTER TABLE avisos ADD COLUMN restablece REAL')      # hora (epoch) en que vuelve la cuota, si el agente la da
        self.sesiones, self.inicio = {}, reloj()

    def cerrar(self): self.db.close()

    # ---------- entrada ----------
    def suceso(self, e):
        if e.get('tipo') not in TIPOS or e.get('agente') not in NOMBRES or not e.get('sesion'):
            raise ValueError('suceso no válido')
        lim = lambda k, n: ''.join(c for c in str(e.get(k) or '') if c.isprintable())[:n]
        ahora = self.reloj()
        t = e.get('t') if isinstance(e.get('t'), (int, float)) and ahora - 60 <= e['t'] <= ahora else ahora
        s = dict(laptop=lim('laptop', 40), agente=e['agente'], sesion=lim('sesion', 64))
        k, tipo = tuple(s.values()), e['tipo']
        f = self.sesiones.setdefault(k, dict(s, proyecto='', t=0, estado='', inicio=None, usos=0, completa=False))
        f['proyecto'] = lim('proyecto', 64) or f['proyecto']
        if tipo == 'progreso':      # estado, no aviso: cuántas tareas hay y cuántas terminaron; nunca sus títulos
            tareas = f.setdefault('tareas', {})
            if len(tareas) < 200 or lim('tarea', 32) in tareas:
                tareas[lim('tarea', 32)] = tareas.get(lim('tarea', 32), False) or e.get('hecha') is True
            f.update(progreso=[sum(tareas.values()), len(tareas)], t=t)
            return
        if tipo == 'pregunta':      # pregunta directa (con opciones, o un formulario): espera tu respuesta
            f.update(estado=ESTADO['pregunta'], t=t)
            s['proyecto'] = f['proyecto']
            REG.info('suceso pregunta · %s · %s · %s', s['agente'], s['proyecto'], s['sesion'][:6])
            return self._avisar(s, 'pregunta', 'espera tu respuesta', 'alta', t)
        if tipo == 'turno' and f['estado'] not in (ESTADO['turno'], ESTADO['permiso']):
            f.update(inicio=t, usos=0, completa=True)
        elif tipo == 'herramienta_fin':
            f['usos'] += 1
        clase = self._clase_fin(e, f, t) if tipo == 'fin' else tipo
        f.update(estado=ESTADO[clase], t=t)
        if len(self.sesiones) > 200:
            del self.sesiones[min(self.sesiones, key=lambda x: self.sesiones[x]['t'])]
        s['proyecto'] = f['proyecto']
        if tipo != 'herramienta_fin':
            REG.info('suceso %s · %s · %s · %s', tipo, s['agente'], s['proyecto'], s['sesion'][:6])
        if tipo == 'permiso':
            return self._solicitud(s, t, lim('herramienta', 60), lim('llamada', 64))
        if tipo == 'herramienta_fin':
            for p in self.abiertos(k):
                if p['llamada'] and p['llamada'] == lim('llamada', 64):
                    self._resolver(p, t, 'la herramienta se ejecutó')
            return
        for p in self.abiertos(k):
            if p['t'] <= t:
                self._resolver(p, t, 'negado' if lim('motivo', 40) == 'permission_denied' else 'la sesión siguió' if tipo != 'cierre' else 'la sesión se cerró')
        if tipo in ('fin', 'interrupcion', 'interrumpida', 'fallo', 'limite'):
            f.update(inicio=None, usos=0, tareas={}, progreso=None)
        if clase in ('fin', 'pregunta', 'fallo', 'limite', 'interrumpida'):
            txt = dict(fin='terminó la tarea', pregunta='espera tu respuesta', fallo='se detuvo por un error', limite='alcanzó su límite de uso', interrumpida='se interrumpió')[clase]
            det = lim('detalle', 80)
            rest = e.get('restablece') if clase == 'limite' and isinstance(e.get('restablece'), (int, float)) and ahora < e['restablece'] < ahora + 40 * 86400 else None
            self._avisar(s, clase, txt + (f' ({det})' if det and tipo != 'fin' else ''), 'normal' if tipo == 'fin' else 'alta', t, restablece=rest)
        if tipo == 'cierre':
            self.sesiones.pop(k, None)

    def _clase_fin(self, e, f, t):
        """Que el agente deje de escribir no significa que terminara una tarea. Cuenta como tarea si usó herramientas y duró un mínimo."""
        dur = e['duracion'] if isinstance(e.get('duracion'), (int, float)) else t - f['inicio'] if f['inicio'] else None
        trabajo = f['usos'] > 0 or f['agente'] == 'codex' or not f['completa']      # Codex no informa herramientas; si no se vio el inicio, no se descarta
        if not trabajo or (dur is not None and dur < self.cfg['tarea_minima_s']):
            return 'respuesta'
        return 'pregunta' if e.get('pregunta') is True else 'fin'

    def _solicitud(self, s, t, herramienta, llamada):
        for p in self.abiertos((s['laptop'], s['agente'], s['sesion'])):
            if p['llamada'] == llamada or (abs(p['t'] - t) < REPETIDO and not (p['llamada'] and llamada)):
                self.db.execute("UPDATE permisos SET herramienta=CASE herramienta WHEN '' THEN ? ELSE herramienta END, llamada=CASE llamada WHEN '' THEN ? ELSE llamada END WHERE id=?", (herramienta, llamada, p['id']))
                return
        self.db.execute("INSERT INTO permisos(t,laptop,agente,sesion,proyecto,herramienta,llamada,estado) VALUES(?,?,?,?,?,?,?,'pendiente')",
                        (t, s['laptop'], s['agente'], s['sesion'], s['proyecto'], herramienta, llamada))

    # ---------- permisos ----------
    def abiertos(self, k=None):
        q, a = "SELECT * FROM permisos WHERE estado IN('pendiente','vencido','incierto')", ()
        if k:
            q, a = q + ' AND laptop=? AND agente=? AND sesion=?', k
        return [dict(r) for r in self.db.execute(q + ' ORDER BY t', a)]

    def _resolver(self, p, t, motivo):
        REG.info('permiso %s cerrado: %s', p['id'], motivo)
        est = 'resuelto' if p['estado'] == 'pendiente' else 'resuelto_tarde'
        self.db.execute('UPDATE permisos SET estado=?, t_fin=?, motivo=? WHERE id=?', (est, t, motivo, p['id']))
        for a in self.db.execute("SELECT id FROM avisos WHERE permiso=? AND estado<>'resuelto'", (p['id'],)).fetchall():
            self.db.execute("UPDATE avisos SET estado='resuelto' WHERE id=?", (a['id'],))
            self.emitir(dict(cambio='actualizado', **self.aviso(a['id'])))
        f = self.sesiones.get((p['laptop'], p['agente'], p['sesion']))
        if f and f['estado'] == ESTADO['permiso']:
            f['estado'] = 'trabajando'

    def revisar(self):
        """Se llama cada segundo. Antes de cualquier aviso vuelve a preguntar al cliente."""
        ahora, ab = self.reloj(), self.abiertos()
        for p in ab:
            k = (p['laptop'], p['agente'], p['sesion'])
            est, edad = self.sonda(*k), ahora - p['t']
            if est:
                if est[0] != 'esperando':
                    if edad > MARGEN:
                        self._resolver(p, ahora, 'la sesión se cerró' if est[0] == 'muerta' else 'el cliente ya no espera')
                    continue
                # Sigue esperando, pero por una solicitud posterior: esta ya se contestó.
                if est[1] and est[1] > p['t'] + MARGEN and any(q['t'] > p['t'] and (q['laptop'], q['agente'], q['sesion']) == k for q in ab):
                    self._resolver(p, ahora, 'hay otra solicitud posterior')
                    continue
            elif ahora - self.inicio < ARRANQUE:
                continue
            s, que = {x: p[x] for x in ('laptop', 'agente', 'sesion', 'proyecto')}, f' para usar {p["herramienta"]}' if p['herramienta'] else ''
            if not p['avisado'] and edad >= self.cfg['gracia_permiso_s']:
                self.db.execute('UPDATE permisos SET avisado=1 WHERE id=?', (p['id'],))
                self._avisar(s, 'permiso', 'pide autorización' + que, 'normal', ahora, p['id'])
            if not p['vencido'] and edad >= self.cfg['espera_permiso_s']:
                self.db.execute('UPDATE permisos SET vencido=1, estado=? WHERE id=?', ('vencido' if est else 'incierto', p['id']))
                m = round(edad / 60)
                if est:
                    self._avisar(s, 'permiso_vencido', f'sigue esperando tu autorización{que} desde hace {m} min', 'alta', ahora, p['id'])
                else:
                    self._avisar(s, 'permiso_incierto', f'pidió autorización hace {m} min; no se pudo confirmar si sigue pendiente', 'baja', ahora, p['id'])

    # ---------- avisos ----------
    def _avisar(self, s, tipo, texto, nivel, t, permiso=None, restablece=None):
        if not self.cfg['avisos'].get(tipo, True):
            return
        if permiso is None and self.db.execute('SELECT 1 FROM avisos WHERE laptop=? AND agente=? AND sesion=? AND tipo=? AND t>?', (s['laptop'], s['agente'], s['sesion'], tipo, t - REPETIDO)).fetchone():
            return
        i = self.db.execute('INSERT INTO avisos(t,laptop,agente,sesion,proyecto,tipo,texto,nivel,estado,permiso,escritorio,restablece) VALUES(?,?,?,?,?,?,?,?,?,?,\'\',?)',
                            (t, s['laptop'], s['agente'], s['sesion'], s['proyecto'], tipo, f'{NOMBRES[s["agente"]]} {texto}', nivel, 'pendiente' if permiso else 'informado', permiso, restablece)).lastrowid
        REG.info('AVISO %s: %s %s', i, NOMBRES[s['agente']], texto)
        self.emitir(dict(cambio='nuevo', **self.aviso(i)))

    def poner_restablece(self, agente, sesion, cuando):
        """La hora de vuelta de la cuota llega después (p. ej. de `agy usage`): se añade al último aviso de límite de esa sesión."""
        ahora = self.reloj()
        if not isinstance(cuando, (int, float)) or not ahora < cuando < ahora + 40 * 86400:
            return False
        a = self.db.execute("SELECT id FROM avisos WHERE agente=? AND sesion=? AND tipo='limite' AND t>? ORDER BY id DESC LIMIT 1", (agente, sesion, ahora - 3600)).fetchone()
        if not a:
            return False
        self.db.execute('UPDATE avisos SET restablece=? WHERE id=?', (cuando, a['id']))
        self.emitir(dict(cambio='actualizado', **self.aviso(a['id'])))
        return True

    def aviso(self, i): return dict(self.db.execute('SELECT * FROM avisos WHERE id=?', (i,)).fetchone())
    def avisos(self, limite=100): return [dict(r) for r in self.db.execute('SELECT * FROM avisos ORDER BY id DESC LIMIT ?', (limite,))]
    def leer(self, hasta): return self.db.execute('UPDATE avisos SET leido=1 WHERE id<=? AND leido=0', (hasta,)).rowcount

    def limpiar(self):
        viejo = self.reloj() - self.cfg['conservar_dias'] * 86400
        self.db.execute('DELETE FROM avisos WHERE t<?', (viejo,))
        self.db.execute("DELETE FROM permisos WHERE t<? AND estado LIKE 'resuelto%'", (viejo,))
