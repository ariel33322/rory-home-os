"""Copia de lo que cambia cada turno, para compararlo y deshacerlo. Una carpeta por tarea: copias/ID/ruta/completa, con cada archivo como estaba antes.
Un cambio de archivos copia solo esos. Una orden puede tocar cualquiera, así que antes de la primera se copia el proyecto entero
(en btrfs no ocupa espacio) y al terminar el turno solo queda lo que cambió."""
import difflib, fcntl, fnmatch, hashlib, os, shutil, stat, uuid
from pathlib import Path
import native

SKIP={'.git','node_modules','.venv','venv','__pycache__','.gradle','.cache'}      # se rehacen solas o son enormes: aquí no hay copia
MANY=60000         # archivos por proyecto
BIG=50<<20         # sin copia instantánea, los mayores no se copian
TOTAL=1<<30        # ni más de esto en total
FICLONE=0x40049409

def digest(path):
    """Huella del contenido. Vacía si no existe."""
    try:
        info=os.lstat(path)
        if stat.S_ISLNK(info.st_mode): return 'enlace:'+os.readlink(path)
        if not stat.S_ISREG(info.st_mode): return 'especial'
        with open(path,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
    except (FileNotFoundError,NotADirectoryError): return ''

def clone(source,target,budget=None):
    """Copia con permisos y fechas. budget: [bytes que quedan] si no puede ser instantánea. False si no cabe."""
    source,target=Path(source),Path(target)
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if source.is_symlink(): os.symlink(os.readlink(source),target); return True
    with open(source,'rb') as a:
        with open(target,'xb') as b:
            try: fcntl.ioctl(b.fileno(),FICLONE,a.fileno()); fits=True
            except OSError:
                size=os.fstat(a.fileno()).st_size
                fits=budget is None or size<=min(BIG,budget[0])
                if fits:
                    shutil.copyfileobj(a,b,1<<20)
                    if budget: budget[0]-=size
    if fits: shutil.copystat(source,target)
    else: target.unlink()
    return fits

def mark(info): return (info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_mode)

class Copy:
    """Lo que había antes de que una tarea cambiara nada."""
    def __init__(self,where):
        self.where=Path(where)
        self.before={}      # ruta: (existía, marca, hay copia)
        self.roots=[]
        self.budget=[TOTAL]

    def place(self,path): return self.where/str(path).lstrip('/')

    def keep(self,path):
        """Un archivo que se va a cambiar. Si no se puede copiar, falla: el cambio no debe hacerse."""
        path=str(path)
        if path in self.before or any(Path(path).is_relative_to(r) for r in self.roots) and not SKIP.intersection(Path(path).parts): return
        try: info=os.lstat(path)
        except (FileNotFoundError,NotADirectoryError): self.before[path]=(False,None,True); return
        self.place(path).unlink(missing_ok=True)
        clone(path,self.place(path))
        self.before[path]=(True,mark(info),True)

    def walk(self,root):
        for base,dirs,names in os.walk(root):
            dirs[:]=[d for d in dirs if d not in SKIP and Path(base,d)!=self.where.parent]
            for n in names:
                path=os.path.join(base,n)
                try: info=os.lstat(path)
                except OSError: continue
                if stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode): yield path,info

    def scan(self,root):
        """El proyecto entero, antes de una orden. Devuelve cuántos archivos quedaron sin copia."""
        root=str(root)
        if any(Path(root).is_relative_to(r) for r in self.roots): return 0
        missing=count=0
        for path,info in self.walk(root):
            if path in self.before: continue
            count+=1
            saved=False
            try:
                if count<=MANY:
                    self.place(path).unlink(missing_ok=True)
                    saved=clone(path,self.place(path),self.budget)
            except OSError: self.place(path).unlink(missing_ok=True)
            missing+=not saved
            self.before[path]=(True,mark(info),saved)
        self.roots.append(root)
        return missing

    def close(self):
        """Qué cambió: [(ruta, create|modify|delete, hay copia, huella nueva)]. Las copias de lo que sigue igual se borran."""
        found=[]
        for path,(existed,old,saved) in self.before.items():
            try: info=os.lstat(path)
            except OSError: info=None
            if existed and info and mark(info)==old: same=True
            else:
                new=digest(path)
                same=new==(digest(self.place(path)) if existed else '') if saved else False
            if same: self.place(path).unlink(missing_ok=True)
            else: found.append((path,'delete' if not new else 'modify' if existed else 'create',saved,new))
        for root in self.roots:
            for path,_ in self.walk(root):
                if path not in self.before: self.before[path]=(False,None,True); found.append((path,'create',True,digest(path)))
        for base,_,_ in os.walk(self.where,topdown=False):
            try: os.rmdir(base)      # solo las que quedaron vacías
            except OSError: pass
        return found

def moved(path):
    """Alguien lo cambió, o una carpeta de la ruta ya no es la misma."""
    return os.path.realpath(os.path.dirname(path))!=os.path.dirname(path)

def changed_since(rows): return [r['path'] for r in rows if moved(r['path']) or digest(r['path'])!=r['after']]

def later(where,path): return Path(where)/'deshecho'/path.lstrip('/')

def restore(where,row):
    """Deja un archivo como estaba. Lo que había ahora se guarda en «deshecho»: nada se pierde."""
    path=Path(row['path'])
    if os.path.lexists(path):
        aside=later(where,row['path'])
        aside.unlink(missing_ok=True)
        clone(path,aside)
    if row['change']=='create': path.unlink()
    else:
        path.parent.mkdir(parents=True,exist_ok=True)
        new=path.with_name(f'.armidel-{uuid.uuid4()}')
        try: clone(Path(where)/row['path'].lstrip('/'),new); os.replace(new,path)
        finally: new.unlink(missing_ok=True)

def view(where,row,limit=20000):
    """Diferencia entre antes y después para enseñarla: (texto, aviso)."""
    path=row['path']
    if any(fnmatch.fnmatch(Path(path).name,p[3:]) for p in native.PRIVATE): return '','Puede tener claves: no se enseña'
    if not row['before']: return '','Sin copia de cómo estaba: no se puede deshacer'
    now=later(where,path) if row['undone'] else Path(path)
    note='' if row['undone'] or digest(path)==row['after'] else 'Se volvió a cambiar después de este turno'
    def text(p):
        if not os.path.lexists(p): return ''
        if p.is_symlink(): return 'Enlace a '+os.readlink(p)+'\n'
        if p.stat().st_size>1<<20: raise ValueError
        return p.read_text()
    try: old,new='' if row['change']=='create' else text(Path(where)/path.lstrip('/')),text(now)
    except (OSError,ValueError): return '',note or 'No es un texto corriente'
    said=native.visible('\n'.join(difflib.unified_diff(old.splitlines(),new.splitlines(),'antes','después',lineterm='')))
    return said[:limit]+('\n[…]' if len(said)>limit else ''),note
