#!/usr/bin/env python3
"""Huella del dibujo con un dock sin accesos nuevos: debe ser la misma en dos versiones del motor. p_dock_igual.py CARPETA_COMPILADA SALIDA"""
import hashlib, json
from vista import C, L, M, P
L.rory_config.restype = C.c_char_p; m = M(); W = json.loads((P / 'pruebas/clima-ejemplo.json').read_text()); m.datos(weather=W); m.pasa()
def h(q): m.pasa(0); print(q, hashlib.sha256(C.string_at(L.rory_pixels(m.r), 960 * 480 * 4)).hexdigest()[:24])
def cuadros(q, k=12):
    s = hashlib.sha256()
    for _ in range(k): m.pasa(32); s.update(C.string_at(L.rory_pixels(m.r), 960 * 480 * 4))
    print(q, s.hexdigest()[:24])
for items in (['assistant', 'lights', 'media', 'settings'], ['assistant', 'lights', 'media', 'weather', 'clock', 'settings']):
    for nombres in (True, False):
        c = json.loads(L.rory_config(m.r)); c['dock'].update(items=items, labels=nombres); c['wallpaper']['animated'] = False; L.rory_set_config(m.r, json.dumps(c).encode()); L.rory_command(m.r, b'home'); m.pasa(3000); h(f'inicio {len(items)} {nombres}')
        L.rory_command(m.r, b'dock'); cuadros('dock subiendo'); m.pasa(1500); h('dock'); L.rory_command(m.r, b'home'); cuadros('dock bajando')
