#!/usr/bin/env python3
"""Ajustes › Redes Wi-Fi en el motor real, con toques. p_redes.py CARPETA_COMPILADA SALIDA"""
import sys
from vista import C, L, M
n = 0
def ok(c, q):
    global n; n += 1
    if not c: sys.exit(f'FALLA: {q}')
R = lambda nombre, senal=3, seg=1, g=False, a=False: dict(id=nombre.encode().hex(), nombre=nombre, senal=senal, seg=seg, guardada=g, actual=a)
LISTA = [R('CasaDePrueba', 4, g=True, a=True), R('Taller', 3, g=True), R('INFINITUM2G4_ñandú', 3), R('Cafetería', 2, 0), R('Empresa-EAP', 2, 2), R('Un nombre de red de 32 letras ok', 1), R('Rancho', 0, g=True)]
U, X0 = 91.2, 24
def tecla(c):
    for y, f in enumerate(('1234567890', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm')):
        if c in f: return X0 + (10 - len(f)) * U / 2 + (f.index(c) + .5) * U, 190 + 60 * y
def wifi(m): r = [e for e in m.ev if e['ev'] == 'wifi']; m.ev.clear(); return r
def abre(m): L.rory_command(m.r, b'home'); m.pasa(); L.rory_command(m.r, b'app:settings'); m.pasa(); m.toca(150, 98)
FILA = lambda i: 88 + 60 + 56 * i + 26
MAY, BORRA, SIMB, UNE, VER = (X0 + 60, 370), (X0 + 9.2 * U, 370), (X0 + 60, 430), (X0 + 8.7 * U, 430), (900, 97)
def main():
    m = M(); abre(m); ok([e['op'] for e in wifi(m)] == ['busca'], 'al abrir busca sola'); m.foto('w1-buscando')
    m.datos(system=dict(wifi=True, address='192.168.1.30:32650')); m.datos(redes=dict(op='busca', motivo='', lista=LISTA)); m.foto('w2-lista'); wifi(m)
    m.toca(600, FILA(0)); m.foto('w3-actual'); m.toca(395, 109)
    m.toca(600, FILA(2)); m.foto('w4-teclado'); wifi(m)
    m.toca(*UNE); ok(not wifi(m), 'con menos de 8 no se envía')
    for c in 'clave': m.toca(*tecla(c))
    m.toca(*MAY); m.toca(*tecla('a')); m.toca(*tecla('b')); m.toca(*SIMB); m.toca(X0 + .5 * U, 250); m.toca(X0 + 1.5 * U, 310); m.foto('w5-simbolos'); m.toca(*MAY); m.toca(X0 + 7 * U, 250); m.toca(*SIMB); m.toca(*tecla('7')); m.toca(*tecla('q')); m.toca(*BORRA); m.toca(*VER); m.foto('w6-escrita')
    # un dedo que resbala 20 px sigue escribiendo
    x, y = tecla('z'); L.rory_touch(m.r, 0, C.c_float(x), C.c_float(y), C.c_double(m.t)); m.pasa(32); L.rory_touch(m.r, 1, C.c_float(x + 5), C.c_float(y + 20), C.c_double(m.t)); m.pasa(32); L.rory_touch(m.r, 2, C.c_float(x + 5), C.c_float(y + 20), C.c_double(m.t)); m.pasa()
    m.toca(*UNE); e = wifi(m); ok(len(e) == 1 and e[0] == dict(ev='wifi', op='une', id=LISTA[2]['id'], abierta=False, clave='claveAb@"\\7z'), f'pide conectar: {e}'); m.foto('w7-conectando')
    m.toca(*UNE); m.toca(*tecla('a')); ok(not wifi(m), 'no repite mientras conecta')
    m.datos(redes=dict(op='une', motivo='clave', lista=LISTA)); m.foto('w8-mala'); m.toca(*UNE); ok(wifi(m)[0]['clave'] == 'claveAb@"\\7z', 'la contraseña sigue ahí para corregirla')
    m.datos(redes=dict(op='une', motivo='', lista=[dict(LISTA[2], actual=True, guardada=True)] + LISTA[1:2])); m.foto('w9-conectada'); wifi(m)
    m.toca(600, FILA(1)); m.foto('w10-guardada'); m.toca(790, 228); e = wifi(m); ok([(x['op'], x['clave'], x['abierta']) for x in e] == [('une', '', False)], f'la guardada, sin pedir contraseña: {e}')
    m.datos(redes=dict(op='une', motivo='clave', lista=LISTA)); m.foto('w11-guardada-mala'); L.rory_command(m.r, b'home'); m.pasa()   # al salir se borra lo escrito
    abre(m); m.pasa(300); m.datos(redes=dict(op='busca', motivo='', lista=LISTA)); wifi(m); m.toca(600, FILA(3)); m.foto('w12-abierta'); m.toca(395, 228); e = wifi(m); ok(e[0]['abierta'] is True and e[0]['clave'] == '', f'abierta: {e}'); m.datos(redes=dict(op='une', motivo='lejos', lista=LISTA)); m.foto('w13-lejos'); m.toca(395, 109); m.toca(600, FILA(4)); m.foto('w14-empresa'); m.toca(395, 228); ok(not [x for x in wifi(m) if x['op'] != 'busca'], 'la no compatible no se intenta'); m.toca(395, 109)
    m.datos(redes=dict(op='busca', motivo='', lista=LISTA)); wifi(m); m.toca(600, FILA(1)); m.toca(605, 228); ok(not wifi(m), 'olvidar pide confirmar'); m.foto('w14b-olvidar'); m.toca(605, 228); ok(wifi(m)[0]['op'] == 'olvida', 'olvidar'); m.datos(redes=dict(op='olvida', motivo='', lista=LISTA[:1]))
    m.datos(redes=dict(op='busca', motivo='sinwifi', lista=[])); m.foto('w15-sinwifi'); m.pasa(21000); ok('busca' in [x['op'] for x in wifi(m)], 'se renueva sola'); m.datos(redes=dict(op='busca', motivo='', lista=LISTA))
    wifi(m); m.pasa(10000); ok(not wifi(m), 'con la lista al día no busca antes de 20 s')
    m.datos(redes=dict(op='busca', motivo='', lista=LISTA[1:])); m.pasa(10000); ok([x['op'] for x in wifi(m)] == ['busca'], 'conectado y la lista no lo dice: se renueva antes'); m.datos(redes=dict(op='busca', motivo='', lista=LISTA))
    L.rory_command(m.r, b'home'); m.pasa(); wifi(m); m.pasa(30000); ok(not wifi(m), 'fuera de la página no busca')
    L.rory_command(m.r, b'control'); m.pasa(); m.toca(820, 52); m.foto('w16-desde-control'); ok(wifi(m), 'el icono de Ajustes rápidos abre la página')
    print(f'{n} comprobaciones, 0 fallos')
if __name__ == '__main__': main()
