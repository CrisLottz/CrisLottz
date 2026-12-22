"""The CRT look of the profile's images: dark scanlines, darker edges (a vignette) and a soft phosphor glow.

It is static: nothing blinks or moves. It is the same layer the profile's forks of github-readme-stats and
github-profile-trophy draw with crt=true.

apply() works on any SVG. It wraps what the image shows in a glowing group, then draws the scanlines and the vignette
only where that group paints: they are masked by the group's own alpha. So a transparent background, rounded corners
and the page around the image stay untouched in light and dark mode, and no shape has to be known in advance."""
import re

# The glow is computed in sRGB: in linearRGB, browsers round very dark colours (the cards' #111214 background)
# to a blue-grey.
# Opacities of the dark scanline and of the vignette's edge. The light calendar takes a softer layer (strength < 1).
SCANLINE, VIGNETTE = 0.3, 0.45

DEFS = """<defs>
<pattern id="crt-scanlines" width="8" height="3" patternUnits="userSpaceOnUse"><rect y="2" width="8" height="1" fill="#000" fill-opacity="{scanline}"/></pattern>
<radialGradient id="crt-vignette" cx="50%" cy="50%" r="75%"><stop offset="55%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="{vignette}"/></radialGradient>
<filter id="crt-glow" x="-5%" y="-5%" width="110%" height="110%" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="1.2" result="blur"/><feComponentTransfer in="blur" result="halo"><feFuncA type="linear" slope="0.7"/></feComponentTransfer><feMerge><feMergeNode in="halo"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<mask id="crt-ink" mask-type="alpha" maskUnits="userSpaceOnUse" x="{x}" y="{y}" width="{w}" height="{h}"><use href="#crt-content"/></mask>
</defs>"""

ROOT = re.compile(r"<svg\b[^>]*>")
# The image's accessible name stays the first thing in it.
LABELS = re.compile(r"\s*(<title\b[^>]*>.*?</title>|<desc\b[^>]*>.*?</desc>)", re.S)


def number(value):
    return float(re.match(r"-?[\d.]+", value).group(0))


def area(root):
    """The image's user space (x, y, width, height): its viewBox, or else its width and height."""
    attrs = dict((k, v) for k, _, v in re.findall(r"([\w:-]+)\s*=\s*(['\"])(.*?)\2", root))
    if "viewBox" in attrs:
        return tuple(number(v) for v in attrs["viewBox"].replace(",", " ").split())
    return 0.0, 0.0, number(attrs["width"]), number(attrs["height"])


def apply(svg, strength=1.0):
    """The same SVG with the CRT layer. Applying it twice changes nothing."""
    if 'id="crt-content"' in svg:
        return svg
    root = ROOT.search(svg)
    end = svg.rindex("</svg>")
    if not root or end < root.end():
        raise ValueError("not an SVG")
    x, y, w, h = area(root.group(0))
    head = root.end()
    while label := LABELS.match(svg, head):
        head = label.end()
    defs = DEFS.format(scanline=round(SCANLINE * strength, 3), vignette=round(VIGNETTE * strength, 3),
                       x=x, y=y, w=w, h=h)
    box = f'x="{x}" y="{y}" width="{w}" height="{h}"'
    return (svg[:head] + defs + '<g id="crt-content" filter="url(#crt-glow)">' + svg[head:end] + "</g>"
            f'<rect {box} fill="url(#crt-scanlines)" mask="url(#crt-ink)"/>'
            f'<rect {box} fill="url(#crt-vignette)" mask="url(#crt-ink)"/>' + svg[end:])
