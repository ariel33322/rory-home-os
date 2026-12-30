"""Corpus sintético para la activación por voz (fase 3, paso 4). Solo voces Piper ya instaladas en la Dell; nada se graba ni se descarga.
Uso (con el entorno de voz de Rory Assistant, solo leyéndolo):  venv/bin/python -I generar.py SALIDA
Niveles como los medidos en el Echo real (INFORME-FASE3-PASO1): voz a −47 dBFS de media y ruido de fondo a −69 dBFS."""
import json, sys, wave
from pathlib import Path
import numpy as np
from piper import PiperVoice, SynthesisConfig

VOCES = Path.home() / 'rory-assistant/runtime/voice/voices'
HABLANTES = [('es_ES-sharvard-medium', 0), ('es_ES-sharvard-medium', 1), ('es_MX-ald-medium', None), ('es_MX-ald-x_low', None), ('es_MX-claude-high', None)]
PROSODIA = [(1.0, .667, .8), (.85, .5, .6), (1.15, .8, 1.0), (1.0, .9, .9)]   # (velocidad, variación, variación de duración)
# Cada asistente con las formas en que se suele decir su nombre; el texto se escribe como suena, porque Piper lee en español
POSITIVAS = {
    'rory': ['Oye Rory', 'Oye, Rory', 'Oye Rori, ¿qué hora es?'],
    'gpt': ['Oye yi pi ti', 'Oye ye pe te', 'Oye yipití, ¿cómo estás?'],
    'claude': ['Oye Clod', 'Oye Claud', 'Oye Clod, ¿qué tiempo hace?'],
    'gemini': ['Oye Yémini', 'Oye Jémini', 'Oye Yémini, cuéntame algo'],
}
PARECIDAS = ['Oye Laura', 'Oye Lorena', 'Oye Rodrigo', 'Oye Rosa', 'Oye Aurora', 'Oye Clara', 'Oye Claudia', 'Oye Claudio', 'Oye Clotilde',
             'Oye Jimena', 'Oye Gema', 'Oye Yesenia', 'Oye Jeremías', 'Oye Yolanda', 'Oye, ¿ya ves?', 'Oye, pues sí', 'Oye, qué rico',
             'Hoy es lunes', 'Oye, ¿y la tele?', 'Rory, ven aquí', 'Le pregunté a Clod', 'Yémini es un signo', 'Usa el yi pi es',
             'Oye, ¿quién es?', 'Oye, mira', 'La gloria', 'Qué historia', 'Hoy hace calor', 'Joya', 'Oye, Lorenzo']
FRASES = ['Buenos días, ¿cómo amaneciste?', 'Hay que comprar leche y pan', 'La reunión empieza a las cinco de la tarde',
          'Mañana va a llover según el pronóstico', 'Apaga la luz de la cocina por favor', '¿Dónde dejaste las llaves del coche?',
          'El partido terminó empatado a dos goles', 'Voy a preparar café, ¿quieres uno?', 'Los niños ya salieron de la escuela',
          'Esta noche vemos una película en la sala', 'Recuerda pagar la luz antes del viernes', 'El perro quiere salir a pasear',
          'Hoy el tráfico estuvo terrible en el centro', 'Me gusta mucho esta canción de la radio', 'La sopa está muy caliente todavía',
          'Ya terminé la tarea de matemáticas', 'Mi hermana llega el sábado en la mañana', 'No encuentro el control de la televisión',
          'Hay que regar las plantas del patio', 'El doctor dijo que todo está bien', 'Vamos a cenar tacos esta noche',
          'Cierra la ventana que hace frío', 'El internet está muy lento hoy', 'Compré fruta en el mercado', 'La abuela llamó por teléfono',
          'Se acabó el jabón del baño', 'El tren sale a las ocho y media', 'Hace mucho viento afuera', 'Mañana tengo examen de historia',
          'La gloria de ganar el campeonato', 'Ese señor se llama Rodrigo', 'Claudia y Laura fueron al cine', 'Mi signo es géminis',
          'El GPS nos llevó por otro camino', 'Hoy no hay nubes en el cielo', 'Leí una historia muy bonita', 'Oye, ¿ya comiste?',
          'Oye, pásame la sal', 'Oye, ¿viste el mensaje?', 'Ahora sí ya me voy']

def a16k(x, sr):  # remuestreo por FFT
    n = int(round(len(x) * 16000 / sr)); X = np.fft.rfft(x); Y = np.zeros(n // 2 + 1, complex); k = min(len(X), len(Y)); Y[:k] = X[:k]
    return np.fft.irfft(Y, n) * n / len(x)
def dbfs(x): return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
def nivel(x, db): return x * 10 ** ((db - dbfs(x)) / 20)
def rosa(n, rng):
    X = np.fft.rfft(rng.standard_normal(n)); f = np.arange(len(X)); f[0] = 1; return np.fft.irfft(X / np.sqrt(f), n)
def guarda(p, x):
    with wave.open(str(p), 'wb') as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())

def main(sal):
    sal = Path(sal); (sal / 'u').mkdir(parents=True, exist_ok=True); rng = np.random.default_rng(7); voces = {}
    def dice(texto, h, p):
        m, s = HABLANTES[h]; v = voces.get(m) or voces.setdefault(m, PiperVoice.load(str(VOCES / f'{m}.onnx')))
        ls, ns, nw = PROSODIA[p]; a = np.concatenate([c.audio_float_array for c in v.synthesize(texto, SynthesisConfig(speaker_id=s, length_scale=ls, noise_scale=ns, noise_w_scale=nw))])
        return a16k(a.astype(float), v.config.sample_rate)
    lista = []
    for clase, textos in [(k, v) for k, v in POSITIVAS.items()] + [('parecida', PARECIDAS), ('frase', FRASES)]:
        for i, t in enumerate(textos):
            for h in range(len(HABLANTES)):
                for p in (range(len(PROSODIA)) if clase not in ('frase',) else (0,)):
                    x = dice(t, h, p); n = f'{clase}-{i:02d}-{h}{p}'; np.save(sal / 'u' / f'{n}.npy', x.astype(np.float32)); lista.append(dict(n=n, clase=clase, texto=t, voz=h, prosodia=p, s=round(len(x) / 16000, 2)))
        print(clase, len(lista), flush=True)
    # Ruidos: ventilador (ruido rosa), habla de fondo (frases mezcladas) y suelo del micrófono del Echo
    babble = np.concatenate([np.load(sal / 'u' / f"{d['n']}.npy") for d in lista if d['clase'] == 'frase'])
    np.save(sal / 'ruido-ventilador.npy', rosa(16000 * 120, rng).astype(np.float32)); np.save(sal / 'ruido-voces.npy', babble.astype(np.float32))
    json.dump(dict(hablantes=HABLANTES, prosodia=PROSODIA, items=lista), open(sal / 'lista.json', 'w'), ensure_ascii=False, indent=0)
    print('total', len(lista), 'enunciados;', round(sum(d['s'] for d in lista) / 60, 1), 'min de voz')

if __name__ == '__main__': main(sys.argv[1])
