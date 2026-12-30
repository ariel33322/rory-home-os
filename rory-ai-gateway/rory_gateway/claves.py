"""Claves de API cifradas con systemd-creds para este usuario y esta máquina. Sin alternativa en texto plano."""
import os
import subprocess

PROVEEDORES = ('openai', 'anthropic', 'gemini')


class ErrorClave(Exception):
    pass


class Claves:
    def __init__(self, rutas):
        self.dir = rutas.config / 'claves'

    def _ruta(self, p):
        if p not in PROVEEDORES:
            raise ErrorClave('proveedor desconocido')
        return self.dir / f'{p}.cred'

    def _creds(self, op, p, entrada, *destino):
        r = subprocess.run(['systemd-creds', '--user', op, f'--name=rory-{p}', *destino], input=entrada, capture_output=True, timeout=20)
        if r.returncode:
            raise ErrorClave('systemd-creds no pudo ' + ('cifrar' if op == 'encrypt' else 'descifrar') + ' la clave')
        return r.stdout

    def guardar(self, p, clave):
        clave = clave.strip()
        if not 8 <= len(clave) <= 4096 or not clave.isascii() or not clave.isprintable() or ' ' in clave:
            raise ErrorClave('eso no parece una clave de API')
        ruta = self._ruta(p)
        self.dir.mkdir(mode=0o700, exist_ok=True)
        cifrada = self._creds('encrypt', p, clave.encode(), '-', '-')
        tmp = ruta.with_suffix('.tmp')
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'wb') as f:
            f.write(cifrada)
        tmp.replace(ruta)

    def leer(self, p):
        ruta = self._ruta(p)
        return self._creds('decrypt', p, None, str(ruta), '-').decode() if ruta.exists() else None

    def tiene(self, p): return self._ruta(p).exists()
    def borrar(self, p): self._ruta(p).unlink(missing_ok=True)
