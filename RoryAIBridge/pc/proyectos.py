"""Encuentra los proyectos de esta PC para importarlos. Solo mira nombres de carpetas."""
import os, re
from pathlib import Path

# Nombre propio de los que no viven en ~/Proyectos o cuya carpeta se llama de otro modo.
CONOCIDOS = [('Proyectos/RoryAIBridge', 'Rory-AI-Bridge'), ('Proyectos/RoryThermalControl', 'Rory-Thermal-Control'), ('rory-hyprland', 'Rory-Desktop-Studio'),
             ('rory-assistant', 'Rory-Assistant'), ('rory-home/rory-distro', 'Rory-Home-OS'), ('rory-home/rory-home-os', 'Rory-Home-Studio'), ('rory-home/rory-wakeword', 'Rory-Voz-Armidel'),
             ('rory-home/rory-ai-gateway', 'Rory-AI-Gateway'), ('rory-voice-studio', 'Rory-Voice-Studio'), ('Proyectos/RorySerie', 'Rory-Serie'), ('Proyectos/SuperP', 'Super-P'),
             ('Proyectos/PID1', 'Permiso-de-despegue'), ('duelo-blender', 'Duelo-Blender')]


def buscar(ya, casa=None):
    """[{id, ruta}] de lo que aún no está en Armidel. ya: proyectos actuales."""
    casa = Path(casa or Path.home()); rutas = {p['ruta'] for p in ya}; ids = {p['id'].lower() for p in ya}; r = []
    vistos = [(casa/c, n) for c, n in CONOCIDOS]
    try: vistos += [(d, '') for d in sorted((casa/'Proyectos').iterdir()) if d not in {v[0] for v in vistos}]
    except OSError: pass
    for d, n in vistos:
        if d.name.startswith('.') or not d.is_dir() or d.resolve() != d or str(d) in rutas: continue
        n = n or re.sub(r'[^a-zA-Z0-9_-]+', '-', re.sub(r'(?<=[a-z])(?=[A-Z])', '-', d.name)).strip('-')[:44]
        if not n: continue
        base, i = n, 2
        while n.lower() in ids: n = f'{base}-{i}'; i += 1
        ids.add(n.lower()); r.append(dict(id=n, ruta=str(d)))
    return r
