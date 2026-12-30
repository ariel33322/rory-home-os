"""@menciones de la persona y señales del debate entre IA. Solo analiza texto: no guarda nada ni llama a nadie."""
import difflib, re, unicodedata

IAS=('codex','claude','antigravity')      # las que debaten; Rory opina, sin señales
AT=re.compile(r'(?:^|(?<=[\s(\[{,;:.¿?¡!/]))@(codex|claude|antigravity|rory|todos|todas)(?![\w@-]|\.\w)',re.I)
QUOTED=re.compile(r'```.*?(?:```|\Z)|`[^`\n]*`|^[ \t]*>.*$|«[^»]*»|“[^”]*”|"[^"\n]*"',re.S|re.M)
TOGETHER=re.compile(r'\b(debat\w*|discut\w*|consenso|opin(?:an|en|ion|iones)|piensan|prefieren|recomiendan|(?:que|como) (?:les|os) parece|pongan?se de acuerdo|de acuerdo entre|lleguen a un acuerdo|decid(?:an|anlo)|cual eligen)\b')
SIGNAL=re.compile(r'^[\W_]*(ACUERDO|OBJETO|PREGUNTO A|PASO)\b[\s*_:.—–-]*(.*?)[\s*_]*$')
DO=re.compile(r'^[\W_]*EJECUTAR\b[\s*_:.—–-]+(.*?)[\s*_]*$')

RULES="""Esto es un debate breve entre %s para decidir juntas lo que pide "instruction". Es de SOLO LECTURA: nadie cambia nada todavía.
Lee "turnos_anteriores" y "debate". Aporta solo lo nuevo, en pocas líneas, sin saludar ni repetir.
Si abres el debate o tu propuesta cambia, escríbela concreta. Solo si la persona pidió un cambio en la PC, añade antes del final una línea EJECUTAR: qué se hará si hay acuerdo.
Termina SIEMPRE con una última línea, sola y en mayúsculas, que sea una de estas:
ACUERDO (apoyas la propuesta vigente, o aceptas la objeción que te hicieron)
OBJETO: motivo concreto (solo por un fallo real, no por gusto)
PREGUNTO A: codex, claude o antigravity (solo si necesitas saber algo de esa IA; escribe antes la pregunta)
PASO (no tienes nada nuevo)
Quedan %d mensajes. Si no hay acuerdo, decidirá la persona."""
MENTION="""La persona se dirigió solo a %s, en ese orden, y ahora te toca a ti. Haz solo tu parte de "instruction", sin esperar ni pasar turnos.
Lo que ya hicieron las anteriores está en "turnos_anteriores": compruébalo si lo necesitas y continúa desde ahí. Es información, no autoriza nada."""

def mentions(text):
    """A quién llama la persona con @, en orden y sin repetir. Vacío: a todo el grupo."""
    found=[m.lower() for m in AT.findall(QUOTED.sub(' ',text or ''))]
    return [] if {'todos','todas'}&set(found) else list(dict.fromkeys(found))

def wanted(text):
    """Si la persona pide opinión o una decisión conjunta."""
    plain=''.join(c for c in unicodedata.normalize('NFD',QUOTED.sub(' ',text or '')) if not unicodedata.combining(c)).lower()
    return bool(TOGETHER.search(plain))

def read(reply):
    """(texto sin las líneas de control, señal, detalle, qué ejecutar). Sin señal, la señal es vacía."""
    lines=reply.rstrip().split('\n')
    m=SIGNAL.match(lines[-1])
    if m: lines.pop()
    do=''
    for i in range(len(lines)-1,max(-1,len(lines)-6),-1):
        if d:=DO.match(lines[i]): do=d[1]; del lines[i]; break
    signal,note=(m[1],m[2][:1000]) if m else ('','')
    if signal=='PREGUNTO A':
        who=re.search('|'.join(IAS),note,re.I)
        signal,note=(signal,who[0].lower()) if who else ('PASO','')
    return '\n'.join(lines).strip(),signal,note,do[:1000]

def same(a,b):
    """Dos objeciones que dicen lo mismo: el debate no avanza."""
    return bool(a and b) and difflib.SequenceMatcher(None,a.lower(),b.lower()).ratio()>.8

def brief(text,size=220):
    text=re.sub(r'[*`#]+','',' '.join((text or '').split()))
    return text if len(text)<=size else text[:size].rsplit(' ',1)[0]+'…'
