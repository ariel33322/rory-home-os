"""Antigravity (agy) por su protocolo oficial, ACP. Programa oficial sin modificar, con la sesión de la persona.
De fábrica cambia archivos sin preguntar, así que se le ponen reglas propias solo para Armidel: todo se consulta."""
import base64, calendar, json, os, re, shutil, subprocess, time
from pathlib import Path
import native

SETTINGS=dict(useG1Credits=False,toolPermission='request-review',allowNonWorkspaceAccess=False,enableTerminalSandbox=False,trustedWorkspaces=[],
    permissions=dict(allow=[],deny=[],ask=[a+'(*)' for a in ('read_file','write_file','command','read_url','execute_url','download_url','mcp')]))
EXTRA="""
Eres Antigravity. No uses ayudantes, enjambres, flujos, tareas programadas ni archivos de «artefactos»: hazlo tú y contesta en el chat.
Para leer usa read_file con la ruta completa; las órdenes, en primer plano."""

class Quota(Exception):
    def __init__(self,until=None): self.until=until

def command(home):
    """agy dentro de una vista donde sus ajustes son los de Armidel. No se toca ningún archivo de la persona."""
    base=Path.home()/'.gemini'
    own=Path(home).parent/'antigravity'
    own.mkdir(exist_ok=True,mode=0o700)
    (own/'settings.json').write_text(json.dumps(SETTINGS))
    (own/'vacio.json').write_text('{}')
    real=base/'antigravity-cli/settings.json'
    real.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if not real.exists(): real.write_text('{}')
    view=['bwrap','--dev-bind','/','/','--ro-bind',str(own/'settings.json'),str(real)]
    # Fuera ganchos, servidores y complementos: podrían ejecutar cosas sin pasar por el permiso.
    for name in ('config.json','mcp_config.json','hooks.json'):
        if (base/'config'/name).is_file(): view+=['--ro-bind',str(own/'vacio.json'),str(base/'config'/name)]
    for name in ('plugins','sidecars'):
        if (base/'config'/name).is_dir(): view+=['--tmpfs',str(base/'config'/name)]
    return view

def hide(cwd):
    """Tampoco los que traiga la carpeta del proyecto."""
    return [x for n in ('.agents','.agent','_agents','.gemini') if (Path(cwd)/n).is_dir() for x in ('--tmpfs',str(Path(cwd)/n))]

def available(env,home):
    if not shutil.which('bwrap',path=env.get('PATH')): return False
    r=subprocess.run(['agy','login','--status'],cwd=home,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=12)
    return not r.returncode and 'Google OAuth' in r.stdout+r.stderr

def _window(name):
    low=(name or '').lower()
    if 'five' in low or '5h' in low or '5-hour' in low: return '5 h'
    if 'week' in low: return 'Semanal'
    return (name or '').strip()[:24]

def parse_quota(text):
    """Analiza la salida de agy usage --json. Devuelve (grupos, resumen) o (None, None) si no se entiende.
    Cada grupo es {name, left, reset, parts}; un grupo está agotado si alguna de sus ventanas llegó a 0 %."""
    rows=[l.split('\t') for l in (text or '').splitlines() if l.startswith('Gemini')]
    groups={}
    for row in rows:
        if len(row)<4: continue
        m=re.search(r'(\d+(?:\.\d+)?)%?$',row[2].strip())
        if not m: return None,None
        pct=float(m[1])
        try: when=calendar.timegm(time.strptime(row[3].strip(),'%Y-%m-%dT%H:%M:%SZ')) if row[3].strip() else None
        except ValueError: when=None
        g=groups.setdefault(row[0].strip(),[])
        g.append((_window(row[1]),pct,when))
    if not groups: return None,None
    parsed=[]
    for name,items in groups.items():
        zero=[w for _,p,w in items if p<=0]
        left=min(p for _,p,_ in items)
        reset=max((w for w in zero if w),default=None) if zero else min((w for _,_,w in items if w),default=None)
        parts=[f'{lbl}: {int(round(p))} %' if lbl else f'{int(round(p))} %' for lbl,p,_ in items]
        parsed.append(dict(name=name,left=left,exhausted=bool(zero),reset=reset,parts=parts))
    return parsed,dict(
        percent=int(round(max(g['left'] for g in parsed))),
        reset=min((g['reset'] for g in parsed if g['reset'] and not g['exhausted']),default=None) or min((g['reset'] for g in parsed if g['reset']),default=None),
        text=' · '.join((f"{g['name']}: " if len(parsed)>1 else '')+' · '.join(g['parts']) for g in parsed),
        updated=int(time.time()),
    )

def check_quota(env,home,report=None):
    """Sin cuota incluida no se envía nada. Lo que no se entienda cuenta como no confirmado.
    Si hay varios modelos Gemini y solo alguno está al 0 %, los demás siguen disponibles."""
    r=subprocess.run([*command(home),'--','agy','usage','--json'],cwd=home,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=25)
    try: raw=json.loads(r.stdout)['response']
    except (ValueError,KeyError,TypeError,AttributeError): return False
    groups,summary=parse_quota(raw)
    if not groups: return False
    if report and summary: report(summary)
    if all(g['exhausted'] for g in groups):
        times=[g['reset'] for g in groups if g['reset']]
        raise Quota(min(times) if times else None)
    return True

class Protocol:
    def __init__(self,prompt,cwd,emit,send,images,rules,role,ask,errors):
        self.prompt,self.cwd,self.emit,self.send,self.images=prompt,str(cwd),emit,send,images
        self.rules,self.role,self.ask,self.errors=rules+EXTRA,role,ask,errors
        self.waited=0
        self.session=None
        self.texts={}
        self.last=self.denied=''
        self.refused=False
        self.again=0
        self.started=False
        self.shown=None

    def step(self,text):
        found=native.steps(text) if self.role else None
        if found and found!=self.shown:
            self.shown=found
            self.emit('steps',found)

    def call(self,id,method,**params): self.send(dict(jsonrpc='2.0',id=id,method=method,params=params))
    def start(self): self.call(1,'initialize',protocolVersion=1,clientCapabilities={},clientInfo=dict(name='armidel',version='1.0'))

    def turn(self,text,images=()):
        self.texts,self.denied,self.refused={},'',False
        self.call(3,'session/prompt',sessionId=self.session,prompt=[dict(type='text',text=text)]+[dict(type='image',mimeType='image/jpeg',
            data=base64.b64encode(Path(i).read_bytes()).decode()) for i in images])

    def allowed(self,p):
        """Decide una petición. Lo dudoso se niega con su motivo; los cambios y las órdenes se enseñan enteros."""
        tool=p.get('toolCall') or {}
        name,given=tool.get('name'),tool.get('rawInput') or tool.get('args') or {}
        if p.get('sessionId')!=self.session or not self.role: return False,'En este chat no puedes usar herramientas'
        if name=='read_file':
            if native.readable(given.get('Path'),self.cwd) or self.scratch(given.get('Path')): return True,''
            return False,'Solo puedes leer archivos de los proyectos de la persona y la base del escritorio, y nunca claves'
        if name=='write_file' and self.scratch(given.get('Path')): return True,''
        if self.role!='work': return False,'En este turno solo puedes leer'
        try: d=native.antigravity(name,given,self.cwd)
        except ValueError as e: return False,str(e) or 'No permitido desde Armidel'
        except (KeyError,TypeError,AttributeError,OSError): return False,'Petición no reconocida'
        if d['truncated'] and getattr(self.ask,'whole',lambda: True)(): return False,'Demasiado largo para revisarlo. Divídelo en partes más pequeñas'
        begin=time.monotonic()
        try: yes=self.ask(d)
        except native.Busy as e: return False,str(e)
        finally: self.waited+=time.monotonic()-begin
        self.refused=self.refused or not yes
        return yes,''

    def scratch(self,path):
        """Sus propias notas de esta sesión."""
        own=Path.home()/'.gemini/antigravity-cli/brain'/str(self.session)
        return isinstance(path,str) and re.fullmatch('[0-9a-f-]{36}',str(self.session)) and Path(os.path.realpath(path)).is_relative_to(os.path.realpath(own))

    def receive(self,m):
        p=m.get('params') or {}
        method=m.get('method')
        if method=='session/request_permission':
            yes,why=self.allowed(p)
            if not yes and why: self.denied=why
            option=next((o['optionId'] for o in p.get('options') or () if o.get('kind')==('allow_once' if yes else 'reject_once')),None)
            self.send(dict(jsonrpc='2.0',id=m['id'],result=dict(outcome=dict(outcome='selected',optionId=option) if option else dict(outcome='cancelled'))))
            return
        if method and 'id' in m:
            self.send(dict(jsonrpc='2.0',id=m['id'],error=dict(code=-32601,message='Not supported')))
            return
        if method=='session/update' and p.get('sessionId')==self.session:
            u=p.get('update') or {}
            kind=u.get('sessionUpdate')
            if not self.started and kind in ('agent_message_chunk','agent_thought_chunk','tool_call'):
                self.started=True
                self.emit('running','Antigravity recibió el mensaje')
            if kind=='agent_message_chunk' and (u.get('content') or {}).get('type')=='text':
                key=u.get('messageId') or ''
                if key not in self.texts: self.emit('progress','Antigravity está respondiendo')
                self.texts[key]=self.texts.get(key,'')+u['content']['text']
                self.step(self.texts[key].rpartition('\n')[0])      # la última línea puede estar a medias
            elif kind=='tool_call':
                what={'read':'lee ','edit':'prepara un cambio en ','execute':'prepara una orden','search':'busca en internet'}.get(u.get('kind'),'trabaja')
                path=os.path.basename(str((u.get('rawInput') or {}).get('Path') or '')) if what[-1]==' ' else ''
                self.emit('progress','Antigravity '+native.visible(what+path)[:120].strip())
                self.step(next(reversed(self.texts.values()),''))
            return
        if 'error' in m:
            text=str((m['error'] or {}).get('message'))+str((m['error'] or {}).get('data') or '')
            if re.search(r'quota|limit|exhaust|credit',text,re.I): raise self.errors['quota'](None)
            raise self.errors['transient'] if m.get('id')==3 else RuntimeError
        if 'id' not in m: return
        r=m.get('result') or {}
        if m['id']==1:
            if r.get('protocolVersion')!=1: raise RuntimeError
            self.emit('progress','Antigravity se está iniciando')
            self.call(2,'session/new',cwd=self.cwd,mcpServers=[])
        elif m['id']==2:
            # Con clave de API no hay plan: eso se cobraría aparte.
            if not (((r.get('_meta') or {}).get('antigravity') or {}).get('tier') or {}).get('id'): raise self.errors['paid']
            if (r.get('modes') or {}).get('currentModeId')!='default': raise RuntimeError
            self.session=r['sessionId']
            self.turn(self.rules+'\n\n'+self.prompt,self.images)
        elif m['id']==3:
            said=[t.strip() for t in reversed(self.texts.values()) if t.strip()]
            text=next((t for t in said if native.without_steps(t)),said[0] if said else '')
            if self.refused: return text or 'No lo hice porque lo rechazaste.'
            # Una negativa corta su turno. Se le explica para que pueda terminar.
            if self.denied:
                if self.again<3:
                    self.again+=1
                    self.turn('Armidel no lo permitió: '+self.denied+'. No lo intentes de otra forma. Continúa sin eso o explica qué falta.')
                    return
                return text or 'No pude terminar: '+self.denied+'.'
            if r.get('stopReason')!='end_turn' and not text or not text: raise self.errors['transient']
            return text
