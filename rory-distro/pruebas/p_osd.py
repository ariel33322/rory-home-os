#!/usr/bin/env python3
"""Indicador de volumen en el motor real: aparece, cuenta, se va a los 2 s, no tapa toques y sigue a Ajustes rápidos.
p_osd.py CARPETA_COMPILADA SALIDA"""
import hashlib, json, subprocess, sys
from vista import C, L, M, S
from PIL import Image
n = 0
def ok(c, q):
    global n; n += 1
    if not c: sys.exit(f'FALLA: {q}')
L.rory_config.restype = C.c_char_p
def px(m): return C.string_at(L.rory_pixels(m.r), 960 * 480 * 4)
def h(m): return hashlib.sha256(px(m)).hexdigest()
def zona(m, x0=240, y0=0, x1=720, y1=100):  # la franja del indicador
    b = px(m); return hashlib.sha256(b''.join(b[(y * 960 + x0) * 4:(y * 960 + x1) * 4] for y in range(y0, y1))).hexdigest()
def img(m): return Image.frombuffer('RGBA', (960, 480), px(m), 'raw', 'BGRA', 0, 1).convert('RGB')
def foto(m, q): img(m).save(S / f'{q}.png')
def lee(m, cifra=True, dy=0):  # texto del indicador, con tesseract, ampliado; cifra: solo dígitos y %
    f = S / 'ocr.png'; img(m).crop((540, 22 + dy, 700, 82 + dy)).resize((640, 240)).save(f)  # solo la cifra o «Silencio»
    w = ['-c', 'tessedit_char_whitelist=0123456789 %'] if cifra else []
    return subprocess.run(['tesseract', f, '-', '--psm', '7', *w], capture_output=True, text=True).stdout.strip()
def vol(m, v, tecla=True):  # lo que hace rory-shell al recibir «volumen N tecla» de rory-hw
    L.rory_data(m.r, json.dumps({'system': {'volume': v}}).encode())
    if tecla: L.rory_command(m.r, b'osd:volumen')
def main():
    m = M(); m.pasa(); base = h(m); bz = zona(m)
    # 1. Solo aparece con un botón: un dato de volumen sin «tecla» (arranque, sincronización) no lo muestra
    vol(m, 40, False); m.pasa(3000); ok(h(m) == base, 'sin botón no aparece')
    # 2. Aparece enseguida, con el porcentaje exacto
    vol(m, 45); m.pasa(64); ok(zona(m) != bz, 'a los 64 ms ya se ve'); m.pasa(400); foto(m, 'o1-45'); t = lee(m); ok('45 %' in t or '45%' in t, f'45 %: {t!r}')
    for v in (50, 55, 60): vol(m, v); m.pasa(160)
    m.pasa(400); t = lee(m); ok('60' in t, f'sigue las pulsaciones: {t!r}')
    # 3. Se va solo unos 2 s después del último cambio, y entonces la pantalla queda exactamente como estaba
    m.pasa(1000); ok(zona(m) != bz, 'a 1,6 s sigue'); vol(m, 65); m.pasa(1800); ok(zona(m) != bz, 'otra pulsación alarga el plazo')
    m.pasa(1000); L.rory_data(m.r, json.dumps({'system': {'volume': 40}}).encode()); m.pasa(1000); ok(h(m) == base, 'desaparece y no deja rastro')
    # 4. Extremos y silencio del altavoz
    vol(m, 100); m.pasa(600); foto(m, 'o2-100'); t = lee(m); ok('100' in t, f'100 %: {t!r}'); vol(m, 100); m.pasa(300); ok('100' in lee(m), 'en el máximo otra pulsación sigue en 100')
    m.pasa(3000); vol(m, 0); m.pasa(600); foto(m, 'o3-silencio'); t = lee(m, False); ok('Silencio' in t, f'0 %: {t!r}')
    vol(m, 5); m.pasa(600); t = lee(m); ok('5 %' in t or '5%' in t, f'5 %: {t!r}'); vol(m, 0); m.pasa(600); ok('Silencio' in lee(m, False), 'vuelve a silencio')
    # 5. Micrófonos cortados: es otro estado; se muestra aparte y no cambia el volumen
    L.rory_data(m.r, b'{"osd":{"microfono":true}}'); vol(m, 30); m.pasa(600); foto(m, 'o4-microfono'); t = lee(m); ok('30' in t, f'con micrófonos cortados: {t!r}')
    ok(json.loads(L.rory_config(m.r)) is not None, 'config intacta'); sinmic = zona(m); L.rory_data(m.r, b'{"osd":{"microfono":false}}'); m.pasa(300); ok(zona(m) != sinmic and '30' in lee(m), 'el icono del micrófono se quita y el volumen sigue en 30')
    # 6. No tapa toques: un widget debajo del indicador sigue respondiendo
    c = json.loads(L.rory_config(m.r)); w = [e for e in c['elements'] if e['id'] == 'weather'][0]; w.update(x=520, y=50); L.rory_set_config(m.r, json.dumps(c).encode()); m.pasa(500)
    vol(m, 35); m.pasa(400); m.ev.clear(); m.toca(470, 50); ok(any(e.get('ev') == 'clima' for e in m.ev), f'el toque llegó al clima: {m.ev}')
    L.rory_command(m.r, b'home'); m.pasa(3000)
    # 7. Ajustes rápidos: la barra sigue a los botones, y el indicador a la barra
    m2 = M(); m2.pasa(); L.rory_command(m2.r, b'control'); m2.pasa(1500); vol(m2, 70); m2.pasa(600); foto(m2, 'o5-ajustes-rapidos')
    ok('70' in lee(m2, dy=334), 'indicador debajo de Ajustes rápidos'); ok('70' not in lee(m2), 'no tapa la cabecera del panel'); vacio = img(m2).crop((620, 260, 880, 300)).tobytes()
    x0, x1, y = 620, 760, 280
    L.rory_touch(m2.r, 0, C.c_float(x0), C.c_float(y), C.c_double(m2.t)); m2.pasa(48)
    for i in range(1, 9): L.rory_touch(m2.r, 1, C.c_float(x0 + (x1 - x0) * i / 8), C.c_float(y), C.c_double(m2.t)); m2.pasa(48)
    L.rory_touch(m2.r, 2, C.c_float(x1), C.c_float(y), C.c_double(m2.t)); m2.pasa(300)
    ev = [e['value'] for e in m2.ev if e.get('ev') == 'volume']; ok(ev, 'la barra envía el volumen'); t = lee(m2, dy=334); ok(str(ev[-1]) in t, f'indicador {t!r} = barra {ev[-1]}')
    ok(img(m2).crop((620, 260, 880, 300)).tobytes() != vacio, 'la barra de Ajustes rápidos se movió')
    # 8. Un aviso a la vez que el indicador baja para no quedar debajo; con una alarma sonando no se dibuja
    m3 = M(); m3.pasa(); vol(m3, 20); L.rory_command(m3.r, 'toast:Micrófonos cortados con el botón'.encode()); m3.pasa(500); foto(m3, 'o6-con-aviso')
    m3.pasa(3500); L.rory_data(m3.r, json.dumps({'reloj': {'fiable': True, 'alarmas': [], 'temps': [], 'suena': {'tipo': 1, 'h': 7, 'm': 0, 'total': 0, 'nombre': 'Prueba'}}}).encode()); m3.pasa(800)
    vol(m3, 25); m3.pasa(600); foto(m3, 'o7-alarma'); t = lee(m3); ok('25' not in t, f'con la alarma sonando no se dibuja: {t!r}')  # la pantalla de la alarma late: se mira la cifra
    # 9. Sin animaciones (Ajustes › Animaciones › Ninguna) aparece y se va igual
    m4 = M(); m4.pasa(); c = json.loads(L.rory_config(m4.r)); c['motion']['style'] = 'ninguna'; L.rory_set_config(m4.r, json.dumps(c).encode()); m4.pasa(500); b4 = h(m4)
    vol(m4, 80); m4.pasa(32); ok('80' in lee(m4), 'sin animaciones aparece en el acto'); m4.pasa(2300); ok(h(m4) == b4, 'sin animaciones se va')
    # 10. Un fotograma lento (o la interfaz dormida) entre la pulsación y el siguiente dibujo no lo hace desaparecer antes de verse
    m5 = M(); m5.pasa(); b5 = zona(m5); vol(m5, 50); m5.t += 2500
    L.rory_tick(m5.r, C.c_double(m5.t), C.c_double(m5.ep + m5.t / 1000), None, None); m5.pasa(400); ok(zona(m5) != b5 and '50' in lee(m5), 'tras 2,5 s sin dibujar, aparece igual')
    m5.pasa(1200); ok('50' in lee(m5), 'y dura sus 2 s desde que se ve'); m5.pasa(1500); ok(zona(m5) == b5, 'y luego se va')
    print(f'{n} comprobaciones, 0 fallos')
main()
