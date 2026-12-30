#!/usr/bin/env python3
"""rory-tuya (compilado para la Dell, con ASan+UBSan y otra vez con TSan) contra aparatos Tuya simulados: la prueba hace de rory-hw. Solo loopback.
Los aparatos simulados y la lista son los de rory-ai-gateway, así que también comprueba que las dos partes se entienden. p_tuya_echo.py SALIDA"""
import asyncio, json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
P = Path(__file__).resolve().parents[1]; G = P.parent / 'rory-ai-gateway'; sys.dont_write_bytecode = True
sys.path[:0] = [str(G), *map(str, (G / '.venv/lib').glob('python3*/site-packages'))]
from rory_gateway import tuya as T
from tests.tuya_falso import Falso
S = Path(sys.argv[1]).resolve(); S.mkdir(parents=True, exist_ok=True); n = 0; K = 'abcdefghij012345'; PUERTO = 16668
FOCO = {'20': False, '21': 'white', '22': 500, '23': 0, '24': '000003e803e8'}


def ok(c, q):
    global n; n += 1
    if not c: raise AssertionError(q)


def compila(san):
    X = S / 'mbed'; B = X / 'mbedtls-4.1.2'; Q = B / 'tf-psa-crypto'; X.mkdir(exist_ok=True)
    if not B.exists(): subprocess.run(['tar', '-xjf', P / 'origen/device/mbedtls/mbedtls-4.1.2.tar.bz2', '-C', X], check=True)
    (X / 'c.h').write_text('#define MBEDTLS_CONFIG_FILE "tls_config_cliente.h"\n#define TF_PSA_CRYPTO_CONFIG_FILE "crypto_config_cliente.h"\n')
    I = [f'-I{x}' for x in (P / 'servicios/tls', B / 'include', Q / 'include', Q / 'drivers/builtin/include')]; D = I + [f'-I{x}' for x in (B / 'library', Q / 'core', Q / 'dispatch', Q / 'platform', Q / 'utilities', Q / 'extras', Q / 'drivers/builtin/src')]
    o = X / san.split(',')[0]; o.mkdir(exist_ok=True); fs = [f for d in ('core', 'dispatch', 'platform', 'utilities', 'extras', 'drivers/builtin/src') for f in (Q / d).glob('*.c')]
    if not (o / 'listo').exists():
        ps = [subprocess.Popen(['cc', '-std=c99', '-D_GNU_SOURCE', '-O1', '-w', f'-fsanitize={san}', '-include', X / 'c.h', *D, '-c', f, '-o', o / (f.stem + '.o')]) for f in fs]; ok(all(p.wait() == 0 for p in ps), 'mbedTLS'); (o / 'listo').touch()
    e = S / f'rory-tuya-{san.split(",")[0]}'
    subprocess.run(['cc', '-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation', '-Wno-missing-field-initializers', '-Wno-format-truncation', f'-fsanitize={san}', '-fno-sanitize-recover=all', '-include', X / 'c.h', *I, f'-I{P}/origen', f'-I{P}/servicios',
                    P / 'servicios/rory-tuya.c', P / 'servicios/comun.c', P / 'origen/engine/json.c', *o.glob('*.o'), '-lm', '-lpthread', '-o', e], check=True)
    return e


class F(Falso):
    """En su propia dirección 127.0.0.x, como cada aparato de la casa."""
    def __init__(self, ip, *a, **k): super().__init__(*a, **k); self.ip = f'127.0.0.{ip}'
    async def __aenter__(self): self.srv = await asyncio.start_server(self.atiende, self.ip, PUERTO); return self


class Echo:
    def __init__(self, exe, casa, reg): self.exe, self.casa, self.reg, self.m, self.p = exe, casa, reg, [], None
    async def abre(self):
        self.s, h = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET); self.s.setblocking(False)
        self.p = subprocess.Popen(['sh', '-c', f'exec "$0" 3<&{h.fileno()}', self.exe], pass_fds=[h.fileno()], stderr=open(self.reg, 'a'), env=dict(PATH='/usr/bin', RORY_CASA=str(self.casa), TUYA_PUERTO=str(PUERTO), TUYA_RED='127.0.0', TSAN_OPTIONS='halt_on_error=1')); h.close(); self.t = asyncio.create_task(self.lee())
    async def lee(self):
        while b := await asyncio.get_running_loop().sock_recv(self.s, 9000): ok(len(b) < 6000, 'mensaje demasiado largo'); k, _, j = b.decode().partition(' '); self.m.append((k, json.loads(j)))
    def di(self, d): self.s.send(json.dumps(d, ensure_ascii=False, separators=(',', ':')).encode())
    def luces(self): return next(({i['name']: i for i in d['lights']['items']} for k, d in reversed(self.m) if k == 'luces'), {})
    async def hasta(self, f, s=10, q=''):
        fin = time.monotonic() + s
        while not (r := f()):
            if self.p.poll() is not None and 'cierre' not in q: raise AssertionError(f'se cerró ({self.p.returncode}) {Path(self.reg).read_text()[-3000:]}')
            if time.monotonic() > fin: raise AssertionError(f'no llegó a tiempo: {q}; {self.m[-2:]}')
            await asyncio.sleep(.02)
        return r
    async def pide(self, s=10, **k):
        self.k = getattr(self, 'k', 0) + 1; me = self.k; self.di(dict(m='luz', n=me, **k)); return await self.hasta(lambda: next((d for q, d in self.m if q == 'resultado' and d['n'] == me), None), s, str(k))
    async def importa(self, lista):
        for i, a in enumerate(lista or [None]):
            v = len(self.m); self.di(dict(m='tuya', i=i, de=len(lista), **({'ap': a} if a else {}))); r = await self.hasta(lambda: next((d for q, d in self.m[v:] if q == 'guardado'), None), 5, 'cierre')
        if r['fin']: self.p.wait(5); ok(self.p.returncode == 0, self.p.returncode); self.t.cancel(); self.s.close(); self.m.clear(); await self.abre()
        return r
    def cierra(self): self.s.close(); r = self.p.wait(10); self.t.cancel(); return r


def casi(x, y):
    """Iguales, salvo un paso de redondeo en cada número o componente del color."""
    if x == y: return True
    if isinstance(x, str) and len(x) == len(y) == 14: return all(abs(int(x[a:b], 16) - int(y[a:b], 16)) <= 1 for a, b in ((0, 2), (2, 4), (4, 6), (6, 10), (10, 12), (12, 14)))
    return type(x) is type(y) is int and abs(x - y) <= 1
ID = lambda i: f'bf{i:018d}'
MAPA = lambda *c: {f'switch_{k}': dict(dp=k, v={}) for k in c}
VENT = {'switch': dict(dp=1, v={}), 'fan_speed': dict(dp=3, v={}), 'light': dict(dp=9, v={})}
def dev(i, nombre, **k): return dict(dict(id=ID(i), nombre=nombre, clave=K, cat='dj', mapa={}, sub=False, cuarto='Sala'), **k)


async def prueba(exe):
    casa = Path(tempfile.mkdtemp()); reg = S / (exe.name + '.txt'); reg.unlink(missing_ok=True); e = Echo(exe, casa, reg); await e.abre()
    try:
        await e.hasta(lambda: e.m and e.m[-1] == ('luces', dict(propios=0, lights=dict(ok=True, demo=False, items=[]))), 5, 'sin aparatos')
        L = [dev(1, 'Foco 35'), dev(2, 'Foco "34"\\', cuarto='Baño'), dev(3, 'Refrigerador', cat='cz', mapa=MAPA(1)), dev(4, 'Regleta', cat='kg', mapa=MAPA(1, 2)), dev(5, 'Viejo'), dev(6, 'Terco', cat='cz', mapa=MAPA(1)), dev(7, 'Pide lista', cat='cz', mapa=MAPA(1)),
             dev(8, 'Puerta', cat='mcs', mapa={'doorcontact_state': dict(dp=1, v={})}), dev(9, 'Cerradura', cat='ms', mapa=MAPA(1)), dev(10, 'Oculto', oculto=True), dev(11, 'Con mapa', mapa={'switch_led': dict(dp=20, v={}), 'work_mode': dict(dp=21, v={}), 'bright_value_v2': dict(dp=22, v=dict(min=10, max=1000)), 'temp_value_v2': dict(dp=23, v=dict(min=0, max=1000))}),
             dev(12, 'ventilador cuarto', cat='fs', mapa=VENT), dev(13, 'apagador sala/frente', cat='kg', mapa=MAPA(1, 2)), dev(14, 'Techo', cat='fs', mapa=VENT)]
        aps = T.para_echo(L, {ID(3): dict(ip='127.0.0.23', ver='3.3')}); ok([a['nom'] for a in aps] == ['Foco 35', 'Foco "34"\\', 'Refrigerador', 'Regleta', 'Viejo', 'Terco', 'Pide lista', 'Con mapa', 'ventilador cuarto', 'apagador sala/frente', 'Techo'], aps); ok((aps[2]['ip'], aps[2]['ver']) == ('127.0.0.23', 33), aps[2])
        async with F(21, '3.5', '1' * 16, dict(FOCO)) as f1, F(22, '3.4', 'x' * 16, dict(FOCO)) as ajeno:
            claves = {i: f'{i:x}' * 16 for i in range(1, 15)}
            for a in aps: a['clave'] = claves[int(a['id'][2:])]
            async with F(23, '3.3', claves[3], {'1': True}) as frio, F(24, '3.4', claves[4], {'1': False, '2': False}) as reg4, F(25, '3.3', claves[5], {'1': False, '2': 'white', '3': 128, '4': 0, '5': 'ff000000ffff00'}) as viejo, F(26, '3.3', claves[6], {'1': False}, terco=True) as terco, F(27, '3.3', claves[7], {'1': True}, d22=True) as d22, F(28, '3.4', claves[2], dict(FOCO)) as f2, F(29, '3.5', claves[11], dict(FOCO, **{'21': 'scene'})) as mapa, F(30, '3.3', claves[12], {'1': False, '3': '1', '9': False}, d22=True) as vent, F(31, '3.4', claves[13], {'1': False, '2': False}) as doble, F(32, '3.5', claves[14], {'1': True, '3': 'mid', '9': True}) as techo:
                # importar: mal formada o a medias no cambia nada; entera, sí
                ok(not (await e.importa([dict(aps[0], clave='corta')]))['ok'], 'aceptó una clave corta'); ok(not (casa / 'aparatos.json').exists(), 'guardó algo a medias')
                e.di(dict(m='tuya', i=1, de=2, ap=aps[1])); await e.hasta(lambda: e.m[-1][0] == 'guardado' and not e.m[-1][1]['ok'], 5, 'salteado'); e.di(dict(m='tuya', i=0, de=99, ap=aps[0])); e.s.send(b'{"m":"tuya","i":0,"de":1,"ap":{mal'); e.s.send(b'{"op":"estado"}')
                r = await e.importa(aps); ok(r == dict(i=10, ok=True, fin=True), r); a = casa / 'aparatos.json'; ok(a.stat().st_mode & 0o777 == 0o600 and [x['nom'] for x in json.loads(a.read_text())] == [x['nom'] for x in aps], a.read_text())
                await e.hasta(lambda: sum(i['ok'] for i in e.luces().values()) == 15, 90, 'localizarlos'); s = json.loads((casa / 'sitios.json').read_text()); ok({k: (v['ip'], v['ver']) for k, v in s.items()} == {ID(i): (f'127.0.0.{ip}', v) for i, ip, v in ((1, 21, 35), (2, 28, 34), (3, 23, 33), (4, 24, 34), (5, 25, 33), (6, 26, 33), (7, 27, 33), (11, 29, 35), (12, 30, 33), (13, 31, 34), (14, 32, 35))}, s)
                l = e.luces(); ok(set(l) == {'Foco 35', 'Foco "34"\\', 'Refrigerador', 'Regleta 1', 'Regleta 2', 'Viejo', 'Terco', 'Pide lista', 'Con mapa', 'ventilador cuarto', 'Foco ventilador cuarto', 'luz sala', 'luz frente', 'Techo', 'Foco Techo'}, l); ok(l == {i['name']: i for i in l.values()} and l['Foco 35'] == dict(id=ID(1), name='Foco 35', room='Sala', kind='bulb', on=False, ok=True, bri=50, can_bri=True, can_color=True, color='#FFD9A0'), l); ok(l['Regleta 2']['id'] == ID(4) + '/2' and l['Refrigerador']['kind'] == 'plug' and l['Con mapa']['can_color'] is False, l)
                ok(not any(x.ordenes for x in (f1, f2, frio, reg4, viejo, terco, d22, mapa, ajeno, vent, doble, techo)), 'accionó algo sin que se lo pidieran')
                # órdenes, iguales a las de la pasarela en las tres versiones
                bien = lambda r: ok(r['ok'] and r['texto'] == 'hecho', r)
                for f, i in ((f1, 1), (f2, 2)):
                    bien(await e.pide(id=ID(i), on=True)); ok(f.ordenes.pop() == {'20': True}, f.ordenes); bien(await e.pide(id=ID(i), color='#FF0000', bri=40)); ok(f.ordenes.pop() == {'20': True, '21': 'colour', '24': '000003e80190'}, f.dps)
                    await e.hasta(lambda: [(x['color'], x['bri']) for x in e.luces().values() if x['id'] == ID(i)] == [('#FF0000', 40)], 5, 'color'); bien(await e.pide(id=ID(i), color='#fff1dc')); ok(f.ordenes.pop() == {'20': True, '21': 'white', '23': 500, '22': 400}, f.dps); bien(await e.pide(id=ID(i), bri=0)); ok(f.ordenes.pop() == {'20': False}, f.dps)
                for b in range(1, 101, 9):     # la misma traducción que la versión de Python, también en los focos viejos
                    for c in (None, '#3366CC', '#FFD9A0', '#5FD38A'):
                        k = T.canales(L[4], viejo.dps)[0]; antes = dict(viejo.dps); q = T.orden_a_dps(k, antes, None, b, c); bien(await e.pide(id=ID(5), bri=b, **({'color': c} if c else {}))); z = viejo.ordenes.pop(); ok(z.keys() == q.keys() and all(casi(z[x], q[x]) for x in q), (b, c, z, q))
                bien(await e.pide(id=ID(11), bri=30)); ok(mapa.ordenes.pop() == {'20': True, '22': 300, '21': 'white'}, mapa.dps); r = await e.pide(id=ID(11), color='#FF0000'); ok(not r['ok'] and 'no admite color' in r['texto'], r); r = await e.pide(id=ID(3), bri=50); ok(not r['ok'] and 'Refrigerador: no admite brillo' == r['texto'], r)
                # ventilador de tres velocidades con foco: dos mandos; cada uno escribe la velocidad como la escribe el aparato
                k = l['ventilador cuarto']; ok((k['kind'], k['vel'], k['vels'], k['can_bri'], k['bri']) == ('plug', 1, 3, True, 33) and l['Foco ventilador cuarto'] == dict(id=ID(12) + '/9', name='Foco ventilador cuarto', room='Sala', kind='bulb', on=False, ok=True, bri=100, can_bri=False, can_color=False, color='#FFD9A0'), l)
                for v in (3, 1, 2): bien(await e.pide(id=ID(12), vel=v)); ok(vent.ordenes.pop() == {'1': True, '3': str(v)}, vent.dps); await e.hasta(lambda: e.luces()['ventilador cuarto']['vel'] == v, 5, 'velocidad')
                for v, q in ((1, 'low'), (3, 'high'), (2, 'middle')): bien(await e.pide(id=ID(14), vel=v)); ok(techo.ordenes.pop() == {'1': True, '3': q}, techo.dps)
                for b, v in ((33, '1'), (67, '2'), (100, '3')): bien(await e.pide(id=ID(12), bri=b)); ok(vent.ordenes.pop() == {'1': True, '3': v}, (b, vent.dps))
                bien(await e.pide(id=ID(12) + '/9', on=True)); ok(vent.ordenes.pop() == {'9': True}, vent.dps); bien(await e.pide(id=ID(12), on=False)); ok(vent.ordenes.pop() == {'1': False} and vent.dps['9'], 'apagar el ventilador tocó el foco')
                for m, q in ((dict(id=ID(12), vel=4), 'esa velocidad'), (dict(id=ID(12) + '/9', vel=1), 'no tiene velocidades'), (dict(id=ID(12), color='#FF0000'), 'no admite color')): r = await e.pide(**m); ok(not r['ok'] and q in r['texto'] and not vent.ordenes, (m, r))
                # apagador doble: cada canal por su cuenta
                ok((l['luz sala']['id'], l['luz frente']['id']) == (ID(13) + '/1', ID(13) + '/2'), l); bien(await e.pide(id=ID(13) + '/2', on=True)); ok(doble.dps == {'1': False, '2': True} and doble.ordenes == [{'2': True}], doble.ordenes); await e.hasta(lambda: e.luces()['luz frente']['on'], 5, 'frente'); ok(not e.luces()['luz sala']['on'], 'encendió los dos')
                bien(await e.pide(id=ID(12), on=True))
                # regleta: dos órdenes a la vez, cada una con su respuesta
                x = await asyncio.gather(*(e.hasta(lambda k=k: next((d for q, d in e.m if q == 'resultado' and d['n'] == 900 + k), None), 10, 'regleta') for k in (1, 2) if not e.di(dict(m='luz', n=900 + k, id=f'{ID(4)}/{k}', on=True)))); [bien(r) for r in x]; ok(reg4.dps == {'1': True, '2': True} and sorted(map(str, reg4.ordenes)) == ["{'1': True}", "{'2': True}"], reg4.ordenes)
                # un toque trae todo el estado; solo viaja lo distinto y no se contesta
                await e.hasta(lambda: not e.luces()['Foco 35']['on'], 5, 'apagado'); v = sum(q == 'resultado' for q, _ in e.m); i = e.luces()['Foco 35']; e.di(dict(m='luz', id=i['id'], toque=1, on=True, bri=i['bri'], color=i['color'])); await e.hasta(lambda: e.luces()['Foco 35']['on'], 5, 'toque'); ok(f1.ordenes.pop() == {'20': True} and v == sum(q == 'resultado' for q, _ in e.m), f1.ordenes)
                # quien no confirma, no está hecho; los demás siguen atendidos mientras tanto
                t = time.monotonic(); lento = asyncio.create_task(e.pide(id=ID(6), on=True)); await asyncio.sleep(.1); bien(await e.pide(id=ID(1), on=True)); ok(time.monotonic() - t < 1, 'un aparato lento frenó a otro'); r = await lento; ok(not r['ok'] and 'Terco: no confirmó' in r['texto'] and time.monotonic() - t < 5, r)
                bien(await e.pide(id=ID(7), on=False)); ok(d22.dps['1'] is False, d22.dps)
                # «luces» apaga las luces y nada más
                for x in (frio, d22, terco, reg4): x.ordenes.clear()
                bien(await e.pide(id='luces', on=False)); ok(not any(x.dps['20'] for x in (f1, f2, mapa)) and viejo.dps['1'] is False and reg4.dps == {'1': False, '2': False}, 'quedó alguna encendida'); ok(vent.dps['1'] and not vent.dps['9'] and techo.dps['1'] and not techo.dps['9'], 'las luces apagan los focos, no los ventiladores'); ok(frio.dps['1'] and not frio.ordenes and not terco.ordenes and not d22.ordenes, 'tocó un enchufe')
                for m in (dict(id='nadie', on=True), dict(id=ID(1)), dict(id=ID(4), on=True), dict(id=ID(1), bri=900), dict(id=ID(1), color='rojo'), dict(id=ID(1), color='#12345g'), dict(id=ID(9), on=True)): r = await e.pide(**m); ok(not r['ok'], (m, r))
                # alguien lo cambia en la pared; se corta y vuelve; se va y se dice
                f2.cambia({'20': True}); await e.hasta(lambda: e.luces()['Foco "34"\\']['on'], 5, 'pared'); f2.corta(); await e.hasta(lambda: not e.luces()['Foco "34"\\']['ok'], 5, 'corte'); r = await e.pide(1, id=ID(2), on=True); ok(not r['ok'] and 'no responde' in r['texto'], r); await e.hasta(lambda: e.luces()['Foco "34"\\']['ok'], 20, 'vuelta')
                await asyncio.sleep(13); ok(all(i['ok'] for i in e.luces().values()), 'el latido no mantiene la conexión')
                # reinicio del Echo: con lo guardado, sin nadie que se lo diga
                ok(e.cierra() == 0, reg.read_text()[-2000:]); e.m.clear(); await e.abre(); await e.hasta(lambda: sum(i['ok'] for i in e.luces().values()) == 15, 8, 'tras reiniciar'); bien(await e.pide(id=ID(1), on=True))
                t = reg.read_text() + json.dumps(e.m); ok(not any(c in t for c in claves.values()), 'una clave salió del servicio'); ok(sorted(x.name for x in casa.iterdir()) in (['aparatos.json', 'sitios.json'], ['aparatos.json', 'sitios.json', 'sitios.json.antes']), list(casa.iterdir()))
                v = len(e.m); e.di(dict(m='tuya', i=99, de=0)); r = await e.hasta(lambda: next((d for q, d in e.m[v:] if q == 'guardado'), None), 5, 'borrado malo'); ok(not r['ok'] and (casa / 'aparatos.json').exists(), r)
                r = await e.importa([]); ok(r['fin'] and not list(casa.iterdir()), list(casa.iterdir())); await e.hasta(lambda: e.m and e.m[-1][1].get('propios') == 0, 5, 'borrado')
        ok(e.cierra() == 0, reg.read_text()[-2000:]); t = reg.read_text(); ok('ERROR' not in t and 'WARNING' not in t and 'runtime error' not in t, t[-3000:])
    finally:
        if e.p.poll() is None: e.p.kill()
        shutil.rmtree(casa, ignore_errors=True)


for san in ('address,undefined', 'thread'): asyncio.run(prueba(compila(san))); print(san, 'bien', flush=True)
print(f'{n} comprobaciones, 0 fallos')
