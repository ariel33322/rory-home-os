"""Copia los recuerdos activos de Rory Assistant al formato local de rory-voz, sin modificar el original (solo lectura).
Deja fuera lo que no cabe (más de 240 caracteres) o parece un dato sensible. uso: exportar_recuerdos.py SALIDA.json"""
import json, os, re, sqlite3, sys
db = sqlite3.connect(f"file:{os.path.expanduser('~/.local/share/rory-assistant/rory.db')}?mode=ro", uri=True)
SENSIBLE = re.compile(r'contraseñ|password|clave|token|tarjeta|cuenta bancaria|\b\d{12,19}\b|cvv|nip\b', re.I)
sal, fuera = [], dict(largo=0, sensible=0)
for c, k, t, pin in db.execute("SELECT content, kind, created, pinned FROM memories WHERE enabled=1 ORDER BY pinned, created"):
    c = ' '.join(str(c).split())
    if len(c) > 240: fuera['largo'] += 1; continue
    if SENSIBLE.search(c): fuera['sensible'] += 1; continue
    sal.append(dict(t=round(t or 0), k=k, c=c))
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, json.dumps(dict(recuerdos=sal), ensure_ascii=False).encode()); os.close(fd)
print(f'{len(sal)} recuerdos copiados; fuera: {fuera["largo"]} demasiado largos, {fuera["sensible"]} con posibles datos sensibles')
