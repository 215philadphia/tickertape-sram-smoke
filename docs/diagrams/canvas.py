"""Shared drawing code for the diagrams in docs/images. See README.md in this folder."""

import math, os, sys, tempfile
from pathlib import Path
from xml.sax.saxutils import escape

INK = "#1D1D1F"
SEC = "#6E6E73"
LINE = "#D2D2D7"
BG = "#F5F5F7"
C0 = "#0066CC"
C1 = "#8430B8"
LK = "#B64400"
C0t = "#EAF3FD"
C1t = "#F6EEFB"
LKt = "#FDF1E8"
GR = "#86868B"
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
IMAGES = REPO / "docs" / "images"
INTER = Path(
    os.environ.get("INTER_WOFF2", HERE / "node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2")
)
FD = {}


def font(w):
    """Inter at weight w: HarfBuzz font, glyph outlines, glyph order, units per em."""
    if w not in FD:
        f = TTFont(INTER)
        f = instantiateVariableFont(f, {"wght": w})
        f.flavor = None
        p = str(Path(tempfile.gettempdir()) / f"inter{w}.ttf")
        f.save(p)
        f = TTFont(p)
        FD[w] = (hb.Font(hb.Face(hb.Blob.from_file_path(p))), f.getGlyphSet(), f.getGlyphOrder(), f["head"].unitsPerEm)
    return FD[w]


def shape(t, w, size, ls):
    """Lay out one line of text: glyph names with x offsets, total width, scale."""
    F, gs, go, u = font(w)
    b = hb.Buffer()
    b.add_str(t)
    b.guess_segment_properties()
    hb.shape(F, b, {"liga": False})
    k = size / u
    x = 0
    out = []
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        assert i.codepoint != 0, ("missing glyph", t)
        out.append((go[i.codepoint], x + p.x_offset * k))
        x += p.x_advance * k + ls
    return out, x - ls, k


class S:
    """A small SVG canvas. Text is drawn as glyph outlines, so the image needs no font."""

    def __init__(s, w, h, title, desc):
        s.w, s.h, s.t, s.d, s.o = w, h, title, desc, []
        s.g = {}
        s.boxes = []

    def a(s, x):
        s.o.append(x)

    def rect(s, x, y, w, h, r=20, fill="#fff", stroke="none", sw=1.5, extra=""):
        s.a(
            f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}/>'
        )

    def text(s, x, y, t, size=20, w=400, fill=INK, anchor="start", ls=None, extra=""):
        if not t:
            return
        ls = ls if ls is not None else (-0.02 * size if size >= 30 else -0.008 * size)
        out, wd, k = shape(t, w, size, ls)
        x0 = x - (wd / 2 if anchor == "middle" else wd if anchor == "end" else 0)
        gs = font(w)[1]
        g = ""
        for n, dx in out:
            key = f"{w}{n}"
            if key not in s.g:
                pen = SVGPathPen(gs, lambda v: str(round(v)))
                gs[n].draw(pen)
                s.g[key] = (f"g{len(s.g)}", pen.getCommands())
            if s.g[key][1]:
                g += f'<use href="#{s.g[key][0]}" x="{dx/k:.0f}"/>'
        s.boxes.append((t, x0, y - size * 0.75, x0 + wd, y + size * 0.22, "rotate" in extra, size))
        s.a(f'<g {extra}><g transform="translate({x0:.2f} {y:.2f}) scale({k:.5f} {-k:.5f})" fill="{fill}">{g}</g></g>')

    def line(s, pts, c=GR, sw=2.5, arrow=False, start=False, r=14, dash=None):
        p = [tuple(map(float, q)) for q in pts]
        d = f"M{p[0][0]:.1f} {p[0][1]:.1f}"
        for i in range(1, len(p) - 1):
            a, b, c2 = p[i - 1], p[i], p[i + 1]

            def to(u, v, q):
                L = math.dist(u, v)
                q = min(q, L / 2)
                return (u[0] + (v[0] - u[0]) * q / L, u[1] + (v[1] - u[1]) * q / L)

            m, n = to(b, a, r), to(b, c2, r)
            d += f" L{m[0]:.1f} {m[1]:.1f} Q{b[0]:.1f} {b[1]:.1f} {n[0]:.1f} {n[1]:.1f}"
        d += f" L{p[-1][0]:.1f} {p[-1][1]:.1f}"
        s.a(
            f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" {f"stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""}/>'
        )

        def head(q, f):
            an = math.atan2(q[1] - f[1], q[0] - f[0])
            z = 11
            P = [(q[0] - z * math.cos(an + e), q[1] - z * math.sin(an + e)) for e in (0.55, -0.55)]
            s.a(
                f'<path d="M{P[0][0]:.1f} {P[0][1]:.1f} L{q[0]:.1f} {q[1]:.1f} L{P[1][0]:.1f} {P[1][1]:.1f}" fill="none" stroke="{c}" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"/>'
            )

        if arrow:
            head(p[-1], p[-2])
        if start:
            head(p[0], p[1])

    def save(s, name):
        svg = (
            f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {s.w} {s.h}" width="{s.w}" height="{s.h}" role="img" aria-labelledby="t d"><title id="t">{escape(s.t)}</title><desc id="d">{escape(s.d)}</desc>
<defs>{''.join(f'<path id="{k}" d="{d}"/>' for k,d in s.g.values() if d)}</defs>
<rect width="{s.w}" height="{s.h}" fill="{BG}"/>
"""
            + "\n".join(s.o)
            + "\n</svg>\n"
        )
        IMAGES.mkdir(exist_ok=True)
        (IMAGES / f"{name}.svg").write_text(svg)
        bad = 0
        for n, p in enumerate(s.boxes):
            if p[5]:
                continue
            if p[1] < 20 or p[3] > s.w - 20:
                print("EDGE", name, p[:4])
                bad += 1
            for q in s.boxes[n + 1 :]:
                if not q[5] and p[1] < q[3] and q[1] < p[3] and p[2] < q[4] and q[2] < p[4]:
                    print("OVERLAP", name, p[0], "|", q[0])
                    bad += 1
        print(f"docs/images/{name}.svg written")
        if bad:
            sys.exit(f"{name}: {bad} text label(s) collide or touch the edge")
