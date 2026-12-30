# SPDX-License-Identifier: Apache-2.0
"""Every program compiled by the OCaml toolchain, run on the chip RTL through its pins.

Tables come from test/compiled_tables.json, a snapshot of model/compiled_tables.json that
model/run_tests.sh keeps in sync. Each test configures the chip only through the host SPI
port, exactly as the demo board's microcontroller would, then drives and decodes the protocol
pins with an independent decoder written here.
"""
import json
import os

import cocotb
from cocotb.triggers import FallingEdge

from test_pfst import Host, bit, start

HERE = os.path.dirname(os.path.abspath(__file__))
PROGS = json.load(open(os.path.join(HERE, "compiled_tables.json")))
BP = 40                                 # bit period in cycles at P=1 used by model/dsl_programs.ml

# register offsets inside a core's block (core c at 0x10 * c)
P, CFG, RSEL, OUTMAP, PINMODE, INMAP01, INMAP23, DONE_STATE, STATUS, STATE, OUT_INIT = range(11)
THRESH, IRQ_EN = 0x20, 0x21
UIO = 0x8                               # INMAP index bit: take the input from uio_in instead of ui_in


async def load(h, core, name, *, p, out_init, pinmode, inmap01=0x10, inmap23=0x32, done_state=0xFF, cfg=0):
    """Load a compiled program into a stopped core and configure it; does not start it."""
    prog = PROGS[name]
    table = prog["table"]
    await h.write_table(core, 0, table)
    assert await h.read_table(core, 0, len(table)) == table, f"{name}: table readback"
    ra, rb = prog["reset_sel"]
    base = 0x10 * core
    await h.wreg(base + OUT_INIT, out_init)                     # before any pin is driven
    await h.wreg(base + P, p, int(prog["msb_first"]) | cfg, ra | rb << 2, 0xE4, pinmode, inmap01, inmap23, done_state)
    return prog


async def run(h, core):
    await h.xfer([0x40 | core, 0x03])                           # CTRL: RESTART + RUN


async def status(h, core):
    return (await h.rreg(0x10 * core + STATUS))[0]


def uart_frames(byte_list, bp, gap_bits=3, err=0.0):
    """Idle-high UART line, 8N1 LSB first, as a list of per-cycle levels (bit period bp*(1+err))."""
    period = bp * (1.0 + err)
    edges, t = [], 10.0
    for b in byte_list:
        for k, v in enumerate([0] + [(b >> i) & 1 for i in range(8)] + [1]):
            edges.append((t + k * period, v))
        t += (10 + gap_bits) * period
    wave, j, lvl = [], 0, 1
    for n in range(int(t + 3 * period)):
        while j < len(edges) and edges[j][0] <= n:
            lvl = edges[j][1]
            j += 1
        wave.append(lvl)
    return wave


def uart_decode(line, bp):
    """Ideal UART decoder: start-bit edge, then sample at bit centres; checks start and stop bits."""
    got, k = [], 1
    while k < len(line) - 10 * bp:
        if line[k - 1] == 1 and line[k] == 0:
            assert line[k + bp // 2] == 0, f"bad start bit at {k}"
            v = sum(line[k + bp // 2 + bp * (i + 1)] << i for i in range(8))
            assert line[k + bp // 2 + 9 * bp] == 1, f"bad stop bit at {k}"
            got.append(v)
            k += 9 * bp + bp // 2
        k += 1
    return got


class SpiMonitor:
    """Mode 0 SPI decoder on three uio pins: bytes per CS-low frame, MSB first."""
    def __init__(self, dut, cs, sck, mosi):
        self.dut, self.pins, self.frames = dut, (cs, sck, mosi), []
        cocotb.start_soon(self._run())

    async def _run(self):
        cs_p, sck_p, bits, frame = 1, 0, [], None
        while True:
            await FallingEdge(self.dut.clk)
            cs, sck, mosi = (bit(self.dut.uio_out, p) for p in self.pins)
            if cs_p == 1 and cs == 0:
                frame, bits = [], []
            if cs == 0 and sck == 1 and sck_p == 0:
                bits.append(mosi)
                if len(bits) == 8:
                    frame.append(int("".join(map(str, bits)), 2))
                    bits = []
            if cs == 1 and cs_p == 0 and frame is not None:
                self.frames.append(frame)
                frame = None
            cs_p, sck_p = cs, sck


@cocotb.test()
async def test_compiled_uart_tx(dut):
    """uart_tx_dsl (2 states) on core 0: bytes pushed over SPI appear as 8N1 frames on uio[0]."""
    h = await start(dut)
    await load(h, 0, "uart_tx_dsl", p=1, out_init=1, pinmode=0b01)
    line = []

    async def rec():
        while True:
            await FallingEdge(dut.clk)
            line.append(bit(dut.uio_out, 0))
    cocotb.start_soon(rec())
    await run(h, 0)
    data = [0x00, 0xFF, 0x55]
    await h.xfer([0x30] + data)                                 # fills the 3-byte TX FIFO
    await h.cycles(len(data) * 11 * BP + 4 * BP)
    assert uart_decode(line, BP) == data


@cocotb.test()
async def test_compiled_uart_rx(dut):
    """uart_rx_dsl (4 states) on core 1: frames at -1%, 0 and +1% baud error, each read back with READ_SCR."""
    h = await start(dut)
    await load(h, 1, "uart_rx_dsl", p=1, out_init=0, pinmode=0, inmap01=0x10 | (UIO | 4))
    await h.wreg(IRQ_EN, 0x20)                                  # IRQ (uo_out[6]) <- core 1 RX_VALID
    dut.uio_in.value = 1 << 4                                   # idle-high line before the receiver starts
    await run(h, 1)
    data = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x42]
    for err in (-0.01, 0.0, 0.01):
        got = []
        for b in data:
            for lvl in uart_frames([b], BP, gap_bits=1, err=err):
                await FallingEdge(dut.clk)
                dut.uio_in.value = lvl << 4
            for _ in range(BP):                                 # IRQ follows the SAVE row
                if bit(dut.uo_out, 6):
                    break
                await FallingEdge(dut.clk)
            assert bit(dut.uo_out, 6), f"err={err}: no RX_VALID for {b:#x}"
            got.append((await h.xfer([0x51, 0]))[1])            # READ_SCR core 1, clears RX_VALID
        assert got == data, f"err={err}: received {[hex(x) for x in got]}"
    st = await status(h, 1)
    assert not st & 0x08, f"RX overrun, STATUS {st:#x}"


@cocotb.test()
async def test_compiled_spi_tx(dut):
    """spi_tx_dsl (5 states) on core 0, P=4: mode 0 frames (CS, SCK, MOSI on uio[2:0])."""
    h = await start(dut)
    await load(h, 0, "spi_tx_dsl", p=4, out_init=0b100, pinmode=0b010101)
    mon = SpiMonitor(dut, cs=2, sck=1, mosi=0)
    await run(h, 0)
    data = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x42]
    for b in data:
        await h.xfer([0x30, b])
    await h.cycles(200)
    assert [b for f in mon.frames for b in f] == data, f"frames {mon.frames}"


class I2cTarget:
    """Write-only I2C target on an open-drain bus with pull-ups: SDA = uio[0], SCL = uio[1].

    The chip pulls a line low by enabling its output (PINMODE 2 drives 0 only). The target
    ACKs its own address and every data byte, NACKs any other address, and logs START/STOP.
    """
    def __init__(self, dut, addr):
        self.dut, self.addr = dut, addr
        self.written, self.starts, self.stops, self.nacked = [], 0, 0, 0
        self.sda_low = False
        cocotb.start_soon(self._run())

    def lines(self):
        oe = int(self.dut.uio_oe.value)
        sda = 0 if (oe & 1 or self.sda_low) else 1
        scl = 0 if oe & 2 else 1
        return sda, scl

    async def _run(self):
        sda_p, scl_p = 1, 1
        phase, bits, byte, first, selected = "idle", 0, 0, True, False
        while True:
            await FallingEdge(self.dut.clk)
            sda, scl = self.lines()
            if scl and scl_p and sda_p and not sda:                     # START
                self.starts += 1
                phase, bits, byte, first, selected = "data", 0, 0, True, False
            elif scl and scl_p and not sda_p and sda:                   # STOP
                self.stops += 1
                phase, self.sda_low = "idle", False
            elif phase == "data" and scl and not scl_p:                 # data bit on SCL rising
                byte, bits = byte << 1 | sda, bits + 1
            elif phase == "data" and not scl and scl_p and bits == 8:   # after 8 bits: (N)ACK
                if first:
                    selected = (byte >> 1) == self.addr and not byte & 1
                    self.nacked += not selected
                elif selected:
                    self.written.append(byte)
                self.sda_low, phase = selected, "ack"
            elif phase == "ack" and not scl and scl_p:                  # end of the ACK clock
                self.sda_low = False
                phase = "data" if selected else "ignore"
                bits, byte, first = 0, 0, False
            sda, scl = self.lines()                                     # include our own change
            self.dut.uio_in.value = sda | scl << 1
            sda_p, scl_p = sda, scl


@cocotb.test()
async def test_compiled_i2c_write(dut):
    """i2c_wr_dsl (14 states) on core 0, open drain: write 6 bytes to 0x50, then a NACKed address; DONE each time."""
    h = await start(dut)
    prog = PROGS["i2c_wr_dsl"]
    done = prog["names"].index("DONE")
    await load(h, 0, "i2c_wr_dsl", p=1, out_init=0b11, pinmode=0b1010,
               inmap01=(UIO | 1) << 4 | (UIO | 0), done_state=done)
    tgt = I2cTarget(dut, 0x50)
    for addr, payload, expect in ((0x50, [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x42], True),
                                  (0x51, [0x12], False)):
        before = list(tgt.written)
        queue = [addr << 1] + payload
        await run(h, 0)                                         # RESTART clears DONE and flushes the FIFO
        await h.xfer([0x30] + queue[:3])
        queue = queue[3:]
        for _ in range(400):
            st = await status(h, 0)
            if st & 0x02:                                       # DONE
                break
            if queue and (st >> 6) < 3:                         # room in the FIFO
                await h.xfer([0x30, queue.pop(0)])
        assert st & 0x02, f"addr {addr:#x}: never reached DONE (STATUS {st:#x})"
        new = tgt.written[len(before):]
        assert new == (payload if expect else []), f"addr {addr:#x}: target got {[hex(x) for x in new]}"
    assert (tgt.starts, tgt.stops, tgt.nacked) == (2, 2, 1), (tgt.starts, tgt.stops, tgt.nacked)


@cocotb.test()
async def test_compiled_nanotick(dut):
    """Both cores, no host in the decision: core 0 receives prices over UART (uart_rx_dsl), the comparator
    flags SCR < THRESH, and core 1 (nt_trader_dsl) sends one 3-byte SPI order per downward crossing. The host
    only refills the 3 order bytes after each order; it takes no part in deciding when to send."""
    h = await start(dut)
    await load(h, 0, "uart_rx_dsl", p=1, out_init=0, pinmode=0, inmap01=0x10 | (UIO | 0))
    await load(h, 1, "nt_trader_dsl", p=2, out_init=0b100, pinmode=0b010101)
    await h.wreg(THRESH, 100)
    order = [0x42, 0x55, 0x59]                                  # "BUY"
    mon = SpiMonitor(dut, cs=6, sck=5, mosi=4)
    dut.uio_in.value = 1                                        # idle-high price line before core 0 starts
    await run(h, 0)
    await run(h, 1)                                             # RESTART flushes the FIFO: push after it
    await h.xfer([0x31] + order)

    async def refill():                                         # host re-arms the message after each order
        sent = 0
        while True:
            await FallingEdge(dut.clk)
            if len(mon.frames) > sent:
                sent = len(mon.frames)
                await h.xfer([0x31] + order)
    cocotb.start_soon(refill())
    prices = [120, 90, 80, 130, 99, 150, 100, 60, 101]
    expected = 3                                                # crossings at 90, 99 and 60; 80 is no new crossing
    for lvl in uart_frames(prices, BP, gap_bits=4):
        await FallingEdge(dut.clk)
        dut.uio_in.value = lvl
    await h.cycles(400)
    assert len(mon.frames) == expected, f"{len(mon.frames)} orders, expected {expected}: {mon.frames}"
    assert all(f == order for f in mon.frames), f"orders {mon.frames}"


@cocotb.test()
async def test_compiled_half_duplex(dut):
    """hd_uart_dsl (6 states) on one wire, uio[0] in PINMODE 3: send a request, release the wire,
    receive the far end's reply. The chip and the far end must never drive the wire together."""
    h = await start(dut)
    await load(h, 0, "hd_uart_dsl", p=1, out_init=1, pinmode=0b11, inmap01=0x10 | (UIO | 0))
    await h.wreg(IRQ_EN, 0x02)                                  # IRQ <- core 0 RX_VALID
    state = {"contention": 0, "drove": False, "wire": []}
    remote = {"wave": [], "t": 0}

    async def bus():
        released, drove_p, k = None, False, 0
        while True:
            await FallingEdge(dut.clk)
            chip = bool(int(dut.uio_oe.value) & 1)
            state["drove"] |= chip
            if drove_p and not chip:
                released = k
            drove_p = chip
            if released is not None and k == released + 2 * BP and not remote["wave"]:
                req = state["req"]
                remote["wave"], remote["t"] = uart_frames([req ^ 0xFF], BP, gap_bits=0)[10:10 + 10 * BP], k
                released = None
            j = k - remote["t"]
            far = remote["wave"][j] if 0 <= j < len(remote["wave"]) else None
            if j >= len(remote["wave"]):
                remote["wave"] = []
            if chip and far is not None:
                state["contention"] += 1
            w = bit(dut.uio_out, 0) if chip else (far if far is not None else 1)
            state["wire"].append(w)
            dut.uio_in.value = w
            k += 1
    cocotb.start_soon(bus())
    await run(h, 0)
    reqs, replies = [0x00, 0xFF, 0x55, 0xA5, 0x3C], []
    for r in reqs:
        state["req"] = r
        await h.xfer([0x30, r])
        for _ in range(40 * BP):
            await FallingEdge(dut.clk)
            if bit(dut.uo_out, 6):
                break
        assert bit(dut.uo_out, 6), f"no reply saved for request {r:#x}"
        replies.append((await h.xfer([0x50, 0]))[1])
        await h.cycles(2 * BP)                                  # the program idles one bit after SAVE
    assert state["drove"], "the chip never drove the wire"
    assert state["contention"] == 0, f"{state['contention']} cycles with both ends driving"
    assert replies == [r ^ 0xFF for r in reqs], f"replies {[hex(x) for x in replies]}"
    assert uart_decode(state["wire"], BP) == [x for r in reqs for x in (r, r ^ 0xFF)], "wire trace"


def ps2_frame(b, bad_parity=False, bad_stop=False, half_p=30):
    """One PS/2 device-to-host frame as per-cycle (data, clk): DATA changes mid-way through CLK high."""
    data = [(b >> k) & 1 for k in range(8)]
    par = (1 - sum(data) % 2) ^ bad_parity                      # odd parity
    seq, prev = [], 1
    for d in [0] + data + [par, 0 if bad_stop else 1]:
        seq += [(prev, 1)] * (half_p // 2) + [(d, 1)] * (half_p - half_p // 2) + [(d, 0)] * half_p
        prev = d
    return seq + [(1, 1)] * 200


@cocotb.test()
async def test_compiled_ps2_rx(dut):
    """ps2_rx_dsl (39 states, a protocol the chip was not designed for) on core 0: CLK on uio[1],
    DATA on uio[0] (to both IN0 and IN3). Good frames are received; a parity or stop-bit error
    saves nothing and raises FLAG instead."""
    h = await start(dut)
    await load(h, 0, "ps2_rx_dsl", p=1, out_init=0, pinmode=0, cfg=0b10,      # CFG bit 1: flag mode
               inmap01=(UIO | 1) << 4 | (UIO | 0), inmap23=(UIO | 0) << 4 | 0x2)
    await h.wreg(IRQ_EN, 0x02)                                  # IRQ <- core 0 RX_VALID
    dut.uio_in.value = 0b11                                     # both lines released (pulled up)
    await run(h, 0)

    async def send(frame):
        for d, c in frame:
            await FallingEdge(dut.clk)
            dut.uio_in.value = d | c << 1

    async def receive():
        for _ in range(100):
            if bit(dut.uo_out, 6):
                return (await h.xfer([0x50, 0]))[1]             # READ_SCR clears RX_VALID
            await FallingEdge(dut.clk)
        return None

    good = [0x00, 0xFF, 0x1C, 0xF0, 0x5A, 0x81]                 # 0x1C 'A' make code, 0xF0 break prefix
    got = []
    for b in good:
        await send(ps2_frame(b))
        got.append(await receive())
    assert got == good, f"received {got}"
    assert not await status(h, 0) & 0x10, "FLAG set by a good frame"
    for kind in ({"bad_parity": True}, {"bad_stop": True}):
        await send(ps2_frame(0x33, **kind))
        assert await receive() is None, f"{kind}: a bad frame was saved"
        assert await status(h, 0) & 0x10, f"{kind}: FLAG not raised"
        await run(h, 0)                                         # RESTART clears FLAG
        assert not await status(h, 0) & 0x10
    await send(ps2_frame(0x29))                                 # still in sync afterwards
    assert await receive() == 0x29


async def spi_master_frame(h, dut, tx_unused, bytes_out, half, miso_log, oe_log):
    """Mode 0 master on ui_in[0] MOSI, ui_in[1] SCK, ui_in[2] CS_n (all through h.set_low, so the host port keeps
    working). MISO = uio[0], read as uio_out[0] when uio_oe[0] is set. MISO is sampled just before each rising
    edge, as a real master would. Returns the MISO bytes."""
    def low(mosi, sck, cs):
        h.set_low(mosi | sck << 1 | cs << 2)

    def miso():
        oe = bit(dut.uio_oe, 0)
        oe_log.append(oe)
        return bit(dut.uio_out, 0) if oe else None
    low(0, 0, 0)
    await h.cycles(30)
    got = []
    for b in bytes_out:
        v = 0
        for i in range(7, -1, -1):
            low((b >> i) & 1, 0, 0)
            await h.cycles(half)
            m = miso()
            assert m is not None, "MISO not driven during the frame"
            v = v << 1 | m
            low((b >> i) & 1, 1, 0)
            await h.cycles(half)
            low((b >> i) & 1, 0, 0)
        got.append(v)
    await h.cycles(half)
    low(0, 0, 1)
    await h.cycles(40)
    assert not bit(dut.uio_oe, 0), "MISO still driven after CS_n rose"
    return got


@cocotb.test()
async def test_compiled_spi_target(dut):
    """spi_tgt_dsl (the other side of spi_tx_dsl) on core 0: mode 0 target, MISO on uio[0] in PINMODE 3 (released when
    CS_n is high). MOSI is saved (READ_SCR) and MISO returns the pushed TX bytes, down to a 12-cycle SCK period."""
    h = await start(dut)
    h.set_low(0b100)                                            # CS_n high, MOSI and SCK low
    await load(h, 0, "spi_tgt_dsl", p=1, out_init=0, pinmode=0b11, inmap01=0x10, inmap23=0x22)
    await run(h, 0)
    assert not bit(dut.uio_oe, 0), "MISO driven while idle"
    oe_log = []
    # single-byte frames at several clock rates; every received byte read back with READ_SCR
    for half in (40, 12, 8, 6):
        for tx, rx in ((0xA5, 0x00), (0x3C, 0xFF), (0x81, 0x55), (0x7E, 0xC3)):
            await h.xfer([0x30, tx])
            got = await spi_master_frame(h, dut, None, [rx], half, [], oe_log)
            assert got == [tx], f"half={half}: MISO {got[0]:#x}, expected {tx:#x}"
            saved = (await h.xfer([0x50, 0]))[1]
            assert saved == rx, f"half={half}: saved {saved:#x}, expected {rx:#x}"
    assert 1 in oe_log, "MISO was never driven"
    # a three-byte frame: all three MISO bytes come back in order, the last MOSI byte is in SCR
    await h.xfer([0x30, 0xA5, 0x3C, 0x81])
    got = await spi_master_frame(h, dut, None, [0x12, 0x34, 0x56], 40, [], oe_log)
    assert got == [0xA5, 0x3C, 0x81], f"3-byte frame MISO {[hex(x) for x in got]}"
    assert (await h.xfer([0x50, 0]))[1] == 0x56


# IEEE 1149.1 TAP controller: next state for TMS = 0 and TMS = 1, from the standard's state diagram.
TAP_NEXT = {
    "TLR": ("RTI", "TLR"), "RTI": ("RTI", "SELDR"),
    "SELDR": ("CAPDR", "SELIR"), "CAPDR": ("SHDR", "EX1DR"), "SHDR": ("SHDR", "EX1DR"),
    "EX1DR": ("PADR", "UPDR"), "PADR": ("PADR", "EX2DR"), "EX2DR": ("SHDR", "UPDR"), "UPDR": ("RTI", "SELDR"),
    "SELIR": ("CAPIR", "TLR"), "CAPIR": ("SHIR", "EX1IR"), "SHIR": ("SHIR", "EX1IR"),
    "EX1IR": ("PAIR", "UPIR"), "PAIR": ("PAIR", "EX2IR"), "EX2IR": ("SHIR", "UPIR"), "UPIR": ("RTI", "SELDR"),
}


class JtagTarget:
    """A JTAG target written from IEEE 1149.1, not from the program: TCK = uio[0], TMS = uio[1],
    TDI = uio[2] (chip outputs), TDO = uio[3] (chip input). TMS and TDI are sampled on TCK's
    rising edge, where the TAP also captures or shifts; TDO changes on the falling edge. Test-Logic-
    Reset selects the 32-bit IDCODE register. Logs every state, each TDI bit shifted in and the
    number of DR shifts."""
    def __init__(self, dut, idcode, state):
        self.dut, self.idcode, self.state = dut, idcode, state
        self.dr, self.ir_idcode = 0, False
        self.states, self.tdi_bits, self.shifts = [state], [], 0
        self.task = cocotb.start_soon(self._run())

    async def _run(self):
        prev, tdo = 0, 0
        while True:
            await FallingEdge(self.dut.clk)
            oe = int(self.dut.uio_oe.value) & 0b111
            out = int(self.dut.uio_out.value)
            tck = out & 1 if oe == 0b111 else prev
            if tck and not prev:                                # rising edge: act in the current state
                tms, tdi = out >> 1 & 1, out >> 2 & 1
                if self.state == "TLR":
                    self.ir_idcode = True
                elif self.state == "CAPDR":
                    self.dr = self.idcode if self.ir_idcode else 0
                elif self.state == "SHDR":
                    self.dr = (self.dr >> 1) | tdi << 31
                    self.tdi_bits.append(tdi)
                    self.shifts += 1
                self.state = TAP_NEXT[self.state][tms]
                self.states.append(self.state)
            elif prev and not tck:                              # falling edge: update TDO
                tdo = self.dr & 1 if self.state == "SHDR" else tdo
            prev = tck
            self.dut.uio_in.value = tdo << 3


@cocotb.test()
async def test_compiled_jtag_idcode(dut):
    """jtag_idcode_dsl (39 states, a protocol the chip was not designed around) on core 0, P=8: a
    JTAG host. From any TAP state it resets the TAP, walks to Shift-DR, reads the 32-bit IDCODE LSB
    first and returns to Run-Test/Idle; the host reads the four bytes with READ_SCR."""
    h = await start(dut)
    await load(h, 0, "jtag_idcode_dsl", p=8, out_init=0b110, pinmode=0b010101,        # TCK low, TMS and TDI high
               inmap01=0x10 | (UIO | 3), done_state=PROGS["jtag_idcode_dsl"]["names"].index("DONE"))
    await h.wreg(IRQ_EN, 0x02)                                  # IRQ <- core 0 RX_VALID
    for idcode, first in ((0x4BA00477, "SHIR"), (0x1234567F, "PADR"), (0x80000001, "TLR")):
        tgt = JtagTarget(dut, idcode, first)
        await run(h, 0)                                         # RESTART + RUN: the scan starts again
        got = []
        for _ in range(4):
            for _ in range(20000):
                if bit(dut.uo_out, 6):
                    got.append((await h.xfer([0x50, 0]))[1])    # READ_SCR clears RX_VALID
                    break
                await FallingEdge(dut.clk)
        await h.cycles(400)
        tgt.task.kill()
        value = sum(b << 8 * i for i, b in enumerate(got))
        assert len(got) == 4 and value == idcode, f"IDCODE {value:#010x} ({got}), expected {idcode:#010x}"
        assert tgt.shifts == 32, f"{tgt.shifts} DR shifts, expected 32"
        assert all(tgt.tdi_bits), "TDI not held at 1 while shifting"
        assert tgt.state == "RTI", f"TAP ended in {tgt.state}"
        assert "TLR" in tgt.states and tgt.states.index("SHDR") > tgt.states.index("TLR"), "no reset before the scan"
        st = await status(h, 0)
        assert st & 0x02, "DONE not set"
        assert not st & 0x08, "RX_OVR: a byte was overwritten before the host read it"
        dut._log.info(f"IDCODE {value:#010x} read from TAP state {first}: {len(tgt.states) - 1} TCK pulses")


def parity(v):
    return bin(v).count("1") & 1


class SwdTarget:
    """An SW-DP written from ARM ADIv5, not from the program: SWDIO = uio[0] (bidirectional,
    pulled up), SWCLK = uio[1]. On SWCLK's rising edge it samples SWDIO; after 50 or more
    clocks high (line reset) and a low idle bit it accepts an 8-bit request (start, APnDP,
    RnW, A[2:3], parity, stop, park). The next rising edge is the turnaround clock; just after it the
    target drives ACK bit 0 (as ARM's CMSIS-DAP host expects: it reads that bit in the following low
    phase), then the rest of the 3-bit ACK,
    for an OK read the 32 data bits LSB first and their parity, and releases the line one
    clock later. `answer` is 'ok', 'wait' or None (no target). Logs requests and every
    cycle in which both ends drive SWDIO."""
    def __init__(self, dut, regs, answer="ok"):
        self.dut, self.regs, self.answer = dut, regs, answer
        self.requests, self.contention, self.risings = [], 0, 0
        self.task = cocotb.start_soon(self._run())

    async def _run(self):
        prev, ones, armed, req, queue, drive = 0, 0, False, None, None, None
        while True:
            await FallingEdge(self.dut.clk)
            oe, out = int(self.dut.uio_oe.value), int(self.dut.uio_out.value)
            host = out & 1 if oe & 1 else None
            if host is not None and drive is not None:
                self.contention += 1
            line = host if host is not None else (drive if drive is not None else 1)
            clk = out >> 1 & 1 if oe & 2 else prev
            if clk and not prev:                                  # rising edge
                self.risings += 1
                if queue is not None:                             # responding: next bit, then release
                    drive = queue.pop(0) if queue else None
                    if not queue and drive is None:
                        queue = None
                else:
                    ones = ones + 1 if line else 0
                    if ones >= 50:
                        armed, req = True, None
                    elif req is not None:
                        req.append(line)
                        if len(req) == 8:
                            start, apndp, rnw, a2, a3, par, stop, park = req
                            ok = start == 1 and stop == 0 and park == 1 and par == (apndp ^ rnw ^ a2 ^ a3)
                            self.requests.append((sum(b << i for i, b in enumerate(req)), ok))
                            req = None
                            if ok and armed and self.answer:
                                ack = {"ok": [1, 0, 0], "wait": [0, 1, 0]}[self.answer]
                                queue = list(ack)
                                if self.answer == "ok" and rnw:
                                    v = self.regs[(apndp, a2 | a3 << 1)]
                                    queue += [v >> i & 1 for i in range(32)] + [parity(v)]
                                queue.append(None)                # released at the clock after parity: turnaround
                    elif armed and line == 1 and ones == 1:      # start bit after idle
                        req = [1]
            prev = clk
            self.dut.uio_in.value = line


async def swd_read(h, dut, request, target):
    await run(h, 0)                                             # RESTART empties the TX FIFO, so push after it:
    await h.xfer([0x30, request])                               # the request is LOADed after the 56-clock reset and idle
    got = []
    for _ in range(5):
        for _ in range(30000):                                  # the 54-clock line reset alone takes ~8600 cycles at P=8
            if bit(dut.uo_out, 6):
                got.append((await h.xfer([0x50, 0]))[1])        # READ_SCR clears RX_VALID
                break
            await FallingEdge(dut.clk)
        else:
            break
    await h.cycles(2000)                                        # 8 idle clocks after the last byte (~1300 cycles at P=8)
    target.task.kill()
    return got


@cocotb.test()
async def test_compiled_swd_read(dut):
    """swd_read_dsl (a two-wire debug port with one bidirectional line, not designed for) on core 0,
    P=8: SWDIO on a PINMODE 3 pin turned around by the program's dir bits, SWCLK push-pull. Reads
    DPIDR and CTRL/STAT from an ADIv5 SW-DP model; a target answering WAIT and a missing target each
    abort with FLAG and save nothing. No cycle with both ends driving SWDIO."""
    h = await start(dut)
    await load(h, 0, "swd_read_dsl", p=8, out_init=0b0001, pinmode=0b0111, cfg=0b10,   # SWDIO PINMODE 3, SWCLK push-pull, flag mode
               inmap01=0x10 | (UIO | 0), done_state=PROGS["swd_read_dsl"]["names"].index("DONE"))
    await h.wreg(IRQ_EN, 0x02)                                  # IRQ <- core 0 RX_VALID
    regs = {(0, 0): 0x2BA01477, (0, 1): 0xF0000040}             # DPIDR (DP 0x0), CTRL/STAT (DP 0x4)
    for request, key in ((0xA5, (0, 0)), (0x8D, (0, 1))):     # read DP 0x0, read DP 0x4 (start, RnW, A, parity, park)
        tgt = SwdTarget(dut, regs)
        got = await swd_read(h, dut, request, tgt)
        value = sum(b << 8 * i for i, b in enumerate(got[:4]))
        assert tgt.requests == [(request, True)], f"requests seen by the target: {tgt.requests}"
        assert len(got) == 5 and value == regs[key], f"read {value:#010x} ({got}), expected {regs[key]:#010x}"
        assert got[4] >> 7 == parity(value), "parity bit"
        assert tgt.contention == 0, f"{tgt.contention} cycles with both ends driving SWDIO"
        st = await status(h, 0)
        assert st & 0x02 and not st & 0x10 and not st & 0x08, f"STATUS {st:#04x}: want DONE, no FLAG, no RX_OVR"
        dut._log.info(f"SWD read {request:#04x} -> {value:#010x} in {tgt.risings} clocks")
    for answer in ("wait", None):
        tgt = SwdTarget(dut, regs, answer)
        got = await swd_read(h, dut, 0xA5, tgt)
        assert got == [], f"{answer}: saved {got} after a failed ACK"
        assert tgt.contention == 0, f"{answer}: {tgt.contention} cycles with both ends driving SWDIO"
        st = await status(h, 0)
        assert st & 0x10 and st & 0x02, f"{answer}: STATUS {st:#04x}, want FLAG and DONE"
        dut._log.info(f"SWD read with target answer {answer}: aborted with FLAG in {tgt.risings} clocks")


class SpiModeMonitor:
    """SPI decoder for any mode, written from the mode definitions: CPOL is SCK's idle level, the
    leading edge leaves it; CPHA 0 samples MOSI on the leading edge, CPHA 1 on the trailing edge.
    Also logs protocol errors: SCK not at its idle level while CS is high or when CS falls, an edge
    in the same cycle as CS falling, MOSI changing in the cycle of a sampling edge, and frames that
    are not 16 edges per byte."""
    def __init__(self, dut, mode, cs=2, sck=1, mosi=0):
        self.dut, self.cpol, self.cpha = dut, mode >> 1, mode & 1
        self.pins, self.frames, self.errors = (cs, sck, mosi), [], []
        cocotb.start_soon(self._run())

    async def _run(self):
        cs_p, sck_p, mosi_p, bits, frame, edges = 1, self.cpol, 0, [], None, 0
        while True:
            await FallingEdge(self.dut.clk)
            cs, sck, mosi = (bit(self.dut.uio_out, p) for p in self.pins)
            if cs and sck != self.cpol:
                self.errors.append("SCK not idle while CS high")
            if cs_p == 1 and cs == 0:
                frame, bits, edges = [], [], 0
                if sck != self.cpol or sck_p != self.cpol:
                    self.errors.append("edge when CS falls")
            elif cs == 0 and sck != sck_p:
                edges += 1
                leading = sck_p == self.cpol
                if leading == (self.cpha == 0):                 # the sampling edge
                    if mosi != mosi_p:
                        self.errors.append("MOSI changed at a sampling edge")
                    bits.append(mosi)
                    if len(bits) == 8:
                        frame.append(int("".join(map(str, bits)), 2))
                        bits = []
            if cs == 1 and cs_p == 0 and frame is not None:
                if edges != 16 * len(frame) or bits:
                    self.errors.append(f"{edges} edges for {len(frame)} bytes")
                self.frames.append(frame)
                frame = None
            cs_p, sck_p, mosi_p = cs, sck, mosi


@cocotb.test()
async def test_compiled_spi_modes(dut):
    """spi_tx_dsl (mode 0) and spi_tx_m1..m3_dsl: one generator for all four SPI modes (5 states
    each), each decoded by a monitor that knows only that mode's CPOL and CPHA and checks SCK idle
    levels, 16 edges per byte with CS low, and MOSI stable at every sampling edge."""
    h = await start(dut)
    data = [0x00, 0xFF, 0x55, 0xAA, 0x81, 0x42]
    for mode in range(4):
        idle = (mode >> 1) << 1                                 # SCK is out[1]
        await h.xfer([0x40, 0x00])                              # stop core 0 before loading
        await load(h, 0, "spi_tx_dsl" if mode == 0 else f"spi_tx_m{mode}_dsl", p=4, out_init=0b100 | idle, pinmode=0b010101)
        mon = SpiModeMonitor(dut, mode)
        await run(h, 0)
        for b in data:
            await h.xfer([0x30, b])
        await h.cycles(200)
        assert [b for f in mon.frames for b in f] == data, f"mode {mode}: frames {mon.frames}"
        assert not mon.errors, f"mode {mode}: {sorted(set(mon.errors))}"
        dut._log.info(f"SPI mode {mode}: {len(mon.frames)} frames decoded, no protocol errors")


CLK_HZ = 50e6


def uart_decode_baud(line, baud):
    """Ideal 8N1 decoder in real time: bit period = CLK_HZ / baud cycles (not a cycle count from the
    program), samples at bit centres, checks start and stop bits."""
    t = CLK_HZ / baud
    got, k = [], 1
    while k < len(line) - int(10 * t):
        if line[k - 1] == 1 and line[k] == 0:
            c = lambda i: line[int(k + t / 2 + i * t)]
            assert c(0) == 0, f"bad start bit at {k}"
            got.append(sum(c(i + 1) << i for i in range(8)))
            assert c(9) == 1, f"bad stop bit at {k}"
            k = int(k + 9.5 * t)
        k += 1
    return got


@cocotb.test()
async def test_compiled_uart_baud_rates(dut):
    """uart_tx_std_dsl and uart_rx_std_dsl (bit = P x 217 cycles): one table per direction for every
    standard rate, chosen by the P register. TX at 230400, 115200 and 9600 baud decoded in real time;
    RX at 115200 and 9600 baud with -1.5%, 0 and +1.5% rate error."""
    h = await start(dut)
    line = []

    async def rec():
        while True:
            await FallingEdge(dut.clk)
            line.append(bit(dut.uio_out, 0))
    cocotb.start_soon(rec())
    for baud, p in ((230400, 1), (115200, 2), (9600, 24)):
        await h.xfer([0x40, 0x00])
        await load(h, 0, "uart_tx_std_dsl", p=p, out_init=1, pinmode=0b01)
        await run(h, 0)
        line.clear()
        data = [0x55, 0xA3]
        await h.xfer([0x30] + data)
        await h.cycles(int(len(data) * 11 * CLK_HZ / baud))
        assert uart_decode_baud(line, baud) == data, f"TX at {baud} baud (P={p})"
        dut._log.info(f"UART TX at {baud} baud (P={p}): decoded")

    await h.wreg(IRQ_EN, 0x20)                                  # IRQ <- core 1 RX_VALID
    dut.uio_in.value = 1 << 4
    for baud, p in ((115200, 2), (9600, 24)):
        await load(h, 1, "uart_rx_std_dsl", p=p, out_init=0, pinmode=0, inmap01=0x10 | (UIO | 4))
        await run(h, 1)
        t = CLK_HZ / baud
        for err in (-0.015, 0.0, 0.015):
            got = []
            for b in (0x3C, 0x81):
                for lvl in uart_frames([b], t, gap_bits=1, err=err):
                    await FallingEdge(dut.clk)
                    dut.uio_in.value = lvl << 4
                for _ in range(int(t)):
                    if bit(dut.uo_out, 6):
                        break
                    await FallingEdge(dut.clk)
                got.append((await h.xfer([0x51, 0]))[1] if bit(dut.uo_out, 6) else None)
            assert got == [0x3C, 0x81], f"RX at {baud} baud (P={p}), error {err:+.1%}: {got}"
        dut._log.info(f"UART RX at {baud} baud (P={p}): received at -1.5%, 0 and +1.5% rate error")
        await h.xfer([0x41, 0x00])                              # stop core 1 before reloading


# I2C bus timing limits in ns (NXP UM10204, I2C-bus specification, table 10): minimum values.
I2C_LIMITS = {
    "standard": dict(period=10000, low=4700, high=4000, hd_sta=4000, su_sto=4000, buf=4700, su_dat=250),
    "fast": dict(period=2500, low=1300, high=600, hd_sta=600, su_sto=600, buf=1300, su_dat=100),
}


def i2c_timing_errors(trace, mode, ns_per_cycle=20):
    """Check a per-cycle (sda, scl) bus trace against the I2C timing minimums of `mode`. SDA may change
    only while SCL is low, except for START (falling) and STOP (rising) with SCL high."""
    lim, errs = I2C_LIMITS[mode], []
    rises = [k for k in range(1, len(trace)) if trace[k][1] and not trace[k - 1][1]]
    falls = [k for k in range(1, len(trace)) if not trace[k][1] and trace[k - 1][1]]
    nxt = lambda arr, k: next((x for x in arr if x > k), None)
    prv = lambda arr, k: next((x for x in reversed(arr) if x <= k), None)
    ns = lambda c: c * ns_per_cycle
    for f in falls:
        r = nxt(rises, f)
        if r is not None and ns(r - f) < lim["low"]:
            errs.append(("t_LOW", ns(r - f)))
    for r in rises:
        f = nxt(falls, r)
        if f is not None and ns(f - r) < lim["high"]:
            errs.append(("t_HIGH", ns(f - r)))
        r2 = nxt(rises, r)
        if r2 is not None and nxt(falls, r) is not None and nxt(falls, r) < r2 and ns(r2 - r) < lim["period"]:
            errs.append(("SCL period", ns(r2 - r)))
    last_stop = None
    for k in range(1, len(trace)):
        (sda, scl), (sda_p, scl_p) = trace[k], trace[k - 1]
        if sda == sda_p:
            continue
        if scl and scl_p:
            if not sda:                                               # START
                f = nxt(falls, k)
                if f is not None and ns(f - k) < lim["hd_sta"]:
                    errs.append(("t_HD;STA", ns(f - k)))
                if last_stop is not None and ns(k - last_stop) < lim["buf"]:
                    errs.append(("t_BUF", ns(k - last_stop)))
            else:                                                     # STOP
                r = prv(rises, k)
                if r is not None and ns(k - r) < lim["su_sto"]:
                    errs.append(("t_SU;STO", ns(k - r)))
                last_stop = k
        elif not scl:                                                 # data change, SCL low
            r = nxt(rises, k)
            if r is not None and ns(r - k) < lim["su_dat"]:
                errs.append(("t_SU;DAT", ns(r - k)))
        else:
            errs.append(("SDA changed as SCL moved", k))
    return errs


@cocotb.test()
async def test_compiled_i2c_speeds(dut):
    """i2c_wr_dsl at P=1 (fast mode, 400 kHz) and i2c_wr_std_dsl at P=4 (standard mode, 100 kHz): each
    writes an address and 2 data bytes to a target and the bus trace is checked against that mode's timing
    minimums from the I2C specification (UM10204), measured in ns: t_LOW, t_HIGH, SCL period, t_HD;STA,
    t_SU;STO and t_SU;DAT, and SDA changing only while SCL is low outside START and STOP. Not checked here:
    t_BUF (each program makes one transaction and stops in DONE, so the gap to the next START is set by the
    host, not the table), t_SU;STA (no repeated START) and t_HD;DAT (0 ns minimum). The fast-mode program
    run at P=4 must fail the standard-mode check (its START hold and STOP setup are too short), so the
    check is not vacuous."""
    h = await start(dut)
    tgt = I2cTarget(dut, 0x50)
    trace = []

    async def rec():
        while True:
            await FallingEdge(dut.clk)
            trace.append(tgt.lines())
    cocotb.start_soon(rec())
    for name, p, mode, expect_ok in (("i2c_wr_dsl", 1, "fast", True), ("i2c_wr_std_dsl", 4, "standard", True),
                                     ("i2c_wr_dsl", 4, "standard", False)):
        await h.xfer([0x40, 0x00])
        await load(h, 0, name, p=p, out_init=0b11, pinmode=0b1010,
                   inmap01=(UIO | 1) << 4 | (UIO | 0), done_state=PROGS[name]["names"].index("DONE"))
        before = len(tgt.written)
        await run(h, 0)
        trace.clear()
        await h.xfer([0x30, 0x50 << 1, 0x12, 0x34])
        for _ in range(400):
            if (await status(h, 0)) & 0x02:
                break
        else:
            assert False, f"{name} at P={p}: no DONE"
        await h.cycles(50)
        assert tgt.written[before:] == [0x12, 0x34], f"{name} at P={p}: wrote {tgt.written[before:]}"
        errs = i2c_timing_errors(trace, mode)
        rises = [k for k in range(1, len(trace)) if trace[k][1] and not trace[k - 1][1]]
        khz = 1e6 / (20 * (rises[2] - rises[1]))
        if expect_ok:
            assert not errs, f"{name} at P={p} ({mode}): {sorted(set(e[0] for e in errs))}"
            dut._log.info(f"I2C {mode} mode: {name} at P={p}, SCL {khz:.0f} kHz, all timing minimums met")
        else:
            assert errs, f"{name} at P={p} unexpectedly meets {mode} mode"
            dut._log.info(f"control: {name} at P={p} fails {mode} mode as expected: {sorted(set(e[0] for e in errs))}")


@cocotb.test()
async def test_concurrent_protocols(dut):
    """Two unrelated protocols at once (the host pushes the SPI bytes and reads each UART byte): core 0 runs an SPI controller in
    mode 3 (CS, SCK, MOSI on uio[2:0]) while core 1 receives UART at 115200 baud on uio[4]. Each is
    decoded independently and must be unaffected by the other."""
    h = await start(dut)
    await load(h, 0, "spi_tx_m3_dsl", p=160, out_init=0b110, pinmode=0b010101)   # ~3000 cycles per byte
    await load(h, 1, "uart_rx_std_dsl", p=2, out_init=0, pinmode=0, inmap01=0x10 | (UIO | 4))
    await h.wreg(IRQ_EN, 0x20)                                  # IRQ <- core 1 RX_VALID
    dut.uio_in.value = 1 << 4
    mon = SpiModeMonitor(dut, 3)
    await run(h, 0)
    await run(h, 1)
    spi_data, uart_data, got, spi_done = [0xC3, 0x5A, 0x0F], [0x41, 0x7E, 0x99], [], []
    await h.xfer([0x30] + spi_data)                             # SPI bytes go out while UART frames arrive
    t = CLK_HZ / 115200
    for b in uart_data:
        for lvl in uart_frames([b], t, gap_bits=1):
            await FallingEdge(dut.clk)
            dut.uio_in.value = lvl << 4
        for _ in range(int(t)):
            if bit(dut.uo_out, 6):
                break
            await FallingEdge(dut.clk)
        got.append((await h.xfer([0x51, 0]))[1] if bit(dut.uo_out, 6) else None)
        spi_done.append(len(mon.frames))
    await h.cycles(8000)
    assert spi_done[0] < len(spi_data) and spi_done[-1] > 0, f"SPI frames done at each UART byte: {spi_done} (no overlap)"
    assert got == uart_data, f"UART on core 1 received {got}"
    assert [b for f in mon.frames for b in f] == spi_data and not mon.errors, f"SPI on core 0: {mon.frames} {mon.errors}"
    dut._log.info(f"concurrent: SPI frames finished when each UART byte arrived: {spi_done}")


TGT_INMAP01 = (UIO | 5) << 4 | (UIO | 4)                         # core 1: IN0 = SDA (uio[4]), IN1 = SCL (uio[5])
TGT_INMAP23 = (UIO | 4) << 4 | 0x2                               # IN3 = SDA again, so a state can read SCL and SDA


class I2cController:
    """An I2C controller written from the I2C specification, on an open-drain bus with pull-ups:
    SDA = uio[4], SCL = uio[5], wired-AND with the chip (which pulls SDA low by enabling uio_oe[4]).
    SDA changes only while SCL is low, except for START and STOP. Timing in cycles: SCL low 70, high
    40 (about 450 kHz at 50 MHz). Logs every cycle in which the chip pulls SDA low outside an ACK
    clock."""
    LOW, HIGH = 70, 40

    def __init__(self, dut):
        self.dut, self.sda, self.scl, self.stray = dut, 1, 1, 0
        self.in_ack = False
        self.task = cocotb.start_soon(self._drive())

    def bus_sda(self):
        return self.sda & (0 if int(self.dut.uio_oe.value) >> 4 & 1 else 1)

    async def _drive(self):
        while True:
            await FallingEdge(self.dut.clk)
            if int(self.dut.uio_oe.value) >> 4 & 1 and not self.in_ack:
                self.stray += 1
            self.dut.uio_in.value = self.bus_sda() << 4 | self.scl << 5

    async def wait(self, n):
        for _ in range(n):
            await FallingEdge(self.dut.clk)

    async def start(self):                                    # SCL high: SDA falls, then SCL falls
        self.sda, self.scl = 1, 1
        await self.wait(self.HIGH)
        self.sda = 0
        await self.wait(self.HIGH)
        self.scl = 0
        await self.wait(self.LOW // 2)

    async def stop(self):                                     # SCL low, SDA low; SCL rises; SDA rises
        self.sda = 0
        await self.wait(self.LOW // 2)
        self.scl = 1
        await self.wait(self.HIGH)
        self.sda = 1
        await self.wait(self.HIGH * 2)

    async def byte(self, b):
        """Send 8 bits MSB first, then release SDA for the ACK clock; returns True for ACK."""
        for i in range(7, -1, -1):
            self.sda = b >> i & 1
            await self.wait(self.LOW // 2)
            self.scl = 1
            await self.wait(self.HIGH)
            self.scl = 0
            self.in_ack = i == 0                               # the target may pull SDA once SCL falls after bit 8
            await self.wait(self.LOW // 2)
        self.sda = 1
        await self.wait(self.LOW // 2)
        self.scl = 1
        await self.wait(self.HIGH // 2)
        acked = self.bus_sda() == 0                            # sample in the middle of the high phase
        await self.wait(self.HIGH - self.HIGH // 2)
        self.scl = 0
        await self.wait(4)                                     # the target releases SDA just after SCL falls
        self.in_ack = False
        await self.wait(self.LOW // 2 - 4)
        return acked


async def scr_reader(h, dut, core, out):
    """Host side: read SCR whenever the IRQ pin (RX_VALID) rises."""
    while True:
        await FallingEdge(dut.clk)
        if bit(dut.uo_out, 6):
            out.append((await h.xfer([0x50 | core, 0]))[1])


@cocotb.test()
async def test_compiled_i2c_target(dut):
    """i2c_tgt_dsl (25 states) on core 1 at address 0x2A, driven by an I2C controller written from the
    specification: a 3-byte write is ACKed and every byte saved; a write to another address, and a read
    request to ours, get no ACK and save nothing; a repeated START between two writes is followed; the
    chip pulls SDA only during ACK clocks."""
    h = await start(dut)
    await load(h, 1, "i2c_tgt_dsl", p=1, out_init=0b1, pinmode=0b10, inmap01=TGT_INMAP01, inmap23=TGT_INMAP23)
    await h.wreg(IRQ_EN, 0x20)                                  # IRQ <- core 1 RX_VALID
    ctl = I2cController(dut)
    got = []
    cocotb.start_soon(scr_reader(h, dut, 1, got))
    await run(h, 1)
    await ctl.wait(20)

    await ctl.start()
    acks = [await ctl.byte(0x2A << 1)] + [await ctl.byte(b) for b in (0x11, 0x22, 0x33)]
    await ctl.stop()
    await ctl.wait(400)
    assert acks == [True] * 4 and got == [0x11, 0x22, 0x33], f"write: acks {acks}, saved {got}"

    for first in (0x2B << 1, 0x2A << 1 | 1):                   # another address; a read request to ours
        got.clear()
        await ctl.start()
        ack = await ctl.byte(first)
        await ctl.byte(0x77)
        await ctl.stop()
        await ctl.wait(400)
        assert not ack and got == [], f"{first:#04x}: ack {ack}, saved {got}"

    got.clear()
    await ctl.start()
    acks = [await ctl.byte(0x2A << 1), await ctl.byte(0x44)]
    await ctl.start()                                          # repeated START, no STOP before it
    acks += [await ctl.byte(0x2A << 1), await ctl.byte(0x55), await ctl.byte(0x66)]
    await ctl.stop()
    await ctl.wait(400)
    assert acks == [True] * 5 and got == [0x44, 0x55, 0x66], f"repeated START: acks {acks}, saved {got}"
    assert ctl.stray == 0, f"chip pulled SDA outside an ACK clock for {ctl.stray} cycles"
    assert not (await status(h, 1)) & 0x08, "RX_OVR"
    dut._log.info("I2C target: write ACKed and saved; wrong address and read request NACKed; repeated START followed")


@cocotb.test()
async def test_i2c_controller_to_target_on_chip(dut):
    """Both roles on one chip: core 0 runs the I2C controller (i2c_wr_dsl) and core 1 the target
    (i2c_tgt_dsl, address 0x2A), wired to one open-drain bus (uio[0]/uio[4] SDA, uio[1]/uio[5] SCL).
    Bytes written by core 0 are ACKed and saved by core 1; a write to another address is NACKed and
    core 0 reaches DONE either way."""
    h = await start(dut)
    await load(h, 0, "i2c_wr_dsl", p=1, out_init=0b11, pinmode=0b1010, inmap01=(UIO | 1) << 4 | (UIO | 0),
               done_state=PROGS["i2c_wr_dsl"]["names"].index("DONE"))
    await load(h, 1, "i2c_tgt_dsl", p=1, out_init=0b1, pinmode=0b10, inmap01=TGT_INMAP01, inmap23=TGT_INMAP23)
    await h.wreg(IRQ_EN, 0x20)

    async def bus():
        while True:
            await FallingEdge(dut.clk)
            oe = int(dut.uio_oe.value)
            sda = 0 if (oe & 1 or oe >> 4 & 1) else 1            # wired-AND with pull-ups
            scl = 0 if oe & 2 else 1
            dut.uio_in.value = sda | scl << 1 | sda << 4 | scl << 5
    cocotb.start_soon(bus())
    got = []
    await run(h, 1)
    for addr, payload, saved in ((0x2A, [0xDE, 0xAD, 0xBE, 0xEF], [0xDE, 0xAD, 0xBE, 0xEF]), (0x2B, [0x12], [])):
        got.clear()
        queue = [addr << 1] + payload
        await run(h, 0)
        await h.xfer([0x30] + queue[:3])
        queue = queue[3:]
        for _ in range(400):                                    # one coroutine owns the host port
            if bit(dut.uo_out, 6):
                got.append((await h.xfer([0x51, 0]))[1])        # core 1 RX_VALID: READ_SCR
            st = await status(h, 0)
            if st & 0x02:
                break
            if queue and (st >> 6) < 3:
                await h.xfer([0x30, queue.pop(0)])
        assert st & 0x02, f"core 0 never reached DONE writing to {addr:#x}"
        await h.cycles(300)
        if bit(dut.uo_out, 6):
            got.append((await h.xfer([0x51, 0]))[1])
        assert got == saved, f"core 1 saved {got} for a write to {addr:#x}"
    dut._log.info("I2C on one chip: core 0 controller -> core 1 target, write ACKed and saved, other address NACKed")
