"""The spinning seal of the README header: the CrisLottz seal as a coin that turns on its vertical axis, like an item
in a PlayStation game, and shows a new colourway on each half turn: black, then paper, then wine.

The three faces are the brand kit's 2048 px CRT seals (nightmare-brand: crislottz/sello/crislottz_sello_negro.png,
_papel.png and _vino.png). Each is cut to the seal's outer ring and embedded once, as a JPEG inside a circle clip.
CSS keyframes do the rest, so the file stays small and sharp at any size:
- the visible face's width follows |cos| of the angle, and it darkens as it turns away from the viewer;
- the coin has a wine rim whose width follows |sin|, so it reads as a thick coin and not a flat card;
- the coin bobs gently, as game items do.
Visitors whose system asks for reduced motion see the black face, still.

Run by hand when the seal changes:
python seal_coin.py <negro.png> <papel.png> <vino.png> assets/crislottz_sello_moneda.svg"""
import base64, io, math, sys

from PIL import Image

CENTRE, RING = 1023.5, 921   # centre and outer edge (the ring's outer line, 913-917 px, plus its glow) in the kit
SIZE = 600                   # the coin's diameter in the SVG; the README shows it about half as big, sharp on 2x screens
W, H = 640, 660              # room for the rim and the bob
CX, CY = W / 2, H / 2
R = SIZE / 2
THICK = 26                   # the rim's thickness
SPIN = 2.4                   # seconds per full turn
FACES = ("negro", "papel", "vino")   # one per half turn
STEP = 5                     # degrees between keyframes; linear in between
BOB, BOB_TIME = 10, 2.8      # px up and down, seconds per bob
SHADE = 0.55                 # how dark a face gets when seen edge on
QUALITY = 88


def face(path):
    im = Image.open(path).convert("RGB")
    box = (CENTRE - RING, CENTRE - RING, CENTRE + RING, CENTRE + RING)
    im = im.crop(tuple(round(v) for v in box)).resize((SIZE, SIZE), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return base64.b64encode(buf.getvalue()).decode()


def keyframes(name, values):
    """values: (percent, css declaration) pairs."""
    body = " ".join(f"{p:.3f}% {{ {v} }}" for p, v in values)
    return f"@keyframes {name} {{ {body} }}"


def build(paths):
    turn = 180 * len(FACES)                 # degrees until the black face comes back
    duration = SPIN * turn / 360
    face_kf, back_kf, rim_kf, shade_kf = [], [], [], []
    for deg in range(0, turn + 1, STEP):
        p = 100 * deg / turn
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        # The visible face sits half a thickness toward the viewer, the hidden one half a thickness away;
        # seen from the front their centres move apart sideways by THICK * sin.
        shift = THICK / 2 * s * (1 if c >= 0 else -1)
        width = max(abs(c), 0.001)
        face_kf.append((p, f"transform: translateX({shift:.2f}px) scaleX({width:.4f})"))
        back_kf.append((p, f"transform: translateX({-shift:.2f}px) scaleX({width:.4f})"))
        rim_kf.append((p, f"transform: scaleX({max(abs(s), 0.001):.4f})"))
        shade_kf.append((p, f"opacity: {SHADE * (1 - abs(c)):.3f}"))
    shows = []
    for i, name in enumerate(FACES):
        # Face i faces the viewer from 180 i - 90 to 180 i + 90 degrees (wrapping around the cycle); it appears and
        # disappears edge on, where its width is 0, so the change of colour can't be seen.
        start, end = (180 * i - 90) % turn, (180 * i + 90) % turn
        values = []
        for p in sorted({0, 100 * start / turn, 100 * end / turn, 100}):
            on = (p * turn / 100 - start) % turn < 180
            values.append((p, f"opacity: {1 if on else 0}"))
        shows.append(keyframes(f"show-{name}", values))
    css = "\n".join([
        keyframes("face", face_kf), keyframes("back", back_kf), keyframes("rim", rim_kf),
        keyframes("shade", shade_kf), *shows,
        keyframes("bob", [(0, f"transform: translateY({-BOB}px)"), (100, f"transform: translateY({BOB}px)")]),
        f".spin {{ transform-origin: {CX}px {CY}px; animation: {duration:.2f}s linear infinite; }}",
        ".face { animation-name: face; } .back { animation-name: back; } .rim { animation-name: rim; }",
        ".shade { animation-name: shade; }",
        *[f".show-{n} {{ animation: show-{n} {duration:.2f}s step-end infinite; }}" for n in FACES],
        f".bob {{ animation: bob {BOB_TIME / 2:.2f}s ease-in-out infinite alternate; }}",
        "@media (prefers-reduced-motion: reduce) { * { animation: none !important; } }",
    ])
    images = "".join(
        f'<g class="show-{n}" opacity="{1 if i == 0 else 0}"><image href="data:image/jpeg;base64,{face(p)}" '
        f'x="{CX - R}" y="{CY - R}" width="{SIZE}" height="{SIZE}" clip-path="url(#round)"/></g>'
        for i, (n, p) in enumerate(zip(FACES, paths)))
    scan = '<pattern id="scan" width="8" height="3" patternUnits="userSpaceOnUse"><rect y="2" width="8" height="1" fill="#000" fill-opacity="0.3"/></pattern>'
    rim_fill = ('<linearGradient id="rim-shade" x1="0" y1="0" x2="0" y2="1">'
                '<stop offset="0" stop-color="#3A0A14"/><stop offset="0.5" stop-color="#C2304F"/>'
                '<stop offset="1" stop-color="#3A0A14"/></linearGradient>')
    rim = lambda cls, shape: (f'<g class="spin {cls}">{shape.format(fill="url(#rim-shade)")}'
                              f'{shape.format(fill="url(#scan)")}</g>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="title">
<title id="title">CrisLottz seal, spinning like a coin</title>
<style>
{css}
</style>
<defs><clipPath id="round"><circle cx="{CX}" cy="{CY}" r="{R}"/></clipPath>{scan}{rim_fill}</defs>
<g class="bob">
{rim("back", f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="{{fill}}"/>')}
{rim("rim", f'<rect x="{CX - THICK / 2}" y="{CY - R}" width="{THICK}" height="{SIZE}" fill="{{fill}}"/>')}
<g class="spin face">{images}<circle class="spin shade" cx="{CX}" cy="{CY}" r="{R}" fill="#000" opacity="0"/></g>
</g>
</svg>
"""


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    svg = build(sys.argv[1:4])
    with open(sys.argv[4], "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"{sys.argv[4]}: {len(svg) / 1024:.0f} KB")
