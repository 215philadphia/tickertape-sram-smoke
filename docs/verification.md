# Verification approach

The design is checked at six levels, each by something written independently of what it checks. That rule
was the author's (Jonathan Clark's) standard for the project: a result was accepted only when an independent
check agreed, and the tests, compiler checks and proofs were shown to be able to fail ([negative controls](#negative-controls-proving-the-tests-can-fail)). Every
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
Python model. The Python model is not in this repository; its outputs are, as vector files
(`model/*.vec`: a table, its configuration and the expected pin trace). For UART TX, UART RX (including an
early-sampling case) and SPI TX, the OCaml core must reproduce the Python trace **bit for bit**. Two
implementations agreeing exactly is strong evidence both read the spec the same way.

## 2. Independent protocol references

A matching trace only shows the two models agree. To show the output is actually the protocol,
[`model/refs.ml`](../model/refs.ml), [`model/i2c_env.ml`](../model/i2c_env.ml) and
[`model/nanotick_env.ml`](../model/nanotick_env.ml) decode the waveforms with references written from the
protocol specs, not from either model:

- **UART:** an ideal decoder that samples at exact bit centres and reports the worst edge-timing error.
- **SPI:** a mode 0 decoder.
- **I2C:** a reactive open-drain target (it ACKs, can stretch the clock and can be slow) and a fast-mode
  timing checker that flags any setup, hold or bus-free violation.
- **Nano-Tick:** a randomized price stream, the comparator's `VALID` and `CMP` behaviour from the spec,
  and an SPI decode of the orders, compared with the trades the stream should cause.

## 3. Compiler: correct by construction where possible

[`model/compile_test.ml`](../model/compile_test.ml) compiles each example program, runs it on the golden
model and decodes the result with the references above. It also checks the state count of each program,
and for the half-duplex UART that there are **zero cycles of bus contention** on the shared wire.

Static checks are tested with programs that must be **rejected**, each for the right reason: an
unreachable state, a single-state and a two-state deadlock trap, a transition to an undeclared state,
out-of-range `wait` and `dir` fields, three inputs on one state, 65 states, and a real trap hidden beside a
legitimate terminal. One more test documents a known limit: the compiler trusts a programmer's
`terminals` declaration and cannot tell if it is wrong.

## Negative controls: proving the tests can fail

A test that cannot fail proves nothing. [`model/main.ml`](../model/main.ml) deliberately breaks things and
requires the checks to catch them:

- one corrupted `wait` bit in the UART RX table
- a `LOAD` turned into `HOLD` in the UART TX table
- the comparator not gated by `VALID` (must trade at reset)
- a wrong reset select with a slow host (must lose sync)
- the I2C bus-free time after STOP set to zero (must trip the timing checker)
- RESTART behaviour: clears the model's receive log but keeps `SCR`, matching spec v1.1 section 5 and the RTL
- RESTART zeroes the TX data register, as the RTL does, so a `LOAD` from the empty FIFO gives 0 (fails on the earlier model, which kept the last byte pushed)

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
| `test_compiled_i2c_speeds` | `i2c_wr_dsl`, `i2c_wr_std_dsl` | Fast mode at `P` = 1 (388 kHz measured) and standard mode at `P` = 4 (99 kHz): the bus trace meets every timing minimum of the I2C specification for its mode (t_LOW, t_HIGH, SCL period, START hold, STOP setup, bus free, data setup); the fast-mode table at `P` = 4 must fail the standard-mode check, and does (START hold and STOP setup) |
| `test_compiled_i2c_target` | `i2c_tgt_dsl` | Against an I2C controller written from the specification: a 3-byte write is ACKed and every byte saved; a write to another address and a read request to ours get no ACK and save nothing; a repeated START between two writes is followed; the chip pulls SDA only during ACK clocks |
| `test_i2c_controller_to_target_on_chip` | `i2c_wr_dsl` + `i2c_tgt_dsl` | Both I2C roles on one chip, one shared open-drain bus: core 0's controller writes 4 bytes that core 1's target ACKs and saves; a write to another address is NACKed and core 0 still reaches `DONE` |
| `test_concurrent_protocols` | `spi_tx_m3_dsl` + `uart_rx_std_dsl` | Two unrelated protocols at once: core 0 sends SPI mode 3 while core 1 receives UART at 115200 baud; the transfers overlap and both decode correctly |
| `test_compiled_i2c_write` | `i2c_wr_dsl` | Open drain with a reactive target: 6 bytes written and ACKed, then a wrong address is NACKed; DONE reached each time; exactly one START and STOP per transaction |
| `test_compiled_nanotick` | `uart_rx_dsl` + `nt_trader_dsl` | **Both cores, no host in the loop:** core 0 receives prices, the comparator fires below `THRESH`, core 1 sends exactly one 3-byte SPI order per downward crossing |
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
cannot silently run stale tables. These tests were themselves checked by breaking tables on purpose: an
I2C master that stops after the first byte, a trader that re-arms without waiting for the price to
recover (23 orders instead of 3), a PS/2 receiver that accepts any parity bit, an SPI target without its pre-shift (it answers one bit late: 0x52 for 0xA5), and three broken JTAG hosts (TMS left low at bit 31: 33 shifts; a wrong TMS during navigation: IDCODE read as 0; one bit of the last byte not sampled: 0x47a00477 for 0x4ba00477) all fail. Sampling TDO before the rising edge instead of after the falling edge also passes: at this speed TDO is stable for the whole bit, so that change is equivalent, not a bug. Two broken SPI controllers fail the mode test (no setup row in CPHA 1: an edge as CS falls; mode 1 clocked as mode 0: nothing decoded), and so does a UART receiver sampling at bit edges instead of centres (at -1.5% rate error). The mode-aware SPI monitor also found a real fault in the original mode 0 controller: CS rose in the same cycle as SCK's last edge, so a target got no CS hold time; `spi_tx_dsl` now has a tail row. Three broken I2C targets fail too (any address accepted: a write to 0x2B is ACKed; data bytes not ACKed; STOP missed after a write). Two other changes to the target turned out not to be bugs and are recorded as equivalent: removing only the low-phase address check (the high-phase state still rejects a mismatched bit, as a false START or STOP), and not pulling SDA in the one-cycle save row (the ACK row right after pulls it anyway). Four broken SWD hosts fail too (driving SWDIO during the turnaround: 79 contention cycles; the request sent MSB first; the wrong ACK pattern expected; a 45-clock line reset, which the target ignores), and two more never reach a test: they leave states unreachable, so the compiler rejects them. The SWD test also found a real bug in a first draft: on a failed ACK it took the line back while the target was still driving its ACK (321 contention cycles); the abort path now clocks, released, until the target has let go.

The `gds` workflow runs all of these tests against the **gate-level netlist** after place and route
(`gl_test`), which catches synthesis and tool errors as well as RTL bugs.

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
- `SAVE`, `RX_OVR`, RESTART keeping `SCR` (spec v1.1 section 5), sticky `DONE` and `FLAG`, and the start state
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
from an empty FIFO returns the byte last loaded, not 0.

## Known gaps

- The OCaml model has the `dir` register but not the pin modes that consume it, nor `DONE`, `FLAG`,
  `TX_OVR` or `OUT_INIT`.
- Cycle alignment between the model and the RTL's read-ahead is not cross-checked automatically.
- The formal proofs do not cover the datapath results (`SR`, `CNT`) beyond `SAVE` and the FIFO, address formation, the
  SPI protocol beyond its effect on pin safety, that `CMP` reaches core 1 and not core 0 (a static connection the Nano-Tick
  tests exercise), or the SRAM timing contract
  (see [formal/README.md](../formal/README.md#what-is-not-proved)).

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
