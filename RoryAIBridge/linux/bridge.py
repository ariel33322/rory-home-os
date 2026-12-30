"""Rory AI Bridge 1. HTTPS en primer plano, sin privilegios."""
import argparse, fcntl, hashlib, ipaddress, json, os, re, shutil, ssl, subprocess, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
import agents
import context as sheets
import copies
import files
import monitor
import native
import talks
from store import Store,Error,check,AGENTS,ACTIVE,NAMES

MAX_DEBATE_TURNS=6        # mensajes de un debate sin acuerdo antes de congelarlo (el equipo propuso 6 o 9)
MAX_DEBATE_SECONDS=180    # y segundos desde que empezó

DOUBT='No se pudo confirmar que solo se use la cuota incluida'      # la ventana de la PC lo reconoce

def pc_controls(data):
    sink='@DEFAULT_AUDIO_SINK@'
    light=('brightnessctl','-c','backlight')
    def run(*args):
        return subprocess.check_output(args,timeout=2,stderr=subprocess.DEVNULL,
                                       text=True,env=dict(os.environ,LC_ALL='C')).strip()
    if data is not None:
        check(data and data.keys() <= {'volume','brightness','muted'})
        for key,value in data.items():
            if key=='muted': check(type(value) is bool)
            else: check(type(value) is int and (5 if key=='brightness' else 0)<=value<=100)
        try:
            if 'volume' in data: run('wpctl','set-volume',sink,str(data['volume'])+'%')
            if 'muted' in data: run('wpctl','set-mute',sink,str(int(data['muted'])))
            if 'brightness' in data: run(*light,'set',str(data['brightness'])+'%')
        except (OSError,subprocess.SubprocessError):
            raise Error(503,'No se pudieron aplicar todos los ajustes. Vuelve a consultar los niveles.') from None
        return {'ok':True}
    result={}
    try:
        audio=run('wpctl','get-volume',sink)
        result.update(volume=round(float(audio.split()[1])*100),muted='[MUTED]' in audio)
    except (OSError,subprocess.SubprocessError,ValueError,IndexError): pass
    try:
        result['brightness']=round(100*int(run(*light,'get'))/int(run(*light,'max')))
    except (OSError,subprocess.SubprocessError,ValueError,ZeroDivisionError): pass
    return result

class Bridge:
    def __init__(self,store,root):
        self.s=store
        self.root=root
        self.cv=threading.Condition()
        self.uploads=threading.BoundedSemaphore(2)
        store.files=root/'files'
        store.copies=root/'copias'
        self.monitor=monitor.Monitor()
        self.talks=talks.Talks()
        self._rory_wake=False
        self.talks.on_change=self._wake_rory
        self.touched={}      # lo que otra IA cambió mientras había más trabajando: {ruta: (tarea, cuándo)}

    def _wake_rory(self):
        with self.cv:
            self._rory_wake=True
            self.cv.notify_all()

    def owner(self,headers):
        with self.cv: return self.s.auth(headers.get('X-Rory-PC',''),headers.get('Authorization',''))

    def upload(self,url,headers,stream,owner=None):
        """El cuerpo es el archivo. Se recibe y convierte sin retener el candado de la cola."""
        owner=owner or self.owner(headers)
        q={k:v[0] for k,v in parse_qs(urlsplit(url).query).items()}
        key,name=q.get('id',''),files.clean(q.get('name',''))
        mime=headers.get('Content-Type','').split(';')[0].strip().lower()
        mime=files.AUDIO.get(Path(name).suffix.lower(),mime)
        size=int(headers.get('Content-Length','0'))
        check(files.ID.fullmatch(key) and not headers.get('Transfer-Encoding'))
        check(0<size<=files.LIMIT,400,'El archivo supera los 100 MB' if size>0 else 'El archivo está vacío')
        with self.cv: old=self.s.one('SELECT owner,size FROM files WHERE id=?',key)
        if old:
            left=size      # se consume el cuerpo repetido para que el teléfono llegue a leer la respuesta
            while left and (block:=stream.read(min(left,1<<16))): left-=len(block)
            check(old==dict(owner=owner,size=size),409,'ID reutilizado')
        else:
            check(self.uploads.acquire(timeout=20),429,'La PC está recibiendo otros archivos')
            try: kind=files.receive(self.s.files,key,name,mime,size,stream)
            except files.Unsupported as e: raise Error(400,str(e)) from None
            finally: self.uploads.release()
            with self.cv,self.s.db:
                self.s.sql('INSERT OR IGNORE INTO files VALUES (?,?,?,?,?,?,?)',(key,owner,name,mime,kind,size,int(time.time())))
        with self.cv: return {k:self.s.file(owner,key)[k] for k in ('id','name','mime','kind','size')}

    def download(self,url,headers):
        owner=self.owner(headers)
        uri=urlsplit(url)
        key=uri.path.removeprefix('/v1/files/')
        check(files.ID.fullmatch(key),404,'Archivo desconocido')
        with self.cv: row=self.s.file(owner,key)
        if parse_qs(uri.query).get('preview')==['1']:
            found=files.images(self.s.files,key)
            check(found,404,'Sin vista previa')
            return found[0],'image/jpeg'
        return self.s.files/key/'original',row['mime'] or 'application/octet-stream'

    def hands(self,owner):
        """Si Rory puede hacer encargos en la PC desde su apartado: lo decide el proyecto General, el de los chats sin proyecto. En el nivel 1 solo conversa."""
        with self.cv: return 'General' in self.s.projects(owner) and 'General' in self.s.args.work and self.s.level('General')>=2

    def rory(self,method,url,headers,d):
        """Las conversaciones de Rory. Sin retener el candado de la cola: su núcleo puede tardar."""
        hands=self.hands(self.owner(headers))
        uri=urlsplit(url)
        what=uri.path.removeprefix('/v1/rory').lstrip('/')
        if method=='GET': return self.talks.get(what,{k:v[0] for k,v in parse_qs(uri.query).items()},hands)
        return self.talks.post(what,d,hands)

    def dispatch(self,method,url,headers,d):
        s=self.s
        uri=urlsplit(url)
        path=uri.path
        check(isinstance(d,dict))
        if path=='/v1/controls' and method in ('GET','POST'):
            self.owner(headers)
            return pc_controls(d if method=='POST' else None)
        if path=='/v1/monitor' and method=='GET':
            self.owner(headers)
            return self.monitor.view()      # sin candado: no toca la cola
        if path=='/v1/rory' or path.startswith('/v1/rory/'): return self.rory(method,url,headers,d)
        with self.cv:
            with s.db:
                if path=='/v1/pair' and method=='POST':
                    return s.pair(d)
                owner=s.auth(headers.get('X-Rory-PC',''),headers.get('Authorization',''))
            if path=='/v1/state' and method=='GET':
                q=parse_qs(uri.query)
                after=int(q.get('after',['0'])[0])
                wait=int(q.get('wait',['0'])[0])
                inline=q.get('captures',['0'])[0]=='1'
                check(0<=wait<=25 and 0<=after<2**63)
                end=time.monotonic()+wait
                version=s.version
                while True:
                    with s.db:
                        s.expire()
                        result=s.state(owner,after,inline=inline)
                    remaining=end-time.monotonic()
                    if result['events'] or remaining<=0 or s.stopping or s.version!=version: return result
                    self.cv.wait(remaining)
            if path=='/v1/context' and method=='GET':
                with s.db: return s.view_sheet(owner,parse_qs(uri.query).get('conversation',[''])[0])
            if path=='/v1/changes' and method=='GET':
                with s.db: return s.view_changes(owner,parse_qs(uri.query).get('id',[''])[0])
            check(method=='POST',404,'Ruta desconocida')
            with s.db:
                if path=='/v1/tasks': result=s.create(owner,d)
                elif path=='/v1/decisions': result=s.decide(owner,d)
                elif path=='/v1/context': result=s.change_sheet(owner,d)
                elif path=='/v1/stop': result=s.stop_task(owner,d)
                elif path=='/v1/undo': result=s.undo(owner,d)
                elif path=='/v1/projects': result=s.start_project(owner,d)
                elif path=='/v1/members': result=s.set_members(owner,d)
                elif path=='/v1/delete': result=s.delete_chat(owner,d)
                elif path=='/v1/revoke': result=s.revoke(owner)
                else: raise Error(404,'Ruta desconocida')
            self.cv.notify_all()
            return result

    def pc(self,action,*args):
        """Una operación de la persona ante la PC, con las mismas reglas y la misma cola que el teléfono."""
        with self.cv:
            with self.s.db,self.s.pc_acts(): result=getattr(self.s,action)(*args)
            if action not in ('state','people','me','replied','view_sheet','view_changes','stamp','usage'): self.cv.notify_all()
            return result

    def shots(self,a):
        """Recoge imágenes y audios del turno sin retener el candado."""
        out,found=self.root/'salida'/a,[]
        for f in sorted(out.iterdir())[:native.SHOTS] if out.is_dir() else ():
            name,size=files.clean(f.name[3:]),f.lstat().st_size
            ext=f.suffix.lower()
            if f.is_symlink() or not f.is_file() or not 0<size<=native.media_limit(ext): continue
            key,mime=str(uuid.uuid4()),{'.png':'image/png','.webp':'image/webp'}.get(f.suffix.lower(),'image/jpeg')
            mime=files.AUDIO.get(ext,mime)
            try:
                with f.open('rb') as data: files.receive(self.s.files,key,name,mime,size,data)
            except (files.Unsupported,OSError): continue
            found.append((key,name,mime,size))
        self.clear_shots(a)
        return found

    def clear_shots(self,a):
        shutil.rmtree(self.root/'salida'/a,ignore_errors=True)
        (self.root/'salida'/a).mkdir(mode=0o700,parents=True,exist_ok=True)

    def rest(self,a,exc):
        """Aparta a una IA que falló y dice cuándo vuelve."""
        s=self.s
        s.ready[a]=False
        s.reasons[a]='Sin resultado confirmado. Pausada hasta reiniciar el puente'
        if isinstance(exc,agents.Exhausted):
            s.pause(a,exc.until)
            s.set_quota(a,dict(percent=0,reset=exc.until or s.resume.get(a),text='0 % disponible',updated=int(time.time())))
            return 'failed'
        if isinstance(exc,agents.QuotaError):
            s.reasons[a]=DOUBT+'. Pausada hasta que la confirmes de nuevo'
        elif isinstance(exc,(agents.Transient,TimeoutError)):
            s.reasons[a]='Falló la respuesta. Vuelve a estar disponible en un minuto'
            s.resume[a]=time.time()+60
        return 'uncertain'

    def write_sheet(self,job):
        """Un turno de la IA para poner al día la ficha. Si falla, queda la anterior."""
        s,a=self.s,job['agent']
        def stop():
            with self.cv: return s.stopping or not s.ready.get(a)
        try:
            home=self.root/'codex'
            cwd=self.root/'projects'/job['project']
            cwd.mkdir(mode=0o700,parents=True,exist_ok=True)
            if cwd.resolve()!=cwd or not agents.available(a,home) or stop(): raise RuntimeError
            answer=agents.run(a,job['prompt'],cwd,home,max(s.args.timeout,240),lambda *x:None,stop,rules=sheets.RULES)
            with self.cv,s.db: s.keep_sheet(job,answer)
        except Exception as exc:
            with self.cv,s.db:
                if not stop() and not isinstance(exc,ValueError): self.rest(a,exc)
                s.sql('UPDATE sheets SET error=? WHERE id=?',('No se pudo actualizar. Se conserva lo anterior',job['id']))
        finally:
            with self.cv:
                s.writing=None
                s.running.pop(job['id'],None)
                self.cv.notify_all()

    def workers(self):
        """Un turno por IA: cada una atiende lo suyo sin esperar a que las demás terminen."""
        return [threading.Thread(target=self.worker,args=(a,)) for a in AGENTS]+[threading.Thread(target=self.watch)]

    def watch(self):
        """Guarda en memoria la última hora de temperaturas y vigila avisos/respuestas de Rory."""
        next_temp=0
        next_rory=0
        while True:
            now=time.monotonic()
            with self.cv:
                if self.s.stopping: return
                if self._rory_wake:
                    self._rory_wake=False
                    next_rory=0
                left=min(next_temp,next_rory)-now
                if left>0:
                    self.cv.wait(left)
                    continue
            now=time.monotonic()
            if now>=next_temp:
                try: self.monitor.sample()
                except Exception: pass      # un sensor raro no debe afectar al puente
                next_temp=now+monitor.EVERY
            if now>=next_rory:
                news=self.talks.check_news()
                with self.cv:
                    if news!=self.s.hers: self.s.hers=news; self.s.version+=1; self.cv.notify_all()
                next_rory=now+(3 if self.talks.has_pending() else monitor.EVERY)

    def claim(self,t,places,stop,hint):
        """Espera a que nadie más esté cambiando esos proyectos y los aparta hasta el final del turno."""
        s,told=self.s,False
        with self.cv:
            mine=s.claims.setdefault(t['id'],[])
            places=[p for p in places if not any(p.is_relative_to(m) for m in mine)]
            try:
                while places:
                    if stop(): raise RuntimeError
                    held=s.holders(t['id'],places)
                    if not held: mine+=places; return
                    who=NAMES[s.running.get(held[0],t['agent'])]
                    if hint: raise native.Busy(who+" está cambiando ese proyecto. Para leer o probar usa mirar 'orden', que no espera. Si tu orden cambia algo, repítela tal cual y esperará su turno")
                    s.waiting[t['id']]=places
                    if s.stuck(t['id']): raise native.Busy(who+' está cambiando ese proyecto y espera por el tuyo. No lo cambies ahora: termina lo demás y di qué quedó pendiente')
                    if not told:
                        told=True
                        with s.db: s.event(t,'progress',f'Espera a que {who} termine de cambiar {places[0].name}',t['agent'])
                        self.cv.notify_all()
                    self.cv.wait(1)
            finally: s.waiting.pop(t['id'],None)

    def worker(self,who=None):
        """Una tarea a la vez por IA. Sin who atiende a todo el equipo, de una en una."""
        s=self.s
        while True:
            with self.cv:
                if s.stopping: return
                with s.db: t=s.reserve(who)
                if not t:
                    with s.db: job=s.reserve_sheet(who)
                    if not job:
                        if who in (None,AGENTS[0]) and not s.running and s.purged+21600<=int(time.time()):
                            with s.db: s.purge()
                            self.cv.notify_all()
                        self.cv.wait(.5)
                        continue
                self.cv.notify_all()
            if t: self.attend(t)
            else: self.write_sheet(job)

    def attend(self,t):
        """Un turno entero de una IA, de la preparación a la respuesta."""
        s,a=self.s,t['agent']
        rory=a=='rory'
        began=time.monotonic()
        copy=None
        warned,hinted={},[]
        def stop():
            with self.cv: return s.stopping or (s.task(t['id']) or {}).get('status') not in ACTIVE
        def emit(kind,msg):
            with self.cv,s.db:
                if kind=='quota':
                    s.set_quota(a,msg)
                    self.cv.notify_all()
                    return
                if stop(): raise RuntimeError
                if kind=='steps':
                    s.steps[t['id']]=msg
                    s.event(t,'progress',f'{NAMES[a]} va por el paso {msg[0]} de {msg[1]}'+(': '+msg[2] if msg[2] else ''),a)
                elif kind=='running': s.change(t,kind,msg,a)
                else: s.event(t,kind,msg,a)
                self.cv.notify_all()
        def allowed(detail):
            """Espera la decisión sobre una acción concreta. Sin respuesta en diez minutos, la tarea se cierra."""
            with self.cv:
                if stop(): raise RuntimeError
                if native.free(detail,s.level(t['project']),s.said(t),cwd):
                    did='Cambió sin preguntar: '+', '.join(f['path'] for f in detail['files']) if detail['files'] else 'Hizo sin preguntar: '+detail['commands'][0]
                    with s.db: s.event(t,'progress',did[:500],a)
                    self.cv.notify_all()
                    return True
                with s.db: key=s.ask_native(t,detail)
                self.cv.notify_all()
                while True:
                    with s.db: s.expire()
                    status=s.one('SELECT status FROM approvals WHERE id=?',key)
                    if not status or status['status']=='expired' or stop(): raise RuntimeError
                    if status['status']!='pending': return status['status']=='submitted'
                    self.cv.wait(1)
        def save(detail,places):
            """Copia lo que va a cambiar. Sin candado: un proyecto grande tarda."""
            nonlocal copy
            copy=copy or copies.Copy(self.root/'copias'/t['id'])
            if detail['kind']=='files' and not any('\\u' in f['path'] for f in detail['files']):
                try:
                    for p in native.targets(detail,cwd): copy.keep(p)
                except OSError: raise native.Busy('Armidel no pudo guardar la copia previa, así que no se hizo. Dilo en tu respuesta') from None
                return
            missing=sum(copy.scan(p) for p in places)
            if missing: emit('progress',f'{missing} archivos demasiado grandes o numerosos quedaron sin copia previa')
        def ask(detail):
            if stop(): raise RuntimeError
            if rory or native.harmless(detail): return allowed(detail)
            places=native.places(detail,cwd)
            hint=detail['kind']=='command' and a!='codex' and not hinted
            try: self.claim(t,places,stop,hint)
            except native.Busy:
                if hint: hinted.append(1)
                raise
            if detail['kind']=='files' and a!='codex':      # Codex comprueba él mismo que su parche encaje
                for p in map(str,native.targets(detail,cwd)):
                    other,when=self.touched.get(p,(t['id'],0))
                    if other!=t['id'] and when>warned.get(p,began):
                        warned[p]=time.monotonic()
                        raise native.Busy('Otra IA cambió '+os.path.basename(p)+' mientras trabajabas. Vuelve a leerlo y repite el cambio sobre lo que hay ahora')
            if not allowed(detail): return False
            save(detail,places)
            if stop(): raise RuntimeError
            return True
        def settle():
            """Con la IA ya cerrada: anota lo que cambió y deja libre el proyecto."""
            nonlocal copy
            mine,copy,found=copy,None,[]
            try:
                if mine: found=mine.close()
            except OSError: pass      # la copia se queda en su carpeta
            with self.cv,s.db:
                if found and s.task(t['id']): s.record(t,found)
                s.claims.pop(t['id'],None)
                if len(s.running)>1: self.touched.update({f[0]:(t['id'],time.monotonic()) for f in found})
                else: self.touched.clear()
                self.cv.notify_all()
        ask.all=lambda: s.level(t['project'])<=1
        ask.whole=lambda: s.level(t['project'])<5      # sin revisión previa no hace falta que quepa en el teléfono
        try:
            home=self.root/'codex'
            with self.cv:
                role=t['role']=s.role(t)
                if role: t['prompt'],cwd=s.work_prompt(t,role),s.args.paths[t['project']]
                else: cwd=self.root/'projects'/t['project']
                if not role: t['prompt']=s.talk_prompt(t)
            if not role: cwd.mkdir(mode=0o700,parents=True,exist_ok=True)
            if cwd.resolve()!=cwd or not agents.available(a,home) or stop(): raise RuntimeError
            if role and not rory:
                t['prompt']=sheets.project_map(self.root/'mapa.sqlite',cwd,t['prompt'])
            with self.cv: images,team,talk=s.images(t['id']),s.team(t),s.debate_rules(t)
            extra=dict(images=images) if images else {}
            more=talk or (native.REVIEW if role=='review' else team)
            if role: extra.update(role=role,ask=ask)
            if role or more: extra['rules']=(native.rules(a,s.level(t['project'])) if role else agents.RULES)+('\n'+more if more else '')
            if rory:
                with self.cv: extra['originals']=[(s.files/f['id']/'original',f['name'],f['mime']) for f in s.attachments(t['id'])]
            if role=='work' and not rory: self.clear_shots(a)      # nada de un turno anterior
            # Los turnos de proyecto terminan al responder o al cancelarlos.
            seconds=float('inf') if role else s.args.timeout
            answer=agents.run(a,t['prompt'],cwd,home,seconds,emit,stop,**extra)
            settle()
            if role: answer=native.without_steps(answer) or answer
            found=self.shots(a) if role=='work' and s.files and not rory else []
            with self.cv,s.db:
                if stop():
                    for f in found: shutil.rmtree(s.files/f[0],ignore_errors=True)
                else:
                    s.send(t,found)
                    with s.pc_acts(): s.finish(t,answer)      # la tarea ya se admitió; un traspaso sigue en su proyecto
        except Exception as exc:
            settle()
            with self.cv,s.db:
                if stop() and not s.stopping and not isinstance(exc,agents.QuotaError): return      # la cerró la persona o caducó: la IA no tiene la culpa
                kind=self.rest(a,exc)
                if s.task(t['id'])['status'] in ACTIVE:
                    s.change(t,kind,s.reasons[a])
                    s.broken(t)
        finally:
            with self.cv:
                s.running.pop(t['id'],None); s.steps.pop(t['id'],None)
                self.cv.notify_all()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def handle_one_request(self):
        try: super().handle_one_request()
        except (OSError,TimeoutError): self.close_connection=True
    def respond(self,status,d):
        body=json.dumps(d,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def send_error(self,code,*args):
        self.respond(code,dict(error='invalid',message='HTTP inválido'))
    def send_file(self,path,mime):
        with path.open('rb') as f:
            self.send_response(200)
            self.send_header('Content-Type',mime)
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(os.fstat(f.fileno()).st_size))
            self.end_headers()
            while block:=f.read(1<<16): self.wfile.write(block)
    def handle_api(self):
        try:
            data={}
            path=urlsplit(self.path).path
            if path in (('/v1/rory/files',) if self.command=='POST' else ('/v1/rory/image','/v1/rory/voice')):
                b=self.server.bridge
                self.close_connection=True
                b.owner(self.headers)
                q={k:v[0] for k,v in parse_qs(urlsplit(self.path).query).items()}
                if self.command=='POST': return self.respond(200,b.talks.upload(q,self.headers,self.rfile))
                return self.send_file(*(b.talks.voice(q) if path=='/v1/rory/voice' else b.talks.image(q)))
            if self.path.startswith('/v1/files'):
                b=self.server.bridge
                if self.command=='POST':
                    self.close_connection=True      # un cuerpo rechazado a medias no debe leerse como otra petición
                    return self.respond(200,b.upload(self.path,self.headers,self.rfile))
                return self.send_file(*b.download(self.path,self.headers))
            if self.command=='POST':
                n=int(self.headers.get('Content-Length','0'))
                limit=4*1024*1024 if self.path in ('/v1/tasks','/v1/rory/send') else 32768
                check(0<n<=limit and not self.headers.get('Transfer-Encoding'))
                check(self.headers.get_content_type()=='application/json')
                data=json.loads(self.rfile.read(n).decode())
                json.dumps(data,ensure_ascii=False).encode()
            result=self.server.bridge.dispatch(self.command,self.path,self.headers,data)
        except Error as e: self.respond(e.status,dict(error=e.code,message=e.message))
        except (ValueError,TypeError,RecursionError,OverflowError):
            self.send_error(400)
        except Exception:
            self.respond(503,dict(error='unavailable',message='Fallo local'))
        else: self.respond(200,result)
    do_GET=do_POST=handle_api

class Server(ThreadingHTTPServer):
    def __init__(self,address,bridge,context):
        self.bridge=bridge
        self.context=context
        self.slots=threading.BoundedSemaphore(32)
        super().__init__(address,Handler)
    def process_request(self,request,address):
        if not self.slots.acquire(False):
            request.close()
            return
        super().process_request(request,address)
    def process_request_thread(self,request,address):
        try:
            if not private(request.getpeername()[0]): return
            request.settimeout(8)
            with self.context.wrap_socket(request,server_side=True) as tls:
                self.finish_request(tls,address)
        except OSError: pass
        finally:
            request.close()
            self.slots.release()

def tls(root):
    cert,key=root/'cert.pem',root/'key.pem'
    if not cert.exists() and not key.exists():
        subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
            '-nodes','-keyout',key,'-out',cert,'-days','365','-subj','/CN=RoryAI'],check=True,stderr=-1)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert,key)
    return ctx,hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()

def private(ip):
    return any(ipaddress.IPv4Address(ip) in ipaddress.ip_network(n)
               for n in ('127.0.0.0/8','10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))

def usable(path):
    folder=Path(path)
    return folder.is_absolute() and folder.is_dir() and folder.resolve()==folder and folder!=Path('/')

def options(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('operation',choices=['serve','devices','revoke','audit','grant'])
    parser.add_argument('--device')
    parser.add_argument('--name',default=os.uname().nodename)
    parser.add_argument('--bind',default='127.0.0.1')
    parser.add_argument('--port',default=8743,type=int)
    parser.add_argument('--pair',action='store_true')
    parser.add_argument('--project',action='append')
    parser.add_argument('--work',action='append',default=[],help='proyecto con carpeta donde las IA pueden trabajar, con permiso para cada acción')
    parser.add_argument('--agent',action='append',choices=AGENTS,default=[])
    for key,n in dict(turns=2,handoffs=1,hour=0,day=0,timeout=120).items():
        parser.add_argument('--'+key,type=int,default=n)
    # Debate entre IA: mensajes sin acuerdo antes de congelar, y segundos. La ventana los toma de ajustes.json.
    parser.add_argument('--debate-turns',type=int,default=MAX_DEBATE_TURNS)
    parser.add_argument('--debate-seconds',type=int,default=MAX_DEBATE_SECONDS)
    # Purga automática de copias y adjuntos (0 desactiva ese tope).
    parser.add_argument('--copy-days',type=int,default=30)
    parser.add_argument('--file-days',type=int,default=90)
    parser.add_argument('--copy-mb',type=int,default=2048)
    parser.add_argument('--file-mb',type=int,default=1536)
    a=parser.parse_args(argv)
    if a.operation=='grant' and not a.project: parser.error('Indica --project')
    a.project=a.project or ['demo']
    a.paths={}
    names=[]
    for spec in a.project:
        name,sep,path=spec.partition('=')
        if name in names: parser.error('Proyecto duplicado')
        names.append(name)
        if sep:
            if not usable(path): parser.error('Usa la ruta absoluta real de la carpeta de prueba')
            a.paths[name]=Path(path)
    a.project=names
    a.work=set(a.work)
    a.level={}      # nivel de permisos de cada proyecto, de 1 a 5; se elige en la ventana de la PC
    if not all(p in a.paths and native.allowed(a.paths[p]) for p in a.work): parser.error('--work necesita la carpeta de un proyecto dentro de tu carpeta personal')
    if len(a.project)>40: parser.error('Máximo 40 proyectos')
    if not all(re.fullmatch('[a-zA-Z0-9_-]{1,48}',p) for p in a.project): parser.error('Proyecto inválido')
    if not a.name.isprintable() or len(a.name)>60: parser.error('Nombre inválido')
    if not (1<=a.turns<=100 and 0<=a.handoffs<=100 and 0<=a.hour<=1000 and 0<=a.day<=1000 and (not a.day or a.hour<=a.day) and 5<=a.timeout<=600 and 2<=a.debate_turns<=30 and 30<=a.debate_seconds<=3600):
        parser.error('Límites inválidos')
    if not private(a.bind):
        parser.error('Solo IPv4 local privada')
    if not 1024<=a.port<=65535: parser.error('Puerto inválido')
    return a

def eligible(a,home):
    result=dict.fromkeys(AGENTS,False)
    for agent in dict.fromkeys(a.agent):
        if not sys.stdin.isatty() or not sys.stdout.isatty(): continue
        if not agents.available(agent,home):
            print(agent, 'sin sesión de suscripción verificada')
            continue
        if agent=='rory': result[agent]=True; continue      # sin suscripción: usa el cerebro que ya tenga configurado
        print(agent, 'solo con cuota incluida. El puente no puede verificar la facturación.')
        print('Confirma en la cuenta que no hay créditos utilizables, recargas ni excesos de pago.')
        try:
            confirmed=input('Escribe SOLO CUOTA INCLUIDA si ya lo comprobaste o Enter para bloquear: ')
        except EOFError:
            break
        result[agent]=confirmed=='SOLO CUOTA INCLUIDA'
    return result

def main():
    if os.getuid()==0: sys.exit('Usa tu sesión normal')
    os.umask(0o077)
    a=options()
    root=Path.home()/'.local/state/rory-ai-bridge'
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    s=Store(root/'bridge.sqlite')
    if a.operation in ('devices','audit'):
        q='SELECT id,name,projects FROM devices' if a.operation=='devices' else 'SELECT * FROM events ORDER BY seq DESC LIMIT 100'
        for row in s.sql(q): print(json.dumps(dict(row)))
        return
    lock=(root/'lock').open('a')
    try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: sys.exit('Detén primero el puente con Ctrl+C')
    if a.operation=='revoke':
        with s.db: s.revoke(a.device)
        print('Revocado')
        return
    if a.operation=='grant':
        try:
            with s.db: r=s.grant(a.device,a.project)
        except Error as e: sys.exit(e.message)
        print(r['name'],'puede usar ahora:',', '.join(r['projects']))
        print('Inicia el puente con un --project por cada uno que quieras mostrar.')
        return
    home=root/'codex'
    home.mkdir(exist_ok=True,mode=0o700)
    context,pin=tls(root)
    bridge=Bridge(s,root)
    with Server((a.bind,a.port),bridge,context) as server:
        s.configure(a,eligible(a,home))
        url='https://'+a.bind+':'+str(a.port)
        print(url,s.pc,'Agentes habilitados y autenticados:',[k for k,v in s.ready.items() if v],flush=True)
        if a.pair:
            if not sys.stdout.isatty(): sys.exit('Mostrar QR solo en terminal interactiva')
            qr=dict(v=1,url=url,pc=s.pc,name=a.name,pin=pin,code=s.issue())
            subprocess.run(['qrencode','-t','ANSIUTF8'],input=json.dumps(qr,separators=(',',':')).encode(),check=True)
        workers=bridge.workers()
        for w in workers: w.start()
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally:
            with bridge.cv:
                s.stopping=True
                bridge.cv.notify_all()
            for w in workers: w.join()
            s.db.close()

if __name__=='__main__': main()
