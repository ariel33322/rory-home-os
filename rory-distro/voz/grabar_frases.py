#!/usr/bin/env python3
"""Graba las respuestas cortas pregrabadas de Rory Armidel con la voz Kore de Gemini 4 Live.

Guarda PCM crudo S16_LE mono a 24 kHz en voz/echo/frases/<categoria>-<1..5>.pcm,
el mismo formato que rory-voz reproduce en su cola de salida.
Uso: python3 voz/grabar_frases.py
"""
import array, base64, json, math, os, pathlib, re, sys
from websockets.sync.client import connect

P = pathlib.Path(__file__).resolve().parent
SAL = P / 'echo' / 'frases'
MODELO = 'models/gemini-4-live'
URL = 'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent'
TASA = 24000

FRASES = {
    'encender': [
        'Listo, ya quedó.',
        'Hecho, ya se prendió.',
        'Va, ya está encendido.',
        'Claro, con gusto.',
        'Listo, ya está.',
    ],
    'apagar': [
        'Listo, ya se apagó.',
        'Hecho, apagado.',
        'Va, ya quedó apagado.',
        'Claro, ya está apagado.',
        'Perfecto, ya lo apagué.',
    ],
    'velocidad': [
        'Listo, ya cambié la velocidad.',
        'Hecho, velocidad ajustada.',
        'Va, ya quedó esa velocidad.',
        'Claro, ya la ajusté.',
        'Perfecto, velocidad cambiada.',
    ],
    'alarma': [
        'Listo, alarma puesta.',
        'Hecho, ya te puse la alarma.',
        'Va, alarma programada.',
        'Claro, ya quedó tu alarma.',
        'Perfecto, yo te aviso.',
    ],
    'temporizador': [
        'Listo, temporizador en marcha.',
        'Hecho, ya empezó a correr.',
        'Va, temporizador puesto.',
        'Claro, ya está corriendo el tiempo.',
        'Perfecto, yo te aviso cuando acabe.',
    ],
    'volumen': ["Listo, volumen ajustado.","Ya ajusté el volumen.","Va, ya quedó el volumen.","Hecho, cambié el volumen.","Listo, ya quedó el sonido."],
    'brillo': ["Listo, brillo ajustado.","Ya ajusté el brillo.","Va, ya quedó el brillo.","Hecho, cambié el brillo.","Listo, ajusté el brillo de la pantalla."],
    'fallo': [
        'Uy, no pude hacerlo.',
        'Lo siento, no respondió.',
        'Mmm, algo falló y no se pudo.',
        'No logré hacerlo, intenta de nuevo.',
        'Perdón, no pude completar eso.',
    ],
}


def leer_clave():
    k = os.environ.get('GEMINI_API_KEY', '').strip()
    if k:
        return k
    sec = pathlib.Path.home() / '.config' / 'rory-assistant' / 'secrets.json'
    if sec.exists():
        k = json.loads(sec.read_text()).get('gemini', '').strip()
        if k:
            return k
    sys.exit('Falta clave de Gemini (GEMINI_API_KEY o ~/.config/rory-assistant/secrets.json)')


def recortar(pcm: bytes) -> bytes:
    """Recorta silencio inicial y final dejando un margen suave de 40 ms y un fundido de 8 ms."""
    s = array.array('h')
    s.frombytes(pcm[:len(pcm) - (len(pcm) & 1)])
    if sys.byteorder != 'little':
        s.byteswap()
    n = len(s)
    if n < 240:
        return pcm
    umbral = 350
    ini = 0
    while ini < n and abs(s[ini]) < umbral:
        ini += 1
    fin = n
    while fin > ini and abs(s[fin - 1]) < umbral:
        fin -= 1
    if fin <= ini:
        return pcm
    margen = int(TASA * 0.04)  # 40 ms
    ini = max(0, ini - margen)
    fin = min(n, fin + margen)
    out = s[ini:fin]
    fade = min(int(TASA * 0.008), len(out) // 4)
    for i in range(fade):
        g = i / fade
        out[i] = int(out[i] * g)
        out[-1 - i] = int(out[-1 - i] * g)
    if sys.byteorder != 'little':
        out.byteswap()
    return out.tobytes()


def stats(pcm: bytes):
    s = array.array('h')
    s.frombytes(pcm[:len(pcm) - (len(pcm) & 1)])
    if sys.byteorder != 'little':
        s.byteswap()
    n = len(s)
    if not n:
        return 0.0, 0, 0.0
    pico = max(abs(x) for x in s)
    rms = math.sqrt(sum(x * x for x in s) / n)
    return n / TASA, pico, rms


def grabar(ws, texto):
    ws.send(json.dumps({'realtimeInput': {'text': f'Repite exactamente en voz alta, sin añadir nada: «{texto}»'}}))
    audio = bytearray()
    transcrito = ''
    while True:
        msg = json.loads(ws.recv(timeout=25))
        sc = msg.get('serverContent', {})
        if 'error' in msg or sc.get('interrupted'):
            raise ValueError('turno interrumpido')
        transcrito += sc.get('outputTranscription', {}).get('text', '')
        for part in sc.get('modelTurn', {}).get('parts', []):
            data = part.get('inlineData')
            if data:
                if not data['mimeType'].startswith('audio/pcm;rate=24000'):
                    raise ValueError('formato inesperado')
                audio.extend(base64.b64decode(data['data'], validate=True))
        if sc.get('turnComplete'):
            break
    pcm = recortar(audio)
    dur, pico, rms = stats(pcm)
    def palabras(t):
        return re.findall(r'\w+', t.casefold())
    if palabras(transcrito) != palabras(texto) or not (0.35 <= dur <= 4.5 and pico >= 1500 and rms >= 300):
        print(f'No coincide: {transcrito[:100]!r}, {dur:.2f}s, pico {pico}, rms {rms:.0f}')
        raise ValueError('texto o audio no válido')
    return pcm


def main():
    instrucciones = (P / 'personalidad-rory-armidel.txt').read_text().split('Cómo hablas')[0] + ' Hablas español mexicano natural y cotidiano.'
    instrucciones += '\nEstás grabando tus confirmaciones habituales. Lee literalmente cada mensaje, sin agregar nada, con tu tono normal de conversación.'
    setup = {'model': MODELO, 'outputAudioTranscription': {},
             'systemInstruction': {'parts': [{'text': instrucciones}]},
             'generationConfig': {'responseModalities': ['AUDIO'], 'speechConfig': {
                 'voiceConfig': {'prebuiltVoiceConfig': {'voiceName': 'Kore'}}}}}
    lote = {}
    with connect(URL, additional_headers={'x-goog-api-key': leer_clave()}) as ws:
        ws.send(json.dumps({'setup': setup}))
        if 'setupComplete' not in json.loads(ws.recv(timeout=20)):
            sys.exit('Live no aceptó la configuración')
        for cat, frases in FRASES.items():
            for i, texto in enumerate(frases, 1):
                nombre = f'{cat}-{i}.pcm'
                for intento in range(3):
                    try:
                        lote[nombre] = grabar(ws, texto)
                        break
                    except ValueError:
                        if intento == 2:
                            sys.exit(f'No se validó {nombre}')
                print(nombre, flush=True)
    SAL.mkdir(exist_ok=True)
    for nombre, pcm in lote.items():
        destino = SAL / nombre
        if destino.is_symlink():
            sys.exit('Destino no válido')
        destino.write_bytes(pcm)


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        sys.exit(f'Error de grabación: {type(e).__name__} ({getattr(e, "code", "")})')
