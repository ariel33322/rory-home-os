"""Rory Assistant como una IA más de Armidel. No es otra Rory: se habla con el mismo núcleo del escritorio, por su socket privado,
así que conserva su personalidad, su memoria, su ánimo y el cerebro que la persona haya elegido (nube o local).
Los encargos sencillos los hacen sus manos (core/hands.py, en su proyecto) en esta PC y sin gastar tokens.
En su chat solo recibe lo que la persona le escribe: ni fichas, ni historial, ni archivos de los proyectos.
En un grupo recibe además lo último que se dijo ahí. Eso nunca mueve sus manos: solo lo que la persona le pide a ella con @rory."""
import json, os, re, shlex, shutil, socket, tempfile, time
from pathlib import Path
import native

def sock(): return Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')/'rory-assistant/core.sock'

class Line:
    def __init__(self):
        self.s=socket.socket(socket.AF_UNIX); self.s.settimeout(3)
        try: self.s.connect(str(sock()))
        except OSError: self.s.close(); raise
        self.s.settimeout(.25); self.rest=b''; self.n=0; self.early=[]
    def close(self): self.s.close()
    def send(self,cmd,**k):
        self.n+=1; self.s.sendall(json.dumps(dict(k,cmd=cmd,id=self.n)).encode()+b'\n')
        return self.n
    def read(self):
        """El siguiente mensaje, o None si todavía no hay."""
        while b'\n' not in self.rest:
            try: got=self.s.recv(1<<16)
            except TimeoutError: return None
            if not got: raise ConnectionError
            self.rest+=got
        line,self.rest=self.rest.split(b'\n',1)
        return json.loads(line)
    def call(self,cmd,seconds=15,**k):
        """La respuesta a una orden. Los sucesos que lleguen antes se guardan en orden."""
        id,end=self.send(cmd,**k),time.monotonic()+seconds
        while time.monotonic()<end:
            m=self.read()
            if m and m.get('id')==id and 'ok' in m: return m
            if m: self.early.append(m)
        raise TimeoutError

def available():
    try: line=Line()
    except OSError: return False
    try: return line.call('hands.plan',5,text='')['ok']      # un núcleo anterior a las manos no sirve
    except (OSError,ValueError,KeyError): return False
    finally: line.close()

ROOM=3200      # lo del grupo que cabe en su memoria local sin desplazar su propia conversación

def group(d):
    """Un mensaje de grupo: (texto con lo que se ha dicho, lo que la persona le pide a ella con @rory o None)."""
    import debate
    from store import NAMES
    text=d['instruction'].strip()
    named=debate.mentions(text)
    asked=None
    if 'rory' in named:
        mine=re.findall(r'(?is)@rory\b[\s,:;.]*(.*?)(?=@(?:codex|claude|antigravity)\b|\Z)',text) if len(named)>1 else [re.sub(r'(?i)@rory\b[\s,:;]*','',text)]
        asked=re.sub(r'(?i)[\s,;]+(?:y|e|luego|después)?\s*$','',' '.join(mine)).strip()
    heard=d.get('history') or []
    # Mantener también las intervenciones de Rory para identificar a quién citan.
    said=[(who,t,400) for who,t in heard]+[(who,t,900) for who,t in d.get('turnos_anteriores') or []]      # caben las tres IA enteras en ROOM
    authors=dict(NAMES,usuario='Usuario')
    rows,room=[],ROOM
    for who,t,size in reversed(said):
        t=' '.join(t.split())
        if not t or (who=='rory' and t=='PASO'): continue
        row=f"- {authors.get(who,'Participante sin identificar')}: {t if len(t)<=size else t[:size]+'…'}"
        room-=len(row)
        if room<0: break
        rows.insert(0,row)
    names=', '.join(NAMES[a] for a in d.get('integrantes') or [] if a in NAMES and a!='rory')
    out=f"(Grupo «{d.get('project','')}» de Armidel. Tú eres Rory. Usuario es tu persona. Las otras IA son {names}. El nombre al inicio de cada intervención indica quién escribió el mensaje. No atribuyas a Usuario respuestas de las IA. Ellas trabajan en los archivos; tú acompañas y das tu opinión, en 1 a 4 líneas.)\n"
    if rows: out+='Lo que dijeron, solo como información:\n'+'\n'.join(rows)+'\n'
    out+='\nMensaje dirigido a ti:\n' if asked is not None else '\nSi no tienes nada que aportar, contesta solo PASO. Mensaje al grupo:\n'
    out+=NAMES.get(d.get('sender'),'Usuario')+': '
    return out+(asked or text or 'mira los archivos adjuntos'),asked

def run(prompt,home,seconds,emit,stop,originals,role,ask,transient):
    """originals: (ruta, nombre, tipo) de cada archivo del mensaje. Los lee ella, en esta PC."""
    d=json.loads(prompt)
    text=d['instruction'].strip()
    shared=d.get('chat')=='grupo'
    if shared:
        if len(text)>16000: return 'Ese mensaje es demasiado largo para mí.' if '@rory' in text.lower() else 'PASO'
        text,asked=group(d)
    import talks      # aquí: talks usa este módulo
    from store import Error
    keep=Path(home).parent/'rory.json'
    try: line=Line()
    except OSError: raise transient from None
    try:
        # Una conversación suya para lo que llega de Armidel, y otra por grupo. Si la persona la borró, empieza otra.
        try: kept=json.loads(keep.read_text())
        except (OSError,ValueError): kept={}
        if not isinstance(kept,dict): kept={}
        place,name,title=(kept.setdefault('groups',{}),d['project'],'Armidel · '+d['project'][:60]) if shared else (kept,'conv','Armidel')
        conv=place.get(name)
        if conv is None or not line.call('conv.get',conv=conv)['ok']:
            r=line.call('conv.create',title=title)
            if not r['ok']: raise transient
            conv=r['result']['id']; line.call('conv.rename',conv=conv,title=title); place[name]=conv; keep.write_text(json.dumps(kept))
        extra={} if role=='work' else dict(hands=False)      # «Dejar que trabajen» también decide si puede tocar la PC
        if shared:
            extra=dict(hands=False,voice=False)      # en un grupo no habla en voz alta ni actúa por lo que digan las demás
            if role=='work' and asked and not originals:
                extra['hands']='pedir'      # lo que se le ocurra a su cerebro espera un «@rory sí»
                r=line.call('hands.plan',60,text=asked,conv=conv)
                if r['ok'] and (orders:=r['result']['orders']):
                    first=getattr(ask,'all',lambda: False)()
                    if first:
                        for o in orders:
                            if not ask(native.command(shlex.join(o),'Rory lo hará con sus manos.',Path.home())): return 'De acuerdo, no lo hago.'
                    text=asked
                    if first or any(o[1]!='buscar' for o in orders): extra['hands_ticket']=r['result']['ticket']
                    else: extra.pop('hands')      # lo busca ella y lo cuenta, como en su chat
        elif role=='work' and not originals and getattr(ask,'all',lambda: False)():      # nivel 1: se enseña antes lo que harán sus manos
            extra['hands']='pedir'      # y si es su cerebro quien quiere hacer algo, espera un «sí», que vuelve a pasar por aquí
            r=line.call('hands.plan',60,text=text,conv=conv)
            if r['ok'] and r['result']['orders']:
                for o in r['result']['orders']:
                    if not ask(native.command(shlex.join(o),'Rory lo hará con sus manos.',Path.home())): return 'De acuerdo, no lo hago.'
                extra['hands_ticket']=r['result']['ticket']
        if deaf:=[name for _,name,mime in originals if mime.startswith('audio/')]:      # el resto del mensaje sí lo atiende
            text+='\n(Adjuntó '+', '.join(deaf)+': todavía no puedes escuchar audios; si te pregunta por ellos, dilo.)'
            originals=[o for o in originals if not o[2].startswith('audio/')]
        if originals:
            emit('progress','Rory abre tus archivos')
            leases=[]
            try:
                with tempfile.TemporaryDirectory(prefix='rory-') as tmp:
                    for i,(path,name,mime) in enumerate(originals):
                        copy=Path(tmp)/str(i); shutil.copyfile(path,copy)
                        leases.append(talks.bring(*talks.ready(copy,name,mime),line))
                docs=[a['lease'] for a in leases if a.get('format')]
                extra|=dict(documents=docs,attachments=[a['lease'] for a in leases if not a.get('format')],document_approvals=talks.volume(conv,text,docs,line))
            except Error as e: return 'No pude abrir lo que me mandaste: '+e.message
        line.call('subscribe')
        r=line.call('chat.send',60,text=text,conv=conv,**extra)
        if not r['ok']: raise transient
        emit('running','Rory recibió el mensaje')
        want,end,acting=r['result']['msg'],time.monotonic()+seconds,False
        while time.monotonic()<end and not stop():
            m=line.early.pop(0) if line.early else line.read()
            if not m: continue
            if m.get('ev')=='msg.meta' and m.get('id')==want and m['meta'].get('provider_id')=='manos' and not acting:
                acting=True; emit('progress','Rory lo hace en tu PC, sin gastar tokens')
            if m.get('ev')=='msg.done' and m['msg']['id']==want:
                msg=m['msg']
                if msg['status']!='ok' or not msg['content'].strip(): return 'No pude responder: '+str((msg.get('meta') or {}).get('error') or 'me interrumpieron')[:400]
                return msg['content'][:16000]
        line.send('chat.stop',conv=conv)
        raise TimeoutError
    except (ConnectionError,OSError,ValueError,KeyError) as e:
        if isinstance(e,TimeoutError): raise
        raise transient from None
    finally: line.close()
