"""Estado real de las sesiones de esta laptop. Solo lectura; nunca se piden ni guardan textos, órdenes ni respuestas."""
import asyncio
import hashlib
import json
import os
import time
from pathlib import Path

# Límites de la cuenta (vuelven a una hora que Codex sabe) y topes de gasto de API. El presupuesto de una sesión no es la cuota de la cuenta.
LIMITES = ('usageLimitExceeded', 'rateLimitExceeded', 'apiKeySpendLimitExceeded', 'projectSpendLimitExceeded', 'organizationSpendLimitExceeded', 'gatewaySpendLimitExceeded')
CUENTA = ('usageLimitExceeded', 'rateLimitExceeded')
PRESUPUESTO = dict(sessionBudgetExceeded='presupuesto de la sesión agotado', contextWindowExceeded='contexto de la sesión lleno')


def id_sesion(agente, sesion):
    """Mismo resumen que calcula bin/rory-agente-evento."""
    return hashlib.sha256(f'{agente}:{sesion}'.encode()).hexdigest()[:16]


def es_pregunta(texto):
    """La respuesta acaba en pregunta. Se calcula aquí y solo se conserva el sí o no. Igual que en bin/rory-agente-evento."""
    return str(texto or '').rstrip(' \n\t*_`)"»”').endswith('?')


def _vive(pid, inicio):
    """El PID existe, es nuestro y es el mismo proceso (no uno posterior que reutilizó el número)."""
    try:
        p = Path('/proc') / str(int(pid))
        if p.stat().st_uid != os.getuid():
            return False
        return not inicio or (p / 'stat').read_text().rsplit(')', 1)[1].split()[19] == str(inicio)
    except (OSError, ValueError, IndexError):
        return False


class SondaClaude:
    """~/.claude/sessions/*.json: estado que escribe Claude Code. No está documentado; si cambia, se responde «no se sabe»."""

    def __init__(self, carpeta=None):
        self.dir = Path(carpeta or Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'sessions')

    def __call__(self, sesion):
        if not self.dir.is_dir():
            return None
        legible = True
        for f in self.dir.glob('*.json'):
            try:
                if f.stat().st_size > 262144:
                    legible = False
                    continue
                d = json.loads(f.read_bytes())
                if id_sesion('claude', d['sessionId']) != sesion:
                    continue
                if not _vive(d['pid'], d.get('procStart')):
                    continue      # un cierre forzado deja el archivo en «waiting»
                est = {'waiting': 'esperando', 'busy': 'ocupada', 'idle': 'libre'}.get(d.get('status'))
                t = d.get('statusUpdatedAt')
                return (est, t / 1000 if isinstance(t, (int, float)) else None) if est else None
            except FileNotFoundError:
                continue
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                legible = False
        # Si todos los archivos se entienden y ninguno es de esta sesión, ya se cerró. Si alguno no se entiende, no se sabe.
        return ('muerta', None) if legible else None


class VigiaCodex:
    """Sigue las sesiones del servidor local de Codex (app-server, protocolo experimental). Solo métodos de lectura."""
    PERMITIDOS = ('initialize', 'thread/loaded/list', 'thread/read', 'thread/turns/list', 'account/rateLimits/read')   # comprobados con generate-json-schema de 0.179

    def __init__(self, suceso, ruta=None, cada=2.0):
        self.suceso, self.cada = suceso, cada
        self.ruta = Path(ruta or Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'app-server-control/app-server-control.sock')
        self.s, self.conectado, self.completa, self.n = {}, False, False, 0

    def __call__(self, sesion):
        if not self.conectado:
            return None
        f = self.s.get(sesion)
        if not f and self.completa:
            return 'muerta', None      # Codex responde y ya no la tiene abierta
        return (f['estado'], f['desde']) if f and f['estado'] else None

    async def _rpc(self, w, metodo, p):
        assert metodo in self.PERMITIDOS
        self.n += 1
        await w.send(json.dumps(dict(jsonrpc='2.0', id=self.n, method=metodo, params=p)))
        async with asyncio.timeout(10):
            while True:
                d = json.loads(await w.recv())
                if d.get('id') == self.n and 'method' not in d:
                    return d.get('result')

    async def seguir(self):
        from websockets.asyncio.client import unix_connect
        while True:
            try:
                if self.ruta.is_socket():
                    async with unix_connect(str(self.ruta), 'ws://localhost/', compression=None, open_timeout=5, max_size=8 << 20) as w:
                        await self._rpc(w, 'initialize', dict(clientInfo=dict(name='rory_ai_gateway', title='Rory AI Gateway', version='0.3.0')))
                        await w.send('{"jsonrpc":"2.0","method":"initialized"}')
                        while True:
                            await self.pasada(w)
                            self.conectado = True
                            await asyncio.sleep(self.cada)
            except asyncio.CancelledError:
                raise
            except Exception:      # cerrado, incompatible o sin responder: se deja de afirmar nada y se reintenta
                pass
            self.conectado = False
            await asyncio.sleep(10)

    async def _restablece(self, w):
        """Hora (epoch) en que vuelve el límite agotado, según el propio Codex. None si no la da o no se entiende."""
        try:
            r = await self._rpc(w, 'account/rateLimits/read', {})
            lim = (r or {}).get('rateLimits') or {}
            vent = [v for v in (lim.get('primary'), lim.get('secondary')) if isinstance(v, dict) and isinstance(v.get('resetsAt'), (int, float))]
            llenas = [v for v in vent if (v.get('usedPercent') or 0) >= 100] or ([max(vent, key=lambda v: v.get('usedPercent') or 0)] if vent else [])
            return float(max(v['resetsAt'] for v in llenas)) if llenas else None
        except (OSError, TimeoutError, ValueError, TypeError, AttributeError):
            return None

    async def _turno(self, w, hilo, vista='notLoaded'):
        r = await self._rpc(w, 'thread/turns/list', dict(threadId=hilo, limit=1, sortDirection='desc', itemsView=vista))
        return (r.get('data') or [None])[0] if r else None

    async def pasada(self, w):
        r = await self._rpc(w, 'thread/loaded/list', {})
        if r is None:
            raise OSError('Codex no entiende la consulta')
        self.completa = not r.get('nextCursor') and len(r.get('data', [])) <= 50
        vistos = set()
        for hilo in r.get('data', [])[:50]:
            q = await self._rpc(w, 'thread/read', dict(threadId=hilo, includeTurns=False))
            h = (q or {}).get('thread')
            if not h:
                self.completa = False
                continue
            i, st, t = id_sesion('codex', hilo), h.get('status') or {}, time.time()
            vistos.add(i)
            banderas = st.get('activeFlags') or []
            est = ('esperando' if 'waitingOnApproval' in banderas else 'pregunta' if 'waitingOnUserInput' in banderas else 'ocupada') if st.get('type') == 'active' \
                else 'libre' if st.get('type') in ('idle', 'systemError') else None
            turno, f = await self._turno(w, hilo), self.s.get(i)
            base = dict(agente='codex', sesion=i, proyecto=Path(h.get('cwd') or '').name, t=t)
            marca = (turno.get('id'), turno.get('status')) if turno else None
            if f is None:      # primera vez: se toma nota sin anunciar lo ya pasado
                f = self.s[i] = dict(estado=est, desde=t, marca=marca)
                if est == 'esperando':
                    self.suceso(dict(base, tipo='permiso'))
                elif est == 'pregunta':
                    self.suceso(dict(base, tipo='pregunta'))
                continue
            if marca != f['marca'] and marca and marca[1] != 'inProgress':
                info = (turno.get('error') or {}).get('codexErrorInfo')
                info = info if isinstance(info, str) else next(iter(info), '') if isinstance(info, dict) else ''
                tipo = dict(completed='fin', interrupted='interrupcion').get(marca[1]) or ('limite' if info in LIMITES else 'fallo')
                if info in PRESUPUESTO:
                    info = PRESUPUESTO[info]
                extra = {}
                if tipo == 'fin':
                    ms = turno.get('durationMs')
                    ult = [x for x in ((await self._turno(w, hilo, 'summary')) or {}).get('items', []) if x.get('type') == 'agentMessage']
                    extra = dict(duracion=ms / 1000 if isinstance(ms, (int, float)) else None, pregunta=bool(ult) and es_pregunta(ult[-1].get('text')))
                if tipo == 'limite' and info in CUENTA:
                    extra['restablece'] = await self._restablece(w)
                self.suceso(dict(base, tipo=tipo, detalle=info, **extra))
            elif est != f['estado']:
                if est == 'esperando':
                    self.suceso(dict(base, tipo='permiso'))
                elif est == 'pregunta':
                    self.suceso(dict(base, tipo='pregunta'))
                elif est == 'ocupada' and f['estado'] == 'libre':
                    self.suceso(dict(base, tipo='turno'))
                elif est == 'libre':      # sesión efímera: Codex no dice cómo acabó, así que no se anuncia
                    self.suceso(dict(base, tipo='reposo'))
            if est != f['estado']:
                f.update(estado=est, desde=t)
            f['marca'] = marca or f['marca']
        for i in set(self.s) - vistos:
            del self.s[i]
            self.suceso(dict(agente='codex', sesion=i, tipo='cierre'))
