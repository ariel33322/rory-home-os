"""Hora de vuelta de la cuota de la cuenta, preguntada al propio cliente y solo cuando ya avisó de un límite.

Antigravity: `agy usage --json` (antigravity.google/docs/cli/commands/usage) da, por grupo de modelos, cada límite (semanal o de 5 horas),
la fracción que queda y cuándo se restablece. Es la cuota de la cuenta; el presupuesto de una ejecución (Stop con
MAX_TOKEN_BUDGET_EXCEEDED) es otra cosa y nunca pasa por aquí. Solo se lee: no inicia conversaciones ni consume cuota."""
import asyncio
import datetime
import json
import os
import shutil
import time

CADA = 600.0     # como mucho una consulta cada 10 minutos


def agy():
    return shutil.which('agy') or next((p for p in (os.path.expanduser('~/.local/bin/agy'),) if os.access(p, os.X_OK)), None)


def de_usage(d, ahora=None):
    """Del JSON de `agy usage --json`: la hora (epoch) en que vuelve el límite agotado, o None si no hay ninguno agotado o no se entiende."""
    ahora = time.time() if ahora is None else ahora
    try:
        grupos = d['command']['data']['groups']
    except (KeyError, TypeError):
        return None
    agotados = []
    for g in grupos if isinstance(grupos, list) else ():
        for b in (g.get('buckets') or []) if isinstance(g, dict) else ():
            f, r = b.get('remaining_fraction'), b.get('reset_time')
            if isinstance(f, (int, float)) and f <= 0.01 and isinstance(r, str):
                try:
                    t = datetime.datetime.fromisoformat(r.replace('Z', '+00:00')).timestamp()
                except ValueError:
                    continue
                if ahora < t < ahora + 40 * 86400:
                    agotados.append(t)
    return min(agotados) if agotados else None      # vuelve a poder trabajar cuando se libera el primero


class CuotaAntigravity:
    def __init__(self, programa=None, reloj=time.monotonic):
        self.programa, self.reloj, self.ultimo, self.cache = programa or agy(), reloj, -1e9, None

    async def restablece(self):
        if not self.programa:
            return None
        if self.reloj() - self.ultimo < CADA:
            return self.cache
        self.ultimo = self.reloj()
        try:
            p = await asyncio.create_subprocess_exec(self.programa, 'usage', '--json', stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                     stderr=asyncio.subprocess.DEVNULL)
            try:
                out, _ = await asyncio.wait_for(p.communicate(), 30)
            except TimeoutError:
                p.kill(); await p.wait()
                return None
            self.cache = de_usage(json.loads(out[:1 << 20])) if p.returncode == 0 else None
        except (OSError, ValueError):
            self.cache = None
        return self.cache
