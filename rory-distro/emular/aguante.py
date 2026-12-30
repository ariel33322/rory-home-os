#!/usr/bin/env python3
"""aguante.py arranques [N] | estabilidad [SEGUNDOS]

arranques:   N arranques en frío seguidos del mismo disco (QEMU nuevo cada vez, apagado ordenado entre uno y otro). En cada uno:
             tiempo hasta la interfaz viva, ranura usada, intentos antes y después, y que la ranura se confirme.
estabilidad: una sola máquina durante SEGUNDOS con uso simulado (toques, gestos, botones, luz, Studio). Los 10 primeros minutos
             sin tocar nada miden el consumo en reposo. Cada 5 min: memoria por proceso (PSS), CPU, reinicios de la interfaz."""
import json, random, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pruebas import *  # noqa: F401,F403
PROPIOS = ('init', 'rory-hw', 'rory-shell', 'rory-rescate', 'red', 'wpa_supplicant', 'udhcpc', 'ntpd', 'sleep')
MEDIR = r'''for p in /proc/[0-9]*; do c=$(cat $p/comm 2>/dev/null) || continue; r=$(readlink $p/root 2>/dev/null); [ "$r" = / ] || continue
  set -- $(cut -d" " -f14,15 $p/stat 2>/dev/null); pss=$(awk '/^Pss:/{print $2}' $p/smaps_rollup 2>/dev/null); rss=$(awk '/^VmRSS/{print $2}' $p/status)
  [ -n "$pss" ] && echo "P $c $1 $2 $pss $rss"; done; head -1 /proc/stat; grep -E "MemTotal|MemAvailable|^Shmem:" /proc/meminfo; df -k /run /tmp /data | tail -3; cat /proc/uptime'''


def medir(m):
    o = m.sh(MEDIR, 60, False); pr = {}; d = {}
    for l in o.splitlines():
        c = l.split()
        if c[0] == 'P' and c[1] in PROPIOS:
            a = pr.setdefault(c[1], [0, 0, 0, 0]); a[0] += int(c[2]) + int(c[3]); a[1] += int(c[4]); a[2] += int(c[5]); a[3] += 1
        elif c[0] == 'cpu': d['cpu'] = list(map(int, c[1:]))
        elif c[0].startswith('Mem') or c[0] == 'Shmem:': d[c[0].rstrip(':')] = int(c[1])
        elif c[0].startswith('/dev') or c[0] in ('tmpfs', 'none'): d[f'df {c[-1]}'] = int(c[2])
    d['uptime'] = float(o.split()[-2]); d['procesos'] = pr; d['t'] = time.time(); return d


def cpu(a, b, hz=100):
    dt = b['uptime'] - a['uptime']; tot = sum(b['cpu']) - sum(a['cpu']); ocio = (b['cpu'][3] + b['cpu'][4]) - (a['cpu'][3] + a['cpu'][4])
    return dict(segundos=round(dt), sistema_pct=round(100 * (1 - ocio / tot), 2) if tot else None,
                por_proceso_pct={k: round(100 * (b['procesos'][k][0] - a['procesos'].get(k, [0])[0]) / hz / dt, 2) for k in b['procesos']})


def arranques(n=20):
    m = None; d = disco(TRABAJO / 'arranques.img'); res = []
    for i in range(1, n + 1):
        m = Rory(f'arranque-{i:02d}', d, equipo=dict(ESTABLE_SEGUNDOS=20), puerto=0); r = dict(n=i)
        try:
            antes = None; m.enciende(); r['vivo_s'] = round(m.vive(300)); r['interfaz_s'] = round(m.lista(300))
            r['ranura'] = m.sh('cat /run/techo5/slot'); r['estado_al_arrancar'] = m.sh("grep -o 'b on trial.*' /dev/null; cat /store/slots/b.state")
            m.espera(lambda: 'trial 3' in m.sh('cat /store/slots/b.state'), 120, 'no se confirmó', 2); r['estado_confirmado'] = 'trial 3'
            r['fallos_interfaz'] = m.hw().count('se cerró sola'); r['ok'] = r['ranura'] == 'b' and r['fallos_interfaz'] == 0
        except Exception as e: r['ok'] = False; r['error'] = f'{type(e).__name__}: {e}'
        finally:
            try: m.apaga(False); r['apagado'] = 'ordenado' if m.p.returncode is not None else 'forzado'
            except Exception: m.apaga(True); r['apagado'] = 'forzado'
        s = (m.d / 'serie.txt').read_text(errors='replace'); r['slotctl'] = [l.split('slotctl:')[-1].strip()[:90] for l in s.splitlines() if 'crumb 5' in l][-1:]
        res.append(r); print(json.dumps(r, ensure_ascii=False), flush=True); (SAL / 'arranques.json').write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print(f'{sum(r["ok"] for r in res)} de {n} arranques bien')


def estabilidad(dur=7200):
    clave = sync.new_key(); m = maquina('estabilidad', clave=clave); out = dict(muestras=[], acciones=0, errores=[])
    guarda = lambda: (SAL / 'estabilidad.json').write_text(json.dumps(out, indent=1, ensure_ascii=False))
    try:
        out['interfaz_s'] = round(m.lista(300)); m.espera(lambda: 'con dirección' in m.hw(), 180); time.sleep(60)
        a = medir(m); time.sleep(600); b = medir(m); out['reposo'] = dict(cpu(a, b), memoria=b); out['muestras'].append(b); guarda(); print('reposo', json.dumps(out['reposo']['cpu'] if 'cpu' in out['reposo'] else cpu(a, b)), flush=True)
        cl = sync.Client(f'127.0.0.1:{m.puerto}', clave); t0 = time.time(); prox = t0 + 300; rnd = random.Random(7); ult = b
        acciones = [lambda: m.toca(rnd.randrange(40, 920), rnd.randrange(60, 420)), lambda: (m.arrastra(480, 20, 480, 330, 300), time.sleep(2), m.arrastra(480, 420, 480, 60, 250)),
                    lambda: (m.arrastra(480, 470, 480, 300, 250), time.sleep(2), m.toca(480, 150)), lambda: m.tecla(rnd.choice((114, 115))), lambda: m.orden(f'lux {rnd.randrange(0, 3000)}'),
                    lambda: cl.pull(), lambda: m.orden('dosdedos 300 200 700 300')]
        while time.time() - t0 < dur:
            try: rnd.choice(acciones)(); out['acciones'] += 1
            except Exception as e: out['errores'].append([round(time.time() - t0), f'{type(e).__name__}: {e}'[:200]])
            if time.time() >= prox:
                prox += 300; s = medir(m); s['cpu5min'] = cpu(ult, s); ult = s; s['reinicios_interfaz'] = m.hw().count('se cerró sola'); s['vivo'] = bool(m.pid('rory-shell')); out['muestras'].append(s); guarda()
                print(round(time.time() - t0), {k: v[1] for k, v in s['procesos'].items()}, s['MemAvailable'], s['reinicios_interfaz'], flush=True)
            time.sleep(rnd.uniform(5, 25))
        out['final'] = dict(registro=m.hw()[-3000:], foto=str(m.foto('final').size)); guarda()
    finally: m.apaga(True); guarda()


if __name__ == '__main__':
    {'arranques': lambda: arranques(int(sys.argv[2]) if len(sys.argv) > 2 else 20), 'estabilidad': lambda: estabilidad(int(sys.argv[2]) if len(sys.argv) > 2 else 7200)}[sys.argv[1]]()
