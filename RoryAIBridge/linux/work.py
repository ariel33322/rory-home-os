"""Operaciones de texto acotadas. Nunca ejecuta el contenido propuesto."""
import json
import os
import re
import stat
from contextlib import contextmanager

NAME = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}\.(txt|md)')

@contextmanager
def directory(path):
    fd=os.open('/',os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child=os.open(part,os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd)
            fd=child
        yield fd
    finally:
        os.close(fd)

def identity(fd):
    info=os.fstat(fd)
    return [info.st_dev,info.st_ino]

def read(path,name):
    if not NAME.fullmatch(name): raise ValueError
    with directory(path) as fd:
        info=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1: raise ValueError
        with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as f:
            current=os.fstat(f.fileno())
            if not os.path.samestat(info,current) or current.st_nlink!=1: raise ValueError
            data=f.read(8193)
            if len(data)>8192: raise ValueError
            return data.decode()

def proposal(path,request):
    if not path or not isinstance(request,dict) or set(request)!={'path','content'}: raise ValueError
    name,data=request['path'],request['content']
    if not isinstance(name,str) or not NAME.fullmatch(name): raise ValueError
    if not isinstance(data,str) or not data or len(data.encode())>4096: raise ValueError
    if any(not c.isprintable() and c not in '\n\t' for c in data): raise ValueError
    with directory(path) as fd:
        target=identity(fd)
        try: os.stat(name,dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError: pass
        else: raise ValueError
    lines=data.removesuffix('\n').split('\n')
    diff=f'--- /dev/null\n+++ {name}\n@@ -0,0 +1,{len(lines)} @@\n'
    diff+=''.join('+'+line+'\n' for line in lines)
    if not data.endswith('\n'): diff+='\\ Sin salto final\n'
    detail=dict(kind='files',summary='Crear '+name,effect=f'Nuevo archivo privado UTF-8 de {len(data.encode())} bytes. Sin sobrescribir.',
                cwd=str(path),commands=[],truncated=False,files=[dict(path=name,change='create',diff=diff)])
    return dict(detail=detail,target=target,content=data)

def apply(path,value):
    plan=json.loads(value)
    name=plan['detail']['files'][0]['path']
    if proposal(path,dict(path=name,content=plan['content']))!=plan: raise ValueError
    with directory(path) as fd:
        if identity(fd)!=plan['target']: raise ValueError
        flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW
        with os.fdopen(os.open(name,flags,0o600,dir_fd=fd),'wb') as f:
            f.write(plan['content'].encode())
            f.flush()
            os.fsync(f.fileno())
