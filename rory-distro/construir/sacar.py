"""sacar.py GRUPO CACHE DESTINO: extrae los paquetes de un grupo, sin ejecutar ninguno de sus guiones."""
import json, sys, tarfile
from pathlib import Path
grupo, cache, dst = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
for f in sorted(json.loads((cache.parent / 'fuentes.json').read_text()), key=lambda f: f['archivo']):
    if grupo in f['grupos']:
        with tarfile.open(cache / f['archivo'], 'r:gz', ignore_zeros=True) as t:
            for m in t:
                if not m.name.startswith('.') and not m.name.endswith('.py'): t.extract(m, dst, filter='tar')
