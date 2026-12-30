"""Una conexión de la máquina emulada hacia «Internet». El archivo argv[1] dice qué hay al otro lado: «real» (Open-Meteo, TLS de extremo
a extremo), «sni» (el sitio de YouTube que pida la conexión), «corte» (nada) o «127.0.0.1:PUERTO» (un servidor de la prueba)."""
import os, select, socket, sys
m = open(sys.argv[1]).read().strip()
if m == 'corte': sys.exit()
pre = b''
if m == 'sni': # el nombre va sin cifrar en el primer mensaje TLS
    while len(pre) < 5 or len(pre) < 5 + int.from_bytes(pre[3:5]):
        d = os.read(0, 65536); pre += d
        if not d: sys.exit()
    i = 43; i += 1 + pre[i]; i += 2 + int.from_bytes(pre[i:i + 2]); i += 1 + pre[i] + 2; sitio = ''
    while i + 4 <= len(pre):
        t, n = int.from_bytes(pre[i:i + 2]), int.from_bytes(pre[i + 2:i + 4])
        if t == 0: sitio = pre[i + 9:i + 4 + n].decode('ascii'); break
        i += 4 + n
    if not sitio.endswith(('.youtube.com', '.googlevideo.com', '.ytimg.com', '.google.com', '.gstatic.com', '.ggpht.com', '.googleapis.com', '.googleusercontent.com')): sys.exit()
s = socket.create_connection((sitio, 443) if m == 'sni' else ('api.open-meteo.com', 443) if m == 'real' else (m.split(':')[0], int(m.split(':')[1])), 10); vivos = {0, s.fileno()}; pre and s.sendall(pre)
while vivos:
    for f in select.select(list(vivos), [], [], 40)[0] or sys.exit():
        d = os.read(f, 65536)
        if not d:
            vivos.discard(f)
            if f == 0: s.shutdown(socket.SHUT_WR)
            else: sys.exit()
        elif f == 0: s.sendall(d)
        else:
            while d: d = d[os.write(1, d):]
