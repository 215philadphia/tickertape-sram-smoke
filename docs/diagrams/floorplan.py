"""docs/images/floorplan.svg: the block to scale.

Sources: SRAM positions and the stripe pitch from src/config.json; SRAM size and supply columns from the macro LEF;
pin positions from Tiny Tapeout's tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def (tt-support-tools commit c32fff6);
signoff figures from gds run #132 (branch results-95a33f6-52669115582). The stripes are drawn where
odb_sram_stripes.py is written to put them (every supply column of a macro, full height), not read from the GDS.
"""

import json, re
from canvas import *

MACRO = "RM_IHPSG13_1P_256x32_c2_bm_bist"
cfg = json.loads((REPO / "src" / "config.json").read_text())
where = {n: (*i["location"], i["orientation"]) for n, i in cfg["MACROS"][MACRO]["instances"].items()}
# the drawing below is laid out for exactly this placement: stop if it ever changes
assert where == {"sram0": (432.0, 302.4, "MX"), "sram1": (912.0, 302.4, "MX")}, where
assert (cfg["PDN_VPITCH"], cfg["PDN_VOFFSET"], cfg["PDN_VWIDTH"], cfg["PDN_VSPACING"]) == (48.34, 16.185, 2.1, 2.0)
W, H = 1680, 1330
s = S(
    W,
    H,
    "TickerTape-Out floorplan",
    "To-scale floorplan of the 1724.16 by 710.64 micrometre block. Two SRAM macros sit side by side near the centre. All 43 signal pins sit together at the left end of the top edge.",
)
s.text(60, 92, "Floorplan, to scale", 54, 600)
s.text(
    60,
    136,
    "The TickerTape-Out block: 8 × 4 Tiny Tapeout tiles on IHP’s 130 nm CMOS5L process. The design uses 15.7% of the core.",
    24,
    400,
    SEC,
)
k = 1400 / 1724.16
X0 = 140
# inset
iy = 180
s.rect(60, iy, 1560, 200, 26, "#fff", LINE)
s.text(85, iy + 40, "Signal pins", 24, 600)
s.text(
    235,
    iy + 40,
    "All 43 sit within 162 µm of the top edge’s left end, enlarged here about 11 times. Each uio pin has three: in, out and enable.",
    20,
    400,
    SEC,
)
G = [
    ("uio_oe[7:0]", "drive enables", 29.76, 8, "#B0B0B5"),
    ("uio_out[7:0]", "bidirectional, out", 60.48, 8, "#48484A"),
    ("uo_out[7:0]", "outputs", 91.2, 8, GR),
    ("uio_in[7:0]", "bidirectional, in", 121.92, 8, "#48484A"),
    ("ui_in[7:0]", "inputs", 152.64, 8, GR),
    ("rst_n, clk, ena", "", 183.36, 3, INK),
]
z = 10 * k
bx = lambda x: (x - 29.76) * z * 1.08 + 100
for n, d, x, c, col in G:
    for i in range(c):
        s.rect(bx(x + 3.84 * i) - 4, iy + 68, 8, 34, 4, col)
    mid = (bx(x) + bx(x + 3.84 * (c - 1))) / 2
    s.text(mid, iy + 136, n, 20, 600, INK, "middle")
    if d:
        s.text(mid, iy + 162, d, 18, 400, SEC, "middle")
# die
dy = 470
dh = 710.64 * k
fx = lambda x: X0 + x * k
fy = lambda y: dy + (710.64 - y) * k
s.a(f'<path d="M{fx(28):.1f} {dy} L90 {iy+201} L1590 {iy+201} L{fx(193):.1f} {dy} Z" fill="#1D1D1F" opacity="0.05"/>')
s.rect(X0, dy, 1400, dh, 10, "#fff", "#A1A1A6", 2)
yt, yb = fy(706.86), fy(3.78)
lef = (REPO / "macro" / MACRO / f"{MACRO}.lef").read_text()
assert "SIZE 416.64 BY 118.78" in lef
cols = []
for p in ("VSS!", "VDD!"):
    b = re.search(r"PIN " + re.escape(p) + r"\n(.*?)END " + re.escape(p), lef, re.S).group(1)
    cols += [(float(q[0]), float(q[2])) for q in re.findall(r"RECT ([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)", b)]
assert len(cols) == 72


def stripe(a, b):
    s.a(f'<rect x="{fx(a):.2f}" y="{yt:.1f}" width="{(b-a)*k:.2f}" height="{yb-yt:.1f}" fill="#EFE3D3"/>')


for ox in (432.0, 912.0):
    for a_, b_ in cols:
        stripe(ox + a_, ox + b_)
for i in range(36):
    x = 2.88 + 16.185 + 48.34 * i
    for off in (0, 4.1):
        a_, b_ = x + off - 1.05, x + off + 1.05
        if b_ < 1721.28 and not any(b_ > o and a_ < o + 416.64 for o in (432.0, 912.0)):
            stripe(a_, b_)
for n, d, x, c, col in G:
    for i in range(c):
        s.a(f'<rect x="{fx(x+3.84*i)-.9:.2f}" y="{dy}" width="1.8" height="12" fill="{col}"/>')
for n, x, c in ((0, 432.0, C0), (1, 912.0, C1)):
    a, b = fx(x), fy(302.4 + 118.78)
    w, h = 416.64 * k, 118.78 * k
    s.rect(a, b, w, h, 6, c)
    s.a(f'<rect x="{a+2:.1f}" y="{b-1:.1f}" width="{w-4:.1f}" height="6" rx="3" fill="{LK}"/>')
    s.text(a + w / 2, b + 48, f"Core {n} table SRAM", 24, 600, "#fff", "middle")
    s.text(a + w / 2, b + 76, "256 rows × 32 bits", 20, 400, "#fff", "middle")


# logic note
def chip(x, y, w, h):
    s.rect(x, y, w, h, 14, "#fff")


s.rect(fx(880) - 15 - 320, dy + 58, 640, 82, 18, "#fff", LINE)
s.text(fx(880) - 15, dy + 92, "6,411 standard cells", 24, 600, INK, "middle")
s.text(fx(880) - 15, dy + 121, "placed in the open area around the SRAMs; not drawn here", 19, 400, SEC, "middle")
mt = fy(421.18)
s.line([(fx(848.64 + 31.68), mt - 52), (fx(700), mt - 52), (fx(700), mt - 8)], LK, 2, arrow=True)
s.line([(fx(848.64 + 31.68), mt - 52), (fx(1060), mt - 52), (fx(1060), mt - 8)], LK, 2, arrow=True)
chip(fx(880.3) - 112, mt - 68, 224, 32)
s.text(fx(880.3), mt - 45, "SRAM signal pins", 20, 500, LK, "middle")
# dims
mb = fy(302.4)


def dim(x1, x2, y, t):
    s.line([(x1, y), (x2, y)], SEC, 1.6)
    for x in (x1, x2):
        s.line([(x, y - 7), (x, y + 7)], SEC, 1.6)
    w = len(t) * 10.5 + 16
    chip((x1 + x2) / 2 - w / 2, y + 10, w, 28)
    s.text((x1 + x2) / 2, y + 31, t, 19, 500, SEC, "middle")


dim(fx(432), fx(848.64), mb + 22, "416.64 µm")
dim(fx(848.64), fx(912), mb + 22, "63.36 µm")
dim(fx(912), fx(1328.64), mb + 22, "416.64 µm")
hx = fx(1328.64) + 20
s.line([(hx, mt), (hx, mb)], SEC, 1.6)
for y in (mt, mb):
    s.line([(hx - 7, y), (hx + 7, y)], SEC, 1.6)
chip(hx + 12, (mt + mb) / 2 - 15, 104, 30)
s.text(hx + 18, (mt + mb) / 2 + 7, "118.78 µm", 19, 500, SEC)
lx = fx(300)
ly = fy(90)
s.rect(fx(60) - 6, ly - 34, 590, 72, 18, "#fff", LINE)
s.text(fx(60) + 14, ly - 3, "Metal4 power stripes", 19, 500, "#8A5A1F")
s.text(fx(60) + 14, ly + 22, "A pair every 48.34 µm; over each SRAM, one per supply column.", 18, 400, SEC)
Y = dy + dh + 26
s.line([(X0, Y), (X0 + 1400, Y)], SEC, 1.6)
for x in (X0, X0 + 1400):
    s.line([(x, Y - 7), (x, Y + 7)], SEC, 1.6)
s.rect(X0 + 620, Y - 14, 160, 28, 8, BG)
s.text(X0 + 700, Y + 7, "1,724.16 µm", 20, 500, SEC, "middle")
x = X0 + 1426
s.line([(x, dy), (x, dy + dh)], SEC, 1.6)
for y in (dy, dy + dh):
    s.line([(x - 7, y), (x + 7, y)], SEC, 1.6)
s.text(x + 18, dy + dh / 2, "710.64 µm", 20, 500, SEC, "middle", None, f'transform="rotate(90 {x+18} {dy+dh/2:.1f})"')
# stats
y = Y + 62
n = 4
g = 20
w = (1560 - g * 3) / 4
for i, (a, b, c) in enumerate(
    [
        ("15.7%", "of the core is used", "SRAM 8.2%, logic 7.5%"),
        ("9.59 ns", "worst setup slack", "at 50 MHz, a 20 ns period"),
        ("0.088 ns", "worst hold slack", "met at every corner"),
        ("0 errors", "in KLayout DRC and LVS", "gds run #132, commit 95a33f6"),
    ]
):
    q = 60 + i * (w + g)
    s.rect(q, y, w, 136, 22, "#fff", LINE)
    s.text(q + 24, y + 54, a, 40, 600)
    s.text(q + 24, y + 86, b, 20, 500)
    s.text(q + 24, y + 113, c, 18, 400, SEC)
s.save("floorplan")
