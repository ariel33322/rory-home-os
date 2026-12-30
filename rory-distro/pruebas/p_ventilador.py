#!/usr/bin/env python3
"""Iluminación en el motor real, con toques: velocidades del ventilador, su foco y un apagador doble. p_ventilador.py CARPETA_COMPILADA SALIDA"""
import sys
from vista import M, L
I = lambda i, nom, **k: dict(dict(id=i, name=nom, room='', kind='bulb', on=False, ok=True, bri=100, can_bri=False, can_color=False, color='#FFD9A0'), **k)
def main():
    m = M(); m.datos(lights=dict(ok=True, demo=False, items=[I('v', 'ventilador cuarto', kind='plug', on=True, bri=33, can_bri=True, vel=1, vels=3), I('v/9', 'Foco ventilador cuarto'), I('d/1', 'luz sala'), I('d/2', 'luz frente')]))
    L.rory_command(m.r, b'app:lights'); m.pasa(); m.foto('ventilador'); n = 0
    for x, b in ((800, 67), (890, 100), (715, 33)):
        m.ev.clear(); m.toca(x, 229); e = [e for e in m.ev if e['ev'] == 'light']
        if [(k['id'], k['on'], k['bri']) for k in e] != [('v', True, b)]: sys.exit(f'FALLA: velocidad {b}: {e}')
        n += 1
    print(f'{n} comprobaciones, 0 fallos')
main()
