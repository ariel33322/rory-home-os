"""Los tres chats. Cada asistente tiene su historial, su modelo y su cuenta de uso."""
import asyncio

from .ajustes import ASISTENTES
from .historial import Historial
from .proveedores import ErrorIA, Uso, elegir


class Chats:
    def __init__(self, rutas, ajustes, claves, elegir=elegir):
        self.ajustes, self.claves, self.elegir = ajustes, claves, elegir
        (rutas.datos / 'chats').mkdir(mode=0o700, exist_ok=True)
        self.h = {a: Historial(rutas.datos / 'chats' / f'{a}.db', a) for a in ASISTENTES}
        self.activos = {}

    def cerrar(self):
        for h in self.h.values():
            h.cerrar()

    def historial(self, a):
        if a not in self.h:
            raise ValueError('asistente desconocido')
        return self.h[a]

    def cancelar(self, a, conv=None):
        t = [x for (b, c), x in self.activos.items() if b == a and conv in (None, c)]
        for x in t:
            x.cancel()
        return len(t)

    async def enviar(self, a, texto, conv=None):
        h, texto = self.historial(a), texto.strip() if isinstance(texto, str) else ''
        if not texto or len(texto) > 32000:
            raise ValueError('mensaje vacío o demasiado largo')
        if conv is not None and not h.existe(conv):
            raise ValueError('esa conversación no existe en este asistente')
        if (a, conv) in self.activos:
            raise ValueError('ya hay una respuesta en curso en esta conversación')
        cfg = dict(self.ajustes.d['asistentes'][a])
        real, u = cfg['modo'] != 'simulado', h.uso_hoy()
        ia = self.elegir(a, self.ajustes, self.claves)
        if real and u['entrada'] + u['salida'] >= cfg['tope_diario_tokens']:
            raise ErrorIA('tope', f'{cfg["nombre"]} llegó al tope diario que configuraste')
        conv = conv or h.crear(texto.splitlines()[0])
        self.activos[a, conv] = asyncio.current_task()
        pregunta, partes, modelo, estado = h.agregar(conv, 'user', texto, 'en_curso'), [], cfg['modelo'] if real else 'simulado', 'fallido'
        try:
            yield dict(tipo='inicio', asistente=a, conversacion=conv, simulado=not real)
            ctx = h.contexto(conv, cfg['contexto_mensajes'], cfg['contexto_caracteres'])
            async for p in ia.transmitir(cfg['nombre'], ctx, sistema=cfg['sistema'], modelo=cfg['modelo'], max_tokens=cfg['max_tokens'], esfuerzo=cfg['esfuerzo']):
                if isinstance(p, Uso):
                    if real:
                        h.sumar_uso(p.entrada, p.salida)
                elif p:
                    partes.append(p)
                    yield dict(tipo='texto', texto=p)
            estado = 'completo' if partes else 'fallido'
            yield dict(tipo='fin', conversacion=conv)
        finally:
            # Cancelación, error o corte: se conserva lo que ya se había dicho, marcado como incompleto.
            self.activos.pop((a, conv), None)
            h.marcar(pregunta, 'completo' if partes else 'fallido')
            if partes:
                h.agregar(conv, 'assistant', ''.join(partes), 'completo' if estado == 'completo' else 'interrumpido', modelo)
