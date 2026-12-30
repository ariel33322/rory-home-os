#!/usr/bin/env python3
"""Descargas de Rory Home OS. No instala nada en el sistema: todo queda en construir/cache.

  descargar.py fijar    resuelve versiones, comprueba firmas y apunta SHA-256 en fuentes.json
  descargar.py sumar    apunta solo los paquetes de Alpine que falten; lo ya fijado no cambia de versión
  descargar.py          exige exactamente lo apuntado en fuentes.json

Confianza: Alpine -> índice firmado por una clave de claves/ -> suma del paquete en el índice -> suma de sus archivos.
Emulador -> firma del empaquetador con el llavero de Arch que ya trae este sistema. wpa_supplicant -> SHA-512 de la receta de Alpine.
"""
import base64, hashlib, io, json, re, subprocess, sys, tarfile, tempfile, urllib.request, zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CACHE, FIJO = AQUI / 'cache', AQUI / 'fuentes.json'
ALPINE = 'https://dl-cdn.alpinelinux.org/alpine/{}/{}/'
# grupo -> (arquitectura, paquetes). Las dependencias por biblioteca se añaden solas.
GRUPOS = {
    'imagen': ('armv7', ['musl', 'busybox', 'e2fsprogs', 'iptables', 'iptables-legacy', 'tzdata', 'libogg', 'libvorbis', 'libflac', 'mpg123-libs', 'ca-certificates-bundle', 'dbus', 'bluez', 'bluez-btmgmt', 'bluez-alsa']),   # audio Spotify y Bluetooth A2DP
    'compilar': ('armv7', ['musl', 'musl-dev', 'linux-headers', 'gcc', 'libgcc', 'libgcc-static', 'freetype-dev', 'freetype-static', 'libpng-static', 'zlib-static', 'bzip2-static', 'libnl3-dev', 'libnl3-static', 'libogg', 'libogg-dev', 'libvorbis', 'libvorbis-dev', 'libflac', 'flac-dev', 'mpg123-libs', 'mpg123-dev', 'dbus-libs', 'dbus-dev']),
    'emulador': ('armv7', ['busybox-static', 'hostapd', 'iw', 'iptables-legacy', 'musl', 'libgcc']),
    'nucleo32': ('armv7', ['linux-lts'], 'v3.22'),   # conserva el cortafuegos clásico de 32 bits que usa el 4.9 del Echo
    'nucleo64': ('aarch64', ['linux-lts']),           # núcleo de 64 bits con programas de 32, como en el Echo
}
SIN_DEPENDENCIAS = {'compilar'}
IGNORA = {'linux-lts': {'initramfs-generator', 'linux-firmware-any'}}
ARCH = ['qemu-system-aarch64', 'qemu-common', 'qemu-hw-display-virtio-gpu', 'qemu-hw-display-virtio-gpu-pci', 'capstone', 'libslirp', 'libxdp', 'ndctl', 'vde2', 'rdma-core', 'dtc']
WPA = 'https://w1.fi/releases/wpa_supplicant-2.11.tar.gz'
APORTS = 'https://gitlab.alpinelinux.org/alpine/aports/-/raw/3.24-stable/main/wpa_supplicant/'


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'curl/8'}), timeout=300) as r: return r.read()


def trozos(data):
    out = []
    while data:
        d = zlib.decompressobj(31); d.decompress(data); n = len(data) - len(d.unused_data); out.append(data[:n]); data = d.unused_data
    return out


def firma_alpine(data):
    """Comprueba la firma de un índice o paquete con las claves guardadas en claves/ y devuelve el nombre de la clave."""
    seg = trozos(data); nombre = tarfile.open(fileobj=io.BytesIO(zlib.decompress(seg[0], 31) + b'\0' * 1024)).next()
    t = tarfile.open(fileobj=io.BytesIO(zlib.decompress(seg[0], 31) + b'\0' * 1024)); m = t.next(); firma = t.extractfile(m).read()
    tipo, clave = re.fullmatch(r'\.SIGN\.(RSA|RSA256)\.([\w.@-]+\.rsa\.pub)', m.name).groups(); k = AQUI / 'claves' / clave
    if not k.is_file(): sys.exit(f'Firmado con una clave que no tenemos: {clave}')
    firmado = seg[1] if len(seg) == 3 else data[len(seg[0]):]
    with tempfile.NamedTemporaryFile() as f:
        f.write(firma); f.flush()
        r = subprocess.run(['openssl', 'dgst', '-sha256' if tipo == 'RSA256' else '-sha1', '-verify', k, '-signature', f.name], input=firmado, capture_output=True)
    if r.returncode: sys.exit(f'Firma incorrecta ({clave})')
    return clave


def indice(arq, rama):
    idx, da = {}, {}
    for repo in ('main', 'community'):
        data = get(f'{ALPINE.format(rama, repo)}{arq}/APKINDEX.tar.gz'); clave = firma_alpine(data); print(f'índice {rama} {repo} {arq}: firma correcta de {clave}')
        for b in tarfile.open(fileobj=io.BytesIO(data), mode='r:gz').extractfile('APKINDEX').read().decode().split('\n\n'):
            f = dict(l.split(':', 1) for l in b.splitlines() if ':' in l)
            if 'P' not in f or f['P'] in idx: continue
            f['_repo'] = repo; idx[f['P']] = f; da.setdefault(f['P'], f['P'])
            for p in f.get('p', '').split(): da.setdefault(p.split('=')[0], f['P'])
    return idx, da


def comprueba_apk(data, f, arq):
    seg = trozos(data); assert len(seg) == 3, 'estructura'
    firma_alpine(data)
    assert hashlib.new({'Q1': 'sha1', 'Q2': 'sha256'}[f['C'][:2]], seg[1]).digest() == base64.b64decode(f['C'][2:]), 'control'
    info = tarfile.open(fileobj=io.BytesIO(seg[1])).extractfile('.PKGINFO').read().decode()
    assert re.search(r'^datahash = (\w+)$', info, re.M)[1] == hashlib.sha256(seg[2]).hexdigest(), 'archivos'
    return re.search(r'^license = (.*)$', info, re.M)[1]


def resuelve(idx, da, quiero, deps):
    sale, cola = {}, list(quiero)
    while cola:
        n = cola.pop()
        if n in sale: continue
        sale[n] = idx[n]
        if deps:
            for d in idx[n].get('D', '').split():
                d = re.split('[<>=~]', d)[0]
                if d.startswith('!') or d in IGNORA.get(n, ()) or d == '/bin/sh': continue
                cola.append(da[d])
    return sale


def fijar():
    CACHE.mkdir(exist_ok=True); fijo, ind = [], {}
    grupos = {g: (*v, 'v3.24')[:3] if len(v) == 2 else v for g, v in GRUPOS.items()}
    for arq, rama in sorted({(a, r) for a, _, r in grupos.values()}): ind[arq, rama] = indice(arq, rama)

    def baja(u, arch_, comprueba, **mas):
        p = CACHE / arch_; data = p.read_bytes() if p.exists() else get(u); extra = comprueba(data) or {}; p.write_bytes(data)
        return dict(archivo=arch_, url=u, sha256=hashlib.sha256(data).hexdigest(), **mas, **extra)
    tareas = []
    with ThreadPoolExecutor(6) as ex:
        visto = {}
        for g, (arq, quiero, rama) in grupos.items():
            for n, f in resuelve(*ind[arq, rama], quiero, g not in SIN_DEPENDENCIAS).items():
                visto.setdefault((arq, rama, n), [f, []])[1].append(g)
        for (arq, rama, n), (f, gs) in sorted(visto.items()):
            a = f"{n}-{f['V']}.apk"
            tareas.append(ex.submit(baja, f'{ALPINE.format(rama, f["_repo"])}{arq}/{a}', f'{arq}-{a}', lambda d, f=f, arq=arq: dict(licencia=comprueba_apk(d, f, arq)), nombre=n, version=f['V'], arquitectura=arq, rama=rama, grupos=gs, comprobacion='firma de Alpine'))
        fijo = [t.result() for t in tareas]
    fijo += arch(baja) + wpa(baja)
    FIJO.write_text(json.dumps(fijo, indent=1, ensure_ascii=False) + '\n'); print(len(fijo), 'archivos fijados,', sum((CACHE / f['archivo']).stat().st_size for f in fijo) // 10**6, 'MB')


def sumar():
    fijo = json.loads(FIJO.read_text()); tengo = {(f.get('arquitectura'), f.get('rama'), f['nombre']): f for f in fijo}; ind = {}; nuevos = []
    for g, v in GRUPOS.items():
        arq, quiero, rama = (*v, 'v3.24')[:3]
        if all((arq, rama, n) in tengo and g in tengo[arq, rama, n]['grupos'] for n in quiero): continue
        if (arq, rama) not in ind: ind[arq, rama] = indice(arq, rama)
        for n, f in resuelve(*ind[arq, rama], quiero, g not in SIN_DEPENDENCIAS).items():
            t = tengo.get((arq, rama, n))
            if t:
                if g not in t['grupos']: t['grupos'].append(g)
                continue
            a = f"{n}-{f['V']}.apk"; u = f'{ALPINE.format(rama, f["_repo"])}{arq}/{a}'; data = get(u); lic = comprueba_apk(data, f, arq); (CACHE / f'{arq}-{a}').write_bytes(data)
            t = dict(archivo=f'{arq}-{a}', url=u, sha256=hashlib.sha256(data).hexdigest(), nombre=n, version=f['V'], arquitectura=arq, rama=rama, grupos=[g], comprobacion='firma de Alpine', licencia=lic); tengo[arq, rama, n] = t; nuevos.append(t); print('nuevo:', a)
    FIJO.write_text(json.dumps(fijo + nuevos, indent=1, ensure_ascii=False) + '\n')


def arch(baja):
    K = Path('/usr/share/pacman/keyrings'); revocadas = (K / 'archlinux-revoked').read_text().split(); fijo = []
    txt = re.sub(rb'-----[^\n]*-----|^=.*$|^\w+: .*$', b'', (K / 'archlinux.gpg').read_bytes(), flags=re.M) if (K / 'archlinux.gpg').read_bytes()[:5] == b'-----' else None
    llavero = tempfile.NamedTemporaryFile(); llavero.write(base64.b64decode(txt) if txt else (K / 'archlinux.gpg').read_bytes()); llavero.flush()
    nombres = {}
    for repo in ('extra', 'core'):
        base = f'https://geo.mirror.pkgbuild.com/{repo}/os/x86_64/'
        with tarfile.open(fileobj=io.BytesIO(get(base + repo + '.db')), mode='r:*') as t:
            for m in t:
                if m.name.endswith('/desc') and (d := dict(x.split('\n', 1) for x in t.extractfile(m).read().decode().split('\n\n') if '\n' in x))['%NAME%'] in ARCH: nombres[d['%NAME%']] = (base, d['%FILENAME%'])
    for q in ARCH:
        base, n = nombres[q]; sig = get(base + n + '.sig')

        def firma(data):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / 's').write_bytes(sig); (Path(d) / 'f').write_bytes(data)
                r = subprocess.run(['gpgv', '--status-fd', '1', '--keyring', llavero.name, f'{d}/s', f'{d}/f'], capture_output=True, text=True)
            m = re.search(r'VALIDSIG (\w+).* (\w+)$', r.stdout, re.M)
            if r.returncode or not m or {m[1], m[2]} & set(revocadas) or 'REVKEYSIG' in r.stdout: sys.exit(f'{n}: firma no válida')
            return dict(firmante=m[2])
        fijo.append(baja(base + n, n, firma, nombre=re.sub(r'-[^-]+-[^-]+-[^-]+$', '', n), grupos=['qemu'], comprobacion='firma de Arch Linux')); print('firma correcta:', n)
    return fijo


def wpa(baja):
    receta = get(APORTS + 'APKBUILD').decode(); sumas = dict(reversed(l.split()) for l in re.search(r'sha512sums="(.*?)"', receta, re.S)[1].strip().splitlines())

    def suma(n):
        def f(data): assert hashlib.sha512(data).hexdigest() == sumas[n], n
        return f
    fijo = [baja(WPA, WPA.rsplit('/', 1)[1], suma('wpa_supplicant-2.11.tar.gz'), nombre='wpa_supplicant', version='2.11', licencia='BSD-3-Clause', grupos=['wpa'], comprobacion='SHA-512 de Alpine')]
    for n in sorted(sumas):
        if n.endswith('.patch'): fijo.append(baja(APORTS + n, 'wpa-' + n, suma(n), nombre=n, grupos=['wpa'], comprobacion='SHA-512 de Alpine'))
    return fijo


def exigir():
    CACHE.mkdir(exist_ok=True); fijo = json.loads(FIJO.read_text())

    def uno(f):
        p = CACHE / f['archivo']; data = p.read_bytes() if p.exists() else get(f['url'])
        if hashlib.sha256(data).hexdigest() != f['sha256']: sys.exit(f"{f['archivo']}: la suma no coincide")
        if not p.exists(): p.write_bytes(data)
    with ThreadPoolExecutor(6) as ex: list(ex.map(uno, fijo))
    print(len(fijo), 'archivos con la suma fijada')


if __name__ == '__main__': fijar() if sys.argv[1:] == ['fijar'] else sumar() if sys.argv[1:] == ['sumar'] else exigir()
