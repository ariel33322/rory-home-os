"""Entrega los avisos al sistema de notificaciones del escritorio (D-Bus estándar). Cada aviso se envía como mucho una vez.

No decide cómo se ve ni si suena: eso lo hace el escritorio, que es quien conoce No molestar y la pantalla completa.
"""
import asyncio
import json
import logging
import time
from pathlib import Path

from .monitor import NOMBRES

REG = logging.getLogger('rory.escritorio')
APP = 'Rory AI Gateway'
CADUCA = 600      # un «terminó» de hace más de 10 minutos ya no se muestra
REPOSO = 2        # si la sesión sigue trabajando enseguida, no había terminado
GRUPO = dict(fin='fin', fallo='error', limite='error', interrumpida='error', pregunta='permiso', permiso='permiso', permiso_vencido='permiso', permiso_incierto='permiso')
ICONO = dict(fin='dialog-information', error='dialog-error', permiso='dialog-password')
TITULO = dict(fin='terminó una tarea', fallo='se detuvo por un error', limite='alcanzó su límite de uso', interrumpida='se interrumpió', pregunta='espera tu respuesta', permiso='pide autorización',
              permiso_vencido='sigue esperando tu autorización', permiso_incierto='pidió autorización (sin confirmar)')
FDN = ('org.freedesktop.Notifications', '/org/freedesktop/Notifications', 'org.freedesktop.Notifications')


def tono(nombre):
    """'tema/sonido' de /usr/share/sounds, o la ruta completa de un archivo de audio. None si no existe."""
    p = Path(nombre) if nombre.startswith('/') else Path('/usr/share/sounds') / Path(nombre).parent / 'stereo' / (Path(nombre).name + '.oga')
    return str(p) if '..' not in p.parts and p.suffix in ('.oga', '.ogg', '.wav', '.mp3', '.flac') and p.is_file() else None


class Escritorio:
    def __init__(self, monitor, cfg, reloj=time.time, bus=None):
        self.m, self.db, self.cfg, self.reloj, self.sin_bus = monitor, monitor.db, cfg, reloj, 0
        self.bus = bus or self._bus

    @staticmethod
    async def _bus(*a):
        """busctl sin autoarranque: si nadie recibe notificaciones falla al momento, sin despertar a ningún daemon."""
        p = await asyncio.create_subprocess_exec('busctl', '--user', '--auto-start=no', '--timeout=4s', '--json=short', 'call', '--', *map(str, a),
                                                 stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            sal, _ = await asyncio.wait_for(p.communicate(), 6)
        except BaseException:
            p.kill()
            raise
        if p.returncode:
            raise OSError('D-Bus')
        return (json.loads(sal or b'{}') or {}).get('data', [None])

    async def dueno(self):
        try:
            return (await self.bus('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetNameOwner', 's', FDN[0]))[0]
        except (OSError, ValueError, TimeoutError):
            return None

    async def notificar(self, dueno, tipo, titulo, cuerpo):
        g = GRUPO[tipo]
        son = tono(self.cfg['tono_' + g]) if self.cfg['sonidos'][g] and self.cfg['volumen'] > 0 else None
        hints = ['urgency', 'y', 1, 'category', 's', 'rory.' + g, 'x-rory-segundos', 'i', self.cfg['segundos'] * (2 if g != 'fin' else 1)]
        hints += ['sound-file', 's', son, 'x-rory-volumen', 'd', self.cfg['volumen']] if son else ['suppress-sound', 'b', 'true']
        r = await self.bus(dueno, *FDN[1:], 'Notify', 'susssasa{sv}i', APP, 0, ICONO[g], titulo, cuerpo.translate({60: None, 62: None, 38: '+'}), 0, len(hints) // 3, *hints, -1)
        return r[0]

    def _pon(self, i, v): self.db.execute('UPDATE avisos SET escritorio=? WHERE id=?', (v, i))

    def _trabaja(self, a):
        s = self.m.sesiones.get((a['laptop'], a['agente'], a['sesion']))
        return bool(s) and s['estado'] == 'trabajando' and s['t'] >= a['t']

    def _pendientes(self):
        """Descarta lo que ya no merece aviso y devuelve lo que hay que mostrar ahora."""
        ahora, sal = self.reloj(), []
        for a in map(dict, self.db.execute("SELECT * FROM avisos WHERE escritorio='' ORDER BY id").fetchall()):
            suelto = a['permiso'] is None
            if not self.cfg['activo'] or not self.cfg['tipos'][a['tipo']] or a['estado'] == 'resuelto' or (suelto and (ahora - a['t'] > CADUCA or self._trabaja(a))):
                self._pon(a['id'], 'omitido')
            elif not suelto or ahora - a['t'] >= REPOSO:
                sal.append(a)
        return sal

    async def pasada(self):
        ahora = self.reloj()
        pend = self._pendientes() if ahora >= self.sin_bus else []
        dueno = await self.dueno() if pend else None
        if pend and not dueno:
            self.sin_bus = ahora + 5      # sin escritorio todavía: se reintenta sin prisa
        for a in pend if dueno else ():
            self._pon(a['id'], 'enviado')  # antes de enviar: si algo falla a medias, mejor perder uno que repetirlo
            hora = time.strftime('%H:%M', time.localtime(a['t']))
            cuerpo = f'Proyecto: {a["proyecto"] or "sin nombre"}\nLaptop: {a["laptop"]} · {hora}'
            det = a['texto'].split('desde hace ')[-1] if a['tipo'] == 'permiso_vencido' else ''
            try:
                n = await self.notificar(dueno, a['tipo'], f'{NOMBRES[a["agente"]]} {TITULO[a["tipo"]]}' + (f' ({det})' if det else ''), cuerpo)
                self._pon(a['id'], f'{dueno} {n}')
                REG.info('mostrado %s: %s', a['id'], a['tipo'])
            except (OSError, ValueError, TimeoutError) as e:
                REG.warning('no se pudo mostrar %s: %s', a['id'], type(e).__name__)
        await self._cerrar()

    async def _cerrar(self):
        """Retira lo que ya no hace falta: permiso contestado, sesión en marcha otra vez o un aviso más nuevo de la misma sesión."""
        vistos = set()
        for a in map(dict, self.db.execute("SELECT * FROM avisos WHERE escritorio LIKE ':%' ORDER BY id DESC").fetchall()):
            k = (a['laptop'], a['agente'], a['sesion'])
            if a['estado'] == 'resuelto' or k in vistos or (a['permiso'] is None and self._trabaja(a)):
                self._pon(a['id'], 'cerrado')
                dueno, n = a['escritorio'].split()
                try:
                    if await self.dueno() == dueno:      # otro proceso numeraría desde cero: no se cierra lo ajeno
                        await self.bus(dueno, *FDN[1:], 'CloseNotification', 'u', n)
                except (OSError, ValueError, TimeoutError):
                    pass
            vistos.add(k)

    async def probar(self, tipo, laptop):
        dueno = await self.dueno()
        if not dueno:
            raise ValueError('ningún programa está recibiendo notificaciones en el escritorio')
        await self.notificar(dueno, tipo, f'Claude Code {TITULO[tipo]}', f'Proyecto: prueba\nLaptop: {laptop} · {time.strftime("%H:%M")}')
        return {}

    async def seguir(self):
        while True:
            await self.pasada()
            await asyncio.sleep(1)
