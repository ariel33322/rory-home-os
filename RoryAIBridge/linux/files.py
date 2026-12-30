"""Archivos que manda el teléfono. Se guardan fuera de los proyectos y se convierten en texto e imágenes que una IA sin herramientas pueda ver."""
import html, os, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path

LIMIT=100*1024*1024      # por archivo
TOTAL=2*1024**3          # en toda la PC
TEXT=20000               # caracteres por archivo que llegan a la IA
FRAMES=6
AUDIO={'.mp3':'audio/mpeg','.wav':'audio/wav','.ogg':'audio/ogg','.opus':'audio/ogg',
       '.m4a':'audio/mp4','.aac':'audio/aac','.flac':'audio/flac','.oga':'audio/ogg','.amr':'audio/amr'}
ID=re.compile('[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}')

class Unsupported(Exception):
    """El mensaje se enseña en el teléfono."""

def clean(name):
    name=''.join(c for c in name if c.isprintable() and c not in '/\\').strip().lstrip('.')
    return name[-120:] or 'archivo'

def used(root):
    return sum(f.stat().st_size for f in root.rglob('*') if f.is_file()) if root.exists() else 0

def tool(*args,seconds=60):
    return subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,timeout=seconds)

def picture(source,target,side=1568,at=None):
    """Convierte a JPEG. Solo lee archivos locales: un contenedor manipulado no puede abrir direcciones."""
    seek=['-ss',f'{at:.2f}'] if at is not None else []
    tool('ffmpeg','-nostdin','-v','error','-protocol_whitelist','file',*seek,'-i',str(source),'-frames:v','1',
         '-vf',f"scale='min({side},iw)':'min({side},ih)':force_original_aspect_ratio=decrease",'-q:v','4','-map_metadata','-1','-y',str(target))
    return target.exists() and target.stat().st_size>0

def office(path):
    with zipfile.ZipFile(path) as z:
        name=next((n for n in ('word/document.xml','content.xml') if n in z.namelist()),None)
        if not name: raise Unsupported('Ese formato no se puede leer. Envíalo como PDF, texto o CSV')
        with z.open(name) as f: xml=f.read(8*1024*1024).decode('utf-8','replace')
    xml=re.sub(r'</(w:p|text:p|text:h)>','\n',xml)
    return html.unescape(re.sub(r'<[^>]+>','',xml))

def convert(folder,mime,name):
    """Deja en folder texto.txt y N.jpg. Devuelve el tipo: audio, image, video o document."""
    source=folder/'original'
    ext=Path(name).suffix.lower()
    text=''
    if mime.startswith('audio/'):
        kind='audio'
        r=tool('ffprobe','-v','error','-protocol_whitelist','file','-format_whitelist','mp3,wav,ogg,mov,flac,aac,amr',
               '-select_streams','a:0','-show_entries','stream=codec_name,sample_rate,channels:format=duration',
               '-of','default=noprint_wrappers=1',str(source),seconds=15)
        info=r.stdout.decode('ascii','replace')
        if r.returncode or 'codec_name=' not in info or 'codec_name=unknown' in info:
            raise Unsupported('Audio no válido. Prueba con MP3, WAV, OGG, Opus, M4A, AAC, FLAC o AMR')
        text='Audio sin transcripción. Datos técnicos: '+info.strip().replace('\n',', ')
    elif mime.startswith('image/'):
        kind='image'
        if not picture(source,folder/'0.jpg'): raise Unsupported('No se pudo abrir esa imagen')
    elif mime.startswith('video/'):
        kind='video'
        r=tool('ffprobe','-v','error','-protocol_whitelist','file','-show_entries','format=duration','-of','csv=p=0',str(source))
        try: length=float(r.stdout)
        except ValueError: raise Unsupported('No se pudo abrir ese video') from None
        shots=[picture(source,folder/f'{i}.jpg',1024,length*(i+.5)/FRAMES) for i in range(FRAMES)]
        if not any(shots): raise Unsupported('No se pudo abrir ese video')
        text=f'Video de {length:.0f} segundos. Se adjuntan {sum(shots)} fotogramas repartidos en orden. El sonido no está disponible.'
    else:
        kind='document'
        if mime=='application/pdf' or ext=='.pdf':
            r=tool('pdftotext','-layout','-l','200',str(source),'-')
            if r.returncode: raise Unsupported('No se pudo abrir ese PDF. ¿Tiene contraseña?')
            text=r.stdout.decode('utf-8','replace').strip()
            pages=1 if len(text)>200 else 4      # sin texto suele ser un escaneo: se envían las páginas
            tool('pdftoppm','-jpeg','-scale-to','1400','-l',str(pages),str(source),str(folder/'pagina'))
            for i,f in enumerate(sorted(folder.glob('pagina*.jpg'))): f.rename(folder/f'{i}.jpg')
        elif ext in ('.docx','.odt'):
            try: text=office(source)
            except (zipfile.BadZipFile,RuntimeError,NotImplementedError): raise Unsupported('No se pudo abrir ese documento') from None
        else:
            with source.open('rb') as f: data=f.read(TEXT*4+4)
            try: text=data.decode('utf-8',errors='strict' if len(data)<=TEXT*4 else 'ignore')
            except UnicodeDecodeError:
                raise Unsupported('Ese formato no se puede leer. Envíalo como PDF, texto, imagen o video') from None
            if '\0' in text: raise Unsupported('Ese formato no se puede leer. Envíalo como PDF, texto, imagen o video')
        text=text.replace('\0','').strip()
        if not text and not (folder/'0.jpg').exists(): raise Unsupported('El documento no tiene contenido legible')
    if len(text)>TEXT: text=text[:TEXT]+'\n[Recortado: el documento es más largo]'
    (folder/'texto.txt').write_text(text)
    return kind

def receive(root,key,name,mime,size,stream):
    """Recibe, convierte y publica de una vez. Si algo falla no queda nada."""
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if used(root)+size>TOTAL or shutil.disk_usage(root).free<size+TOTAL: raise Unsupported('No queda espacio para archivos en la PC')
    tmp=Path(tempfile.mkdtemp(prefix='.nuevo-',dir=root))
    try:
        with (tmp/'original').open('wb') as f:
            left=size
            while left:
                block=stream.read(min(left,1<<16))
                if not block: raise OSError('Envío incompleto')
                f.write(block)
                left-=len(block)
        try: kind=convert(tmp,mime,name)
        except (subprocess.TimeoutExpired,FileNotFoundError): raise Unsupported('La PC no pudo convertir ese archivo') from None
        if not (root/key).exists(): os.rename(tmp,root/key)
        return kind
    finally: shutil.rmtree(tmp,ignore_errors=True)

def images(root,key): return sorted((root/key).glob('[0-9].jpg'))
def text(root,key): return (root/key/'texto.txt').read_text()
