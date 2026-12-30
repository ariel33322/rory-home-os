"""rory-gateway: servir | estado | chat | conversaciones | avisos | agentes | seguir | clave | facturacion | hooks | notificaciones"""
import argparse
import asyncio
import datetime as dt
import getpass
import json
import logging
import socket
import sys

from .ajustes import Ajustes, ASISTENTES, Rutas
from .claves import Claves, ErrorClave, PROVEEDORES


def pedir(rutas, **p):
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.connect(str(rutas.socket))
        except OSError:
            raise SystemExit('El gateway no está en marcha. Arráncalo con: rory-gateway servir')
        s.sendall(json.dumps(p).encode() + b'\n')
        for l in s.makefile():
            yield json.loads(l)


def dato(rutas, **p):
    r = next(pedir(rutas, **p))
    if not r.get('ok'):
        raise SystemExit(r.get('mensaje', 'error'))
    return r['datos']


def main():
    ap = argparse.ArgumentParser(prog='rory-gateway')
    sub = ap.add_subparsers(dest='o', required=True)
    for n in ('servir', 'estado', 'avisos', 'agentes', 'seguir'):
        sub.add_parser(n)
    c = sub.add_parser('chat'); c.add_argument('asistente', choices=ASISTENTES); c.add_argument('texto'); c.add_argument('-c', dest='conversacion')
    c = sub.add_parser('conversaciones'); c.add_argument('asistente', choices=ASISTENTES)
    c = sub.add_parser('clave'); c.add_argument('accion', choices=('guardar', 'borrar')); c.add_argument('proveedor', choices=PROVEEDORES)
    c = sub.add_parser('facturacion'); c.add_argument('accion', choices=('autorizar', 'bloquear'))
    c = sub.add_parser('hooks'); c.add_argument('accion', choices=('instalar', 'quitar', 'comprobar'))
    c = sub.add_parser('notificaciones', help='estado | activar | desactivar | probar [TIPO] | ajustar CLAVE=VALOR...')
    c.add_argument('accion', choices=('estado', 'activar', 'desactivar', 'probar', 'ajustar')); c.add_argument('resto', nargs='*')
    a, r = ap.parse_args(), Rutas()
    hora = lambda t: dt.datetime.fromtimestamp(t).strftime('%d/%m %H:%M')
    if a.o == 'servir':
        from .servicio import Servicio
        logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(message)s')
        logging.getLogger('rory').setLevel(logging.INFO)
        asyncio.run(Servicio(r).correr(lambda: print('Gateway listo en', r.socket, flush=True)))
    elif a.o == 'chat':
        for x in pedir(r, op='chat', asistente=a.asistente, texto=a.texto, conversacion=a.conversacion):
            if x['tipo'] == 'texto':
                print(x['texto'], end='', flush=True)
            elif x['tipo'] == 'error':
                raise SystemExit(x['mensaje'])
            elif x['tipo'] in ('fin', 'cancelado'):
                print('\n' + x.get('conversacion', 'cancelado'))
                break
    elif a.o == 'seguir':
        for x in pedir(r, op='suscribir'):
            if 'texto' in x:
                print(hora(x['t']), x['laptop'], x['proyecto'], '·', x['texto'], '·', x['estado'], flush=True)
    elif a.o == 'avisos':
        for x in dato(r, op='avisos'):
            print(hora(x['t']), x['laptop'], x['proyecto'], '·', x['texto'], '·', x['estado'])
    elif a.o in ('estado', 'agentes', 'conversaciones'):
        print(json.dumps(dato(r, op=a.o, asistente=getattr(a, 'asistente', None)), ensure_ascii=False, indent=1))
    elif a.o == 'clave':
        k = Claves(r.crear())
        try:
            k.borrar(a.proveedor) if a.accion == 'borrar' else k.guardar(a.proveedor, getpass.getpass(f'Clave de {a.proveedor} (no se verá): '))
        except ErrorClave as e:
            raise SystemExit(str(e))
        print('Hecho.')
    elif a.o == 'notificaciones':
        cambios = {}
        if a.accion == 'probar':
            dato(r, op='probar', tipo=(a.resto or ['fin'])[0])
            print('Enviada.')
            return
        if a.accion in ('activar', 'desactivar'):
            cambios['activo'] = a.accion == 'activar'
        for x in a.resto if a.accion == 'ajustar' else ():      # volumen=0.3  sonido.fin=no  tipo.pregunta=no  tono_error=ocean/dialog-error
            k, _, v = x.partition('=')
            grupo, _, hijo = k.partition('.')
            if hijo:
                if v not in ('si', 'sí', 'no'):
                    raise SystemExit(f'usa {k}=si o {k}=no')
                cambios.setdefault(dict(sonido='sonidos', tipo='tipos').get(grupo, grupo), {})[hijo] = v != 'no'
            else:
                cambios[k] = v if k.startswith('tono_') else float(v) if v.replace('.', '', 1).isdigit() else v
        e = dato(r, op='configurar', seccion='escritorio', cambios=cambios) if cambios else dato(r, op='estado')['escritorio']
        si = lambda d: ', '.join(f'{k}: {"sí" if v else "no"}' for k, v in d.items())
        print('Notificaciones', 'activadas' if e['activo'] else 'desactivadas')
        print(f'Volumen: {e["volumen"]:g}   Segundos en pantalla: {e["segundos"]}\nTipos → {si(e["tipos"])}\nSonidos → {si(e["sonidos"])}')
        print('Tonos →', ', '.join(f'{g}: {e["tono_" + g]}' for g in e['sonidos']))
    elif a.o == 'hooks':
        from .hooks_claude import HooksClaude
        h = HooksClaude(r.crear())
        try:
            if a.accion == 'instalar':
                h.instalar()
            elif a.accion == 'quitar':
                print('Retirados.' if h.quitar() else 'No estaban instalados.')
            elif error := h.comprobar():
                raise ValueError(error)
        except (ValueError, OSError) as e:
            raise SystemExit(str(e))
        print('Hooks', 'instalados.' if h.instalados() else 'no instalados.')
    elif a.o == 'facturacion':
        if r.socket.exists():
            raise SystemExit('Detén antes el gateway.')
        j = Ajustes(r.crear())
        if a.accion == 'autorizar':
            if not sys.stdin.isatty() or input('Las peticiones a las API se cobrarán a tus cuentas. Escribe AUTORIZO para continuar: ') != 'AUTORIZO':
                raise SystemExit('Sin cambios.')
        j.d['facturacion']['autorizada'] = a.accion == 'autorizar'
        j.guardar()
        print('Facturación', 'autorizada.' if a.accion == 'autorizar' else 'bloqueada.')


if __name__ == '__main__':
    main()
