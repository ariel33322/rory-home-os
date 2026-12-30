"""Sube la imagen a la RAM del Echo e instala en B. La clave de Gemini se lee de Rory Assistant y va a /data/rory/voz (0600, uid 203); nunca se imprime."""
import sys, os, json, hashlib, tarfile, tempfile
sys.path.insert(0, '../prueba-ram5'); import echo
IMG = '../salida/023b/rory-os-0.2.3.tar.gz'; I = '/run/rory-inst'
suma = hashlib.sha256(open(IMG, 'rb').read()).hexdigest()
with tarfile.open(IMG) as t:
    fs = sorted((m.name.encode() for m in t if m.isreg())); esperada = hashlib.sha256(b''.join(hashlib.sha256(t.extractfile(n.decode()).read()).hexdigest().encode() + b'  ' + n + b'\n' for n in fs)).hexdigest()
e = echo.Echo()
with tempfile.TemporaryDirectory(prefix='voz-') as d:
    c = os.path.join(d, 'voz-clave'); fd = os.open(c, os.O_WRONLY | os.O_CREAT, 0o600); os.write(fd, json.load(open(os.path.expanduser('~/.config/rory-assistant/secrets.json')))['gemini'].encode()); os.close(fd)
    try:
        e.ver(f'rm -rf {I}; mkdir -m 700 {I}; stat -f -c %T {I}')
        for f, n in ((IMG, 'rory-os.tar.gz'), (c, 'voz-clave'), ('../voz/datos/voz-recuerdos.json', 'voz-recuerdos.json'), ('instalar-ranura.sh', 'instalar-ranura.sh'), ('prueba-arranque', 'prueba-arranque')):
            ok, s, h = e.enviar_archivo(f, f'{I}/{n}'); print(n, 'BIEN' if ok else 'FALLA', s, 's', flush=True)
            if not ok: raise SystemExit(1)
        o, r = e.sh(f'sh {I}/instalar-ranura.sh {suma} 2>&1', 180, crudo=True); print(o, r)
        if r or f'suma {esperada}' not in o: raise SystemExit('FALLA: la ranura B no coincide con la imagen; no se activa')
        print('B coincide archivo por archivo con la imagen')
        e.ver(f'D=/data/rory/voz; mkdir -p $D; chmod 711 /data/rory; chmod 700 $D; for f in voz-clave voz-recuerdos.json; do cp {I}/$f $D/$f; chmod 600 $D/$f; done; chown -R 203:203 $D; rm -rf {I}; sync; ls -ln $D; slotctl status; grep " /store " /proc/mounts')
    finally: e.cerrar()
