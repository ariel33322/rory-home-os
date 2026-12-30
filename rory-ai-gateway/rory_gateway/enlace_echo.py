"""Enlace entre el monitor de agentes y Rory Home OS en el Echo Show. Proceso aparte del gateway.

Lee los avisos del gateway por su socket local y los envía por una conexión saliente TLS 1.3 con una clave propia de esta laptop.
Solo envía agente, proyecto, tipo, antigüedad y estado. Del Echo solo admite «mostrado», «leído» y órdenes para los aparatos Tuya vinculados
(encender, apagar, brillo y color; ver tuya.py): no hay mensajes para aprobar ni ejecutar nada.
"""
import argparse
import asyncio
import contextlib
import getpass
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import random
import signal
import socket
import sqlite3
import ssl
import subprocess
import sys
import time

from .ajustes import Rutas, escribir

REG = logging.getLogger('rory.enlace')
PUERTO, MAXIMO, DIA = 32650, 16 * 1024 - 1, 86400
ALFABETO = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
TIPOS = ('fin', 'pregunta', 'fallo', 'limite', 'permiso', 'permiso_vencido', 'permiso_incierto')
AGENTES = ('claude', 'codex', 'gemini')
# Lo que entiende un Echo con «ext» 2 (Rory Home OS 0.3): un tipo y un agente más, la hora de vuelta de la cuota y el estado de los agentes.
TIPOS2, AGENTES2 = TIPOS + ('interrumpida',), AGENTES + ('antigravity',)
REPOSO, HISTORIAL, PERMISOS = 2, 30, 20
RETIRO, SESIONES = 120, 20          # un permiso o una pregunta ya resueltos se retiran a los 2 min; como mucho 20 agentes por laptop
CODIGO = {'trabajando': 'trabajando', 'espera autorización': 'permiso', 'espera tu respuesta': 'pregunta', 'espera instrucciones': 'reposo', 'en reposo': 'reposo',
          'terminó': 'termino', 'falló': 'fallo', 'sin cuota': 'limite', 'interrumpido': 'interrumpido'}
LATIDO, VIVO, RELEER, ESPERA_CLAVE = 30, 90, 30, 60
APARATOS = 16        # los que caben en el Echo
ORDENES = 40         # órdenes a la vez, como mucho: «Apagar luces» manda una por luz


SERVICIO = 'rory-ai-gateway-echo'


class ErrorEnlace(Exception):
    pass


def direccion(texto):
    """'192.168.1.70' o '192.168.1.70:32650'. Solo direcciones IPv4 de la red local."""
    ip, _, puerto = texto.strip().partition(':')
    try:
        a, puerto = ipaddress.IPv4Address(ip), int(puerto or PUERTO)
    except ValueError:
        raise ErrorEnlace('Escribe la dirección IP como aparece en el Echo Show') from None
    if not (a.is_private or a.is_loopback) or a.is_unspecified or not 0 < puerto < 65536:
        raise ErrorEnlace('Solo se admite un dispositivo de tu red local')
    return str(a), puerto


def psk_registro(codigo):
    c = ''.join(x for x in codigo.upper() if x.isalnum())
    if len(c) != 12 or any(x not in ALFABETO for x in c):
        raise ErrorEnlace('El código tiene 12 letras y números, como aparece en el Echo Show')
    return hmac.new(b'rory-home-registro v1', c.encode(), hashlib.sha256).digest()


def contexto(identidad, clave):
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE      # no hay certificados: la clave compartida identifica a los dos lados
    c.minimum_version = c.maximum_version = ssl.TLSVersion.TLSv1_3
    c.set_psk_client_callback(lambda pista: (identidad, clave))
    return c


class ClaveCifrada:
    """La clave de esta laptop, cifrada con systemd-creds para este usuario y esta máquina. Nunca en texto plano."""
    def __init__(self, rutas): self.ruta = rutas.config / 'enlace-echo.cred'

    def _creds(self, op, entrada, *destino):
        r = subprocess.run(['systemd-creds', '--user', op, '--name=rory-enlace-echo', *destino], input=entrada, capture_output=True, timeout=20)
        if r.returncode:
            raise ErrorEnlace('systemd-creds no pudo ' + ('cifrar' if op == 'encrypt' else 'descifrar') + ' la clave del enlace')
        return r.stdout

    def guardar(self, clave): escribir(self.ruta, self._creds('encrypt', clave, '-', '-').decode())
    def leer(self): return self._creds('decrypt', None, str(self.ruta), '-') if self.ruta.exists() else None
    def borrar(self): self.ruta.unlink(missing_ok=True)


class Config:
    def __init__(self, rutas):
        self.ruta, self.d = rutas.config / 'enlace-echo.json', {}
        with contextlib.suppress(OSError, ValueError):
            d = json.loads(self.ruta.read_text())
            if isinstance(d, dict):
                self.d = d

    def guardar(self, **k):
        self.d.update(k)
        escribir(self.ruta, json.dumps(self.d, ensure_ascii=False, indent=1))


async def recibir(r, espera):
    async with asyncio.timeout(espera):
        n = int.from_bytes(await r.readexactly(4), 'big')
        if not 0 < n <= MAXIMO:
            raise ErrorEnlace('mensaje de tamaño no válido')
        m = json.loads(await r.readexactly(n))
    if not isinstance(m, dict):
        raise ErrorEnlace('mensaje no válido')
    return m


def empaquetar(m):
    b = json.dumps(m, ensure_ascii=False, separators=(',', ':')).encode()
    if len(b) > MAXIMO:
        raise ErrorEnlace('mensaje demasiado grande')
    return len(b).to_bytes(4, 'big') + b


async def mandar(w, m):
    w.write(empaquetar(m))
    async with asyncio.timeout(10):
        await w.drain()


async def abrir(ip, puerto, identidad, clave):
    async with asyncio.timeout(15):
        return await asyncio.open_connection(ip, puerto, ssl=contexto(identidad, clave), server_hostname='', ssl_handshake_timeout=12, ssl_shutdown_timeout=2)


class Memoria:
    """Numera los avisos, les pone revisión y recuerda cuáles se mostraron o leyeron en el Echo. No cambia nada del gateway."""
    def __init__(self, ruta):
        self.db = sqlite3.connect(ruta, isolation_level=None)
        if str(ruta) != ':memory:':
            os.chmod(ruta, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS avisos(n INTEGER PRIMARY KEY AUTOINCREMENT, id INTEGER, t REAL, huella TEXT, rev INTEGER, mostrado INTEGER DEFAULT 0, leido INTEGER DEFAULT 0, omitido INTEGER DEFAULT 0, UNIQUE(id,t));
            CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v INTEGER);
            INSERT OR IGNORE INTO meta VALUES('rev',0);''')
        if 'resuelto_t' not in [c[1] for c in self.db.execute('PRAGMA table_info(avisos)')]:
            self.db.execute('ALTER TABLE avisos ADD COLUMN resuelto_t REAL')     # cuándo se vio resuelto, para retirarlo después

    def cerrar(self): self.db.close()
    def rev(self): return self.db.execute("SELECT v FROM meta WHERE k='rev'").fetchone()[0]

    def sube(self):
        self.db.execute("UPDATE meta SET v=v+1 WHERE k='rev'")
        return self.rev()

    def mostrado(self, rev): self.db.execute('UPDATE avisos SET mostrado=1 WHERE rev<=?', (rev,))
    def leido(self, n): self.db.execute('UPDATE avisos SET leido=1, mostrado=1 WHERE n=?', (n,))
    def leidos(self, rev): self.db.execute('UPDATE avisos SET leido=1, mostrado=1 WHERE rev<=?', (rev,))

    @staticmethod
    def agentes(sesiones, ahora, proyecto=True):
        """Último estado de cada agente de esta laptop, para el Echo. Sin textos: agente, proyecto, estado, antigüedad y progreso."""
        out = []
        for s in sorted(sesiones, key=lambda s: -(s.get('t') or 0)):
            est = CODIGO.get(s.get('estado'))
            if not est or s.get('agente') not in AGENTES2 or not s.get('sesion') or ahora - (s.get('t') or 0) > DIA:
                continue
            x = dict(sesion=str(s['sesion'])[:16], agente=s['agente'], proyecto=str(s.get('proyecto') or '')[:40] if proyecto else '', estado=est, edad=max(0, round(ahora - (s.get('t') or ahora))))
            pr = s.get('progreso')
            if isinstance(pr, (list, tuple)) and len(pr) == 2 and all(isinstance(n, int) for n in pr) and 0 <= pr[0] <= pr[1] <= 999 and pr[1]:
                x['hechas'], x['total'] = pr
            out.append(x)
            if len(out) == SESIONES:
                break
        return out

    def olvidar(self):
        """Al registrar otro Echo se vuelve a empezar; la numeración sigue subiendo."""
        self.db.execute('UPDATE avisos SET mostrado=0')

    def lista(self, avisos, sesiones, ahora, proyecto=True, ext=0):
        """De lo que dice el gateway a lo que debe saber el Echo ahora mismo: {n: aviso}. ext: lo que entiende el Echo."""
        tipos, agentes = (TIPOS2, AGENTES2) if ext >= 2 else (TIPOS, AGENTES)
        trabaja = {(s.get('laptop'), s.get('agente'), s.get('sesion')): s['t'] for s in sesiones if s.get('estado') == 'trabajando'}
        sal, vistos, sueltos, perm = {}, set(), 0, 0
        self.db.execute('BEGIN')
        try:
            for a in sorted(avisos, key=lambda a: -a['id']):
                if a['tipo'] not in tipos or a['agente'] not in agentes or ahora - a['t'] > DIA:
                    continue
                vivo, p = a['estado'] != 'resuelto', a.get('permiso')
                if p is not None:
                    if p in vistos:         # un permiso es un solo aviso, aunque pase de «pide» a «sigue esperando»
                        continue
                    vistos.add(p)
                if p is not None and vivo:
                    perm += 1
                    if perm > PERMISOS:
                        continue
                else:
                    sueltos += 1
                    if sueltos > HISTORIAL:
                        continue
                v = self.db.execute('SELECT * FROM avisos WHERE id=? AND t=?', (a['id'], a['t'])).fetchone()
                sigue = p is None and trabaja.get((a.get('laptop'), a['agente'], a.get('sesion')), -1) >= a['t']
                if v is None and p is None and not sigue and ahora - a['t'] < REPOSO:
                    sueltos -= 1
                    continue
                leido = bool(a.get('leido')) or bool(v and v['leido']) or sigue
                if ext >= 2 and a['tipo'] == 'pregunta' and sigue:
                    vivo = False            # ya se contestó: la sesión siguió trabajando
                nombre = str(a.get('proyecto') or '').rstrip('/').rsplit('/', 1)[-1][:40] if proyecto else ''
                vuelve = round(a['restablece'] - ahora) if ext >= 2 and isinstance(a.get('restablece'), (int, float)) and a['restablece'] > ahora else None
                huella = json.dumps([a['tipo'], vivo, nombre, bool(a.get('leido')) or sigue] + ([a.get('restablece')] if vuelve else []))
                if v is None:               # nunca enviado y la sesión ya sigue trabajando: no había terminado
                    c = self.db.execute('INSERT INTO avisos(id,t,huella,rev,leido,omitido) VALUES(?,?,?,?,?,?)', (a['id'], a['t'], huella, self.sube(), leido, sigue))
                    v = self.db.execute('SELECT * FROM avisos WHERE n=?', (c.lastrowid,)).fetchone()
                elif v['huella'] != huella:
                    self.db.execute('UPDATE avisos SET huella=?, rev=?, leido=? WHERE n=?', (huella, self.sube(), leido, v['n']))
                    v = self.db.execute('SELECT * FROM avisos WHERE n=?', (v['n'],)).fetchone()
                retirar = False
                if ext >= 2 and not vivo and (p is not None or a['tipo'] == 'pregunta'):
                    if v['resuelto_t'] is None:
                        self.db.execute('UPDATE avisos SET resuelto_t=? WHERE n=?', (ahora, v['n']))
                    retirar = v['resuelto_t'] is not None and ahora - v['resuelto_t'] > RETIRO     # resuelto hace rato: fuera de la pantalla
                if not v['omitido'] and not retirar:
                    sal[v['n']] = dict(id=v['n'], rev=v['rev'], tipo=a['tipo'], agente=a['agente'], proyecto=nombre, edad=max(0, round(ahora - a['t'])), estado='pendiente' if vivo else 'resuelto',
                                       leido=bool(v['leido']), mostrado=bool(v['mostrado']))
                    if vuelve:
                        sal[v['n']]['vuelve'] = vuelve
            self.db.execute('DELETE FROM avisos WHERE t<?', (ahora - 40 * DIA,))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
        return sal


class Monitor:
    """Lectura del gateway por su socket local."""
    def __init__(self, ruta): self.ruta = str(ruta)

    async def pedir(self, *ops):
        async with asyncio.timeout(10):
            r, w = await asyncio.open_unix_connection(self.ruta, limit=4 << 20)
            try:
                sal = []
                for o in ops:
                    w.write(json.dumps(o).encode() + b'\n')
                    m = json.loads(await r.readline() or b'{}')
                    if not m.get('ok'):
                        raise ErrorEnlace('el gateway no respondió a la consulta')
                    sal.append(m['datos'])
                return sal
            finally:
                w.close()

    async def leer(self):
        a, g = await self.pedir(dict(op='avisos', limite=500), dict(op='agentes'))
        return a, g['sesiones']

    async def seguir(self, aviso):
        """Llama a aviso() cada vez que el gateway anuncia un cambio. Si se cae, se vuelve a suscribir."""
        while True:
            with contextlib.suppress(OSError, ValueError):
                r, w = await asyncio.open_unix_connection(self.ruta, limit=1 << 20)
                try:
                    w.write(b'{"op":"suscribir"}\n')
                    while await r.readline():
                        aviso()
                finally:
                    w.close()
                    aviso()
            await asyncio.sleep(2)


class Enlace:
    def __init__(self, rutas, cfg, clave, reloj=time.time, azar=random.random, dormir=asyncio.sleep, al_estado=None, luces=None):
        self.cfg, self.clave, self.reloj, self.azar, self.dormir = cfg, clave, reloj, azar, dormir
        self.m, self.mem, self.cambio = Monitor(rutas.socket), Memoria(rutas.datos / 'enlace-echo.db'), asyncio.Event()
        self.ruta_estado, self.al_estado, self.conexiones = rutas.ejecucion / 'enlace-echo.estado', al_estado, 0
        self.latido, self.vivo, self.releer = LATIDO, VIVO, RELEER
        self.ext, self.sesiones = 0, []
        self.luces, self.cambio_luces, self.ordenes, self.casa = luces, asyncio.Event(), set(), None
        if luces:
            luces.al_cambio = self.cambio_luces.set

    def estado(self, texto):
        REG.info('%s', texto)
        with contextlib.suppress(OSError):
            escribir(self.ruta_estado, json.dumps(dict(estado=texto, t=self.reloj()), ensure_ascii=False))
        if self.al_estado:
            self.al_estado(texto)

    async def _actual(self):
        """{n: aviso}, o None si el gateway no responde."""
        try:
            avisos, sesiones = await self.m.leer()
            self.sesiones = sesiones
            return self.mem.lista(avisos, sesiones, self.reloj(), self.cfg.get('proyecto', True), self.ext)
        except (OSError, ValueError, KeyError, TypeError, ErrorEnlace, TimeoutError) as e:
            REG.warning('el gateway no responde (%s)', type(e).__name__)
            return None

    def _foto(self, lista):
        return dict(m='instantanea', rev=self.mem.rev(), avisos=[lista[k] for k in sorted(lista)])

    async def _enviar(self, w, dicho):
        """Envía solo lo que cambió. dicho: {n: rev} de lo que el Echo ya sabe, o None si no se fía de nada."""
        lista = await self._actual()
        if lista is not None and self.ext >= 2:
            ag = self.mem.agentes(self.sesiones, self.reloj(), self.cfg.get('proyecto', True))
            # la edad cambia sola; solo cuenta como cambio el estado, el proyecto o el progreso
            clave = json.dumps([{k: v for k, v in x.items() if k != 'edad'} for x in ag])
            if dicho is None or clave != getattr(self, '_ag_dicho', None):
                await mandar(w, dict(m='agentes', rev=self.mem.sube(), sesiones=ag))
                self._ag_dicho = clave
        if lista is None:
            if dicho is not None:
                await mandar(w, dict(m='monitor', ok=False))
            return None
        if dicho is None:
            await mandar(w, self._foto(lista))
        else:
            for n in sorted(lista, key=lambda n: lista[n]['rev']):
                if dicho.get(n) != lista[n]['rev']:
                    await mandar(w, dict(m='aviso', aviso=lista[n]))
            for n in dicho.keys() - lista.keys():
                await mandar(w, dict(m='quitar', id=n, rev=self.mem.sube()))
        return {n: a['rev'] for n, a in lista.items()}

    def _maneja(self, si):
        """Conecta con los aparatos o los suelta. Muchos admiten pocas conexiones: si el Echo ya los maneja, esta laptop no debe ocuparlas."""
        if si and self.luces and (self.casa is None or self.casa.done()):
            self.casa = asyncio.create_task(self.luces.correr())
        elif not si and self.casa:
            self.casa.cancel()
            self.casa = None
            REG.info('el Echo maneja sus aparatos; esta laptop los suelta')

    async def _luces(self, w):
        """Nombres y estados de los aparatos cada vez que cambian."""
        while True:
            self.cambio_luces.clear()
            await mandar(w, dict(m='luces', lights=self.luces.estado()))
            await asyncio.sleep(.15)        # varios cambios seguidos van en un solo mensaje
            await self.cambio_luces.wait()

    async def _luz(self, w, m):
        bien, texto = await self.luces.orden(m)
        if not bien:
            REG.warning('aparatos: %s', texto)
        if type(m.get('n')) is int:         # lo pidió la voz y espera respuesta
            await mandar(w, dict(m='luz_res', n=m['n'], ok=bien, texto=texto))
        self.cambio_luces.set()             # también si falló: la pantalla ya había pintado el cambio

    def _orden_luz(self, w, m):
        if len(self.ordenes) >= ORDENES:
            self.cambio_luces.set()
            return
        t = asyncio.create_task(self._luz(w, m))
        self.ordenes.add(t)

        def acaba(t):
            self.ordenes.discard(t)
            if not t.cancelled() and t.exception():
                REG.warning('aparatos: %s', type(t.exception()).__name__)
        t.add_done_callback(acaba)

    async def _escuchar(self, r, w):
        while True:
            m = await recibir(r, self.vivo)
            op = m.get('m')
            if op == 'recibido' and isinstance(m.get('rev'), int): self.mem.mostrado(m['rev'])
            elif op == 'leido' and isinstance(m.get('id'), int): self.mem.leido(m['id'])
            elif op == 'leido' and isinstance(m.get('hasta'), int): self.mem.leidos(m['hasta'])
            elif op == 'luz' and self.luces and isinstance(m.get('id'), str): self._orden_luz(w, m)
            elif op == 'luces_propias': self._maneja(False)
            elif op != 'latido': raise ErrorEnlace('el Echo envió algo que no está permitido')

    async def _hablar(self, w):
        dicho, ultimo, repaso = None, time.monotonic(), False
        while True:
            self.cambio.clear()
            dicho = await self._enviar(w, dicho)
            espera = min(REPOSO + .3 if repaso else self.releer, max(.01, self.latido - (time.monotonic() - ultimo)))
            repaso = False
            try:
                async with asyncio.timeout(espera):
                    await self.cambio.wait()
                repaso = True               # un «terminó» se confirma dos segundos después
            except TimeoutError:
                pass
            if time.monotonic() - ultimo >= self.latido:
                await mandar(w, dict(m='latido'))
                ultimo = time.monotonic()

    async def conexion(self):
        ip, puerto = direccion(self.cfg['direccion'])
        r, w = await abrir(ip, puerto, self.cfg['id'], self.clave)
        tareas = []
        try:
            await mandar(w, dict(m='hola', v=1))
            h = await recibir(r, 10)
            if h.get('m') != 'hola' or h.get('v') != 1:
                raise ErrorEnlace('el Echo usa otra versión del enlace')
            self.ext = h['ext'] if isinstance(h.get('ext'), int) and 0 <= h['ext'] < 100 else 0     # 0: Echo anterior, solo lo de siempre
            self._ag_dicho = None
            self.conexiones += 1
            self.estado('conectado')
            tareas = [asyncio.create_task(self._escuchar(r, w)), asyncio.create_task(self._hablar(w))]
            self._maneja(h.get('luces') == 1)
            if self.luces and h.get('luces') == 1:
                tareas.append(asyncio.create_task(self._luces(w)))
            hechas, _ = await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
            for t in hechas:
                t.result()
        finally:
            tareas += self.ordenes
            for t in tareas:
                t.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)
            w.transport.abort()

    async def seguir(self):
        vigia = asyncio.create_task(self.m.seguir(self.cambio.set))
        fallos = 0
        try:
            while True:
                antes, piso = self.conexiones, 0
                try:
                    await self.conexion()
                except ssl.SSLError:
                    piso = ESPERA_CLAVE
                    self.estado('el Echo no acepta la clave de esta laptop')
                except (OSError, EOFError, TimeoutError, ValueError, ErrorEnlace) as e:
                    self.estado(str(e) if isinstance(e, ErrorEnlace) else 'sin conexión con el Echo')
                    piso = 10 if isinstance(e, ErrorEnlace) else 0
                fallos = 0 if self.conexiones > antes else fallos + 1
                await self.dormir(max(piso, min(60, 2 ** min(fallos, 6)) * (.8 + .4 * self.azar())))
        finally:
            casa = [self.casa] if self.casa else []
            for t in (vigia, *casa):
                t.cancel()
            await asyncio.gather(vigia, *casa, return_exceptions=True)
            self.mem.cerrar()


async def registrar(rutas, donde, codigo, nombre, claves, di=print):
    ip, puerto = direccion(donde)
    try:
        r, w = await abrir(ip, puerto, 'registro', psk_registro(codigo))
    except ssl.SSLError:
        raise ErrorEnlace('El Echo no acepta ese código. Comprueba que siga en pantalla y que no haya caducado.') from None
    except (OSError, TimeoutError):
        raise ErrorEnlace('El Echo no responde en esa dirección.') from None
    try:
        await mandar(w, dict(m='registro', nombre=nombre[:40]))
        di('Confirma el registro en la pantalla del Echo Show.')
        m = await recibir(r, 130)
        if m.get('m') == 'rechazada':
            raise ErrorEnlace('El registro se rechazó en el Echo.')
        ident, clave = m.get('id'), m.get('clave')
        if m.get('m') != 'clave' or not isinstance(ident, str) or len(ident) != 16 or not isinstance(clave, str) or len(clave) != 64:
            raise ErrorEnlace('El Echo respondió algo inesperado.')
        await asyncio.to_thread(claves.guardar, bytes.fromhex(clave).hex().encode())
        Config(rutas).guardar(direccion=f'{ip}:{puerto}', id=ident, nombre=nombre[:40])
        await mandar(w, dict(m='guardada'))
        if (await recibir(r, 15)).get('m') != 'hecho':
            raise ErrorEnlace('El Echo no pudo guardar el registro. Repítelo.')
    except (EOFError, OSError, TimeoutError, ValueError):
        raise ErrorEnlace('El registro se canceló o caducó.') from None
    finally:
        w.transport.abort()
    mem = Memoria(rutas.datos / 'enlace-echo.db')
    mem.olvidar()
    mem.cerrar()


async def pasar(cfg, clave, aparatos):
    """Entrega al Echo la lista de aparatos con sus claves, por el enlace cifrado. El Echo la guarda y desde entonces no necesita ninguna laptop. No hay manera de pedírsela de vuelta."""
    ip, puerto = direccion(cfg['direccion'])
    try:
        r, w = await abrir(ip, puerto, cfg['id'], clave)
    except ssl.SSLError:
        raise ErrorEnlace('El Echo no acepta la clave de esta laptop. Regístrala otra vez.') from None
    except (OSError, TimeoutError):
        raise ErrorEnlace('El Echo no responde en ' + ip + '. Si cambió de dirección, regístralo de nuevo.') from None
    try:
        await mandar(w, dict(m='hola', v=1))
        if (await recibir(r, 10)).get('tuya') != 1:
            raise ErrorEnlace('El Echo tiene una versión que todavía necesita la laptop. Actualízalo a Rory Home OS 0.2.4.')
        for i, a in enumerate(aparatos or [None]):
            await mandar(w, dict(m='tuya', i=i, de=len(aparatos), **({'ap': a} if a else {})))       # «ap», siempre el último
            while (m := await recibir(r, 15)).get('m') != 'tuya_res':
                pass
            if not m.get('ok') or m.get('i') != i:
                raise ErrorEnlace('El Echo no pudo guardar los aparatos. Conserva los que tenía.')
        if m.get('fin') is not True:
            raise ErrorEnlace('El Echo no terminó de guardar los aparatos.')
    except (EOFError, OSError, TimeoutError, ValueError):
        raise ErrorEnlace('Se cortó la conexión con el Echo antes de terminar.') from None
    finally:
        w.transport.abort()


def pasar_aparatos(rutas, claves, quitar):
    from . import tuya
    cfg, clave = Config(rutas).d, claves.leer()
    if not clave or not cfg.get('id') or not cfg.get('direccion'):
        raise ErrorEnlace('Esta laptop no está registrada. Usa: rory-enlace-echo registrar IP_DEL_ECHO')
    alm = tuya.Almacen(rutas)
    lista = [] if quitar else tuya.para_echo(alm.leer(), alm.leer_sitios())
    if not lista and not quitar:
        raise ErrorEnlace('No hay aparatos vinculados que se puedan manejar. Usa: rory-tuya qr')
    if len(lista) > APARATOS:
        raise ErrorEnlace(f'Al Echo le caben {APARATOS} aparatos y hay {len(lista)}. Oculta los que no uses con «rory-tuya ocultar».')
    ctl = ['systemctl', '--user', '--quiet']
    # El Echo atiende una sola conexión por laptop: el servicio se aparta mientras tanto.
    activo = subprocess.run([*ctl, 'is-active', SERVICIO]).returncode == 0
    if activo:
        subprocess.run([*ctl, 'stop', SERVICIO], check=True)
    try:
        asyncio.run(pasar(cfg, bytes.fromhex(clave.decode()), lista))
    finally:
        if activo:
            subprocess.run([*ctl, 'start', SERVICIO])
    return [a['nom'] for a in lista]


async def servir(rutas, claves):
    cfg, clave = Config(rutas).d, claves.leer()
    if not clave or not cfg.get('id') or not cfg.get('direccion'):
        raise ErrorEnlace('Esta laptop no está registrada. Usa: rory-enlace-echo registrar IP_DEL_ECHO')
    luces = None
    try:
        from . import tuya          # aquí, para que los avisos no dependan de las luces
        alm = tuya.Almacen(rutas)
        lista = alm.leer()
        luces = tuya.Tuya(lista, alm.leer_sitios(), alm.guardar_sitios) if lista else None
    except Exception as e:
        REG.warning('sin aparatos Tuya: %s', e)          # los avisos siguen aunque fallen las luces
    t = asyncio.create_task(Enlace(rutas, cfg, bytes.fromhex(clave.decode()), luces=luces).seguir())
    for s in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(s, t.cancel)
    with contextlib.suppress(asyncio.CancelledError):
        await t


def main():
    ap = argparse.ArgumentParser(prog='rory-enlace-echo', description='Envía los avisos de los agentes a Rory Home OS en el Echo Show.')
    sub = ap.add_subparsers(dest='orden', required=True)
    p = sub.add_parser('registrar', help='registra esta laptop con el código que muestra el Echo')
    p.add_argument('direccion')
    p.add_argument('--nombre', default=socket.gethostname())
    sub.add_parser('servir', help='mantiene el enlace (lo usa el servicio)')
    sub.add_parser('estado', help='dice si está registrada y conectada')
    sub.add_parser('borrar', help='olvida la clave de esta laptop')
    p = sub.add_parser('aparatos', help='pasa los aparatos Tuya al Echo, una sola vez, para que los maneje sin esta laptop')
    p.add_argument('--quitar', action='store_true', help='borra del Echo los aparatos y sus claves')
    p = sub.add_parser('proyecto', help='envía o no el nombre del proyecto')
    p.add_argument('valor', choices=('si', 'no'))
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    rutas = Rutas().crear()
    claves = ClaveCifrada(rutas)
    try:
        if a.orden == 'registrar':
            direccion(a.direccion)
            codigo = getpass.getpass('Código que muestra el Echo Show: ')
            asyncio.run(registrar(rutas, a.direccion, codigo, a.nombre, claves))
            print('Laptop registrada.')
        elif a.orden == 'servir':
            asyncio.run(servir(rutas, claves))
        elif a.orden == 'aparatos':
            nombres = pasar_aparatos(rutas, claves, a.quitar)
            print('El Echo ya maneja por su cuenta: ' + ', '.join(nombres) + '.' if nombres else 'Aparatos y claves borrados del Echo.')
        elif a.orden == 'proyecto':
            Config(rutas).guardar(proyecto=a.valor == 'si')
        elif a.orden == 'borrar':
            claves.borrar()
            Config(rutas).ruta.unlink(missing_ok=True)
            print('Clave borrada en esta laptop. Quítala también en el Echo: Ajustes › Avisos › Laptops registradas.')
        else:
            c = Config(rutas).d
            print('Registrada en', c['direccion']) if c.get('id') else print('Sin registrar')
            with contextlib.suppress(OSError, ValueError):
                e = json.loads((rutas.ejecucion / 'enlace-echo.estado').read_text())
                print('Último estado:', e['estado'], time.strftime('(%d/%m %H:%M)', time.localtime(e['t'])))
    except ErrorEnlace as e:
        sys.exit(str(e))


if __name__ == '__main__':
    main()
