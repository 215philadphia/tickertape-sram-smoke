# TickerTape-Out: programmable finite state transducer

A Tiny Tapeout project on the IHP CMOS5L flow (`tt-gds-action@ttihp27a`, the release the Tiny Tapeout IHP
template's main branch uses), **8x4 tiles** (Jane Street competition allocation), 50 MHz.

TickerTape-Out is a protocol emulator built from two programmable finite state transducers (PFSTs).
Each core is a table-driven state machine whose transition table lives in its own IHP
`RM_IHPSG13_1P_256x32_c2_bm_bist` SRAM macro, so UART, SPI and I2C are firmware tables, not hardware blocks.
A host loads tables and configuration over an SPI port.

**Designed and led by Jonathan Clark** (architecture, design decisions, verification standard and sign-off),
from a concept by David Cox. The implementation was built with AI agents working under his direction; what he
decided and how the work was checked are set out in [The author's role](#the-authors-role) and
[docs/ai-use.md](docs/ai-use.md).

## At a glance

**A protocol is data, not hardware.** Each core is a state machine whose whole program is one 256-word
table in SRAM: every row picks the next state from two input bits, sets four pins, waits an exact number of
cycles and does one datapath operation. New protocols are new tables, loaded after fabrication.

**Demonstrated on the chip RTL, every one from the same compiler** ([tests](test/test_programs.py), also run
at gate level after place and route):

| Program | States | What it shows |
|---|---|---|
| UART TX / RX | 2 / 4 | Standard rates from one table, set by the `P` register (230400 down to 4800 baud at 50 MHz; tested at 230400, 115200 and 9600); RX checked at ±1.5% rate error |
| SPI controller | 5 | **All four modes** from one generator (CPOL, CPHA), each checked by a decoder that knows only its mode |
| I2C write | 14 | Open drain, clock-stretch aware, ACK and NACK, against a reactive target; **standard (100 kHz) and fast (400 kHz) mode**, bus timing checked against the I2C specification's minimums |
| I2C target | 25 | **The other side of I2C:** address matched bit by bit, START, repeated START and STOP followed edge by edge, each byte ACKed and saved; other addresses and read requests get no ACK. Also run against the chip's own I2C controller on the other core, over one shared bus |
| Half-duplex UART | 6 | One wire: the program itself turns the line around each row (`dir` bits), zero contention cycles |
| SPI target | 19 | **The other side of SPI:** mode 0, MSB first, full duplex; MISO is released when CS is high (`dir` bits), tested down to a 12-cycle SCK period |
| PS/2 receiver | 39 | **A protocol the chip was not designed around**, with parity checked by carrying it in the state number |
| JTAG IDCODE reader | 39 | **A debug port:** from any TAP state, resets the target's TAP, walks to Shift-DR and reads its 32-bit IDCODE, checked against a TAP model written from IEEE 1149.1 |
| SWD read | 50 | **One bidirectional wire, turned around by the program:** line reset, any read request the host pushes, ACK checked in the program (WAIT, FAULT or no target raise FLAG), 32 data bits and parity; zero cycles with both ends driving, against an SW-DP model written from ARM ADIv5 |
| Nano-Tick trader | 4 + 9 | **Two cores, no host:** core 0 receives prices over UART, a comparator fires, core 1 sends an SPI order |
| Ethernet MAC transmitter (MII) | 20 to 46 + 1 | **A whole valid Ethernet frame** ([study](docs/ethernet.md)): an ARP request or UDP datagram compiled into the table and sent as MII nibbles to a standard PHY chip at 10 Mb/s, 50 MHz clock. Checked against a PHY model in RTL and gate-level simulation; no PHY hardware connected; transmit only |
| 10BASE-T link pulses | 4 + 2 | **The 10BASE-T line itself, in part**, at a 40 MHz clock: 100 ns pulses exactly 16 ms apart, core 0 timing core 1 through the comparator |
| 10BASE-T Manchester transmit | 4 + 24 | Preamble, SFD and up to 3 bytes at the true 10 Mb/s, every edge on the 50 ns grid. Not a full frame: the FIFO holds 3 bytes |
| 10BASE-T frame-start detector | 27 | Marks the end of the SFD while passing the line through; correct up to ±12.5 ns of edge jitter with 4 samples per bit |

**What the architecture makes possible:**

- **Exact timing for free:** a row lasts P x (1 + wait) cycles with no fetch or decode overhead, because the
  SRAM's output register *is* the state register and the next row is read during the current one.
- **Cores that react to each other:** core 0's last received byte feeds a comparator that core 1 branches on.
- **Bump in the wire:** any output can forward an input pin, directly or synchronized, while a core parses it.
- **Bus turnaround in the program:** pins in PINMODE 3 drive only in rows whose `dir` bits say so.

**Programs are checked before they run.** The [compiler](docs/toolchain.md) is a deep-embedded OCaml DSL: a
program is plain data, so the compiler walks every state and input combination and rejects unreachable
states, deadlock traps and out-of-range fields at compile time.

**Verified in layers** ([write-up](docs/verification.md)): formal proofs, for every program, that rows last
exactly P x (1 + wait) cycles and that the FIFO and pins behave ([formal/](formal/README.md)); an independent golden
model bit-exact against an earlier Python model; protocol references written from the specs; must-reject compiler
controls; deliberately broken tables that the tests must catch; and RTL plus gate-level tests on the chip itself.
Signoff on the Tiny Tapeout flow: timing met, DRC and LVS clean, precheck passes ([status](#signoff-status)).

**What it is for.** A reprogrammable tool for hardware debugging: emulate either side of a low-speed
protocol, or sit in the wire and parse a live line while passing it through. Its ideas (deterministic
table-driven parsing, host-free reaction between engines, compile-time checked state machines) are the
ones trading firms use at full scale in FPGAs, for example in hardware pre-trade risk checks
([applications](docs/applications.md)).

## Documentation

| Document | Contents |
|---|---|
| [Architecture and instruction set](docs/architecture.md) | Core, table word format, timing, comparator, pins, host commands, register map |
| [Toolchain and example programs](docs/toolchain.md) | The OCaml DSL and compiler, its static checks, the example programs, loading a program |
| [10 Mbit Ethernet study](docs/ethernet.md) | Real frames through a PHY chip over MII; three measured pieces of the 10BASE-T line driven directly; the exact limits; what a version 2 would need |
| [Verification approach](docs/verification.md) | Golden model, independent protocol references, negative controls, RTL and gate-level tests, signoff, known gaps |
| [Formal proofs](formal/README.md) | What is proved for every program, the assumptions, what is not proved, and how to rerun them |
| [Applications](docs/applications.md) | What the chip is for (hardware debugging), and where its ideas apply in trading hardware |
| [Gate 0](docs/gate0.md) | The smoke test that proved the SRAM macro on this flow before the design was written, with its signoff results |
| [Design evolution](docs/design-evolution.md) | From the original pitch to the built design: what changed and why |
| [Host software](host/README.md) | Loading programs from the Tiny Tapeout demo board: driver, loader, examples, what is and is not verified |
| [Use of AI tools](docs/ai-use.md) | What AI tools were used for and how their output was checked |
| [Datasheet text](docs/info.md) | Tiny Tapeout datasheet: how it works, how to test, external hardware |

The pinout is in [`info.yaml`](info.yaml).

## How it works (summary)

- Every table row sets the next state, four output pins, a wait time, a direction field (spec v1.1) and one
  datapath operation (hold, shift, load from a 3-byte TX FIFO, save to a scratch register).
- The next row address is the current state plus two input bits chosen per row. Every row lasts exactly
  P x (1 + wait) clock cycles; the SRAM output is read one cycle ahead, in the last cycle of the current row.
- Core 0's saved byte feeds a comparator that core 1 can branch on, so the cores react to each other without the host.
- Any of `uo_out[5:0]` can forward an input pin (direct or through a 2-flop synchronizer) while a core parses it,
  and PINMODE 3 pins drive only in rows whose `dir` bits say so, for half-duplex buses.

## Pins

| Pins | Function |
|---|---|
| `ui_in[4]`, `ui_in[5]`, `ui_in[6]`, `uo_out[7]` | Host SPI: SCK, MOSI, CS_n, MISO (mode 0, SCK at or below 4 MHz) |
| `ui_in[3:0]`, `ui_in[7]` | Input sources selectable by INMAP |
| `uo_out[5:0]` | UOMAP mirrors of core outputs or pass-through inputs |
| `uo_out[6]` | IRQ |
| `uio[3:0]` / `uio[7:4]` | Protocol pins of core 0 / core 1 |

## Repository layout

| Path | Contents |
|---|---|
| `src/` | RTL: `tt_um_tickertape_pfst.v` (top, two SRAM macros), `pfst_chip.v`, `pfst_core_sram.v`; flow config `config.json`, `pdn_cfg.tcl` |
| `tools/` | `sdf_paths.py`: the timing-path tracer used to measure Gate 0's SRAM loop |
| `macro/` | IHP 256x32 SRAM macro LEF |
| `librelane_plugin_sram_pdn.py`, `odb_sram_stripes.py` | Macro power hookup for the LibreLane flow |
| `test/` | cocotb tests: chip features (`test_pfst.py`), every compiled program on the chip (`test_programs.py`) the Ethernet MAC transmitter over MII (`test_mii.py`) and the 10BASE-T programs at 40 MHz (`test_ethernet.py`), with the IHP SRAM simulation models in `test/models` |
| `study/` | Version-2 Ethernet transmit sketch for an area estimate. A study, not part of the chip |
| `model/` | OCaml golden model and PFST compiler, see [`model/README.md`](model/README.md) |
| `host/` | Demo-board host software (MicroPython): loader, examples and simulation tests, see [`host/README.md`](host/README.md) |
| `docs/` | Datasheet text (`info.md`) and the documents listed above |
| `.github/workflows/` | CI: `gds` (Tiny Tapeout flow, precheck, gate-level test), `test`, `model`, `formal`, `host`, `fpga`, `docs`, and `collect-results`, which publishes each commit's reports to a `results-<sha>-<run>` branch |

## Running the tests

RTL testbench (needs Icarus Verilog 12 and cocotb 2.0.1):

```bash
cd test && make -B
```

29/29 pass (about 7 minutes). `test_pfst.py` covers the chip's features: registers, table write/read through the SRAM macro,
a UART transmitter, UOMAP pass-through and PINMODE 3 row-controlled pins. `test_programs.py` runs every
program the OCaml compiler produces on the chip and decodes the pins: UART TX, UART RX at ±1% baud error,
SPI TX, I2C write against a reactive target, the two-core Nano-Tick trader, half-duplex UART on one wire,
a PS/2 receiver with parity checking, an SPI target answering a master, a JTAG host reading a target's IDCODE, an SWD host reading debug-port registers on one turned-around wire, SPI in all four modes, UART at standard baud rates, I2C in standard and fast mode with the bus timing checked against the I2C specification, an I2C target (also driven by the chip's own I2C controller on the other core), and two unrelated protocols running at once on the two cores. `test_ethernet.py` runs the 10BASE-T
programs with a 40 MHz clock: link test pulses, a Manchester frame, the frame-start detector under jitter, and
eleven planted bugs that its checkers must catch. `test_mii.py` sends complete Ethernet frames as MII nibbles to a
model of a PHY chip and checks every field, the frame check sequence and the signal timing
([docs/ethernet.md](docs/ethernet.md)).

Gate-level: after hardening, copy the netlist to `test/gate_level_netlist.v` and run `make -B GATES=yes`. More in
[`test/README.md`](test/README.md).

OCaml golden model and compiler (needs `ocamlfind`):

```bash
cd model && ./run_tests.sh
```

All checks pass: cross-checks against Python reference vectors, I2C and Nano-Tick system tests, compiler
static checks and must-reject controls; it also exports the twenty-five compiled programs to `compiled_tables.json`.

Formal proofs (needs `yosys`, `cvc5` and SymbiYosys; see [`formal/README.md`](formal/README.md)):

```bash
formal/run.sh
```

The proofs cover the core's exact row timing, the TX FIFO, flags and reset behaviour, and pin safety, for every
program; the whole suite takes about a minute.

## Signoff status

From [gds run #102](https://github.com/215philadphia/tickertape-sram-smoke/actions/runs/48999160952) on commit
`a9e25b4`, the first run on Tiny Tapeout's `ttihp27a` release (LibreLane 3.1.0rc1); reports are on the
`results-a9e25b4-49002395966` branch published by the collector. The RTL is unchanged from the earlier signoff runs.
Later commits change only documentation, programs and tests, not the RTL or the flow configuration.

| Check | Result |
|---|---|
| `gds` job | Pass. Die 1724.16 x 710.64 um (8x4), core area 1.208 mm², utilization 15.7% (standard cells 8.2%) |
| Setup | Met at every corner. Worst slack 9.58 ns (register to register), which bounds the `A_DOUT -> A_ADDR` loop |
| Hold | Met. Worst slack 0.088 ns |
| KLayout DRC | Clean (precheck: SG13CMOS5L DRC, pin labels, zero area) |
| LVS | Clean (0 errors) |
| Antenna, routing DRC | 0, 0 |
| IR drop | The IR-drop step runs without errors: worst drop 0.16 mV at 2.6 mW total power (typical corner) |
| `precheck` job | Pass |
| `gl_test` job | Pass: 29 tests, 27 passed, 2 skipped (the two planted-bug tests check the checkers, not the netlist), 0 failed. Counted on [run #116](https://github.com/215philadphia/tickertape-sram-smoke/actions/runs/49027719391), the same layout with every test since added; run #102 ran the 21 tests that existed then |

**Why the SRAM LEF the flow uses has 32 fewer obstructions.** The IHP LEF for
`RM_IHPSG13_1P_256x32_c2_bm_bist` declares, in every supply column, a Metal4 obstruction at y = 39.085 to
45.205 um, between the `VDD!` segment (ending at 38.825) and the `VDDARRAY!` segment (starting at 45.465). Our power
stripes run over each supply column and so cross that band. From LibreLane 3.1.0.dev6, the IR-drop step checks power
shapes against macro obstructions, reported each crossing as a short (`PSM-0043`) and failed the flow
([run #101](https://github.com/215philadphia/tickertape-sram-smoke/actions/runs/48981694337)). We measured the
macro's GDS (IHP-Open-PDK `e73adb4`; the CMOS5L SRAM directory links to the SG13G2 one): **0 um² of Metal4 in all 32
of those rectangles.** At the column the flow flagged, the GDS has `VDD!` metal up to 38.825 um and nothing until
`VDDARRAY!` at 45.465 um. So the obstruction stands in for empty space, and the flow now reads a copy of the LEF
without exactly those 32 rectangles (`src/RM_IHPSG13_1P_256x32_c2_bm_bist_flow.lef`, written by
[`tools/trim_sram_lef.py`](tools/trim_sram_lef.py), which refuses to run if it does not find exactly 32). Pins, size and
every other obstruction are unchanged, and precheck, DRC and LVS run on the real GDS. The stripe crossing connects
`VDD!` to `VDDARRAY!`, which are both `VPWR` in this design. The approach follows
[kdp1965/ihp-um-janestreet-prism](https://github.com/kdp1965/ihp-um-janestreet-prism) (Apache-2.0), which met the
same check.

Accepted results:

- **Electrical rule violations** in post-route STA: 0 max-capacitance, 8 max-slew and 5 max-fanout. The slew
  violators are SRAM control and write-data inputs (`A_MEN`, `A_WEN`, `A_DIN[2]`, `A_DIN[3]`), worst `sram1/A_MEN` at
  0.968 ns against 0.595 ns at the slow corner; the fanout violators are the clock root buffer
  `clkbuf_0_clk_regs` (16 against 8) and four logic buffers at 9 against 8. They do not fail the flow and timing is met with margin; clearing them is
  optional under the competition's signoff rule. On the earlier `ihp-cmos5l` flow (run #94) the same RTL gave 0/1/1;
  the change of release and the LEF change happened together, so which one moved these numbers is not known.
- `PSM-0069` power-grid errors are still reported once per supply net by the power-grid generator itself: it checks
  connectivity before our `ExtendPowerStripes` step joins the SRAM columns to the tile stripes. The later IR-drop step,
  which sees the finished grid, reports none.
- Magic's illegal-overlap check now reports 0 (the earlier flow reported 182, a false positive on the same Metal4
  obstruction). KLayout DRC is the physical signoff.

**Earlier flow work** (on the `ihp-cmos5l` flow, runs #73 to #94), kept because it explains the layout:

- **Why the macros are MX:** each SRAM's signal pins sit on its y=0 edge. At R0 that edge faced away from the TT I/O
  pins on the die's top edge, so nets wrapped around the macros. With both macros at R0 (run #73) the flow left 21
  max-cap, 11 max-slew and 3 max-fanout violations; flipping only `sram0` gave 2/19/1; flipping both (run #77) gave
  0/7/1 and halved the routed wirelength (490k to 263k um).
- **SRAM timing libraries per corner:** up to run #77 every corner loaded the typical SRAM library, because the `lib`
  keys in `src/config.json` were matched against corner names that all start with `nom_`. The keys are now `*_typ_*`,
  `*_fast_*` and `*_slow_*`, so the slow corner uses the slow SRAM library and the fast corner the fast one.
- **Second repair and routing pass** (`RUN_POST_GRT_DESIGN_REPAIR`): on that flow it took max-slew from 2 to 1 and
  hold slack from 0.059 to 0.069 ns (runs #82, #83). A 100 um maximum wire length for repair (run #20) failed the flow
  and was dropped.
- The last signoff on that flow was [gds run #94](https://github.com/215philadphia/tickertape-sram-smoke/actions/runs/48698369601)
  (commit `945fbc8`): setup 6.21 ns, hold 0.069 ns, DRC and LVS clean, 0/1/1 electrical violations; its IR-drop step
  could not check grid connectivity. Commit `99ce942` is the last one built that way.

If KLayout DRC ever reports `M3.f` at a macro edge, add a Metal3 `ROUTING_OBSTRUCTIONS` strip there.

## History

This repo started as Gate 0, a single-macro smoke test that checked whether a user SRAM of this size survives
GDS, precheck, LVS and gate-level test on the CMOS5L flow. It passed all five checks; the PFST design replaced
that test design. Results: [docs/gate0.md](docs/gate0.md).

## Credits and provenance

**Concept:** David Cox originated the idea behind TickerTape-Out: a programmable finite state transducer
used as a "bump-in-the-wire" protocol engine. See [design evolution](docs/design-evolution.md) for how the
concept became the built design.

**Design, implementation, development and engineering:** Jonathan Clark, as described below.

### The author's role

Jonathan Clark took TickerTape-Out from a one-page concept to a design that passes Tiny Tapeout sign-off, as
its architect and engineering lead. He worked the way a lead engineer works with a team: AI agents (mainly Claude,
with ChatGPT, Gemini and Grok used to critique each other's proposals) wrote most of the code and documents, and he
set the direction, made the design decisions, chose which results to accept, and decided what was merged. Changes
made with Claude Code went to him as pull requests. [docs/ai-use.md](docs/ai-use.md) lists that work change by change.

Decisions that shaped the design:

- **Prove the riskiest part first.** Before any protocol RTL existed, he had a test design take an IHP SRAM macro
  of this size through the whole Tiny Tapeout flow ([Gate 0](docs/gate0.md)). The two SRAM-backed cores were built
  only after it passed.
- **A pin-level transducer, not a byte transducer.** Of two competing specifications he chose the pin-level one
  (v0.3), where every table row drives the pins directly, over a byte-oriented encoding. That choice is what lets a core
  drive its pins with exact, per-row timing.
- **Row-controlled pin direction and a pass-through path,** added to the specification before hardening. The `dir`
  bits are what later made one-wire protocols possible with no hardware change: SWD's bus turnaround and the
  half-duplex UART both depend on them. The pass-through makes the chip a literal bump in the wire.
- **Two identical cores side by side** in the 8x4 allocation, each with its own SRAM, chosen over a stacked layout.
- **A verification bar, not just tests.** A result counted only when independent checks agreed: protocol references
  written from the specifications rather than from the design, formal proofs that hold for every possible table,
  and bugs planted on purpose to show the tests and proofs can fail ([verification.md](docs/verification.md)).
- **One change per flow run.** He had physical-design changes tried one at a time on branches and merged them only
  on measured results (the SRAM orientation, the repair pass, the move to Tiny Tapeout's `ttihp27a` release with a
  LEF change justified by measuring the macro's GDS).
- **Coverage aimed at the judging criteria.** Flexibility is judged first, so he pushed for protocols the chip was
  not designed around (PS/2, then JTAG and SWD after the RTL freeze, as tables only). After reading the competition
  FAQ he directed the work toward its standard settings: all four SPI modes, standard UART rates, I2C at 100 and
  400 kHz, both controller and target roles, and concurrent protocols.
- **A freeze with a written exception process,** so the design judges see is the one that was signed off.

Macro integration (PDN plugin, `odb_sram_stripes.py`, `pdn_cfg.tcl`, config keys)
is adapted from [WilliamZhang20/protocol-emulator](https://github.com/WilliamZhang20/protocol-emulator)
(Apache-2.0), which passed full TT cmos5l precheck with `RM_IHPSG13_1P_1024x8_c2_bm_bist`
([tt-support-tools PR #187](https://github.com/TinyTapeout/tt-support-tools/pull/187)).
That work in turn builds on [kdp1965/ihp-um-janestreet-prism](https://github.com/kdp1965/ihp-um-janestreet-prism).
SRAM models in `test/models` are from IHP-Open-PDK (Apache-2.0).
