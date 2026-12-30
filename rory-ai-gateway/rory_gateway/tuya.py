"""Aparatos Tuya (Smart Life) por la red local, sin nube: focos, enchufes, apagadores y ventiladores. Los usa el enlace con el Echo.

Las claves de los aparatos se piden una sola vez, con un QR que se escanea en la app Smart Life (o por la plataforma de Tuya, o de «tinytuya wizard»), y se quedan
cifradas en esta laptop. Al Echo solo llegan nombres y estados. Solo se leen estados y se mandan órdenes: las automatizaciones no se tocan.
Protocolos 3.3, 3.4 y 3.5. Sin cerraduras, portones, alarmas, sensores, infrarrojo ni aparatos Zigbee o Bluetooth detrás de un concentrador.
"""
import argparse
import asyncio
import base64
import binascii
import colorsys
import contextlib
import getpass
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .ajustes import Rutas, escribir

REG = logging.getLogger('rory.tuya')
PUERTO, MAX_TRAMA, MAX_ITEMS = 6668, 8192, 32
VERSIONES = ('3.3', '3.4', '3.5')
NEG1, NEG2, NEG3, CONTROL, ESTADO, LATIDO, CONSULTA, CONTROL_N, CONSULTA_N = 3, 4, 5, 7, 8, 9, 10, 13, 16
SIN_CABECERA = {NEG1, NEG2, NEG3, LATIDO, CONSULTA, CONSULTA_N}
CADA_LATIDO, ESPERA, CONFIRMA = 10, 4, 3
# Nada que abra la casa o afecte a la seguridad se maneja desde aquí, aunque tenga un «switch».
VETADAS = {'ms', 'jtmspro', 'jtmsbh', 'mk', 'gyms', 'hotelms', 'videolock', 'photolock', 'ckmkzq', 'ckqdkg', 'mal', 'sos', 'ywbj', 'rqbj', 'cobj', 'sfkzq', 'sp', 'wnykq', 'infrared_ac', 'infrared_tv'}
ENCHUFES = {'cz', 'pc', 'wkcz'}
BLANCOS = ('#FFD9A0', '#FFF1DC', '#E3EFFF')        # cálido, neutro y frío: los tres blancos de la paleta del Echo


class ErrorTuya(Exception):
    pass


# ---------- tramas ----------
def _ecb(clave, datos, cifrar=True):
    c = Cipher(algorithms.AES(clave), modes.ECB())
    c = c.encryptor() if cifrar else c.decryptor()
    return c.update(datos) + c.finalize()


def _rellena(b):
    n = 16 - len(b) % 16
    return b + bytes([n]) * n


def _descifra(clave, b):
    if not b or len(b) % 16:
        raise ErrorTuya('trama cifrada incompleta')
    t = _ecb(clave, b, False)
    if not 1 <= t[-1] <= 16 or t[-t[-1]:] != bytes([t[-1]]) * t[-1]:
        raise ErrorTuya('la clave no corresponde a este aparato')
    return t[:-t[-1]]


class Sesion:
    """Cifra y descifra las tramas de una conexión."""
    def __init__(self, version, clave):
        if version not in VERSIONES or len(clave) != 16:
            raise ErrorTuya('versión o clave no válidas')
        self.v, self.real, self.clave, self.sec, self.local = version, clave, clave, 1, b''

    def arma(self, cmd, datos=b''):
        if cmd not in SIN_CABECERA and self.v != '3.3':
            datos = self.v.encode() + bytes(12) + datos
        s, self.sec = self.sec, self.sec + 1
        if self.v == '3.5':
            cab, iv = struct.pack('>HIII', 0, s, cmd, len(datos) + 28), os.urandom(12)
            return b'\0\0\x66\x99' + cab + iv + AESGCM(self.clave).encrypt(iv, datos, cab) + b'\0\0\x99\x66'
        datos = _ecb(self.clave, _rellena(datos))
        if cmd not in SIN_CABECERA and self.v == '3.3':
            datos = b'3.3' + bytes(12) + datos
        fin = 36 if self.v == '3.4' else 8
        t = struct.pack('>4I', 0x55AA, s, cmd, len(datos) + fin) + datos
        return t + (hmac.digest(self.clave, t, 'sha256') if self.v == '3.4' else struct.pack('>I', binascii.crc32(t))) + b'\0\0\xaa\x55'

    async def lee(self, r):
        """(orden, contenido ya descifrado) de la siguiente trama."""
        pre = await r.readexactly(4)
        if pre == b'\0\0\x66\x99' and self.v == '3.5':
            cab = await r.readexactly(14)
            _, _, cmd, n = struct.unpack('>HIII', cab)
            if not 28 <= n <= MAX_TRAMA:
                raise ErrorTuya('trama de tamaño no válido')
            b = await r.readexactly(n + 4)
            try:
                t = AESGCM(self.clave).decrypt(b[:12], b[12:n], cab)
            except InvalidTag:
                raise ErrorTuya('la clave no corresponde a este aparato') from None
            if t[:3] == b'\0\0\0' and len(t) >= 4:      # código de resultado delante del contenido
                t = t[4:]
        elif pre == b'\0\0\x55\xaa' and self.v != '3.5':
            cab = await r.readexactly(12)
            _, cmd, n = struct.unpack('>3I', cab)
            fin = 36 if self.v == '3.4' else 8
            if not fin <= n <= MAX_TRAMA:
                raise ErrorTuya('trama de tamaño no válido')
            b = await r.readexactly(n)
            t, suma = b[:n - fin], b[n - fin:n - 4]
            todo = pre + cab + t
            if not hmac.compare_digest(suma, hmac.digest(self.clave, todo, 'sha256') if self.v == '3.4' else struct.pack('>I', binascii.crc32(todo))):
                raise ErrorTuya('trama dañada o clave equivocada')
            if t[:3] == b'\0\0\0' and len(t) >= 4 and (len(t) % 16 == 4 or t[4:7] == b'3.3'):
                t = t[4:]
            if t[:3] == b'3.3':
                t = t[15:]
            if t:
                t = _descifra(self.clave, t)
        else:
            raise ErrorTuya('el aparato habla otra versión del protocolo')
        return cmd, t[15:] if t[:3] == self.v.encode() else t

    async def negocia(self, r, w):
        """3.4 y 3.5: clave de sesión a partir de la clave del aparato. Comprueba que el aparato también la conoce."""
        if self.v == '3.3':
            return
        self.local = os.urandom(16)
        w.write(self.arma(NEG1, self.local))
        cmd, t = await self.lee(r)
        if cmd != NEG2 or len(t) < 48 or not hmac.compare_digest(t[16:48], hmac.digest(self.real, self.local, 'sha256')):
            raise ErrorTuya('la clave no corresponde a este aparato')
        remoto = t[:16]
        w.write(self.arma(NEG3, hmac.digest(self.real, remoto, 'sha256')))
        await w.drain()
        x = bytes(a ^ b for a, b in zip(self.local, remoto))
        self.clave = _ecb(self.real, x) if self.v == '3.4' else AESGCM(self.real).encrypt(self.local[:12], x, None)[:16]


# ---------- qué sabe hacer cada aparato ----------
def _rango(m, codigo, minimo, maximo):
    v = m[codigo].get('v') or {}
    lo, hi = v.get('min', minimo), v.get('max', maximo)
    return (lo, hi) if isinstance(lo, int) and isinstance(hi, int) and 0 <= lo < hi else (minimo, maximo)


def canales(dev, dps):
    """Lista de mandos de un aparato: {n, sw, tipo, bri, rb, temp, rt, col, modo, vel, vels, nom}. Con el mapa oficial si lo hay; si no, por los datos que da."""
    if dev.get('cat') in VETADAS or dev.get('sub'):
        return []
    m, sal = dev.get('mapa') or {}, []
    for c in sorted(m):
        g = re.fullmatch(r'switch_led(_\d)?', c)
        if g:
            f = g[1] or ''
            x = dict(n='', sw=m[c]['dp'], tipo='luz')
            b = next((k for k in ('bright_value_v2', 'bright_value') if not f and k in m), 'bright_value' + f)
            if b in m:
                x.update(bri=m[b]['dp'], rb=_rango(m, b, *((25, 255) if b == 'bright_value' and 'bright_value_v2' not in m else (10, 1000))))
            t = next((k for k in ('temp_value_v2', 'temp_value') if not f and k in m), None)
            if t:
                x.update(temp=m[t]['dp'], rt=_rango(m, t, 0, 1000 if t.endswith('v2') else 255))
            k = next((k for k in ('colour_data_v2', 'colour_data') if not f and k in m), None)
            if k and 'work_mode' in m:
                x.update(col=m[k]['dp'], v2=k.endswith('v2') or m[k]['dp'] == 24)
            if not f and 'work_mode' in m:
                x['modo'] = m['work_mode']['dp']
            sal.append(x)
    fan = next((c for c in ('fan_switch', 'switch_fan', 'switch') if c in m), None) if 'fan_speed' in m or dev.get('cat') in ('fs', 'fsd', 'fskg') else None
    if fan:             # el ventilador y su foco son dos mandos: apagar uno no toca el otro
        if not sal and 'light' in m:
            sal = [dict(sw=m['light']['dp'], tipo='luz')]
        for i, x in enumerate(sal):
            x.update(n='luz' if not i else f'l{i + 1}', nom=f'Foco{f" {i + 1}" if i else ""} {dev["nombre"]}')
        x = dict(n='', sw=m[fan]['dp'], tipo='ventilador', nom=dev['nombre'])
        tope = ((m.get('fan_speed') or {}).get('v') or {}).get('max', 3)
        if 'fan_speed' in m and tope in range(2, 7):     # las de 1 a 100 no son velocidades contadas
            x.update(vel=m['fan_speed']['dp'], vels=tope)
        sal.append(x)
    if not sal:
        tipo = 'enchufe' if dev.get('cat') in ENCHUFES else 'luz' if dev.get('cat') in ('kg', 'tgkg', 'tgq', 'dj', 'dd', 'fwd', 'xdd', 'dc') else 'otro'
        sal = [dict(n=(re.search(r'\d+$', c) or [''])[0], sw=m[c]['dp'], tipo=tipo) for c in sorted(m) if re.fullmatch(r'switch(_\d+)?', c)]
    if not m and dps:
        if isinstance(dps.get('20'), bool):
            sal = [dict(n='', sw=20, tipo='luz', **({'modo': 21} if '21' in dps else {}), **({'bri': 22, 'rb': (10, 1000)} if '22' in dps else {}),
                        **({'temp': 23, 'rt': (0, 1000)} if '23' in dps else {}), **({'col': 24, 'v2': True} if '24' in dps and '21' in dps else {}))]
        elif isinstance(dps.get('1'), bool) and dps.get('2') in ('white', 'colour', 'scene', 'scene_1', 'scene_2', 'scene_3', 'scene_4'):
            sal = [dict(n='', sw=1, tipo='luz', modo=2, **({'bri': 3, 'rb': (25, 255)} if '3' in dps else {}), **({'temp': 4, 'rt': (0, 255)} if '4' in dps else {}), **({'col': 5, 'v2': False} if '5' in dps else {}))]
        else:
            sal = [dict(n=k, sw=int(k), tipo='enchufe') for k in ('1', '2', '3', '4', '5', '6') if isinstance(dps.get(k), bool)]
    if len(sal) == 1:
        sal[0]['n'] = ''
    elif not fan:       # «apagador sala/frente» con dos canales: «luz sala» y «luz frente»
        p = [x.strip() for x in str(dev.get('nombre', '')).split('/')]
        if len(p) == len(sal) and all(p):
            if [s.casefold() for s in p] == ['apagador sala', 'frente']:
                p = ['luz sala', 'frente']
            antes = p[0].rpartition(' ')[0]
            for i, x in enumerate(sal):
                x['nom'] = f'{antes} {p[i]}' if i and antes else p[i]
    return sal


def nombre_de(dev, c): return recorta(c.get('nom') or dev['nombre'] + (f' {c["n"]}' if c['n'] else ''), 47)


# Cada marca escribe la velocidad a su manera (3, "3", "level_3" o "high"): se aprende de lo que el aparato dice y se le contesta igual.
PASOS = ('low', 'middle', 'high')


def vel_lee(c, dps):
    """Velocidad actual, o 0 si no se sabe."""
    x, v = dps.get(str(c.get('vel'))), 0
    if type(x) is int:
        v = x
    elif isinstance(x, str):
        g = re.fullmatch(r'(?:level_)?([0-9]{1,3})', x)
        v = int(g[1]) if g else {'low': 1, 'mid': 2, 'middle': 2, 'medium': 2, 'high': 3}.get(x, 0) if c['vels'] == 3 else 0
    return v if 0 <= v <= c['vels'] else 0


def vel_escribe(c, dps, v):
    x = dps.get(str(c['vel']))
    if type(x) is int:
        return v
    if x is None or isinstance(x, str) and re.fullmatch(r'[0-9]*', x):
        return str(v)
    if isinstance(x, str) and x.startswith('level_'):
        return f'level_{v}'
    if isinstance(x, str) and vel_lee(c, dps):
        return x if v == 2 and x[0] == 'm' else PASOS[v - 1]
    raise ErrorTuya('no reconozco cómo llama a sus velocidades')


def color_lee(s):
    """HSV de 0 a 1 de lo que da el aparato: 12 cifras (hhhhssssvvvv) o 14 (rrggbb0hhhssvv)."""
    if isinstance(s, str) and re.fullmatch(r'[0-9a-fA-F]{12}|[0-9a-fA-F]{14}', s):
        if len(s) == 12:
            return min(int(s[:4], 16) / 360, 1), min(int(s[4:8], 16) / 1000, 1), min(int(s[8:], 16) / 1000, 1)
        return min(int(s[6:10], 16) / 360, 1), int(s[10:12], 16) / 255, int(s[12:], 16) / 255
    return None


def color_escribe(h, s, v, v2):
    if v2:
        return f'{round(h * 360):04x}{round(s * 1000):04x}{round(v * 1000):04x}'
    r, g, b = (round(x * 255) for x in colorsys.hsv_to_rgb(h, s, v))
    return f'{r:02x}{g:02x}{b:02x}{round(h * 360):04x}{round(s * 255):02x}{round(v * 255):02x}'


def hexa(h, s): return '#' + ''.join(f'{round(x * 255):02X}' for x in colorsys.hsv_to_rgb(h, s, 1))


def estado_de(c, dps):
    """on, brillo de 1 a 100 y color de un mando."""
    d = lambda k: dps.get(str(c.get(k)))
    on, bri, color = d('sw') is True, 100, BLANCOS[0]
    hsv = color_lee(d('col')) if d('modo') == 'colour' else None
    if hsv:
        bri, color = round(hsv[2] * 100), hexa(hsv[0], hsv[1])
    else:
        if isinstance(d('bri'), int):
            bri = round(d('bri') * 100 / c['rb'][1])
        if isinstance(d('temp'), int):
            k = (d('temp') - c['rt'][0]) / (c['rt'][1] - c['rt'][0])
            color = BLANCOS[min(2, int(k * 3))]
    if 'vel' in c:
        bri = round(vel_lee(c, dps) * 100 / c['vels'])
    return on, max(1, min(100, bri)), color


def orden_a_dps(c, dps, on=None, bri=None, color=None, vel=None):
    """Lo que hay que escribir en el aparato. ErrorTuya si no sabe hacerlo."""
    d = lambda k: dps.get(str(c.get(k)))
    if on is False:
        return {str(c['sw']): False}
    sal = {str(c['sw']): True}
    if 'vel' in c and bri is not None:          # «brillo» de un ventilador: la barra de la pantalla
        vel, bri = max(1, int(bri * c['vels'] / 100 + .5)) if vel is None else vel, None
    if vel is not None:
        if 'vel' not in c:
            raise ErrorTuya('no tiene velocidades')
        if not 1 <= vel <= c['vels']:
            raise ErrorTuya('no tiene esa velocidad')
        sal[str(c['vel'])] = vel_escribe(c, dps, vel)
    hsv = color_lee(d('col')) if d('modo') == 'colour' else None
    if color is not None:
        if color.upper() in BLANCOS:
            if 'temp' not in c and 'col' not in c:
                raise ErrorTuya('no admite color')
            if 'modo' in c:
                sal[str(c['modo'])] = 'white'
            if 'temp' in c:
                lo, hi = c['rt']
                sal[str(c['temp'])] = round(lo + (hi - lo) * BLANCOS.index(color.upper()) / 2)
            if bri is None and hsv:
                bri = max(1, round(hsv[2] * 100))
            hsv = None
        else:
            if 'col' not in c:
                raise ErrorTuya('no admite color')
            h, s, _ = colorsys.rgb_to_hsv(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            hsv = (h, s, estado_de(c, dps)[1] / 100)
            sal[str(c['modo'])] = 'colour'
            if bri is None:
                sal[str(c['col'])] = color_escribe(*hsv, c['v2'])
    if bri is not None:
        bri = max(1, min(100, bri))
        if hsv:
            sal[str(c['col'])] = color_escribe(hsv[0], hsv[1], bri / 100, c['v2'])
        elif 'bri' not in c:
            raise ErrorTuya('no admite brillo')
        else:
            sal[str(c['bri'])] = max(c['rb'][0], round(c['rb'][1] * bri / 100))
            if 'modo' in c and d('modo') not in (None, 'white'):
                sal[str(c['modo'])] = 'white'
    return sal


# ---------- un aparato ----------
class Aparato:
    def __init__(self, dev, sitio=None, al_cambio=lambda: None):
        self.dev, self.id, self.nombre = dev, dev['id'], dev['nombre']
        self.ip, self.ver = (sitio or {}).get('ip'), (sitio or {}).get('ver')
        self.al_cambio, self.dps, self.en_linea, self.s, self.w, self.novedad, self.d22 = al_cambio, {}, False, None, None, asyncio.Event(), False
        self.puerto, self.latido = PUERTO, CADA_LATIDO

    async def _manda(self, cmd, m):
        self.w.write(self.s.arma(cmd, json.dumps(m, separators=(',', ':')).encode()))
        async with asyncio.timeout(ESPERA):
            await self.w.drain()

    async def consulta(self):
        if self.s.v != '3.3':
            return await self._manda(CONSULTA_N, {})
        base, t = dict(devId=self.id, uid=self.id, t=str(int(time.time()))), ('1', '2', '3', '4', '5', '20', '21', '22', '23', '24')
        if self.d22:        # algunos 3.3 solo contestan si se les dice qué datos se quieren
            suyos = [str(c[k]) for c in canales(self.dev, {}) for k in ('sw', 'vel') if k in c]
            return await self._manda(CONTROL_N, dict(base, dps={k: None for k in (*t, *suyos)}))
        await self._manda(CONSULTA, dict(base, gwId=self.id))

    async def _recibe(self, r):
        cmd, t = await self.s.lee(r)
        if b'data unvalid' in t and not self.d22 and self.s.v == '3.3':
            self.d22 = True
            await self.consulta()
        try:
            m = json.loads(t) if t[:1] == b'{' else {}
        except ValueError:
            m = {}
        dps = m.get('dps') or (m['data'].get('dps') if isinstance(m.get('data'), dict) else None)
        if isinstance(dps, dict) and dps:
            nuevo = {**self.dps, **{str(k): v for k, v in dps.items()}}
            cambio, self.dps = nuevo != self.dps, nuevo
            self.novedad.set()
            if cambio and self.en_linea:
                self.al_cambio()
            return True
        return False

    async def abre(self, ip, ver):
        """Conecta y no vuelve hasta haber leído el estado: eso prueba que la dirección, la versión y la clave son las suyas."""
        r = None
        try:
            async with asyncio.timeout(ESPERA):
                r, self.w = await asyncio.open_connection(ip, self.puerto)
                self.s = Sesion(ver, self.dev['clave'].encode('latin1'))
                await self.s.negocia(r, self.w)
                await self.consulta()
                while not await self._recibe(r):
                    pass
        except BaseException:
            self.cierra()
            raise
        self.ip, self.ver = ip, ver
        return r

    def cierra(self):
        if self.w:
            self.w.transport.abort()
        self.w, self.s = None, None

    async def vive(self, r):
        """Atiende la conexión hasta que se corta."""
        async def late():
            while True:
                await asyncio.sleep(self.latido)
                await self._manda(LATIDO, dict(gwId=self.id, devId=self.id) if self.s.v == '3.3' else {})
        t = asyncio.create_task(late())
        self.en_linea = True
        self.al_cambio()
        try:
            while True:
                async with asyncio.timeout(self.latido * 3):
                    await self._recibe(r)
        finally:
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)
            self.cierra()
            self.en_linea = False
            self.al_cambio()

    async def pon(self, dps):
        """Escribe y espera a que el propio aparato confirme los valores."""
        if not self.en_linea or not self.w:
            raise ErrorTuya('no responde')
        try:
            t = int(time.time())
            if self.s.v == '3.3':
                await self._manda(CONTROL, dict(devId=self.id, uid=self.id, t=str(t), dps=dps))
            else:
                await self._manda(CONTROL_N, dict(protocol=5, t=t, data=dict(dps=dps)))
            fin, preguntado = time.monotonic() + CONFIRMA, False
            igual = lambda x, y: x.lower() == y.lower() if isinstance(x, str) and isinstance(y, str) else x == y      # el color puede volver en mayúsculas
            while not all(igual(self.dps.get(k), v) for k, v in dps.items()):
                queda = fin - time.monotonic()
                if queda <= 0:
                    raise ErrorTuya('no confirmó el cambio')
                self.novedad.clear()
                try:
                    async with asyncio.timeout(min(queda, 1)):
                        await self.novedad.wait()
                except TimeoutError:
                    if not preguntado and self.w:
                        preguntado = True
                        await self.consulta()
        except (OSError, TimeoutError, AttributeError):       # se cortó a media orden
            raise ErrorTuya('no responde') from None


# ---------- todos ----------
class Almacen:
    """Claves cifradas con systemd-creds para este usuario y esta máquina. Las direcciones, aparte: no son secretas."""
    def __init__(self, rutas): self.cred, self.sitios = rutas.config / 'tuya.cred', rutas.datos / 'tuya-sitios.json'

    def _creds(self, op, entrada, *destino):
        r = subprocess.run(['systemd-creds', '--user', op, '--name=rory-tuya', *destino], input=entrada, capture_output=True, timeout=20)
        if r.returncode:
            raise ErrorTuya('systemd-creds no pudo ' + ('cifrar' if op == 'encrypt' else 'descifrar') + ' las claves de los aparatos')
        return r.stdout

    def hay(self): return self.cred.exists()
    def guardar(self, lista): escribir(self.cred, self._creds('encrypt', json.dumps(lista, ensure_ascii=False).encode(), '-', '-').decode())
    def leer(self): return json.loads(self._creds('decrypt', None, str(self.cred), '-')) if self.hay() else []

    def leer_sitios(self):
        with contextlib.suppress(OSError, ValueError):
            d = json.loads(self.sitios.read_text())
            if isinstance(d, dict):
                return {k: v for k, v in d.items() if isinstance(v, dict) and v.get('ver') in VERSIONES and isinstance(v.get('ip'), str)}
        return {}

    def guardar_sitios(self, d): escribir(self.sitios, json.dumps(d, indent=1))

    def borrar(self):
        self.cred.unlink(missing_ok=True)
        self.sitios.unlink(missing_ok=True)


def recorta(s, n):
    """Sin caracteres de control y en n bytes como mucho, sin partir letras."""
    return ''.join(c for c in str(s) if c.isprintable()).strip().encode()[:n].decode(errors='ignore')


def red_local():
    """La red /24 de la conexión principal. No envía nada: solo pregunta al sistema qué dirección usaría."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(('192.0.2.1', 9))
        except OSError:
            return None
        a = ipaddress.IPv4Address(s.getsockname()[0])
    return ipaddress.IPv4Network(f'{a}/24', strict=False) if a.is_private and not a.is_loopback else None


async def barrer(red, puerto=PUERTO):
    """Direcciones de la red de casa con el puerto de Tuya abierto."""
    turno = asyncio.Semaphore(48)

    async def una(ip):
        async with turno:
            with contextlib.suppress(OSError, TimeoutError):
                async with asyncio.timeout(1.5):
                    _, w = await asyncio.open_connection(ip, puerto)
                w.transport.abort()
                return ip
    return [x for x in await asyncio.gather(*(una(str(i)) for i in red.hosts())) if x] if red else []


class Tuya:
    """Proveedor de aparatos para el enlace: estado(), orden() y al_cambio."""
    def __init__(self, lista, sitios=None, guardar_sitios=lambda d: None, al_cambio=lambda: None, red=red_local, dormir=asyncio.sleep):
        self.al_cambio, self.sitios, self.guardar_sitios, self.red, self.dormir = al_cambio, dict(sitios or {}), guardar_sitios, red, dormir
        self.ap = [Aparato(d, self.sitios.get(d['id']), lambda: self.al_cambio()) for d in lista if not d.get('oculto') and not d.get('sub') and d.get('cat') not in VETADAS]
        self.busca, self.barrido, self.abiertas = asyncio.Lock(), -1e9, []

    async def _localiza(self, a):
        """Cambió de dirección o es nuevo: prueba su clave en los equipos de casa que tienen abierto el puerto de Tuya."""
        async with self.busca:
            if time.monotonic() - self.barrido > 120:
                self.abiertas, self.barrido = await barrer(self.red(), a.puerto), time.monotonic()
            ocupadas = {x.ip for x in self.ap if x is not a and x.en_linea}
            for ip in self.abiertas:
                if ip in ocupadas:
                    continue
                for v in ((a.ver,) if a.ver else ('3.5', '3.4', '3.3')):
                    with contextlib.suppress(OSError, EOFError, TimeoutError, ErrorTuya):
                        return await a.abre(ip, v)
        return None

    async def _mantiene(self, a):
        fallos = 0
        while True:
            r = None
            if a.ip and a.ver:
                with contextlib.suppress(OSError, EOFError, TimeoutError, ErrorTuya):
                    r = await a.abre(a.ip, a.ver)
            if r is None and (not a.ip or fallos >= 2):
                r = await self._localiza(a)
            if r is None:
                fallos += 1
            else:
                fallos = 0
                sitio = dict(ip=a.ip, ver=a.ver)
                if self.sitios.get(a.id) != sitio:
                    self.sitios[a.id] = sitio
                    with contextlib.suppress(OSError):
                        self.guardar_sitios(self.sitios)
                try:
                    await a.vive(r)
                except (OSError, EOFError, TimeoutError, ErrorTuya, AttributeError):
                    pass
            await self.dormir(min(120, 3 * 2 ** min(fallos, 6)))

    async def correr(self):
        tareas = [asyncio.create_task(self._mantiene(a)) for a in self.ap]
        try:
            await asyncio.gather(*tareas)
        finally:
            for t in tareas:
                t.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)

    def _mandos(self):
        for a in self.ap:
            for c in canales(a.dev, a.dps):
                yield (a.id + (f'/{c["sw"]}' if c['n'] else '')), a, c

    def estado(self):
        """Lo que se envía al Echo: nombres y estados. Ni claves ni direcciones."""
        items = []
        for ident, a, c in self._mandos():
            on, bri, color = estado_de(c, a.dps)
            items.append(dict(id=ident, name=nombre_de(a.dev, c), room=recorta(a.dev.get('cuarto', ''), 31), kind={'luz': 'bulb', 'enchufe': 'plug'}.get(c['tipo'], 'plug'),
                              on=on and a.en_linea, ok=a.en_linea, bri=bri, can_bri='bri' in c or 'vel' in c, can_color='col' in c, color=color, **(dict(vel=vel_lee(c, a.dps), vels=c['vels']) if 'vel' in c else {})))
        items.sort(key=lambda i: (i['kind'] == 'plug', i['room'], i['name']))
        return dict(ok=True, demo=False, items=items[:MAX_ITEMS])

    async def orden(self, m):
        """{id, on, bri, color, vel}, o id «luces» para todas las luces. Con «toque», viene el estado completo y solo se cambia lo distinto. Devuelve (bien, texto)."""
        on, bri, color, vel = m.get('on'), m.get('bri'), m.get('color'), m.get('vel')
        if not (on is None or isinstance(on, bool)) or not (bri is None or type(bri) is int and 0 <= bri <= 100) or not (color is None or isinstance(color, str) and re.fullmatch(r'#[0-9A-Fa-f]{6}', color)) or not (vel is None or type(vel) is int and 0 <= vel <= 100):
            return False, 'orden no válida'
        if bri == 0 or vel == 0:
            on, bri, color, vel = False, None, None, None
        if on is None and bri is None and color is None and vel is None:
            return False, 'orden vacía'
        todos = list(self._mandos())
        if m.get('id') == 'luces':
            cuales = [(a, c) for _, a, c in todos if c['tipo'] == 'luz' and a.en_linea]
        else:
            cuales = [(a, c) for i, a, c in todos if i == m.get('id')]
        if not cuales:
            return False, 'no hay luces conectadas' if m.get('id') == 'luces' else 'ese aparato no existe'

        async def una(a, c):
            b, k = bri, color
            if m.get('toque'):
                _, b0, k0 = estado_de(c, a.dps)
                b, k = (None if b == b0 or not c.keys() & {'bri', 'col', 'vel'} else b), (None if k is None or k.upper() == k0 or 'col' not in c else k)
            await a.pon(orden_a_dps(c, a.dps, on, b, k, vel))
        res = await asyncio.gather(*(una(a, c) for a, c in cuales), return_exceptions=True)
        for e in res:
            if isinstance(e, BaseException) and not isinstance(e, ErrorTuya):
                raise e
        mal = [f'{a.nombre}: {e}' for (a, _), e in zip(cuales, res) if e]
        return not mal, '; '.join(mal)[:200] if mal else 'hecho'


def para_echo(lista, sitios):
    """Lo que necesita el Echo para manejar los aparatos por su cuenta (rory-tuya.c): claves, direcciones conocidas y mandos ya resueltos. Sin los que no se manejan."""
    sal = []
    for d in lista:
        if d.get('oculto') or d.get('sub') or d.get('cat') in VETADAS or len(d.get('clave', '').encode()) != 16:
            continue
        c = canales(d, {})
        if d.get('mapa') and not c:         # tiene mapa y nada que encender: un sensor
            continue
        x = dict(id=d['id'], nom=recorta(d['nombre'], 44), cuarto=recorta(d.get('cuarto', ''), 31), clave=d['clave'])
        s = sitios.get(d['id']) or {}
        if s.get('ip') and s.get('ver') in VERSIONES:
            x.update(ip=s['ip'], ver=int(s['ver'].replace('.', '')))
        if c:
            x['mandos'] = [dict(n=k['n'], sw=k['sw'], luz=int(k['tipo'] == 'luz'), **({'bri': k['bri'], 'b0': k['rb'][0], 'b1': k['rb'][1]} if 'bri' in k else {}), **({'temp': k['temp'], 't0': k['rt'][0], 't1': k['rt'][1]} if 'temp' in k else {}),
                                **({'col': k['col'], 'v2': int(k['v2'])} if 'col' in k else {}), **({'modo': k['modo']} if 'modo' in k else {}), **({'vel': k['vel'], 'vels': k['vels']} if 'vel' in k else {}), **({'nom': recorta(k['nom'], 47)} if 'nom' in k else {})) for k in c]
        sal.append(x)
    return sal


# ---------- claves: plataforma oficial de Tuya o archivo de tinytuya ----------
REGIONES = {'us': 'openapi.tuyaus.com', 'us-e': 'openapi-ueaz.tuyaus.com', 'eu': 'openapi.tuyaeu.com', 'eu-w': 'openapi-weaz.tuyaeu.com', 'in': 'openapi.tuyain.com', 'cn': 'openapi.tuyacn.com', 'sg': 'openapi-sg.iotbing.com'}


def firma(ident, secreto, token, t, metodo, ruta, cuerpo=b''):
    texto = f'{ident}{token}{t}{metodo}\n{hashlib.sha256(cuerpo).hexdigest()}\n\n{ruta}'
    return hmac.new(secreto.encode(), texto.encode(), hashlib.sha256).hexdigest().upper()


class Nube:
    """Solo lectura, y solo al vincular."""
    def __init__(self, region, ident, secreto):
        import requests
        self.s, self.base, self.ident, self.secreto, self.token = requests.Session(), 'https://' + REGIONES[region], ident, secreto, ''
        self.token = self.pide('/v1.0/token?grant_type=1')['access_token']

    def pide(self, ruta):
        t = str(int(time.time() * 1000))
        cab = dict(client_id=self.ident, sign=firma(self.ident, self.secreto, self.token, t, 'GET', ruta), t=t, sign_method='HMAC-SHA256')
        if self.token:
            cab['access_token'] = self.token
        try:
            j = self.s.get(self.base + ruta, headers=cab, timeout=20, allow_redirects=False).json()
        except (OSError, ValueError):
            raise ErrorTuya('La plataforma de Tuya no responde.') from None
        if not isinstance(j, dict) or not j.get('success'):
            raise ErrorTuya(f'Tuya no aceptó la petición: {str((j or {}).get("msg", ""))[:120]} (código {(j or {}).get("code")})')
        return j['result']

    def aparatos(self):
        sal, sigue = [], ''
        for _ in range(20):
            r = self.pide('/v1.0/iot-01/associated-users/devices?' + (f'last_row_key={sigue}&' if sigue else '') + 'size=50')
            sal += r.get('devices') or []
            sigue = r.get('last_row_key') or ''
            if not r.get('has_more') or not sigue:
                break
        for d in sal:
            try:
                e = self.pide(f'/v1.1/devices/{d["id"]}/specifications')
                d['mapping'] = {str(x['dp_id']): x for x in (e.get('status') or []) + (e.get('functions') or []) if 'dp_id' in x}
            except (ErrorTuya, KeyError):
                d['mapping'] = {}
        return sal


class NubeQR:
    """Claves con el QR de Smart Life, sin cuenta de desarrollador. Es el acceso que Tuya abrió para Home Assistant (tuya-device-sharing-sdk),
    con su identificador público. Solo lectura, y la sesión se cierra al terminar."""
    PUERTA, CLIENTE, ESQUEMA = 'https://apigw.iotbing.com', 'HA_3y9q4ak7g4ephrvke', 'haauthorize'

    def __init__(self, codigo, sesion=None):
        if sesion is None:
            import requests
            sesion = requests.Session()
        self.s, self.codigo, self.base, self.token, self.refresco, self.terminal = sesion, codigo, '', '', '', ''

    def _json(self, metodo, url, **k):
        try:
            j = self.s.request(metodo, url, timeout=20, allow_redirects=False, **k).json()
        except (OSError, ValueError):
            raise ErrorTuya('Tuya no responde.') from None
        if not isinstance(j, dict):
            raise ErrorTuya('Tuya respondió algo que no entiendo.')
        return j

    def _puerta(self, metodo, resto='', **k):
        return self._json(metodo, f'{self.PUERTA}/v1.0/m/life/home-assistant/qrcode/tokens{resto}?' + urllib.parse.urlencode(dict(clientid=self.CLIENTE, usercode=self.codigo, **k)))

    def qr(self):
        """Pide el QR. Devuelve su token y el texto que lleva dentro."""
        j = self._puerta('POST', schema=self.ESQUEMA)
        t = (j.get('result') or {}).get('qrcode') if j.get('success') else None
        if not t:
            raise ErrorTuya(f'Tuya no dio el QR: {str(j.get("msg", ""))[:120]} (código {j.get("code")}). Revisa el código de usuario de la app.')
        return t, 'tuyaSmart--qrLogin?token=' + t

    def entra(self, token, segundos=150, cada=2):
        """Espera a que la persona escanee y acepte."""
        fin = time.monotonic() + segundos
        while time.monotonic() < fin:
            j = self._puerta('GET', '/' + urllib.parse.quote(token, safe=''))
            r = j.get('result')
            if j.get('success') and isinstance(r, dict) and r.get('access_token'):
                u = urllib.parse.urlsplit(str(r.get('endpoint', '')))
                if u.scheme != 'https' or not u.hostname:
                    raise ErrorTuya('Tuya dio una dirección que no es segura.')
                self.base, self.token, self.refresco, self.terminal = f'https://{u.netloc}', r['access_token'], r.get('refresh_token', ''), r.get('terminal_id', '')
                return
            time.sleep(cada)
        raise ErrorTuya('El QR caducó sin que se aceptara en la app. Vuelve a intentarlo.')

    def pide(self, ruta, params=None, cuerpo=None):
        """Peticiones y respuestas van cifradas con una clave que sale del identificador de cada petición."""
        rid = str(uuid.uuid4())
        llave = hashlib.md5((rid + self.refresco).encode()).hexdigest()
        aes = AESGCM(hmac.new(rid.encode(), llave.encode(), hashlib.sha256).hexdigest()[:16].encode())

        def cifra(d):
            n = binascii.hexlify(os.urandom(6))
            return (base64.b64encode(n) + base64.b64encode(aes.encrypt(n, json.dumps(d, separators=(',', ':')).encode(), None))).decode()
        q, b = cifra(params) if params else '', cifra(cuerpo) if cuerpo else ''
        cab = {'X-appKey': self.CLIENTE, 'X-requestId': rid, 'X-sid': '', 'X-time': str(int(time.time() * 1000)), 'X-token': self.token}
        cab['X-sign'] = hmac.new(llave.encode(), ('||'.join(f'{k}={v}' for k, v in cab.items() if v) + q + b).encode(), hashlib.sha256).hexdigest()
        j = self._json('POST' if cuerpo else 'GET', self.base + ruta, params=dict(encdata=q) if q else None, json=dict(encdata=b) if b else None, headers=cab)
        if not j.get('success'):
            raise ErrorTuya(f'Tuya no aceptó la petición: {str(j.get("msg", ""))[:120]} (código {j.get("code")})')
        if not j.get('result') or not isinstance(j['result'], str):
            return j.get('result')
        try:
            c = base64.b64decode(j['result'])
            t = aes.decrypt(c[:12], c[12:], None).decode()
        except (InvalidTag, ValueError):
            raise ErrorTuya('No pude descifrar la respuesta de Tuya.') from None
        try:
            return json.loads(t)
        except ValueError:
            return t

    def aparatos(self):
        sal = []
        for casa in self.pide('/v1.0/m/life/users/homes') or []:
            sal += self.pide('/v1.0/m/life/ha/home/devices', dict(homeId=str(casa['ownerId']))) or []
        for d in sal:
            d['mapping'] = {}
            with contextlib.suppress(ErrorTuya, KeyError, TypeError, AttributeError):
                for x in self.pide(f'/v1.0/m/life/devices/{d["id"]}/status')['dpStatusRelationDTOS']:
                    # Con otra conversión, el rango es el de la nube y no el que usa el aparato.
                    d['mapping'][str(x['dpId'])] = dict(code=x['statusCode'], values=x.get('valueDesc') if x.get('valueConvert') == 'default' else {})
        return sal

    def sale(self):
        with contextlib.suppress(ErrorTuya):
            self.pide('/v1.0/m/token/terminal/expire', cuerpo=dict(accessToken=self.token, terminalId=self.terminal))


def vincular_qr(codigo):
    n = NubeQR(codigo)
    token, texto = n.qr()
    print('En el teléfono, abre Smart Life o Tuya Smart, toca + › Escanear, apunta a este QR y acepta. Dura unos dos minutos.', flush=True)
    with tempfile.TemporaryDirectory(prefix='rory-qr-') as d:     # solo lo lee este usuario y se borra al terminar
        try:
            if sys.stdout.isatty():
                subprocess.run(['qrencode', '-t', 'ANSIUTF8'], input=texto.encode(), check=True)
            else:                                                 # sin terminal a la vista: se abre en la pantalla
                subprocess.run(['qrencode', '-s', '14', '-o', d + '/qr.png'], input=texto.encode(), check=True)
                subprocess.Popen(['xdg-open', d + '/qr.png'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except (OSError, subprocess.CalledProcessError):
            raise ErrorTuya('No pude mostrar el QR: hace falta qrencode.') from None
        n.entra(token)
    try:
        return n.aparatos()
    finally:
        n.sale()


def importar(crudo):
    """De la lista de Tuya o de devices.json de tinytuya a lo que se guarda."""
    sal = []
    for d in crudo if isinstance(crudo, list) else []:
        ident, clave = str(d.get('id', '')), d.get('local_key') or d.get('key') or ''
        if not re.fullmatch(r'[0-9A-Za-z]{8,32}', ident) or any(x['id'] == ident for x in sal):
            continue
        mapa = {}
        for dp, x in (d.get('mapping') or {}).items():
            if not isinstance(x, dict) or not str(dp).isdigit() or not isinstance(x.get('code'), str):
                continue
            v = x.get('values')
            with contextlib.suppress(ValueError):
                v = json.loads(v) if isinstance(v, str) else v
            mapa[x['code']] = dict(dp=int(dp), v={k: v[k] for k in ('min', 'max') if k in v} if isinstance(v, dict) else {})
        sub = bool(d.get('sub') or d.get('gateway_id') or d.get('node_id')) or len(str(clave)) != 16
        sal.append(dict(id=ident, nombre=recorta(d.get('name') or ident, 44), clave='' if sub else str(clave), cat=str(d.get('category') or ''), mapa=mapa, sub=sub, cuarto=''))
    return sal


def mezclar(viejos, nuevos):
    """Al volver a vincular se conservan el cuarto y lo oculto."""
    antes = {d['id']: d for d in viejos}
    return [dict(d, **{k: antes[d['id']][k] for k in ('cuarto', 'oculto') if d['id'] in antes and k in antes[d['id']]}) for d in nuevos]


def _elige(lista, que):
    c = [d for d in lista if d['id'] == que or d['nombre'].lower() == que.lower()]
    if len(c) != 1:
        raise ErrorTuya('No encuentro ese aparato. Usa el nombre o el identificador de «rory-tuya lista».')
    return c[0]


async def _conecta(alm, lista, segundos):
    t = Tuya(lista, alm.leer_sitios(), alm.guardar_sitios)
    c = asyncio.create_task(t.correr())
    try:
        fin = time.monotonic() + segundos
        while time.monotonic() < fin and not all(a.en_linea for a in t.ap):
            await asyncio.sleep(.2)
        yield t
    finally:
        c.cancel()
        await asyncio.gather(c, return_exceptions=True)


async def _estado(alm, lista):
    async for t in _conecta(alm, lista, 45):
        for i in t.estado()['items']:
            print(('●' if i['on'] else '○') if i['ok'] else '✕', i['name'], f'({i["room"]})' if i['room'] else '', f'{i["bri"]} %' if i['on'] and i['can_bri'] else '', '' if i['ok'] else 'no responde', f'[{i["id"]}]')
        for a in t.ap:
            if not canales(a.dev, a.dps):
                print('–', a.nombre, 'no responde' if not a.en_linea else 'conectado, pero no tiene nada que se pueda encender desde aquí')


async def _orden(alm, lista, m):
    async for t in _conecta(alm, [d for d in lista if d['id'] == m['id'].split('/')[0]], 45):
        return await t.orden(m)


def main():
    ap = argparse.ArgumentParser(prog='rory-tuya', description='Vincula y maneja los aparatos Tuya o Smart Life de la casa por la red local.')
    sub = ap.add_subparsers(dest='orden', required=True)
    sub.add_parser('buscar', help='dice qué equipos de la red tienen abierto el puerto de Tuya')
    p = sub.add_parser('qr', help='vincula escaneando un QR con la app Smart Life o Tuya Smart; no necesita cuenta de desarrollador')
    p.add_argument('--codigo', help='código de usuario: en la app, Yo › Ajustes › Cuenta y seguridad › Código de usuario')
    p = sub.add_parser('vincular', help='pide la lista y las claves a tu proyecto de la plataforma de Tuya (platform.tuya.com)')
    p.add_argument('--region', choices=sorted(REGIONES), default='us')
    p = sub.add_parser('importar', help='toma el devices.json de «tinytuya wizard»')
    p.add_argument('archivo')
    sub.add_parser('lista', help='aparatos vinculados, sin claves')
    sub.add_parser('estado', help='se conecta y muestra cómo están')
    p = sub.add_parser('cuarto', help='pone un aparato en un cuarto')
    p.add_argument('aparato')
    p.add_argument('cuarto')
    for o, h in (('ocultar', 'no lo usa ni lo enseña en el Echo'), ('mostrar', 'lo vuelve a usar')):
        sub.add_parser(o, help=h).add_argument('aparato')
    for o in ('encender', 'apagar'):
        sub.add_parser(o).add_argument('aparato', help='nombre o identificador')
    sub.add_parser('borrar', help='olvida las claves en esta laptop')
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    alm = Almacen(Rutas().crear())
    try:
        if a.orden == 'buscar':
            print('Equipos con el puerto de Tuya abierto:', ', '.join(asyncio.run(barrer(red_local()))) or 'ninguno')
            return
        if a.orden in ('qr', 'vincular', 'importar'):
            if a.orden == 'qr':
                crudo = vincular_qr((a.codigo or input('Código de usuario (en la app: Yo › Ajustes › Cuenta y seguridad): ')).strip())
            elif a.orden == 'vincular':
                ident, secreto = input('Access ID: ').strip(), getpass.getpass('Access Secret (no se muestra ni se guarda): ').strip()
                crudo = Nube(a.region, ident, secreto).aparatos()
            else:
                try:
                    with open(a.archivo, encoding='utf-8') as f:
                        crudo = json.load(f)
                except (OSError, ValueError):
                    raise ErrorTuya('No pude leer ese archivo.') from None
            nuevos = importar(crudo)
            if not nuevos:
                raise ErrorTuya('No hay aparatos en esa cuenta de Smart Life.' if a.orden == 'qr' else 'No hay aparatos. En la plataforma de Tuya, vincula tu cuenta de Smart Life en «Devices › Link App Account».')
            alm.guardar(mezclar(alm.leer(), nuevos))
            usa = [d for d in nuevos if not d['sub'] and d['cat'] not in VETADAS]
            print(f'{len(usa)} aparatos vinculados.' + (f' {len(nuevos) - len(usa)} no se pueden manejar así (cerraduras, alarmas, infrarrojo o detrás de un concentrador).' if len(usa) < len(nuevos) else ''))
            print('Si el enlace con el Echo ya está en marcha, reinícialo para que los tome.')
            return
        if a.orden == 'borrar':
            alm.borrar()
            print('Claves borradas.')
            return
        lista = alm.leer()
        if not lista:
            raise ErrorTuya('No hay aparatos vinculados. Usa: rory-tuya qr')
        if a.orden == 'lista':
            for d in lista:
                print(d['nombre'], f'({d["cuarto"]})' if d.get('cuarto') else '', f'[{d["id"]}]', 'oculto' if d.get('oculto') else 'no se maneja desde aquí' if d['sub'] or d['cat'] in VETADAS else '')
        elif a.orden == 'estado':
            asyncio.run(_estado(alm, lista))
        elif a.orden in ('cuarto', 'ocultar', 'mostrar'):
            d = _elige(lista, a.aparato)
            d.update(cuarto=recorta(a.cuarto, 31)) if a.orden == 'cuarto' else d.update(oculto=a.orden == 'ocultar')
            alm.guardar(lista)
        else:
            ident = a.aparato if '/' in a.aparato else _elige(lista, a.aparato)['id']
            bien, texto = asyncio.run(_orden(alm, lista, dict(id=ident, on=a.orden == 'encender'))) or (False, 'ese aparato no se maneja desde aquí')
            print(texto)
            sys.exit(0 if bien else 1)
    except ErrorTuya as e:
        sys.exit(str(e))


if __name__ == '__main__':
    main()
