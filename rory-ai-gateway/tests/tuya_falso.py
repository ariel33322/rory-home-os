"""Un aparato Tuya de mentira que habla 3.3, 3.4 o 3.5 en 127.0.0.1. Contesta como uno real: código de resultado, acuse y aviso de estado."""
import asyncio, binascii, hmac, json, os, struct
from rory_gateway import tuya as T


class Sesion(T.Sesion):
    def responde(self, cmd, datos=b'', cab=False):
        cod = bytes(4)
        if self.v == '3.5':
            datos, self.sec = cod + (b'3.5' + bytes(12) if cab else b'') + datos, self.sec + 1
            h, iv = struct.pack('>HIII', 0, self.sec, cmd, len(datos) + 28), os.urandom(12)
            return b'\0\0\x66\x99' + h + iv + T.AESGCM(self.clave).encrypt(iv, datos, h) + b'\0\0\x99\x66'
        if self.v == '3.4': datos = T._ecb(self.clave, T._rellena((b'3.4' + bytes(12) if cab else b'') + datos))
        else: datos = (b'3.3' + bytes(12) if cab else b'') + T._ecb(self.clave, T._rellena(datos))
        t = struct.pack('>4I', 0x55AA, self.sec, cmd, len(datos) + 4 + (36 if self.v == '3.4' else 8)) + cod + datos
        return t + (hmac.digest(self.clave, t, 'sha256') if self.v == '3.4' else struct.pack('>I', binascii.crc32(t))) + b'\0\0\xaa\x55'


class Falso:
    def __init__(self, ver, clave, dps, d22=False, terco=False): self.ver, self.clave, self.dps, self.d22, self.terco, self.ordenes, self.w, self.s = ver, clave.encode(), dps, d22, terco, [], None, None
    async def __aenter__(self): self.srv = await asyncio.start_server(self.atiende, '127.0.0.1', 0); self.puerto = self.srv.sockets[0].getsockname()[1]; return self
    async def __aexit__(self, *_): self.corta(); self.srv.close()
    def corta(self): self.w and self.w.transport.abort()
    def cambia(self, dps): self.dps.update(dps); self.w.write(self.s.responde(T.ESTADO, json.dumps({'dps': dps} if self.ver == '3.3' else {'protocol': 4, 't': 1, 'data': {'dps': dps}}).encode(), True))

    async def atiende(self, r, w):
        s = Sesion(self.ver, self.clave); self.w, self.s = w, s
        try:
            while True:
                cmd, t = await s.lee(r)
                if cmd == T.NEG1: remoto, local = os.urandom(16), t; w.write(s.responde(T.NEG2, remoto + hmac.digest(s.real, local, 'sha256')))
                elif cmd == T.NEG3:
                    assert t == hmac.digest(s.real, remoto, 'sha256'); x = bytes(a ^ b for a, b in zip(local, remoto))
                    s.clave = T._ecb(s.real, x) if s.v == '3.4' else T.AESGCM(s.real).encrypt(local[:12], x, None)[:16]
                elif cmd in (T.CONSULTA, T.CONSULTA_N): w.write(s.responde(cmd, b'json obj data unvalid' if self.d22 else json.dumps({'dps': self.dps}).encode()))
                elif cmd == T.LATIDO: w.write(s.responde(cmd))
                elif cmd in (T.CONTROL, T.CONTROL_N):
                    m = json.loads(t); dps = m['dps'] if s.v == '3.3' else m['data']['dps']
                    if None in dps.values(): self.cambia(self.dps); continue
                    self.ordenes.append(dps); w.write(s.responde(cmd))
                    if not self.terco: self.cambia(dps)
        except (OSError, EOFError, T.ErrorTuya): w.transport.abort()
