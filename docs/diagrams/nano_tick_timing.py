"""docs/images/nano-tick-timing.svg: simulate the chip RTL, check the reaction time, then draw the waveforms.

Needs Icarus Verilog. Everything drawn comes from the simulation (nanotick_tb.v), which loads the two programs from
test/compiled_tables.json over the host SPI port and sends the prices 120 and 90 with the threshold at 100.
"""

import csv, json, subprocess, tempfile
from canvas import *


def simulate(build, p, delay=0):
    """Run one trade with core 1's prescaler at p. Returns {cycle: signals}, cycle 0 being the one where SCR0 is 90."""
    out = build / "wave.csv"
    subprocess.run(
        ["vvp", str(build / "sim"), f"+P={p}", f"+D={delay}", f"+DIR={build}"], check=True, capture_output=True
    )
    rows = list(csv.DictReader(out.open()))
    zero = next(i for i, r in enumerate(rows) if r["scr0"] == "90")
    return {i - zero: r for i, r in enumerate(rows)}


def reaction(w):
    return next(k for k in sorted(w) if k >= 0 and w[k]["cs_n"] == "0")


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    tables = json.loads((REPO / "test" / "compiled_tables.json").read_text())
    for name, f in (("uart_rx_dsl", "core0.hex"), ("nt_trader_dsl", "core1.hex")):
        words = tables[name]["words"] if "words" in tables[name] else tables[name]["table"]
        (tmp / f).write_text("\n".join(f"{v:08x}" for v in words + [0] * (256 - len(words))))
    rtl = [REPO / "src" / n for n in ("tt_um_tickertape_pfst.v", "pfst_chip.v", "pfst_core_sram.v")]
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-DFUNCTIONAL",
            "-o",
            str(tmp / "sim"),
            str(HERE / "nanotick_tb.v"),
            *map(str, rtl),
            *map(str, sorted((REPO / "test" / "models").glob("*.v"))),
        ],
        check=True,
    )
    wave_ = simulate(tmp, 1)
    # the claims printed in the figure
    for p in (1, 2, 4):
        seen = {reaction(simulate(tmp, p, d)) for d in range(2 * p)}
        assert seen == set(range(3, p + 3)), (p, seen)
        print(f"P = {p}: order starts {min(seen)} to {max(seen)} cycles after the save")
V = lambda c, f: wave_[c][f]
W, H = 1680, 1455
s = S(
    W,
    H,
    "Nano-Tick timing",
    "Simulated waveform. One cycle after core 0 saves a price below the threshold the comparator rises, one cycle later core 1 leaves its wait row, and one cycle after that chip select falls.",
)
s.text(60, 92, "Nano-Tick timing", 54, 600)
s.text(
    60,
    136,
    "Core 0 saves a price and core 1 starts its order three cycles later, 60 ns at 50 MHz. No host in the decision.",
    24,
    400,
    SEC,
)


def card(y, h, t, sub):
    s.rect(60, y, 1560, h, 26, "#fff", LINE)
    s.text(85, y + 42, t, 24, 600)
    s.text(1595, y + 42, sub, 19, 400, SEC, "end")


def wave(f, a, b, X, u, y, h, c, sw=3):
    d = ""
    p = None
    for k in range(a, b):
        v = int(V(k, f))
        yy = y - (h if v else 0)
        x = X + (k - a) * u
        d += (f"M{x:.1f} {yy}" if p is None else (f" L{x:.1f} {yy}" if v != p else "")) + f" L{x+u:.1f} {yy}"
        p = v
    s.a(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round"/>')


# A
y = 180
card(y, 196, "1.  The price arrives", "UART on uio[0], 40 clock cycles per bit in this simulation")
a, b = -400, 20
X = 250
u = 1340 / (b - a)
wv = y + 128
s.text(85, wv - 10, "Price in", 20, 600, C0)
wave("uio0", a, b, X, u, wv, 44, C0)
st = -383
for i, t in enumerate(["start"] + [str((90 >> j) & 1) for j in range(8)] + ["stop"]):
    x1 = X + (st + 40 * i - a) * u
    s.text(x1 + 20 * u, wv + 32, t, 18, 500 if i in (0, 9) else 400, SEC, "middle")
s.text(X + (st + 200 - a) * u, wv + 56, "90, least significant bit first", 18, 400, SEC, "middle")
xs = X + (0 - a) * u
s.line([(xs, wv - 58), (xs, wv + 14)], LK, 2.5)
s.text(xs - 10, wv - 52, "saved", 18, 600, LK, "end")
# B
y2 = 400
h2 = 640
card(
    y2,
    h2,
    "2.  The chip decides",
    "One column is one 20 ns clock cycle. Pins change one cycle after their row takes effect.",
)
a, b = -2, 10
X = 250
u = 1340 / (b - a)
cx = lambda k: X + (k - a) * u
top = y2 + 150
bot = y2 + h2 - 24
s.rect(cx(0), top - 76, 3 * u, bot - top + 76, 16, LKt)
for k in range(a, b + 1):
    s.a(f'<path d="M{cx(k):.1f} {top-4} V{bot}" stroke="#E5E5EA" stroke-width="1.2"/>')
for k, t1 in ((0, "Price saved"), (1, "CMP rises"), (2, "Core 1 acts"), (3, "CS_n falls")):
    s.line([(cx(k), top - 4), (cx(k), bot)], LK, 2, dash="2 7")
    s.text(cx(k) + 8, top - 44, f"+{k}" if k else "0", 20, 600, LK)
    s.text(cx(k) + 8, top - 19, t1, 18, 500)


def lab(y, t, sub, c):
    s.text(85, y - 13, t, 20, 600, c)
    s.text(85, y + 9, sub, 18, 400, SEC)


yy = top + 52
lab(yy - 6, "Clock", "50 MHz", INK)
d = "".join(f"M{cx(k):.1f} {yy} V{yy-32} H{cx(k)+u/2:.1f} V{yy} H{cx(k+1):.1f} " for k in range(a, b))
s.a(f'<path d="{d}" fill="none" stroke="{GR}" stroke-width="2.2" stroke-linejoin="round"/>')


def bus(y, f, c, ct, fmt):
    k = a
    while k < b:
        e = k
        while e < b and V(e, f) == V(k, f):
            e += 1
        s.rect(cx(k) + 2, y - 36, (e - k) * u - 4, 38, 9, ct, c, 1.8)
        s.text((cx(k) + cx(e)) / 2, y - 10, fmt(V(k, f)), 19, 500, INK, "middle")
        k = e


yy += 64
lab(yy - 4, "SCR0", "core 0’s byte", C0)
bus(yy, "scr0", C0, C0t, lambda v: f"{v}" if v == "120" else f"{v}, below the threshold of 100")
yy += 64
lab(yy - 4, "CMP", "comparator", LK)
wave("cmp", a, b, cx(a), u, yy, 34, LK, 3.5)
yy += 64
lab(yy - 4, "Row in effect", "core 1", C1)
ROW = lambda k: "wait for CMP" if k < 2 else "load" if k == 2 else ("shift" if k % 2 else "SCK high")
k = a
while k < b:
    e = k
    while e < b and ROW(e) == ROW(k):
        e += 1
    s.rect(cx(k) + 2, yy - 36, (e - k) * u - 4, 38, 9, C1t, C1, 1.8)
    s.text((cx(k) + cx(e)) / 2, yy - 10, ROW(k), 19, 500, INK, "middle")
    k = e
for f, t, sb in (("cs_n", "CS_n", "uio[6]"), ("sck", "SCK", "uio[5]"), ("mosi", "MOSI", "uio[4]")):
    yy += 64
    lab(yy - 4, t, sb, C1)
    wave(f, a, b, cx(a), u, yy, 34, C1)
# C
y3 = 1064
card(y3, 270, "3.  The order goes out", "3 bytes, 24 clock pulses, 49 cycles")
a, b = -2, 58
u = 1340 / (b - a)
cx = lambda k: X + (k - a) * u
yy = y3 + 108
for i, t in enumerate(["0x42  “B”", "0x55  “U”", "0x59  “Y”"]):
    x1 = cx(4 + 16 * i)
    x2 = cx(20 + 16 * i)
    s.rect(x1 + 2, yy - 34, x2 - x1 - 4, 34, 9, C1t)
    s.text((x1 + x2) / 2, yy - 10, t, 19, 500, INK, "middle")
for f, t in (("cs_n", "CS_n"), ("sck", "SCK"), ("mosi", "MOSI")):
    yy += 48
    s.text(85, yy - 7, t, 20, 600, C1)
    wave(f, a, b, cx(a), u, yy, 28, C1, 2.5)
s.line([(cx(0), yy - 130), (cx(0), yy + 6)], LK, 2, dash="2 7")
s.text(cx(0), yy - 138, "saved", 18, 600, LK, "middle")
for i, t in enumerate(
    [
        "Simulated from the chip’s RTL with uart_rx_dsl and nt_trader_dsl, core 1’s prescaler P = 1. For a larger P the reaction takes 3 to P + 2 cycles.",
        "At 115200 baud each bit lasts 434 cycles. The host sets the threshold, loads the order bytes beforehand and refills them after each order.",
    ]
):
    s.text(60, 1380 + i * 30, t, 19, 400, SEC)
# assertions against the simulator
assert V(0, "cmp") == "0" and V(1, "cmp") == "1" and V(2, "cs_n") == "1" and V(3, "cs_n") == "0"
assert sum(V(k, "sck") == "0" and V(k + 1, "sck") == "1" for k in range(-2, 57)) == 24
assert next(k for k in range(4, 57) if V(k, "cs_n") == "1") - 3 == 49
bits = [V(k + 1, "mosi") for k in range(-2, 56) if V(k, "sck") == "0" and V(k + 1, "sck") == "1"]
assert [int("".join(bits[i : i + 8]), 2) for i in (0, 8, 16)] == [0x42, 0x55, 0x59]
s.save("nano-tick-timing")
