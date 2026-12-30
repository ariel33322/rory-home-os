"""El panel en Firefox sin ventana, con rory-web y rory-panel de panel_nativo.sh; la prueba hace de rory-hw. Capturas en /tmp/nat/cap."""
import asyncio, json, os, re, socket, subprocess, sys, threading, time, base64, shutil, tempfile
import websockets
N='/tmp/nat'; shutil.rmtree(N+'/casa',ignore_errors=True); os.makedirs(N+'/casa'); CAP='/tmp/nat/cap'; shutil.rmtree(CAP,ignore_errors=True); os.makedirs(CAP)
hw,h2=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET); E={'volumen':45,'brillo':60,'silencio':0,'fase':1,'voz':1,'clave':1,'zona':'America/Hermosillo','fija':0}; visto=[]; T=dict(ok=True,temp=21.4,desc='Despejado',place='Hermosillo, Sonora',motivo='')
def f():
    while True:
        m=hw.recv(7000).decode()
        if not m: return
        if m=='estado': hw.send(('ajustes '+json.dumps(E,separators=(',',':'))).encode()); hw.send(json.dumps(dict(weather=T),ensure_ascii=False,separators=(',',':')).encode()); continue
        visto.append(m)
        if m.startswith('zona '): z=m[5:]; E.update(fija=int(z!='auto'),zona='America/Hermosillo' if z=='auto' else z)
        if m.startswith('lugar '): T.update(place=json.loads(m[6:])['n'],temp=8.2)
        for k in ('volumen','brillo'):
            if m.startswith(k+' '): E[k]=int(m.split()[1])
threading.Thread(target=f,daemon=True).start()
pn=subprocess.Popen(['sh','-c',f'exec {N}/rory-panel 3<&{h2.fileno()}'],pass_fds=[h2.fileno()],env=dict(RORY_CASA=N+'/casa',PANEL_WEB_UID=str(os.getuid()),ASAN_OPTIONS='detect_leaks=0',PATH='/usr/bin')); h2.close()
wb=subprocess.Popen([N+'/rory-web'],env=dict(ASAN_OPTIONS='detect_leaks=0',PATH='/usr/bin'))
perfil=tempfile.mkdtemp(); ff=subprocess.Popen(['firefox','--headless','--no-remote','--profile',perfil,'--remote-debugging-port','19222'],stdout=subprocess.DEVNULL,stderr=open(N+'/ff.txt','w'),env=dict(os.environ,MOZ_HEADLESS='1'))
async def main():
    for _ in range(80):
        try: w=await websockets.connect('ws://127.0.0.1:19222/session',max_size=None); break
        except OSError: await asyncio.sleep(.5)
    n=0; ev=[]
    async def c(me,**p):
        nonlocal n; n+=1; k=n; await w.send(json.dumps(dict(id=k,method=me,params=p)))
        while True:
            r=json.loads(await asyncio.wait_for(w.recv(),60))
            if r.get('id')==k:
                if r['type']!='success': raise Exception(r)
                return r['result']
            ev.append(r)
    await c('session.new',capabilities=dict(alwaysMatch=dict(acceptInsecureCerts=True)))
    await c('session.subscribe',events=['log.entryAdded']); x=(await c('browsingContext.getTree'))['contexts'][0]['context']
    async def js(t):
        r=await c('script.evaluate',expression=t,target=dict(context=x),awaitPromise=True)
        if r['type']!='success': raise Exception(r)
        return r['result'].get('value')
    async def foto(nom): r=await c('browsingContext.captureScreenshot',context=x); open(f'{CAP}/{nom}.png','wb').write(base64.b64decode(r['data']))
    async def tam(a,b): await c('browsingContext.setViewport',context=x,viewport=dict(width=a,height=b))
    async def hasta(t,s=15):
        for _ in range(s*5):
            if await js(t): return
            await asyncio.sleep(.2)
        raise Exception('no pasó: '+t+'\n'+str(await js('document.body.innerText')))
    seccion=lambda t: js(f"[...document.querySelectorAll('#nav button')].find(b=>b.textContent==={json.dumps(t)}).click()")
    await c('browsingContext.navigate',context=x,url='https://127.0.0.1:28443/',wait='complete'); await tam(390,800); await hasta("!!document.querySelector('#setup')"); await asyncio.sleep(.5); await foto('1-crear')
    await js("document.querySelector('#codigo').click()"); await asyncio.sleep(1); cod=[m for m in visto if m.startswith('codigo ')][-1].split()[1]
    llena=lambda **k: js(';'.join(f"document.querySelector('[name={a}]').value={json.dumps(b)}" for a,b in k.items())+";document.querySelector('form').requestSubmit()")
    await llena(user='Usuario',presence=cod,password='clave larga de prueba',confirm='clave larga de prueba'); await hasta("document.body.classList.contains('authenticated')&&document.body.innerText.includes('Estado del Echo')"); await foto('2-inicio-telefono')
    await js("document.querySelector('#menu').click()"); await asyncio.sleep(.5); await foto('3-menu-telefono')
    await seccion('Voz y activación'); await hasta("!!document.querySelector('[name=volumen]')"); await foto('4-voz-telefono'); await tam(1200,800); await asyncio.sleep(.3); await foto('5-voz-pc')
    await js("document.querySelector('[name=volumen]').value=33;document.querySelector('[name=umbral_armidel]').value=78;document.querySelector('#cfg').requestSubmit()"); await hasta("document.body.innerText.includes('Guardado en el Echo')"); assert 'volumen 33' in visto and any('"umbral":78' in m for m in visto),visto
    for s in ('Inteligencia artificial','Personalidad','Pantalla','Seguridad','Actualizaciones','Sistema'): await seccion(s); await hasta("!document.body.innerText.includes('Cargando')"); await asyncio.sleep(.2); await foto('6-'+s.split()[0])
    # la IA y la voz: sin clave no deja cambiar; con ella llegan proveedor, voz y clave, y se ven al volver
    pon=lambda k,v: js(f"(e=>{{e.value={json.dumps(v)};e.dispatchEvent(new Event('change'))}})(document.querySelector('[name={k}]'))"); guarda="document.querySelector('#cfg').requestSubmit()"
    await seccion('Inteligencia artificial'); await hasta("!!document.querySelector('[name=provider]')"); assert await js("document.querySelector('[name=voice]').value+document.querySelectorAll('[name=voice] option').length+document.querySelector('[name=provider]').value")=='Kore30gemini'
    await pon('provider','openai'); assert await js("document.querySelector('[name=api_key]').required&&document.querySelector('[name=voice]').value=='marin'"); n0=len(visto); await js(guarda); await asyncio.sleep(.5); assert len(visto)==n0,visto[n0:]
    await js("document.querySelector('[name=api_key]').value='sk-proj-'+'k'.repeat(156)"); await pon('voice','coral'); await pon('tts','local'); await js("document.querySelector('[name=velocidad]').value=120"); await foto('8-ia-pc'); await js(guarda); await hasta("document.body.innerText.includes('Guardado en el Echo')")
    aj=json.loads([m for m in visto if m.startswith('ajustes ')][-1][8:]); assert (aj['ia'],aj['tts'],aj['vel'],aj['v'])==(1,1,120,['Kore','coral']),aj; assert 'clave-openai sk-proj-'+'k'*156 in visto; E['clave']=3; E['problema']='Sin saldo en la cuenta de OpenAI'
    await tam(390,800); await seccion('Inicio'); await hasta("document.body.innerText.includes('Sin saldo')"); await seccion('Inteligencia artificial'); await hasta("!!document.querySelector('[name=provider]')"); assert await js("document.querySelector('[name=provider]').value+document.querySelector('[name=tts]').value+document.querySelector('[name=velocidad]').value")=='openailocal120'; await foto('9-ia-telefono')
    mal=await js("(async()=>{const s=await(await fetch('/api/status')).json();const r=[];for(const d of [{provider:'claude'},{voice:'Kore'},{model:'a b'},{model:'../x'},{tts:'x'},{velocidad:10},{provider:'gemini',voice:'marin'},{voice:'|'}])r.push((await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':s.csrf},body:JSON.stringify(d)})).status);return r.join()})()"); assert mal==','.join(['400']*8),mal
    await tam(1200,800)
    # ubicación (búsqueda real en Open-Meteo) y zona horaria
    await seccion('Ubicación y hora'); await hasta("document.body.innerText.includes('Hermosillo, Sonora · 21')||document.querySelector('#sitio')?.innerText.includes('21 °C')"); await foto('10-lugar-pc')
    await js("document.querySelector('[name=q]').value='Toluca';document.querySelector('#busca').requestSubmit()"); await hasta("document.querySelectorAll('#ciudades button').length>0"); await foto('11-lugar-busca'); await js("[...document.querySelectorAll('#ciudades button')].find(b=>b.innerText.includes('México')).click()"); await hasta("document.body.innerText.includes('Listo: el clima')"); lu=json.loads([m for m in visto if m.startswith('lugar ')][-1][6:]); assert lu['op']=='lugar' and lu['n'].startswith('Toluca') and abs(lu['lat']-19.29)<.1,lu
    await pon('zona','America/Tijuana'); await js(guarda); await hasta("document.body.innerText.includes('Guardado en el Echo')"); assert 'zona America/Tijuana' in visto and await js("document.querySelector('#hora').innerText.includes('Tijuana')"); await tam(390,800); await foto('12-lugar-telefono'); await pon('zona','auto'); await js(guarda); await asyncio.sleep(1); assert visto[-1]=='zona auto',visto[-1]
    mal=await js("(async()=>{const s=await(await fetch('/api/status')).json();const r=[];for(const d of [{zona:'../../etc/passwd'},{zona:'Marte/Base'},{zona:''},{zona:5},{lugar:'x'},{lugar:{n:'',lat:1,lon:1}},{lugar:{n:'a',lat:91,lon:1}},{lugar:{n:'a',lat:1}},{lugar:{n:'a\\nb',lat:1,lon:1}},{lugar:{n:'x'.repeat(64),lat:1,lon:1}},{zona:'auto',volumen:900}])r.push((await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':s.csrf},body:JSON.stringify(d)})).status);return r.join()})()"); assert mal==','.join(['400']*11),mal
    await js("fetch('/api/status').then(r=>r.json()).then(s=>fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':s.csrf},body:JSON.stringify({lugar:{n:'La \"Villa\"',lat:1.239,lon:-2}})}))"); await asyncio.sleep(.5); assert json.loads(visto[-1][6:])==dict(op='lugar',n='La "Villa"',lat=1.24,lon=-2),visto[-1]
    await tam(1200,800)
    await seccion('Personalidad'); await hasta("!!document.querySelector('#restore')"); await js("document.querySelector('#restore').click()"); await hasta("document.body.innerText.includes('Guardado en el Echo')")
    await c('browsingContext.reload',context=x,wait='complete'); await hasta("document.body.innerText.includes('Estado del Echo')")
    await js("document.querySelector('#logout').click()"); await hasta("!!document.querySelector('#login')"); await asyncio.sleep(.3); await foto('7-entrar')
    await llena(user='Usuario',password='mala'); await hasta("document.body.innerText.includes('incorrectos')"); await llena(user='Usuario',password='clave larga de prueba'); await hasta("document.body.innerText.includes('Estado del Echo')")
    print('OK; consola:',[e['params'].get('text') for e in ev if e.get('params',{}).get('level') in('error','warn')]); print(visto)
try: asyncio.run(main())
finally:
    for p in (ff,wb,pn): p.terminate()
    time.sleep(1); shutil.rmtree(perfil,ignore_errors=True); print(pn.poll(),wb.poll())
