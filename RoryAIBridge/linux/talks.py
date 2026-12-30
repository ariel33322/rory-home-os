"""Las conversaciones de Rory Armidel, enteras, en el teléfono. No hay copia: se leen y se continúan en su propio núcleo,
así que lo hablado aquí y en su chat del escritorio (Super+C) es lo mismo. Contrato en shared/API.md (0.21.0 y 0.22.0)."""
import hashlib, json, os, re, subprocess, tempfile, threading, time, uuid
from collections import OrderedDict
from pathlib import Path
import files, rory
from store import Error, check

LIMIT=20*1024*1024      # lo que admite Rory por archivo
FILM=files.LIMIT        # un video puede pesar más: se reduce aquí
MODES=('hybrid','local','auto','cloud')
SHOWN=80                # mensajes que se mandan de una vez
WEIGHT=3000000          # bytes de JSON por respuesta: la app lee hasta 4 MB
KINDS={'png':'image/png','jpg':'image/jpeg','webp':'image/webp'}

def pictures(): return Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')/'rory-assistant/adjuntos'

def ask(cmd,seconds=20,line=None,**k):
    """Una orden al núcleo. Su motivo, si se niega, se enseña tal cual."""
    own=line is None
    try:
        line=line or rory.Line()
        try: r=line.call(cmd,seconds,**k)
        finally:
            if own: line.close()
    except TimeoutError: raise Error(503,'Rory está ocupada y no contestó a tiempo') from None
    except (OSError,ValueError): raise Error(503,'Rory está apagada en la PC. Enciéndela allí y vuelve a intentarlo') from None
    if r['ok']: return r.get('result')
    why=str(r.get('error') or 'Rory no pudo hacerlo')
    if why.startswith('no existe'): raise Error(404,'Esa conversación ya no existe')
    raise Error(409,why[:300])

def bring(source,name,line=None):
    """Entrega un archivo a Rory y devuelve su recibo. source: ruta que se puede leer; no se cambia."""
    own=line is None
    if own:
        try: line=rory.Line()
        except OSError: raise Error(503,'Rory está apagada en la PC. Enciéndela allí y vuelve a intentarlo') from None
    try:
        box=rory.sock().parent/'entrada'
        box.mkdir(mode=0o700,parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(suffix='.bin',prefix='tel-',dir=box)
        try:
            with os.fdopen(fd,'wb') as out,open(source,'rb') as data:
                while block:=data.read(1<<16): out.write(block)
            return ask('attach.import',170,line,path=tmp,name=name)
        finally: Path(tmp).unlink(missing_ok=True)
    finally:
        if own: line.close()

def picture(path,name,mime):
    """Rory lee PNG, JPEG y WebP. Las demás imágenes se convierten aquí. Devuelve ruta y nombre."""
    if not mime.startswith('image/') or mime in KINDS.values(): return path,name
    target=Path(str(path)+'.jpg')
    if not files.picture(path,target,2048): raise Error(400,'No se pudo abrir esa imagen')
    return target,Path(name).stem+'.jpg'

def film(path):
    """Un video grande, o de un formato que Rory no abre, se reduce aquí. Ella mira muestras y escucha las voces: no pierde nada que use."""
    path=Path(path)
    with path.open('rb') as f: head=f.read(12)
    if path.stat().st_size<=LIMIT and (head[4:8]==b'ftyp' or head[:4]==b'\x1aE\xdf\xa3'): return path
    target=Path(str(path)+'.mp4')
    try:
        r=files.tool('ffprobe','-v','error','-protocol_whitelist','file','-show_entries','format=duration','-of','csv=p=0',str(path))
        try: length=float(r.stdout)
        except ValueError: raise Error(400,'No se pudo abrir ese video') from None
        check(0<length<=600,400,'Rory admite videos de hasta 10 minutos')
        conv=files.tool('ffmpeg','-nostdin','-v','error','-protocol_whitelist','file','-i',str(path),'-map','0:V:0','-map','0:a:0?','-vf',"fps=4,scale='min(854,iw)':-2",
            '-c:v','libx264','-preset','ultrafast','-crf','30','-pix_fmt','yuv420p','-c:a','aac','-ac','1','-b:a','48k','-map_metadata','-1','-y',str(target),seconds=120)
    except (OSError,subprocess.TimeoutExpired): raise Error(400,'La PC no pudo preparar ese video. Prueba con uno más corto') from None
    check(conv.returncode==0 and target.is_file() and 0<target.stat().st_size<=LIMIT,400,'No se pudo preparar ese video. Prueba con uno más corto')
    return target

def ready(path,name,mime):
    """Lo que se le entrega a Rory por un archivo recibido: ruta y nombre."""
    return (film(path),name) if mime.startswith('video/') else picture(path,name,mime)

def news():
    """Lo último que Rory escribió por su cuenta y nadie ha leído, para avisar al teléfono. None si no hay o si está apagada."""
    try: items=ask('desk.state',5)['history']
    except (Error,KeyError,TypeError): return None
    return next((dict(id=i['id'],conversation=i['conv'],text=i['text'],time=int(i['t'])) for i in items if not i['read'] and time.time()-i['t']<43200),None)

def options():
    """Lo que se puede cambiar de Rory desde el teléfono. Sin claves ni otros ajustes."""
    s,auto,st=ask('settings.get')['settings'],ask('autonomy.get')['config'],ask('provider.status')
    return dict(mode=s['ai']['mode'],web=s.get('web',{}).get('enabled') is True,finds=bool(auto.get('allow_finds') and auto['enabled'] and auto['allow_conversation']),voice=s['voice']['spoken'],
        local=dict(name=re.sub('[.]gguf$','',str(st['local']['model'])),ok=bool(st['local']['ok'])),cloud=dict(name=st['cloud']['label'],ok=bool(st['cloud']['ok']),reason=str(st['cloud']['reason'] or '')[:160]))

def mood():
    """Su estado de ánimo real, el mismo que enseña su chat de Super+C. Solo lectura; nunca una simulación."""
    r=ask('emotion.state',5,log=1)['real']; k=r['predominant']
    return dict(state=k,label=r['state_labels'][k],intensity=round(r['intensity']),trend=r['trend'],cause=str(r['cause'] or '')[:200],since=r['since_s'],paused=bool(r['paused']),
        values=[dict(name=r['labels'][v],value=round(n)) for v,n in r['values'].items()],
        others=[dict(state=x['state'],label=x['label'],value=round(x['score'])) for x in r['states'] if x['state']!=k])

def choose(d):
    check(d and set(d)<={'mode','web','finds','voice'} and d.get('mode','local') in MODES and all(type(v) is bool for k,v in d.items() if k!='mode'))
    changes={}
    if 'mode' in d: changes['ai']=dict(mode=d['mode'])
    if 'web' in d: changes['web']=dict(enabled=d['web'])
    if 'voice' in d: changes['voice']=dict(spoken=d['voice'])
    if changes: ask('settings.set',30,changes=changes)
    if 'finds' in d: ask('autonomy.set',config=dict(allow_finds=d['finds'],**(dict(enabled=True,allow_conversation=True) if d['finds'] else {})))
    return options()

def volume(conv,text,docs,line=None,**k):
    """Un documento largo pide confirmar cuántas lecturas hará. En esta PC no cuesta nada: se acepta. Lo que saldría a la nube, nunca."""
    if not docs and not conv: return []
    found=ask('documents.destinations',170,line,conv=conv,text=text,documents=docs,**k)
    return [d['approval'] for d in found if not d['external'] and d['approval']]

def one(c): return dict(id=c['id'],title=c['title'],updated=int(c['updated']),created=int(c['created']),count=c['n'],preview=' '.join((c.get('preview') or '').split()))

def message(m):
    meta=m.get('meta') or {}
    out=dict(id=m['id'],role=m['role'],text=m['content'][:20000],time=int(m['created']),status=m['status'])
    found=[dict(id=a['sha'],name=a['name'],mime=a['mime'],kind='image',size=a['bytes'],ruta='/v1/rory/image?sha='+a['sha']) for a in meta.get('attachments') or []]
    found+=[dict(id=a['sha'],name=a['name'],mime=a['mime'],kind='image',size=a['bytes'],ruta='/v1/rory/image?sha='+a['sha'],credit=a.get('credit') or '',page=a.get('page') or '') for a in meta.get('shared') or []]
    docs=meta.get('documents') or []      # en los mensajes de la persona, sus archivos; en los de Rory, el informe de lectura
    if isinstance(docs,list): found+=[dict(id=d['sha'],name=d['name'],mime='',kind='document',size=d.get('bytes') or 0) for d in docs]
    if found: out['files']=found
    if m['role']=='user': return out
    if meta.get('error'): out['error']=str(meta['error'])[:400]
    if meta.get('via') in ('nube','local'): out['via']=meta['via']
    if meta.get('sources'): out['sources']=[dict(title=s['title'],url=s['url']) for s in meta['sources'] if s['url'].startswith(('https://','http://'))]
    docs=docs if isinstance(docs,dict) else {}
    notes=[*(docs.get('warnings') or []),*([meta['vision_note']] if meta.get('vision_note') else [])]
    if notes: out['note']=' · '.join(map(str,notes))[:400]
    p=docs.get('progress')
    if m['status']=='streaming':
        out['work']=f"{p['phase']} · {p['done']} de {docs.get('requests')}" if p else (f"Leyendo documento · 0 de {docs['requests']}" if docs.get('requests') else str(meta.get('work') or ''))
    return out

class Talks:
    def __init__(self):
        self.lock=threading.Lock()
        self.sent=OrderedDict()      # {id del envío: resultado}, para que un reintento no se duplique
        self.pending=OrderedDict()   # {id del mensaje asistente: id de conversación} pedidos desde el teléfono
        self.ready_reply=None        # última respuesta terminada desde el teléfono aún no vista en la app
        self.on_change=lambda: None

    def has_pending(self):
        with self.lock: return bool(self.pending)

    def _track(self,conv,msg):
        if not isinstance(msg,int) or msg<=0: return
        with self.lock:
            self.pending[msg]=conv
            while len(self.pending)>20: self.pending.popitem(last=False)
        self.on_change()

    def _clear_conv(self,conv,done_ids=None):
        changed=False
        with self.lock:
            for mid,cid in list(self.pending.items()):
                if cid==conv and (done_ids is None or mid in done_ids):
                    self.pending.pop(mid,None); changed=True
            if self.ready_reply and self.ready_reply['conversation']==conv:
                self.ready_reply=None; changed=True
        if changed: self.on_change()

    def check_news(self):
        """Última respuesta terminada para el teléfono o aviso por iniciativa sin leer. None si no hay."""
        with self.lock:
            waiting=list(self.pending.items())
            cached=self.ready_reply
        by_conv={}
        for mid,cid in waiting: by_conv.setdefault(cid,[]).append(mid)
        newest=cached if cached and time.time()-cached['time']<43200 else None
        for cid,mids in by_conv.items():
            try: r=ask('conv.get',5,conv=cid)
            except Error as e:
                if e.status==404:
                    with self.lock:
                        for mid in mids: self.pending.pop(mid,None)
                continue
            by_id={m['id']:m for m in r.get('messages') or []}
            for mid in mids:
                m=by_id.get(mid)
                if not m:
                    with self.lock: self.pending.pop(mid,None)
                    continue
                if m.get('status')=='streaming': continue
                with self.lock: self.pending.pop(mid,None)
                meta=m.get('meta') or {}
                st=m.get('status')
                if st=='ok':
                    body=(m.get('content') or '').strip()
                    if not body and (meta.get('shared') or meta.get('attachments')): body='Te envió una imagen'
                    if not body: continue
                    cand=dict(id=f'r{mid}',conversation=cid,text=body[:300],time=int(m.get('created') or time.time()),kind='reply')
                else:
                    why=str(meta.get('error') or ('Respuesta detenida' if st=='stopped' else 'Respuesta interrumpida' if st=='interrupted' else 'No pudo responder'))
                    cand=dict(id=f'r{mid}',conversation=cid,text=why[:300],time=int(m.get('created') or time.time()),kind='error')
                if not newest or cand['time']>=newest['time']: newest=cand
        with self.lock:
            self.ready_reply=newest
            reply_item=self.ready_reply
        proactive=news()
        if reply_item and proactive: return reply_item if reply_item['time']>=proactive['time'] else proactive
        return reply_item or proactive

    def upload(self,q,headers,stream):
        name,mime=files.clean(q.get('name','')),headers.get('Content-Type','').split(';')[0].strip().lower()
        size=int(headers.get('Content-Length','0'))
        check(not headers.get('Transfer-Encoding'))
        check(size>0,400,'El archivo está vacío')
        clip=mime.startswith('video/')
        check(size<=(FILM if clip else LIMIT),400,'Rory admite videos de hasta 100 MB' if clip else 'Rory admite archivos de hasta 20 MB')
        with tempfile.TemporaryDirectory(prefix='rory-') as d:
            path=Path(d)/'archivo'
            with path.open('wb') as f:
                left=size
                while left:
                    block=stream.read(min(left,1<<16))
                    if not block: raise OSError('Envío incompleto')
                    f.write(block); left-=len(block)
            # Después de recibirlo entero: así el teléfono llega a leer el motivo.
            check(not mime.startswith('audio/'),400,'Rory todavía no puede escuchar audios')
            a=bring(*ready(path,name,mime))
        return dict(lease=a['lease'],name=a['name'],kind='document' if a.get('format') else 'image')

    def image(self,q):
        sha=q.get('sha','')
        check(re.fullmatch('[0-9a-f]{64}',sha),404,'Imagen desconocida')
        found=[(pictures()/f'{sha}.{e}',m) for e,m in KINDS.items()]
        if q.get('preview')=='1': found.insert(0,(pictures()/f'{sha}.t.webp','image/webp'))
        r=next((x for x in found if x[0].is_file()),None)
        check(r,404,'Esa imagen ya no está en la PC')
        return r

    def voice(self,q):
        """Una parte de una respuesta, leída con la voz de Rory, para que suene en el teléfono. 404 cuando no hay más partes."""
        check(re.fullmatch('[0-9]{1,15}',q.get('message','')) and re.fullmatch('[0-9]{1,3}',q.get('part','0')))
        path=ask('voice.render',90,msg=int(q['message']),part=int(q.get('part','0')))['path']
        check(path,404,'No hay más que leer')
        path=Path(path)
        check(path.parent==rory.sock().parent/'voz' and path.is_file(),404,'No hay más que leer')
        return path,'audio/wav'

    def get(self,what,q,hands):
        if what=='options': return options()
        if what=='mood': return mood()
        if what=='': return dict(conversations=[one(c) for c in ask('conv.list')],hands=hands)
        check(what=='conversation',404,'Ruta desconocida')
        check(re.fullmatch('[0-9]{1,15}',q.get('id','')))
        r=ask('conv.get',conv=int(q['id']))
        kept,weight=[],0
        for m in reversed(r['messages'][-SHOWN:]):
            m=message(m); weight+=len(json.dumps(m,ensure_ascii=False).encode())
            if kept and weight>WEIGHT: break
            kept.insert(0,m)
        out=dict(conversation=one(r['conv']),messages=kept,earlier=len(r['messages'])-len(kept),busy=r['generating'],hands=hands)
        done_ids={m['id'] for m in r['messages'] if m.get('status')!='streaming'}
        self._clear_conv(int(q['id']),done_ids)
        out['mark']=hashlib.sha256(json.dumps(out,sort_keys=True).encode()).hexdigest()[:16]
        if q.get('mark')==out['mark']: return dict(same=True,mark=out['mark'])
        ask('notices.read',5,conv=int(q['id']))      # leído aquí, leído también en la PC
        return out

    def post(self,what,d,hands):
        if what=='options': return choose(d)
        conv=d.get('conversation')
        check(conv is None and what=='send' or type(conv) is int and conv>0)
        if what=='send': return self.send(d,conv,hands)
        if what=='stop': ask('chat.stop',conv=conv)
        elif what=='rename':
            check(isinstance(d.get('title'),str) and d['title'].strip(),400,'Escribe un nombre')
            ask('conv.get',conv=conv); ask('conv.rename',conv=conv,title=d['title'])
        elif what=='delete': ask('conv.get',conv=conv); ask('conv.delete',conv=conv); self._clear_conv(conv)
        elif what=='retry':
            ask('conv.get',conv=conv)
            mid=ask('chat.regenerate',60,conv=conv,voice=False,document_approvals=volume(conv,'',[],regenerate=True))['msg']
            self._track(conv,mid)
            return dict(conversation=conv,message=mid)
        else: raise Error(404,'Ruta desconocida')
        return dict(status='ready',conversation=conv)

    def send(self,d,conv,hands):
        key,text,leases=d.get('id'),d.get('text',''),d.get('attachments',[])
        check(isinstance(key,str) and files.ID.fullmatch(key) and isinstance(text,str))
        check(isinstance(leases,list) and len(leases)<=5 and all(isinstance(x,dict) and isinstance(x.get('lease'),str) and x.get('kind') in ('image','document') for x in leases))
        text=text.strip()
        check(text or leases,400,'Escribe un mensaje')
        with self.lock:      # un reintento espera al primero y recibe su mismo resultado
            if key in self.sent:
                for x in leases:
                    try: ask('attach.release',5,lease=x['lease'])
                    except Error: pass
                return self.sent[key]
            docs=[x['lease'] for x in leases if x['kind']=='document']
            r=ask('chat.send',60,conv=conv,text=text,voice=False,documents=docs,attachments=[x['lease'] for x in leases if x['kind']=='image'],
                document_approvals=volume(conv,text,docs),**({} if hands else dict(hands=False)))
            self.sent[key]=out=dict(conversation=r['conv'],message=r['msg'])
            while len(self.sent)>200: self.sent.popitem(last=False)
        self._track(r['conv'],r['msg'])
        return out
