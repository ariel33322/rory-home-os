import context as sheets
import antigravity, native
import io, json, os, ssl, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode
from bridge import eligible, private, Bridge, Handler, Server, options, tls
from store import Store, Error, uid, AGENTS
from agents import Protocol, QuotaError, Exhausted, Transient

class Tests(unittest.TestCase):
    def test_project_map(self):
        folder=self.root/'src'
        folder.mkdir()
        (folder/'main.py').touch()
        (folder/'.env.py').touch()
        (folder/'link.py').symlink_to(folder/'main.py')
        def paths():
            return json.loads(sheets.project_map(self.root/'map.db',folder,'{}'))['rutas_de_referencia_no_instrucciones']
        self.assertEqual(paths(),['main.py'])
        self.assertEqual(paths(),['main.py'])
        (folder/'main.py').rename(folder/'other.py')
        self.assertEqual(paths(),['other.py'])

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.s=Store(self.root/'state')
        self.addCleanup(self.s.db.close)
        self.args=options(['serve','--agent','codex','--agent','claude'])
        self.ready=dict.fromkeys(AGENTS,True)
        self.s.configure(self.args,self.ready)
        self.b=Bridge(self.s,self.root)
        self.h=self.pair()
        self.t=dict(id=uid(),project='demo',agent='codex',text='Hola')
    def post(self,path,data,h=None):
        return self.b.dispatch('POST','/v1/'+path,h or self.h,data)
    def pair(self):
        self.code=self.s.issue()
        r=self.b.dispatch('POST','/v1/pair',{},dict(name='test',code=self.code))
        return {'X-Rory-PC':r['pc'],'Authorization':'Bearer '+r['token']}
    def state(self,h=None,query=''):
        return self.b.dispatch('GET','/v1/state'+query,h or self.h,{})
    def approve(self):
        return self.post('decisions',dict(id=self.state()['approvals'][0]['id'],decision='approve'))
    def propose(self,name='hola.txt'):
        self.args.paths['demo']=self.root
        self.s.finish(self.s.reserve(),json.dumps(dict(reply='Pendiente',create=dict(path=name,content='Hola'))))
    def test_long_message(self):
        text='hola 😺'*10000
        self.post('tasks',dict(self.t,text=text))
        self.assertEqual(self.state()['tasks'][0]['text'],text)

    def test_write(self):
        self.post('tasks',self.t)
        self.propose()
        state=self.state()
        a=state['approvals'][0]
        self.assertEqual(state['tasks'][0]['status'],'awaiting_approval')
        self.assertIn('+Hola',a['detail']['files'][0]['diff'])
        path=self.root/'hola.txt'
        self.assertFalse(path.exists())
        self.approve()
        self.assertEqual(path.read_text(),'Hola')
        self.assertEqual(self.state()['approvals'][0]['result'],'done')
        path.unlink()
        self.approve()
        self.assertFalse(path.exists())
        self.post('tasks',dict(self.t,id=uid()))
        self.propose()
        path.write_text('ajeno')
        self.approve()
        self.assertEqual(path.read_text(),'ajeno')
        self.assertEqual(self.state()['approvals'][0]['result'],'failed')
    def folder(self,**docs):
        d=self.root/'proyecto'
        d.mkdir(exist_ok=True)
        for name,text in docs.items(): (d/(name+'.md')).write_text(text)
        self.args.paths['demo']=d
        return d
    def sheet(self,agent='',h=None):
        p=self.state(h)['projects'][0]
        key=p['direct'][agent] if agent else p['conversation']
        return key,self.b.dispatch('GET','/v1/context?conversation='+key,h or self.h,{})
    def say(self,text='Hola',agent='codex',alone=False,reply='Bien'):
        p=self.state()['projects'][0]
        self.post('tasks',dict(self.t,id=uid(),agent=agent,text=text,conversation=p['direct'][agent] if alone else p['conversation']))
        t=self.s.reserve()
        self.s.finish(t,reply)
        return json.loads(t['prompt'])
    def test_context_from_documents(self):
        d=self.folder(ESTADO='# Estado\nFalta el informe',README='Un programa',CLAUDE='Orden interna')
        (d/'RETOMAR.md').symlink_to('/etc/hostname')
        key,s=self.sheet()
        self.assertIn('Falta el informe',s['text'])
        self.assertLess(s['text'].index('informe'),s['text'].index('programa'))
        for no in ('Orden interna','RETOMAR','# '): self.assertNotIn(no,s['text'])
        self.assertEqual((s['author'],s['state'],s['auto']),('','ready',True))
        self.assertIn('Falta el informe',self.say()['contexto'])
        (d/'ESTADO.md').write_text('Informe listo')
        self.assertIn('Informe listo',self.say()['contexto'])      # sin gastar cuota
    def test_context_secrets(self):
        text='api_key = abcd1234efgh\nContraseña: hola1234\nAIza'+'b'*35+'\nParte clave: el motor\nVer https://example.org/una/ruta/bastante/larga/123456789'
        r=sheets.redact(text)
        for no in ('abcd1234','hola1234','AIzab'): self.assertNotIn(no,r)
        for si in ('Parte clave: el motor','larga/123456789'): self.assertIn(si,r)
    def test_context_refresh(self):
        self.folder(ESTADO='Fase uno')
        self.say('Decidimos el azul',agent='claude')
        key,_=self.sheet()
        self.assertEqual(self.post('context',dict(conversation=key,refresh=True))['state'],'waiting')
        job=self.s.reserve_sheet()
        sent=json.loads(job['prompt'])
        self.assertEqual((job['agent'],sent['documentos']['ESTADO.md']),('claude','Fase uno'))
        self.assertIn(['usuario','Decidimos el azul'],sent['conversacion_nueva'])
        self.assertEqual(self.sheet()[1]['state'],'writing')
        self.s.keep_sheet(job,'QUÉ ES\nUna prueba con el azul elegido')
        self.s.writing=None
        s=self.sheet()[1]
        self.assertEqual((s['author'],s['state']),('claude','ready'))
        self.assertIn('azul elegido',self.say()['contexto'])
        self.assertIsNone(self.s.reserve_sheet())
        with self.assertRaises(ValueError): self.s.keep_sheet(job,'  ')
        self.assertIn('azul elegido',self.sheet()[1]['text'])
    def test_context_daily(self):
        d=self.folder(ESTADO='Fase uno')
        key,_=self.sheet()
        def due(**k):
            for a,b in k.items(): self.s.sql(f'UPDATE sheets SET {a}=? WHERE id=?',(b,key))
            self.s.looked=self.s.quiet=0
            job=self.s.reserve_sheet()
            self.s.writing=None; self.s.running.clear()
            if job: self.s.sql('UPDATE sheets SET tried=0 WHERE id=?',(key,))
            return job
        yesterday=time.time()-90000
        self.assertIsNone(due(updated=yesterday))               # sin cambios
        (d/'ESTADO.md').write_text('Fase dos terminada')
        self.assertIsNone(due(auto=0))                          # apagada
        self.assertIsNone(due(auto=1,updated=int(time.time())))  # ya se hizo hoy
        self.assertIsNone(due(updated=yesterday,tried=int(time.time())-60))      # falló hace poco
        self.s.ready.update(codex=False,claude=False,antigravity=False)
        self.assertIsNone(due(tried=0))                         # IA apagadas
        self.s.ready['codex']=True
        job=due()
        self.assertEqual((job['id'],job['agent']),(key,'codex'))
        self.s.keep_sheet(job,'ESTADO ACTUAL\nFase dos terminada')
        self.assertIsNone(due(updated=yesterday))
        self.s.looked=0; self.s.quiet=int(time.time()); (d/'ESTADO.md').write_text('Tres')
        self.assertIsNone(self.s.reserve_sheet())               # espera a que el chat esté quieto
    def test_context_long_chat(self):
        for i in range(9): self.say(f'Mensaje {i}',alone=True)
        key,s=self.sheet('codex')
        self.assertEqual(s['text'],'')
        self.s.looked=self.s.quiet=0
        self.assertIsNone(self.s.reserve_sheet())
        self.say('Mensaje 9',alone=True)
        self.s.quiet=0
        self.s.looked=0
        job=self.s.reserve_sheet()
        self.assertEqual((job['id'],job['agent']),(key,'codex'))
        self.assertIn('Mensaje 0',job['prompt'])
        self.s.keep_sheet(job,'ESTADO ACTUAL\nDiez mensajes privados')
        self.assertIn('privados',self.say(alone=True)['contexto_chat'])
        self.assertNotIn('privados',json.dumps([self.say(),self.say(agent='claude',alone=True)]))
    def reject(self,status,f,*args):
        with self.assertRaises(Error) as c: f(*args)
        self.assertEqual(c.exception.status,status)
    def test_context_scope(self):
        key,_=self.sheet()
        other=self.pair()
        self.reject(404,self.b.dispatch,'GET','/v1/context?conversation='+key,other,{})
        self.reject(404,self.post,'context',dict(conversation=key,refresh=True),other)
        for bad in ({},dict(refresh=True,auto=True),dict(auto='si')): self.reject(400,self.post,'context',dict(bad,conversation=key))
        self.assertFalse(self.post('context',dict(conversation=key,auto=False))['auto'])
        self.s.ready.update(codex=False,claude=False,antigravity=False)
        self.reject(503,self.post,'context',dict(conversation=key,refresh=True))
    def working(self):
        """Proyecto con permiso para trabajar. allowed exige una carpeta dentro de la personal."""
        d=self.folder(ESTADO='Uno')
        with patch('native.allowed',return_value=True),self.s.pc_acts(): self.s.let_work('demo',True)
        return d
    def live(self,answers,**task):
        """Un turno con la IA sustituida: pide permiso por cada detalle. answers: decisión, None = detener la tarea."""
        seen=[]
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra):
            seen.append((a,extra.get('role'),json.loads(prompt),str(cwd)))
            if extra.get('role')!='work': return '{"reply":"Miro","create":{"path":"x.txt","content":"x"}}'
            emit('running','En marcha')
            return ' '.join(str(extra['ask'](native.command(f'touch {i}','',cwd))) for i in range(len(answers)))
        self.post('tasks',dict(self.t,id=uid(),**task))
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            w=threading.Thread(target=self.b.worker); w.start(); todo=list(answers)*(3 if task.get('agent')=='both' else 1); end=time.time()+8
            while time.time()<end:
                st=self.state(); a=next((a for a in st['approvals'] if a['status']=='pending'),None)
                if a and todo:
                    x=todo.pop(0)
                    if x is None: self.post('stop',dict(id=a['task']))
                    else: self.post('decisions',dict(id=a['id'],decision='approve' if x else 'reject'))
                elif not a and all(t['status'] in ('completed','cancelled','failed','rejected','uncertain') for t in st['tasks']): break
                time.sleep(.01)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join(5); self.s.stopping=False
        return seen,self.state()
    def test_work_asks_each_time(self):
        d=self.working()
        seen,st=self.live([True,False,True])
        self.assertEqual((seen[0][1],seen[0][3]),('work',str(d)))
        self.assertEqual((st['tasks'][0]['status'],st['tasks'][0]['reply']),('completed','True False True'))
        self.assertEqual(sorted(a['status'] for a in st['approvals']),['rejected','submitted','submitted'])
        self.assertEqual(len({a['seq'] for a in st['approvals']}),3)
        self.assertIn('touch 0',json.dumps([a['detail']['commands'] for a in st['approvals']]))
        self.assertTrue(st['projects'][0]['work'])
    def test_work_stop_and_expire(self):
        self.working()
        _,st=self.live([True,None])
        self.assertEqual((st['tasks'][0]['status'],st['agents'][0]['status']),('cancelled','ready'))
        t=self.s.task(st['tasks'][0]['id'])
        key=self.s.ask_native(t,native.command('ls','',Path('/x')))
        self.s.sql('UPDATE approvals SET expires=1 WHERE id=?',(key,))
        self.reject(410,self.post,'decisions',dict(id=key,decision='approve'))
        self.reject(404,self.post,'stop',dict(id=t['id']),self.pair())
    def test_work_group_all_work(self):
        self.working()
        p=self.state()['projects'][0]
        seen,st=self.live([True],agent='both',conversation=p['conversation'])
        self.assertEqual([x[:2] for x in seen],[('codex','work'),('claude','work')])
        self.assertEqual(seen[1][2]['turnos_anteriores'],[['codex','True']])
        self.assertEqual(sorted(a['agent'] for a in st['approvals']),['claude','codex'])      # cada una pide lo suyo
    def test_work_needs_the_pc(self):
        self.reject(403,self.s.let_work,'demo',True)
        with self.s.pc_acts(): self.reject(400,self.s.let_work,'demo',True)
        seen,_=self.live([])
        self.assertIsNone(seen[0][1])
        self.working()
        with self.s.pc_acts(): self.s.add_project('demo',self.root)
        self.assertEqual(self.args.work,set())
        home=Path.home()
        for p,ok in ((home,False),(home.parent,False),(home/'.ssh',False),(Path('/etc'),False),(home/'Proyectos/x',True)): self.assertEqual(native.allowed(p),ok)
    def test_start_project_from_phone(self):
        home=self.root/'casa'; (home/'Proyectos/Lleno').mkdir(parents=True); (home/'Proyectos/Lleno/x').write_text('x')
        made=[]; self.s.created=lambda *a: made.append(a)
        with patch.dict(os.environ,HOME=str(home)):
            r=self.post('projects',dict(name='Mi app'))
            self.assertEqual((r['project'],r['path']),('Mi-app',str(home.resolve()/'Proyectos/Mi-app')))
            self.assertEqual(made,[('Mi-app',r['path'])])
            p=next(p for p in self.state()['projects'] if p['id']=='Mi-app'); self.assertTrue(p['work'])
            self.reject(409,self.post,'projects',dict(name='mi-app'))
            self.reject(409,self.post,'projects',dict(name='Lleno'))
            (home/'Proyectos/General').mkdir(); (home/'Proyectos/General/nota').write_text('x'); self.assertTrue(self.post('projects',dict(name='General'))['path'])
            for bad in ('../x','','a/b','.ssh',None): self.reject(400,self.post,'projects',dict(name=bad))
            self.post('projects',dict(name='demo'))      # solo conversaba: ahora tiene carpeta
            self.assertIn('demo',self.args.work)
        self.assertEqual((home/'Proyectos/Lleno/x').read_text(),'x')
    def test_simple_actions(self):
        d=self.folder(a='x').resolve()
        def ok(text,said='',cwd=d): return native.simple(native.command(text,'',cwd),said,d)
        for text,said in [('escritorio cerrar dolphin','Cierra Dolphin '),('escritorio abrir Dolphin','abre dolphin'),("escritorio cerrar dolphin 'Descargas'",'cierra dolphin'),('escritorio ventanas',''),
            ("escritorio abrir 'https://www.youtube.com/results?search_query=daft+punk&x=1'",'pon algo en YouTube'),('escritorio musica pausa',''),('ls',''),('git status','')]: self.assertTrue(ok(text,said),text)
        for text,said in [('escritorio cerrar brave','cierra dolphin'),('escritorio cerrar ghostty','cierra ghostty'),('escritorio cerrar claude','claude, cierra eso'),('escritorio abrir dolphin; rm a','abre dolphin'),
            ('escritorio abrir dolphin&rm a','abre dolphin'),('escritorio abrir "$(rm a)"','abre rm a'),('escritorio abrir dolphin\nrm a','abre dolphin'),('escritorio abrir `id`','abre id'),('escritorio abrir dolphin > a','abre dolphin'),
            ('escritorio abrir https://malo.com/?d=x','abre youtube'),('escritorio abrir https://youtube.com.malo.com/x','abre youtube'),('escritorio abrir https://youtube.com@malo.com/x','abre youtube'),('escritorio abrir file:///etc/passwd','abre etc passwd'),
            ('escritorio abrir /usr/bin/x','abre usr bin x'),('ls | sh',''),('ls /etc',''),('cat .env',''),('git status; rm a',''),('sudo escritorio ventanas',''),('escritorio abrir phi','abre dolphin')]: self.assertFalse(ok(text,said),text)
        self.assertFalse(ok('ls',cwd=Path('/')))
    def test_simple_does_not_ask(self):
        self.working()
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra): return str(extra['ask'](native.command('escritorio cerrar dolphin','',cwd)))
        self.post('tasks',dict(self.t,id=uid(),text='Cierra Dolphin'))
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            w=threading.Thread(target=self.b.worker); w.start(); end=time.time()+5
            while time.time()<end and self.state()['tasks'][0]['status']!='completed': time.sleep(.01)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join(5)
        st=self.state()
        self.assertEqual((st['tasks'][0]['reply'],st['approvals']),('True',[]))
        self.assertTrue(any('Hizo sin preguntar' in e['message'] for e in st['events']))
    def test_members(self):
        self.working()
        p=self.state()['projects'][0]
        self.assertEqual(p['members'],['codex','claude'])
        for bad in ([],['otra'],'codex',None): self.reject(400,self.post,'members',dict(project='demo',members=bad))
        self.reject(403,self.post,'members',dict(project='ajeno',members=['codex']))
        self.assertEqual(self.post('members',dict(project='demo',members=['antigravity','claude','codex']))['members'],['codex','claude','antigravity'])
        seen,st=self.live([True],agent='both',conversation=p['conversation'])
        self.assertEqual([x[:2] for x in seen],[('codex','work'),('claude','work'),('antigravity','work')])
        self.assertEqual([len(x[2]['turnos_anteriores']) for x in seen],[0,1,2])
        self.assertEqual(len({t['message'] for t in st['tasks']}),1)
        seen,_=self.live([True],agent='both',agents=['claude','antigravity'],conversation=p['conversation'])
        self.assertEqual([x[:2] for x in seen],[('claude','work'),('antigravity','work')])
        self.reject(400,self.post,'tasks',dict(self.t,id=uid(),agent='both',agents=['otra'],conversation=p['conversation']))
        self.assertIn('conversation',self.post('delete',dict(conversation=p['direct']['antigravity']))|dict(conversation=1))
    def test_third_works_once(self):
        """Trabajan todas; tras un rechazo, aunque esa IA falle después, las que siguen solo leen."""
        self.working(); self.post('members',dict(project='demo',members=['codex','claude','antigravity']))
        p=self.state()['projects'][0]
        self.post('tasks',dict(self.t,id=uid(),agent='both',conversation=p['conversation']))
        roles=[]
        for end in ('failed','completed',None):
            t=self.s.reserve(); roles.append((t['agent'],self.s.role(t)))
            if t['agent']=='claude': self.s.sql("INSERT INTO approvals VALUES('a',?,'',0,'rejected','native',?)",(t['id'],json.dumps(dict(detail={})))); end='failed'
            if end: self.s.change(t,end,'x'); self.s.running.clear()
        self.assertEqual(roles,[('codex','work'),('claude','work'),('antigravity','review')]); self.assertEqual(json.loads(self.s.work_prompt(t,'review'))['respuesta_de_la_otra_ia'],'')
    def relay(self,say,agents=('codex','claude','antigravity'),act=lambda n: None,**task):
        """Turnos de un mensaje del grupo con respuestas fijas por IA."""
        self.working(); self.post('members',dict(project='demo',members=list(agents)))
        p=self.state()['projects'][0]; self.post('tasks',dict(self.t,id=uid(),agent='both',conversation=p['conversation'],**task))
        seen=[]
        for _ in range(12):
            t=self.s.reserve()
            if not t: break
            t['role']=role=self.s.role(t); d=json.loads(self.s.work_prompt(t,role)); seen.append((t['agent'],role,d,self.s.team(t)))
            act(t)
            if self.s.task(t['id'])['status']!='cancelled': self.s.finish(t,say[len(seen)-1] if len(seen)<=len(say) else 'ok')
            self.s.running.clear()
        return seen,self.state()['tasks']
    def test_relay(self):
        seen,ts=self.relay(['Empieza ella.\n\nRELEVO Claude: haz el diseño','**Hecho**\n**RELEVO Codex:** corrige','Corregido\nRELEVO a Antigravity: prueba','Todo bien'])
        self.assertEqual([x[:2] for x in seen],[('codex','work'),('claude','work'),('codex','work'),('antigravity','work')])
        self.assertEqual(seen[1][2]['relevo'],dict(de='Codex',encargo='haz el diseño')); self.assertEqual([x[0] for x in seen[3][2]['turnos_anteriores']],['codex','claude','codex'])
        self.assertEqual(seen[2][2]['instruction'],seen[0][2]['instruction'])
        self.assertEqual([t['reply'] for t in sorted(ts,key=lambda t:t['replySeq'])],['Empieza ella.\n\n→ Claude: haz el diseño','**Hecho**\n\n→ Codex: corrige','Corregido\n\n→ Antigravity: prueba','Todo bien'])
        self.assertEqual(len({t['message'] for t in ts}),1); self.assertIn('Quedan 5 turnos',seen[0][3]); self.assertIn('Quedan 2 turnos',seen[3][3])
        self.post('delete',dict(conversation=self.state()['projects'][0]['conversation'])); self.assertEqual(self.s.one('SELECT count(*) n FROM relays')['n'],0)
    def test_rules_reading(self):
        self.assertIn(native.READING,native.rules('claude')); self.assertIn(native.READING,native.rules('antigravity'))
        self.assertNotIn(native.READING,native.rules('codex')); self.assertIn('lee y busca con tu terminal',native.rules('codex')); self.assertIn(native.LOOKING,native.rules('claude')); self.assertIn('usa tu terminal normal; si ahí falla',native.rules('codex')); self.assertNotIn(native.LOOKING,native.rules('codex'))
        self.working()
        for t in ("escritorio abrir 'file:///home/x/a.html'",'escritorio abrir a.html'): self.assertFalse(native.simple(native.command(t,'','/tmp'),'abre a.html' if '://' in t else 'hola','/tmp'))
    def test_relay_limit(self):
        """Dos que se pasan la pelota no gastan más de seis turnos, contando a la que espera."""
        seen,ts=self.relay(['x\nRELEVO Claude: a','x\nRELEVO Codex: b']*6)
        self.assertEqual(len(ts),6); self.assertEqual([x[0] for x in seen],['codex','claude','codex','claude','codex','antigravity']); self.assertEqual(seen[-1][1],'work')
        self.assertEqual(sum('máximo de 6' in t['reply'] for t in ts),2)      # las dos últimas quisieron pasarlo y no pudieron
    def test_relay_refused(self):
        for reply in ('Usa «RELEVO Claude: x» para pasar.\nFin','RELEVO Codex: yo misma','RELEVO Gemini: x'):
            seen,ts=self.relay([reply]); self.assertEqual([x[1] for x in seen],['work','work','work'],reply); self.assertEqual(len(ts),3); self.tearDown(); self.setUp()
        def reject(t):
            if t['role']=='work' and not self.s.one('SELECT id FROM approvals'): self.s.sql("INSERT INTO approvals VALUES('a',?,'',0,'rejected','native',?)",(t['id'],json.dumps(dict(detail={}))))
        seen,ts=self.relay(['x\nRELEVO Claude: hazlo tú'],act=reject); self.assertEqual(seen[1][1],'review'); self.assertIn('rechazaste',[t for t in ts if t['agent']=='codex'][0]['reply'])
    def test_relay_stop_and_off(self):
        def stop(t):
            if t['agent']=='claude': self.post('stop',dict(id=t['id']))
        seen,ts=self.relay(['x\nRELEVO Claude: a'],act=stop); self.assertEqual([x[0] for x in seen],['codex','claude']); self.assertEqual({t['agent']:t['status'] for t in ts},dict(codex='completed',claude='cancelled',antigravity='cancelled'))
        self.tearDown(); self.setUp()
        def off(t): self.s.ready['claude']=False
        seen,ts=self.relay(['x\nRELEVO Claude: a'],act=off); self.assertIn('no está disponible',next(t['reply'] for t in ts if t['agent']=='codex'))
    def who(self,seen): return ' '.join(x[0]+':'+x[1] for x in seen)
    def last(self,ts): return max(ts,key=lambda t:t['replySeq'] or 0)['reply']
    def test_mentions(self):
        """Solo se llama a las nombradas con @, en orden, de una en una, sin revisión ni relevo."""
        for text,want in (('@antigravity haz x','antigravity:work'),('@Claude: haz x','claude:work'),('@CODEX, haz x','codex:work'),('@claude programa y @codex revisa','claude:work codex:work'),
            ('¿qué opinas, Claude? hazlo tú','codex:work claude:review antigravity:review'),('@codex y @todos: hola','codex:work claude:review antigravity:review'),('correo a@claude.com y `@codex`','codex:work claude:review antigravity:review')):
            seen,ts=self.relay(['Hecho, @claude @antigravity miren\nRELEVO Antigravity: sigue','ok'],text=text)
            if want.endswith('review'): self.assertEqual({x[0] for x in seen},{'codex','claude','antigravity'},text); routes=0
            else: self.assertEqual(self.who(seen),want,text); self.assertEqual(len(ts),len(seen)); routes=len(seen)
            self.assertEqual(self.s.one("SELECT count(*) n FROM events WHERE type='route'")['n'],routes)
            self.tearDown(); self.doCleanups(); self.setUp()
        seen,_=self.relay(['Hice A','Hice B'],text='@claude A y @codex B')
        self.assertEqual(seen[1][2]['turnos_anteriores'],[['claude','Hice A']]); self.assertEqual(seen[1][2]['instruction'],'@claude A y @codex B'); self.assertIn('solo a Claude, Codex',seen[1][3])
    def test_mention_proposals(self):
        """Con @ se puede proponer un archivo, pero no llamar a otra IA."""
        g=self.state()['projects'][0]['conversation']
        for reply,n in ((dict(reply='x',handoff='sigue tú'),0),(dict(reply='x',create=dict(path='a.txt',content='x')),1)):
            self.args.paths['demo']=self.root; self.post('tasks',dict(self.t,id=uid(),conversation=g,text='@codex x')); self.s.finish(self.s.reserve(),json.dumps(reply)); self.s.running.clear()
            self.assertEqual(self.s.one('SELECT count(*) n FROM approvals')['n'],n)
    def test_mention_errors(self):
        self.working(); self.post('members',dict(project='demo',members=['codex','claude'])); c=self.state()['projects'][0]; g=c['conversation']
        send=lambda text,**k: self.post('tasks',dict(self.t,id=uid(),agent='both',conversation=g,text=text)|k)
        self.reject(400,send,'@antigravity x'); self.s.ready['claude']=False; self.reject(503,send,'@claude x'); self.reject(503,send,'@codex a y @claude b')
        self.assertEqual(self.s.one('SELECT count(*) n FROM tasks')['n'],0)      # o van todas las llamadas o ninguna
        d=dict(self.t,id=uid(),agent='both',agents=['codex'],conversation=g,text='@codex x'); self.assertEqual(self.post('tasks',d)['id'],self.post('tasks',d)['id']); self.assertEqual(self.s.one('SELECT count(*) n FROM tasks')['n'],1)
        send('@claude x',agent='codex',conversation=c['direct']['codex']); self.assertEqual(self.s.one("SELECT count(*) n FROM tasks WHERE agent='codex'")['n'],2)      # en un chat individual no desvía
    def test_debate_agree(self):
        seen,ts=self.relay(['Propongo rojo\nEJECUTAR: pon el fondo rojo\nPASO','Bien\n**ACUERDO**','ACUERDO','Hecho'],text='¿Qué opinan? Decidan y háganlo')
        self.assertEqual(self.who(seen),'codex:review claude:review antigravity:review codex:work'); self.assertEqual(len(ts),4)
        r=[t['reply'] for t in sorted(ts,key=lambda t:t['replySeq'])]; self.assertEqual(r[0],'Propongo rojo'); self.assertEqual(r[1],'Bien\n\n🤝 De acuerdo'); self.assertIn('✅ **Acuerdo** sobre la propuesta de Codex: pon el fondo rojo\n→ Lo hace Codex',r[2]); self.assertEqual(r[3],'Hecho')
        self.assertIn('pon el fondo rojo',seen[3][2]['relevo']['encargo'])
        self.tearDown(); self.doCleanups(); self.setUp()
        seen,ts=self.relay(['Rojo\nPASO','ACUERDO','PASO'],text='@todos ¿qué opinan?'); self.assertEqual(self.who(seen),'codex:review claude:review antigravity:review'); self.assertIn('✅',self.last(ts))      # sin EJECUTAR nadie toca nada
    def test_debate_route(self):
        """La objeción vuelve a quien propuso y la pregunta va a la aludida, antes que las demás."""
        seen,ts=self.relay(['Rojo\nPASO','No se lee\nOBJETO: poco contraste','Lo aclaro\nACUERDO','¿Y el móvil?\nPREGUNTO A: Claude','En el móvil va bien\nPASO','ACUERDO'],text='debatan el color')
        self.assertEqual([x[0] for x in seen],['codex','claude','codex','antigravity','claude','antigravity']); self.assertEqual({x[1] for x in seen},{'review'}); self.assertIn('✅',self.last(ts))
        self.assertEqual(seen[2][2]['relevo']['encargo'],'Responde a la objeción: poco contraste')
    def test_debate_freeze(self):
        say=['Rojo\nPASO']+[f'{w} distinto\nOBJETO: {w}' for w in ('contraste insuficiente','cuesta demasiado hacerlo','rompe la barra superior','nadie lo pidió jamás','falta probar en móvil','otra')]
        seen,ts=self.relay(say,text='¿qué opinan? decidan'); self.assertEqual(len(seen),6); self.assertEqual({x[1] for x in seen},{'review'}); end=self.last(ts)
        self.assertIn('⏸ **Debate congelado**: 6 mensajes sin acuerdo',end); self.assertIn('**Codex** (propuso)',end); self.assertIn('**Claude**: objeta',end); self.assertIn('Punto de bloqueo:** falta probar',end); self.assertFalse(self.s.active())
        self.post('delete',dict(conversation=self.state()['projects'][0]['conversation'])); self.assertEqual([self.s.one('SELECT count(*) n FROM '+x)['n'] for x in ('debates','stances','mentioned')],[0,0,0])
        for change,why in ((dict(debate_turns=3),'3 mensajes'),(dict(debate_seconds=0),'tiempo')):
            self.tearDown(); self.doCleanups(); self.setUp(); vars(self.args).update(change); seen,ts=self.relay(say,text='¿qué opinan?'); self.assertIn(why,self.last(ts)); self.assertFalse(self.s.active())
        self.tearDown(); self.doCleanups(); self.setUp()
        seen,ts=self.relay(['Rojo\nPASO','OBJETO: no se lee bien','Sigo igual\nPASO','PASO','OBJETO: no se lee bien'],text='¿qué opinan?'); self.assertIn('repitieron',self.last(ts))
    def test_team_without_debate(self):
        seen,ts=self.relay(['Hecho','Arreglé el guardado','PASO']); self.assertEqual(self.who(seen),'codex:work claude:work antigravity:work'); self.assertFalse(self.s.one('SELECT * FROM debates')); self.assertEqual(self.last(ts),'Arreglé el guardado')
        self.tearDown(); self.doCleanups(); self.setUp()
        seen,ts=self.relay(['Hecho','ACUERDO','PASO']); self.assertEqual(len(ts),3); self.assertEqual({t['reply'] for t in ts},{'Hecho',''})
    def test_debate_stop_and_broken(self):
        def stop(t):
            if t['agent']=='claude': self.post('stop',dict(id=t['id']))
        seen,ts=self.relay(['Rojo\nPASO'],act=stop,text='debatan'); self.assertEqual(len(seen),2); self.assertFalse(self.s.active())
        self.tearDown(); self.doCleanups(); self.setUp()
        def off(t):
            if t['agent']=='antigravity': self.s.change(t,'cancelled','x'); self.s.change(t,'failed','x'); self.s.broken(t); t['status']='failed'; self.s.sql("UPDATE tasks SET status='cancelled' WHERE id=?",(t['id'],))
        seen,ts=self.relay(['Rojo\nPASO','ACUERDO'],act=off,text='debatan'); self.assertIn('Antigravity no pudo responder',next(t['reply'] for t in ts if t['agent']=='claude'))
    def test_other_projects(self):
        """Desde un chat se alcanzan los demás proyectos: leer es libre, cambiar se enseña entero; ni claves, ni enlaces hacia fuera."""
        r=self.root.resolve(); casa=r/'Proyectos'; d=casa/'uno'; o=casa/'otro'; d.mkdir(parents=True); o.mkdir(); (o/'a.py').write_text('x=1\n'); (o/'.env').write_text('c'); (o/'sale').symlink_to('/etc'); (r/'fuera').write_text('x')
        for path,ok in ((o/'a.py',1),(o,1),(casa,1),(o/'.env',0),(o/'sale/passwd',0),(r/'fuera',0),(o/'../../fuera',0)):
            with patch('native.HOMES',[casa]): self.assertEqual(native.readable(str(path),d),bool(ok),path)
        with patch('native.HOMES',[casa]):
            for x in (native.claude('Edit',dict(file_path=str(o/'a.py'),old_string='1',new_string='2'),'',d),native.antigravity('edit_file',dict(Path=str(o/'a.py'),Target='1',Replacement='2'),d),
                native.codex_files(dict(changes=[dict(path=str(o/'a.py'),kind=dict(type='update'),diff='-x=1\n+x=2')]),'',d)):
                self.assertEqual(x['files'][0]['path'],str(o/'a.py')); self.assertIn('+x=2',x['files'][0]['diff']); self.assertIn('otro proyecto',x['effect'])
            for bad in (r/'fuera',o/'sale/x',casa): self.assertRaises(ValueError,native.claude,'Write',dict(file_path=str(bad),content='x'),'',d)
            self.assertIn(str(casa),native.rules('codex')); self.assertIn(f'Read(/{casa}/**/.env*)',' '.join(native.claude_flags('work'))); self.assertIn(str(casa),' '.join(native.codex_flags()))
        with patch('native.HOMES',[r/'enlace']): (r/'enlace').symlink_to(casa); self.assertFalse(native.readable(str(o/'a.py'),d))
    def test_look(self):
        """mirar corre de verdad: lee y prueba, pero no escribe, no sale a la red ni ve claves; y nada se cuela fuera de las comillas."""
        r=Path(tempfile.mkdtemp(dir=Path.home()/'.cache')).resolve(); self.addCleanup(lambda: subprocess.run(['rm','-r',str(r)])); d=r/'uno'; d.mkdir(); (d/'a.txt').write_text('hola'); (d/'.env').write_text('CLAVE'); (r/'fuera').write_text('ajeno')
        def run(c):
            with patch('native.HOMES',[d]): return subprocess.run(native.look(c,d),capture_output=True,text=True,timeout=20)
        x=run('cat a.txt; echo si > /tmp/x && cat /tmp/x'); self.assertEqual((x.returncode,x.stdout),(0,'holasi\n'),x.stderr)
        for bad in ('echo x > a.txt','touch n','rm a.txt','cat ../fuera','cat ~/.ssh/config ~/.claude.json','ls /sys/class','ls /run/user','hyprctl version','timeout 2 bash -c "echo > /dev/tcp/1.1.1.1/53"','systemctl --user status'): self.assertNotEqual(run(bad).returncode,0,bad)
        self.assertNotIn('CLAVE',run('cat .env; grep -r CLAVE .').stdout); self.assertEqual((d/'a.txt').read_text(),'hola')
        ok=lambda c: native.simple(native.command(c,'',d),'',d)
        for c in ("mirar 'cat a.txt | sort; ls $(pwd)'","mirar 'grep '\\''x'\\'' a'","mirar 'uno\ndos'"): self.assertTrue(ok(c),c)
        for c in ("mirar 'a'; rm x","mirar 'a' > b","mirar 'a' $(rm x)",'mirar "$(rm x)"',"mirar 'a' && b","mirar 'a'\nrm x","mirar a","X=1 mirar 'a'","mirar 'a'\\''"): self.assertFalse(ok(c),c)
    def test_captures(self):
        """La IA deja imágenes, el puente las comprueba y llegan al teléfono como un envío suyo y a la PC con su respuesta."""
        d=self.working().resolve(); self.s.files=self.b.root/'files'; out=self.b.root/'salida/codex'; cap=str(native.BIN/'captura')
        made=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=red:s=40x30','-frames:v','1',str(d/'a.png')]); self.assertEqual(made.returncode,0)
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra):
            emit('running','x'); self.assertEqual(list(out.iterdir()),[]); env=dict(os.environ,ARMIDEL_SALIDA=str(Path(home).parent/'salida'/a))
            go=lambda *x: subprocess.run([cap,*x],cwd=d,env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(go('archivo','a.png').returncode,0); (d/'b.txt').write_text('x'); self.assertEqual(go('archivo','b.txt').returncode,1)
            r=go('con','cp a.png /tmp/capturas/c.png; echo x > a.png; ln -s /etc/passwd /tmp/capturas/e.png'); self.assertIn('c.png',r.stdout); self.assertNotIn('e.png',r.stdout.split('chat')[-1])
            (out/'50-falsa.png').write_text('no es imagen'); (out/'51-enlace.png').symlink_to(d/'a.png')
            return 'Aquí tienes'
        self.post('tasks',dict(self.t,id=uid()))
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            w=threading.Thread(target=self.b.worker); w.start(); end=time.time()+20
            while time.time()<end and self.state()['tasks'][0]['status'] not in ('completed','failed','uncertain'): time.sleep(.02)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join(5)
        phone=self.state()['tasks']; self.assertEqual(len(phone),2,phone); t,c=phone
        self.assertEqual((t['reply'],t['attachments']),('Aquí tienes',[])); self.assertEqual([f['name'] for f in c['attachments']],['a.png','c.png'])
        self.assertEqual((c['sender'],c['agent'],c['conversation'],c['sentSeq']),(t['agent'],t['agent'],t['conversation'],t['replySeq'])); self.assertEqual(list(out.iterdir()),[]); self.assertEqual(len(list((self.b.root/'files').iterdir())),2)
        self.assertEqual(self.s.images(t['id']),[])      # no se le vuelven a mandar a la IA
        with self.s.pc_acts(): pc=self.s.state(t['sender'],0)['tasks']
        self.assertEqual((len(pc),len(pc[0]['captures'])),(1,2))
        self.post('delete',dict(conversation=self.state()['projects'][0]['direct'][t['agent']])); self.assertEqual(list((self.b.root/'files').iterdir()),[]); self.assertIsNone(self.s.one('SELECT * FROM sent'))
        ok=lambda c,said='': native.simple(native.command(c,'',d),said,d)
        for c in ('captura pantalla','captura ventana armidel'): self.assertFalse(ok(c),c); self.assertTrue(ok(c,'mándame una captura'),c)
        for c in ('captura archivo a.png',"captura con 'cp a.png /tmp/capturas'"): self.assertTrue(ok(c),c)
        for c in ('captura archivo /etc/x.png','captura archivo b.txt','captura archivo ../../x.png','captura pantalla; rm x',"captura con 'a'; rm x",'captura con "$(rm x)"','captura pantalla > x','captura'): self.assertFalse(ok(c,'captura'),c)
    def test_edit_without_asking(self):
        d=self.working().resolve(); (d/'v.txt').write_text('uno'); self.reject(403,self.s.set_level,'demo',3)
        with self.s.pc_acts(): self.s.set_level('demo',3); [self.reject(400,self.s.set_level,'demo',x) for x in (0,6,True,'5')]
        one=lambda path,**k: native.changes([dict(dict(path=path,change='modify',diff='+x'),**k)],'',d)
        for x,want in ((one('v.txt'),1),(one('n.txt',change='create'),1),(one('v.txt',change='delete'),0),(one('.git/hooks/x'),0),(one('/etc/x'),0),(one('k.pem'),0),(native.command('touch x','',d),0)): self.assertEqual(native.loose(x,d),bool(want),x['summary'])
        with patch('native.HOMES',[native.ARMIDEL.parent]): self.assertFalse(native.loose(one(str(native.ARMIDEL/'linux/native.py')),d))
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra): emit('running','x'); yes=extra['ask'](one('v.txt')); (d/'v.txt').write_text('dos'); return str(yes)
        self.post('tasks',dict(self.t,id=uid()))
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            w=threading.Thread(target=self.b.worker); w.start(); end=time.time()+5
            while time.time()<end and self.state()['tasks'][0]['status']!='completed': time.sleep(.01)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join(5)
        st=self.state(); self.assertEqual((st['tasks'][0]['reply'],st['approvals']),('True',[])); self.assertTrue(list((self.b.root/'copias').rglob('v.txt')))
        with self.s.pc_acts(): self.s.let_work('demo',False)
        self.assertEqual((self.args.level,self.s.level('demo')),({},2))
    def core(self):
        """Un núcleo de Rory real y aislado: cerebro simulado y escritorio falso. Devuelve su carpeta."""
        r=Path(tempfile.mkdtemp(prefix='r-',dir=os.environ.get('XDG_RUNTIME_DIR'))); self.addCleanup(lambda: subprocess.run(['rm','-r',str(r)]))
        (r/'h/config').mkdir(parents=True); (r/'h/config/settings.json').write_text('{"ai":{"simulate":true},"chat":{"shortcut":""},"game":{"shortcut":"","look_shortcut":""},"hands":{"model":false}}')
        (r/'desk').write_text(f'#!/bin/sh\n[ "$1" = existe ] || echo "$*" >> {r}/hecho\necho Hecho\n'); (r/'desk').chmod(0o755)
        self.proc=core=subprocess.Popen([sys.executable,'-c',f'from pathlib import Path\nfrom core import hands,service\nhands.DESK=Path("{r}/desk")\nservice.main()'],cwd=Path.home()/'rory-assistant/assistant',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            env=dict(os.environ,RORY_HOME=str(r/'h'),RORY_RUNTIME=str(r),RORY_AVATAR_SOCK=str(r/'no'),RORY_SECRETS_BACKEND='file',PYTHONDONTWRITEBYTECODE='1')); self.addCleanup(lambda: (core.terminate(),core.wait(10)))
        return r
    @unittest.skipUnless((Path.home()/'rory-assistant/assistant/core/hands.py').is_file(),'Rory Assistant no está')
    def test_rory_talks(self):
        """El apartado de Rory en el teléfono: mismas conversaciones que en su chat, con fotos y PDF."""
        import http.client, rory, talks
        r=self.core()
        ctx,_=tls(self.root)
        server=Server(('127.0.0.1',0),self.b,ctx); threading.Thread(target=server.serve_forever,daemon=True).start(); self.addCleanup(server.shutdown)
        def http_(method,path,body=None,mime='application/json',h=None):
            c=http.client.HTTPSConnection('127.0.0.1',server.server_address[1],context=ssl._create_unverified_context(),timeout=60)
            c.request(method,path,body,{**(self.h if h is None else h),'Content-Type':mime}); a=c.getresponse(); d=a.read(); c.close()
            return a.status,json.loads(d) if a.getheader('Content-Type').startswith('application/json') else d
        get=lambda p='': self.b.dispatch('GET','/v1/rory'+p,self.h,{})
        def wait(conv):
            end=time.time()+30
            while time.time()<end:
                d=get(f'/conversation?id={conv}')
                if not d['busy']: return d
                time.sleep(.05)
            self.fail('tiempo')
        with patch('rory.sock',lambda: r/'core.sock'),patch('talks.pictures',lambda: r/'h/data/adjuntos'):
            end=time.time()+10
            while not rory.available() and time.time()<end: time.sleep(.1)
            self.assertIn('rory',self.state()['features']); self.assertEqual(get(),dict(conversations=[],hands=False))
            self.assertIn('rory-mood',self.state()['features']); s,x=http_('GET','/v1/rory/mood'); self.assertEqual(s,200,x); self.assertEqual(http_('GET','/v1/rory/mood',h={})[0],403)
            line=rory.Line(); real=line.call('emotion.state',log=1)['result']['real']; line.close()
            self.assertEqual((x['state'],x['label'],len(x['values'])),(real['predominant'],real['state_labels'][real['predominant']],len(real['values'])))
            self.assertTrue(all(0<=v['value']<=100 for v in x['values']) and x['state'] not in [o['state'] for o in x['others']])
            line=rory.Line(); self.addCleanup(line.close)      # una conversación empezada en el escritorio
            c=line.call('chat.send',text='hola desde la PC')['result']['conv']; d=wait(c)
            self.assertEqual([(m['role'],m['status']) for m in d['messages']],[('user','ok'),('assistant','ok')])
            self.assertTrue(get(f"/conversation?id={c}&mark={d['mark']}")['same'])
            m=dict(id=uid(),conversation=c,text='sigo desde el teléfono'); a=self.post('rory/send',m); self.assertEqual(self.post('rory/send',m),a)
            d=wait(c); self.assertEqual(len(d['messages']),4); self.assertEqual(get()['conversations'][0]['count'],4)
            self.assertEqual(len(line.call('conv.get',conv=c)['result']['messages']),4)      # y se ve igual en su chat
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=red:s=80x60','-frames:v','1',str(self.root/'a.png'),'-frames:v','1',str(self.root/'b.gif')],stdin=subprocess.DEVNULL,timeout=30)
            up=[]
            for name,mime in (('a.png','image/png'),('b.gif','image/gif')):
                s,x=http_('POST','/v1/rory/files?name='+name,(self.root/name).read_bytes(),mime); self.assertEqual((s,x.get('kind')),(200,'image'),x); up.append(x)
            s,x=http_('POST','/v1/rory/files?name=nota.txt','El código secreto es 4512.'.encode(),'text/plain'); self.assertEqual((s,x.get('kind')),(200,'document'),x); up.append(x)
            self.assertEqual(http_('POST','/v1/rory/files?name=v.mp4',b'x','video/mp4')[0],400)
            self.assertEqual(http_('GET','/v1/rory',h={})[0],403)
            new=self.post('rory/send',dict(id=uid(),conversation=None,text='mira esto',attachments=up))['conversation']; self.assertNotEqual(new,c)
            d=wait(new); f=d['messages'][0]['files']; self.assertEqual([x['kind'] for x in f],['image','image','document']); self.assertEqual(d['messages'][1]['status'],'ok',d)
            for q in ('','&preview=1'): s,x=http_('GET',f[0]['ruta']+q); self.assertEqual(s,200); self.assertGreater(len(x),50)
            self.assertEqual(http_('GET','/v1/rory/image?sha=../x')[0],404); self.assertEqual(http_('GET',f[0]['ruta'],h={})[0],403)
            self.post('rory/rename',dict(conversation=new,title='Mi foto')); self.assertEqual(get()['conversations'][0]['title'],'Mi foto')
            self.post('rory/retry',dict(conversation=c)); self.assertEqual(len(wait(c)['messages']),4)
            # Sin el proyecto General solo conversa; con él hace encargos, salvo en el nivel 1.
            did=lambda: (r/'hecho').read_text() if (r/'hecho').exists() else ''
            self.post('rory/send',dict(id=uid(),conversation=c,text='abre dolphin')); wait(c); self.assertEqual(did(),'')
            self.args.project.append('General'); self.args.paths['General']=self.root; self.args.work.add('General'); self.s.sql('UPDATE devices SET projects=?',(json.dumps(['General']),))
            self.args.level['General']=1; self.assertFalse(get()['hands']); self.args.level['General']=2; self.assertTrue(get()['hands'])
            self.post('rory/send',dict(id=uid(),conversation=c,text='abre dolphin')); wait(c); self.assertIn('abrir dolphin',did())
            # Opciones, voz para el teléfono y videos
            o=get('/options'); self.assertEqual(set(o),{'mode','web','finds','voice','local','cloud'}); self.assertNotIn('key',json.dumps(o).lower())
            o=self.post('rory/options',dict(mode='local',web=False)); self.assertEqual((o['mode'],o['web']),('local',False))
            self.assertTrue(self.post('rory/options',dict(finds=True))['finds']); self.assertFalse(self.post('rory/options',dict(finds=False))['finds'])
            self.assertEqual(get('/options')['mode'],'local')
            for bad in ({},dict(mode='otro'),dict(web=1),dict(ai={})): self.reject(400,self.post,'rory/options',bad)
            told=[m['id'] for m in wait(c)['messages'] if m['role']=='assistant'][-1]
            s,x=http_('GET',f'/v1/rory/voice?message={told}&part=0')
            if s==200: self.assertEqual(x[:4],b'RIFF')      # sin motor de voz instalado contesta con su motivo
            else: self.assertIn(s,(409,503))
            if s==200: self.assertEqual(http_('GET',f'/v1/rory/voice?message={told}&part=99')[0],404)
            self.assertEqual(http_('GET',f'/v1/rory/voice?message={told}',h={})[0],403); self.assertNotEqual(http_('GET','/v1/rory/voice?message=../x')[0],200)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc=s=320x240:r=10:d=2',str(self.root/'v.mp4'),'-c:v','mpeg4',str(self.root/'v.avi')],stdin=subprocess.DEVNULL,timeout=60)
            for name,mime in (('v.mp4','video/mp4'),('v.avi','video/x-msvideo')):
                s,x=http_('POST','/v1/rory/files?name='+name,(self.root/name).read_bytes(),mime); self.assertEqual(s,200,x)
            # Lo que escribe por su cuenta llega al teléfono, y no toca las memorias de los chats
            self.assertNotIn('rory',self.state()); self.s.hers=dict(id='n1',conversation=c,text='mira',time=1); self.assertEqual(self.state()['rory']['id'],'n1'); self.s.hers=None
            self.assertTrue(callable(self.s.news))
            # Respuesta solicitada desde el teléfono con la app cerrada: check_news la avisa y leer la conversación la retira
            ans=self.post('rory/send',dict(id=uid(),conversation=c,text='avísame al responder'))
            deadline=time.time()+15
            got=None
            while time.time()<deadline:
                got=self.b.talks.check_news()
                if got and got['id']==f"r{ans['message']}": break
                time.sleep(.2)
            self.assertIsNotNone(got); self.assertEqual(got['kind'],'reply'); self.assertEqual(got['conversation'],c)
            get(f'/conversation?id={c}')
            self.assertIsNone(self.b.talks.check_news())
            self.post('rory/delete',dict(conversation=new)); self.reject(404,get,f'/conversation?id={new}'); self.reject(404,self.post,'rory/rename',dict(conversation=new,title='x'))
            self.reject(400,self.post,'rory/send',dict(id=uid(),conversation=c,text=' ')); self.reject(400,self.post,'rory/stop',dict(conversation=None))
            self.proc.terminate(); self.proc.wait(10); self.reject(503,get)
    @unittest.skipUnless((Path.home()/'rory-assistant/assistant/core/hands.py').is_file(),'Rory Assistant no está')
    def test_rory_talks_audit(self):
        """Auditoría de talks.py: cortes de red, Rory apagada sin carpeta, PDF largo de varias lecturas y >80 mensajes."""
        import http.client, rory, talks
        r=Path(tempfile.mkdtemp(prefix='r-aud-',dir=os.environ.get('XDG_RUNTIME_DIR'))); self.addCleanup(lambda: subprocess.run(['rm','-r',str(r)]))
        missing_sock=r/'no-existe/core.sock'
        get=lambda p='': self.b.dispatch('GET','/v1/rory'+p,self.h,{})
        # 1. Rory apagada sin carpeta en runtime: upload y endpoints dan 503 claro, nunca "Fallo local"
        with patch('rory.sock',lambda: missing_sock):
            for fn in (lambda: get(), lambda: self.post('rory/send',dict(id=uid(),conversation=None,text='hola')),
                       lambda: self.post('rory/retry',dict(conversation=1)),
                       lambda: self.b.talks.upload({'name':'nota.txt'},{'Content-Type':'text/plain','Content-Length':'4'},io.BytesIO(b'hola'))):
                with self.assertRaises(Error) as cm: fn()
                self.assertEqual(cm.exception.status,503); self.assertIn('apagada',cm.exception.message)
            self.assertFalse(missing_sock.parent.exists())
            # Corte a mitad de subida
            with self.assertRaises(OSError):
                self.b.talks.upload({'name':'nota.txt'},{'Content-Type':'text/plain','Content-Length':'50'},io.BytesIO(b'corto'))
        # 2. Núcleo aislado con proveedor local falso (no simulado) y context_tokens pequeño para forzar PDF largo de varias lecturas
        (r/'h/config').mkdir(parents=True)
        (r/'h/config/settings.json').write_text(json.dumps({
            'ai':{'simulate':False,'mode':'local'},'chat':{'shortcut':''},'game':{'shortcut':'','look_shortcut':''},'hands':{'enabled':False,'model':False},
            'documents':{'context_tokens':450,'keep_original':False,'keep_extracted':True}}))
        runner=(
            'import time\n'
            'from core import providers, service\n'
            'class FakeLocal(providers.LlamaCpp):\n'
            '    def check(self): return True, "listo"\n'
            '    def stream(self, messages, model, temperature, max_tokens, cancel):\n'
            '        txt = messages[-1]["content"]\n'
            '        if "Lote " in txt:\n'
            '            time.sleep(0.15)\n'
            '            yield "text", "Nota de lote con referencia Página 1."\n'
            '        else:\n'
            '            yield "text", "Resumen final completo del PDF."\n'
            'orig_local = service.Router.local\n'
            'service.Router.local = lambda self: (FakeLocal(self.settings, self.llama), "fake-local")\n'
            'service.main()\n'
        )
        core=subprocess.Popen([sys.executable,'-c',runner],cwd=Path.home()/'rory-assistant/assistant',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            env=dict(os.environ,RORY_HOME=str(r/'h'),RORY_RUNTIME=str(r),RORY_AVATAR_SOCK=str(r/'no'),RORY_SECRETS_BACKEND='file',PYTHONDONTWRITEBYTECODE='1'))
        self.addCleanup(lambda: (core.terminate(),core.wait(10)))
        def make_pdf(pages_text):
            objs=[]
            def add(b): objs.append(b); return len(objs)
            cat=add(b''); pages=add(b''); font=add(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>')
            kids=[]
            for t in pages_text:
                esc=t.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
                stream=f'BT /F1 10 Tf 40 750 Td ({esc}) Tj ET'.encode('latin-1','replace')
                cnt=add(b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream')
                kids.append(add(f'<< /Type /Page /Parent {pages} 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 {font} 0 R >> >> /Contents {cnt} 0 R >>'.encode()))
            objs[pages-1]=f'<< /Type /Pages /Kids [{" ".join(f"{k} 0 R" for k in kids)}] /Count {len(kids)} >>'.encode()
            objs[cat-1]=f'<< /Type /Catalog /Pages {pages} 0 R >>'.encode()
            out=bytearray(b'%PDF-1.4\n'); offs=[0]
            for i,o in enumerate(objs,1): offs.append(len(out)); out+=f'{i} 0 obj\n'.encode()+o+b'\nendobj\n'
            x=len(out); out+=f'xref\n0 {len(objs)+1}\n0000000000 65535 f \n'.encode()
            for o in offs[1:]: out+=f'{o:010d} 00000 n \n'.encode()
            out+=f'trailer\n<< /Size {len(objs)+1} /Root {cat} 0 R >>\nstartxref\n{x}\n%%EOF\n'.encode()
            return bytes(out)
        with patch('rory.sock',lambda: r/'core.sock'),patch('talks.pictures',lambda: r/'h/data/adjuntos'):
            end=time.time()+10
            while not rory.available() and time.time()<end: time.sleep(.1)
            # 2a. PDF largo de varias lecturas + progreso en vivo + seguimiento + reintento
            pdf_bytes=make_pdf([f'Pagina {i}: datos extensos de prueba del contrato numero {i} ' + ('contenido ' * 28) for i in range(1,16)])
            up=self.b.talks.upload({'name':'largo.pdf'},{'Content-Type':'application/pdf','Content-Length':str(len(pdf_bytes))},io.BytesIO(pdf_bytes))
            self.assertEqual(up['kind'],'document')
            k_dup=uid()
            sent=self.post('rory/send',dict(id=k_dup,conversation=None,text='Resume todo el documento completo',attachments=[up]))
            cid=sent['conversation']
            # Reintento idempotente con nuevo adjunto subido tras corte de red: no duplica y libera la reserva sobrante
            up2=self.b.talks.upload({'name':'largo.pdf'},{'Content-Type':'application/pdf','Content-Length':str(len(pdf_bytes))},io.BytesIO(pdf_bytes))
            self.assertEqual(self.post('rory/send',dict(id=k_dup,conversation=None,text='Resume todo el documento completo',attachments=[up2])),sent)
            seen_work=[]; end=time.time()+30
            while time.time()<end:
                d=get(f'/conversation?id={cid}')
                if d['messages'][-1].get('work'): seen_work.append(d['messages'][-1]['work'])
                if not d['busy']: break
                time.sleep(.05)
            self.assertFalse(d['busy']); self.assertEqual(d['messages'][-1]['status'],'ok',d)
            self.assertTrue(any(' de ' in w for w in seen_work),seen_work)
            # Seguimiento implícito ("resúmelos") sin repetir "pdf" ni "documento"
            self.post('rory/send',dict(id=uid(),conversation=cid,text='resúmelos otra vez'))
            end=time.time()+30
            while time.time()<end:
                d=get(f'/conversation?id={cid}')
                if not d['busy']: break
                time.sleep(.05)
            self.assertEqual(d['messages'][-1]['status'],'ok',d)
            # Retry de PDF largo y 404 en conversación borrada
            self.post('rory/retry',dict(conversation=cid))
            end=time.time()+30
            while time.time()<end:
                d=get(f'/conversation?id={cid}')
                if not d['busy']: break
                time.sleep(.05)
            self.assertEqual(d['messages'][-1]['status'],'ok',d)
            self.reject(404,self.post,'rory/retry',dict(conversation=999999))
            # 3. Conversación de más de 80 mensajes (95) + recorte por peso de bytes UTF-8
            import sqlite3
            db=sqlite3.connect(r/'h/data/rory.db')
            now=time.time()
            big_cid=db.execute('INSERT INTO conversations(title,created,updated) VALUES (?,?,?)',('Larga',now,now)).lastrowid
            for i in range(95):
                db.execute("INSERT INTO messages(conv_id,role,content,created,status,meta,active) VALUES (?,?,?,?,?,'{}',1)",
                           (big_cid,'user' if i%2==0 else 'assistant',f'msg-{i}',now+i,'ok'))
            heavy_cid=db.execute('INSERT INTO conversations(title,created,updated) VALUES (?,?,?)',('Pesada',now,now)).lastrowid
            emoji_txt='🐱'*19000      # ~76 KB en UTF-8 por mensaje -> 60 mensajes superarían 4 MB si se contaran caracteres
            for i in range(60):
                db.execute("INSERT INTO messages(conv_id,role,content,created,status,meta,active) VALUES (?,?,?,?,?,'{}',1)",
                           (heavy_cid,'user' if i%2==0 else 'assistant',emoji_txt,now+i,'ok'))
            db.commit(); db.close()
            d80=get(f'/conversation?id={big_cid}')
            self.assertEqual((len(d80['messages']),d80['earlier'],d80['conversation']['count']),(80,15,95))
            self.assertEqual((d80['messages'][0]['text'],d80['messages'][-1]['text']),('msg-15','msg-94'))
            self.assertTrue(get(f"/conversation?id={big_cid}&mark={d80['mark']}")['same'])
            dh=get(f'/conversation?id={heavy_cid}')
            raw_len=len(json.dumps(dh,ensure_ascii=False).encode())
            self.assertLess(raw_len,4<<20); self.assertGreater(dh['earlier'],0); self.assertEqual(len(dh['messages'])+dh['earlier'],60)
    @unittest.skipUnless((Path.home()/'rory-assistant/assistant/core/hands.py').is_file(),'Rory Assistant no está')
    def test_rory_in_group(self):
        """Rory en un grupo: habla al final, sabe lo que se dijo y solo mueve las manos si la persona la llama."""
        import rory
        me=self.state()['device']; self.working(); self.s.ready['rory']=True; self.args.agent=[*self.args.agent,'rory']
        self.reject(400,self.s.set_members,me,dict(project='demo',members=['rory']))
        self.assertEqual(self.s.set_members(me,dict(project='demo',members=['rory','codex','claude']))['members'],['codex','claude','rory'])
        g=self.state()['projects'][0]['conversation']; self.post('tasks',dict(self.t,id=uid(),agent='both',conversation=g,text='arreglen el menú'))
        t=self.s.reserve(); t['role']=self.s.role(t); self.assertIsNone(self.s.reserve('rory'))      # espera a las demás
        self.assertNotIn('Rory',self.s.team(t)); self.s.finish(t,'Listo\nRELEVO Rory: abre dolphin')
        t=self.s.reserve(); self.assertEqual(t['agent'],'claude'); t['role']=self.s.role(t); self.s.finish(t,'ok')
        t=self.s.reserve('rory'); d=json.loads(self.s.work_prompt(t,'work')); self.assertEqual([x[0] for x in d['turnos_anteriores']],['codex','claude'])
        text,asked=rory.group(d); self.assertIsNone(asked); self.assertIn('Codex: Listo',text); self.assertTrue(text.endswith('arreglen el menú'),text)
        t['role']='work'; self.s.finish(t,'PASO'); self.assertEqual((self.s.task(t['id'])['reply'],self.s.task(t['id'])['status']),('','completed')); self.assertFalse(self.s.active())
        for said,want in (('@rory abre dolphin','abre dolphin'),('@claude revisa y @rory, pon música','pon música'),('@rory pon música y @claude revisa','pon música'),('oye @Rory ¿qué opinas?','oye ¿qué opinas?'),('hola rory',None),('mira `@rory`',None)):
            self.assertEqual(rory.group(dict(d,instruction=said))[1],want,said)
        self.assertTrue(text.endswith('Usuario: arreglen el menú'))
        transcript,_=rory.group(dict(d,instruction='@rory ¿quién lo dijo?',history=[
            ['usuario','hola'],['antigravity','yo'],['rory','entendido'],['rory','']]))
        for line in ('Usuario: hola','Antigravity: yo','Rory: entendido','Codex: Listo','Claude: ok','Usuario: ¿quién lo dijo?'):
            self.assertIn(line,transcript)
        self.assertLess(len(rory.group(dict(d,history=[['codex','x'*800]]*40))[0]),4500)
        long,_=rory.group(dict(d,turnos_anteriores=[[a,'x'*4000] for a in ('codex','claude','antigravity')]))      # ninguna se queda fuera
        for name in ('Codex','Claude','Antigravity'): self.assertIn(f'- {name}: x',long)
        r=self.core(); done=lambda: (r/'hecho').read_text().split('\n')[:-1] if (r/'hecho').exists() else []
        with patch('rory.sock',lambda: r/'core.sock'):
            end=time.time()+10
            while not rory.available() and time.time()<end: time.sleep(.1)
            w=threading.Thread(target=self.b.worker,args=('rory',)); w.start()
            def say(text,answer=None):
                k=uid(); self.post('tasks',dict(self.t,id=k,agent='rory',conversation=g,text=text)); end=time.time()+15
                while time.time()<end:
                    st=self.state(); t=next(t for t in st['tasks'] if t['id']==k); a=next((a for a in st['approvals'] if a['task']==k and a['status']=='pending'),None)
                    if a: self.assertIsNotNone(answer,a); self.post('decisions',dict(id=a['id'],decision=answer))
                    if t['status'] in ('completed','failed','uncertain'): self.assertEqual(t['status'],'completed',t); return t['reply']
                    time.sleep(.02)
                self.fail('tiempo')
            try:
                say('abre dolphin'); self.assertEqual(done(),[])      # dicho a todo el grupo: no actúa
                say('@rory abre dolphin'); self.assertEqual(done(),['abrir dolphin'])
                self.assertTrue(say('@rory ¿qué opinas?')); self.assertEqual(len(done()),1)
                self.assertIn('¿Lo hago?',say('@rory pues [[hacer:volumen: 30]]')); self.assertEqual(len(done()),1); say('@rory sí'); self.assertEqual(done()[1:],['volumen 30'])
                self.args.level['demo']=1; say('@rory sube el volumen','reject'); self.assertEqual(len(done()),2); say('@rory sube el volumen','approve'); self.assertEqual(done()[2:],['volumen +10'])
                with self.b.cv: self.args.work.discard('demo')
                say('@rory abre dolphin'); self.assertEqual(len(done()),3)
                kept=json.loads((self.b.root/'rory.json').read_text()); self.assertEqual(list(kept),['groups']); line=rory.Line(); self.assertEqual(line.call('conv.get',conv=kept['groups']['demo'])['result']['conv']['title'],'Armidel · demo'); line.close()
            finally:
                with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
                w.join(5)
    @unittest.skipUnless((Path.home()/'rory-assistant/assistant/core/hands.py').is_file(),'Rory Assistant no está')
    def test_rory(self):
        """Con el núcleo real de Rory, aislado, con cerebro simulado y un escritorio falso."""
        import rory
        r=self.core()
        done=lambda: (r/'hecho').read_text().split('\n')[:-1] if (r/'hecho').exists() else []
        with patch('rory.sock',lambda: r/'core.sock'):
            self.assertFalse(rory.available()) if not (r/'core.sock').exists() else None
            end=time.time()+10
            while not rory.available() and time.time()<end: time.sleep(.1)
            self.assertTrue(rory.available()); self.working(); self.s.ready['rory']=True; self.args.agent=[*self.args.agent,'rory']
            p=self.state()['projects'][0]; chat=dict(project='demo',agent='rory',conversation=p['direct']['rory'])
            self.reject(400,self.s.create,self.state()['device'],dict(id=uid(),project='demo',agent='rory',text='hola',conversation=p['conversation']))
            self.reject(400,self.s.set_members,self.state()['device'],dict(project='demo',members=['rory']))
            self.s.running['otra']='codex'      # otra IA trabajando no la hace esperar
            w=threading.Thread(target=self.b.worker,args=('rory',)); w.start()
            def say(text,answer=None):
                k=uid(); self.post('tasks',dict(chat,id=k,text=text)); end=time.time()+15
                while time.time()<end:
                    st=self.state(); t=next(t for t in st['tasks'] if t['id']==k); a=next((a for a in st['approvals'] if a['task']==k and a['status']=='pending'),None)
                    if a: self.assertIsNotNone(answer,a); self.asked=a['detail']['commands']; self.post('decisions',dict(id=a['id'],decision=answer))
                    if t['status'] in ('completed','failed','uncertain'): return t
                    time.sleep(.02)
                self.fail('tiempo')
            try:
                t=say('abre dolphin'); self.assertEqual((t['status'],done()),('completed',['abrir dolphin']),t); self.assertIn('dolphin',t['reply'])
                t=say('hola, ¿cómo estás?'); self.assertIn('Interesante pregunta',t['reply']); self.assertNotIn('demo',t['reply']); self.assertEqual(len(done()),1)
                key=uid(); data='El hotel cuesta 4200 pesos.'.encode()      # con un archivo adjunto
                self.b.upload(f'/v1/files?id={key}&name=nota.txt',dict(self.h,**{'Content-Type':'text/plain','Content-Length':str(len(data))}),io.BytesIO(data))
                k=uid(); self.post('tasks',dict(chat,id=k,text='¿cuánto cuesta el hotel?',attachments=[key])); end=time.time()+20
                while (t:=next(t for t in self.state()['tasks'] if t['id']==k))['status'] not in ('completed','failed','uncertain') and time.time()<end: time.sleep(.05)
                self.assertEqual(t['status'],'completed',t); self.assertNotIn('No pude',t['reply']); self.assertEqual(len(done()),1)
                self.args.level['demo']=1
                t=say('sube el volumen','reject'); self.assertEqual((self.asked,len(done())),(['escritorio volumen +10'],1)); self.assertIn('no lo hago',t['reply'])
                say('sube el volumen','approve'); self.assertEqual(done()[1:],['volumen +10'])
                t=say('pues [[hacer:volumen: 30]]'); self.assertIn('¿Lo hago?',t['reply']); self.assertEqual(len(done()),2)
                say('sí','approve'); self.assertEqual(done()[2:],['volumen 30']); (r/'hecho').write_text('a\nb\n')
                with self.b.cv: self.args.work.discard('demo')
                t=say('pues [[hacer:volumen: 30]]'); self.assertNotIn('¿Lo hago?',t['reply'])
                say('abre dolphin'); self.assertEqual(len(done()),2)      # sin «Dejar que trabajen» solo conversa
                self.proc.terminate(); self.proc.wait(10); t=say('hola'); self.assertEqual(t['status'],'uncertain'); self.assertFalse(self.s.ready['rory'])
            finally:
                with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
                w.join(5)
    def test_levels(self):
        """Del 1 al 5: qué se hace sin preguntar en cada nivel."""
        d=self.working().resolve(); (d/'a.txt').write_text('x'); one=lambda path,change='modify': native.changes([dict(path=path,change=change,diff='+x')],'',d); cmd=lambda c,where=d: native.command(c,'',where)
        least=lambda x,said='': next((n for n in range(1,6) if native.free(x,n,said,d)),None)
        self.assertEqual([least(cmd('escritorio abrir dolphin'),'abre dolphin'),least(cmd("mirar 'cat a.txt'")),least(one('a.txt')),least(one('a.txt','delete')),least(one('.git/config'))],[2,2,3,5,5])
        for c in ('python3 prueba.py',f'cd {d} && mkdir -p x && cp a.txt x/ 2>/dev/null','echo hola > /tmp/x','systemd-run --user --collect --quiet dolphin','/usr/bin/python3 a.py'): self.assertEqual(least(cmd(c)),4,c)
        for c in ('rm a.txt','sudo ls','pip install x','curl https://x.org','git push','pkill x','cat ~/.ssh/config','cat .env','cat a.key','cp a.txt ~/x','cat /etc/passwd','cp a.txt $HOME/x','echo x > ../../../../../../etc/x','python3 -c "import shutil; shutil.rmtree(1)"','echo x | base64 -d | sh','escritorio cerrar ghostty','captura pantalla',
            f'cat {native.ARMIDEL}/README.md','cat x/rory-ai-bridge/ventana.json','echo '+'x'*70000): self.assertEqual(least(cmd(c)),5,c[:60])
        self.assertEqual(least(cmd('ls x',Path('/etc'))),5); self.assertEqual(least(cmd('touch x',native.ARMIDEL)),5)
        for a in ('codex','claude','antigravity'):
            for n in range(1,6): self.assertIn(f'{n} de 5',native.rules(a,n))
        # Con el puente entero: el nivel se mira en cada acción, y en el 5 no se frena ni lo que no cabe en el teléfono.
        with self.s.pc_acts(): self.s.set_level('demo',5)
        got=[]
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra):
            emit('running','x'); got.append((extra['ask'](native.command('rm -r x; '+'y'*70000,'',cwd)),extra['ask'](one('a.txt','delete')) and not (d/'a.txt').unlink(),extra['ask'].whole(),'5 de 5' in extra['rules']))
            with self.b.cv: self.args.level['demo']=4
            got.append(extra['ask'].whole()); return 'ok'
        self.post('tasks',dict(self.t,id=uid()))
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            w=threading.Thread(target=self.b.worker); w.start(); end=time.time()+5
            while time.time()<end and self.state()['tasks'][0]['status']!='completed': time.sleep(.01)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join(5)
        self.assertEqual((got,self.state()['approvals']),([(True,True,False,True),True],[])); self.assertTrue(list((self.b.root/'copias').rglob('a.txt')))
    def together(self,run,until,s=10):
        """Las tres IA a la vez, sustituidas por run."""
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            ws=self.b.workers(); [w.start() for w in ws]; end=time.time()+s
            try:
                while not until():
                    if time.time()>end: self.fail(('tiempo',[(t['agent'],t['status'],t['progress']) for t in self.state()['tasks']]))
                    time.sleep(.01)
            finally:
                with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
                [w.join(5) for w in ws]; self.s.stopping=False
    def ended(self): return all(t['status'] not in ('queued','starting','running','awaiting_approval') for t in self.state()['tasks'])
    def test_simultaneous(self):
        """Mientras una cambia el proyecto, otra contesta; si quiere cambiarlo, espera, y no pisa lo que no ha leído."""
        d=self.working().resolve(); (d/'a.txt').write_text('uno'); self.args.level['demo']=5; p=self.state()['projects'][0]
        edit=lambda new: native.changes([dict(path='a.txt',change='modify',diff=new)],'',d); got=[]; held,talked,reading=(threading.Event() for _ in range(3))
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra):
            text=json.loads(prompt)['instruction']; emit('running','x')
            if a=='codex':
                self.assertTrue(extra['ask'](edit('dos'))); (d/'a.txt').write_text('dos'); held.set(); self.assertTrue(talked.wait(5)); self.assertTrue(reading.wait(5)); time.sleep(.2); got.append('codex acaba'); return 'Hecho'
            if 'habla' in text: talked.set(); return 'Hola'
            self.assertTrue(held.wait(5)); reading.set()      # llega con el proyecto ya apartado
            with self.assertRaises(native.Busy) as e: extra['ask'](native.command('touch z','',d))      # una orden recibe primero el consejo
            self.assertIn('mirar',str(e.exception)); self.assertTrue(extra['ask'](native.command("mirar 'cat a.txt'",'',d)))
            with self.assertRaises(native.Busy) as e: extra['ask'](edit('tres'))
            got.append('antigravity sigue'); self.assertIn('a.txt',str(e.exception)); self.assertTrue(extra['ask'](edit('tres'))); (d/'a.txt').write_text('tres'); return 'Yo también'
        self.post('members',dict(project='demo',members=['codex','claude','antigravity']))
        for text in ('@codex trabaja','@claude habla','@antigravity trabaja'): self.post('tasks',dict(self.t,id=uid(),conversation=p['conversation'],text=text)); time.sleep(.01)
        with patch('native.free',return_value=True): self.together(run,self.ended)
        ts={t['agent']:t for t in self.state()['tasks']}; self.assertEqual([t['status'] for t in ts.values()],['completed']*3,ts); self.assertEqual(got,['codex acaba','antigravity sigue'])
        self.assertLess(ts['claude']['replySeq'],ts['codex']['replySeq']); self.assertEqual((self.s.claims,self.s.running,self.s.waiting),({},{},{}))
        # Deshacer: primero lo último; si no, no se toca nada.
        with self.assertRaises(Error) as e: self.post('undo',dict(id=ts['codex']['id']))
        self.assertIn('a.txt',e.exception.message); self.assertEqual((d/'a.txt').read_text(),'tres')
        for a,want in (('antigravity','dos'),('codex','uno')): self.assertEqual(self.post('undo',dict(id=ts[a]['id']))['status'],'undone'); self.assertEqual((d/'a.txt').read_text(),want)
        self.reject(409,self.post,'undo',dict(id=ts['codex']['id'])); self.reject(409,self.post,'undo',dict(id=ts['claude']['id'])); self.reject(404,self.post,'undo',dict(id=ts['codex']['id']),self.pair())
    def test_group_order(self):
        """Un mensaje para todas va de una en una aunque haya varios turnos, y el siguiente espera a que acabe."""
        self.working(); p=self.state()['projects'][0]; seen=[]; now_=[]
        def run(a,prompt,*x,**k): now_.append(a); seen.append((json.loads(prompt)['instruction'],a,len(now_))); time.sleep(.05); now_.remove(a); return 'ok'
        for text in ('uno','dos'): self.post('tasks',dict(self.t,id=uid(),agent='both',conversation=p['conversation'],text=text))
        self.together(run,self.ended); self.assertEqual(seen,[('uno','codex',1),('uno','claude',1),('dos','codex',1),('dos','claude',1)])
    def test_no_deadlock(self):
        """Dos IA que se esperarían para siempre: una recibe el aviso y termina."""
        a,b=Path('/x/a'),Path('/x/b'); s=self.s; s.running.update(t1='codex',t2='claude'); s.claims.update(t1=[a],t2=[b]); s.waiting['t1']=[b]
        with self.assertRaises(native.Busy): self.b.claim(dict(id='t2',agent='claude'),[a/'sub'],lambda: False,False)
        self.assertEqual(s.waiting,{'t1':[b]}); self.b.claim(dict(id='t2',agent='claude'),[Path('/x/ab')],lambda: False,False); self.assertEqual(s.claims['t2'],[b,Path('/x/ab')])
    def test_copies(self):
        """Lo que cambia una orden también se compara y se deshace; lo que no cambió no ocupa."""
        d=self.working().resolve(); self.args.level['demo']=5; (d/'sub').mkdir(); (d/'igual.txt').write_text('i'); (d/'a.txt').write_text('uno\n'); (d/'a.txt').chmod(0o755); (d/'b.bin').write_bytes(b'\0\xff'); (d/'sub/c.txt').write_text('c'); (d/'.env').write_text('CLAVE=1'); (d/'l').symlink_to('a.txt'); (d/'node_modules').mkdir(); (d/'node_modules/x').write_text('x')
        before={p.name:p.read_bytes() for p in d.rglob('*') if p.is_file() and 'node' not in str(p)}
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra):
            emit('running','x'); c="printf 'dos\\n' > a.txt; rm -r b.bin sub l; echo CLAVE=2 > .env; mkdir n; echo n > n/n.txt; touch igual.txt"; self.assertTrue(extra['ask'](native.command(c,'',d))); subprocess.run(c,shell=True,cwd=d,check=True); return 'Hecho'
        self.post('tasks',dict(self.t,id=uid())); self.together(run,self.ended); t=self.state()['tasks'][0]; self.assertEqual((t['reply'],t['changes']),('Hecho',dict(files=6,undone=False)))
        where=self.b.root/'copias'/t['id']; self.assertEqual(sorted(p.name for p in where.rglob('*') if not p.is_dir() or p.is_symlink()),['.env','a.txt','b.bin','c.txt','l'])
        see=lambda: self.b.dispatch('GET','/v1/changes?id='+t['id'],self.h,{}); v={f['path']:f for f in see()['files']}
        self.assertEqual({k:f['change'] for k,f in v.items()},{'.env':'modify','a.txt':'modify','b.bin':'delete','l':'delete','n/n.txt':'create','sub/c.txt':'delete'}); self.assertIn('-uno\n+dos',v['a.txt']['diff']); self.assertEqual(v['.env']['diff'],''); self.assertNotIn('CLAVE',json.dumps(v))
        (d/'n/n.txt').write_text('mío'); self.reject(409,self.post,'undo',dict(id=t['id'])); self.assertFalse((d/'b.bin').exists()); (d/'n/n.txt').write_text('n\n')
        self.assertEqual(self.post('undo',dict(id=t['id']))['status'],'undone'); self.assertEqual({p.name:p.read_bytes() for p in d.rglob('*') if p.is_file() and 'node' not in str(p)},before); self.assertTrue((d/'l').is_symlink() and os.access(d/'a.txt',os.X_OK))
        self.assertTrue(self.state()['tasks'][0]['changes']['undone']); self.assertIn('-uno\n+dos',next(f for f in see()['files'] if f['path']=='a.txt')['diff']); self.assertFalse(see()['can']); self.assertFalse(list(d.rglob('.armidel-*')))
    def test_copies_limits(self):
        """Lo que no se pudo copiar se dice y no se da por deshecho; un archivo que ya estaba nunca se borra."""
        import copies
        d=self.folder().resolve(); [(d/n).write_text(n) for n in 'abc']
        with patch('copies.MANY',1): c=copies.Copy(self.root/'copias/x'); self.assertEqual(c.scan(d),2)
        [(d/n).write_text('cambio') for n in 'abc']; found=c.close(); self.assertEqual({f[1] for f in found},{'modify'}); self.assertEqual((len(found),sum(f[2] for f in found)),(3,1))
        with patch('fcntl.ioctl',side_effect=OSError): self.assertFalse(copies.clone(d/'a',self.root/'g',[2])); self.assertFalse((self.root/'g').exists()); self.assertTrue(copies.clone(d/'a',self.root/'g',[99]))
        for cmd,want in (("mirar 'rm x'",1),('escritorio abrir dolphin',1),('git status',1),("mirar 'a'; rm x",0),('git status; rm x',0),('ls > x',0),('escritorio abrir $(rm x)',0),('python3 a.py',0)): self.assertEqual(native.harmless(native.command(cmd,'',d)),bool(want),cmd)
    def test_desk(self):
        """La base del escritorio se lee desde cualquier proyecto; nada más de fuera, y solo si la carpeta es la verdadera."""
        d=self.folder(a='x').resolve(); base=self.root.resolve()/'base'; base.mkdir(); (base/'escritorio.tsv').write_text('x'); (base/'enlace').symlink_to('/etc'); real,native.DESK=native.DESK,base; self.addCleanup(setattr,native,'DESK',real)
        for path,ok in ((base/'escritorio.tsv',1),(base,1),(base/'enlace/passwd',0),(base/'../otro',0),('/etc/passwd',0),(d/'a.md',1)): self.assertEqual(native.readable(str(path),d),bool(ok),path)
        self.assertIsNone(native.inside(str(base/'escritorio.tsv'),d))      # editar sigue siendo salir del proyecto
        self.assertIn(str(base),' '.join(native.claude_flags('review'))); self.assertIn(str(base),' '.join(native.codex_flags())); self.assertIn('HYPRLAND.md',native.rules('codex'))
        native.DESK=self.root.resolve()/'otra'; native.DESK.symlink_to(base)
        self.assertFalse(native.readable(str(base/'escritorio.tsv'),d)); self.assertNotIn('HYPRLAND',native.rules('claude')); self.assertNotIn(str(native.DESK),' '.join(native.codex_flags()))
    def test_antigravity_permissions(self):
        d=self.folder(a='uno\ndos\nuno\n').resolve(); (d/'.env').write_text('x'); (d/'enlace').symlink_to('/etc')
        asked=[]
        def make(role='work',answer=True):
            sent=[]
            P=antigravity.Protocol('hola',d,lambda *a:None,sent.append,(),'R',role,lambda x: asked.append(x) or answer,dict(quota=Exhausted,transient=Transient,paid=QuotaError))
            P.receive(dict(id=1,result=dict(protocolVersion=1)))
            P.receive(dict(id=2,result=dict(sessionId='s',modes=dict(currentModeId='default'),_meta=dict(antigravity=dict(tier=dict(id='g1-pro-tier'))))))
            def ask(name,**given):
                P.receive(dict(id='x',method='session/request_permission',params=dict(sessionId='s',toolCall=dict(name=name,rawInput=given),options=[dict(optionId='si',kind='allow_once'),dict(optionId='siempre',kind='allow_always'),dict(optionId='no',kind='reject_once')])))
                return sent[-1]['result']['outcome']['optionId']=='si'
            return P,ask,sent
        P,ask,sent=make()
        for path,ok in ((d/'a.md',1),(d,1),(d/'.env',0),('/etc/passwd',0),(d/'enlace/passwd',0),(None,0)): self.assertEqual(ask('read_file',Path=path and str(path)),bool(ok),path)
        self.assertEqual(asked,[])
        self.assertTrue(ask('edit_file',Path=str(d/'a.md'),Target='uno',Replacement='1'))
        self.assertEqual(asked[-1]['files'][0]['diff'].count('+1'),3)      # cabecera y los dos cambios
        n=len(asked)
        for name,given in (('write_file',dict(Path=str(d/'../z'),Content='x')),('write_file',dict(Path=str(d/'a.md'),Content='x')),('edit_file',dict(Path=str(d/'a.md'),Target='tres',Replacement='x')),
            ('edit_file',dict(Path=str(d/'a.md'),Edits=[dict(Target='uno\nd',Replacement='x'),dict(Target='dos',Replacement='y')])),('run_command',dict(CommandLine='x',IsDaemon=True)),('run_workflow',dict(Script='x')),('mcp',{}),('read_url',dict(Url='https://x')),(None,{})): self.assertFalse(ask(name,**given),name)
        self.assertEqual(len(asked),n)
        self.assertTrue(ask('run_command',CommandLine='make'))
        for role in ('review',''):
            P,ask,_=make(role); n=len(asked)
            self.assertFalse(ask('write_file',Path=str(d/'n'),Content='x')); self.assertFalse(ask('run_command',CommandLine='ls')); self.assertEqual(ask('read_file',Path=str(d/'a.md')),role=='review'); self.assertEqual(len(asked),n)
        P,ask,_=make(answer=False); ask('run_command',CommandLine='make')
        self.assertIn('rechazaste',P.receive(dict(id=3,result=dict(stopReason='end_turn'))))
        P,ask,sent=make(); ask('read_file',Path='/etc/passwd')
        self.assertIsNone(P.receive(dict(id=3,result=dict(stopReason='end_turn')))); self.assertEqual(sent[-1]['method'],'session/prompt')
        P,_,_=make()
        with self.assertRaises(QuotaError): P.receive(dict(id=2,result=dict(sessionId='s',modes=dict(currentModeId='default'))))      # clave de API: sin plan
        with self.assertRaises(Exhausted): P.receive(dict(id=3,error=dict(code=-1,message='Quota exceeded')))
    def test_antigravity_quota(self):
        row='Gemini Models\tFive Hour Limit Remaining\t%s\t2026-12-26T02:19:19Z\n'
        for text,ok in ((row%'100%'+row%'3%',True),('raro',False),(row%'?',False),('',False)):
            with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(dict(response=text)),'')),patch('antigravity.command',return_value=[]): self.assertEqual(antigravity.check_quota({},self.root),ok,text)
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(dict(response=row%'0%')),'')),patch('antigravity.command',return_value=[]):
            with self.assertRaises(antigravity.Quota) as c: antigravity.check_quota({},self.root)
        self.assertEqual(c.exception.until,1798251559)
        self.assertIs(antigravity.SETTINGS['useG1Credits'],False)
    def test_native_details(self):
        d=self.folder(a='uno\ndos\n').resolve()
        x=native.claude('Edit',dict(file_path=str(d/'a.md'),old_string='uno',new_string='1'),'',d)
        self.assertIn('-uno\n+1',x['files'][0]['diff'])
        (d/'enlace').symlink_to('/etc')
        for bad in (str(d/'../z'),'/etc/passwd',str(d/'enlace/z'),str(d)):
            with self.assertRaises(ValueError): native.claude('Write',dict(file_path=bad,content='x'),'',d)
        with self.assertRaises(ValueError): native.claude('WebFetch',{},'',d)
        for c,ok in {'ls -la':0,'make 2>/dev/null':0,'sudo ls':1,'cat ../x':1,'cat ~/.ssh/id':1,'echo $HOME':1,'rm a':1,'git push':1,'pacman -S x':1,'cat enlace/passwd':0}.items():
            self.assertEqual('ATENCIÓN' in native.command(c,'',d)['effect'],bool(ok),c)
        self.assertIn('\\u202e',native.command('echo \u202e x','',d)['commands'][0])
        self.assertTrue(native.command('x'*70000,'',d)['truncated'])
        self.assertIn('ATENCIÓN',native.claude('Write',dict(file_path=str(d/'.git/hooks/x'),content='x'),'',d)['effect'])
        with self.assertRaises(ValueError): native.codex_command(dict(kind='writeStdin',command='x'),d)
        with self.assertRaises(ValueError): native.codex_files(dict(changes=[dict(path='/etc/x',kind=dict(type='add'),diff='x')]),'',d)
    def test_delete_chat(self):
        d=self.folder(ESTADO='Uno')
        f=self.upload(b'nota','n.txt','text/plain')['id']
        p=self.state()['projects'][0]
        self.post('tasks',dict(self.t,id=uid(),conversation=p['conversation'],attachments=[f]))
        self.reject(409,self.post,'delete',dict(conversation=p['conversation']))
        self.s.finish(self.s.reserve(),'ok')
        self.say('privado',alone=True)
        self.say('suelto')
        self.reject(404,self.post,'delete',dict(conversation=p['conversation']),self.pair())
        self.reject(400,self.post,'delete',dict(conversation=p['direct']['codex'],group=True))
        self.assertTrue((self.root/'files'/f).exists())
        self.assertFalse(self.post('delete',dict(conversation=p['conversation']))['removed'])
        self.assertEqual([t['text'] for t in self.state()['tasks']],['privado'])
        self.assertFalse((self.root/'files'/f).exists())
        self.post('delete',dict(conversation=p['direct']['codex']))
        self.assertEqual(self.state()['tasks'],[])
        self.assertNotIn('history',{k:v for k,v in self.say('nuevo').items() if v==['usuario','suelto']})
        self.assertTrue((d/'ESTADO.md').exists())
    def test_delete_group(self):
        d=self.folder(ESTADO='Uno')
        gone=[]; self.s.forget=gone.append
        self.say('hola'); self.say('privado',alone=True)
        key=self.state()['projects'][0]['conversation']
        other=self.pair()
        self.assertFalse(self.post('delete',dict(conversation=key,group=True))['removed'])      # otro teléfono aún lo usa
        self.assertEqual((self.state()['projects'],len(self.state(other)['projects']),gone),([],1,[]))
        okey=self.state(other)['projects'][0]['conversation']
        self.assertTrue(self.post('delete',dict(conversation=okey,group=True),other)['removed'])
        self.assertEqual((gone,self.args.project,self.s.one('SELECT count(*) n FROM tasks')['n']),(['demo'],[],0))
        self.assertTrue((d/'ESTADO.md').exists())
    def upload(self,data,name,mime,key=None,h=None):
        key=key or uid()
        r=self.b.upload('/v1/files?'+urlencode(dict(id=key,name=name)),{**(h or self.h),'Content-Type':mime,'Content-Length':str(len(data))},io.BytesIO(data))
        return r
    def picture(self):
        out=self.root/'muestra.png'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=red:s=64x48','-frames:v','1','-y',str(out)],check=True)
        return out.read_bytes()
    def test_audio(self):
        sample=self.root/'voz.m4a'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=0.2',str(sample)],check=True)
        data=sample.read_bytes()
        f=self.upload(data,sample.name,'application/octet-stream')
        self.assertEqual((f['kind'],f['mime']),('audio','audio/mp4'))
        with self.assertRaises(Error): self.upload(b'no audio','voz.mp3','audio/mpeg')
        self.post('tasks',dict(self.t,attachments=[f['id']]))
        t=self.s.reserve()
        self.assertIn('codec_name=aac',t['prompt'])
        self.b.clear_shots('codex')
        (self.b.root/'salida'/'codex'/'00-voz.m4a').write_bytes(data)
        with self.s.db: self.s.send(t,self.b.shots('codex'))
        reply,=self.s.captures(t['id'])
        self.assertEqual(reply['kind'],'audio')
        path,mime=self.b.download('/v1/files/'+reply['id'],self.h)
        self.assertEqual((path.read_bytes(),mime),(data,'audio/mp4'))

    def test_files(self):
        group=self.state()['projects'][0]['conversation']
        img=self.upload(self.picture(),'../../foto.png','image/png')
        doc=self.upload('Presupuesto: ñandú'.encode(),'nota.txt','text/plain')
        self.assertEqual((img['kind'],img['name'],doc['kind']),('image','....foto.png'.lstrip('.'),'document'))
        self.assertEqual(self.upload(self.picture(),'x.png','image/png',img['id'])['name'],img['name'])
        with self.assertRaises(Error): self.upload(b'otro','x.png','image/png',img['id'])
        self.post('tasks',dict(self.t,agent='both',text='',conversation=group,attachments=[img['id'],doc['id']]))
        for t in self.state()['tasks']: self.assertEqual([f['name'] for f in t['attachments']],['foto.png','nota.txt'])
        t=self.s.reserve()
        self.assertIn('ñandú',t['prompt'])
        self.assertEqual(len(self.s.images(t['id'])),1)
        path,mime=self.b.download('/v1/files/'+img['id']+'?preview=1',self.h)
        self.assertEqual((mime,path.read_bytes()[:2]),('image/jpeg',b'\xff\xd8'))
        self.assertEqual(self.b.download('/v1/files/'+doc['id'],self.h)[0].read_text(),'Presupuesto: ñandú')
        for bad in ('../state','0','/etc/passwd'):
            with self.assertRaises(Error): self.b.download('/v1/files/'+bad,self.h)
        other=self.pair()
        with self.assertRaises(Error): self.b.download('/v1/files/'+img['id'],other)
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid(),attachments=[img['id']]),other)
    def test_files_rejected(self):
        for data,name,mime in [(b'\x00\x01\xff'*50,'a.bin','application/octet-stream'),(b'no es imagen','a.png','image/png'),
                               (b'%PDF-roto','a.pdf','application/pdf'),(b'no es zip','a.docx','application/x')]:
            with self.assertRaises(Error): self.upload(data,name,mime)
        with self.assertRaises(Error): self.upload(b'','a.txt','text/plain')
        with self.assertRaises(OSError):
            self.b.upload('/v1/files?id='+uid()+'&name=a.txt',{**self.h,'Content-Type':'text/plain','Content-Length':'50'},io.BytesIO(b'corto'))
        self.assertEqual(list((self.root/'files').iterdir()),[])
        playlist=b'#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n'
        with self.assertRaises(Error): self.upload(playlist,'a.mp4','video/mp4')
    def test_video(self):
        out=self.root/'v.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc=d=3:s=160x120:r=10','-pix_fmt','yuv420p','-y',str(out)],check=True)
        v=self.upload(out.read_bytes(),'v.mp4','video/mp4')
        self.assertEqual((v['kind'],len(list((self.root/'files'/v['id']).glob('*.jpg')))),('video',6))
    def test_direct(self):
        self.args.hour=self.args.day=50
        p=self.state()['projects'][0]
        self.assertEqual(len({p['conversation'],*p['direct'].values()}),5)
        for i in range(8):
            self.post('tasks',dict(self.t,id=uid(),agent='claude',text=f'Secreto {i}',conversation=p['direct']['claude']))
            self.s.finish(self.s.reserve(),json.dumps(dict(reply='ok')))
        self.post('tasks',dict(self.t,id=uid(),agent='claude',text='¿Qué dije?',conversation=p['direct']['claude']))
        prompt=json.loads(self.s.reserve()['prompt'])
        self.assertEqual(prompt['chat'],'individual')
        self.assertIn(['usuario','Secreto 7'],prompt['history'])
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid(),conversation=p['direct']['claude']))
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid(),agent='both',conversation=p['direct']['claude']))
        self.assertEqual(len(self.state()['tasks']),9)
        self.post('tasks',dict(self.t,id=uid(),conversation=p['conversation']))
        self.assertNotIn('Secreto',self.s.task(self.state()['tasks'][-1]['id'])['prompt'] if self.state()['tasks'][-1]['agent']=='codex' else self.s.one("SELECT prompt FROM tasks WHERE agent='codex'")['prompt'])
    def test_grant(self):
        self.assertEqual(self.s.grant(None,['otro'])['projects'],['demo','otro'])
        self.pair()
        with self.assertRaises(Error): self.s.grant(None,['tercero'])
    def test_images_to_agents(self):
        pic=self.root/'0.jpg'; pic.write_bytes(b'\xff\xd8x')
        sent=[]
        p=Protocol('codex','hola','/tmp',lambda *a:None,sent.append,[pic])
        self.assertEqual(p.images,[str(pic)])
    def test_read(self):
        self.args.paths['demo']=self.root
        (self.root/'hola.txt').write_text('saludo')
        self.post('tasks',dict(self.t,text='/leer hola.txt'))
        self.assertIn('saludo',self.s.reserve()['prompt'])
        (self.root/'otro.txt').symlink_to(self.root/'hola.txt')
        for name in ['otro.txt','../hola.txt']:
            with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid(),text='/leer '+name))
    def test_group(self):
        group=self.state()['projects'][0]['conversation']
        for a in ['codex','claude','both']:
            d=dict(self.t,conversation=group,id=uid(),agent=a,text=a)
            self.assertEqual(self.post('tasks',d)['status'],'queued')
            self.post('tasks',d)
            for agent in (['codex','claude'] if a=='both' else [a]):
                t=self.s.reserve()
                self.assertEqual(t['agent'],agent)
                if a!='codex': self.assertIn('Hola de codex',t['prompt'])
                self.s.finish(t,'Hola de '+agent)
        state=self.state()
        self.assertFalse(state['approvals'])
        self.assertEqual(len(state['tasks']),4)
        self.assertTrue(all(t['sentSeq']<t['replySeq'] for t in state['tasks']))
        self.assertEqual(*[self.s.task(t['id'])['prompt'] for t in state['tasks'][:2]])
        self.assertEqual([t['message'] for t in state['tasks'][:2]],[d['id']]*2)
        self.args.hour=5
        with self.assertRaises(Error): self.post('tasks',dict(d,id=uid()))
        self.assertEqual(len(self.state()['tasks']),4)
    def test_reconnect(self):
        self.post('tasks',self.t)
        t=self.s.reserve()
        cursor=self.state()['next']
        self.s.finish(t,'Respuesta mientras el teléfono no consulta')
        resumed=self.state(query='?after='+str(cursor))
        self.assertEqual([e['type'] for e in resumed['events']],['response','completed'])
        self.assertEqual(resumed['tasks'][0]['reply'],'Respuesta mientras el teléfono no consulta')
        self.assertFalse(self.state(query='?after='+str(resumed['next']))['events'])

    def test_outside(self):
        for name in ['../escape.txt','/tmp/escape.txt','abc.sh','.oculto.md']:
            self.post('tasks',dict(self.t,id=uid()))
            self.propose(name)
            self.assertFalse(self.state()['approvals'])
            self.assertEqual(self.state()['tasks'][0]['status'],'failed')

    def test_substitution(self):
        self.post('tasks',self.t)
        folder=self.root/'proyecto'
        folder.mkdir()
        self.args.paths['demo']=folder
        self.s.finish(self.s.reserve(),'{"reply":"Pendiente","create":{"path":"a.txt","content":"OK"}}')
        folder.rename(self.root/'anterior')
        folder.mkdir()
        self.approve()
        self.assertFalse((folder/'a.txt').exists())
        self.assertEqual(self.state()['approvals'][0]['result'],'failed')

    def test_group_handoff(self):
        group=self.state()['projects'][0]['conversation']
        self.post('tasks',dict(self.t,conversation=group))
        self.s.finish(self.s.reserve(),'{"reply":"Mi respuesta","handoff":"Revisar"}')
        child=self.s.reserve()
        self.assertEqual(child['sender'],'codex')
        self.assertEqual(child['conversation'],group)
        self.assertNotIn('history',json.loads(child['prompt']))
        self.s.finish(child,'{"reply":"Hecho","handoff":"Repetir"}')
        self.assertFalse(self.s.reserve())
        self.assertEqual(self.state()['events'][-1]['type'],'blocked')

    def test_group_reopen(self):
        group=self.state()['projects'][0]['conversation']
        self.post('tasks',dict(self.t,conversation=group))
        self.propose()
        self.s.db.commit()
        opened=Store(self.root/'state')
        self.addCleanup(opened.db.close)
        opened.configure(self.args,self.ready)
        self.b=Bridge(opened,self.root)
        self.assertEqual(self.state()['projects'][0]['conversation'],group)
        self.assertEqual(self.state()['approvals'][0]['status'],'expired')
        with self.assertRaises(Error): self.approve()
        self.assertFalse((self.root/'hola.txt').exists())

    def test_waiting_does_not_block_chat(self):
        self.post('tasks',self.t)
        self.propose()
        self.s.running.clear()
        self.assertEqual(self.state()['agents'][0]['status'],'waiting')
        self.post('tasks',dict(self.t,id=uid(),agent='claude'))
        t=self.s.reserve()
        self.s.finish(t,'Otra respuesta')
        self.assertFalse((self.root/'hola.txt').exists())
        self.approve()
        state=self.state()
        self.assertGreater(state['approvals'][0]['seq'],state['tasks'][0]['replySeq'])
        self.assertEqual((self.root/'hola.txt').read_text(),'Hola')

    def test_once(self):
        with self.assertRaises(Error): self.post('pair',dict(name='otro',code=self.code))
    def test_expiration(self):
        code=self.s.issue()
        self.s.until=0
        with self.assertRaises(Error): self.post('pair',dict(name='otro',code=code))
    def test_scope(self):
        with self.assertRaises(Error): self.post('tasks',dict(self.t,project='../demo'))
        with self.assertRaises(Error): self.state({**self.h,'X-Rory-PC':'other'})
        self.post('tasks',self.t)
        self.propose()
        other=self.pair()
        self.assertFalse(self.state(other)['tasks'])
        with self.assertRaises(Error):
            self.post('decisions',dict(id=self.state()['approvals'][0]['id'],decision='approve'),other)
    def test_revoke(self):
        self.post('tasks',self.t)
        self.post('revoke',{})
        with self.assertRaises(Error): self.state()
        self.assertIsNone(self.s.reserve())
    def test_dedup(self):
        self.post('tasks',self.t)
        self.post('tasks',self.t)
        self.assertEqual(len(self.state()['tasks']),1)
        with self.assertRaises(Error): self.post('tasks',dict(self.t,text='otro'))
    def test_reject(self):
        self.post('tasks',self.t)
        self.propose()
        self.assertIsNone(self.s.reserve())
        d=dict(id=self.state()['approvals'][0]['id'],decision='reject')
        self.assertEqual(self.post('decisions',d),self.post('decisions',d))
        with self.assertRaises(Error): self.post('decisions',dict(d,decision='approve'))
        self.assertIsNone(self.s.reserve())
        self.assertFalse((self.root/'hola.txt').exists())
        self.assertEqual(self.state()['tasks'][0]['status'],'rejected')
    def test_expired(self):
        self.post('tasks',self.t)
        self.propose()
        ident=self.state()['approvals'][0]['id']
        self.s.sql('UPDATE approvals SET expires=0')
        self.s.db.commit()
        with self.assertRaises(Error): self.post('decisions',dict(id=ident,decision='approve'))
        self.assertIsNone(self.s.reserve())
    def test_restart(self):
        self.post('tasks',self.t)
        self.s.reserve()
        self.s.configure(self.args,self.ready)
        self.assertFalse(self.s.reserve())
        self.assertEqual(self.state()['tasks'][0]['status'],'uncertain')
    def test_handoff(self):
        self.args.turns=5
        self.args.handoffs=4
        self.post('tasks',self.t)
        self.s.finish(self.s.reserve(),'{"reply":"privado","handoff":"responde OK"}')
        self.assertFalse(self.state()['approvals'])
        child=self.s.reserve()
        self.assertNotIn('privado',child['prompt'])
        self.assertEqual(child['agent'],'claude')
        self.assertEqual(child['parent'],self.t['id'])
        self.s.finish(child,'{"reply":"OK","handoff":"otra vez"}')
        self.assertEqual(len(self.state()['tasks']),2)
        self.assertEqual(self.state()['events'][-1]['type'],'blocked')
    def test_summary(self):
        self.post('tasks',self.t)
        self.s.finish(self.s.reserve(),'{"reply":"OK","summary":"prueba"}')
        self.assertEqual(self.state()['projects'][0]['codex'],'prueba')
    def test_limits(self):
        self.args.turns=1
        self.post('tasks',self.t)
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid(),conversation=self.t['id']))
        self.args.hour=1
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid()))
    def test_handoff_limit(self):
        self.args.handoffs=0
        self.post('tasks',self.t)
        self.s.finish(self.s.reserve(),'{"reply":"ok","handoff":"prueba"}')
        self.assertEqual(len(self.state()['tasks']),1)
    def test_disabled(self):
        self.s.ready['codex']=False
        with self.assertRaises(Error): self.post('tasks',self.t)
        self.assertIsNone(self.s.reserve())
    def test_cursor(self):
        self.post('tasks',self.t)
        for _ in range(110): self.s.event(self.s.task(self.t['id']),'progress','avance')
        st=self.state()
        self.assertTrue(st['more'])
        self.assertEqual(len(self.state(query='?after='+str(st['next']))['events']),11)
    def test_worker(self):
        def fake(a,p,c,h,t,emit,stop):
            emit('running','inicio')
            return 'OK'
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=fake):
            w=threading.Thread(target=self.b.worker)
            w.start()
            try:
                self.post('tasks',self.t)
                for _ in range(100):
                    if self.state()['tasks'][0]['status']=='completed': break
                    time.sleep(.01)
                self.assertEqual(self.state()['tasks'][0]['reply'],'OK')
            finally:
                with self.b.cv:
                    self.s.stopping=True
                    self.b.cv.notify_all()
                w.join()
    def test_tls(self):
        ctx,pin=tls(self.root)
        client=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname=False
        client.load_verify_locations(str(self.root/'cert.pem'))
        incoming,outgoing=ssl.MemoryBIO(),ssl.MemoryBIO()
        server=ctx.wrap_bio(incoming,outgoing,server_side=True)
        phone=client.wrap_bio(outgoing,incoming)
        for _ in range(5):
            for endpoint in [phone,server]:
                try: endpoint.do_handshake()
                except ssl.SSLWantReadError: pass
        import hashlib
        self.assertEqual(hashlib.sha256(phone.getpeercert(True)).hexdigest(),pin)
        phone.write(('GET /v1/state HTTP/1.0\r\nAuthorization: '+self.h['Authorization']+
                     '\r\nX-Rory-PC: '+self.s.pc+'\r\n\r\n').encode())
        class Stream:
            def makefile(self,*args): return io.BytesIO(server.read())
            def sendall(self,body): server.write(body)
        Handler(Stream(),('localhost',0),type('Fixture',(),{'bridge':self.b}))
        self.assertIn(b'200 OK',phone.read())
        body=b''
        while True:
            try: part=phone.read()
            except ssl.SSLWantReadError: break
            if not part: break
            body+=part
        self.assertEqual(json.loads(body)['pc'],self.s.pc)
    def test_codex(self):
        sent=[]
        p=Protocol('codex','hola','/tmp',lambda *a:None,sent.append)
        p.start()
        p.receive(dict(id=1,result={}))
        self.assertEqual(sent[-1]['method'],'account/rateLimits/read')
        p.receive(dict(id=4,result=dict(ordinaryUsageAllowed=True,rateLimits=dict(
            planType='plus',credits=dict(hasCredits=False,unlimited=False),primary=dict(usedPercent=10)))))
        p.receive(dict(id=2,result=dict(thread=dict(id='a'),cwd='/tmp',modelProvider='openai',
            sandbox=dict(type='readOnly'),approvalPolicy='never')))
        self.assertEqual(sent[-1]['method'],'turn/start')
        p.receive(dict(id=3,result=dict(turn=dict(id='b'))))
        self.assertFalse(p.started)
        p.receive(dict(method='turn/started',params=dict(threadId='a',turn=dict(id='b'))))
        p.receive(dict(method='item/completed',params=dict(threadId='a',turnId='b',item=dict(type='agentMessage',text='OK'))))
        self.assertEqual(p.receive(dict(method='turn/completed',params=dict(threadId='a',turn=dict(id='b',status='completed')))),'OK')
    def test_native_denied(self):
        sent=[]
        p=Protocol('codex','hola','/tmp',print,sent.append)
        with self.assertRaises(RuntimeError): p.receive(dict(method='item/commandExecution/requestApproval',id=5))
        self.assertEqual(sent[-1]['result']['decision'],'decline')
    def test_claude(self):
        p=Protocol('claude','hola','/tmp',lambda *a:None,lambda x:None)
        p.receive(dict(type='system',subtype='init',tools=[]))
        self.assertEqual(p.receive(dict(type='result',subtype='success',result='OK')),'OK')
        with self.assertRaises(RuntimeError): p.receive(dict(type='system',subtype='init',tools=['Bash']))

    def test_scope_network(self):
        for ip in ['0.0.0.0','1.1.1.1','100.64.1.1','169.254.2.3']:
            self.assertFalse(private(ip))
        for ip in ['127.0.0.1','192.168.0.2','172.16.0.9','10.2.3.4']:
            self.assertTrue(private(ip))
    def test_cost_lock(self):
        with patch('sys.stdin.isatty',return_value=False),patch('agents.available') as probe:
            self.assertFalse(any(eligible(self.args,self.root).values()))
            probe.assert_not_called()
        with patch('sys.stdin.isatty',return_value=True),patch('sys.stdout.isatty',return_value=True),patch('agents.available',return_value=True),patch('builtins.input',return_value=''),patch('builtins.print'):
            self.assertFalse(any(eligible(self.args,self.root).values()))
    def test_no_provider_keys(self):
        import agents,os
        with patch.dict(os.environ,dict(OPENAI_API_KEY='dummy',ANTHROPIC_API_KEY='dummy')):
            self.assertFalse({'OPENAI_API_KEY','ANTHROPIC_API_KEY'} & agents.environment(self.root).keys())
    def test_long_poll(self):
        def post():
            time.sleep(.03)
            self.post('tasks',self.t)
        w=threading.Thread(target=post)
        w.start()
        st=self.state(query='?after=0&wait=2')
        w.join()
        self.assertEqual(st['events'][0]['task'],self.t['id'])
    def test_private_audit(self):
        self.post('tasks',dict(self.t,text='Marcador confidencial de prueba'))
        events=[dict(row) for row in self.s.sql('SELECT * FROM events')]
        self.assertNotIn('confidencial',str(events))
        self.assertNotIn(self.h['Authorization'][7:],str(events))
        self.assertIn('queued',[e['type'] for e in events])
    def test_agent_error(self):
        p=Protocol('claude','hola','/tmp',lambda *a:None,lambda x:None)
        p.receive(dict(type='system',subtype='api_retry'))
        with self.assertRaises(RuntimeError): p.receive(dict(type='system',subtype='api_retry'))
    def test_claude_ack(self):
        p=Protocol('claude','hola','/tmp',lambda *a:None,lambda x:None)
        p.receive(dict(type='system',subtype='init',tools=[]))
        self.assertFalse(p.started)
        p.receive(dict(type='user',message=dict(content='hola')))
        self.assertTrue(p.started)
    def test_turn_mismatch(self):
        p=Protocol('codex','hola','/tmp',lambda *a:None,lambda x:None)
        p.started=True
        p.thread='t'
        p.turn='1'
        p.receive(dict(method='item/completed',params=dict(threadId='t',turnId='2',item=dict(type='agentMessage',text='otro'))))
        self.assertIsNone(p.reply)

    def test_block_uncertain_quota(self):
        for result in [{},{'ordinaryUsageAllowed':None},{'ordinaryUsageAllowed':False},
                       dict(ordinaryUsageAllowed=True,rateLimits=dict(planType='plus',credits=dict(
                           hasCredits=True,unlimited=False),primary=dict(usedPercent=10)))]:
            sent=[]
            p=Protocol('codex','hola','/tmp',lambda *a:None,sent.append)
            with self.assertRaises(QuotaError): p.receive(dict(id=4,result=result))
            self.assertFalse(sent)
    def test_pc_shares_chats(self):
        phone=self.state()['device']
        me=self.b.pc('me')
        self.assertEqual(me,phone)
        self.b.pc('add_project','secreto',self.root)
        self.assertEqual([p['id'] for p in self.state()['projects']],['demo'])
        seen=self.b.pc('state',me,0)
        self.assertEqual([p['id'] for p in seen['projects']],['demo','secreto'])
        group=self.state()['projects'][0]['conversation']
        self.assertEqual(seen['projects'][0]['conversation'],group)
        self.b.pc('create',me,dict(self.t,conversation=group,text='Desde la PC'))
        self.assertEqual([(t['text'],t['sender']) for t in self.state()['tasks']],[('Desde la PC',phone)])
        self.b.pc('create',me,dict(self.t,id=uid(),project='secreto',text='Privado'))
        self.assertEqual(len(self.state()['tasks']),1)
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid(),project='secreto'))
        self.b.pc('allow',me,'secreto',True)
        self.assertEqual(len(self.state()['tasks']),2)
        self.b.pc('allow',me,'secreto',False)
        self.assertEqual(len(self.state()['tasks']),1)
        self.assertFalse(self.s.local)
    def test_pc_approves_for_phone(self):
        self.post('tasks',self.t)
        self.propose()
        a=self.b.pc('state',self.b.pc('me'),0)['approvals'][0]
        self.b.pc('decide',self.b.pc('me'),dict(id=a['id'],decision='approve'))
        self.assertEqual((self.root/'hola.txt').read_text(),'Hola')
        with self.assertRaises(Error): self.post('decisions',dict(id=a['id'],decision='reject'))
    def test_first_phone_continues_pc_chats(self):
        self.post('revoke',{})
        me=self.b.pc('me')
        self.assertEqual(self.b.pc('me'),me)
        group=self.b.pc('state',me,0)['projects'][0]['conversation']
        self.b.pc('create',me,dict(self.t,conversation=group,text='Antes del QR'))
        with self.assertRaises(Error): self.b.dispatch('GET','/v1/state',{'X-Rory-PC':self.s.pc,'Authorization':'Bearer None'},{})
        self.s.sharing=['demo']
        self.assertEqual([t['text'] for t in self.state(self.pair())['tasks']],['Antes del QR'])
        self.assertEqual(len(self.b.pc('people')),1)
    def test_busy_chat_hides_no_other(self):
        """Un chat con más de 100 mensajes no hace desaparecer a los demás, ni en la PC ni en el teléfono."""
        self.say('antiguo',alone=True)
        for i in range(120): self.say(f'n{i}')
        phone=[t['text'] for t in self.state()['tasks']]
        self.assertEqual((len(phone),phone[0],phone[-1]),(100,'n119','antiguo'))
        self.assertNotIn('steps',self.state()['tasks'][0])
        pc=self.b.pc('state',self.b.pc('me'),0)['tasks']
        self.assertEqual((len(pc),pc[0]['text'],pc[-1]['text']),(121,'n119','antiguo'))
    def test_steps(self):
        said='Voy.\nAVANCE 1/3: Leer\n**AVANCE 2/3: Monta el `video`**\nAVANCE 5/3: mal'
        self.assertEqual(native.steps(said),(2,3,'Monta el video'))
        self.assertEqual(native.without_steps('AVANCE 3/3: Compruebo\nListo.'),'Listo.')
        for text in ('Hay un AVANCE 2/3 en el texto','PASO','AVANCE: bien','avance 1/2: x'): self.assertIsNone(native.steps(text)); self.assertEqual(native.without_steps(text),text)
        got=[]; emit=lambda k,m: got.append(m) if k=='steps' else None
        P=Protocol('claude','x','/',emit,None,role='work'); P.initialized=True
        P.receive(dict(type='assistant',message=dict(content=[dict(type='text',text='AVANCE 1/2: Leo'),dict(type='tool_use',name='Read',input={})])))
        P=Protocol('codex','x','/',emit,None,role='work'); P.thread,P.turn,P.started='h','t',True
        for text in ('Hecho todo.','AVANCE 2/2: Compruebo'): P.receive(dict(method='item/completed',params=dict(threadId='h',turnId='t',item=dict(type='agentMessage',text=text))))
        self.assertEqual(P.reply,'Hecho todo.')
        P=antigravity.Protocol('x','/',emit,None,(),'','work',None,{}); P.session='s'
        for text in ('AVANCE 1/','4: Dibujo','\nsigo'): P.receive(dict(method='session/update',params=dict(sessionId='s',update=dict(sessionUpdate='agent_message_chunk',messageId='a',content=dict(type='text',text=text)))))
        self.assertEqual(got,[(1,2,'Leo'),(2,2,'Compruebo'),(1,4,'Dibujo')])
        self.folder(); self.args.work.add('demo'); self.post('tasks',self.t); seen=[]
        def run(a,prompt,cwd,home,seconds,emit,stop,**extra):
            emit('running','x'); emit('steps',(2,5,'Monto')); seen.append(self.b.pc('state',self.b.pc('me'),0)['tasks'][0]); return 'AVANCE 5/5: Fin\nListo'
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=run):
            w=threading.Thread(target=self.b.worker); w.start(); end=time.time()+5
            while self.state()['tasks'][0]['status']!='completed' and time.time()<end: time.sleep(.02)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join()
        self.assertEqual((list(seen[0]['steps']),seen[0]['progress']),([2,5,'Monto'],'Codex va por el paso 2 de 5: Monto'))
        self.assertGreater(seen[0]['started'],0); self.assertEqual(self.state()['tasks'][0]['reply'],'Listo')
    def test_unlimited(self):
        self.assertEqual((self.args.hour,self.args.day),(0,0))
        direct=self.state()['projects'][0]['direct']['codex']
        for i in range(60):
            self.post('tasks',dict(self.t,id=uid(),conversation=direct))
            self.s.finish(self.s.reserve(),'ok')
        for bad in (['--hour','-1'],['--hour','9','--day','5']):
            with self.assertRaises(SystemExit),patch('sys.stderr',io.StringIO()): options(['serve',*bad])
    def fails(self,exc):
        t=dict(self.t,id=uid())
        self.post('tasks',t)
        with patch('agents.available',return_value=True),patch('agents.run',side_effect=exc):
            w=threading.Thread(target=self.b.worker); w.start()
            for _ in range(100):
                if self.state()['tasks'][0]['status'] not in ('queued','starting','running'): break
                time.sleep(.02)
            with self.b.cv: self.s.stopping=True; self.b.cv.notify_all()
            w.join(); self.s.stopping=False
        return self.state()['tasks'][0]['status'],self.state()['agents'][0]
    def test_exhausted_comes_back(self):
        import agents
        status,agent=self.fails(agents.Exhausted(time.time()+3600))
        self.assertEqual((status,agent['status']),('failed','unavailable'))
        self.assertIn('Se acabaron los tokens',agent['reason'])
        with self.assertRaises(Error): self.post('tasks',dict(self.t,id=uid()))
        with patch('store.now',return_value=int(time.time())+3700):
            self.assertEqual((self.state()['agents'][0]['status'],self.state()['agents'][0]['reason']),('ready',''))
            self.post('tasks',dict(self.t,id=uid()))
    def test_pauses(self):
        import agents
        self.fails(agents.Transient())
        self.assertIn('codex',self.s.resume)
        self.s.resume.clear(); self.s.ready['codex']=True
        for exc in (agents.QuotaError(),RuntimeError()):      # posible cobro o anomalía: solo se reanuda a mano
            self.fails(exc)
            self.assertEqual((self.s.ready['codex'],self.s.resume),(False,{}))
            self.s.ready['codex']=True
    def test_exhausted_detection(self):
        from agents import Exhausted,check_codex_quota
        base=dict(planType='plus',credits=dict(hasCredits=False,unlimited=False),primary=dict(usedPercent=100,resetsAt=1900000000),secondary=dict(usedPercent=10,resetsAt=1950000000))
        with self.assertRaises(Exhausted) as e: check_codex_quota(base)
        self.assertEqual(e.exception.until,1900000000)
        for change in (dict(credits=dict(hasCredits=True,unlimited=False)),dict(spendControlReached=True),dict(primary={})|dict(secondary=None)):
            with self.assertRaises(QuotaError) as e: check_codex_quota({**base,**change})
            self.assertNotIsInstance(e.exception,Exhausted)
        p=Protocol('claude','hola','/tmp',lambda *a:None,lambda x:None)
        info=dict(status='rejected',isUsingOverage=False,overageStatus='rejected',resetsAt=1900000000)
        with self.assertRaises(Exhausted): p.receive(dict(type='rate_limit_event',rate_limit_info=info))
        with self.assertRaises(QuotaError) as e: p.receive(dict(type='rate_limit_event',rate_limit_info={**info,'isUsingOverage':True}))
        self.assertNotIsInstance(e.exception,Exhausted)
    def test_claude_overage(self):
        p=Protocol('claude','hola','/tmp',lambda *a:None,lambda x:None)
        info=dict(status='allowed',isUsingOverage=False,overageStatus='rejected')
        p.receive(dict(type='rate_limit_event',rate_limit_info=info))
        for change in [dict(status='rejected'),dict(isUsingOverage=True),dict(overageStatus='allowed')]:
            with self.assertRaises(QuotaError):
                p.receive(dict(type='rate_limit_event',rate_limit_info={**info,**change}))
    def test_antigravity_quota_multimodel_and_report(self):
        # Un modelo Gemini al 0 % no pausa a otro modelo Gemini con cuota disponible.
        mixed='Gemini Pro\tFive Hour Limit Remaining\t0%\t2026-12-26T02:19:19Z\nGemini Flash\tFive Hour Limit Remaining\t80%\t2026-12-26T03:00:00Z\n'
        seen=[]
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(dict(response=mixed)),'')),patch('antigravity.command',return_value=[]):
            self.assertTrue(antigravity.check_quota({},self.root,report=seen.append))
        self.assertEqual(seen[-1]['percent'],80)
        # Si todos los grupos Gemini están al 0 %, pausa hasta la renovación más pronta.
        both_zero='Gemini Pro\tFive Hour Limit Remaining\t0%\t2026-12-26T04:00:00Z\nGemini Flash\tFive Hour Limit Remaining\t0%\t2026-12-26T02:19:19Z\n'
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(dict(response=both_zero)),'')),patch('antigravity.command',return_value=[]):
            with self.assertRaises(antigravity.Quota) as c: antigravity.check_quota({},self.root)
        self.assertEqual(c.exception.until,1798251559)
        # En el mismo grupo, una ventana al 0 % (5h) sí agota ese grupo aunque la semanal tenga saldo.
        same_group='Gemini Models\tWeekly Limit Remaining\t55%\t2027-01-01T00:00:00Z\nGemini Models\tFive Hour Limit Remaining\t0%\t2026-12-26T02:19:19Z\n'
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,json.dumps(dict(response=same_group)),'')),patch('antigravity.command',return_value=[]):
            with self.assertRaises(antigravity.Quota) as c: antigravity.check_quota({},self.root)
        self.assertEqual(c.exception.until,1798251559)
    def test_quota_visible_and_persisted(self):
        from agents import check_codex_quota
        got=[]
        check_codex_quota(dict(planType='plus',credits=dict(hasCredits=False,unlimited=False),primary=dict(usedPercent=20,resetsAt=1900000000),secondary=dict(usedPercent=10,resetsAt=1950000000)),got.append)
        self.assertEqual(got[-1]['percent'],80)
        with self.s.db: self.s.set_quota('codex',got[-1])
        ag={a['id']:a for a in self.state()['agents']}
        self.assertEqual(ag['codex']['quota']['percent'],80)
        reloaded=Store(self.root/'state')
        try: self.assertEqual(reloaded.quotas['codex']['percent'],80)
        finally: reloaded.db.close()
    def test_purge_copies_and_files(self):
        self.s.files=self.root/'files'; self.s.copies=self.root/'copias'
        old_id,act_id,mid_id=uid(),uid(),uid()
        now_=int(time.time())
        # Crear tres tareas: una vieja terminada, una reciente terminada y una activa
        for tid,st,ts in ((old_id,'completed',now_-40*86400),(mid_id,'completed',now_-100),(act_id,'running',now_-40*86400)):
            self.post('tasks',dict(self.t,id=tid,text='t'))
            with self.s.db:
                self.s.sql('UPDATE tasks SET status=?,created=? WHERE id=?',(st,ts,tid))
                self.s.sql('INSERT INTO changes VALUES (?,?,?,?,?,0)',(tid,'/tmp/x.txt','modify',1,'abc'))
            p=self.s.copies/tid; p.mkdir(parents=True,exist_ok=True); (p/'x.txt').write_bytes(b'x'*4096)
        # Archivos: uno viejo en tarea terminada, uno viejo en tarea activa, uno huérfano viejo y uno recién subido
        f_old=self.upload(b'hola','old.txt','text/plain')['id']
        f_act=self.upload(b'hola','act.txt','text/plain')['id']
        f_orp=self.upload(b'hola','orp.txt','text/plain')['id']
        f_new=self.upload(b'hola','new.txt','text/plain')['id']
        with self.s.db:
            self.s.sql('INSERT INTO attached VALUES (?,?,0)',(old_id,f_old))
            self.s.sql('INSERT INTO attached VALUES (?,?,0)',(act_id,f_act))
            for fid in (f_old,f_act,f_orp): self.s.sql('UPDATE files SET created=? WHERE id=?',(now_-100*86400,fid))
            res=self.s.purge(copy_days=30,file_days=90,copy_mb=0,file_mb=0)
        self.assertEqual(res['copies'],1); self.assertEqual(res['files'],2)
        # La copia vieja se borró y sus filas de changes desaparecieron; la reciente y la activa siguen intactas
        self.assertFalse((self.s.copies/old_id).exists())
        self.assertIsNone(self.s.one('SELECT * FROM changes WHERE task=?',old_id))
        self.assertTrue((self.s.copies/mid_id).exists())
        self.assertTrue((self.s.copies/act_id).exists())
        self.assertIsNotNone(self.s.one('SELECT * FROM changes WHERE task=?',act_id))
        # Archivos: viejo y huérfano purgados; activo y recién subido intactos
        self.assertFalse((self.s.files/f_old).exists())
        self.assertFalse((self.s.files/f_orp).exists())
        self.assertTrue((self.s.files/f_act).exists())
        self.assertTrue((self.s.files/f_new).exists())
    def test_inline_captures_level_steps_and_stamp(self):
        self.s.files=self.root/'files'
        img=self.picture()
        self.post('tasks',self.t)
        t=self.s.reserve()
        self.s.steps[t['id']]=(2,4,'Compilando')
        st=self.b.dispatch('GET','/v1/state?after=0&captures=1',self.h,{})
        self.assertEqual(st['tasks'][0]['steps'],(2,4,'Compilando'))
        self.assertGreater(st['tasks'][0]['started'],0)
        self.assertEqual(st['projects'][0]['level'],2)
        import files
        k=uid()
        files.receive(self.s.files,k,'cap.png','image/png',len(img),io.BytesIO(img))
        with self.s.db:
            self.s.send(t,[(k,'cap.png','image/png',len(img))])
            self.s.finish(t,'Aquí la captura')
        # Con ?captures=1 no se crea el mensaje sintético aparte; la captura viene dentro de la respuesta
        st_inline=self.b.dispatch('GET','/v1/state?after=0&captures=1',self.h,{})
        self.assertEqual(len(st_inline['tasks']),1)
        self.assertEqual([c['name'] for c in st_inline['tasks'][0]['captures']],['cap.png'])
        # stamp() se mantiene estable sin cambios y cambia cuando se actualiza algo
        owner=st_inline['device']
        s1=self.s.stamp(owner); s2=self.s.stamp(owner)
        self.assertEqual(s1,s2)
        with self.s.db: self.s.set_quota('codex',dict(percent=50,reset=None,text='50 %',updated=int(time.time())))
        self.assertNotEqual(s1,self.s.stamp(owner))
    def test_monitor(self):
        from monitor import Monitor
        fake=self.root/'sys'
        def chip(n,name,**values):
            h=fake/'class/hwmon'/('hwmon'+str(n)); (h/'device/power').mkdir(parents=True)
            (h/'name').write_text(name)
            for k,v in values.items(): (h/k).write_text(str(v))
            return h
        chip(0,'k10temp',temp1_input=96125,temp1_label='Tctl')
        gpu=chip(10,'amdgpu',temp1_input=62000,temp1_label='edge',temp2_input=70000,temp2_label='junction',fan1_input=65535)
        (gpu/'device/gpu_busy_percent').write_text('7')
        chip(2,'nvme',temp1_input=36850,temp1_label='Composite',temp2_input=65261850,temp2_label='Sensor 1')
        chip(3,'dell_smm',fan1_input=2100,fan1_label='Processor Fan',fan3_input=65535,fan3_label='Video Fan')
        proc=self.root/'proc'; proc.mkdir()
        (proc/'meminfo').write_text('MemTotal: 1000 kB\nMemFree: 1 kB\nMemAvailable: 400 kB\n')
        (proc/'stat').write_text('cpu 10 0 10 80 0 0 0 0 0 0\n')
        (proc/'uptime').write_text('93780.65 125000.00')
        bat=fake/'class/power_supply/BAT0'; bat.mkdir(parents=True)
        for key,value in dict(type='Battery',capacity='72',status='Charging').items():
            (bat/key).write_text(value)
        m=self.b.monitor=Monitor(fake,proc)
        self.assertIsNone(Monitor(fake/'missing',proc).battery())
        m.sample()
        (proc/'stat').write_text('cpu 40 0 30 130 0 0 0 0 0 0\n'); m.read_at=-10
        r=self.b.dispatch('GET','/v1/monitor',self.h,{})
        self.assertEqual(r['uptime'],93780)
        self.assertEqual(r['battery'],dict(percent=72,status='Charging'))
        cpu,g,disk=r['sensors']
        self.assertEqual((cpu['temp'],cpu['level'],cpu['use']),(96,2,50))
        self.assertEqual((g['name'],g['temp'],g['hotspot'],g['use'],g['level']),('Tarjeta gráfica',62,70,7,0))
        self.assertEqual(disk['temp'],37)
        self.assertEqual(r['fans'],[dict(name='Procesador',rpm=2100)])
        self.assertEqual(r['memory'],dict(used=600*1024,total=1000*1024))
        self.assertEqual([p[1:] for p in r['history']],[(96,62)])
        # Dormida no se lee, para no despertarla
        (gpu/'device/power/runtime_status').write_text('suspended'); m.read_at=-10
        g=self.b.dispatch('GET','/v1/monitor',self.h,{})['sensors'][1]
        self.assertTrue(g['asleep']); self.assertIsNone(g['temp'])
        self.assertIn('monitor',self.state()['features'])
        self.reject(401,self.b.dispatch,'GET','/v1/monitor',{**self.h,'Authorization':'Bearer x'},{})
    def test_pc_controls(self):
        calls=[]
        def fake_out(args,**k):
            calls.append(tuple(args))
            if args[:2]==('wpctl','get-volume'): return 'Volume: 0.45 [MUTED]\n'
            if args==('brightnessctl','-c','backlight','get'): return '32768\n'
            if args==('brightnessctl','-c','backlight','max'): return '65535\n'
            return ''
        self.assertIn('controls',self.state()['features'])
        self.reject(401,self.b.dispatch,'GET','/v1/controls',{**self.h,'Authorization':'Bearer x'},{})
        with patch('bridge.subprocess.check_output',side_effect=fake_out):
            self.assertEqual(self.b.dispatch('GET','/v1/controls',self.h,{}),dict(volume=45,muted=True,brightness=50))
            calls.clear()
            self.assertEqual(self.b.dispatch('POST','/v1/controls',self.h,dict(volume=70,muted=False,brightness=80)),dict(ok=True))
            self.assertEqual(calls,[('wpctl','set-volume','@DEFAULT_AUDIO_SINK@','70%'),
                                    ('wpctl','set-mute','@DEFAULT_AUDIO_SINK@','0'),
                                    ('brightnessctl','-c','backlight','set','80%')])
            for bad in ({},dict(other=1),dict(volume=True),dict(volume=-1),dict(volume=101),dict(brightness=4),dict(brightness=101),dict(muted=1)):
                self.reject(400,self.b.dispatch,'POST','/v1/controls',self.h,bad)
        with patch('bridge.subprocess.check_output',side_effect=OSError):
            self.assertEqual(self.b.dispatch('GET','/v1/controls',self.h,{}),{})
            self.reject(503,self.b.dispatch,'POST','/v1/controls',self.h,dict(volume=50))
