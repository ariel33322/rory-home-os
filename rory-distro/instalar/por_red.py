#!/usr/bin/env python3
"""Actualiza el Echo por el Wi-Fi, sin cable. Desde la Dell, después de compilar una versión nueva:

    instalar/por_red.py              firma la última imagen, busca el Echo en la red de casa, la instala y espera a que vuelva
    instalar/por_red.py 192.168.1.50   lo mismo, con la dirección a mano
    instalar/por_red.py 0.2.12       una versión concreta de las compiladas, en vez de la última
    instalar/por_red.py enlace       no instala: solo busca el Echo y corrige su dirección en el enlace de la Dell
    instalar/por_red.py firma        solo deja el archivo .rory, para subirlo desde la página del Echo con cualquier navegador

La clave privada está en ~/.config/rory-home/actualizar.pem y no sale de la Dell. El Echo solo acepta lo firmado con ella y más nuevo
que lo último instalado. Si se pierde la clave, hay que volver a instalar una vez por el cable USB con una pública nueva."""
import hashlib, http.client, json, re, socket, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
AQUI = Path(__file__).resolve().parent; sys.path.insert(0, str(AQUI)); from actualizar import IMG, V, sumas
CLAVE = Path.home() / '.config/rory-home/actualizar.pem'; TEXTO = 448


def cruda(der):
    """La firma DER de openssl como r y s seguidos, 32 bytes cada uno."""
    assert der[0] == 0x30 and der[2] == 2; n = der[3]; r = der[4:4 + n]; assert der[4 + n] == 2; s = der[6 + n:6 + n + der[5 + n]]
    return b''.join(int.from_bytes(x).to_bytes(32) for x in (r, s))


def paquete(img=IMG, version=V, serie=None, clave=CLAVE):
    suma, dentro = sumas(img); d = Path(img).read_bytes()
    c = f'RORY-ACT 1\nversion={version}\nserie={serie or int(time.time())}\ntam={len(d)}\nsuma={suma}\ndentro={dentro}\n'.encode(); assert len(c) < TEXTO; c = c.ljust(TEXTO, b'\0')
    return c + cruda(subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(clave)], input=c, capture_output=True, check=True).stdout) + d


def estado(ip, plazo=3):
    try:
        h = http.client.HTTPConnection(ip, 80, timeout=plazo); h.request('GET', '/api/estado'); r = h.getresponse(); e = json.loads(r.read(4096)) if r.status == 200 else {}; h.close()
        return e if e.get('sistema') == 'Rory Home OS' else None
    except (OSError, ValueError, http.client.HTTPException, AttributeError): return None


def busca():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(('192.0.2.1', 9)); red = s.getsockname()[0].rsplit('.', 1)[0]; s.close(); ips = [f'{red}.{i}' for i in range(1, 255)]
    with ThreadPoolExecutor(128) as p: return [i for i, e in zip(ips, p.map(estado, ips)) if e]


def enlace(ip):
    """Si el router le dio otra dirección al Echo, el enlace de avisos de la Dell la sigue. La clave registrada no cambia."""
    f = Path.home() / '.config/rory-ai-gateway/enlace-echo.json'
    try: c = json.loads(f.read_text()); vieja = c['direccion']
    except (OSError, ValueError, KeyError): return
    nueva = f'{ip}:{vieja.rpartition(":")[2]}'
    if nueva == vieja: return
    c['direccion'] = nueva; t = f.with_suffix('.tmp'); t.touch(0o600); t.write_text(json.dumps(c)); t.replace(f)
    subprocess.run(['systemctl', '--user', 'try-restart', 'rory-ai-gateway-echo']); print(f'Enlace de la Dell: ahora en {nueva}.')


def main():
    if 'enlace' in sys.argv: ips = busca(); return enlace(ips[0]) if len(ips) == 1 else sys.exit(f'Encontré {len(ips)} Echo.')
    v = next((x for x in sys.argv[1:] if re.fullmatch(r'\d+\.\d+\.\d+', x)), V); img = IMG if v == V else next(iter(sorted(AQUI.parent.glob(f'salida/*a/rory-os-{v}.tar.gz'), reverse=True)), None) or sys.exit(f'No está compilada la {v}.')
    d = paquete(img, v); a = img.with_name(img.name.replace('.tar.gz', '.rory')); a.write_bytes(d); print(f'Paquete firmado: {a} ({len(d) / 1e6:.1f} MB)')
    if 'firma' in sys.argv: return
    ips = [x for x in sys.argv[1:] if re.fullmatch(r'\d+(\.\d+){3}', x)] or busca()
    if len(ips) != 1: sys.exit(f'Encontré {len(ips)} Echo con página de actualización: {ips}. Indica su dirección.')
    ip = ips[0]; antes = estado(ip) or sys.exit(f'{ip} no tiene la página de actualización (llega con la 0.2.4).'); print(f'Echo en {ip}, versión {antes["version"]}. Enviando…', flush=True)
    h = http.client.HTTPConnection(ip, 80, timeout=900); h.request('POST', '/api/actualizar', d, {'X-Rory': 'actualizar', 'Content-Type': 'application/octet-stream'}); r = h.getresponse(); j = json.loads(r.read())
    if r.status != 200: sys.exit(f'No se instaló: {j.get("error")}')
    print('Instalada. El Echo se reinicia…', flush=True); fin = time.time() + 300
    while time.time() < fin:
        time.sleep(4); e = estado(ip); donde = ip
        if not e and time.time() > fin - 220: donde = next(iter(busca()), ip); e = estado(donde)   # el router pudo darle otra dirección
        if e and e['segundos'] < antes['segundos'] + 10 and e['segundos'] < 300:
            sys.exit(f'El Echo volvió a la {e["version"]}: la {j["version"]} no arrancó.') if e['version'] != j['version'] else print(f'Listo: {e["version"]} en marcha en {donde}.'); enlace(donde); return
    sys.exit('El Echo no ha vuelto a la red en cinco minutos. Mira su pantalla.')


if __name__ == '__main__': main()
