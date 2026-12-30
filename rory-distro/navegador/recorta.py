#!/usr/bin/env python3
"""recorta.py RAIZ DESTINO CARPETA_BIN: de los paquetes de Alpine se queda con lo que rory-nav usa de verdad: sus programas, las bibliotecas
que piden (siguiendo NEEDED), los complementos de GStreamer de la lista y pocos datos. Falla si falta algo."""
import re, shutil, subprocess, sys
from pathlib import Path
R, D, B = map(lambda x: Path(x).resolve(), sys.argv[1:4])
GST = 'coreelements app playback typefindfunctions videoconvertscale videorate audioconvert audioresample audiorate volume isomp4 libav audioparsers videoparsersbad autodetect'.split()
raices = ['usr/bin/Xvfb', 'usr/bin/xkbcomp', 'usr/libexec/webkit2gtk-4.1/WebKitNetworkProcess', 'usr/libexec/webkit2gtk-4.1/WebKitWebProcess'] + [f'usr/lib/gstreamer-1.0/libgst{x}.so' for x in GST]
raices += [str(p.relative_to(R)) for p in (R / 'usr/lib/webkit2gtk-4.1/injected-bundle').glob('*.so')] + [str(p.relative_to(R)) for p in (R / 'usr/lib/gio/modules').glob('libgio*.so')]
APARTE = 'usr/lib/nav64'
DIRS = ['usr/lib', 'lib', 'usr/lib/webkit2gtk-4.1', 'usr/lib/libproxy', 'usr/lib/pulseaudio', 'usr/lib/samba']; hecho, vacias = set(), {}


# Bibliotecas que WebKit y FFmpeg exigen al cargar pero aquí no usan (tarjeta gráfica, filtros, codificadores): en su lugar va una hueca con
# los mismos nombres, cuyas funciones contestan 0. Ahorra unos 230 MB.
HUECAS = 'libEGL.so.1 libGL.so.1 libgbm.so.1 libavfilter.so.11 libx265.so.215 libx264.so.164 libaom.so.3'.split() + [f'libflite{x}.so.1' for x in ('', '_usenglish', '_cmulex', '_cmu_us_awb', '_cmu_us_kal', '_cmu_us_kal16', '_cmu_us_rms', '_cmu_us_slt', '_cmu_time_awb')]
# WebKit se niega a abrir páginas si no hay ninguna pantalla EGL, aunque no la use: esta existe, pero no ofrece nada
EGL = {'eglGetDisplay': 'void *eglGetDisplay(void *d) { return (void *)1; }', 'eglGetPlatformDisplay': 'void *eglGetPlatformDisplay(unsigned p, void *d, const void *a) { return (void *)1; }', 'eglInitialize': 'unsigned eglInitialize(void *d, int *a, int *b) { if (a) *a = 1; if (b) *b = 5; return 1; }',
       'eglTerminate': 'unsigned eglTerminate(void *d) { return 1; }', 'eglBindAPI': 'unsigned eglBindAPI(unsigned a) { return 1; }', 'eglGetError': 'int eglGetError(void) { return 0x3000; }', 'eglQueryString': 'const char *eglQueryString(void *d, int n) { return n == 0x3054 ? "1.5 hueca" : ""; }',
       'eglMakeCurrent': 'unsigned eglMakeCurrent(void *d, void *a, void *b, void *c) { return 0; }'}
TRIPLE = {'EM_ARM': ['--target=armv7-alpine-linux-musleabihf', '-march=armv7-a', '-mfpu=neon', '-mfloat-abi=hard'], 'EM_X86_64': ['--target=x86_64-alpine-linux-musl'], 'EM_AARCH64': ['--target=aarch64-alpine-linux-musl', '-march=armv8-a']}


def hueca(n, p, d):
    o = subprocess.run(['llvm-readelf', '-hW', '--dyn-syms', p], capture_output=True, text=True, check=True).stdout; c = []
    for l in o.splitlines():
        q = l.split()
        if len(q) == 8 and q[4] in ('GLOBAL', 'WEAK') and q[6] not in ('UND', 'ABS') and q[7].split('@')[0].isidentifier() and q[7].split('@')[0] not in ('_init', '_fini'):
            y = q[7].split('@')[0]; c.append(EGL[y] if y in EGL else f'char {y}[{max(1, int(q[2], 0))}] __attribute__((aligned(16)));' if q[3] == 'OBJECT' else f'long {y}(void) {{ return 0; }}')
    t = TRIPLE['EM_AARCH64' if re.search(r'Machine:\s+AArch64', o) else 'EM_ARM' if re.search(r'Machine:\s+ARM', o) else 'EM_X86_64']
    subprocess.run(['clang', *t, '-fuse-ld=lld', '-shared', '-nostdlib', '-fPIC', '-O1', '-w', '-ffreestanding', '-fno-builtin', '-Wl,-s', '-Wl,--build-id=none', f'-Wl,-soname,{n}', '-x', 'c', '-', '-o', d], input='\n'.join(sorted(set(c))), text=True, check=True)


def pide(p):
    o = subprocess.run(['llvm-readelf', '-d', p], capture_output=True, text=True, check=True).stdout; return re.findall(r'NEEDED.*\[(.*?)\]', o)


def mete(rel, quien='lista'):
    if rel in hecho: return
    p = R / rel
    if not p.exists() and not p.is_symlink(): sys.exit(f'falta {rel}, que pide {quien}')
    hecho.add(rel); real = p.resolve()
    if p.is_symlink(): mete(str(real.relative_to(R)), rel); return
    for n in pide(p): biblioteca(n, rel)


def biblioteca(n, quien):
    for d in DIRS:
        if n in HUECAS and (R / d / n).exists(): vacias[f'{d}/{n}'] = (n, (R / d / n).resolve()); return
        if (R / d / n).exists(): return mete(f'{d}/{n}', quien)
    sys.exit(f'falta {n}, que pide {quien}')


for r in raices: mete(r)
for b in ('rory-nav', 'libgstrory.so'):
    for n in pide(B / b): biblioteca(n, b)
DATOS = ['usr/share/X11/xkb', 'usr/share/icu', 'usr/share/mime/mime.cache', 'usr/share/glib-2.0/schemas/gschemas.compiled', 'usr/share/fonts/dejavu/DejaVuSans.ttf', 'usr/share/fonts/dejavu/DejaVuSans-Bold.ttf', 'usr/share/fonts/noto/NotoColorEmoji.ttf', 'etc/fonts', 'usr/share/fontconfig', 'usr/share/X11/locale/C', 'usr/share/X11/locale/en_US.UTF-8', 'usr/share/X11/locale/locale.alias', 'usr/share/X11/locale/locale.dir', 'usr/share/X11/locale/compose.dir']
for d in DATOS:
    p = R / d
    if not p.exists(): sys.exit(f'falta {d}')
    for f in ([p] if p.is_file() else sorted(p.rglob('*'))):
        if f.is_file() or f.is_symlink(): hecho.add(str(f.relative_to(R)))
shutil.rmtree(D, ignore_errors=True)
for r in sorted(hecho):
    s, d = R / r, D / r; d.parent.mkdir(parents=True, exist_ok=True)
    if s.is_symlink():
        t = s.readlink(); d.symlink_to(t)
    else: shutil.copyfile(s, d); d.chmod(0o755 if s.stat().st_mode & 0o100 else 0o644)
for r, (n, p) in vacias.items(): (D / r).parent.mkdir(parents=True, exist_ok=True); hueca(n, p, D / r); (D / r).chmod(0o755)
for l in [x for x in D.rglob('*') if x.is_symlink()]:   # enlaces de datos (fontconfig) sin destino copiado
    t = str(l.readlink()); q = D / t.lstrip('/') if t.startswith('/') else l.parent / t
    if not q.exists(): l.unlink() if 'fonts' in str(l) else sys.exit(f'enlace roto {l}')
# La versión de 64 bits convive con las bibliotecas de 32 del resto del sistema: las suyas van aparte, y su cargador solo mira ahí
if (D / 'lib/ld-musl-aarch64.so.1').exists():
    a = D / APARTE; a.mkdir(parents=True)
    for c in ('lib', 'usr/lib'):
        for f in sorted((D / c).glob('*.so*')):
            if f.name.startswith(('ld-musl-', 'libc.musl-')): continue
            if (a / f.name).exists() or (a / f.name).is_symlink(): sys.exit(f'{f.name} está dos veces')
            if f.is_symlink(): (a / f.name).symlink_to(Path(f.readlink()).name); f.unlink()
            else: f.rename(a / f.name)
    for l in a.iterdir():
        if l.is_symlink() and not l.exists(): sys.exit(f'enlace roto {l}')
    (D / 'etc').mkdir(exist_ok=True); (D / 'etc/ld-musl-aarch64.path').write_text(f'/{APARTE}\n')
print(f'{len(hecho)} archivos, {sum(f.stat().st_size for f in D.rglob("*") if f.is_file() and not f.is_symlink()) / 1e6:.0f} MB')
