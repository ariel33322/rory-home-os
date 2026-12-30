"""Temperaturas y uso de la PC, solo lectura de /sys y /proc. No ajusta ventiladores ni necesita permisos."""
import threading, time
from collections import deque
from pathlib import Path

EVERY=30        # segundos entre puntos de la gráfica
POINTS=120      # una hora
LIMITS=dict(cpu=(85,95),gpu=(85,95),disk=(65,75))      # desde cuándo está caliente y muy caliente, en °C

def text(path):
    try: return path.read_text().strip()
    except (OSError,UnicodeDecodeError): return ''

def number(path):
    try: return int(text(path))
    except ValueError: return None

class Monitor:
    def __init__(self,sys=Path('/sys'),proc=Path('/proc')):
        self.sys,self.proc=sys,proc
        self.lock=threading.Lock()
        self.points=deque(maxlen=POINTS)
        self.ticks=None      # (ocupado, total) de la lectura anterior
        self.last,self.read_at=None,0

    def cpu_use(self):
        """Porcentaje desde la lectura anterior; la primera vez no hay con qué comparar."""
        try: v=[int(x) for x in text(self.proc/'stat').splitlines()[0].split()[1:9]]
        except (IndexError,ValueError): return None
        total=sum(v); now=(total-v[3]-v[4],total); old,self.ticks=self.ticks,now
        if not old or now[1]<=old[1]: return None
        return max(0,min(100,round(100*(now[0]-old[0])/(now[1]-old[1]))))

    def memory(self):
        d={}
        for line in text(self.proc/'meminfo').splitlines():
            k,_,v=line.partition(':')
            if k in ('MemTotal','MemAvailable'): d[k]=int(v.split()[0])*1024
        if len(d)<2: return None
        return dict(used=d['MemTotal']-d['MemAvailable'],total=d['MemTotal'])

    def temps(self,h):
        """{etiqueta: °C}, sin los valores imposibles que dan algunos sensores."""
        r={}
        for f in sorted(h.glob('temp*_input')):
            v=number(f)
            if v is not None and 0<v<150000: r[text(h/f.name.replace('_input','_label')) or f.name[:-6]]=round(v/1000)
        return r

    def sensors(self):
        out,fans=[],{}
        def add(kind,name,temp,**more):
            warm,hot=LIMITS[kind]
            out.append(dict(kind=kind,name=name,temp=temp,level=0 if temp is None or temp<warm else 1 if temp<hot else 2,**more))
        for h in sorted((self.sys/'class/hwmon').glob('hwmon*'),key=lambda p:int(p.name[5:])):
            chip,dev=text(h/'name'),h/'device'
            if chip in ('k10temp','zenpower','coretemp'):
                t=self.temps(h)
                if t: add('cpu','Procesador',next((t[k] for k in ('Tdie','Tctl','Package id 0') if k in t),max(t.values())))
            elif chip=='amdgpu':
                labels={text(f) for f in h.glob('temp*_label')}
                name='Tarjeta gráfica' if 'junction' in labels else 'Gráfica integrada'
                if text(dev/'power/runtime_status') in ('suspended','suspending'):      # leerla la despertaría
                    add('gpu',name,None,asleep=True)
                    continue
                t=self.temps(h)
                if t: add('gpu',name,t.get('edge',max(t.values())),use=number(dev/'gpu_busy_percent'),hotspot=t.get('junction'))
            elif chip=='nvme':
                t=self.temps(h)
                if t: add('disk','SSD '+text(dev/'model') if text(dev/'model') else 'SSD',t.get('Composite',max(t.values())))
            elif chip in ('alienware_wmi','dell_smm','thinkpad','asus','hp'):
                fans[chip]=[dict(name=self.fan(text(h/f.name.replace('_input','_label'))),rpm=v) for f in sorted(h.glob('fan*_input')) if (v:=number(f)) is not None and 0<=v<20000]
        out.sort(key=lambda s:('cpu','gpu','disk').index(s['kind']))
        return out,next((v for v in fans.values() if v),[])

    @staticmethod
    def fan(label):
        l=label.lower()
        return 'Procesador' if 'cpu' in l or 'processor' in l else 'Gráfica' if 'gpu' in l or 'video' in l else label or 'Ventilador'

    def battery(self):
        for p in sorted((self.sys/'class/power_supply').glob('*')):
            if text(p/'type')!='Battery' or text(p/'scope')=='Device' or number(p/'present')==0:
                continue
            level=number(p/'capacity')
            if level is not None and 0<=level<=100:
                return dict(percent=level,status=text(p/'status'))
        return None

    def read(self):
        """Lectura actual. Varias peticiones seguidas comparten la misma."""
        with self.lock:
            if self.last and time.monotonic()-self.read_at<1: return self.last
            sensors,fans=self.sensors()
            use=self.cpu_use()
            for s in sensors:
                if s['kind']=='cpu': s['use']=use
            try: uptime=max(0,int(float(text(self.proc/'uptime').split()[0])))
            except (IndexError,ValueError,OverflowError): uptime=None
            self.last=dict(time=int(time.time()),sensors=sensors,fans=fans,memory=self.memory(),
                           uptime=uptime,battery=self.battery())
            self.read_at=time.monotonic()
            return self.last

    def sample(self):
        """Un punto de la gráfica: hora, procesador y la gráfica más caliente."""
        now=self.read()
        def top(kind): return max((s['temp'] for s in now['sensors'] if s['kind']==kind and s['temp'] is not None),default=None)
        self.points.append((now['time'],top('cpu'),top('gpu')))

    def view(self): return dict(self.read(),every=EVERY,history=list(self.points))
