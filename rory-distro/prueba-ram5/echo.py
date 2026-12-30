"""Consola USB del Echo para la prueba temporal en RAM (fase 2, paso 1). Reutiliza el transporte de respaldo/consola.py.
Toda salida que se muestra pasa por limpiar(): sin serie, MAC, IP, claves ni nombres de red."""
import sys, os, hashlib, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'respaldo'))
import consola
from consola import Fallo
import re
_MAC12 = re.compile(r'(?i)\b[0-9a-f]{12}\b')
def limpiar(t, serie=''): return _MAC12.sub('<mac>', consola.limpiar(t, serie))

class Echo(consola.Consola):
    def __init__(self):
        p = consola.buscar()
        if not p: raise Fallo('no se encuentra la consola USB del Echo')
        super().__init__(p); self.despertar(); self.s = self._orden("sed 's/.*androidboot.serialno=\\([^ ]*\\).*/\\1/' /proc/cmdline", 10)[0].decode().strip()
    def sh(self, cuerpo, plazo=60, crudo=False):
        b, r = self._orden(cuerpo, plazo); t = b.decode('utf-8', 'replace').replace('\r\n', '\n')
        return (t if crudo else limpiar(t, self.s)), r
    def ver(self, cuerpo, plazo=60):
        t, r = self.sh(cuerpo, plazo); print(t.rstrip() + ('' if r == 0 else f'\n[estado {r}]')); return t, r
    def leer_archivo(self, ruta, salida, plazo=60):
        n = int(self._orden(f"stat -c %s '{ruta}'", 10)[0]); return self._orden(f"cat '{ruta}'", plazo, n, salida)
    def enviar_archivo(self, local, remoto, trozo=256):
        """Copia un archivo al Echo (a RAM) por la consola, en base64, y comprueba su SHA-256."""
        import base64
        datos = open(local, 'rb').read(); b = base64.b64encode(datos); suma = hashlib.sha256(datos).hexdigest()
        self.n += 1; z = f'FIN{os.getpid()}x{self.n}'
        self._enviar(f"T=$(stty -g); stty raw -echo; head -c {len(b)} | base64 -d > '{remoto}'; printf '%s%s %s\\n' {z[:3]} {z[3:]} $?; stty $T\n")
        time.sleep(.5); t0 = time.time()
        for i in range(0, len(b), trozo):
            consola.select.select([], [self.fd], [], 5); w = 0; c = b[i:i + trozo]
            while w < len(c): w += os.write(self.fd, c[w:])
            time.sleep(.001)
        buf, fin = b'', time.monotonic() + 120
        while (z.encode() + b' ') not in buf or not buf.split(z.encode() + b' ', 1)[1].count(b'\n'):
            if time.monotonic() > fin: raise Fallo('la copia al Echo no terminó')
            buf += self._trozo(1) or b''
        self.vaciar(.2); r, _ = self.sh(f"sha256sum '{remoto}'", 60, crudo=True)
        ok = r.split()[0] == suma if r.split() else False
        return ok, round(time.time() - t0, 1), suma

if __name__ == '__main__':
    e = Echo()
    try:
        for cmd in sys.argv[1:]: print('$', cmd[:90]); e.ver(cmd, 120)
    finally: e.cerrar()
