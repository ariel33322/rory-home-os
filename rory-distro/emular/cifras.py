"""Lee el indicador de volumen: cada cifra se compara con la fuente de la interfaz (adwaita.ttf, peso 600).
Tesseract confundía 5 con 9 y 11 con 1. «Silencio» se reconoce por su color, que solo usa ese estado."""
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFont
FUENTE = Path(__file__).resolve().parents[1] / 'origen/assets/fonts/adwaita.ttf'; N = (24, 32); AB = '0123456789%'
def _norm(b):
    x = b.getbbox(); return b.crop(x).resize(N) if x else None
def _plantillas():
    f = ImageFont.truetype(str(FUENTE), 120); f.set_variation_by_axes([24, 600]); out = {}
    for ch in AB:
        im = Image.new('L', (200, 200)); ImageDraw.Draw(im).text((20, 10), ch, font=f, fill=255); out[ch] = _norm(im.point(lambda v: 255 if v > 128 else 0))
    return out
P = _plantillas()
def lee(im, dy=0):
    """im: marco 960x480 con el indicador arriba (dy: cuánto más abajo). Devuelve «55 %», «Silencio» o ''."""
    c = im.convert("RGB").crop((566, 30 + dy, 700, 74 + dy))   # después de la barra
    if sum(1 for r, g, b in c.getdata() if r > 220 and 110 < g < 170 and 100 < b < 160) > 40: return 'Silencio'
    r, g, bl = c.split(); blanco = ImageChops.darker(ImageChops.darker(r, g), bl)   # solo tinta blanca: el icono naranja del micrófono queda fuera
    b = blanco.resize((134 * 4, 44 * 4), Image.LANCZOS).point(lambda v: 255 if v > 150 else 0)
    w, h = b.size; px = b.load(); cols = [any(px[x, y] for y in range(h)) for x in range(w)]; trozos = []; x = 0
    while x < w:
        if cols[x]:
            a = x
            while x < w and cols[x]: x += 1
            trozos.append((a, x))
        x += 1
    out = ''
    for a, z in trozos:
        n = _norm(b.crop((a, 0, z, h)))
        if n is None or z - a < 6: continue
        d = n.get_flattened_data() if hasattr(n, 'get_flattened_data') else n.getdata()
        out += min((sum(abs(p - q) for p, q in zip(d, t.get_flattened_data() if hasattr(t, 'get_flattened_data') else t.getdata())), ch) for ch, t in P.items())[1]
    return out.replace('%', ' %') if out.endswith('%') else out
