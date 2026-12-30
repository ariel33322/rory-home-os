#!/usr/bin/env python3
"""Zona horaria y ubicación en Ajustes › Clima. p_zona_pantalla.py CARPETA_COMPILADA SALIDA"""
import json
from vista import L, M, P
m = M(); W = json.loads((P / 'pruebas/clima-ejemplo.json').read_text()); m.datos(weather=W); m.datos(zona=dict(n='America/Hermosillo', auto=True))
L.rory_command(m.r, b'app:settings'); L.rory_command(m.r, b'page:8'); m.foto('zona-1'); m.toca(500, 125); m.foto('zona-2')
ev = lambda: [e for e in m.ev if e['ev'] == 'clima']
m.toca(500, 125 + 72 + 44 * 4); assert ev() and ev()[-1]['op'] == 'zona' and '/' in ev()[-1]['n'], ev(); print(ev()[-1]); m.datos(zona=dict(n=ev()[-1]['n'], auto=False)); m.foto('zona-3')
m.toca(500, 330); assert ev()[-1]['op'] == 'lugar', ev(); print(ev()[-1])
