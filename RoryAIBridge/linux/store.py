"""Buzón privado. El servidor serializa cada transacción con una Condition."""
import context as sheets
import files
import native
import copies
import debate
import work
import hashlib, json, os, re, secrets, shutil, sqlite3, time, uuid
from pathlib import Path
from contextlib import contextmanager

AGENTS=('codex','claude','antigravity','rory')
TEAM=AGENTS[:3]      # las que trabajan en los proyectos. Rory puede estar en un grupo, pero solo conversa y maneja el escritorio
NAMES=dict(codex='Codex',claude='Claude',antigravity='Antigravity',rory='Rory')
TURNS=6      # turnos como máximo por mensaje cuando las IA se pasan el trabajo
RELAY=re.compile(r'^\W*RELEVO\s+(?:a\s+)?\W*(codex|claude|antigravity|rory)\b\W*(.*)$',re.I)
MEMBERS=('codex','claude')      # quién está en un grupo mientras no se elija otra cosa
ACTIVE=('queued','starting','running','awaiting_approval')
def uid(): return str(uuid.uuid4())
def now(): return int(time.time())

MONITOR = Path(os.getenv('XDG_STATE_HOME') or Path.home()/'.local/state')/'rory-ai-monitor/quotas.json'

def monitor_stamp():
    try: return MONITOR.stat().st_mtime_ns, now()//60
    except OSError: return None

def claude_display(local):
    """Solo para mostrar: el monitor nunca decide si se permite trabajar."""
    try:
        limits=json.loads(MONITOR.read_bytes()[:131072])['claude']['limits']
        rows=[]
        for key,label in [('session','5 h'),('week','Semanal')]:
            w=limits.get(key)
            if not w: continue
            used,at,reset=w['used'],int(w['at']),int(w['reset'])
            if 0<=used<=100 and 0<at<=now() and reset>now():
                rows.append((label,100-round(used),at,reset))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return local
    if not rows: return local
    updated=min(r[2] for r in rows)
    if local and local.get('percent') is not None and local['updated']>updated: return local
    text=' · '.join(f'{label}: {left} %' for label,left,_,_ in rows)
    if now()-updated>900: text+=' · dato antiguo'
    return dict(percent=min(r[1] for r in rows),text=text,updated=updated,reset=min(r[3] for r in rows))
def digest(s): return hashlib.sha256(s.encode()).hexdigest()

class Error(Exception):
    def __init__(self,status,message):
        self.status=status
        self.message=message
        self.code={400:'invalid',401:'unauthorized',403:'forbidden',404:'missing',
                   409:'conflict',410:'expired',429:'limit',503:'unavailable'}[status]
        super().__init__(message)

def check(condition,status=400,message='Solicitud inválida'):
    if not condition: raise Error(status,message)

def valid(s,size=4096):
    return isinstance(s,str) and s and (size is None or len(s)<=size) and s.strip() and '\0' not in s

class Store:
    def __init__(self,path):
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.row_factory=sqlite3.Row
        self.sql=self.db.execute
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS machine(id PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS devices(id PRIMARY KEY,name,hash UNIQUE,projects);
        CREATE TABLE IF NOT EXISTS context(id PRIMARY KEY,summary,codex,claude);
        CREATE TABLE IF NOT EXISTS tasks(id PRIMARY KEY,conversation,project,agent,sender,text,
          status,reply,parent UNIQUE,created,owner,started,prompt);
        CREATE TABLE IF NOT EXISTS approvals(id PRIMARY KEY,task,action,expires,status,kind,value);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,time,task,type,message,
          owner,actor,agent,project,pc);
        CREATE TABLE IF NOT EXISTS messages(task PRIMARY KEY,message);
        CREATE TABLE IF NOT EXISTS outcomes(id PRIMARY KEY,decided,result);
        CREATE TABLE IF NOT EXISTS files(id PRIMARY KEY,owner,name,mime,kind,size,created);
        CREATE TABLE IF NOT EXISTS attached(task,file,position,PRIMARY KEY(task,file));
        CREATE TABLE IF NOT EXISTS sent(task,file,position,PRIMARY KEY(task,file));
        CREATE TABLE IF NOT EXISTS sheets(id PRIMARY KEY,owner,project,agent,text,author,updated,seen,docs,auto,asked,error,tried);
        CREATE TABLE IF NOT EXISTS relays(task PRIMARY KEY,sender,note);
        CREATE TABLE IF NOT EXISTS mentioned(task PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS debates(message PRIMARY KEY,status,author,started,todo,runner);
        CREATE TABLE IF NOT EXISTS stances(task PRIMARY KEY,message,agent,signal,note,open);
        CREATE TABLE IF NOT EXISTS members(project PRIMARY KEY,agents);
        CREATE TABLE IF NOT EXISTS changes(task,path,change,before,after,undone,PRIMARY KEY(task,path));
        CREATE TABLE IF NOT EXISTS quotas(agent PRIMARY KEY,data);
        CREATE INDEX IF NOT EXISTS bystatus ON tasks(status);
        CREATE INDEX IF NOT EXISTS bytask ON events(task,seq);
        CREATE INDEX IF NOT EXISTS cursor ON events(owner,seq);
        """)
        if not self.one('SELECT id FROM machine'):
            self.sql('INSERT INTO machine VALUES (?)',(uid(),))
            self.db.commit()
        self.pc=self.one('SELECT id FROM machine')['id']
        self.files=None      # carpeta de adjuntos; la pone el puente
        self.code=None
        self.sharing=None    # proyectos que recibe el próximo teléfono; None: todos
        self.running={}      # lo que atiende ahora cada IA: {tarea o ficha: IA}
        self.claims={}       # proyectos que está cambiando cada tarea; las demás esperan para cambiarlos, no para leer ni hablar
        self.waiting={}      # y los que espera
        self.copies=None     # carpeta de copias; la pone el puente
        self.steps={}        # paso anunciado por cada tarea en marcha: (en cuál va, de cuántos, qué hace)
        self.quotas={}       # última cuota conocida por IA: {ia: {percent, reset, text, updated}}
        for r in self.sql('SELECT agent,data FROM quotas'):
            try: self.quotas[r['agent']]=json.loads(r['data'])
            except ValueError: pass
        self.stopping=False
        self.writing=None    # chat cuya ficha se está escribiendo
        self.quiet=now()     # última actividad de los chats
        self.version=0       # cambia al borrar, para avisar a los teléfonos que esperan
        self.hers=None       # lo último que Rory escribió por su cuenta, sin leer
        self.forget=lambda project: None      # la ventana de la PC quita el proyecto de su lista
        self.created=lambda project,path: None      # y guarda los que se empiezan desde un chat
        self.looked=0
        self.purged=0
        self.local=False     # verdadero solo mientras actúa la ventana de la PC

    def one(self,q,*args):
        row=self.sql(q,args).fetchone()
        return dict(row) if row else None

    @contextmanager
    def pc_acts(self):
        """La persona ante la PC ve todos los proyectos en marcha; los teléfonos, solo los suyos."""
        before,self.local=self.local,True
        try: yield
        finally: self.local=before

    def people(self):
        """Teléfonos vinculados. hash nulo: identidad de la PC mientras no hay ninguno."""
        return [dict(id=r['id'],name=r['name'],projects=json.loads(r['projects']),phone=r['hash'] is not None)
                for r in self.sql('SELECT * FROM devices ORDER BY rowid')]

    def me(self,chosen=None):
        """Con quién comparte los chats la PC: el teléfono elegido, el primero o una identidad propia."""
        people=self.people()
        found=next((p for p in people if p['id']==chosen),None) or next((p for p in people if p['phone']),None) or next(iter(people),None)
        if found: return found['id']
        key=uid()
        self.sql('INSERT INTO devices VALUES (?,?,NULL,?)',(key,'Esta computadora','[]'))
        return key

    def replied(self,owner):
        return {r['task']:r['time'] for r in self.sql("SELECT task,max(time) time FROM events WHERE owner=? AND type='response' GROUP BY task",(owner,))}

    def add_project(self,name,path=None):
        self.args.project=list(dict.fromkeys([*self.args.project,name]))
        self.args.paths.pop(name,None)
        self.args.level.pop(name,None)
        self.args.work.discard(name)      # otra carpeta: el permiso para trabajar se da de nuevo
        if path: self.args.paths[name]=path
        self.sql("INSERT OR IGNORE INTO context VALUES (?,'','','')",(name,))

    def allow(self,device,project,yes):
        """Cambia desde la PC si un teléfono ve un proyecto. Quitarlo también cierra lo que tuviera pendiente."""
        row=self.one('SELECT projects FROM devices WHERE id=?',device)
        check(row,404,'Teléfono desconocido')
        names=set(json.loads(row['projects']))
        names=names|{project} if yes else names-{project}
        self.sql('UPDATE devices SET projects=? WHERE id=?',(json.dumps(sorted(names)),device))

    def let_work(self,project,yes):
        """Solo desde la PC: permite que las IA usen sus herramientas en la carpeta del proyecto."""
        check(self.local and project in self.args.project,403,'Se cambia en la PC')
        self.args.work.discard(project)
        if not yes: self.args.level.pop(project,None)
        if yes:
            check(project in self.args.paths,400,'Elige primero la carpeta del proyecto')
            check(native.allowed(self.args.paths[project]),400,'Elige la carpeta de un proyecto, no una general')
            self.args.work.add(project)

    def level(self,project): return self.args.level.get(project,native.LEVEL)

    def set_level(self,project,level):
        """Solo desde la PC: cuánto pueden hacer sin preguntar, de 1 a 5. Lo aplica native.free, también al trabajo en marcha."""
        check(type(level) is int and level in native.LEVEL_RULES,400,'Elige un nivel del 1 al 5')
        check(self.local and project in self.args.work,403,'Activa antes el trabajo en esa carpeta, en la PC')
        self.args.level[project]=level

    def start_project(self,owner,d):
        """Empieza un proyecto, o da carpeta a uno que solo conversaba. La carpeta es nueva y vacía: así el teléfono no alcanza nada que ya existiera."""
        name=re.sub(r'\s+','-',d['name'].strip()) if isinstance(d.get('name'),str) else ''
        check(re.fullmatch('[a-zA-Z0-9_-]{1,48}',name),400,'Usa solo letras sin acento, números, espacios y guiones')
        known=next((p for p in self.args.project if p.lower()==name.lower()),None)
        if known:
            check(known in self.projects(owner),409,'Ya existe un proyecto con ese nombre')
            check(known not in self.args.paths,409,'Ese proyecto ya tiene carpeta. El trabajo en ella se activa en la PC, en Proyectos')
            name=known
        check(known or len(self.args.project)<40,400,'Máximo 40 proyectos')
        try: path=native.new_folder(name)
        except FileExistsError: raise Error(409,'Ya hay una carpeta con ese nombre en la PC. Impórtala allí o usa otro nombre')
        except OSError: raise Error(400,'No se pudo crear la carpeta en la PC')
        self.add_project(name,path)
        self.args.work.add(name)
        if self.one('SELECT id FROM devices WHERE id=?',owner): self.allow(owner,name,True)
        self.created(name,str(path))
        self.version+=1
        return dict(status='ready',project=name,path=str(path))

    def members(self,p):
        row=self.one('SELECT agents FROM members WHERE project=?',p)
        return [a for a in AGENTS if a in json.loads(row['agents'])] if row else list(MEMBERS)

    def set_members(self,owner,d):
        """Quién participa en el grupo de un proyecto. Quitar a una no borra lo que escribió."""
        p,who=d.get('project'),d.get('members')
        check(p in self.projects(owner),403,'Proyecto no permitido')
        check(isinstance(who,list) and who and all(a in AGENTS for a in who),400,'Deja al menos una IA en el grupo')
        check(set(who)&set(TEAM),400,'Rory acompaña al grupo: deja también a Codex, Claude o Antigravity')
        self.sql('INSERT OR REPLACE INTO members VALUES (?,?)',(p,json.dumps(who)))
        self.version+=1
        return dict(status='ready',members=self.members(p))

    def partner(self,p,a):
        rest=[x for x in self.members(p) if x not in (a,'rory')] or [x for x in MEMBERS if x!=a]
        return next((x for x in rest if self.ready.get(x)),rest[0])

    def earlier(self,t):
        """La IA que ya atendió este mismo mensaje del grupo, si llegó a hacer algo."""
        rows=self.sql('SELECT t.* FROM messages m JOIN tasks t ON t.id=m.task WHERE m.message=(SELECT message FROM messages WHERE task=?) AND t.rowid<(SELECT rowid FROM tasks WHERE id=?) ORDER BY t.rowid',(t['id'],t['id']))
        done=[dict(r) for r in rows if r['status'] in ('completed','rejected','cancelled') or self.one("SELECT id FROM approvals WHERE task=? AND status='submitted'",r['id'])]
        return next((r for r in done if r['reply']),done[0] if done else None)

    def turns(self,t):
        """Las tareas del mismo mensaje del grupo, en orden."""
        return [dict(r) for r in self.sql('SELECT t.* FROM messages m JOIN tasks t ON t.id=m.task WHERE m.message=(SELECT message FROM messages WHERE task=?) ORDER BY t.rowid',(t['id'],))]

    def relayed(self,turns):
        return any(self.one('SELECT task FROM relays WHERE task=?',x['id']) for x in turns)

    def team(self,t):
        """Lo que necesita saber para pasar el turno. Vacío si no hay a quién."""
        turns=self.turns(t)
        if self.one('SELECT task FROM mentioned WHERE task=?',t['id']): return debate.MENTION%', '.join(dict.fromkeys(NAMES[x['agent']] for x in turns)) if turns else ''
        if self.debating(t): return ''
        left=TURNS-sum(x['status']!='queued' and x['agent']!='rory' for x in turns)
        others=[a for a in self.members(t['project']) if a not in (t['agent'],'rory') and self.ready.get(a)]
        return native.TEAM%(', '.join(NAMES[a] for a in others),left) if turns and others and left>0 else ''

    def relay(self,t,reply):
        """Pasa el turno si la IA lo pidió en la última línea. Devuelve la respuesta como la verá la persona."""
        lines=reply.rstrip().split('\n')
        m=RELAY.match(lines[-1])
        turns=self.turns(t)
        if not m or not turns or t.get('role')!='work' or self.debating(t) or self.one('SELECT task FROM mentioned WHERE task=?',t['id']): return reply
        to,note=m[1].lower(),m[2].strip(' *_`')[:2000]
        said='\n'.join(lines[:-1]).rstrip()
        def end(text): return (said+'\n\n' if said else '')+text
        mine=next((x for x in turns if x['status']=='queued' and x['agent']==to),None)
        if to in (t['agent'],'rory') or to not in self.members(t['project']): return end(note)      # Rory no trabaja en proyectos: ya habla al final
        if self.one("SELECT id FROM approvals WHERE task=? AND status='rejected'",t['id']): return end('No pasé el turno a '+NAMES[to]+' porque rechazaste algo. Dime cómo seguimos.')
        if not self.ready.get(to): return end('Le tocaba a '+NAMES[to]+', pero ahora no está disponible. Quedó pendiente: '+note)
        if sum(x['agent']!='rory' for x in turns)+(0 if mine else 1)>TURNS: return end(f'Llegamos al máximo de {TURNS} turnos. Le tocaba a {NAMES[to]}: {note}\nEscribe «sigan» para continuar.')
        self.give(t,to,note,t['agent'])
        return end('→ '+NAMES[to]+(': '+note if note else ''))

    def give(self,t,to,note,sender):
        """El siguiente turno del mismo mensaje es de esa IA: el que ya esperaba o uno nuevo."""
        waiting=[x for x in self.turns(t) if x['status']=='queued']
        mine=next((x for x in waiting if x['agent']==to),None)
        if not mine:
            key=uid()
            self.sql("INSERT INTO tasks VALUES(?,?,?,?,?,?,'queued','',NULL,?,?,NULL,?)",(key,t['conversation'],t['project'],to,t['sender'],t['text'],now(),t['owner'],self.task(t['id'])['prompt']))
            self.sql('INSERT INTO messages SELECT ?,message FROM messages WHERE task=?',(key,t['id']))
            for f in self.attachments(t['id']): self.sql('INSERT INTO attached SELECT ?,file,position FROM attached WHERE task=? AND file=?',(key,t['id'],f['id']))
            mine=self.task(key)
            self.event(mine,'queued','Turno recibido de '+NAMES[sender],sender)
        self.sql('INSERT OR REPLACE INTO relays VALUES (?,?,?)',(mine['id'],sender,note))
        for x in waiting: self.sql('UPDATE tasks SET created=? WHERE id=?',(now(),x['id']))      # esperar su turno no las hace caducar
        return mine['id']

    # ---- debate: solo lectura hasta que hay acuerdo; luego trabaja una sola ----

    def debating(self,t):
        row=self.one('SELECT message FROM messages WHERE task=?',t['id'])
        return self.one('SELECT * FROM debates WHERE message=?',row['message']) if row else None

    def stance(self,d):
        return [dict(r) for r in self.sql('SELECT * FROM stances WHERE message=? ORDER BY rowid',(d['message'],))]

    def debate_rules(self,t):
        d=self.debating(t)
        if not d or d['status']!='open': return ''
        who=list(dict.fromkeys(x['agent'] for x in self.turns(t)))
        return debate.RULES%(', '.join(NAMES[a] for a in who),max(1,self.args.debate_turns-len(self.stance(d))))

    def discuss(self,t,reply):
        """Anota la postura de una IA y decide quién sigue, si hay acuerdo o si se congela. Devuelve lo que verá la persona."""
        d=self.debating(t)
        text,signal,note,todo=debate.read(reply)
        a=t['agent']
        if not d:
            # Fuera de un debate solo cuenta la objeción de quien revisa el trabajo de otra.
            if t.get('role')=='work' and self.turns(t) and signal in ('PASO','ACUERDO'): return text
            first=self.earlier(t) if t.get('role')=='review' else None
            if not first or not signal: return reply
            if signal!='OBJETO' or not self.turns(t): return text or {'ACUERDO':'De acuerdo.'}.get(signal,'')
            key=self.one('SELECT message FROM messages WHERE task=?',t['id'])['message']
            self.sql("INSERT INTO debates VALUES (?,'open',?,?,'','')",(key,first['agent'],t['started'] or now()))
            d=self.debating(t)
        elif d['status']!='open': return reply
        turns,before=self.turns(t),self.stance(d)
        who=list(dict.fromkeys(x['agent'] for x in turns))
        author=d['author'] or a
        if signal=='PREGUNTO A' and (note==a or note not in who): signal,note='PASO',''
        if not before and not d['author'] and signal in ('','ACUERDO','OBJETO'): signal,note='PASO',''      # la primera propone: todavía no hay a qué objetar
        if a==author and todo: self.sql('UPDATE debates SET todo=? WHERE message=?',(todo,d['message']))
        self.sql('UPDATE debates SET author=? WHERE message=?',(author,d['message']))
        repeated=signal=='OBJETO' and any(s['agent']==a and s['signal']=='OBJETO' and debate.same(s['note'] or '',note) for s in before)
        self.sql('UPDATE stances SET open=0 WHERE message=? AND agent=?',(d['message'],a))
        if a==author and signal=='ACUERDO': self.sql("UPDATE stances SET open=0 WHERE message=? AND signal='OBJETO'",(d['message'],))
        self.sql('INSERT INTO stances VALUES (?,?,?,?,?,?)',(t['id'],d['message'],a,signal or 'PASO',note,int(signal in ('OBJETO','PREGUNTO A'))))
        d,now_=self.debating(t),self.stance(d)
        shown=(text+'\n\n' if text else '')+{'ACUERDO':'🤝 De acuerdo','OBJETO':'✋ Objeta: '+note,'PREGUNTO A':'❓ Le pregunta a '+NAMES.get(note,'')}.get(signal,'' if text else 'Nada que añadir.')
        shown=shown.rstrip()
        waiting=[x['agent'] for x in turns if x['status']=='queued']
        opened=[s for s in now_ if s['open']]
        asked=next((s for s in opened if s['signal']=='PREGUNTO A' and s['note']==a),None)
        objector=next((s['agent'] for s in reversed(opened) if s['signal']=='OBJETO' and s['agent']!=a),None)
        if signal=='OBJETO': to=author if a!=author else objector or next((s['agent'] for s in reversed(now_) if s['agent']!=a),None) or next(iter(waiting),None)
        elif signal=='PREGUNTO A': to=note
        elif asked: to=asked['agent']
        else: to=next(iter(waiting),None) or objector or next((s['agent'] for s in opened if s['agent']!=a),None)
        if to is None and not opened: return self.agree(t,d,shown)
        why=('repitieron las mismas posturas' if repeated else f'{len(now_)} mensajes sin acuerdo' if len(now_)>=self.args.debate_turns else
             'se acabó el tiempo del debate' if now()-d['started']>=self.args.debate_seconds else
             'no hay quien responda' if to is None else NAMES[to]+' no está disponible' if not self.ready.get(to) else '')
        if why: return self.freeze(t,d,shown,why)
        self.give(t,to,'Responde a la objeción: '+note if signal=='OBJETO' else 'Te hizo una pregunta' if signal=='PREGUNTO A' else '',a)
        return shown

    def broken(self,t):
        """Una IA falló en pleno debate y no queda nadie en cola: se congela con lo que haya, sin dejarlo a medias."""
        d=self.debating(t)
        if not d or d['status']!='open' or any(x['status']=='queued' for x in self.turns(t)): return
        last=next((x for x in reversed(self.turns(t)) if x['status']=='completed'),None)
        if last: self.sql('UPDATE tasks SET reply=? WHERE id=?',(self.freeze(last,d,last['reply'],NAMES[t['agent']]+' no pudo responder'),last['id']))
        else: self.sql("UPDATE debates SET status='stopped' WHERE message=?",(d['message'],))

    def agree(self,t,d,shown):
        runner=''
        if d['todo'] and t.get('role') and t['project'] in self.args.work:
            runner=next((a for a in [d['author'],*self.members(t['project'])] if a!='rory' and self.ready.get(a)),'')
        self.sql("UPDATE debates SET status='agreed' WHERE message=?",(d['message'],))
        self.event(t,'debate','Debate cerrado con acuerdo')
        said=[x for x in self.turns(t) if x['agent']==d['author'] and x['reply']]
        what=debate.brief(d['todo'] or (said[-1]['reply'] if said else shown))
        if runner: self.sql('UPDATE debates SET runner=? WHERE message=?',(self.give(t,runner,'Hubo acuerdo. Haz ahora: '+d['todo'],d['author']),d['message']))
        return shown+f"\n\n✅ **Acuerdo** sobre la propuesta de {NAMES[d['author']]}: {what}"+(f'\n→ Lo hace {NAMES[runner]}' if runner else '')

    def freeze(self,t,d,shown,why):
        """Ni una llamada más por este mensaje: decide la persona."""
        self.sql("UPDATE debates SET status='frozen' WHERE message=?",(d['message'],))
        self.sql('UPDATE tasks SET reply=? WHERE id=?',(shown,t['id']))
        rows,turns=[],self.turns(t)
        for x in turns:
            if x['status']=='queued': self.change(x,'cancelled','No empezó: el debate se congeló')
        for a in dict.fromkeys(x['agent'] for x in turns):
            mine=[s for s in self.stance(d) if s['agent']==a]
            objection=next((s['note'] for s in reversed(mine) if s['signal']=='OBJETO' and s['open']),'')
            said=[x['reply'] for x in turns if x['agent']==a and x['reply']]
            if said: rows.append(f"- **{NAMES[a]}**{' (propuso)' if a==d['author'] else ''}: "+('objeta: '+debate.brief(objection) if objection else debate.brief(said[-1])))
        blocked=next((s['note'] for s in reversed(self.stance(d)) if s['signal']=='OBJETO'),'')
        self.event(t,'debate','Debate congelado: '+why)
        return shown+f'\n\n⏸ **Debate congelado**: {why}.\n'+'\n'.join(rows)+('\n**Punto de bloqueo:** '+debate.brief(blocked) if blocked else '')+'\nDecide tú y escribe cómo seguimos.'


    def role(self,t):
        """work: puede cambiar cosas con permiso. review: solo lee. Vacío: solo conversa."""
        path=self.args.paths.get(t['project'])
        if t['project'] not in self.args.work or t['parent'] or not path or not path.is_dir() or path.resolve()!=path: return ''
        d=self.debating(t)
        if d: return 'work' if d['status']=='agreed' and d['runner']==t['id'] else 'review'
        if self.one('SELECT task FROM mentioned WHERE task=?',t['id']): return 'work'      # llamada con @: hace su parte, de una en una
        if self.one('SELECT task FROM relays WHERE task=?',t['id']): return 'work'
        # En el grupo trabajan todas, por turnos. Si la persona rechazó algo en este mensaje, las que siguen solo leen: nadie lo intenta por otro lado.
        return 'review' if any(self.one("SELECT id FROM approvals WHERE task=? AND status='rejected'",x['id']) for x in self.turns(t)) else 'work'

    def work_prompt(self,t,role):
        d=json.loads(t['prompt'])
        d.pop('lectura',None)
        if t['agent']!='codex':      # Codex carga AGENTS.md él mismo
            for name in ('CLAUDE.md','AGENTS.md') if t['agent']=='claude' else ('AGENTS.md',):
                rules=self.args.paths[t['project']]/name
                text=rules.read_text(errors='replace')[:8000].strip() if rules.is_file() and not rules.is_symlink() else ''
                if text and text!='@AGENTS.md': d['reglas_del_proyecto']=text; break
        turns=self.turns(t)
        talk=self.debating(t)
        if role=='review' and not talk: d['respuesta_de_la_otra_ia']=(self.earlier(t) or dict(reply=''))['reply'][:6000]
        return self.extend(t,d,turns,talk)

    def talk_prompt(self,t):
        """En modo conversación: el encargo, más lo dicho por las anteriores si hay debate o varias @."""
        turns,talk=self.turns(t),self.debating(t)
        if len(turns)<2 or not talk and t['agent']!='rory' and not self.one('SELECT task FROM mentioned WHERE task=?',t['id']): return t['prompt']
        return self.extend(t,json.loads(t['prompt']),turns,talk)

    def extend(self,t,d,turns,talk):
        if len(turns)>1 or self.relayed(turns) or talk or self.one('SELECT task FROM mentioned WHERE task=?',t['id']):
            r=self.one('SELECT sender,note FROM relays WHERE task=?',t['id'])
            if r: d['relevo']=dict(de=NAMES[r['sender']],encargo=r['note'])
            d['turnos_anteriores']=[[x['agent'],x['reply'][:4000]] for x in turns if x['reply'] and x['id']!=t['id']]
            if talk and talk['status']=='open': d['debate']=dict(propuesta_de=NAMES[talk['author']] if talk['author'] else 'tú: abre el debate',mensaje=len(self.stance(talk))+1,maximo=self.args.debate_turns)
        return json.dumps(d,ensure_ascii=False)

    def said(self,t):
        """Lo que escribió la persona hace poco en este chat, nunca lo que dijo una IA."""
        rows=self.sql('SELECT text FROM tasks WHERE conversation=? AND sender=? AND created>? ORDER BY rowid DESC LIMIT 6',(t['conversation'],t['owner'],now()-1800))
        return '\n'.join(r['text'] for r in rows)

    def ask_native(self,t,detail):
        key=uid()
        self.sql("INSERT INTO approvals VALUES(?,?,?,?,'pending','native',?)",(key,t['id'],'',now()+600,'{}'))
        self.change(t,'awaiting_approval','Espera tu permiso: '+detail['summary'],t['agent'])
        seq=self.one('SELECT max(seq) n FROM events')['n']
        action='\n'.join([detail['summary'],detail['cwd'],detail['effect'],*detail['commands'],*(f['path']+'\n'+f['diff'] for f in detail['files'])])
        self.sql('UPDATE approvals SET action=?,value=? WHERE id=?',(action,json.dumps(dict(detail=detail,seq=seq)),key))
        return key

    # ---- detener y borrar ----

    def stop_task(self,owner,d):
        t=self.task(d.get('id')) if valid(d.get('id'),36) else None
        check(t and t['owner']==owner,404,'Tarea desconocida')
        if t['status'] in ACTIVE:
            self.sql("UPDATE approvals SET status='expired' WHERE task=? AND status='pending'",(t['id'],))
            self.change(t,'cancelled','Detenida por ti. Lo que ya habías autorizado queda hecho')
            turns=self.turns(t)
            if self.debating(t): self.sql("UPDATE debates SET status='stopped' WHERE message=(SELECT message FROM messages WHERE task=?)",(t['id'],))
            if t['project'] in self.args.work or self.relayed(turns) or self.debating(t):      # detener un trabajo en equipo, un relevo o un debate detiene el encargo entero
                for x in turns:
                    if x['status']=='queued': self.change(x,'cancelled','No empezó: detuviste el encargo')
        return dict(id=t['id'],status=self.task(t['id'])['status'])

    def delete_chat(self,owner,d):
        """Borra los mensajes de un chat. Con group, también quita el proyecto de Armidel. Nunca toca su carpeta."""
        check(set(d) in ({'conversation'},{'conversation','group'}) and isinstance(d.get('conversation'),str) and isinstance(d.get('group',False),bool))
        r=self.find_sheet(owner,d['conversation'])
        p,whole=r['project'],d.get('group',False)
        check(not whole or not r['agent'],400,'Ese chat no es un grupo')
        owners=[owner]
        if whole and self.local: owners=[x['id'] for x in self.people()]
        chats=[k for o in owners for k in ([self.group(o,p),*self.direct(o,p).values()] if whole else [r['id']])]
        marks=','.join('?'*len(chats))
        # Los hilos sueltos de versiones anteriores pertenecen al chat de su IA, o al grupo si el mensaje fue para las dos.
        fixed={k for o in owners for k in (self.group(o,p),*self.direct(o,p).values())}
        old=[dict(t) for t in self.sql(f"SELECT * FROM tasks WHERE project=? AND owner IN ({','.join('?'*len(owners))})",(p,*owners))]
        shared={t['conversation'] for t in old if self.one('SELECT task FROM messages WHERE task=?',t['id'])}
        first={t['id']:t['agent'] for t in old}
        loose=lambda t: t['conversation'] not in fixed and (whole or (r['agent'] or 'both')==('both' if t['conversation'] in shared else first.get(t['conversation'],t['agent'])))
        gone=[t for t in old if t['conversation'] in chats or loose(t)]
        check(not self.writing or self.writing not in chats,409,'Se está actualizando el contexto. Espera un momento')
        check(not any(t['status'] in ACTIVE for t in gone),409,'Una IA está trabajando en este chat. Detenla primero')
        for t in gone:
            for table,column in (('events','task'),('messages','task'),('relays','task'),('mentioned','task'),('stances','task'),('changes','task'),('debates','message'),('tasks','id')): self.sql(f'DELETE FROM {table} WHERE {column}=?',(t['id'],))
            self.sql('DELETE FROM outcomes WHERE id IN (SELECT id FROM approvals WHERE task=?)',(t['id'],))
            self.sql('DELETE FROM approvals WHERE task=?',(t['id'],))
            if self.copies and files.ID.fullmatch(t['id']): shutil.rmtree(self.copies/t['id'],ignore_errors=True)
            for f in self.captures(t['id']):
                self.sql('DELETE FROM sent WHERE file=?',(f['id'],))
                self.sql('DELETE FROM files WHERE id=?',(f['id'],))
                if self.files and files.ID.fullmatch(f['id']): shutil.rmtree(self.files/f['id'],ignore_errors=True)
            for f in self.attachments(t['id']):
                self.sql('DELETE FROM attached WHERE task=? AND file=?',(t['id'],f['id']))
                if not self.one('SELECT file FROM attached WHERE file=?',f['id']):
                    self.sql('DELETE FROM files WHERE id=?',(f['id'],))
                    if self.files and files.ID.fullmatch(f['id']): shutil.rmtree(self.files/f['id'],ignore_errors=True)
        self.sql(f'DELETE FROM sheets WHERE id IN ({marks})',chats)
        if not r['agent']: self.sql("UPDATE context SET summary='',codex='',claude='' WHERE id=?",(p,))
        removed=False
        if whole:
            for o in owners: self.allow(o,p,False)
            # Si otro teléfono todavía lo usa, solo desaparece de este.
            removed=self.local or not any(p in x['projects'] for x in self.people() if x['phone'])
            if removed:
                self.args.project=[x for x in self.args.project if x!=p]
                self.args.paths.pop(p,None); self.args.work.discard(p); self.args.level.pop(p,None)
                self.sql('DELETE FROM context WHERE id=?',(p,))
                self.sql('DELETE FROM members WHERE project=?',(p,))
                self.forget(p)
        self.version+=1
        return dict(status='deleted',project=p,removed=removed)

    def configure(self,args,ready):
        self.args=args
        self.ready=ready
        self.reasons={}
        self.resume={}      # cuándo vuelve sola cada IA en pausa
        with self.db:
            for project in args.project:
                self.sql("INSERT OR IGNORE INTO context VALUES (?,'','','')",(project,))
            self.sql("UPDATE approvals SET status='expired' WHERE status='pending'")
            for t in self.active():
                self.change(t,'uncertain','Reinicio. Sin reenvío automático')

    def active(self):
        return [dict(r) for r in self.sql('SELECT * FROM tasks WHERE status IN (?,?,?,?)',ACTIVE)]

    def issue(self):
        secret=secrets.token_urlsafe(32)
        self.code=digest(secret)
        self.until=time.monotonic()+120
        return secret

    def pair(self,data):
        name=data.get('name')
        check(valid(name,60) and name.isprintable() and isinstance(data.get('code'),str))
        check(self.code and time.monotonic()<self.until and secrets.compare_digest(
            self.code,digest(data['code'])),410,'Código inválido o caducado')
        self.code=None
        token=secrets.token_urlsafe(32)
        device=uid()
        granted=json.dumps(self.args.project if self.sharing is None else self.sharing)
        local=self.one('SELECT id FROM devices WHERE hash IS NULL')
        if local:      # el primer teléfono continúa los chats que ya había en la PC
            device=local['id']
            self.sql('UPDATE devices SET name=?,hash=?,projects=? WHERE id=?',(name,digest(token),granted,device))
        else: self.sql('INSERT INTO devices VALUES (?,?,?,?)',(device,name,digest(token),granted))
        return dict(pc=self.pc,device=device,token=token)

    def auth(self,pc,auth):
        check(pc==self.pc,403,'PC incorrecta')
        check(auth.startswith('Bearer '),401,'Falta el vínculo')
        row=self.one('SELECT id FROM devices WHERE hash=?',digest(auth[7:]))
        check(row,401,'Dispositivo no vinculado')
        return row['id']

    def projects(self,owner):
        row=self.one('SELECT projects FROM devices WHERE id=?',owner)
        check(row,401,'Vínculo revocado')
        if self.local: return sorted(self.args.project)
        return sorted(set(json.loads(row['projects'])).intersection(self.args.project))

    def revoke(self,owner):
        check(self.sql('DELETE FROM devices WHERE id=?',(owner,)).rowcount,404,'Dispositivo desconocido')
        for t in self.active():
            if t['owner']==owner:
                self.sql("UPDATE approvals SET status='expired' WHERE task=? AND status='pending'",(t['id'],))
                self.change(t,'uncertain' if t['started'] else 'rejected','Vínculo revocado')
        return dict(status='revoked')

    def event(self,t,kind,message,actor='bridge'):
        self.sql('INSERT INTO events VALUES(NULL,?,?,?,?,?,?,?,?,?)',
            (now(),t['id'],kind,message,t['owner'],actor,t['agent'],t['project'],self.pc))

    def change(self,t,status,msg,actor='bridge'):
        self.sql('UPDATE tasks SET status=? WHERE id=?',(status,t['id']))
        self.event(t,status,msg,actor)

    def task(self,id):
        return self.one('SELECT * FROM tasks WHERE id=?',id)

    def group(self,owner,p):
        return str(uuid.uuid5(uuid.UUID(self.pc),owner+'/'+p))

    def direct(self,owner,p):
        return {a:str(uuid.uuid5(uuid.UUID(self.pc),owner+'/'+p+'/'+a)) for a in AGENTS}

    def grant(self,device,projects):
        """Amplía desde la PC los proyectos de un teléfono ya vinculado."""
        rows=[dict(r) for r in self.sql('SELECT id,name,projects FROM devices')]
        rows=[r for r in rows if self.one('SELECT hash FROM devices WHERE id=?',r['id'])['hash']]
        found=[r for r in rows if r['id']==device] if device else rows
        check(len(found)==1,404,'Indica el teléfono con --device' if len(found)>1 else 'Teléfono desconocido')
        names=sorted(set(json.loads(found[0]['projects']))|set(projects))
        self.sql('UPDATE devices SET projects=? WHERE id=?',(json.dumps(names),found[0]['id']))
        return dict(device=found[0]['id'],name=found[0]['name'],projects=names)

    def file(self,owner,key):
        row=self.one('SELECT * FROM files WHERE id=?',key)
        check(row and row['owner']==owner,404,'Archivo desconocido')
        return row

    def attachments(self,task):
        return [dict(r) for r in self.sql("""SELECT f.id,f.name,f.mime,f.kind,f.size FROM attached a JOIN files f ON f.id=a.file
            WHERE a.task=? ORDER BY a.position""",(task,))]

    def captures(self,task):
        """Archivos que mandó la IA con su respuesta."""
        return [dict(r) for r in self.sql('SELECT f.id,f.name,f.mime,f.kind,f.size FROM sent a JOIN files f ON f.id=a.file WHERE a.task=? ORDER BY a.position',(task,))]

    def send(self,t,found):
        for i,(key,name,mime,size) in enumerate(found):
            self.sql('INSERT INTO files VALUES (?,?,?,?,?,?,?)',(key,t['owner'],name,mime,'audio' if mime.startswith('audio/') else 'image',size,now()))
            self.sql('INSERT INTO sent VALUES (?,?,?)',(t['id'],key,i))

    def delivered(self,tasks):
        """La app 0.11 y 0.12 solo enseña archivos en un envío: las capturas le llegan como un mensaje aparte de esa IA."""
        for t in tasks:
            yield t
            if not t['captures']: continue
            when=t.get('_replyTime')
            if not when:
                row=self.one("SELECT max(time) n FROM events WHERE task=? AND type='response'",t['id'])
                when=row['n'] if row else None
            key=str(uuid.uuid5(uuid.UUID(t['id']),'capturas'))
            yield dict({k:v for k,v in t.items() if k!='changes'},id=key,message=key,sender=t['agent'],text='',attachments=t['captures'],captures=[],parent=None,created=when or t['created'],sentSeq=t['replySeq'],
                status='completed',reply='Toca un archivo para abrirlo.' if any(f['kind']=='audio' for f in t['captures']) else '📷 Toca la imagen para verla completa.' if len(t['captures'])==1 else f"📷 {len(t['captures'])} imágenes. Toca una para verla completa.")

    def images(self,task):
        found=[i for f in self.attachments(task) for i in files.images(self.files,f['id'])]
        return found[:12]

    def pause(self,agent,until):
        """Cuota agotada: espera a la renovación. Sin hora conocida, reintenta a los 15 minutos."""
        known=until and now()<until<=now()+8*86400
        self.resume[agent]=until+30 if known else now()+900
        when=time.strftime('%H:%M' if self.resume[agent]<now()+72000 else '%d/%m %H:%M',time.localtime(self.resume[agent]))
        self.reasons[agent]='Se acabaron los tokens incluidos. Vuelve sola '+('a las ' if '/' not in when else 'el ')+when

    def wake(self):
        for agent in [a for a,t in self.resume.items() if t<=now()]:
            del self.resume[agent]
            self.reasons.pop(agent,None)
            self.ready[agent]=True

    def budget(self,conversation,group):
        check(group or self.one('SELECT count(*) n FROM tasks WHERE conversation=?',conversation)['n']
              <self.args.turns,429,'Límite de turnos de la conversación')
        for window,limit in [(3600,self.args.hour),(86400,self.args.day)]:
            check(not limit or self.one('SELECT count(*) n FROM tasks WHERE created>?',now()-window)['n']
                  <limit,429,'Tope de turnos fijado en la PC alcanzado (--hour o --day)')

    def create(self,owner,d,parent=None):
        self.wake()
        key=d.get('id')
        # Lo primero, antes de tocar a ninguna IA: las @menciones de la persona mandan sobre lo que pida la app.
        named=debate.mentions(d.get('text')) if not parent and self.in_group(owner,d) else []
        if named:
            away=[NAMES[a] for a in named if a not in self.members(d['project'])]
            check(not away,400,' y '.join(away)+(' no está' if len(away)==1 else ' no están')+' en este grupo. Se añade en el menú del grupo')
            d=dict({k:v for k,v in d.items() if k!='agents'},agent=named[0] if len(named)==1 else 'both')
        both=d.get('agent')=='both'
        check(valid(key,36))
        prior=self.one('SELECT message FROM messages WHERE task=?',key)
        check(bool(prior)==both or not self.task(key),409,'ID reutilizado')
        if not both:
            new=not self.task(key)
            result=self.enqueue(owner,d,parent)
            if named and new: self.mark(key,named)
            return result
        check(not parent and (not prior or prior['message']==key),409,'ID reutilizado')
        if prior: who=[self.task(key)['agent']]
        else:
            who=self.members(d['project']) if isinstance(d.get('project'),str) else MEMBERS
            if d.get('agents') is not None:
                check(isinstance(d['agents'],list) and d['agents'] and all(a in who for a in d['agents']),400,'Esa IA no está en el grupo')
                who=[a for a in who if a in d['agents']]
            if named: who=named
        result=self.enqueue(owner,dict(d,agent=who[0]))
        if not prior:
            tasks=[key]
            for a in who[1:]:
                tasks.append(uid())
                self.enqueue(owner,dict(d,id=tasks[-1],agent=a,conversation=d.get('conversation') or key),shared_prompt=self.task(key)['prompt'])
            for task in tasks: self.sql('INSERT INTO messages VALUES (?,?)',(task,key))
            if named:
                for task in tasks: self.mark(task,named)
            elif len(tasks)>1 and debate.wanted(d.get('text')): self.sql("INSERT INTO debates VALUES (?,'open','',?,'','')",(key,now()))
        return result

    def in_group(self,owner,d):
        p,c=d.get('project'),d.get('conversation')
        return isinstance(p,str) and p in self.projects(owner) and (c==self.group(owner,p) or d.get('agent')=='both')

    def mark(self,task,named):
        self.sql('INSERT INTO mentioned VALUES (?)',(task,))
        t=self.task(task)
        self.event(t,'route','Llamada con @: '+NAMES[t['agent']]+f' ({named.index(t["agent"])+1} de {len(named)})')

    def enqueue(self,owner,d,parent=None,shared_prompt=None):
        key=d.get('id')
        check(valid(key,36) and re.fullmatch('[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}',key))
        a,p,text=d.get('agent'),d.get('project'),d.get('text')
        added=d.get('attachments') or []
        check(isinstance(added,list) and len(added)<=5 and len(set(map(str,added)))==len(added) and all(valid(f,36) for f in added))
        check((valid(text,None) or added and text=='') and isinstance(a,str) and a in AGENTS)
        check(p in self.projects(owner),403,'Proyecto no permitido')
        conversation=d.get('conversation') or key
        check(valid(conversation,36))
        old=self.task(key)
        if old:
            check((old['owner'],old['conversation'],old['project'],old['agent'],old['text'],old['parent'])
                  ==(owner,conversation,p,a,text,parent) and [f['id'] for f in self.attachments(key)]==added,409,'ID reutilizado')
            return dict(id=key,status=old['status'])
        alone=next((k for k,v in self.direct(owner,p).items() if v==conversation),None)
        group=conversation==self.group(owner,p) or bool(alone)
        check(not alone or parent or alone==a,403,'Este chat es solo con otra IA')
        check(a!='rory' or alone==a or a in self.members(p),400,'Rory no está en este grupo. Se añade en el menú del grupo')
        docs=[self.file(owner,f) for f in added]
        check(self.ready[a],503,'Agente no disponible')
        if conversation!=key and not group:
            root=self.task(conversation)
            check(root and root['owner']==owner and root['project']==p and root['conversation']==conversation,
                  403,'Conversación ajena')
        check(len(self.active())<20,429,'Demasiadas operaciones pendientes')
        self.budget(conversation,group)
        sender=owner
        if parent:
            prev=self.task(parent)
            check(prev and prev['owner']==owner and prev['conversation']==conversation and
                  prev['agent']!=a and prev['status']=='completed',409,'Origen inválido')
            sender=prev['agent']
            n=0 if group else self.one('SELECT count(*) n FROM tasks WHERE conversation=? AND parent IS NOT NULL',conversation)['n']
            check(n<self.args.handoffs and not prev['parent'] and not self.one('SELECT id FROM tasks WHERE parent=?',parent) and (group or not self.one(
                'SELECT id FROM tasks WHERE conversation=? AND text=?',conversation,text)),429,'Traspaso bloqueado')
        prompt=shared_prompt or self.prompt(owner,p,conversation,group,parent,sender,text,alone,docs)
        self.sql("INSERT INTO tasks VALUES(?,?,?,?,?,?,'queued','',?,?,?,NULL,?)",
                 (key,conversation,p,a,sender,text,parent,now(),owner,prompt))
        for i,f in enumerate(docs): self.sql('INSERT INTO attached VALUES (?,?,?)',(key,f['id'],i))
        t=self.task(key)
        self.event(t,'queued','Instrucción registrada',sender)
        return dict(id=key,status='queued')

    def prompt(self,owner,p,conversation,group,parent,sender,text,alone,docs):
        ctx=self.one('SELECT summary,codex,claude FROM context WHERE id=?',p)
        own=self.sheet(owner,p,alone) if alone else None
        payload=dict(project=p,context=ctx,contexto=self.sheet_text(self.sheet(owner,p)),sender=sender,instruction=text,carpeta=p in self.args.paths,
            chat='individual' if alone else 'grupo',integrantes=[alone] if alone else self.members(p))
        if own and own['text']: payload['contexto_chat']=own['text']
        if docs: payload['adjuntos']=[dict(nombre=f['name'],tipo=f['kind'],texto=files.text(self.files,f['id'])) for f in docs]
        if group and not parent:
            rows=self.sql("""SELECT e.type,t.id,t.sender,t.agent,t.text,t.reply FROM events e
                JOIN tasks t ON e.task=t.id LEFT JOIN messages m ON t.id=m.task
                WHERE t.owner=? AND t.project=? AND t.conversation=? AND
                (e.type='response' OR (e.type='queued' AND (m.message IS NULL OR m.message=t.id)))
                ORDER BY e.seq DESC LIMIT 40""",(owner,p,conversation))
            payload['history']=list(reversed([
                [r['agent'],r['reply'][:800]] if r['type']=='response' else
                ['usuario' if r['sender']==owner else r['sender'],r['text'][:800]+''.join(' [adjuntó '+f['name']+']' for f in self.attachments(r['id']))] for r in rows]))
        if not parent and text.startswith('/leer '):
            try: payload['lectura']=work.read(self.args.paths[p],text[6:].strip())
            except (KeyError,OSError,ValueError): raise Error(403,'Lectura fuera de alcance o archivo no disponible')
        return json.dumps(payload,ensure_ascii=False)

    def ask(self,t,plan):
        detail=plan['detail']
        action='\n'.join([detail['summary'],detail['cwd'],detail['effect'],'Comandos: ninguno',detail['files'][0]['diff']])
        self.sql("INSERT INTO approvals VALUES(?,?,?,?,'pending',?,?)",
                 (uid(),t['id'],action,now()+300,'create',json.dumps(plan)))
        self.change(t,'awaiting_approval','Esperando decisión del teléfono')

    def expire(self):
        for r in list(self.sql("SELECT * FROM approvals WHERE status='pending' AND expires<=?",(now(),))):
            self.sql("UPDATE approvals SET status='expired' WHERE id=?",(r['id'],))
            self.change(self.task(r['task']),'rejected','Autorización vencida')

    def decide(self,owner,d):
        decision=d.get('decision')
        check(decision in ('approve','reject') and valid(d.get('id'),36))
        r=self.one('SELECT * FROM approvals WHERE id=?',d['id'])
        check(r,404,'Autorización desconocida')
        t=self.task(r['task'])
        check(t['owner']==owner and t['project'] in self.projects(owner),403,'Solicitud ajena')
        status='submitted' if decision=='approve' else 'rejected'
        if r['status']==status: return dict(id=r['id'],status=status)
        check(r['expires']>now() and r['status']!='expired',410,'Autorización vencida')
        check(r['status']=='pending' and t['status']=='awaiting_approval',409,'Decisión cerrada')
        self.sql('UPDATE approvals SET status=? WHERE id=?',(status,r['id']))
        self.event(t,status,'Autorización aceptada' if status=='submitted' else 'Autorización rechazada',owner)
        if r['kind']=='native':      # la IA sigue abierta: recibe la decisión y continúa
            self.sql('INSERT INTO outcomes VALUES (?,?,?)',(r['id'],now(),''))
            self.change(t,'running','Continúa con lo que autorizaste' if status=='submitted' else 'Rechazado. La IA lo tendrá en cuenta')
        elif status=='rejected':
            self.change(t,'rejected','Operación rechazada')
        else:
            self.change(t,'running','Creación autorizada')
            try:
                work.apply(self.args.paths[t['project']],r['value'])
                made=self.args.paths[t['project']]/json.loads(r['value'])['detail']['files'][0]['path']
                self.record(t,[(str(made),'create',True,copies.digest(made))])
            except (KeyError,OSError,ValueError):
                self.change(t,'failed','No se confirmó la creación. Revisa la carpeta')
            else:
                self.change(t,'completed','Archivo creado')
        if r['kind']=='native': return dict(id=r['id'],status=status)
        result=self.task(t['id'])['status']
        self.sql('INSERT INTO outcomes VALUES (?,?,?)',(r['id'],now(),
                 'done' if result=='completed' else 'failed' if result=='failed' else ''))
        return dict(id=r['id'],status=status)

    def reserve(self,who=None):
        """La siguiente tarea que puede atender una IA. Sin who, cualquiera del equipo."""
        self.wake()
        self.expire()
        first={r['task'] for r in self.sql('SELECT task FROM relays')}
        active=self.active()
        for t in sorted(active,key=lambda t:t['id'] not in first):      # un encargo empezado va antes que lo demás
            if t['status']!='queued' or (t['agent']!=who if who else t['agent']=='rory') or not self.its_turn(t,active,first): continue
            if not self.ready[t['agent']]:
                self.change(t,'failed','Agente no disponible')
                continue
            self.running[t['id']]=t['agent']
            self.quiet=now()
            self.sql('UPDATE tasks SET started=? WHERE id=?',(now(),t['id']))
            self.change(t,'starting','Iniciando proceso local')
            return t

    def its_turn(self,t,active,first):
        """Las IA trabajan a la vez, pero un mensaje del grupo se atiende de una en una y los de un mismo chat, en orden.
        Una llamada con @ no espera a los mensajes anteriores: así se habla con una mientras otra trabaja."""
        turns=self.turns(t) or [t]
        mine={x['id'] for x in turns}
        if mine.intersection(self.running): return False
        if min((x for x in turns if x['status']=='queued'),key=lambda x:x['id'] not in first)['id']!=t['id']: return False
        if self.one('SELECT task FROM mentioned WHERE task=?',t['id']): return True
        def born(x): return self.one('SELECT min(rowid) n FROM tasks WHERE id=? OR id IN (SELECT task FROM messages WHERE message=(SELECT message FROM messages WHERE task=?))',x['id'],x['id'])['n']
        return not any(x['conversation']==t['conversation'] and x['id'] not in mine and (x['status']=='queued' or x['id'] in self.running) and born(x)<born(t) for x in active)

    # ---- quién cambia qué, y deshacerlo ----

    def holders(self,task,places):
        return [k for k,held in self.claims.items() if k!=task and any(native.overlap(p,q) for p in places for q in held)]

    def stuck(self,task):
        """Si esperar no acabaría nunca, porque la otra espera a su vez por esta."""
        seen,todo=set(),[task]
        while todo:
            x=todo.pop()
            for k in self.holders(x,self.waiting.get(x,[])):
                if k==task: return True
                if k not in seen: seen.add(k); todo.append(k)
        return False

    def record(self,t,found):
        for path,change,before,after in found:
            self.sql('INSERT OR REPLACE INTO changes VALUES (?,?,?,?,?,0)',(t['id'],path,change,int(before),after))

    def changed(self,owner,id):
        t=self.task(id) if valid(id,36) else None
        check(t and t['owner']==owner,404,'Tarea desconocida')
        check(t['project'] in self.projects(owner),403,'Proyecto no permitido')
        return t,[dict(r) for r in self.sql('SELECT * FROM changes WHERE task=? ORDER BY path',(id,))]

    def view_changes(self,owner,id):
        """Qué cambió una IA en un turno, comparado con lo que había."""
        t,rows=self.changed(owner,id)
        folder,files_,size=self.args.paths.get(t['project']),[],0
        for r in rows:
            diff,note=copies.view(self.copies/id,r) if size<300000 and len(files_)<200 else ('','Hay demasiado para enseñarlo aquí')
            size+=len(diff)
            path=Path(r['path'])
            files_.append(dict(path=native.visible(str(path.relative_to(folder) if folder and path.is_relative_to(folder) else path)),change=r['change'],diff=diff,note=note,undone=bool(r['undone'])))
        return dict(id=id,agent=t['agent'],project=t['project'],files=files_[:500],total=len(rows),can=any(r['before'] and not r['undone'] for r in rows) and t['id'] not in self.running)

    def undo(self,owner,d):
        """Devuelve los archivos a como estaban antes del turno de una IA. Si alguno cambió después, no toca ninguno."""
        check(set(d)=={'id'})
        t,rows=self.changed(owner,d['id'])
        check(t['status'] not in ACTIVE and t['id'] not in self.running,409,'Todavía está trabajando. Espera o detenla primero')
        rows=[r for r in rows if not r['undone']]
        check(rows,409,'No hay cambios que deshacer')
        can=[r for r in rows if r['before']]
        check(can,409,'No hay copia de cómo estaba')
        busy=self.holders(t['id'],[p for p in (native.project(r['path'],'/') for r in can) if p])
        check(not busy,409,NAMES[self.running.get(busy[0],t['agent'])]+' está cambiando ese proyecto. Espera a que termine' if busy else '')
        after=copies.changed_since(can)
        check(not after,409,'No deshice nada: '+', '.join(Path(p).name for p in after[:3])+(f' y {len(after)-3} más' if len(after)>3 else '')+(' cambió' if len(after)==1 else ' cambiaron')+' después. Si fue otra IA, deshaz antes lo suyo')
        failed=[]
        for r in can:
            try: copies.restore(self.copies/t['id'],r)
            except OSError: failed.append(Path(r['path']).name); continue
            self.sql('UPDATE changes SET undone=1 WHERE task=? AND path=?',(t['id'],r['path']))
        left=failed+[Path(r['path']).name for r in rows if not r['before']]
        said=f'Deshice {len(can)-len(failed)} de {len(rows)} cambios'+(': quedó sin deshacer '+', '.join(left[:5]) if left else '')
        self.event(t,'undo',said,owner)
        return dict(id=t['id'],status='partial' if left else 'undone',message=said)

    def finish(self,t,answer):
        self.quiet=now()
        self.steps.pop(t['id'],None); self.running.pop(t['id'],None)
        try: obj=None if t.get('role') else json.loads(answer)
        except (ValueError,RecursionError): obj=None
        try: json.dumps(obj,ensure_ascii=False).encode()
        except (UnicodeError,RecursionError): obj=None
        if not isinstance(obj,dict) or not valid(obj.get('reply'),16384): obj={'reply':answer}
        d=self.debating(t)
        if d: obj={'reply':obj['reply']}      # se debate en solo lectura: sin propuestas
        elif self.one('SELECT task FROM mentioned WHERE task=?',t['id']): obj.pop('handoff',None)      # llamada con @: no llama a otra
        if d and d['status']=='open' and not self.stance(d): self.sql('UPDATE debates SET started=? WHERE message=?',(t['started'] or now(),d['message']))      # el tiempo cuenta desde que empezó, no en la cola
        obj['reply']=self.discuss(t,obj['reply'])
        obj['reply']=self.relay(t,obj['reply'])
        obj['reply']=obj['reply'].removeprefix('Nada que añadir.').lstrip('\n')      # en un debate puede quedar solo el cierre
        if obj['reply'].strip(' .!¡*_\n').casefold() in ('paso','nada que añadir','nada que decir','no tengo nada que decir','no tengo nada que añadir'):
            obj['reply']=''
        self.sql('UPDATE tasks SET reply=? WHERE id=?',(obj['reply'],t['id']))
        if obj['reply']: self.event(t,'response','Respuesta recibida',t['agent'])
        if 'create' in obj:
            try:
                if set(obj)!={'reply','create'}: raise ValueError
                plan=work.proposal(self.args.paths.get(t['project']),obj['create'])
            except (ValueError,OSError):
                self.change(t,'failed','Propuesta bloqueada. Revisa la carpeta, el nombre y el contenido')
            else: self.ask(t,plan)
            return
        if valid(obj.get('summary'),600):
            col=t['agent']
            self.sql('UPDATE context SET summary=? WHERE id=?',(obj['summary'],t['project']))
            if col in MEMBERS: self.sql(f'UPDATE context SET {col}=? WHERE id=?',(obj['summary'],t['project']))
            self.event(t,'summary','Resumen actualizado',col)
        self.change(t,'completed','Respuesta final confirmada')
        if valid(obj.get('handoff')):
            try:
                self.create(t['owner'],dict(id=uid(),project=t['project'],agent=self.partner(t['project'],t['agent']),
                            conversation=t['conversation'],text=obj['handoff']),t['id'])
            except Error as e:
                self.event(t,'blocked',e.message)

    # ---- fichas de contexto: una por chat; la del grupo es también la del proyecto ----

    def sheet(self,owner,p,agent=''):
        key=self.direct(owner,p)[agent] if agent else self.group(owner,p)
        row=self.one('SELECT * FROM sheets WHERE id=?',key)
        if row: return row
        self.sql("INSERT INTO sheets VALUES (?,?,?,?,'','',?,0,?,1,0,'',0)",(key,owner,p,agent,now(),'' if agent else sheets.mark(self.args.paths.get(p))))
        return self.one('SELECT * FROM sheets WHERE id=?',key)

    def sheet_text(self,r):
        """Hasta que una IA la escriba, la del proyecto se lee siempre fresca de sus documentos."""
        return r['text'] if r['author'] or r['agent'] else sheets.basic(self.args.paths.get(r['project']))

    def sheet_meta(self,r):
        state='writing' if self.writing==r['id'] else 'waiting' if r['asked'] else 'ready'
        return dict(state=state,author=r['author'],updated=r['updated'] if r['author'] else 0,auto=bool(r['auto']),error=r['error'])

    def find_sheet(self,owner,conversation):
        for p in self.projects(owner):
            for a in ('',*AGENTS):
                if conversation==(self.direct(owner,p)[a] if a else self.group(owner,p)): return self.sheet(owner,p,a)
        raise Error(404,'Este chat no tiene contexto')

    def view_sheet(self,owner,conversation):
        r=self.find_sheet(owner,conversation)
        base=self.sheet(owner,r['project'])
        return dict(self.sheet_meta(r),text=self.sheet_text(r),project=self.sheet_text(base) if r['agent'] else '')

    def change_sheet(self,owner,d):
        """Pedir que se escriba ahora, o cambiar si se actualiza sola."""
        check(isinstance(d.get('conversation'),str) and set(d)-{'conversation'} in ({'refresh'},{'auto'}))
        r=self.find_sheet(owner,d['conversation'])
        if 'auto' in d:
            check(isinstance(d['auto'],bool))
            self.sql('UPDATE sheets SET auto=? WHERE id=?',(int(d['auto']),r['id']))
        elif d['refresh'] is True and self.writing!=r['id']:
            check(r['agent']!='rory',400,'Rory lleva su propia memoria, en su chat del escritorio')
            check(self.writer(r),503,'Enciende primero la IA que lo escribirá')
            self.sql("UPDATE sheets SET asked=1,error='' WHERE id=?",(r['id'],))
        return self.view_sheet(owner,r['id'])

    def writer(self,r):
        if r['agent']=='rory': return None      # lleva su propia memoria
        return next((a for a in ([r['agent']] if r['agent'] else ['claude','codex','antigravity']) if self.ready.get(a)),None)

    def news(self,r):
        """Turnos terminados del chat que la ficha aún no recoge."""
        return [dict(t) for t in self.sql("SELECT rowid n,* FROM tasks WHERE conversation=? AND rowid>? AND reply<>'' ORDER BY rowid",(r['id'],r['seen']))]

    def due(self,r):
        """Cada día si hubo cambios; antes, si el chat ya no cabe en lo que se envía con cada mensaje."""
        if not r['auto'] or r['tried']+21600>now(): return False
        n=len(self.news(r))
        if n>=10: return True
        folder=None if r['agent'] else self.args.paths.get(r['project'])
        if not r['author'] and n and folder: return True
        return not sheets.today(r['updated']) and bool(n or folder and sheets.mark(folder)!=r['docs'])

    def reserve_sheet(self,who=None):
        """La siguiente ficha por escribir, de una en una. Las automáticas esperan a que los chats lleven dos minutos quietos."""
        if self.writing or who=='rory': return
        people={p['id'] for p in self.people()}
        rows=[dict(r) for r in self.sql('SELECT * FROM sheets ORDER BY asked DESC,updated')]
        rows=[r for r in rows if r['owner'] in people and r['project'] in self.args.project]
        found=next((r for r in rows if r['asked'] and self.writer(r) and who in (None,self.writer(r))),None)
        if not found and not self.running and self.quiet+120<=now() and self.looked+30<=now():
            self.looked=now()
            found=next((r for r in rows if self.writer(r) and self.due(r)),None)
            if found and who not in (None,self.writer(found)): self.sql('UPDATE sheets SET asked=1 WHERE id=?',(found['id'],)); return      # la recoge su IA enseguida
        if not found: return
        r,news=found,self.news(found)
        folder=None if r['agent'] else self.args.paths.get(r['project'])
        said,size=[],60000
        for t in reversed(news):
            both=self.one('SELECT message FROM messages WHERE task=?',t['id'])
            pair=[[t['agent'],t['reply'][:2000]]]
            if not both or both['message']==t['id']: pair.insert(0,['usuario' if t['sender'] not in AGENTS else t['sender'],t['text'][:2000]])
            size-=sum(len(x[1]) for x in pair)
            if size<0: break
            said=pair+said
        payload=dict(instruction='Actualiza la ficha de contexto',proyecto=r['project'],fecha=time.strftime('%Y-%m-%d'),
            ficha_anterior=r['text'],conversacion_nueva=said)
        if folder: payload.update(documentos=dict(sheets.read(folder,40000,12000)),archivos=sheets.names(folder))
        self.sql("UPDATE sheets SET asked=0,error='',tried=? WHERE id=?",(now(),r['id']))
        self.writing,a=r['id'],self.writer(r)
        self.running[r['id']]=a
        return dict(id=r['id'],project=r['project'],agent=a,prompt=json.dumps(payload,ensure_ascii=False),
            seen=max([t['n'] for t in news],default=r['seen']),docs=sheets.mark(folder))

    def keep_sheet(self,job,answer):
        text=sheets.tidy(answer)
        if len(text)<20: raise ValueError
        self.sql("UPDATE sheets SET text=?,author=?,updated=?,seen=?,docs=?,error='',tried=0 WHERE id=?",
                 (text,job['agent'],now(),job['seen'],job['docs'],job['id']))

    def set_quota(self,agent,info):
        """Guarda la última cuota conocida de una IA para enseñarla en la PC y en el teléfono."""
        if agent not in AGENTS or not isinstance(info,dict): return
        clean=dict(percent=info.get('percent'),reset=info.get('reset'),text=str(info.get('text') or '')[:160],updated=int(info.get('updated') or now()))
        if self.quotas.get(agent)==clean: return
        self.quotas[agent]=clean
        self.sql('INSERT OR REPLACE INTO quotas VALUES (?,?)',(agent,json.dumps(clean,ensure_ascii=False)))
        self.version+=1

    def _dir_size(self,path):
        total=0
        try:
            for base,_,names in os.walk(path):
                for n in names:
                    try: total+=os.lstat(os.path.join(base,n)).st_size
                    except OSError: pass
        except OSError: pass
        return total

    def usage(self):
        """Espacio ocupado en disco por copias y adjuntos."""
        def measure(root):
            if not root or not root.is_dir(): return 0,0
            total=count=0
            try:
                for entry in root.iterdir():
                    if not entry.is_dir(): continue
                    count+=1
                    total+=self._dir_size(entry)
            except OSError: pass
            return total,count
        cb,cc=measure(self.copies)
        fb,fc=measure(self.files)
        return dict(copies_bytes=cb,copies_count=cc,files_bytes=fb,files_count=fc)

    def purge(self,copy_days=None,file_days=None,copy_mb=None,file_mb=None):
        """Purga copias y adjuntos viejos o por encima del tope configurado.
        Nunca toca copias ni archivos de tareas en marcha. Al purgar copias, quita sus filas de changes."""
        a=getattr(self,'args',None)
        if copy_days is None: copy_days=getattr(a,'copy_days',30)
        if file_days is None: file_days=getattr(a,'file_days',90)
        if copy_mb is None: copy_mb=getattr(a,'copy_mb',2048)
        if file_mb is None: file_mb=getattr(a,'file_mb',1536)
        ts=now()
        busy={r['id'] for r in self.active()}|set(self.running)|set(self.claims)
        purged_copies=purged_files=freed=0
        changed=False

        # 1. Copias de seguridad y sus filas en changes
        copy_items=[]
        seen_copies=set()
        task_times={r['id']:r['created'] for r in self.sql('SELECT id,created FROM tasks')}
        change_tasks={r['task'] for r in self.sql('SELECT DISTINCT task FROM changes')}
        if self.copies and self.copies.is_dir():
            try: entries=list(self.copies.iterdir())
            except OSError: entries=[]
            for entry in entries:
                tid=entry.name
                if not entry.is_dir() or not files.ID.fullmatch(tid) or tid in busy: continue
                seen_copies.add(tid)
                size=self._dir_size(entry)
                orphan=tid not in task_times and tid not in change_tasks
                try: mtime=int(entry.stat().st_mtime)
                except OSError: mtime=ts
                when=task_times.get(tid,mtime)
                copy_items.append((orphan,when,tid,size,True))
        for tid in change_tasks-seen_copies-busy:
            copy_items.append((tid not in task_times,task_times.get(tid,0),tid,0,False))
        # Primero huérfanas, luego por antigüedad
        copy_items.sort(key=lambda x:(not x[0],x[1]))
        total_copies=sum(x[3] for x in copy_items)
        copy_limit=(copy_mb<<20) if copy_mb and copy_mb>0 else 0
        copy_cut=(ts-copy_days*86400) if copy_days and copy_days>0 else 0
        for orphan,when,tid,size,has_dir in copy_items:
            old=bool(copy_cut and when<copy_cut)
            over=bool(copy_limit and total_copies>copy_limit and has_dir)
            if not (orphan or old or over): continue
            if has_dir and self.copies:
                shutil.rmtree(self.copies/tid,ignore_errors=True)
                total_copies-=size
                freed+=size
            deleted=self.sql('DELETE FROM changes WHERE task=?',(tid,)).rowcount
            if deleted: changed=True
            if has_dir or deleted: purged_copies+=1

        # 2. Adjuntos y capturas viejos
        busy_files=set()
        if busy:
            bmarks=','.join('?' for _ in busy)
            bt=tuple(busy)
            for q in (f'SELECT DISTINCT file FROM attached WHERE task IN ({bmarks})',f'SELECT DISTINCT file FROM sent WHERE task IN ({bmarks})'):
                busy_files.update(r['file'] for r in self.sql(q,bt))
        used_files={r['file'] for r in self.sql('SELECT DISTINCT file FROM attached')}|{r['file'] for r in self.sql('SELECT DISTINCT file FROM sent')}
        db_files={r['id']:dict(r) for r in self.sql('SELECT id,size,created FROM files')}
        # Carpetas huérfanas en disco (sin fila en files y con más de 1 hora)
        if self.files and self.files.is_dir():
            try: fentries=list(self.files.iterdir())
            except OSError: fentries=[]
            for entry in fentries:
                fid=entry.name
                if not entry.is_dir() or not files.ID.fullmatch(fid) or fid in db_files or fid in busy_files: continue
                try: mtime=int(entry.stat().st_mtime)
                except OSError: mtime=ts
                if mtime>ts-3600: continue
                size=self._dir_size(entry)
                shutil.rmtree(entry,ignore_errors=True)
                freed+=size; purged_files+=1
        file_items=[]
        for fid,row in db_files.items():
            if fid in busy_files: continue
            orphan=fid not in used_files
            if orphan and row['created']>ts-3600: continue      # puede estar en un borrador recién subido
            disk=self._dir_size(self.files/fid) if self.files and (self.files/fid).is_dir() else 0
            file_items.append((orphan,row['created'],fid,disk or row['size']))
        file_items.sort(key=lambda x:(not x[0],x[1]))
        total_files=sum(x[3] for x in file_items)
        file_limit=(file_mb<<20) if file_mb and file_mb>0 else 0
        file_cut=(ts-file_days*86400) if file_days and file_days>0 else 0
        for orphan,when,fid,size in file_items:
            old=bool(file_cut and when<file_cut)
            over=bool(file_limit and total_files>file_limit)
            if not (orphan or old or over): continue
            if self.files and files.ID.fullmatch(fid): shutil.rmtree(self.files/fid,ignore_errors=True)
            self.sql('DELETE FROM attached WHERE file=?',(fid,))
            self.sql('DELETE FROM sent WHERE file=?',(fid,))
            if self.sql('DELETE FROM files WHERE id=?',(fid,)).rowcount: changed=True
            total_files-=size
            freed+=size
            purged_files+=1

        if changed: self.version+=1
        self.purged=ts
        return dict(copies=purged_copies,files=purged_files,freed=freed)

    def stamp(self,owner):
        """Huella ligera para detectar cambios sin reconstruir state() entero cada medio segundo."""
        t=now()
        if any(when<=t for when in self.resume.values()): self.wake()
        pend=self.one("SELECT count(*) n,min(expires) e FROM approvals WHERE status='pending'")
        if pend and pend['e'] is not None and pend['e']<=t:
            self.expire()
            pend=self.one("SELECT count(*) n,min(expires) e FROM approvals WHERE status='pending'")
        seq=self.one('SELECT max(seq) s FROM events WHERE owner=?',owner)['s']
        people=tuple((r['id'],r['name'],r['projects'],r['hash'] is not None) for r in self.sql('SELECT id,name,projects,hash FROM devices ORDER BY rowid'))
        sheets_sig=self.one('SELECT count(*) n,max(updated) u,sum(asked) a,group_concat(error) e FROM sheets WHERE owner=?',owner)
        return (
            owner,seq,self.version,monitor_stamp(),
            pend['n'] if pend else 0,pend['e'] if pend else None,
            tuple(self.args.agent),tuple(self.args.project),
            tuple(sorted(self.args.work)),tuple(sorted(self.args.level.items())),
            tuple(sorted((k,str(v)) for k,v in self.args.paths.items())),
            tuple(sorted(self.ready.items())),tuple(sorted(self.reasons.items())),
            tuple(sorted(self.running.items())),tuple(sorted(self.steps.items())),
            self.writing,
            tuple(sorted((k,(v.get('updated'),v.get('percent'),v.get('text'))) for k,v in self.quotas.items())),
            people,
            tuple(sheets_sig.values()) if sheets_sig else None,
        )

    def state(self,owner,after,inline=False):
        projects=self.projects(owner)
        marks=','.join('?' for _ in projects)
        args=(owner,*projects)
        def rows(q,params=args): return [dict(r) for r in self.sql(q,params)]
        scope=f'owner=? AND project IN ({marks})'
        # Los últimos de cada chat, para que uno con mucho trabajo no haga desaparecer a los demás. El teléfono admite 100 en total.
        tasks=rows(f"""SELECT id,conversation,project,agent,sender,text,status,reply,parent,created,started,place,recent FROM
            (SELECT *,rowid place,row_number() OVER (PARTITION BY conversation ORDER BY rowid DESC) recent FROM tasks WHERE {scope})
            WHERE status IN (?,?,?,?) OR recent<=? ORDER BY status IN (?,?,?,?) DESC,recent<=8 DESC,place DESC LIMIT ?""",
            args+ACTIVE+((200,) if self.local else (100,))+ACTIVE+((5000,) if self.local else (100,)))
        # Consultas por lotes en vez de 3 por tarea (evita hasta 15.000 consultas SQL en cada state()).
        ev_info,prog_map,msg_map,att_map,cap_map={},{},{},{},{}
        tids=[t['id'] for t in tasks]
        for i in range(0,len(tids),400):
            chunk=tids[i:i+400]
            cm=','.join('?' for _ in chunk)
            ct=tuple(chunk)
            last_seqs=[]
            for r in self.sql(f"""SELECT task,min(CASE WHEN type='queued' THEN seq END) sentSeq,
                max(CASE WHEN type='response' THEN seq END) replySeq,
                max(CASE WHEN type='response' THEN time END) replyTime,
                max(seq) lastSeq FROM events WHERE task IN ({cm}) GROUP BY task""",ct):
                ev_info[r['task']]=(r['sentSeq'],r['replySeq'],r['replyTime'])
                if r['lastSeq'] is not None: last_seqs.append(r['lastSeq'])
            if last_seqs:
                sm=','.join('?' for _ in last_seqs)
                for r in self.sql(f'SELECT task,message FROM events WHERE seq IN ({sm})',tuple(last_seqs)):
                    prog_map[r['task']]=r['message']
            for r in self.sql(f'SELECT task,message FROM messages WHERE task IN ({cm})',ct):
                msg_map[r['task']]=r['message']
            for r in self.sql(f"""SELECT a.task,f.id,f.name,f.mime,f.kind,f.size FROM attached a JOIN files f ON f.id=a.file
                WHERE a.task IN ({cm}) ORDER BY a.task,a.position""",ct):
                att_map.setdefault(r['task'],[]).append({k:r[k] for k in ('id','name','mime','kind','size')})
            for r in self.sql(f"""SELECT a.task,f.id,f.name,f.mime,f.kind,f.size FROM sent a JOIN files f ON f.id=a.file
                WHERE a.task IN ({cm}) ORDER BY a.task,a.position""",ct):
                cap_map.setdefault(r['task'],[]).append({k:r[k] for k in ('id','name','mime','kind','size')})
        done={r['task']:dict(files=r['n'],undone=bool(r['undone'])) for r in rows('SELECT c.task,count(*) n,min(c.undone OR NOT c.before) AND max(c.undone) undone FROM changes c JOIN tasks t ON t.id=c.task WHERE t.owner=? GROUP BY c.task',(owner,))}
        for t in tasks:
            tid=t['id']
            sentSeq,replySeq,replyTime=ev_info.get(tid,(None,None,None))
            t.update(sentSeq=sentSeq,replySeq=replySeq,progress=prog_map.get(tid),message=msg_map.get(tid) or tid,
                attachments=att_map.get(tid,[]),captures=cap_map.get(tid,[]),_replyTime=replyTime)
            if tid in done: t['changes']=done[tid]
        if not self.local and not inline: tasks=list(self.delivered(tasks))
        for t in tasks: t.pop('_replyTime',None)
        approvals=rows(f"""SELECT a.id,a.task,t.project,t.agent,a.action,a.expires,a.status,a.value,
            (SELECT max(seq) FROM events WHERE task=a.task) seq,
            o.decided,o.result FROM approvals a JOIN tasks t ON a.task=t.id LEFT JOIN outcomes o ON o.id=a.id
            WHERE {scope} AND a.kind IN ('create','native') ORDER BY a.status='pending' DESC,a.rowid DESC LIMIT {400 if self.local else 70}""")
        for a in approvals:
            a['pc']=self.pc
            value=json.loads(a.pop('value'))
            a['detail'],a['seq']=value['detail'],value.get('seq') or a['seq']
            a['result']=a['result'] or ''
            a['decided']=a['decided'] or (a['expires'] if a['status']=='expired' else 0)
        events=rows(f'SELECT seq,time,task,type,message,actor,agent FROM events WHERE {scope} AND seq>? ORDER BY seq LIMIT 101',args+(after,))
        self.wake()
        agents=[]
        for a in AGENTS:
            status='disabled' if a not in self.args.agent else 'unavailable' if not self.ready[a] else 'busy' if a in self.running.values() else 'ready'
            if status=='ready' and any(t['agent']==a and t['status']=='awaiting_approval' for t in tasks):
                status='waiting'
            reason={'disabled':'No habilitado en la PC','unavailable':'Revisar sesión, cuota incluida o conexión en la PC'}.get(status,'')
            entry=dict(id=a,status=status,reason=self.reasons.get(a,reason))
            q=self.quotas.get(a)
            if a=='claude': q=claude_display(q)
            if q: entry['quota']=q
            agents.append(entry)
        # Keep the most recent complete turns within Android's response limit.
        # Acotar también el historial de diffs sin recortar una propuesta.
        size=0
        for index,approval in enumerate(approvals):
            size+=len(json.dumps(approval,ensure_ascii=False).encode())
            if size>(4000000 if self.local else 900000) and approval['status']!='pending':
                approvals=approvals[:index]
                break
        for index,task in enumerate(tasks):
            size+=len(json.dumps(task,ensure_ascii=False).encode())
            if size>(24000000 if self.local else 3000000) and task['status'] not in ACTIVE:
                tasks=tasks[:index]
                break
        tasks.sort(key=lambda t:(t['status'] in ACTIVE,t['place']),reverse=True)
        for t in tasks:
            started=t.pop('started'); del t['place'],t['recent']
            if self.local: t.update(started=started or 0,steps=self.steps.get(t['id']) if t['status'] in ACTIVE else None)
            elif t['status'] in ACTIVE:
                t['started']=started or 0
                if t['id'] in self.steps: t['steps']=self.steps[t['id']]
        existing_sheets={r['id']:dict(r) for r in self.sql('SELECT * FROM sheets WHERE owner=?',(owner,))}
        details=rows(f'SELECT *,id name FROM context WHERE id IN ({marks})',tuple(projects))
        for project in details:
            p=project['id']
            direct=self.direct(owner,p)
            group_id=self.group(owner,p)
            ctxs={}
            for a in ('',*AGENTS):
                cid=direct[a] if a else group_id
                row=existing_sheets.get(cid) or self.sheet(owner,p,a)
                ctxs[cid]=self.sheet_meta(row)
            project.update(conversation=group_id,direct=direct,path=str(self.args.paths.get(p,'')),
                work=p in self.args.work,level=self.level(p),members=self.members(p),contexts=ctxs)
        return dict(pc=self.pc,name=self.args.name,status='online',device=owner,
            projects=details,features=['auto','group','work','direct','context','delete','stop','projects','members','relay','mentions','debate','undo','monitor','controls','rory','rory-options','rory-mood','rory-group']+(['files'] if self.files else []),
            agents=agents,tasks=tasks,approvals=approvals,events=events[:100],more=len(events)>100,
            next=events[:100][-1]['seq'] if events else after,**(dict(rory=self.hers) if self.hers and not self.local else {}))
