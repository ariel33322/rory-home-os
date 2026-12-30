"""Añade y quita los hooks informativos en settings.json de Claude Code sin tocar nada más."""
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from .ajustes import escribir

PLANTILLA = Path(__file__).resolve().parents[1] / 'integracion/claude-hooks.json'
MARCA = 'rory-agente-evento'
LIMITE = 2.5     # Claude Code corta el hook a los 3 s


class HooksClaude:
    def __init__(self, rutas, ajustes=None):
        self.ruta = Path(ajustes or Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'settings.json').resolve()
        self.anterior, self.marca = rutas.config / 'claude-settings.anterior.json', rutas.config / 'claude-hooks.sha256'

    @staticmethod
    def _nuestro(h): return isinstance(h, dict) and MARCA in str(h.get('command'))

    @staticmethod
    def _texto(d): return json.dumps(d, ensure_ascii=False, indent=2) + '\n'

    def _escribir(self, texto):
        modo = self.ruta.stat().st_mode & 0o777
        escribir(self.ruta, texto)
        self.ruta.chmod(modo)

    def _sin(self, d):
        """Copia de la configuración sin nuestros hooks; los demás quedan como estaban."""
        d = json.loads(json.dumps(d))
        hooks = d.get('hooks')
        for ev in list(hooks or ()):
            grupos = []
            for g in hooks[ev]:
                if any(map(self._nuestro, g.get('hooks', ()))):
                    g['hooks'] = [h for h in g['hooks'] if not self._nuestro(h)]
                    if not g['hooks']:
                        continue
                grupos.append(g)
            if grupos:
                hooks[ev] = grupos
            elif hooks[ev]:
                del hooks[ev]
        if hooks == {}:
            del d['hooks']
        return d

    def instalados(self):
        try:
            return MARCA in self.ruta.read_text()
        except OSError:
            return False

    def instalar(self):
        original = self.ruta.read_text()
        d = json.loads(original)
        if self.instalados():
            raise ValueError('los hooks ya están instalados')
        nuevo = json.loads(original)
        for ev, g in json.loads(PLANTILLA.read_text())['hooks'].items():
            nuevo.setdefault('hooks', {}).setdefault(ev, []).extend(g)
        if self._sin(nuevo) != d:
            raise ValueError('no se puede añadir sin alterar lo existente')
        escribir(self.anterior, original)
        texto = self._texto(nuevo)
        escribir(self.marca, hashlib.sha256(texto.encode()).hexdigest())
        self._escribir(texto)
        if error := self.comprobar():
            self.quitar()
            raise ValueError('hooks retirados: ' + error)

    def quitar(self):
        """Si nadie cambió el archivo desde la instalación vuelve byte a byte; si cambió, solo salen nuestros hooks."""
        if not self.instalados():
            return False
        actual = self.ruta.read_text()
        if self.marca.exists() and self.anterior.exists() and hashlib.sha256(actual.encode()).hexdigest() == self.marca.read_text():
            self._escribir(self.anterior.read_text())
        else:
            self._escribir(self._texto(self._sin(json.loads(actual))))
        self.marca.unlink(missing_ok=True)
        return True

    def comprobar(self):
        """Ejecuta el comando instalado igual que Claude Code. Devuelve el problema, o None si todo va bien."""
        try:
            cmds = {h['command'] for gs in json.loads(self.ruta.read_text()).get('hooks', {}).values() for g in gs for h in g['hooks'] if self._nuestro(h)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None      # archivo a medio escribir o ajeno: no es asunto de nuestros hooks
        for c in cmds:
            t = time.monotonic()
            try:
                r = subprocess.run(['/bin/sh', '-c', c], input=b'{"hook_event_name":"Comprobacion","session_id":"x"}', capture_output=True, timeout=LIMITE)
            except subprocess.TimeoutExpired:
                return 'el hook tarda demasiado'
            if r.returncode or r.stdout or r.stderr:
                return f'el hook falló (código {r.returncode}, {time.monotonic() - t:.1f} s)'
        return None
