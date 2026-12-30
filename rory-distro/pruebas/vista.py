#!/usr/bin/env python3
"""Dibuja las pantallas nuevas con el motor compilado para la Dell. vista.py CARPETA_COMPILADA SALIDA"""
import ctypes as C, json, os, subprocess, sys, time
from pathlib import Path
P = Path(__file__).resolve().parents[1]; O, S = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(); os.environ['TZ'] = 'America/Hermosillo'; time.tzset()
ff = subprocess.run(['pkg-config', '--cflags', '--libs', 'freetype2', 'libpng'], capture_output=True, text=True).stdout.split(); so = S / 'motor.so'
subprocess.run(['cc', '-shared', '-fPIC', '-O2', '-w', '-DRORY_VERSION="' + (P / "VERSION").read_text().strip() + '"', f'-I{O}/src', *[str(O / f'src/engine/{x}.c') for x in ('gfx', 'ui', 'json', 'config', 'avisos')], '-o', so, *ff, '-lm'], check=True)
L = C.CDLL(str(so)); L.rory_new.restype = C.c_void_p; L.rory_pixels.restype = C.c_void_p; L.rory_event.restype = C.c_char_p
from PIL import Image
class M:
    def __init__(s): s.r = C.c_void_p(L.rory_new(str(P / 'origen/assets').encode())); s.t = 1000.; s.ep = time.mktime((2027, 1, 4, 6, 41, 20, 0, 0, -1)); s.ev = []
    def pasa(s, ms=1200):
        for _ in range(int(ms / 16)): s.t += 16; L.rory_tick(s.r, C.c_double(s.t), C.c_double(s.ep + s.t / 1000), None, None)
        while (e := L.rory_event(s.r)): s.ev.append(json.loads(e))
    def datos(s, **k): L.rory_data(s.r, json.dumps(k).encode()); s.pasa(100)
    def toca(s, x, y): L.rory_touch(s.r, 0, C.c_float(x), C.c_float(y), C.c_double(s.t)); s.pasa(48); L.rory_touch(s.r, 2, C.c_float(x), C.c_float(y), C.c_double(s.t)); s.pasa()
    def foto(s, n): s.pasa(2600); Image.frombuffer('RGBA', (960, 480), C.string_at(L.rory_pixels(s.r), 960 * 480 * 4), 'raw', 'BGRA', 0, 1).convert('RGB').save(S / f'{n}.png')
if __name__ == '__main__':
    m = M(); A = lambda i, h, mi, d, on, n: dict(id=i, h=h, m=mi, dias=d, on=on, nombre=n, sonido='campana', prox=0, posp=False)
    R = dict(fiable=True, guardado=True, volumen=60, posponer=9, alarmas=[A(1, 7, 0, 31, True, 'Despertar'), A(2, 9, 30, 96, False, ''), A(3, 21, 15, 0, True, 'Medicina')], temps=[dict(id=4, total=600, pausa=False, resta=492.3, nombre=''), dict(id=5, total=5400, pausa=True, resta=4000, nombre='')], perdidas=['Trabajo de las 07:00 del 3/1 no sonó: el Echo estaba apagado'], proxima=time.mktime((2027, 1, 4, 7, 0, 0, 0, 0, -1)))
    W = json.loads((P / 'pruebas/clima-ejemplo.json').read_text()); m.datos(reloj=R); m.datos(weather=W); m.foto('1-inicio'); m.toca(480, 200); m.foto('2-alarmas'); m.toca(300, 250); m.foto('3-editor'); m.toca(780, 430); m.toca(500, 42); m.foto('4-temporizadores'); m.toca(660, 42); m.foto('5-opciones')
    L.rory_command(m.r, b'home'); m.pasa(); m.toca(880, 48); m.foto('6-clima'); L.rory_command(m.r, b'app:settings'); L.rory_command(m.r, b'page:8'); m.foto('7-ubicacion'); m.toca(500, 300); print([e for e in m.ev if e['ev'] in ('reloj', 'clima')])
    m.datos(reloj=dict(R, suena=dict(tipo=1, h=7, m=0, total=0, nombre='Despertar'))); m.foto('8-suena'); m.toca(700, 380); print(m.ev[-1]); L.rory_command(m.r, b'dock'); m.datos(reloj=dict(R, temps=[], perdidas=[])); L.rory_command(m.r, b'home'); m.pasa(); L.rory_command(m.r, b'dock'); m.pasa(900); m.foto('9-dock')
