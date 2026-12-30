"""Lee el código de registro comparando cada letra con la fuente de la interfaz (assets/fonts/mono.ttf)."""
from pathlib import Path
from PIL import Image, ImageOps, ImageFont, ImageDraw
AB = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789-'; N = (20, 28)
FUENTE = Path.home() / 'rory-home/rory-home-os/assets/fonts/mono.ttf'
def _norm(b):  # b: imagen L con tinta en 255
    x = b.getbbox(); return b.crop(x).resize(N) if x else None
def _plantillas():
    f = ImageFont.truetype(str(FUENTE), 108); out = {}
    for ch in AB:
        im = Image.new('L', (160, 160)); ImageDraw.Draw(im).text((20, 10), ch, font=f, fill=255); out[ch] = (_norm(im.point(lambda v: 255 if v > 128 else 0)), im.getbbox())
    return out
P = _plantillas()
def lee(im, d=None):
    c = ImageOps.grayscale(im.convert('RGB').crop((320, 198, 912, 264))).resize((592 * 4, 66 * 4)); b = c.point(lambda v: 255 if v > 150 else 0)
    w, h = b.size; px = b.load(); cols = [any(px[x, y] for y in range(h)) for x in range(w)]; trozos = []; x = 0
    while x < w:
        if cols[x]:
            a = x
            while x < w and cols[x]: x += 1
            trozos.append((a, x))
        x += 1
    out = ''
    for a, z in trozos:
        g = b.crop((a, 0, z, h)); bb = g.getbbox()
        if (bb[3] - bb[1]) < h * 0.15: out += '-'; continue
        n = _norm(g); best = min((sum(abs(p - q) for p, q in zip(n.get_flattened_data(), t.get_flattened_data())), ch) for ch, (t, _) in P.items() if ch != '-'); out += best[1]
    return out
if __name__ == '__main__':
    import sys
    for p in sys.argv[1:]: print(p, lee(Image.open(p)))
