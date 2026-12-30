"""Actualiza el Echo a la última imagen por la consola USB. Antes, en el Echo: volumen + y − 5 s › «Abrir la consola USB», con el cable a la Dell. actualizar.py [reinicia]"""
import hashlib, sys, tarfile
from pathlib import Path
AQUI = Path(__file__).resolve().parent; sys.path.insert(0, str(AQUI.parent / 'prueba-ram5')); V = (AQUI.parent / 'VERSION').read_text().strip()
IMG = sorted(AQUI.parent.glob(f'salida/*a/rory-os-{V}.tar.gz'))[-1]; I = '/run/rory-inst'


def sumas(img=IMG):
    """La del archivo y la de su contenido, calculada igual que en el Echo."""
    with tarfile.open(img) as t:
        fs = sorted(m.name.encode() for m in t if m.isreg())
        dentro = hashlib.sha256(b''.join(hashlib.sha256(t.extractfile(n.decode()).read()).hexdigest().encode() + b'  ' + n + b'\n' for n in fs)).hexdigest()
    return hashlib.sha256(Path(img).read_bytes()).hexdigest(), dentro


if __name__ == '__main__':
    import echo
    suma, dentro = sumas(); e = echo.Echo()
    try:
        e.ver(f'cat /etc/rory-release; rm -rf {I}; mkdir -m 700 {I}')
        for f, n in ((IMG, 'rory-os.tar.gz'), (AQUI.parent / 'sistema/raiz/usr/libexec/rory/actualizar', 'actualizar.sh')):
            ok, s, _ = e.enviar_archivo(str(f), f'{I}/{n}'); print(n, 'BIEN' if ok else 'FALLA', s, 's', flush=True)
            if not ok: raise SystemExit(1)
        o, r = e.sh(f'sh {I}/actualizar.sh {I}/rory-os.tar.gz {suma} {dentro} 2>&1', 240); print(o.strip()); e.sh(f'rm -rf {I}')
        if r or 'instalada' not in o: raise SystemExit('No se actualizó; el Echo sigue con la versión que tenía.')
        if 'reinicia' in sys.argv: e.sh('sync; (sleep 1; kill -TERM 1) >/dev/null 2>&1 &'); print('El Echo se reinicia.')
    finally: e.cerrar()
