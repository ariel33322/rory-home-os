"""Detector de frases sin entrenamiento: sherpa-onnx KeywordSpotter con el modelo Kroko de Rory (solo lectura). Fase 3, paso 4.
Uso: venv/bin/python -I kws.py CORPUS RESULTADOS [partes]   (partes: palabras, eval, flujo; sin red: se lanza con unshare -rn)
- palabras: decodifica con Kroko las frases positivas de las voces 0 y 1 y toma sus fichas como palabras clave (las voces 2, 3 y 4 no se usan).
- eval: cada enunciado con el nivel del Echo real, limpio y con ruido; aciertos, confusiones y activaciones falsas por umbral.
- flujo: horas de habla sin ninguna frase de activación, seguidas, para contar activaciones falsas por hora."""
import json, resource, sys, time
from pathlib import Path
import numpy as np, sherpa_onnx

K = Path.home() / 'rory-assistant/runtime/voice/asr-kroko'; ASIS = ['rory', 'gpt', 'claude', 'gemini']; SIGNOS = {',', '.', '¿', '?', '▁,', '▁¿', '!', '¡', '▁¡'}; GANANCIA = 10 ** (26 / 20)
def m(**k): return dict(tokens=str(K / 'tokens.txt'), encoder=str(K / 'encoder.onnx'), decoder=str(K / 'decoder.onnx'), joiner=str(K / 'joiner.onnx'), num_threads=1, sample_rate=16000, feature_dim=80, **k)
def dbfs(x): return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
def nivel(x, db): return x * 10 ** ((db - dbfs(x)) / 20)
class Mezcla:
    """Como lo oiría el Echo: voz a −47 dBFS, suelo a −69 dBFS y, si se pide, ruido a 10 dB por debajo de la voz."""
    def __init__(s, c): s.c = Path(c); s.ven = np.load(s.c / 'ruido-ventilador.npy'); s.voc = np.load(s.c / 'ruido-voces.npy'); s.rng = np.random.default_rng(11)
    def ruido(s, n, cual):
        src = s.ven if cual == 'ventilador' else s.voc; i = s.rng.integers(0, len(src) - n); return src[i:i + n]
    def __call__(s, x, cond, pre=1.0, post=1.2):
        x = np.concatenate([np.zeros(int(16000 * pre)), nivel(x.astype(float), -47), np.zeros(int(16000 * post))])
        y = x + nivel(s.rng.standard_normal(len(x)), -69)
        if cond != 'limpio': y = y + nivel(s.ruido(len(x), cond), -47 - 10)
        return np.clip(y * GANANCIA, -1, 1).astype(np.float32)   # ganancia digital fija, como pide el nivel del Echo (INFORME-FASE3-PASO1)

def palabras(c, r):
    """Fichas que Kroko decodifica para cada frase positiva (voces 0 y 1, sin ruido): cada variante distinta es una palabra clave."""
    rec = sherpa_onnx.OnlineRecognizer.from_transducer(**m(decoding_method='greedy_search')); L = json.load(open(Path(c) / 'lista.json'))['items']; mz = Mezcla(c); vistas = {a: {} for a in ASIS}; negs = []
    for d in L:
        if d['voz'] > 1 or (d['clase'] not in ASIS and d['prosodia'] != 0): continue
        s = rec.create_stream(); s.accept_waveform(16000, mz(np.load(Path(c) / 'u' / f"{d['n']}.npy"), 'limpio')); s.input_finished()
        while rec.is_ready(s): rec.decode_stream(s)
        j = json.loads(rec.get_result_as_json_string(s)); t = [x.replace(' ', '▁') for x in j.get('tokens', [])]   # sherpa da « Ho»; en tokens.txt es «▁Ho»
        # la frase de activación: desde la primera «o» hasta el final del nombre (las dos primeras palabras)
        if d['clase'] not in ASIS: negs.append(' '.join(x for x in t if x not in SIGNOS)); continue
        ini = [i for i, x in enumerate(t) if x.startswith('▁')]
        if len(ini) >= 2:
            fin = ini[2] if len(ini) > 2 else len(t); seq = ' '.join(t[ini[0]:fin]); vistas[d['clase']][seq] = vistas[d['clase']].get(seq, 0) + 1
        print(d['clase'], repr(j.get('text')), flush=True)
    vistas['_negativas'] = negs; json.dump(vistas, open(Path(r) / 'palabras-vistas.json', 'w'), ensure_ascii=False, indent=1); return vistas

INICIAL = {'rory': 'RrLl', 'gpt': 'YyJjDdPp', 'claude': 'CcKk', 'gemini': 'YyJjGg'}   # cómo puede empezar el nombre al decodificarlo
PREFIJOS = ['▁O y e', '▁o y e', '▁Ho y', '▁ V o y e']                                     # «Oye» tal como lo escribe Kroko
def kws_lineas(vistas, minimo=2):
    """Prefijo × nombre. El nombre es la segunda palabra decodificada, sin signos, tomada solo de las voces 0 y 1."""
    vocab = {l.split()[0] for l in open(K / 'tokens.txt')}; out = []
    for a, d in vistas.items():
        if a.startswith('_'): continue
        nombres = {}
        for seq, n in d.items():
            pal = [w.split() for w in ('▁' + x for x in ' '.join(t for t in seq.split() if t not in SIGNOS).split('▁')[1:])]
            if len(pal) < 2 or not pal[1] or len(pal[1]) < 2: continue
            nom = [t for t in pal[1] if t.strip('▁')]
            if len(nom) < 2 or nom[0].strip('▁')[:1] not in INICIAL[a]: continue
            k = ' '.join(['▁' + nom[0].lstrip('▁')] + nom[1:]); nombres[k] = nombres.get(k, 0) + n
        nombres.update({q: 99 for q in MANO[a]})
        for nom, n in nombres.items():
            for pre in PREFIJOS:
                l = f'{pre} {nom}'
                if n >= minimo and all(t in vocab for t in l.split()): out.append(f'{l} @{a}')
    # Fuera: lo que también sale al decodificar las frases negativas, y el nombre que empieza como el de otro asistente
    negs = [' ' + ' '.join(n.split()) + ' ' for n in vistas.get('_negativas', [])]; malas = []
    for l in sorted(set(out)):
        k, a = l.rsplit(' @', 1); nom = '▁' + k.split('▁', 2)[2]
        if any(' ' + k + ' ' in n for n in negs) or any(k2 != k and a2 != a and k2.startswith(k) for k2, a2 in (x.rsplit(' @', 1) for x in out)):
            malas.append(l)
    return sorted(set(out) - set(malas))

MANO = {'rory': ['▁R o r y', '▁R o ri'], 'gpt': ['▁Y i ▁pi ▁ti', '▁Y e ▁pe ▁te'], 'claude': ['▁C lo u d', '▁C la u d'], 'gemini': ['▁Y e mi ni', '▁G é mi ni s']}

def detecta(kws, y):
    s = kws.create_stream(); s.accept_waveform(16000, y); s.input_finished(); hits = []
    while kws.is_ready(s):
        kws.decode_stream(s); k = kws.get_result(s)
        if k: hits.append(k); kws.reset_stream(s)
    return hits

PARTES = {'positivas': lambda d: d['clase'] in ASIS, 'parecidas': lambda d: d['clase'] == 'parecida' and d['prosodia'] in (0, 2), 'frases': lambda d: d['clase'] == 'frase'}
def evalua(c, r, u, parte):
    """Una parte del corpus, un umbral; limpio y con ruido (ventilador o voces, alternando). Un núcleo, unos 2 min."""
    vistas = json.load(open(Path(r) / 'palabras-vistas.json')); kf = Path(r) / 'palabras.txt'; kf.write_text('\n'.join(kws_lineas(vistas)) + '\n')
    L = json.load(open(Path(c) / 'lista.json'))['items']; mz = Mezcla(c); casos = [d for d in L if PARTES[parte](d)]
    kws = sherpa_onnx.KeywordSpotter(**m(keywords_file=str(kf), keywords_threshold=u, keywords_score=1.0, max_active_paths=4, num_trailing_blanks=1))
    filas = []; t0 = time.process_time(); dur = 0
    for i, d in enumerate(casos):
        for cond in ('limpio', ('ventilador', 'voces')[i % 2]):
            y = mz(np.load(Path(c) / 'u' / f"{d['n']}.npy"), cond); dur += len(y) / 16000
            filas.append(dict(n=d['n'], clase=d['clase'], texto=d['texto'], voz=d['voz'], cond=cond, hits=detecta(kws, y)))
    res = dict(umbral=u, parte=parte, filas=filas, rtf=round((time.process_time() - t0) / dur, 4), audio_s=round(dur), rss_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    json.dump(res, open(Path(r) / f'eval-{u}-{parte}.json', 'w'), ensure_ascii=False); print(parte, u, 'RTF', res['rtf'], 'RSS', res['rss_mb'], resumen(filas), flush=True); return res

def resumen(filas):
    out = {}
    for f in filas:
        k = (f['clase'] if f['clase'] in ASIS else 'negativa') + ('' if f['clase'] not in ASIS else ('/vista' if f['voz'] <= 1 else '/nueva'))
        o = out.setdefault(k, dict(n=0, bien=0, otro=0, nada=0, falsa=0))
        o['n'] += 1
        if f['clase'] in ASIS:
            if f['clase'] in f['hits'] and len(set(f['hits'])) == 1: o['bien'] += 1
            elif f['hits']: o['otro'] += 1
            else: o['nada'] += 1
        elif f['hits']: o['falsa'] += 1
    return out

def flujo(c, r, u, minutos=60):
    """Habla continua sin frases de activación (frases y nombres parecidos, mezclados con ruido de voces): activaciones falsas por hora."""
    L = json.load(open(Path(c) / 'lista.json'))['items']; mz = Mezcla(c); neg = [d for d in L if d['clase'] in ('frase', 'parecida')]
    rng = np.random.default_rng(5); kws = sherpa_onnx.KeywordSpotter(**m(keywords_file=str(Path(r) / 'palabras.txt'), keywords_threshold=u, keywords_score=1.0, max_active_paths=4, num_trailing_blanks=1))
    s = kws.create_stream(); total = 0; hits = []; t0 = time.process_time(); cond = ['limpio', 'ventilador', 'voces']
    while total < minutos * 60:
        d = neg[rng.integers(len(neg))]; y = mz(np.load(Path(c) / 'u' / f"{d['n']}.npy"), cond[rng.integers(3)], pre=rng.uniform(.2, 2), post=.2)
        s.accept_waveform(16000, y); total += len(y) / 16000
        while kws.is_ready(s):
            kws.decode_stream(s); k = kws.get_result(s)
            if k: hits.append(dict(k=k, en=round(total), cerca=d['texto'])); kws.reset_stream(s)
    out = dict(umbral=u, minutos=round(total / 60, 1), falsas=hits, por_hora=round(len(hits) * 3600 / total, 2), rtf=round((time.process_time() - t0) / total, 4))
    json.dump(out, open(Path(r) / f'flujo-{u}.json', 'w'), ensure_ascii=False, indent=1); print(out, flush=True); return out

if __name__ == '__main__':
    c, r = sys.argv[1], sys.argv[2]; Path(r).mkdir(parents=True, exist_ok=True); q = sys.argv[3] if len(sys.argv) > 3 else 'palabras'
    if q == 'palabras': palabras(c, r)
    elif q == 'eval': evalua(c, r, float(sys.argv[4]), sys.argv[5])
    elif q == 'flujo': flujo(c, r, float(sys.argv[4]), float(sys.argv[5]) if len(sys.argv) > 5 else 60)

# --- Segunda etapa en la Dell: transcribir el fragmento ya detectado y confirmar el nombre (reglas sacadas de las voces 0 y 1) ---
import re, unicodedata
NOMBRES = {'rory': r'r[o][rdl]?(y|i|ie|e)$', 'claude': r'(cl|kl)[oa]u?d[e]?$|cloud$', 'gemini': r'[yjg][eé]m[ií]n[ie]?s?$', 'gpt': r'([yjd]i|ye|y)?\s?p[ií]\s?t[ií]$|ye\s?pe\s?te$|yepete$|gpt$|yiti$'}
def sin_tilde(t): return ''.join(c for c in unicodedata.normalize('NFD', t) if unicodedata.category(c) != 'Mn')
def confirma(texto):
    """Devuelve el asistente si el texto empieza por algo como «oye» seguido de un nombre; si no, None. Solo un ganador."""
    t = re.sub(r'[^\w\s]', ' ', texto.lower()).split()
    if len(t) < 2 or sin_tilde(t[0]) not in ('oye', 'hoy', 'voy', 'voye', 'oy', 'oi', 'vie'): return None
    for n in (3, 2, 1):   # el nombre puede venir partido en varias palabras («yi pi ti»)
        cand = ' '.join(t[1:1 + n]); g = [a for a, rx in NOMBRES.items() if re.match(rx, sin_tilde(cand)) or re.match(rx, cand)]
        if len(g) == 1: return g[0]
    return None
def verifica(c, r, parte):
    rec = sherpa_onnx.OnlineRecognizer.from_transducer(**m(decoding_method='greedy_search')); L = json.load(open(Path(c) / 'lista.json'))['items']; mz = Mezcla(c)
    filas = []; t0 = time.process_time(); dur = 0
    for i, d in enumerate([d for d in L if PARTES[parte](d)]):
        for cond in ('limpio', ('ventilador', 'voces')[i % 2]):
            y = mz(np.load(Path(c) / 'u' / f"{d['n']}.npy"), cond, pre=.5, post=1.5); dur += len(y) / 16000
            s = rec.create_stream(); s.accept_waveform(16000, y); s.input_finished()
            while rec.is_ready(s): rec.decode_stream(s)
            txt = rec.get_result(s); a = confirma(txt); filas.append(dict(n=d['n'], clase=d['clase'], texto=d['texto'], voz=d['voz'], cond=cond, oido=txt, hits=[a] if a else []))
    res = dict(parte=parte, filas=filas, rtf=round((time.process_time() - t0) / dur, 4)); json.dump(res, open(Path(r) / f'verifica-{parte}.json', 'w'), ensure_ascii=False)
    print('verifica', parte, 'RTF', res['rtf'], resumen(filas), flush=True)

if __name__ == '__main__' and sys.argv[3] == 'verifica': verifica(sys.argv[1], sys.argv[2], sys.argv[4])
