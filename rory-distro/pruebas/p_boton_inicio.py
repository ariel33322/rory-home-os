#!/usr/bin/env python3
"""Botón Hablar movible y personalizable como widget de inicio. p_boton_inicio.py CARPETA_COMPILADA SALIDA"""
import ctypes as C, json, sys
from vista import C as CT, L, M

L.rory_config.restype = CT.c_char_p
L.rory_catalog.restype = CT.c_char_p
L.rory_layout.restype = CT.c_char_p

n = 0
def ok(cond, msg):
    global n
    n += 1
    if not cond:
        sys.exit(f'FALLA: {msg}')

def cfg(m): return json.loads(L.rory_config(m.r))
def lay(m): return {e['id']: e for e in json.loads(L.rory_layout(m.r))}
def voice_el(m): return next((e for e in cfg(m)['elements'] if e['type'] == 'voice'), None)

def arrastra(m, x0, y0, x1, y1, pasos=10):
    L.rory_touch(m.r, 0, CT.c_float(x0), CT.c_float(y0), CT.c_double(m.t)); m.pasa(32)
    for i in range(1, pasos + 1):
        x = x0 + (x1 - x0) * i / pasos
        y = y0 + (y1 - y0) * i / pasos
        L.rory_touch(m.r, 1, CT.c_float(x), CT.c_float(y), CT.c_double(m.t)); m.pasa(32)
    L.rory_touch(m.r, 2, CT.c_float(x1), CT.c_float(y1), CT.c_double(m.t)); m.pasa(400)

def main():
    m = M(); m.pasa()
    # 1. Aparece en el catálogo y en el diseño por defecto
    cat = json.loads(L.rory_catalog(m.r))
    ok(any(w['id'] == 'voice' and w['name'] == 'Hablar' for w in cat['widgets']), f'catálogo: {cat["widgets"]}')
    v = voice_el(m)
    ok(v is not None and v['x'] == 864 and v['y'] == 421 and cfg(m)['dock']['boton_voz'] == 0, f'defecto: {v}')

    # 2. Tocar en fase=0 no dispara activar; en fase=1 sí; en fase=2 no (oculto mientras escucha)
    m.ev.clear(); m.toca(864, 421)
    ok(not any(e.get('ev') == 'activar' for e in m.ev), f'fase 0 activó: {m.ev}')
    m.datos(system={'fase': 1, 'despertar': 2})
    m.ev.clear(); m.toca(864, 421)
    ok(any(e.get('ev') == 'activar' for e in m.ev), f'fase 1 no activó: {m.ev}')
    m.datos(system={'fase': 2, 'despertar': 2})
    m.ev.clear(); m.toca(864, 421)
    ok(not any(e.get('ev') == 'activar' for e in m.ev), f'fase 2 activó: {m.ev}')
    m.datos(system={'fase': 1, 'despertar': 2})

    # 3. Mantener pulsado en Hablar abre edición, permite arrastrar libremente y redimensionar
    L.rory_touch(m.r, 0, CT.c_float(864), CT.c_float(421), CT.c_double(m.t)); m.pasa(600)
    for i in range(1, 11):
        L.rory_touch(m.r, 1, CT.c_float(864 - 664 * i / 10), CT.c_float(421 - 281 * i / 10), CT.c_double(m.t)); m.pasa(32)
    L.rory_touch(m.r, 2, CT.c_float(200), CT.c_float(140), CT.c_double(m.t)); m.pasa(400)
    v = voice_el(m)
    ok(abs(v['x'] - 200) <= 2 and abs(v['y'] - 140) <= 2, f'no se movió: {v}')
    ok(cfg(m)['dock']['boton_voz'] == 1, f'zona izquierda: {cfg(m)["dock"]["boton_voz"]}')

    # Redimensionar con la esquina inferior derecha
    b = lay(m)[v['id']]
    s0 = v['size']
    arrastra(m, b['x'] + b['w'] + 8, b['y'] + b['h'] + 8, b['x'] + b['w'] + 78, b['y'] + b['h'] + 38)
    v = voice_el(m)
    ok(v['size'] > s0, f'no cambió tamaño: {s0} -> {v["size"]}')

    # 4. Personalizar en la barra de edición: color, grosor y los 3 estilos (barra abajo porque by <= 250)
    # Barra en y = H - 78 = 402, w = 5*58+116 = 406, x = (960-406)/2 = 277. Iconos: x+38+i*58 (i=1 color, 2 grosor, 3 estilo, 4 borrar)
    m.toca(277 + 38 + 58, 433)  # T_COLOR -> abre hoja SH_COLOR
    m.toca(120 + 60 + 66 * 6, 354)  # color #3BA7C4 (accents[5])
    v = voice_el(m)
    ok(v['color'] == '#3BA7C4', f'color no cambió: {v}')
    w0 = v['weight']
    m.toca(277 + 38 + 2 * 58, 433)  # T_WEIGHT
    ok(voice_el(m)['weight'] != w0, f'grosor no cambió: {voice_el(m)}')
    m.toca(277 + 38 + 3 * 58, 433)  # T_STYLE -> 1 (cristal)
    ok(voice_el(m)['style'] == 1, f'estilo 1: {voice_el(m)}')
    m.toca(277 + 38 + 3 * 58, 433)  # T_STYLE -> 2 (circular)
    v = voice_el(m); b = lay(m)[v['id']]
    ok(v['style'] == 2 and abs(b['w'] - b['h']) < 1, f'estilo 2 circular: {v}, {b}')
    m.toca(277 + 38 + 3 * 58, 433)  # T_STYLE -> 0 (píldora)
    ok(voice_el(m)['style'] == 0, f'estilo 0: {voice_el(m)}')

    # Salir de edición y probar toque en la nueva posición (200, 140)
    m.toca(277 + 406 - 60, 433)  # Listo
    m.ev.clear(); m.toca(200, 140)
    ok(any(e.get('ev') == 'activar' for e in m.ev), f'toque en nueva posición no activó: {m.ev}')

    # 5. Borrar en edición y volver a añadir desde «+ Añadir widget»
    L.rory_command(m.r, b'edit'); m.pasa(300)
    m.toca(200, 140)  # seleccionar
    m.toca(277 + 38 + 4 * 58, 433)  # T_DEL
    ok(voice_el(m) is None and cfg(m)['dock']['boton_voz'] == 3, f'no se borró: {cfg(m)["dock"]}')
    m.toca(420, 433)  # botón «Añadir widget» cuando sel < 0
    m.toca(776, 360)  # 7º widget (Hablar)
    v = voice_el(m)
    ok(v is not None and cfg(m)['dock']['boton_voz'] == 2, f'no se volvió a añadir: {v}, {cfg(m)["dock"]}')
    L.rory_command(m.r, b'home'); m.pasa(300)

    # 6. Compatibilidad: migración desde diseno.json de 0.2.6 (sin elemento voice) y cambio desde app Armidel (boton_voz)
    viejo = cfg(m)
    viejo['elements'] = [e for e in viejo['elements'] if e['type'] != 'voice']
    viejo['dock']['boton_voz'] = 1
    L.rory_set_config(m.r, json.dumps(viejo).encode()); m.pasa(300)
    v = voice_el(m)
    ok(v is not None and v['x'] == 96 and v['y'] == 421 and cfg(m)['dock']['boton_voz'] == 1, f'migración 0.2.6: {v}')

    # App Armidel cambia solo dock.boton_voz (1 -> 0 -> 3 -> 2)
    c = cfg(m); c['dock']['boton_voz'] = 0; L.rory_set_config(m.r, json.dumps(c).encode()); m.pasa(200)
    ok(voice_el(m)['x'] == 864 and cfg(m)['dock']['boton_voz'] == 0, f'app derecha: {voice_el(m)}')
    c = cfg(m); c['dock']['boton_voz'] = 3; L.rory_set_config(m.r, json.dumps(c).encode()); m.pasa(200)
    ok(voice_el(m) is None and cfg(m)['dock']['boton_voz'] == 3, f'app oculto: {cfg(m)["dock"]}')
    c = cfg(m); c['dock']['boton_voz'] = 2; L.rory_set_config(m.r, json.dumps(c).encode()); m.pasa(200)
    ok(voice_el(m)['x'] == 480 and cfg(m)['dock']['boton_voz'] == 2, f'app centro: {voice_el(m)}')

    # Ida y vuelta sin cambios tras mover libremente
    c = cfg(m)
    for e in c['elements']:
        if e['type'] == 'voice':
            e.update(x=310, y=120, size=26, color='#4CC38A', style=1, text='Armidel')
    L.rory_set_config(m.r, json.dumps(c).encode()); m.pasa(200)
    desp = cfg(m)
    L.rory_set_config(m.r, json.dumps(desp).encode()); m.pasa(200)
    ok(cfg(m) == desp, 'ida y vuelta con botón personalizado')
    ok(voice_el(m)['text'] == 'Armidel' and voice_el(m)['x'] == 310 and voice_el(m)['y'] == 120, f'personalizado: {voice_el(m)}')

    print(f'{n} comprobaciones, 0 fallos')

if __name__ == '__main__':
    main()
