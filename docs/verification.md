# Verification approach

The design is checked at six levels, each by something written independently of what it checks. Every
level below runs in CI on each push; the commands are given so anyone can rerun them with open-source tools.

| Level | What is checked | Where | Runs in CI |
|---|---|---|---|
| 1. Golden model | An OCaml model of one core, bit-exact against traces from an earlier Python model | `model/main.ml` | `model` workflow |
| 2. Protocol behaviour | Programs on the model, decoded by independent protocol references (UART, SPI, I2C, Nano-Tick) | `model/main.ml`, `model/compile_test.ml` | `model` workflow |
| 3. Compiler | Static checks reject bad programs; good programs compile and decode correctly | `model/compile_test.ml` | `model` workflow |
| 4. RTL and gate level | cocotb tests drive the real top level through the host SPI port, including every compiled program | `test/test_pfst.py`, `test/test_programs.py`, `test/test_ethernet.py`, `test/test_mii.py` | `test` and `gds` (`gl_test`) workflows |
| 5. Physical signoff | Tiny Tapeout flow: STA, KLayout DRC, LVS, precheck | `.github/workflows/gds.yaml` | `gds` workflow |
| 6. Formal proofs | SymbiYosys proofs of the core's timing, FIFO, flags and reset behaviour, of pin safety, and of the comparator and pin pass-through, for every program | `formal/` | `formal` workflow |

## 1. Golden model: an independent second implementation

[`model/pfst.ml`](../model/pfst.ml) is an OCaml model of one PFST core, written separately from an earlier
Python model. The Python model is not in this repository; its outputs are, as vector files (`model/*.vec`:
a table and its configuration, and for UART and SPI the Python run as well). For UART TX and SPI TX the OCaml core
must reproduce the Python pin trace **bit for bit**; for UART RX (including an early-sampling case) it must save the
same bytes in the same cycles from the same input. The I2C and Nano-Tick vectors hold only the Python-built tables,
which the protocol references below then check. Two implementations agreeing exactly is strong evidence both read
the specification the same way.

## 2. Independent protocol references

A matching trace only shows the two models agree. To show the output is actually the protocol,
[`model/refs.ml`](../model/refs.ml), [`model/i2c_env.ml`](../model/i2c_env.ml) and
[`model/nanotick_env.ml`](../model/nanotick_env.ml) decode the waveforms with references written from the
protocol specs, not from either model:

- **UART:** an ideal decoder that samples at exact bit centres and reports the worst edge-timing error.
- **SPI:** a mode 0 decoder.
- **I2C:** a reactive open-drain target that ACKs (it can also stretch the clock, but the suite runs it with
  stretching off) and a fast-mode timing checker that flags any setup, hold or bus-free violation.
- **Nano-Tick:** a randomized price stream, the comparator's `VALID` and `CMP` behaviour from
  [architecture.md](architecture.md#linking-the-cores-the-comparator),
  and an SPI decode of the orders, compared with the trades the stream should cause.

## 3. Compiler: correct by construction where possible

[`model/compile_test.ml`](../model/compile_test.ml) compiles the example programs, runs many of them on the
golden model and decodes the result with the references above, checks the state counts of several, and for the
half-duplex UART that there are **zero cycles of bus contention** on the shared wire. The I2C target, JTAG, SWD,
the standard-rate UART and I2C variants, SPI modes 1 to 3 and `mii_txen_dsl` are compiled here and tested on the
chip RTL only (section 4).

Static checks are tested with programs that must be **rejected**, each for the right reason: an
unreachable state, a single-state and a two-state deadlock trap, a transition to an undeclared state, a duplicate
state, an undeclared start state, a terminal that is not a state, out-of-range `wait`, `out`, `osel` and `dir`
fields, three inputs on one state, two inputs that need the same slot, 65 states, and a real trap hidden beside a
legitimate terminal. One more test documents a known limit: the compiler trusts a programmer's `terminals`
declaration and cannot tell if it is wrong. The deadlock check has a second limit: it is structural, treating
internal flags as free inputs ([toolchain.md](toolchain.md#what-the-compiler-checks)).

## Negative controls: proving the tests can fail

A test that cannot fail proves nothing. [`model/main.ml`](../model/main.ml) deliberately breaks things and
requires the checks to catch them:

- one corrupted `wait` bit in the UART RX table
- a `LOAD` turned into `HOLD` in the UART TX table
- the comparator not gated by `VALID` (must trade at reset)
- a wrong reset select with a slow host (must lose sync), with a control: the right reset select must decode the byte
- the I2C bus-free time after STOP set to zero (must trip the timing checker)

Two more tests pin down RESTART, as the RTL does it: it clears the model's receive log but keeps `SCR`, and it
zeroes the TX data register, so a `LOAD` from the FIFO emptied by RESTART gives 0 (this test fails on the earlier
model, which kept the last byte pushed).

## 4. RTL and gate level

[`test/test_pfst.py`](../test/test_pfst.py) drives the real top level (`tt_um_tickertape_pfst`, with the
IHP SRAM simulation models) only through its pins, as a host on the demo board would:

| Test | Checks |
|---|---|
| `test_registers` | Reset value of every core 0 register, then write and read back with auto-increment |
| `test_table` | `WRITE_TABLE` and `READ_TABLE` through core 1's SRAM across word and row boundaries, including past row 255 |
| `test_uart_tx` | Load a UART transmitter, push bytes, decode the frames from `uo_out[4]`, check the FIFO is empty with no overflow |
| `test_passthrough` | UOMAP forwarding: direct (same cycle) and synchronized |
| `test_row_controlled_pins` | PINMODE 3: the row's `dir` bits decide which pins drive; all pins released while stopped |

### Every compiled program, on the chip

[`test/test_programs.py`](../test/test_programs.py) loads each program the OCaml compiler produces onto
the chip through the host SPI port, as the demo board would, and checks the protocol on the pins with a
decoder written in the test:

| Test | Program | Checks |
|---|---|---|
| `test_compiled_uart_tx` | `uart_tx_dsl` | Pushed bytes appear as 8N1 frames |
| `test_compiled_uart_rx` | `uart_rx_dsl` | Frames at -1%, 0 and +1% baud error are received; each read back with `READ_SCR` via the IRQ pin; no overrun |
| `test_compiled_spi_tx` | `spi_tx_dsl` | Mode 0 frames decoded from CS, SCK and MOSI |
| `test_compiled_spi_modes` | `spi_tx_dsl`, `spi_tx_m1..3_dsl` | Each mode decoded by a monitor that knows only its CPOL and CPHA: SCK at its idle level while CS is high, no edge as CS falls, 16 edges per byte with CS low, MOSI stable at every sampling edge |
| `test_compiled_uart_baud_rates` | `uart_tx_std_dsl`, `uart_rx_std_dsl` | TX at 230400, 115200 and 9600 baud decoded in real time (ns, not cycles); RX at 115200 and 9600 baud at -1.5%, 0 and +1.5% rate error |
| `test_compiled_i2c_speeds` | `i2c_wr_dsl`, `i2c_wr_std_dsl` | Fast mode at `P` = 1 (388 kHz measured) and standard mode at `P` = 4 (99 kHz): the bus trace meets the I2C specification's minimums for its mode: t_LOW, t_HIGH, SCL period, START hold, STOP setup and data setup, with SDA changing only while SCL is low outside START and STOP. Bus-free time is not checked here (each program makes one transaction and stops; the gap to the next is the host's), nor repeated-START setup (none is sent); the fast-mode table at `P` = 4 must fail the standard-mode check, and does (START hold and STOP setup) |
| `test_compiled_i2c_target` | `i2c_tgt_dsl` | Against an I2C controller written from the specification: a 3-byte write is ACKed and every byte saved; a write to another address and a read request to ours get no ACK and save nothing; a repeated START between two writes is followed; the chip pulls SDA only during ACK clocks |
| `test_i2c_controller_to_target_on_chip` | `i2c_wr_dsl` + `i2c_tgt_dsl` | Both I2C roles on one chip, one shared open-drain bus: core 0's controller writes 4 bytes that core 1's target ACKs and saves; a write to another address saves nothing and core 0 still reaches `DONE` (the NACK is inferred from that, not sampled on the bus) |
| `test_concurrent_protocols` | `spi_tx_m3_dsl` + `uart_rx_std_dsl` | Two unrelated protocols at once: core 0 sends SPI mode 3 while core 1 receives UART at 115200 baud; the transfers overlap and both decode correctly (the host pushes the SPI bytes and reads each UART byte) |
| `test_compiled_i2c_write` | `i2c_wr_dsl` | Open drain with a reactive target: 6 bytes written and ACKed, then a wrong address is NACKed; DONE reached each time; exactly one START and STOP per transaction |
| `test_compiled_nanotick` | `uart_rx_dsl` + `nt_trader_dsl` | **Both cores, no host in the decision:** core 0 receives prices, the comparator fires below `THRESH`, core 1 sends exactly one 3-byte SPI order per downward crossing. The host only refills the 3 order bytes after each order |
| `test_compiled_half_duplex` | `hd_uart_dsl` | One wire in PINMODE 3: request out, reply in, **zero cycles where both ends drive** |
| `test_compiled_ps2_rx` | `ps2_rx_dsl` | A new protocol: PS/2 frames received; a parity error and a stop-bit error each save nothing and raise `FLAG`; the receiver stays in sync afterwards |
| `test_compiled_jtag_idcode` | `jtag_idcode_dsl` | A debug port: against a TAP model written from IEEE 1149.1 (TMS and TDI sampled on TCK rising, TDO changed on falling), three IDCODEs are read from three starting TAP states (Shift-IR, Pause-DR, Test-Logic-Reset): exactly 32 DR shifts, TDI held high, the TAP back in Run-Test/Idle, `DONE` set, no `RX_OVR` |
| `test_compiled_swd_read` | `swd_read_dsl` | Against an SW-DP model written from ARM ADIv5 (ACK driven just after the turnaround clock, as ARM's CMSIS-DAP host expects): DPIDR and CTRL/STAT read with correct parity; a target answering WAIT and a missing target each give `FLAG`, no saved byte and `DONE`; zero cycles where both ends drive SWDIO |
| `test_compiled_spi_target` | `spi_tgt_dsl` | The other side of SPI: an independent mode 0 master gets the pushed TX bytes back on MISO and each MOSI byte is saved (READ_SCR), at SCK periods from 80 down to 12 chip cycles; MISO is released (`uio_oe` low) while CS is high; a 3-byte frame returns all three bytes |

[`test/test_ethernet.py`](../test/test_ethernet.py) adds four tests of the 10BASE-T programs at a 40 MHz clock
(link test pulses, a Manchester frame, the frame-start detector under jitter with the line passed through, and
eleven planted bugs that the checkers must catch). Its results, including where the detector fails, are in
[ethernet.md](ethernet.md). [`test/test_mii.py`](../test/test_mii.py) adds four more: the chip sends complete Ethernet
frames over MII to a model of a PHY chip, which checks them against frames built independently in the test.

The tables come from `test/compiled_tables.json`, a snapshot of the compiler output.
`model/run_tests.sh` fails if the snapshot differs from what the compiler produces, so the RTL tests
cannot silently run stale tables.

**The tests were themselves checked by breaking tables on purpose.** Each row below is a deliberately broken
program; the test must fail on it, and does:

| Program | Planted bug | Result |
|---|---|---|
| I2C controller | Stops after the first byte | Fails |
| Nano-Tick trader | Re-arms without waiting for the price to recover | 23 orders instead of 3 |
| PS/2 receiver | Accepts any parity bit | Fails |
| SPI target | No pre-shift | Answers one bit late: 0x52 for 0xA5 |
| JTAG host | TMS left low at bit 31 | 33 DR shifts |
| JTAG host | Wrong TMS during navigation | IDCODE read as 0 |
| JTAG host | One bit of the last byte not sampled | 0x47A00477 read for 0x4BA00477 |
| SPI controller | No setup row in CPHA 1 | An SCK edge as CS falls |
| SPI controller | Mode 1 clocked as mode 0 | Nothing decoded |
| UART receiver | Samples at bit edges instead of centres | Fails at -1.5% rate error |
| I2C target | Accepts any address | A write to 0x2B is ACKed |
| I2C target | Data bytes not ACKed | Fails |
| I2C target | STOP missed after a write | Fails |
| SWD host | Drives SWDIO during the turnaround | 79 contention cycles |
| SWD host | Request sent MSB first | Fails |
| SWD host | Wrong ACK pattern expected | Fails |
| SWD host | 45-clock line reset (too short) | Fails: the target ignores the request |

Two more broken SWD hosts never reach a test: they leave states unreachable, so the compiler rejects them.

Three changes turned out **not** to be bugs and are recorded as equivalent, not counted as caught: sampling TDO
before TCK's rising edge instead of after the falling edge (at this speed TDO is stable for the whole bit),
removing only the I2C target's low-phase address check (the high-phase state still rejects a mismatched bit, as a
false START or STOP), and not pulling SDA in the target's one-cycle save row (the ACK row right after pulls it).

The tests also found **real bugs** in first drafts:

- The mode-aware SPI monitor found that the original mode 0 controller raised CS in the same cycle as SCK's last
  edge, so a target got no CS hold time; `spi_tx_dsl` now has a tail row.
- The SWD test found that, on a failed ACK, the first draft took the line back while the target was still driving
  its ACK (321 contention cycles); the abort path now clocks, released, until the target has let go.

The `gds` workflow runs these tests against the **gate-level netlist** after place and route (`gl_test`),
which catches synthesis and tool errors as well as RTL bugs. At gate level the Ethernet tests use fewer frames, and
the two planted-bug tests are skipped: they test the checkers, not the netlist.

## 5. Physical signoff

The Tiny Tapeout flow (LibreLane on IHP CMOS5L) runs static timing at three corners, KLayout DRC, LVS and
the Tiny Tapeout precheck. A collector workflow publishes the timing, DRC and LVS reports for every commit
to a `results-<sha>-<run>` branch, so results can be compared across runs. Current numbers are in the
[README](../README.md#signoff-status).

## 6. Formal proofs

Simulation checks the programs we wrote. [`formal/`](../formal/README.md) proves properties of the RTL for
**every possible program**: the SRAM contents are a free input to the proofs, so a property holds whatever
table is loaded. The tool is SymbiYosys (Yosys with the cvc5 solver); the properties are plain SystemVerilog,
pasted into a copy of the RTL so that `src/` is never modified.

Proved for the core, for every prescaler `P` and every `wait`:

- **Every row lasts exactly P x (1 + wait) cycles.** The end of a row fires in the last cycle of the
  (1 + wait)-th period of `P` cycles and in no other cycle, so the timer cannot underflow or overrun.
- The next row is read in the last cycle and takes effect in the next one: no gap, no overhead.
- The TX FIFO matches a 3-byte queue model for every push and pop sequence, with the overflow flag set by a
  push into a full FIFO and nothing else.
- `SAVE`, `RX_OVR`, RESTART keeping `SCR` ([architecture.md](architecture.md#host-interface)), sticky `DONE` and `FLAG`, and the start state
  after reset, RESTART or stop.
- The table SRAM is never written while the core runs.

Proved at chip level: an open-drain pin never drives high, an input pin is never driven, a stopped core has
released its row-controlled pins, and no bidirectional pin is driven out of reset. Also at chip level, with the expected
values computed independently of the RTL (C1 to C4 in the [formal README](../formal/README.md)): the comparator `CMP`
is `VALID[0]` AND `SCR[0] < THRESH` from the previous cycle; a direct UOMAP pass-through follows its input pin in
the same cycle; a synchronized one shows the pin exactly two clock edges later; an unmapped output is held low.

The proofs are unbounded (k-induction); a bounded check from reset runs alongside, and for the core, cover points show
the interesting cases are reachable, so those properties are not vacuous. To show the proofs can fail, five bugs were
planted in copies of the RTL, one at a time (a prescaler off by one, a wait off by one, table writes while
running, the FIFO overflow flag removed, RESTART clearing `SCR`), and each is caught with a counterexample. Five more
were planted against the comparator and pass-through properties (`<=` instead of `<`, `VALID` ignored, one
synchronizer flop instead of two, direct mode ignored, the ui and uio banks swapped), each caught by its property.

The proofs assume `P` is not changed while a core runs; the RTL does not enforce this, and the host contract
is documented in [architecture.md](architecture.md#host-interface). They found one documentation error: a `LOAD`
from an empty FIFO returns the byte last loaded, not 0 (it is 0 only when the FIFO was emptied by reset or RESTART,
which zero the TX data register).

## Auditing the tests themselves

Planted bugs show that a check *can* fail; they do not show that every check in the suite *does* what it claims. So
on 29 December 2026 every file in the repository was read line by line against the RTL and the documentation,
looking for checks that pass whatever the design does and for things nothing checked. It found five such problems.
Each was fixed, and each fix was shown to fail on the fault it guards against before it was counted:

| Check | What was wrong | Now |
|---|---|---|
| Model: wrong reset select must lose sync | Its decoder used a bit period divided by `P`, so decoding failed with or without the bug, and a failed decode counted as a pass | Decodes in real cycles, and first requires the correct reset select to decode the byte (a control for the control) |
| Ethernet: link pulse 250 ns wide, and a burst of pulses | A 12 ms recording of a 16 ms pulse train always reports "only 1 pulse", so the assertion passed even for a correct table | Each bug must produce its own violation, and the correct tables, recorded the same way, must produce none |
| Stress: table writes while a core runs | Most random writes landed outside the running program, and the transmitter was not checked afterwards | Every write lands in the program, and the transmitter must still send correct frames; fails on an RTL that accepts the writes |
| Host: every board configuration loads | Not tested: the Nano-Tick board configuration set `P` = 256, which the 8-bit register stores as 0, so it could not load | A test loads every board configuration through the loader's read-back; it fails on the old value |
| Compiler: one must-reject control per static check | Six checks had no control (duplicate state, undeclared start or terminal, two inputs needing one slot, `out` and `osel` out of range) | Each now has one, rejected for the right reason |

It also found one check that never ran: the I2C bus-free time on the chip, because each program makes a single
transaction. That one is not fixed but stated: the I2C row above lists exactly the minimums the test checks. The
audit, with AI assistance, is recorded in [ai-use.md](ai-use.md).

## Known gaps

- The OCaml model has the `dir` register but not the pin modes that consume it, nor `DONE`, `FLAG`,
  `TX_OVR` or `OUT_INIT`.
- Cycle alignment between the model and the RTL's read-ahead is not cross-checked automatically.
- The formal proofs do not cover the datapath results (`SR`, `CNT`) beyond `SAVE` and the FIFO, address formation, the
  SPI protocol beyond its effect on pin safety, that `CMP` reaches core 1 and not core 0 (a static connection the Nano-Tick
  tests exercise), or the SRAM timing contract
  (see [formal/README.md](../formal/README.md#what-is-not-proved)).
- The compiler's reachability and deadlock checks are structural: a state that waits on an internal flag that can
  no longer change passes the compiler and is found only by running the program.
- I2C bus-free time between transactions and repeated-START setup are not checked on the chip (see the I2C row
  above); the golden model's I2C timing checker does check bus-free time.
- Nothing has run on hardware: the chip is not fabricated, and the host software's board adapter is tested only
  against a stub of the board SDK ([host/README.md](../host/README.md)).

## Running everything

```bash
cd test && make -B
```

```bash
cd model && ./run_tests.sh
```

```bash
formal/run.sh && formal/mutate.sh
```

```bash
cd host/tests && make pure && ./mutate.sh
```

The RTL tests need Icarus Verilog 12 and cocotb 2.0.1; the model needs `ocamlfind`; the proofs need Yosys, SymbiYosys
and the cvc5 solver (`formal/mutate.sh` also shows that each of ten planted RTL bugs makes a proof fail); the host
tests need Python and, for the simulation half, the same Icarus and cocotb. All are open source.
