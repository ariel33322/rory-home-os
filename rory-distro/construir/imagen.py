#!/usr/bin/env python3
"""imagen.py CARPETA: reúne lo compilado en CARPETA y los paquetes de Alpine en rory-os-VERSION.tar.gz.

No ejecuta nada de los paquetes y no necesita privilegios. Mismo contenido, misma suma: orden fijo, fecha de construir/FECHA,
todo de root. Al final se niega a terminar si encuentra algo que parezca una clave o un archivo que no debería estar."""
import gzip, hashlib, io, json, re, sys, tarfile
from pathlib import Path
P = Path(__file__).resolve().parents[1]; O = Path(sys.argv[1]).resolve(); V = (P / 'VERSION').read_text().strip(); FECHA = int((P / 'construir/FECHA').read_text())
QUITA = re.compile(r'(usr/sbin/(xtables-nft-multi|iptables-nft|ip6tables-nft|arptables|ebtables|xtables-monitor|nfbpf|iptables-apply|ip6tables-apply|iptables-translate|ip6tables-translate|iptables-restore-translate|ip6tables-restore-translate|iptables$|ip6tables$|iptables-save$|iptables-restore$|ip6tables-save$|ip6tables-restore$)|usr/lib/xtables/lib(ebt|arpt)_|usr/share/(man|doc|licenses|udhcpc)|usr/share/zoneinfo/(right|posix)|lib/apk|var/|etc/(network|udhcpd|securetty|logrotate|acpi|init\.d|conf\.d|busybox-paths)|usr/lib/pkgconfig|usr/include)')
SIN_APPLET = {'su', 'login', 'passwd', 'adduser', 'addgroup', 'deluser', 'delgroup', 'chpasswd', 'cryptpw', 'mkpasswd', 'sendmail', 'crond', 'crontab', 'nc', 'acpid', 'beep', 'ether-wake', 'rdate', 'nbd-client'}
NAV = set()  # lo que solo trae el navegador
T = {}  # ruta -> (tipo, modo, contenido o destino)


def pon(n, tipo, modo, dato=b''):
    n = n.strip('/'); partes = n.split('/')
    for i in range(1, len(partes)): T.setdefault('/'.join(partes[:i]), ('d', 0o755, b''))
    T[n] = (tipo, modo, dato)


def main():
    piezas = []
    for f in json.loads((P / 'construir/fuentes.json').read_text()):
        if 'imagen' not in f['grupos']: continue
        data = (P / 'construir/cache' / f['archivo']).read_bytes(); assert hashlib.sha256(data).hexdigest() == f['sha256'], f['archivo']
        piezas.append({k: f[k] for k in ('nombre', 'version', 'licencia', 'sha256')})
        with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz', ignore_zeros=True) as t:
            for m in t:
                if m.name == 'etc/busybox-paths.d/busybox':
                    for r in t.extractfile(m).read().decode().split():
                        if r.rsplit('/', 1)[1] not in SIN_APPLET: pon(r, 'l', 0o777, '/bin/busybox')
                if m.name.startswith('.') or QUITA.match(m.name) or m.isdir(): continue
                if m.issym(): pon(m.name, 'l', 0o777, m.linkname)
                elif m.islnk(): pon(m.name, *T[m.linkname])
                elif m.isreg(): pon(m.name, 'f', 0o755 if m.mode & 0o100 else 0o644, t.extractfile(m).read())
                else: sys.exit(f'{f["archivo"]}: {m.name}: tipo no previsto')
    for d, modo in dict(store=0o755, data=0o755, run=0o755, dev=0o755, proc=0o555, sys=0o555, tmp=0o1777, vendor=0o755, newroot=0o755, root=0o700, mnt=0o755).items(): T[d] = ('d', modo, b'')
    for d, modo in (('var/lib/bluetooth', 0o700), ('var/lib/bluealsa', 0o755), ('usr/var/lib/bluealsa', 0o755), ('var/lib/dbus', 0o755)): pon(d, 'd', modo)
    for f in sorted((P / 'sistema/raiz').rglob('*')):
        if f.is_file(): pon(str(f.relative_to(P / 'sistema/raiz')), 'f', 0o755 if f.stat().st_mode & 0o100 else 0o644, f.read_bytes())
    for b, r in {'rory-web': 'usr/sbin', 'rory-actualiza': 'usr/sbin', 'rory-wifi': 'usr/sbin', 'rory-hw': 'usr/sbin', 'rory-btbridge': 'usr/sbin', 'wpa_supplicant': 'usr/sbin', 'wpa_cli': 'usr/sbin', 'rory-shell': 'usr/bin', 'rory-rescate': 'usr/bin', 'rory-reloj': 'usr/bin', 'rory-clima': 'usr/bin', 'rory-voz': 'usr/bin', 'rory-tuya': 'usr/bin', 'rory-panel': 'usr/bin', 'rory-musica': 'usr/bin', 'rory-bt': 'usr/bin'}.items(): pon(f'{r}/{b}', 'f', 0o755, (O / 'bin' / b).read_bytes())
    gl = (P / 'musica/bin/go-librespot').read_bytes(); assert hashlib.sha256(gl).hexdigest() == (P / 'musica/bin/SHA256SUMS').read_text().split()[0], 'go-librespot no coincide con su suma'; pon('usr/bin/go-librespot', 'f', 0o755, gl)
    # YouTube (navegador/compilar.sh): lo que ya esté en la imagen debe ser idéntico; musl puede ser otra revisión y se queda la de la imagen
    for l in (P / 'navegador/bin/SHA256SUMS').read_text().splitlines(): q, n = l.split(); assert hashlib.sha256((P / 'navegador/bin' / n).read_bytes()).hexdigest() == q, f'navegador/bin/{n} no coincide con su suma'
    with tarfile.open(P / 'navegador/bin/raiz.tar.gz') as t:
        for m in t:
            n = m.name.removeprefix('./')
            if m.isdir() or n == '.': continue
            d = t.extractfile(m).read() if m.isreg() else m.linkname; nuevo = ('f', 0o755 if m.mode & 0o100 else 0o644, d) if m.isreg() else ('l', 0o777, d)
            if n in T and T[n][2] != d and n != 'lib/ld-musl-armhf.so.1': sys.exit(f'{n}: el del navegador es distinto del de la imagen (¿otra versión de Alpine?)')
            if n not in T: pon(n, *nuevo); NAV.add(n)
    pon('usr/share/rory/nav/pagina.js', 'f', 0o644, (P / 'navegador/pagina.js').read_bytes())
    for f in sorted((P / 'origen/assets/fonts').iterdir()): pon(f'usr/share/rory/fonts/{f.name}', 'f', 0o644, f.read_bytes())
    pon('usr/share/rory/autoridades.crt', 'f', 0o644, (P / 'servicios/datos/autoridades.crt').read_bytes())
    for n, f in (('autoridades-google.crt', 'voz/echo/autoridades-google.crt'), ('personalidad.txt', 'voz/personalidad-rory-armidel.txt'), ('armidel.tflite', 'voz/echo/armidel.tflite')):
        if (P / f).exists(): pon(f'usr/share/rory/voz/{n}', 'f', 0o644, (P / f).read_bytes())
    if (P / 'voz/echo/frases').is_dir():
        for f in sorted((P / 'voz/echo/frases').glob('*.pcm')): pon(f'usr/share/rory/voz/frases/{f.name}', 'f', 0o644, f.read_bytes())
    for f in sorted((P / 'voz/local').glob('*.bin')): pon(f'usr/share/rory/voz/local/{f.name}', 'f', 0o644, f.read_bytes())
    for f in sorted((P / 'panel/echo').rglob('*')):
        if f.is_file(): pon(f'usr/share/rory/panel/{f.name}', 'f', 0o644, f.read_bytes())
    for base in (P / 'origen/assets/licenses', P / 'licencias'):
        for f in sorted(base.rglob('*')):
            if f.is_file(): pon(f'usr/share/licenses/rory/{f.relative_to(base)}', 'f', 0o644, f.read_bytes())
    for a, b in {'etc/resolv.conf': '/run/rory/resolv.conf', 'etc/hosts': '/run/rory/hosts', 'etc/localtime': '/run/rory/localtime', 'sbin/init': '/bin/busybox', 'var/lib/dbus/machine-id': '/run/dbus/machine-id'}.items(): pon(a, 'l', 0o777, b)
    pon('etc/rory-release', 'f', 0o644, f'{V}\n'.encode()); pon('etc/techo5-release', 'f', 0o644, f'Rory Home OS {V}\n'.encode())  # el initramfs y slotctl leen este nombre
    propias = [dict(nombre='go-librespot', version='0.10.8', licencia='GPL-3.0'), dict(nombre='mbedTLS', version='4.1.2', licencia='Apache-2.0 OR GPL-2.0-or-later'), dict(nombre='wpa_supplicant', version='2.11 + 4 parches', licencia='BSD-3-Clause'), dict(nombre='SVOX Pico (voz local en español)', version='1.0+git20130326', licencia='Apache-2.0'), dict(nombre='FreeType, libpng, zlib, bzip2, libnl', version='ver fuentes.json', licencia='FTL; libpng; Zlib; bzip2; LGPL-2.1')]
    pon('usr/share/rory/componentes.json', 'f', 0o644, json.dumps(dict(rory=V, alpine=sorted(piezas, key=lambda x: x['nombre']), navegador=json.loads((P / 'navegador/bin/componentes.json').read_text()), dentro=propias), indent=1, ensure_ascii=False).encode())
    revisa()
    crudo = io.BytesIO()
    with tarfile.open(fileobj=crudo, mode='w', format=tarfile.USTAR_FORMAT) as t:
        for n in ['.'] + sorted(T):
            tipo, modo, dato = T.get(n, ('d', 0o755, b'')); i = tarfile.TarInfo('./' if n == '.' else './' + n); i.mode, i.mtime, i.uid, i.gid, i.uname, i.gname = modo, FECHA, 0, 0, 'root', 'root'
            i.type = {'d': tarfile.DIRTYPE, 'l': tarfile.SYMTYPE, 'f': tarfile.REGTYPE}[tipo]
            if tipo == 'l': i.linkname = dato
            elif tipo == 'f': i.size = len(dato)
            t.addfile(i, io.BytesIO(dato) if tipo == 'f' else None)
    sal = O / f'rory-os-{V}.tar.gz'
    with open(sal, 'wb') as f, gzip.GzipFile(filename='', mode='wb', compresslevel=9, fileobj=f, mtime=FECHA) as z: z.write(crudo.getvalue())
    suma = hashlib.sha256(sal.read_bytes()).hexdigest(); (O / 'SHA256SUMS').write_text(f'{suma}  {sal.name}\n')
    (O / 'contenido.txt').write_text(''.join(f'{t} {m:o} {hashlib.sha256(d).hexdigest()[:16] if t == "f" else d if t == "l" else ""} {len(d) if t == "f" else 0} {n}\n' for n, (t, m, d) in sorted(T.items())))
    print(f'{sal.name}: {sal.stat().st_size / 1e6:.1f} MB comprimida, {sum(len(d) for t, _, d in T.values() if t == "f") / 1e6:.1f} MB desplegada, {len(T)} entradas\n{suma}')


def revisa():
    for n, (t, m, d) in T.items():
        if t == 'l':
            dest = d if d.startswith('/') else '/'.join(n.split('/')[:-1]) + '/' + d
            import posixpath
            r = posixpath.normpath(dest).lstrip('/')
            if not r.startswith('run/') and r not in T: sys.exit(f'enlace roto: {n} -> {d}')
        if t != 'f': continue
        if m & 0o6002: sys.exit(f'permisos peligrosos: {n}')
        if re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY|^\s*psk=|authorized_keys|ssh-(rsa|ed25519) AAAA', d, re.M) and n not in ('usr/sbin/wpa_supplicant',) and not n.startswith('usr/lib/libgio-2.0.so') and not (n in NAV and ('.so' in n or n == 'usr/share/mime/mime.cache')): sys.exit(f'parece contener una clave: {n}')
        if re.search(r'(^|/)(clave|aparatos\.json|laptops\.json|wifi\.conf|id_\w+|.*\.(pem|key))$', n): sys.exit(f'no debe ir en la imagen: {n}')
        if str(Path.home()).encode() in d: sys.exit(f'contiene una ruta de la laptop: {n}')


main()
