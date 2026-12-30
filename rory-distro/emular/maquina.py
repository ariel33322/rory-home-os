#!/usr/bin/env python3
"""La máquina emulada: disco con las particiones del Echo, su ramdisk REAL y la imagen de Rory Home OS sin modificar."""
import gzip, io, json, lzma, os, re, shutil, socket, subprocess, sys, tarfile, time
from pathlib import Path
P = Path(__file__).resolve().parents[1]; V = (P / 'VERSION').read_text().strip()
SALIDA = Path(os.environ.get('RORY_SALIDA') or next(iter(sorted(P.glob(f'salida/*a/rory-os-{V}.tar.gz'))), P / 'salida/a/x').parent)  # la compilación que se prueba
TRABAJO = Path(os.environ.get('RORY_EMU', '/tmp/claude-1000/s/622714991967/scratchpad/emu'))
RAMDISK = P.parent / 'respaldos/echo-completo-20261220-112920'
ENV = dict(os.environ, LD_LIBRARY_PATH=f'{P}/emular/qemu/usr/lib', QEMU_MODULE_DIR=f'{P}/emular/qemu/usr/lib/qemu')
MOD = '''crc32c_generic virtio_mmio ext4 virtio_blk virtio_gpu virtio_console virtio_net uinput evdev af_packet rtc-pl031 softdog:soft_margin=31 snd-aloop:pcm_substreams=2 ccm cmac ctr gcm mac80211_hwsim:radios=2
iptable_filter ip6table_filter xt_tcpudp xt_state xt_conntrack xt_owner ipt_REJECT nf_conntrack'''.split()


def ramdisk():
    """El cpio del Echo, sacado de la copia de la partición boot (solo lectura; se queda en la carpeta de trabajo, 0600)."""
    img = next(p for p in RAMDISK.rglob('*p9*') if p.is_file()); d = img.open('rb').read(); assert d[:8] == b'ANDROID!'
    le = lambda o: int.from_bytes(d[o:o + 4], 'little'); k, r, pg = le(8), le(16), le(36); a = pg + (k + pg - 1) // pg * pg
    return lzma.decompress(d[a:a + r])


def cpio_lee(b, nombre):
    i = 0
    while True:
        h = b[i:i + 110]; n, tam = int(h[94:102], 16), int(h[54:62], 16); nom = b[i + 110:i + 110 + n - 1].decode(); j = (i + 110 + n + 3) & ~3
        if nom.lstrip('./') == nombre: return b[j:j + tam]
        if nom == 'TRAILER!!!': raise KeyError(nombre)
        i = (j + tam + 3) & ~3


def cpio(archivos):
    """archivos: {ruta: (modo, bytes)}; cpio newc de root"""
    o, dirs = io.BytesIO(), set()
    def uno(n, modo, d):
        b = n.encode() + b'\0'; o.write(b'070701' + b''.join(b'%08x' % x for x in (0, modo, 0, 0, 1, 0, len(d), 0, 0, 0, 0, len(b), 0)) + b); o.write(b'\0' * (-o.tell() % 4)); o.write(d); o.write(b'\0' * (-o.tell() % 4))
    for n, (m, d) in archivos.items():
        ps = n.split('/')
        for i in range(1, len(ps)):
            q = '/'.join(ps[:i])
            if q not in dirs and q not in ('bin', 'lib', 'usr', 'sbin', 'etc'): uno(q, 0o40755, b'')
            dirs.add(q)
        uno(n, m, d)
    uno('TRAILER!!!', 0, b''); return o.getvalue()


def apk(nombre):
    f = next((P / 'construir/cache').glob(nombre)); return tarfile.open(f, 'r:gz', ignore_zeros=True)


def compila_sim():
    R = SALIDA / 'raiz-dev'; s = P / 'emular/sim/aparato.c'; o = TRABAJO / 'aparato'
    if not o.exists() or o.stat().st_mtime < s.stat().st_mtime:
        subprocess.run(['clang', '--target=armv7-alpine-linux-musleabihf', f'--sysroot={R}', '-march=armv7-a', '-mfpu=neon', '-mfloat-abi=hard', '-O2', '-Wall', '-fuse-ld=lld', '-static', s, '-o', o, '-lm'], check=True)
    return o.read_bytes()


def initrd(nucleo='armv7', equipo=None):
    """Ramdisk real + lo del emulador. La única línea cambiada del init real es la que arranca el aparato simulado."""
    real = ramdisk(); init = cpio_lee(real, 'init').decode(); marca = '\tkill -9 -1 2>/dev/null\n'; assert init.count(marca) == 1
    A = {'init.echo': (0o100755, init.replace(marca, marca + '\t. /sim/arranca.sh\n').encode()), 'init': (0o100755, (P / 'emular/sim/init').read_bytes()), 'sim/arranca.sh': (0o100644, (P / 'emular/sim/arranca.sh').read_bytes()),
         'etc/mdev.conf': (0o100644, b'vda([0-9]+) 0:0 600 =mmcblk0p%1\nvda 0:0 600 =mmcblk0\n(controlC.*|pcmC.*|timer) 0:0 600 =snd/%1\nevent.* 0:0 600 =input/\n.* 0:0 600\n')}
    for n in ('sim.sh', 'casa.sh', 'hostapd.conf'): A['sim/raiz/' + n] = (0o100755, (P / 'emular/sim' / n).read_bytes())
    A['sim/raiz/aparato'] = (0o100755, compila_sim())
    if os.environ.get('RORY_EXTRA'): A['sim/raiz/extra'] = (0o100755, Path(os.environ['RORY_EXTRA']).read_bytes())   # un programa de prueba para ARM
    A['sim/raiz/busybox'] = (0o100755, apk('armv7-busybox-static*').extractfile('bin/busybox.static').read())
    for a in ('musl-1*', 'hostapd*', 'iw-*', 'libnl3-3*', 'libcrypto3*', 'libssl3*', 'libgcc*'):
        with apk('armv7-' + a) as t:
            for m in t:
                if m.name.startswith('.') or m.isdir() or not re.match(r'(usr/)?(s?bin|lib)/', m.name): continue
                if m.issym(): A['sim/raiz/' + m.name] = (0o120777, m.linkname.encode())
                elif m.isreg(): A['sim/raiz/' + m.name] = (0o100755, t.extractfile(m).read())
    eq = (P / 'sistema/raiz/etc/rory/equipo.conf').read_text(); H = '/run/sim/hw'
    cambios = dict(NOMBRE='"Aparato emulado"', LUZ_PANTALLA=H, SILENCIO=f'{H}/silencio', LUZ_AMBIENTE=f'{H}/alsps', SONIDO='/dev/snd/pcmC0D0p', SONIDO_RETENER='/dev/snd/pcmC0D0c', WIFI_MODULO='', HORA='"192.168.77.1"', **(equipo or {}))
    for k, v in cambios.items(): eq = re.sub(rf'^{k}=.*$', f'{k}={v}', eq, flags=re.M) if re.search(rf'^{k}=', eq, re.M) else eq + f'{k}={v}\n'
    A['sim/raiz/hw/equipo.conf'] = (0o100644, eq.encode())
    with apk(f'{nucleo}-linux-lts*') as t:
        nombres = t.getnames(); base = next(n for n in nombres if n.endswith('/modules.dep'))[:-len('modules.dep')]
        dep = {l.split(':')[0]: l.split(':')[1].split() for l in t.extractfile(base + 'modules.dep').read().decode().splitlines()}
        pornom = {Path(k).name.split('.')[0].replace('-', '_'): k for k in dep}; orden, falta = [], []
        def mete(k, op=''):
            if any(x[0] == k for x in orden): return
            for d in reversed(dep[k]): mete(d)
            orden.append((k, op))
        for m in MOD:
            n, _, op = m.partition(':'); k = pornom.get(n.replace('-', '_'))
            if k: mete(k, op)
            else: falta.append(n)
        datos = {m.name: t.extractfile(m).read() for m in t if m.name in {base + k for k, _ in orden} or m.name == 'boot/vmlinuz-lts'}
    for k, _ in orden: A['sim/mod/' + Path(k).name[:-3]] = (0o100644, gzip.decompress(datos[base + k]))
    A['sim/orden'] = (0o100644, ''.join(f'{Path(k).name[:-3]} {op}\n' for k, op in orden).encode())
    b = real + b'\0' * (-len(real) % 512) + cpio(A); TRABAJO.mkdir(parents=True, exist_ok=True); s = TRABAJO / f'initrd-{nucleo}-{abs(hash(str(sorted(cambios.items())))) % 10**8}'
    s.touch(0o600); s.write_bytes(gzip.compress(b, 1)); z = TRABAJO / f'vmlinuz-{nucleo}'; z.write_bytes(datos['boot/vmlinuz-lts'])
    return z, s, falta


def disco(dst, imagen=None, rory='trial 3', techo='good', datos=True, red=True, activo='b', clave='ABCD-EFGH-JKLM-NPQR'):
    """GPT como la del Echo (p8 MISC, p12 almacén, p16 datos). La ranura a es un TECHO5 de mentira; la b, Rory Home OS tal cual."""
    imagen = imagen or SALIDA / f'rory-os-{V}.tar.gz'; w = TRABAJO / f'disco.tmp.{Path(dst).stem}'; shutil.rmtree(w, ignore_errors=True); w.mkdir(parents=True); st, da = w / 'store', w / 'data'
    (st / 'slots/a').mkdir(parents=True); (da / 'misc/techo5').mkdir(parents=True); (da / 'techo5-linux').mkdir()
    (st / '.techo5-store').touch(); (st / 'active').write_text(activo + '\n')
    if techo: (st / 'slots/a.state').write_text(techo + '\n')
    (st / 'slots/b.state').write_text(rory + '\n')
    a = st / 'slots/a'
    for d in 'store data run tmp dev sys proc sbin bin etc'.split(): (a / d).mkdir()
    (a / 'bin/busybox').write_bytes(apk('armv7-busybox-static*').extractfile('bin/busybox.static').read()); (a / 'bin/busybox').chmod(0o755); (a / 'bin/sh').symlink_to('busybox'); (a / 'sbin/init').symlink_to('/bin/busybox')
    (a / 'bin/cat').symlink_to('busybox'); (a / 'etc/techo5-release').write_text('TECHO5 de prueba\n'); (a / 'etc/inittab').write_text('::sysinit:/bin/busybox echo TECHO5-DE-PRUEBA >/dev/console\n::respawn:/bin/busybox sleep 1000\n')
    if datos:
        (da / 'misc/techo5/timezone').write_text('America/Argentina/Buenos_Aires\n')
        e = da / 'techo5-addons/rory-home/state'; e.mkdir(parents=True); (e / 'clave').write_text(clave)
    if red: (da / 'techo5-linux/wpa_supplicant.conf').write_text('ctrl_interface=/run/wpa_supplicant\nupdate_config=1\n\nnetwork={\n\tssid="CasaDePrueba"\n\tpsk="clave-de-prueba"\n\tkey_mgmt=WPA-PSK\n}\n')
    part = [(i, 1) for i in range(1, 17)]; part = [(i, {12: 1024, 16: 256}.get(i, 1)) for i, _ in part]; total = sum(m for _, m in part) + 3
    guion = 'label: gpt\n' + ''.join(f'size={m}MiB, type=linux\n' for _, m in part); dst = Path(dst); dst.unlink(missing_ok=True); dst.touch(0o600); os.truncate(dst, total << 20)
    subprocess.run(['sfdisk', '-q', dst], input=guion, text=True, check=True, stdout=subprocess.DEVNULL); ini = 1; off = {}
    for i, m in part: off[i] = ini; ini += m
    g = f'''set -e; mkdir -p {st}/slots/b; tar -xzpf {imagen} -C {st}/slots/b; chown -R 0:0 {w}; chmod 755 {st} {da}
mke2fs -q -F -t ext4 -d {st} {w}/p12 1024M; mke2fs -q -F -t ext4 -d {da} {w}/p16 256M'''
    subprocess.run(['fakeroot', 'sh', '-c', g], check=True)
    for i in (12, 16): subprocess.run(['dd', f'if={w}/p{i}', f'of={dst}', 'bs=1M', f'seek={off[i]}', 'conv=notrunc,sparse', 'status=none'], check=True)
    subprocess.run(['chmod', '-R', 'u+rwX', w]); shutil.rmtree(w); return dst


class Maquina:
    def __init__(self, nombre, disco, nucleo='armv7', equipo=None, puerto=0, ram=1024, cpus=4, web=None):
        self.d = TRABAJO / nombre; self.d.mkdir(parents=True, exist_ok=True); self.disco = disco; self.nucleo = nucleo; self.k, self.i, self.falta = initrd(nucleo, equipo); self.puerto = puerto; self.web = web; self.ram, self.cpus = ram, cpus; self.p = self.c = None; self.n = int(time.time()) % 10**6 * 100

    def enciende(self, extra=()):
        for f in ('qmp', 'canal'): (self.d / f).unlink(missing_ok=True)
        red = f'user,id=n,restrict=on' + (f',hostfwd=tcp:127.0.0.1:{self.puerto}-10.0.2.15:32650' if self.puerto else '') + (f',hostfwd=tcp:127.0.0.1:{self.web[0]}-10.0.2.15:8080,hostfwd=tcp:127.0.0.1:{self.web[1]}-10.0.2.15:8443' if self.web else '')
        (self.d / 'internet').exists() or (self.d / 'internet').write_text('corte'); red += f',guestfwd=tcp:10.0.2.100:443-cmd:{sys.executable} {P}/emular/internet.py {self.d}/internet'
        for k in (1, 2):   # dos aparatos de la casa que simula la prueba (grupo «propios»)
            (self.d / f'tuya{k}').exists() or (self.d / f'tuya{k}').write_text('corte'); red += f',guestfwd=tcp:10.0.2.{100 + k}:6668-cmd:{sys.executable} {P}/emular/internet.py {self.d}/tuya{k}'
        cpu = 'cortex-a53' if self.nucleo == 'aarch64' else 'cortex-a15'
        o = [f'{P}/emular/qemu/usr/bin/qemu-system-aarch64', '-M', 'virt,gic-version=2' + ('' if self.nucleo == 'aarch64' else ',highmem=off'), '-cpu', cpu, '-smp', str(self.cpus), '-m', str(self.ram), '-L', f'{P}/emular/qemu/usr/share/qemu', '-accel', 'tcg,thread=multi',
             '-kernel', self.k, '-initrd', self.i, '-append', 'console=ttyAMA0 video=Virtual-1:480x960 loglevel=6 fbcon=map:9 vt.global_cursor_default=0 panic=5 rdinit=/init', '-nodefaults', '-no-user-config', '-global', 'virtio-mmio.force-legacy=false', '-display', 'none', '-serial', f'file:{self.d}/serie.txt',
             '-drive', f'file={self.disco},format=raw,if=none,id=d,cache=writeback', '-device', 'virtio-blk-device,drive=d', '-device', 'virtio-gpu-device,xres=480,yres=960', '-netdev', red, '-device', 'virtio-net-device,netdev=n',
             '-device', 'virtio-serial-device', '-chardev', f'socket,id=c,path={self.d}/canal,server=on,wait=off', '-device', 'virtserialport,chardev=c,name=rory', '-qmp', f'unix:{self.d}/qmp,server=on,wait=off', *extra]
        self.t0 = time.time(); self.p = subprocess.Popen(list(map(str, o)), env=ENV, stdin=subprocess.DEVNULL, stdout=open(self.d / 'qemu.txt', 'w'), stderr=subprocess.STDOUT)
        for _ in range(100):
            if (self.d / 'canal').exists() and (self.d / 'qmp').exists(): break
            if self.p.poll() is not None: raise RuntimeError((self.d / 'qemu.txt').read_text())
            time.sleep(.05)
        self.c = socket.socket(socket.AF_UNIX); self.c.connect(str(self.d / 'canal')); self.q = socket.socket(socket.AF_UNIX); self.q.connect(str(self.d / 'qmp')); self.qf = self.q.makefile('rw'); self.qf.readline(); self.qmp('qmp_capabilities'); self.buf = b''; return self

    def qmp(self, x, **a):
        self.qf.write(json.dumps({'execute': x, 'arguments': a}) + '\n'); self.qf.flush()
        while True:
            r = json.loads(self.qf.readline())
            if 'return' in r: return r['return']
            if 'error' in r: raise RuntimeError(r['error'])
            self.sucesos = getattr(self, 'sucesos', []) + [(time.time(), r['event'])]

    def orden(self, t, plazo=60):
        self.n += 1; n = self.n; self.c.sendall(f'#{n} {t}\n'.encode()); fin = time.time() + plazo; pat = re.compile(rb'\x01%d (\d+)\n' % n)
        while time.time() < fin:
            m = pat.search(self.buf)
            if m and len(self.buf) >= m.end() + int(m[1]): r = self.buf[m.end():m.end() + int(m[1])]; self.buf = self.buf[m.end() + int(m[1]):]; return r.decode('utf-8', 'replace')
            self.c.settimeout(max(.05, fin - time.time()))
            try: d = self.c.recv(1 << 16)
            except (TimeoutError, socket.timeout): break
            if not d: raise RuntimeError('la máquina se cerró')
            self.buf += d
        raise TimeoutError(t[:80])

    def sh(self, c, plazo=60, ok=True):
        s, _, r = self.orden('sh ' + c.replace('\n', '; '), plazo).rpartition('\n')
        if ok and r != '0': raise RuntimeError(f'{c[:100]!r} salió con {r}: {s[-400:]}')
        return s.strip()

    def vive(self, plazo=180):
        fin = time.time() + plazo
        while time.time() < fin:
            try:
                if self.orden('ping', 2) == 'pong': return time.time() - self.t0
            except TimeoutError: pass
            if self.p.poll() is not None: raise RuntimeError('QEMU terminó')
        raise TimeoutError('la máquina no respondió')

    def espera(self, f, plazo=60, que='', paso=.3):
        fin = time.time() + plazo
        while time.time() < fin:
            try: r = f()
            except (TimeoutError, RuntimeError): r = None
            if r: return r
            time.sleep(paso)
        raise TimeoutError(que or 'no pasó lo esperado')

    def registro(self): return self.sh('cat /run/rory/registro.log')
    def lista(self, plazo=120): self.vive(plazo); self.espera(lambda: 'la interfaz responde' in self.registro(), plazo, 'la interfaz no respondió'); return time.time() - self.t0

    def foto(self, nombre, gira=True):
        f = self.d / 'foto.ppm'; self.qmp('screendump', filename=str(f)); from PIL import Image
        im = Image.open(f).convert('RGB'); im = im.transpose(Image.Transpose.ROTATE_90) if gira else im; s = self.d / f'{nombre}.png'; im.save(s); return im

    def apaga(self, brusco=False):
        if self.p and self.p.poll() is None:
            if not brusco:
                try: self.sh('kill -USR2 1', 10, False); self.p.wait(40)
                except (TimeoutError, RuntimeError, subprocess.TimeoutExpired, OSError): brusco = True
            if brusco: self.p.kill(); self.p.wait()
        for s in (self.c, self.q):
            if s: s.close()
