"""docs/images/architecture.svg: what docs/architecture.md describes, as one picture."""

from canvas import *

W, H = 1680, 1625
s = S(
    W,
    H,
    "TickerTape-Out architecture",
    "A host loads protocol tables over SPI into two table-driven engines. Each engine reads its next row from SRAM, using the next-state field and two input bits. A comparator lets core 1 react to the byte core 0 saved.",
)
s.text(60, 92, "Architecture", 54, 600)
s.text(
    60,
    136,
    "A protocol is a table, not a circuit. Each core runs the table in its own SRAM, so a new table is a new protocol.",
    24,
    400,
    SEC,
)
# chip
cy = 180
s.rect(270, cy, 1210, 1120, 36, "#fff", LINE)
# host
s.rect(60, cy, 180, 264, 24, "#fff", LINE)
s.text(78, cy + 38, "Host", 24, 600)
for i, t in enumerate(["RP2350, or any", "SPI controller", "", "Mode 0, up to", "4 MHz"]):
    s.text(78, cy + 70 + i * 25 - (12 if i > 2 else 0), t, 18, 400, SEC)
s.text(78, cy + 188, "ui_in[6:4] in", 18, 500)
s.text(78, cy + 214, "uo_out[7] MISO", 18, 500)
s.text(78, cy + 240, "uo_out[6] IRQ", 18, 500)
s.line([(240, cy + 111), (300, cy + 111)], GR, arrow=True, start=True)
# tables
ty = cy + 312
s.rect(60, ty, 180, 548, 24, "#fff", LINE)
s.text(78, ty + 38, "Programs", 24, 600)
L = [
    ("UART", "TX, RX"),
    ("SPI", "controller, target"),
    ("I²C", "write, and target"),
    ("PS/2", "receive"),
    ("JTAG", "IDCODE read"),
    ("SWD", "register read"),
    ("Ethernet", "MII transmit,"),
]
y = ty + 78
for a, b in L:
    s.text(78, y, a, 20, 500)
    s.text(78, y + 24, b, 18, 400, SEC)
    y += 64
s.text(78, y - 16, "needs a PHY chip", 18, 400, SEC)
s.line([(150, ty), (150, cy + 264)], GR, arrow=True)
# host port
hp = 300
s.rect(hp, cy + 30, 150, 1000, 22, BG)
s.text(hp + 18, cy + 68, "Host SPI", 22, 600)
for i, t in enumerate(
    [
        "Loads either",
        "core with its",
        "table, settings",
        "and TX bytes.",
        "",
        "Tables load",
        "only while",
        "that core is",
        "stopped.",
    ]
):
    s.text(hp + 18, cy + 102 + i * 25, t, 18, 400, SEC)


def core(n, y, c, ct, pins):
    X = 520
    w = 930
    s.rect(X, y, w, 430, 26, ct)
    s.text(X + 25, y + 46, f"Core {n}", 30, 600, c)
    by = y + 138
    bh = 186
    s.line([(450, y + 230), (X, y + 230)], GR, arrow=True)
    A, B, D = 545, 775, 1010
    # input lane
    s.line([(1538, y + 54), (718, y + 54), (718, by)], c, arrow=True)
    s.line([(885, by), (885, y + 104), (1538, y + 104)], c, arrow=True)
    for px, pw, py, t in [(1140, 290, y + 54, "INMAP, 2-flop synchronizer"), (1240, 190, y + 104, "OUTMAP, PINMODE")]:
        s.rect(px, py - 18, pw, 36, 18, "#fff", c, 1.5)
        s.text(px + pw / 2, py + 6, t, 18, 500, INK, "middle")
    s.text(1550, y + 50, "4 inputs", 18, 500)
    s.text(1550, y + 72, "ui_in, uio_in", 18, 400, SEC)
    s.text(1550, y + 103, pins, 18, 500)
    s.text(1550, y + 125, "outputs", 18, 400, SEC)
    # boxes
    s.rect(A, by, 190, bh, 18, "#fff", c)
    s.text(A + 18, by + 36, "Next address", 22, 600)
    for i, t in enumerate(["state, 6 bits", "+ slot A input", "+ slot B input"]):
        s.text(A + 18, by + 70 + i * 27, t, 18, 400, SEC)
    s.text(A + 18, by + 162, "= one of 256 rows", 18, 500)
    s.line([(735, by + 93), (B, by + 93)], c, arrow=True)
    s.rect(B, by, 190, bh, 18, c)
    s.text(B + 18, by + 36, "Table SRAM", 22, 600, "#fff")
    for i, t in enumerate(["256 rows, 32 bits", "", "Its output is the", "row in effect."]):
        s.text(B + 18, by + 70 + i * 26, t, 18, 400, "#fff")
    s.line([(965, by + 93), (D, by + 93)], c, arrow=True)
    s.text(987, by + 80, "op", 18, 500, c, "middle")
    s.rect(D, by, 415, bh, 18, "#fff", c)
    s.text(D + 18, by + 36, "Datapath", 22, 600)

    def cell(x, yy, a, b, ww=97):
        s.rect(x, yy, ww, 54, 10, ct, c, 1.2)
        s.text(x + ww / 2, yy + 23, a, 18, 600, INK, "middle")
        s.text(x + ww / 2, yy + 44, b, 16, 400, SEC, "middle")

    xs = [D + 16, D + 159, D + 302]
    yy = by + 118
    t2 = by + 52
    cell(xs[0], yy, "TX FIFO", "3 bytes")
    cell(xs[1], yy, "SR", "IN0 shifts in")
    cell(xs[2], yy, "SCR", "8 bits")
    for k, t in ((0, "LOAD"), (1, "SAVE")):
        s.line([(xs[k] + 99, yy + 34), (xs[k + 1] - 3, yy + 34)], c, 2, arrow=True)
        s.text(xs[k] + 120, yy + 20, t, 16, 600, c, "middle", -0.3)
    cell(xs[1], t2, "OBIT", "last bit out")
    cell(xs[2], t2, "CNT", "bits left")
    s.line([(xs[1] + 48, yy - 1), (xs[1] + 48, t2 + 55)], c, 2, arrow=True)
    s.line([(xs[1] + 48, t2 - 1), (xs[1] + 48, y + 106)], c, 2.5, arrow=True)
    s.text(xs[1] + 38, by - 11, "osel", 18, 500, c, "end")
    # loops
    s.line([(870, by + bh), (870, by + bh + 34), (690, by + bh + 34), (690, by + bh)], c, arrow=True)
    s.text(780, by + bh + 27, "next state", 18, 500, c, "middle")
    s.line([(1140, by + bh), (1140, by + bh + 74), (590, by + bh + 74), (590, by + bh)], c, arrow=True)
    s.text(870, by + bh + 67, "CNT_ZERO,  OBIT,  TX_FULL", 18, 500, c, "middle")
    return by, bh


y0 = cy + 30
y1 = cy + 570
b0, bh = core(0, y0, C0, C0t, "uio[3:0]")
b1, _ = core(1, y1, C1, C1t, "uio[7:4]")
# comparator, drawn over card edges
m = (y0 + 430 + y1) / 2
s.line([(1361, b0 + bh - 13), (1361, m), (1210, m)], LK, 3.5, arrow=True)
s.rect(770, m - 46, 440, 92, 22, LKt, LK, 2)
s.text(990, m - 9, "Comparator", 22, 600, LK, "middle")
s.text(990, m + 22, "CMP = VALID0 and (SCR0 < THRESH)", 20, 500, INK, "middle")
s.line([(450, m - 22), (770, m - 22)], GR, arrow=True)
s.text(610, m - 31, "THRESH", 18, 500, SEC, "middle")
s.line([(770, m + 18), (655, m + 18), (655, b1)], LK, 3.5, arrow=True)
s.text(643, y1 + 92, "CMP,", 18, 500, LK, "end")
s.text(643, y1 + 114, "slot B", 18, 500, LK, "end")
s.text(1375, m - 4, "SCR0,", 18, 500, LK)
s.text(1375, m + 19, "VALID0", 18, 500, LK)
# pass-through
py = y1 + 466
s.rect(520, py, 930, 58, 20, BG)
s.text(545, py + 36, "UOMAP", 20, 600)
s.text(
    640, py + 36, "mirrors a core’s output, or passes an input pin straight through while a core listens", 18, 400, SEC
)
s.line([(1450, py + 29), (1538, py + 29)], GR, arrow=True)
s.text(1550, py + 26, "uo_out[5:0]", 18, 500)
s.text(1550, py + 48, "outputs", 18, 400, SEC)
# word format
fy = 1340
s.text(60, fy + 28, "One row, 32 bits", 26, 600)
s.text(290, fy + 28, "Every row lasts exactly P × (1 + wait) clock cycles.", 22, 400, SEC)
F = [
    ("unused", 3, "", "31–29"),
    ("dir", 4, "drive enables", "28–25"),
    ("next", 6, "next state", "24–19"),
    ("wait", 8, "row length", "18–11"),
    ("out", 4, "pin values", "10–7"),
    ("osel", 1, "", "6"),
    ("op", 2, "", "5–4"),
    ("selA", 2, "", "3–2"),
    ("selB", 2, "", "1–0"),
]
u = (W - 120) / 32
x = 60
ww = {"unused": 3, "dir": 4, "next": 5, "wait": 5.2, "out": 4, "osel": 2.6, "op": 2.6, "selA": 2.8, "selB": 2.8}
for n, b, t, r in F:
    wd = ww[n] * u
    s.rect(x + 2, fy + 52, wd - 4, 84, 12, "#E8E8ED" if n == "unused" else "#fff", LINE)
    s.text(x + wd / 2, fy + (88 if t else 101), n, 20, 600, SEC if n == "unused" else INK, "middle")
    if t:
        s.text(x + wd / 2, fy + 115, t, 17, 400, SEC, "middle")
    s.text(x + wd / 2, fy + 162, r, 17, 500, SEC, "middle")
    x += wd
s.text(
    60,
    fy + 244,
    "TX_FULL means the FIFO holds data. dir acts only on pins in PINMODE 3. THRESH and the pin maps are registers set by the host.",
    19,
    400,
    SEC,
)
s.text(
    60,
    fy + 214,
    "op: hold, shift, load, save.   osel: OBIT drives out[0].   selA, selB: choose the slot A and slot B inputs for the next address.   Not to scale.",
    19,
    400,
    SEC,
)
s.save("architecture")
