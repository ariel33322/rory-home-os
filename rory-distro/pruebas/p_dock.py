#!/usr/bin/env python3
"""Dock y estados del clima en el motor real, con toques. p_dock.py CARPETA_COMPILADA SALIDA"""
import json, sys
from vista import C, L, M, P
n = 0
def ok(c, q):
    global n; n += 1
    if not c: sys.exit(f'FALLA: {q}')
L.rory_config.restype = C.c_char_p
def cfg(m): return json.loads(L.rory_config(m.r))
def dock(m): return cfg(m)['dock']['items']
def orden(m, *q):
    for x in q: L.rory_command(m.r, x.encode()); m.pasa(700)
def arrastra(m, y0, y1, x=600):
    L.rory_touch(m.r, 0, C.c_float(x), C.c_float(y0), C.c_double(m.t)); m.pasa(32)
    for i in range(1, 13): L.rory_touch(m.r, 1, C.c_float(x), C.c_float(y0 + (y1 - y0) * i / 12), C.c_double(m.t)); m.pasa(32)
    m.pasa(300); L.rory_touch(m.r, 2, C.c_float(x), C.c_float(y1), C.c_double(m.t)); m.pasa(900)
W = json.loads((P / 'pruebas/clima-ejemplo.json').read_text())
NUEVOS = ['weather', 'clock', 'alarms', 'timers']
def main():
    # 1. Nada se impone: el dock de fábrica y uno propio quedan como estaban, también tras ir y volver
    m = M(); m.datos(weather=W); m.pasa(); ok(not {'alarms', 'timers'} & set(dock(m)), 'fábrica sin accesos nuevos'); fab = dock(m)
    c = cfg(m); c['dock']['items'] = ['assistant', 'lights', 'media', 'settings']; L.rory_set_config(m.r, json.dumps(c).encode()); m.pasa(); ok(dock(m) == c['dock']['items'], 'dock propio')
    antes = cfg(m); L.rory_set_config(m.r, json.dumps(antes).encode()); m.pasa(); ok(cfg(m) == antes, 'ida y vuelta sin cambios'); propio = dock(m)
    # 2. Ajustes › Dock: poner y quitar cada uno de los cuatro, sin tocar el resto
    FILA = {'assistant': 0, 'lights': 1, 'media': 2, 'weather': 3, 'clock': 4, 'settings': 5, 'alarms': 6, 'timers': 7, 'youtube': 8}; Y = lambda a: 17 + 50 * FILA[a]
    orden(m, 'app:settings', 'page:3'); m.foto('d1-ajustes-arriba'); arrastra(m, 430, 100); arrastra(m, 430, 100); m.foto('d2-ajustes-abajo')
    for a in NUEVOS: m.toca(885, Y(a)); ok(dock(m) == propio + [a], f'poner {a}: {dock(m)}'); m.toca(885, Y(a)); ok(dock(m) == propio, f'quitar {a}: {dock(m)}')
    for i, a in enumerate(NUEVOS): m.toca(885, Y(a)); ok(dock(m) == propio + NUEVOS[:i + 1], f'poner {a} detrás: {dock(m)}')
    m.foto('d3-ajustes-todos'); orden(m, 'home', 'dock'); m.foto('d4-dock-ocho')
    # 3. Cada icono abre lo suyo
    for i, (a, app) in enumerate((('weather', 'weather'), ('clock', 'clock'), ('alarms', 'clock'), ('timers', 'clock')), 4):
        c = cfg(m); st = c['dock']['size'] + 18; w = 8 * st - 18 + 36; orden(m, 'home'); m.pasa(900); orden(m, 'dock'); m.ev.clear(); m.toca((960 - w) / 2 + 18 + i * st + c['dock']['size'] / 2, 430)
        ok([e['id'] for e in m.ev if e['ev'] == 'app'] == [app], f'{a} abre {app}: {m.ev}'); m.foto(f'd5-abre-{a}')
    # 4. Selector «+» del dock: con cuatro huecos y con los ocho posibles
    c['dock']['items'] = propio; L.rory_set_config(m.r, json.dumps(c).encode()); orden(m, 'home', 'app:settings', 'page:3'); m.toca(435, 353); w = 5 * st - 18 + 36; m.foto('d6-editar'); m.toca((960 - w) / 2 + 18 + 4 * st + c['dock']['size'] / 2, 430); m.foto('d7-selector'); m.toca(194 + 116 * 2, 370)
    ok(dock(m) == propio + ['alarms'], f'selector: {dock(m)}')
    c['dock']['items'] = []; L.rory_set_config(m.r, json.dumps(c).encode()); orden(m, 'home', 'app:settings', 'page:3'); m.toca(435, 353); m.toca(480, 430); m.foto('d8-selector-ocho'); m.toca(194 + (720 - 148) / 8 * 7, 370); ok(dock(m) == ['timers'], f'octavo del selector: {dock(m)}')
    # 5. La hora sigue abriendo Reloj y la temperatura, Clima
    c['dock']['items'] = fab; L.rory_set_config(m.r, json.dumps(c).encode())
    for x, y, app in ((480, 200, 'clock'), (880, 48, 'weather')): orden(m, 'home'); m.pasa(6000); m.ev.clear(); m.toca(x, y); ok([e['id'] for e in m.ev if e['ev'] == 'app'] == [app], f'tocar inicio abre {app}: {m.ev}')
    ok(any(e['ev'] == 'clima' and e.get('op') == 'mira' for e in m.ev), 'abrir Clima pide comprobar')
    # 6. Los cuatro estados del clima, en la aplicación y en el inicio
    E = dict(actual=dict(estado='actual', sinred=False, edad=3), guardado=dict(estado='guardado', sinred=True, edad=12, motivo='Sin conexión a Internet'), servicio=dict(estado='guardado', sinred=False, edad=100), antiguo=dict(estado='antiguo', sinred=True, edad=1900, viejo=True))
    for tema in (True, False):
        c = cfg(m); c['theme']['mode'] = 'dark' if tema else 'light'; L.rory_set_config(m.r, json.dumps(c).encode()); t = 'oscuro' if tema else 'claro'
        for k, v in E.items(): m.datos(weather=dict(W, cuando=m.ep + m.t / 1000 - v['edad'] * 60, **v)); orden(m, 'home', 'app:weather'); m.foto(f'c-{k}-{t}'); orden(m, 'home'); m.pasa(900); m.foto(f'c-{k}-{t}-inicio')
        m.datos(weather=dict(ok=False, estado='nada', sinred=True, place='Hermosillo, Sonora', motivo='Sin conexión a Internet')); orden(m, 'home', 'app:weather'); m.foto(f'c-nada-{t}'); orden(m, 'home'); m.pasa(900); m.foto(f'c-nada-{t}-inicio')
    print(f'{n} comprobaciones, 0 fallos')
if __name__ == '__main__': main()
