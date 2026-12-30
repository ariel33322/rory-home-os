"""Historial de UN asistente. Cada uno tiene su propia base de datos: no hay consulta que pueda mezclarlos."""
import datetime as dt
import secrets
import sqlite3
import time

ESQUEMA = '''
CREATE TABLE IF NOT EXISTS conversaciones(id TEXT PRIMARY KEY, titulo TEXT NOT NULL, creada REAL NOT NULL, actualizada REAL NOT NULL);
CREATE TABLE IF NOT EXISTS mensajes(id INTEGER PRIMARY KEY, conversacion TEXT NOT NULL REFERENCES conversaciones(id) ON DELETE CASCADE,
  rol TEXT NOT NULL CHECK(rol IN('user','assistant')), texto TEXT NOT NULL, estado TEXT NOT NULL, modelo TEXT NOT NULL DEFAULT '', t REAL NOT NULL);
CREATE INDEX IF NOT EXISTS por_conversacion ON mensajes(conversacion, id);
CREATE TABLE IF NOT EXISTS uso(dia TEXT PRIMARY KEY, entrada INTEGER NOT NULL, salida INTEGER NOT NULL, peticiones INTEGER NOT NULL);
'''


class Historial:
    def __init__(self, ruta, asistente):
        self.asistente = asistente
        self.db = sqlite3.connect(ruta, isolation_level=None)
        ruta.chmod(0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(ESQUEMA)
        # Si el servicio se cortó a media respuesta, esa pregunta queda sin contestar.
        self.db.execute("UPDATE mensajes SET estado='fallido' WHERE estado='en_curso'")

    def cerrar(self): self.db.close()

    def crear(self, titulo='Nueva conversación'):
        c, t = f'{self.asistente}-{secrets.token_hex(6)}', time.time()
        self.db.execute('INSERT INTO conversaciones VALUES(?,?,?,?)', (c, titulo[:80], t, t))
        return c

    def existe(self, c): return self.db.execute('SELECT 1 FROM conversaciones WHERE id=?', (c,)).fetchone() is not None
    def lista(self): return [dict(r) for r in self.db.execute('SELECT * FROM conversaciones ORDER BY actualizada DESC LIMIT 200')]
    def borrar(self, c): return self.db.execute('DELETE FROM conversaciones WHERE id=?', (c,)).rowcount > 0

    def agregar(self, c, rol, texto, estado='completo', modelo=''):
        t = time.time()
        i = self.db.execute('INSERT INTO mensajes(conversacion,rol,texto,estado,modelo,t) VALUES(?,?,?,?,?,?)', (c, rol, texto, estado, modelo, t)).lastrowid
        self.db.execute('UPDATE conversaciones SET actualizada=? WHERE id=?', (t, c))
        return i

    def marcar(self, i, estado): self.db.execute('UPDATE mensajes SET estado=? WHERE id=?', (estado, i))

    def mensajes(self, c, limite=200):
        r = self.db.execute('SELECT id,rol,texto,estado,modelo,t FROM mensajes WHERE conversacion=? ORDER BY id DESC LIMIT ?', (c, limite))
        return [dict(x) for x in r][::-1]

    def contexto(self, c, max_mensajes, max_caracteres):
        """Últimos mensajes contestados, empezando siempre por uno del usuario."""
        r = self.db.execute("SELECT rol,texto FROM mensajes WHERE conversacion=? AND estado<>'fallido' ORDER BY id DESC LIMIT ?", (c, max_mensajes))
        sal, total = [], 0
        for m in r:
            total += len(m['texto'])
            if sal and total > max_caracteres:
                break
            sal.append((m['rol'], m['texto']))
        sal.reverse()
        while sal and sal[0][0] != 'user':
            sal.pop(0)
        return sal

    @staticmethod
    def _hoy(): return dt.date.today().isoformat()

    def sumar_uso(self, entrada, salida):
        self.db.execute('INSERT INTO uso VALUES(?,?,?,1) ON CONFLICT(dia) DO UPDATE SET entrada=entrada+excluded.entrada, salida=salida+excluded.salida, peticiones=peticiones+1',
                        (self._hoy(), entrada or 0, salida or 0))

    def uso_hoy(self):
        r = self.db.execute('SELECT entrada,salida,peticiones FROM uso WHERE dia=?', (self._hoy(),)).fetchone()
        return dict(r) if r else dict(entrada=0, salida=0, peticiones=0)
