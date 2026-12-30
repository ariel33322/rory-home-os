"""Rutas y ajustes. Aquí nunca se guardan claves (ver claves.py)."""
import copy
import json
import os
import tempfile
from pathlib import Path

VOCES = dict(gpt='ef_dora', claude='em_alex', gemini='es_ES-sharvard-medium:F')
ASISTENTES = ('gpt', 'claude', 'gemini')


def _asistente(nombre, modelo, sistema, voz):
    return dict(nombre=nombre, modo='simulado', modelo=modelo, sistema=sistema, max_tokens=16000, esfuerzo='low',
                tope_diario_tokens=200_000, contexto_mensajes=40, contexto_caracteres=60_000,
                voz=voz, voz_velocidad=1.0, voz_volumen=0.8, voz_activa=True)


_S = 'Eres {}, uno de los asistentes de Rory Home. Responde en español, con naturalidad y brevedad: tus respuestas pueden leerse en voz alta.'
# GPT y Gemini no llevan modelo: se elige de la lista oficial al conectar la cuenta.
INICIALES = dict(
    facturacion=dict(autorizada=False),
    asistentes=dict(gpt=_asistente('GPT', '', _S.format('GPT'), VOCES['gpt']),
                    claude=_asistente('Claude', 'claude-opus-5-5', _S.format('Claude'), VOCES['claude']),
                    gemini=_asistente('Gemini', '', _S.format('Gemini'), VOCES['gemini'])),
    monitor=dict(laptop='', espera_permiso_s=900, gracia_permiso_s=3, tarea_minima_s=15, conservar_dias=30,
                 avisos=dict(fin=True, pregunta=True, fallo=True, limite=True, interrumpida=True, permiso=True, permiso_vencido=True, permiso_incierto=True)),
    escritorio=dict(activo=True, volumen=0.5, segundos=8, tipos=dict(fin=True, pregunta=True, fallo=True, limite=True, interrumpida=True, permiso=False, permiso_vencido=True, permiso_incierto=False),
                    sonidos=dict(fin=True, error=True, permiso=True), tono_fin='ocean/completion-success', tono_error='ocean/dialog-error', tono_permiso='ocean/dialog-warning-auth'))
RANGOS = dict(max_tokens=(256, 64000), tope_diario_tokens=(0, 50_000_000), contexto_mensajes=(2, 400), contexto_caracteres=(1000, 2_000_000),
              voz_velocidad=(.5, 2.0), voz_volumen=(0, 1), espera_permiso_s=(30, 86400), gracia_permiso_s=(0, 60), tarea_minima_s=(0, 3600), volumen=(0, 1), segundos=(3, 60), conservar_dias=(1, 365))


class Rutas:
    def __init__(self, raiz=None):
        h, e = Path.home(), os.environ.get
        raiz = raiz or e('RORY_GATEWAY_RAIZ')
        if raiz:
            r = Path(raiz)
            self.config, self.datos, self.ejecucion = r / 'config', r / 'datos', r / 'ejecucion'
        else:
            n = 'rory-ai-gateway'
            self.config = Path(e('XDG_CONFIG_HOME') or h / '.config') / n
            self.datos = Path(e('XDG_DATA_HOME') or h / '.local/share') / n
            self.ejecucion = Path(e('XDG_RUNTIME_DIR') or h / '.cache') / n
        self.socket = self.ejecucion / 'api.sock'

    def crear(self):
        for d in (self.config, self.datos, self.ejecucion):
            d.mkdir(parents=True, exist_ok=True)
            d.chmod(0o700)
        return self


def escribir(ruta, texto):
    fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix='.tmp-')   # mkstemp ya crea con 0600
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ruta)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def validar(clave, valor, modelo):
    """Devuelve el valor si tiene el tipo y rango del valor inicial; si no, ValueError."""
    if isinstance(modelo, bool):
        bien = isinstance(valor, bool)
    elif isinstance(modelo, (int, float)):
        lo, hi = RANGOS[clave]
        bien = isinstance(valor, (int, float)) and not isinstance(valor, bool) and lo <= valor <= hi
        if bien and isinstance(modelo, int):
            valor = int(valor)
    else:
        bien = isinstance(valor, str) and len(valor) <= 8000
    if clave == 'modo':
        bien = valor in ('simulado', 'api')
    if clave.startswith('tono_') and bien:
        from .escritorio import tono
        bien = tono(valor) is not None
    if clave == 'esfuerzo':
        bien = valor in ('', 'low', 'medium', 'high')
    if not bien:
        raise ValueError(f'valor no válido para «{clave}»')
    return valor


def _mezclar(base, cambios):
    for k, v in (cambios.items() if isinstance(cambios, dict) else ()):
        if k not in base:
            continue
        if isinstance(base[k], dict):
            _mezclar(base[k], v)
        else:
            try:
                base[k] = validar(k, v, base[k])
            except ValueError:
                pass      # un valor dañado no impide arrancar: queda el inicial


class Ajustes:
    def __init__(self, rutas):
        self.ruta = rutas.config / 'ajustes.json'
        self.d = copy.deepcopy(INICIALES)
        try:
            _mezclar(self.d, json.loads(self.ruta.read_text()))
        except FileNotFoundError:
            pass
        except ValueError:
            self.ruta.replace(self.ruta.with_suffix('.dañado'))

    def guardar(self):
        escribir(self.ruta, json.dumps(self.d, ensure_ascii=False, indent=1))

    def cambiar(self, seccion, cambios):
        """seccion: 'monitor', 'escritorio' o un asistente. La facturación no se puede cambiar por aquí ni por el socket."""
        base = self.d[seccion] if seccion in ('monitor', 'escritorio') else self.d['asistentes'].get(seccion)
        if base is None or not isinstance(cambios, dict):
            raise ValueError('sección desconocida')
        nuevo = copy.deepcopy(base)
        for k, v in cambios.items():
            if k not in nuevo:
                raise ValueError(f'ajuste desconocido «{k}»')
            if isinstance(nuevo[k], dict):
                if not isinstance(v, dict) or any(a not in nuevo[k] or not isinstance(b, bool) for a, b in v.items()):
                    raise ValueError(f'valor no válido para «{k}»')
                nuevo[k].update(v)
            else:
                nuevo[k] = validar(k, v, nuevo[k])
        base.clear()
        base.update(nuevo)
        self.guardar()
        return nuevo
