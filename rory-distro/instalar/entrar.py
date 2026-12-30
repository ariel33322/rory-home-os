"""Espera el próximo arranque del Echo y le pide a su preloader (MediaTek, 0e8d:2000) que pase a fastboot. Vale solo para ese arranque: no escribe nada en el Echo."""
import glob, os, select, subprocess, sys, termios, time, tty

PLAZO = float(sys.argv[1]) if len(sys.argv) > 1 else 1200


def puerto():
    for d in glob.glob('/sys/class/tty/ttyACM*'):
        u = os.path.realpath(d + '/device/..')
        try: v = open(u + '/idVendor').read().strip() + ':' + open(u + '/idProduct').read().strip()
        except OSError: continue
        if v == '0e8d:2000': return '/dev/' + os.path.basename(d)


def pide(p):
    """Devuelve lo que contestó el preloader. Cada arranque da cerca de un segundo."""
    fd = None; t0 = time.time(); visto = b''; enviado = False
    while time.time() - t0 < 4:
        try:
            if fd is None: fd = os.open(p, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK); tty.setraw(fd)
            if select.select([fd], [], [], .02)[0]: visto += os.read(fd, 256)
            if b'READY' in visto and not enviado: os.write(fd, b'FASTBOOT'); enviado = True
        except (OSError, termios.error) as x:
            if fd is not None: break
            time.sleep(.005)
    if fd is not None:
        try: os.close(fd)
        except OSError: pass
    return enviado, visto


fin = time.time() + PLAZO
while time.time() < fin:
    p = puerto()
    if not p: time.sleep(.01); continue
    print(time.strftime('%T'), 'preloader en', p, *pide(p), flush=True)
    for _ in range(40):
        s = subprocess.run(['fastboot', 'devices'], capture_output=True, text=True, timeout=20).stdout.split()
        if s: print(time.strftime('%T'), 'fastboot listo', flush=True); sys.exit(0)
        time.sleep(1)
    print(time.strftime('%T'), 'no entró en fastboot en este arranque', flush=True); sys.exit(1)
print('no hubo ningún arranque en el plazo'); sys.exit(2)
