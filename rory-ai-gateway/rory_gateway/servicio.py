"""Servicio local: JSON por líneas en un socket Unix 0600. No abre ningún puerto de red."""
import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
import struct

from . import VERSION
from .ajustes import Ajustes, ASISTENTES, Rutas
from .chats import Chats
from .claves import Claves
from .cuotas import CuotaAntigravity
from .escritorio import GRUPO, Escritorio
from .hooks_claude import HooksClaude
from .monitor import Monitor
from .proveedores import CLAVE_DE, ErrorIA
from .sondas import SondaClaude, VigiaCodex

MAXIMO = 128 * 1024
REG = logging.getLogger('rory.servicio')


class Servicio:
    def __init__(self, rutas=None, codex=True):
        self.rutas = (rutas or Rutas()).crear()
        self.ajustes, self.claves = Ajustes(self.rutas), Claves(self.rutas)
        self.laptop = self.ajustes.d['monitor']['laptop'] or socket.gethostname()
        self.chats = Chats(self.rutas, self.ajustes, self.claves)
        self.oyentes, self.claude, self.codex = set(), SondaClaude(), VigiaCodex(self._de_codex) if codex else None
        self.monitor = Monitor(self.rutas.datos / 'monitor.db', self.ajustes.d['monitor'], self._sonda, self._emitir)
        self.escritorio = Escritorio(self.monitor, self.ajustes.d['escritorio'])
        self.cuota, self._tareas = CuotaAntigravity(), set()

    def _sonda(self, laptop, agente, sesion):
        if laptop != self.laptop:
            return None
        return self.claude(sesion) if agente == 'claude' else self.codex(sesion) if agente == 'codex' and self.codex else None

    async def _cuota_antigravity(self, sesion):
        cuando = await self.cuota.restablece()
        if cuando:
            self.monitor.poner_restablece('antigravity', sesion, cuando)

    def _de_codex(self, e): self.monitor.suceso(dict(e, laptop=self.laptop))

    def _emitir(self, a):
        for q in list(self.oyentes):
            if q.full():
                q.get_nowait()
            q.put_nowait(a)

    # ---------- operaciones ----------
    def estado(self):
        a = {}
        for k in ASISTENTES:
            c = self.ajustes.d['asistentes'][k]
            a[k] = dict(c, clave=self.claves.tiene(CLAVE_DE[k]), uso_hoy=self.chats.h[k].uso_hoy())
        return dict(version=VERSION, laptop=self.laptop, facturacion=self.ajustes.d['facturacion']['autorizada'], asistentes=a, monitor=self.ajustes.d['monitor'], escritorio=self.ajustes.d['escritorio'],
                    codex_conectado=bool(self.codex and self.codex.conectado))

    def simple(self, p):
        op, a = p.get('op'), p.get('asistente')
        if op == 'estado': return self.estado()
        if op == 'evento':
            e = p['evento']
            self.monitor.suceso(dict(e, laptop=self.laptop))
            if e.get('agente') == 'antigravity' and e.get('tipo') == 'limite':
                t = asyncio.get_running_loop().create_task(self._cuota_antigravity(e['sesion']))
                self._tareas.add(t); t.add_done_callback(self._tareas.discard)
            return {}
        if op == 'configurar': return self.ajustes.cambiar(p.get('seccion'), p.get('cambios'))
        if op == 'conversaciones': return self.chats.historial(a).lista()
        if op == 'mensajes': return self.chats.historial(a).mensajes(p['conversacion'])
        if op == 'borrar':
            self.chats.cancelar(a, p['conversacion'])
            return self.chats.historial(a).borrar(p['conversacion'])
        if op == 'cancelar': return self.chats.cancelar(a, p.get('conversacion'))
        if op == 'avisos': return self.monitor.avisos(min(int(p.get('limite', 100)), 500))
        if op == 'leer': return self.monitor.leer(int(p['hasta']))
        if op == 'agentes': return dict(sesiones=sorted(self.monitor.sesiones.values(), key=lambda s: -s['t']), permisos=self.monitor.abiertos())
        raise ValueError('operación desconocida')

    async def atender(self, r, w):
        async def di(o):
            w.write(json.dumps(o, ensure_ascii=False).encode() + b'\n')
            await w.drain()
        try:
            uid = struct.unpack('3i', w.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
            if uid != os.getuid():
                return
            while linea := await r.readline():
                try:
                    p = json.loads(linea)
                    if not isinstance(p, dict):
                        raise ValueError('se esperaba un objeto')
                    if p.get('op') == 'chat':
                        await self._chat(p, r, di)
                    elif p.get('op') == 'probar':
                        if p.get('tipo') not in GRUPO:
                            raise ValueError('tipo de aviso desconocido')
                        await di(dict(ok=True, datos=await self.escritorio.probar(p['tipo'], self.laptop)))
                    elif p.get('op') == 'suscribir':
                        return await self._suscribir(r, di)
                    else:
                        await di(dict(ok=True, datos=self.simple(p)))
                except ErrorIA as e:
                    await di(dict(ok=False, tipo='error', error=e.tipo, mensaje=e.mensaje, espera_s=e.espera_s))
                except (ValueError, KeyError, TypeError, RecursionError) as e:
                    await di(dict(ok=False, tipo='error', error='peticion', mensaje=str(e) if type(e) is ValueError else 'petición incompleta'))
        except (ConnectionError, ValueError):      # cliente que se va, o línea mayor que el máximo
            pass
        finally:
            w.close()

    async def _chat(self, p, r, di):
        async def corre():
            async with contextlib.aclosing(self.chats.enviar(p.get('asistente'), p.get('texto'), p.get('conversacion'))) as g:
                async for x in g:
                    await di(x)
        tarea, se_fue = asyncio.create_task(corre()), asyncio.create_task(r.read(1))
        try:
            await asyncio.wait((tarea, se_fue), return_when=asyncio.FIRST_COMPLETED)
            if not tarea.done():      # el cliente cerró (o habló encima): se interrumpe la respuesta
                tarea.cancel()
            try:
                await tarea
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                await di(dict(tipo='cancelado'))
        finally:
            tarea.cancel()
            se_fue.cancel()
            await asyncio.gather(tarea, se_fue, return_exceptions=True)

    async def _suscribir(self, r, di):
        q = asyncio.Queue(100)
        self.oyentes.add(q)
        fin = asyncio.create_task(r.read(1))
        try:
            await di(dict(ok=True, datos={}))
            while not fin.done():
                sig = asyncio.create_task(q.get())
                await asyncio.wait((sig, fin), return_when=asyncio.FIRST_COMPLETED)
                if not sig.done():
                    sig.cancel()
                    break
                await di(sig.result())
        finally:
            fin.cancel()
            self.oyentes.discard(q)

    async def _revisar(self):
        n = 0
        while True:
            self.monitor.revisar()
            if n % 3600 == 0:
                self.monitor.limpiar()
            n += 1
            await asyncio.sleep(1)

    async def _vigilar_hooks(self, cada=300):
        """Si nuestros hooks fallan tres veces seguidas, se retiran solos de Claude Code."""
        h, fallos = HooksClaude(self.rutas), 0
        while True:
            error = await asyncio.to_thread(h.comprobar) if h.marca.exists() and h.instalados() else None
            fallos = fallos + 1 if error else 0
            if error:
                REG.warning('comprobación de hooks: %s (%s de 3)', error, fallos)
            if fallos >= 3:
                h.quitar()
                REG.error('hooks retirados de Claude Code; configuración anterior restaurada')
                fallos = 0
            await asyncio.sleep(10 if fallos else cada)

    async def correr(self, listo=None):
        s = self.rutas.socket
        if s.exists():
            with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as c:
                c.connect(str(s))
                raise SystemExit('El gateway ya está en marcha')
            s.unlink()
        vieja = os.umask(0o177)
        try:
            srv = await asyncio.start_unix_server(self.atender, str(s), limit=MAXIMO)
        finally:
            os.umask(vieja)
        fin = asyncio.Event()
        for x in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(ValueError, RuntimeError):
                asyncio.get_running_loop().add_signal_handler(x, fin.set)
        self.parar = fin.set
        tareas = [asyncio.create_task(self._revisar()), asyncio.create_task(fin.wait()), asyncio.create_task(self._vigilar_hooks()), asyncio.create_task(self.escritorio.seguir())] + ([asyncio.create_task(self.codex.seguir())] if self.codex else [])
        if listo:
            listo()
        try:
            hechas, _ = await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
            for h in hechas:
                h.result()
        finally:
            srv.close()
            for a in ASISTENTES:
                self.chats.cancelar(a)
            for t in tareas:
                t.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)
            srv.close_clients()
            await asyncio.sleep(0)
            self.chats.cerrar()
            self.monitor.cerrar()
            s.unlink(missing_ok=True)
