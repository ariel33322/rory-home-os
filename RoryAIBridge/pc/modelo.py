"""Lo que enseña la ventana, a partir del estado del puente. Sin Qt y sin tocar el equipo."""
import html, json, os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'linux'))
import debate

IAS = ('codex', 'claude', 'antigravity', 'rory')
EQUIPO = IAS      # las que pueden estar en un grupo. Rory solo conversa y maneja el escritorio
VERSION = (Path(__file__).resolve().parents[1]/'VERSION').read_text().strip()      # la que se cargó al abrir, no la que haya después en el disco
NOMBRES = dict(codex='Codex', claude='Claude', antigravity='Antigravity', rory='Rory')
FINALES = ('completed', 'failed', 'rejected', 'uncertain', 'cancelled')
TAREA = dict(queued='En cola', starting='Iniciando', running='Trabajando', awaiting_approval='Espera tu autorización', rejected='Rechazada',
             completed='Terminada', failed='Falló', uncertain='Resultado incierto', cancelled='Cancelada')
AGENTE = dict(ready='Lista', busy='Trabajando', waiting='Espera tu permiso', disabled='Apagada', unavailable='No disponible')
MESES = 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split()


def ia(quien): return NOMBRES.get(quien, quien)
def juntas(quienes): n = [ia(q) for q in quienes]; return n[0] if len(n) == 1 else ', '.join(n[:-1]) + ' y ' + n[-1] if n else ''
def nombre(id): return id.replace('-', ' ').replace('_', ' ')
def reloj(t): return time.strftime('%H:%M', time.localtime(t)) if t else ''


def dia(t):
    a, hoy = time.localtime(t), time.localtime()
    ayer = time.localtime(time.time() - 86400)
    if a[:3] == hoy[:3]: return 'Hoy'
    if a[:3] == ayer[:3]: return 'Ayer'
    return f'{a.tm_mday} de {MESES[a.tm_mon - 1]}' + ('' if a.tm_year == hoy.tm_year else f' de {a.tm_year}')


def corta(t): return '' if not t else reloj(t) if dia(t) == 'Hoy' else dia(t) if dia(t) == 'Ayer' else time.strftime('%d/%m/%y', time.localtime(t))
def tamano(n): return f'{n} B' if n < 1000 else f'{n // 1000} kB' if n < 1000000 else f'{n / 1e6:.1f} MB'


def cuota_texto(q):
    if not isinstance(q, dict) or not q.get('text'): return ''
    texto = q['text']
    if q.get('percent') is not None:
        texto = 'Usado · ' + re.sub(r'(\d+) %(?: disponible)?', lambda m: f'{100-int(m[1])} %', texto)
    partes = [texto]
    if q.get('reset') and q['reset'] > time.time(): partes.append('renueva ' + corta(q['reset']))
    if q.get('updated'): partes.append('vista ' + corta(q['updated']))
    return ' · '.join(partes)


# ---- a quién se le habla: la misma regla que Textos.para en el teléfono; quien decide es el puente ----

def para(texto):
    """Las IA llamadas con @, en orden. Vacío: todo el grupo. Un nombre sin @ no filtra."""
    return debate.mentions(texto)


# ---- chats ----

def chat_de(est, t):
    """Chat de una tarea: both o una IA. Un traspaso se queda donde nació."""
    c = t['conversation']
    for p in est['projects']:
        if p['id'] == t['project']:
            if c == p['conversation']: return 'both'
            for k in IAS:
                if c == p['direct'][k]: return k
    dueno = t['agent']      # hilos anteriores a los chats individuales
    for o in est['tasks']:
        if o['id'] == c: dueno = o['agent']
        elif o['conversation'] == c and o['message'] == c: return 'both'
    return dueno


def contenido(t):
    return '\n'.join([t['text']] * bool(t['text']) + ['📎 ' + f['name'] for f in t['attachments']])


def repartir(est):
    """{(proyecto, tipo): tareas en orden}. Se calcula una vez por actualización."""
    r = {}
    for t in est['tasks']: r.setdefault((t['project'], chat_de(est, t)), []).append(t)
    for l in r.values(): l.sort(key=lambda t: t['sentSeq'] or 0)
    return r


def chats(est, partes, respondidas, leidos):
    r = []
    for p in est['projects']:
        for tipo in ('both', *IAS):
            ts = partes.get((p['id'], tipo), [])
            if not ts and (tipo != 'both' or p['id'] == 'General'): continue      # General: chats sueltos, sin proyecto
            clave = p['id'] + '/' + tipo
            seq = max((t['replySeq'] or 0 for t in ts), default=0)
            nuevas = sum((t['replySeq'] or 0) > leidos.get(clave, 0) for t in ts)
            curso = next((t for t in reversed(ts) if t['status'] == 'awaiting_approval'), None) or next((t for t in reversed(ts) if t['status'] not in FINALES), None)
            u = max(ts, key=lambda t: max(t['sentSeq'] or 0, t['replySeq'] or 0), default=None)
            hora = 0
            pasos = curso and curso.get('steps')
            if curso: vista = ia(curso['agent']) + ': ' + (f'paso {pasos[0]} de {pasos[1]}' if pasos and curso['status'] == 'running' else TAREA[curso['status']].lower()) + ('' if curso['status'] == 'awaiting_approval' else '…'); hora = curso['created']
            elif u and u['reply']: vista = ia(u['agent']) + ': ' + re.sub(r'\*\*|`', '', u['reply']); hora = respondidas.get(u['id'], u['created'])
            elif u: vista = ('Tú: ' if u['sender'] not in IAS else ia(u['sender']) + ': ') + contenido(u); hora = u['created']
            else: vista = 'Sin mensajes todavía'
            r.append(dict(clave=clave, proyecto=p['id'], tipo=tipo, titulo=nombre(p['id']) if tipo == 'both' else ia(tipo), sub='' if tipo == 'both' or p['id'] == 'General' else nombre(p['id']),
                          vista=' '.join(vista.split())[:160], hora=hora, reloj=corta(hora), nuevas=nuevas, seq=seq, espera=bool(curso and curso['status'] == 'awaiting_approval'), activo=bool(curso)))
    r.sort(key=lambda c: -c['hora'])
    return r


def viva(a): return a['status'] == 'pending' and a['expires'] > time.time()


def resultado(a):
    if viva(a): return 'Pendiente de tu decisión'
    if a['status'] in ('expired', 'pending'): return 'Caducó. No se ejecutó'
    if a['status'] == 'rejected': return 'Rechazada. No se ejecutó'
    return dict(done='Autorizada y hecha', failed='Autorizada, pero falló').get(a['result'], 'Autorizada')


def permiso(a):
    d = a['detail']
    return dict(id=a['id'], quien=a['agent'], proyecto=nombre(a['project']), resumen=d['summary'], efecto=d['effect'], carpeta=d['cwd'], ordenes=d['commands'], recortado=d['truncated'],
                archivos=[dict(ruta=f['path'], cambio=dict(create='Crear', modify='Modificar', delete='Borrar').get(f['change'], f['change']), diff=f['diff']) for f in d['files']],
                caduca=a['expires'], viva=viva(a), resultado=resultado(a), bien=a['result'] == 'done' or a['status'] == 'submitted' and not a['result'])


def cambios(t):
    """Botón de la respuesta: cuántos archivos cambió ese turno y si ya se deshizo."""
    c = t.get('changes')
    return dict(tarea=t['id'], hecho=c['undone'], texto=('Deshecho · ' if c['undone'] else 'Ver cambios · ') + (f"{c['files']} archivos" if c['files'] != 1 else '1 archivo')) if c else None


def adjuntos(l, carpeta):
    r = []
    for f in l:
        mini = carpeta / f['id'] / '0.jpg'
        r.append(dict(id=f['id'], nombre=f['name'], tipo=f['kind'], mime=f['mime'], tamano=tamano(f['size']), mini='file://' + str(mini) if f['kind'] in ('image', 'video') and mini.exists() else ''))
    return r


def rico(t):
    """Negritas, código, títulos y viñetas de una respuesta. Todo lo demás se escapa: sin HTML, imágenes ni enlaces."""
    r = []
    for l in html.escape(t).split('\n'):
        trozos = re.split(r'(`[^`]+`)', re.sub(r'^(\s*)[-*] ', r'\1• ', l))
        l = ''.join(f'<span style="font-family:monospace;color:#ffb3bf">{x[1:-1]}</span>' if len(x) > 2 and x[0] == x[-1] == '`' else re.sub(r'\*\*(\S(?:.*?\S)?)\*\*', r'<b>\1</b>', x) for x in trozos)
        m = re.match(r'#{1,6} (.+)', l)
        r.append(f'<b>{m[1]}</b>' if m else l)
    return '<span style="white-space:pre-wrap">' + '<br>'.join(r) + '</span>'


def mensajes(est, ts, tipo, respondidas, carpeta):
    """Filas del chat, en el orden en que ocurrieron; lo que está en marcha, al final."""
    filas, vistos, permisos = [], set(), {}
    for a in est['approvals']: permisos.setdefault(a['task'], []).append(a)
    for t in ts:
        hora, fin = t['created'], respondidas.get(t['id'], 0)
        mismos = [o for o in ts if o['message'] == t['message']]
        if t['message'] not in vistos:
            vistos.add(t['message'])
            a = 'both' if len(mismos) > 1 else t['agent']
            llego = all(o['reply'] or o['status'] in ('running', 'completed', 'awaiting_approval') for o in mismos)
            de = t['sender'] if t['sender'] in IAS else ''
            filas.append((t['sentSeq'] or 0, dict(id=t['id'], clase='envio', quien=de, texto=t['text'], hora=hora, marcas='' if de else '✓✓' if llego else '✓',
                                                  nota='Entregó una tarea a ' + ia(a) if de else '' if a == tipo else 'Solo para ' + ia(a), adjuntos=adjuntos(t['attachments'], carpeta))))
        for a in permisos.get(t['id'], []):
            if not viva(a): filas.append((a['seq'] or 0, dict(id=a['id'], clase='permiso', quien=t['agent'], hora=a['decided'] or hora, permiso=permiso(a))))
        mal = t['status'] in FINALES and t['status'] != 'completed'
        if t['reply']: filas.append((t['replySeq'] or 0, dict(id=t['id'] + '/r', clase='respuesta', quien=t['agent'], texto=t['reply'], hora=fin, nota=TAREA[t['status']] if mal else '', adjuntos=adjuntos(t.get('captures', []), carpeta), cambios=cambios(t))))
        elif t.get('changes'): filas.append((t['sentSeq'] or 0, dict(id=t['id'] + '/r', clase='respuesta', quien=t['agent'], texto='Terminó sin mensaje.' if not mal else (t['progress'] or TAREA[t['status']]), hora=hora, nota=TAREA[t['status']] if mal else '', cambios=cambios(t))))
        elif mal: filas.append((t['sentSeq'] or 0, dict(id=t['id'] + '/r', clase='fallo', quien=t['agent'], texto=TAREA[t['status']] + '. ' + (t['progress'] or ''), hora=hora)))
    filas = [f for _, f in sorted(filas, key=lambda f: f[0])]
    for t in ts:
        if t['status'] in FINALES: continue
        vivos = [a for a in permisos.get(t['id'], []) if viva(a)]
        if not vivos: filas.append(dict(id=t['id'] + '/c', clase='curso', quien=t['agent'], texto=(re.sub('^(Codex|Claude|Antigravity|Rory) ', '', t['progress'] or '').capitalize() if t['status'] == 'running' and t['progress'] else TAREA[t['status']]) + '…', tarea=t['id'], hora=0,
                                     barra=t['status'] in ('starting', 'running'), desde=t.get('started') or 0, pasos=list(t.get('steps') or [])))
        filas += [dict(id=a['id'], clase='permiso', quien=t['agent'], tarea=t['id'], hora=0, permiso=permiso(a)) for a in vivos]
    r, ayer, autor = [], '', None
    for f in filas:
        f = dict(dict(texto='', nota='', marcas='', adjuntos=[], permiso=None, cambios=None, tarea='', barra=False, desde=0, pasos=[]), **f)
        if f['hora'] and dia(f['hora']) != ayer:
            ayer, autor = dia(f['hora']), None
            r.append(dict(id='dia/' + ayer, clase='dia', quien='', texto=ayer, reloj='', nota='', marcas='', adjuntos=[], permiso=None, cambios=None, tarea='', rico='', primera=True, barra=False, desde=0, pasos=[]))
        f['rico'] = rico(f['texto']) if f['clase'] == 'respuesta' else ''
        f.update(primera=f['quien'] != autor, reloj=reloj(f.pop('hora')))
        autor = f['quien']
        r.append(f)
    return r


# ---- preferencias ----

class Ajustes:
    """Proyectos, chats leídos, borradores e IA que se dejaron encendidas. Nunca guarda claves."""
    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self.d = dict(proyectos=[], leidos={}, borradores={}, encendidas=[], telefono='', nombre=os.uname().nodename, puerto=8743, debate_mensajes=6, debate_segundos=180,
                      purga_copias_dias=30, purga_archivos_dias=90, purga_copias_mb=2048, purga_archivos_mb=1536)
        try: self.d.update(json.loads(self.ruta.read_text()))
        except (OSError, ValueError): pass
        self.nuevo = not self.ruta.exists()

    def guardar(self):
        t = self.ruta.with_suffix('.tmp')
        t.write_text(json.dumps(self.d, ensure_ascii=False, indent=1))
        t.chmod(0o600)
        os.replace(t, self.ruta)
