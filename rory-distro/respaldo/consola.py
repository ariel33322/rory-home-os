"""Consola USB del Echo, solo para leer. Cada orden sale de una lista cerrada: aquí no hay forma de escribir en el equipo."""
import base64, fcntl, glob, hashlib, os, re, select, termios, time, tty

BLOQUES = re.compile(r'mmcblk0(p([1-9]|1[0-6])|boot[01])?')
LEER = {  # nombre -> orden que solo lee
    'identidad': 'cat /etc/techo5-release; uname -a; cat /proc/uptime; cat /proc/version',
    'arranque': 'cat /proc/cmdline',
    'particiones': 'cat /proc/partitions; for p in /sys/class/block/mmcblk0*; do echo "== ${p##*/} $(cat $p/size) ro=$(cat $p/ro)"; grep PARTNAME $p/uevent; done',
    'montajes': 'cat /proc/mounts; df -k',
    'ranuras': 'cat /run/techo5/slot; echo; for f in /store/active /store/active618 /store/rescue /store/.techo5-store /store/slots/*.state; do [ -e $f ] && echo "$f: $(cat $f)"; done; ls -la /store /store/slots; for s in /store/slots/*/; do echo "== $s"; cat $s/etc/techo5-release; ls -la $s; du -sk $s; done',
    'memoria': 'cat /proc/meminfo; ps -o pid,user,vsz,rss,comm 2>/dev/null',
    'entrada': 'cat /proc/bus/input/devices; ls -l /dev/input /dev/graphics /dev/fb0 /dev/snd /dev/mali0 /dev/watchdog /dev/dri',
    'pantalla': 'for f in /sys/class/graphics/fb0/*; do [ -f $f ] && echo "$f: $(head -c 200 $f 2>/dev/null)"; done; for f in /sys/class/leds/lcd-backlight/*; do [ -f $f ] && echo "$f: $(head -c 100 $f 2>/dev/null)"; done',
    'sonido': 'cat /proc/asound/cards /proc/asound/pcm; for f in /sys/bus/i2c/devices/*/name; do echo "$f: $(cat $f)"; done',
    'modulos': 'cat /proc/modules; ls -laR /vendor/lib/modules /vendor/firmware; ls -la /store/vendor',
    'nucleo': 'dmesg',
    'config': 'zcat /proc/config.gz',
    'silencio': 'for f in /sys/devices/platform/gpio-privacy/*; do [ -f $f ] && echo "$f: $(head -c 60 $f 2>/dev/null)"; done',
    'red': 'netstat -ltn',
    'datos': 'ls -la /data /data/techo5-linux /data/misc/techo5 /data/techo5-addons; du -sk /data/* 2>/dev/null; cat /data/techo5-linux/kernel/state 2>/dev/null',
}


class Fallo(Exception): pass
class Inaccesible(Fallo): pass  # una partición concreta; la consola sigue sana


CLAVES = re.compile(r'(?i)\b([\w.\-]*(?:serial|mac|unlock|token|secret|passw|psk|key|code|ssid|uuid|cid)[\w.\-]*)(\s*[=:]\s*)("[^"]*"|\S+)')
LINEAS = re.compile(r'(?i)ssid|bssid|psk|passphrase|wpa_supplicant|wpa_cli|hostname|idme|efuse|nvram|\[rsn\]|\bscan (?:result|done)')
PATRONES = [(re.compile(r'(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b'), '<mac>'), (re.compile(r'\b(?!0\.0\.0\.0\b|127\.)(?:\d{1,3}\.){3}\d{1,3}\b'), '<ip>'),
            (re.compile(r'(?i)(?<![\w:])(?=[0-9a-f:]*::|(?:[0-9a-f]{1,4}:){7})[0-9a-f:]*:[0-9a-f:]+(?![\w:])'), '<ip6>'), (re.compile(r'(?i)\b[0-9a-f]{32,}\b|\b[A-Za-z0-9+/]{43}='), '<clave>')]


def limpiar(t, serie=''):
    """Quita de un diagnóstico lo que identifica al equipo, a la red o a su dueño."""
    if serie: t = t.replace(serie, '<serie>')
    fuera = []
    for l in t.split('\n'):
        if LINEAS.search(l): fuera.append('<línea omitida por privacidad>'); continue
        l = CLAVES.sub(r'\1\2<oculto>', l)
        for p, c in PATRONES: l = p.sub(c, l)
        fuera.append(l)
    return re.sub(r'(?:<línea omitida por privacidad>\n){2,}', '<líneas omitidas por privacidad>\n', '\n'.join(fuera))


def buscar():
    for d in sorted(glob.glob('/sys/class/tty/ttyACM*')):
        u = os.path.realpath(d + '/device/..')
        try: v = open(u + '/idVendor').read().strip() + ':' + open(u + '/idProduct').read().strip()
        except OSError: continue
        if v in ('1d6b:0104', '0e8d:2008', '18d1:4ee7') or 'TECHO5' in _lee(u + '/manufacturer'): return '/dev/' + os.path.basename(d)
    return None


def _lee(p):
    try: return open(p).read()
    except OSError: return ''


class Consola:
    def __init__(self, puerto):
        self.fd = os.open(puerto, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(self.fd)  # ya mismo: con eco, lo que dice el Echo volvería a su consola como órdenes
        fcntl.ioctl(self.fd, termios.TIOCEXCL)
        self.n = 0

    def cerrar(self): os.close(self.fd)

    def _trozo(self, plazo):
        if not select.select([self.fd], [], [], plazo)[0]: return None
        try: b = os.read(self.fd, 1 << 16)
        except BlockingIOError: return b''
        except OSError as e: raise Fallo(f'la consola USB desapareció: {e}')
        if not b: raise Fallo('la consola USB se cerró')
        return b

    def _enviar(self, s):
        b = s.encode()
        while b:
            select.select([], [self.fd], [], 5)
            b = b[os.write(self.fd, b[:64]):]
            time.sleep(.002)

    def vaciar(self, quieto=.4):
        while self._trozo(quieto): pass

    def despertar(self):
        self.vaciar()
        self._enviar('\x15\n')
        self.vaciar()

    def _orden(self, cuerpo, plazo, tam=None, salida=None, avance=None):
        """Ejecuta y devuelve (bytes, estado). Con tam, la salida son exactamente tam bytes en crudo."""
        self.n += 1
        a, z = f'INI{os.getpid()}x{self.n}', f'FIN{os.getpid()}x{self.n}'
        # Las marcas van partidas para que el eco de la propia orden no se confunda con ellas.
        # opost fuera para no alterar binarios; al acabar se deja la terminal como estaba.
        self._enviar(f"T=$(stty -g); stty raw -echo; printf '%s%s\\n' {a[:3]} {a[3:]}; ( {cuerpo} ) 2>/dev/null; R=$?; printf '%s%s %s\\n' {z[:3]} {z[3:]} $R; stty $T\n")
        buf, fin = b'', time.monotonic() + 15
        ini, marca = a.encode() + b'\n', z.encode() + b' '
        while ini not in buf:
            if time.monotonic() > fin: raise Fallo('la consola no responde')
            buf += self._trozo(1) or b''
        buf = buf.split(ini, 1)[1]
        h, hechos, ultimo = hashlib.sha256(), 0, time.monotonic()
        if tam is not None:
            while hechos < tam:
                if buf:
                    t, buf = buf[:tam - hechos], buf[tam - hechos:]
                    salida.write(t); h.update(t); hechos += len(t); ultimo = time.monotonic()
                    if avance: avance(hechos, tam)
                    if hechos == tam: break
                r = self._trozo(1)
                if r: buf += r
                elif time.monotonic() - ultimo > plazo: raise Fallo(f'copia detenida en {hechos} de {tam} bytes')
        while True:
            if marca in buf and b'\n' in buf.split(marca, 1)[1]: break
            r = self._trozo(1)
            if r: buf += r; ultimo = time.monotonic()
            elif time.monotonic() - ultimo > plazo: raise Fallo('la orden no terminó a tiempo')
        cuerpo_b, resto = buf.split(marca, 1)
        if tam is not None and cuerpo_b: raise Fallo(f'sobraron {len(cuerpo_b)} bytes: la copia no es fiable')
        self.vaciar(.15)
        return (cuerpo_b if tam is None else h.hexdigest()), int(resto.split(b'\n')[0])

    # --- lo único que se puede pedir ---
    def leer(self, nombre, plazo=60): return self._orden(LEER[nombre], plazo)[0].decode('utf-8', 'replace').replace('\r\n', '\n')

    def serie(self): return self._orden("sed 's/.*androidboot.serialno=\\([^ ]*\\).*/\\1/' /proc/cmdline", 10)[0].decode().strip()

    @staticmethod
    def _bloque(dev):
        if not BLOQUES.fullmatch(dev): raise ValueError(dev)
        return dev

    def tamano(self, dev): return 512 * int(self._orden(f'cat /sys/class/block/{self._bloque(dev)}/size', 10)[0])

    def suma(self, dev, plazo=900):
        # sin dependencia del caché: O_DIRECT si busybox lo admite
        r, e = self._orden(f'sha256sum /dev/{self._bloque(dev)}', plazo)
        s = r.split(b' ')[0].decode().strip()
        if e or not re.fullmatch('[0-9a-f]{64}', s): raise Inaccesible(f'no se pudo leer {dev}')
        return s

    def volcar(self, dev, salida, avance=None, plazo=60):
        t = self.tamano(dev)
        if not t: raise Inaccesible(f'{dev} no aparece')
        s, e = self._orden(f'cat /dev/{self._bloque(dev)}', plazo, t, salida, avance)
        if e: raise Fallo(f'lectura incompleta de {dev}')
        return s

    def archivo(self, carpeta, salida, plazo=300):
        """tar.gz de una carpeta en uso, en base64 y por líneas para no acumularlo en memoria."""
        if carpeta != '/data': raise ValueError(carpeta)
        self.n += 1
        a, z = f'INI{os.getpid()}x{self.n}', f'FIN{os.getpid()}x{self.n}'
        self._enviar(f"T=$(stty -g); stty raw -echo; printf '%s%s\\n' {a[:3]} {a[3:]}; (tar -C {carpeta} -cf - . | gzip -1 | base64) 2>/dev/null; printf '%s%s\\n' {z[:3]} {z[3:]}; stty $T\n")
        ini, fin, buf, dentro, b64, total, ultimo = a.encode(), z.encode(), b'', False, b'', 0, time.monotonic()
        while True:
            r = self._trozo(1)
            if not r:
                if time.monotonic() - ultimo > plazo: raise Fallo('la copia de datos se detuvo')
                continue
            ultimo = time.monotonic(); *lineas, buf = (buf + r).split(b'\n')
            for l in lineas:
                l = l.strip(b'\r')
                if not dentro: dentro = l.endswith(ini); continue
                if l == fin:
                    if len(b64) % 4: raise Fallo('la copia de datos llegó cortada')
                    total += salida.write(base64.b64decode(b64, validate=True)); self.vaciar(.15); return total
                b64 += l
            n = len(b64) // 4 * 4
            if n > 1 << 16:  # base64 sin relleno hasta el final, así que se puede ir decodificando
                total += salida.write(base64.b64decode(b64[:n], validate=True)); b64 = b64[n:]
