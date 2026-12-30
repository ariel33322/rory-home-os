"""Compara, en la Dell, el detector en C del Echo (banco_voz) con la referencia: pymicro_features + LiteRT.
uso: pruebas_mww.py BANCO MODELO.tflite AUDIO.wav...   Sale con 1 si las características no son idénticas o la probabilidad difiere en más de 2/255."""
import subprocess, sys, wave
import numpy as np
from pymicro_features import MicroFrontend
from ai_edge_litert.interpreter import Interpreter, OpResolverType
banco, modelo, audios = sys.argv[1], sys.argv[2], sys.argv[3:]
peor_f = peor_p = 0; total = 0
for a in audios:
    w = wave.open(a); x = np.frombuffer(w.readframes(w.getnframes()), np.int16); sr = w.getframerate()
    if sr != 16000: x = np.interp(np.arange(0, len(x), sr / 16000), np.arange(len(x)), x.astype(np.float32)).astype(np.int16)
    x = np.concatenate([np.zeros(8000, np.int16), x, np.zeros(8000, np.int16)]); raw = '/tmp/claude-1000/s/101161512215/scratchpad/mwwb/a.raw'; x.tofile(raw)
    out = subprocess.run([banco, modelo, raw], capture_output=True, text=True, check=True).stdout.split('\n')
    cf = [list(map(int, l.split()[1:])) for l in out if l.startswith('f')]; cp = [int(l.split()[1]) for l in out if l.startswith('p')]
    fe = MicroFrontend(); rf = []; b = x.tobytes(); i = 0
    while i + 320 <= len(b):
        r = fe.process_samples(b[i:i + 320]); i += r.samples_read * 2
        if r.features: rf.append(r.features)
    it = Interpreter(model_path=modelo, experimental_op_resolver_type=OpResolverType.BUILTIN_REF); it.allocate_tensors(); ie, oe = it.get_input_details()[0], it.get_output_details()[0]   # núcleos de referencia, sin XNNPACK
    esc, zp = ie['quantization']; paso = ie['shape'][1]; rp = []
    q = [[int(np.clip(round(v / esc + zp), -128, 127)) for v in f] for f in rf]
    for k in range(0, len(cf) - paso + 1, paso):      # el intérprete se mide con las mismas características que recibió el de C
        it.set_tensor(ie['index'], np.array([cf[k:k + paso]], np.int8)); it.invoke(); y = it.get_tensor(oe['index']).flatten()[0]; rp.append(int(y) if oe['dtype'] == np.uint8 else int(y) + 128)
    n = min(len(cf), len(q)); df = max(abs(cf[k][j] - q[k][j]) for k in range(n) for j in range(40)) if n else 99
    np_ = min(len(cp), len(rp)); dp = max(abs(cp[k] - rp[k]) for k in range(np_)) if np_ else 99
    print(f'{a.rsplit("/",1)[-1]}: tramas C {len(cf)} ref {len(q)} · dif. máx. característica {df} (redondeo de la referencia en coma flotante) · pasos {len(cp)}/{len(rp)} · dif. máx. prob. {dp} · máx. prob. C {max(cp) if cp else -1} ref {max(rp) if rp else -1}')
    peor_f, peor_p = max(peor_f, df), max(peor_p, dp); total += 1
print('RESULTADO', 'bien' if peor_f <= 1 and peor_p <= 2 else 'MAL', f'(característica {peor_f}, prob. {peor_p})')
sys.exit(0 if peor_f <= 1 and peor_p <= 2 else 1)
