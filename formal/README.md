# Formal proofs

Proofs with [SymbiYosys](https://github.com/YosysHQ/sby) (Yosys 0.33, solver cvc5) of properties of the
PFST core and of the chip's pin muxing.

```bash
formal/run.sh          # everything: core.sby (prove, bmc, cover) and chip.sby (prove, bmc)
formal/run.sh core     # the core only
formal/run.sh chip     # the chip only
```

Needs `yosys`, `cvc5` and SymbiYosys. On Ubuntu 24.04: `apt install yosys cvc5`, then install the SymbiYosys
release tagged `yosys-0.33` (see `.github/workflows/formal.yaml`). Other solvers do not work well here: the
distribution's boolector (1.5.118) cannot read the models, and z3 4.8.12 does not finish on the timer's arithmetic.

**`src/` is never modified.** `run.sh` pastes `pfst_core_props.vh` and `pfst_chip_props.vh` into *copies* of the RTL
in `formal/build/` (so the properties can see internal registers), and runs the proofs on those. The properties
are not part of the synthesized design.

## Why these proofs cover every program

The IHP SRAM macros are outside the core. In the proofs their outputs are free inputs, so every property holds
for **every possible table contents**, that is, for every program, not just the eight we have written and tested.

## What is proved

Each task is `prove` (k-induction: an unbounded proof, with the base case run from reset), `bmc` (a bounded check
from reset, which finds counterexamples with a trace) and, for the core, `cover` (shows the interesting cases are
reachable, so a property is not vacuously true). The chip has no cover task: reaching a driven pin needs about 100
cycles of SPI configuration, and the solver did not finish that in 20 minutes. That the pins are driven in all three
modes is shown by the cocotb tests instead.

### Core (`pfst_core_props.vh`, proved for every value of `P` and `wait`)

| | Property |
|---|---|
| T1 | **Every row lasts exactly P x (1 + wait) cycles.** A row is (1 + wait) back-to-back periods of exactly `P` cycles; the end-of-row signal fires in the last cycle of the last period and in no other; the timer never runs past the end or underflows. |
| T2 | The next row is read in the last cycle of the current one and takes effect in the very next cycle (no gap, no overhead); no read is issued while a row is in progress. |
| T3 | The table SRAM is never written while the core runs. |
| T4 | Any reset, RESTART or stop returns the core to its start state, pins to `OUT_INIT`, and releases every row-controlled drive enable. |
| T5 | The TX FIFO matches a 3-byte queue model for **every** push/pop sequence: oldest byte first, level 0 to 3, overflow flag set by a push into a full FIFO and by nothing else. A `LOAD` from an empty FIFO returns the byte last loaded (0 after reset or RESTART). |
| T6 | `SAVE` copies `SR` to `SCR` and sets `RX_VALID` and `VALID`. |
| T7 | `RX_OVR` is raised by a `SAVE` while `RX_VALID` is still set, and by nothing else. |
| T8 | RESTART keeps `SCR`, `RX_OVR` and `VALID` ([architecture.md](../docs/architecture.md#host-interface)), and changes `RX_VALID` only through `READ_SCR`. |
| T9 | `DONE` and `FLAG` stay set until RESTART or reset. |

T1 is stated without a multiplier: the proof counts periods and accumulates `P` once per completed period, so
"P x (1 + wait)" is established as repeated addition. Stating it as a product of two free variables is beyond
the solvers available (z3 and cvc5 both ran for more than 15 minutes without an answer).

### Chip (`pfst_chip_props.vh`)

| | Property |
|---|---|
| P1 | A pin in PINMODE 0 (input) is never driven. |
| P2 | An open-drain pin (PINMODE 2) only ever drives low, never high. |
| P3 | A row-controlled pin (PINMODE 3) is not driven once its core has been stopped. |
| P4 | Out of reset, no bidirectional pin is driven. |
| P5 | A stopped core has released all its row-controlled drive enables. |
| P6 | A core's SRAM write strobe is never high while that core runs. |
| C1 | **The comparator:** `CMP` equals `VALID[0]` AND (`SCR[0]` < `THRESH`) from the previous cycle, and is 0 out of reset. |
| C2 | **Direct pass-through** (UOMAP b7=1, b6=1): `uo_out` equals the selected input pin in the same cycle, for every pin and every output. |
| C3 | **Synchronized pass-through** (b7=1, b6=0): `uo_out` equals the selected pin exactly two clock edges earlier, when the mapping was not changed in between. |
| C4 | An unmapped output (b7=0, b3=0) is held low. |

C1 to C4 compute the expected value independently of the RTL: the comparison from a 9-bit subtraction's borrow, and
the pin by indexing the 16 input pins directly, not through the RTL's `pick_in` function.

## Assumptions

1. The proofs start from reset.
2. **`P` is not changed while a core is running.** The host sets `P` while the core is stopped; the RTL does not
   enforce it. T1 is proved under this assumption, and `P` is otherwise arbitrary. (Changing `P` mid-run changes row
   lengths; this is documented in `docs/architecture.md`.)

## What is not proved

- **The SRAM timing contract.** The core assumes the macro returns the row read one cycle after the address and
  then holds it steady. That is checked by simulation (RTL and gate level), not here.
- **Datapath results** other than the FIFO and `SAVE`: the contents of `SR` and `CNT` after `SHIFT`, and the pin
  values a row produces, are covered by simulation and the golden-model cross-checks.
- **The host SPI protocol**: only its effect on pin safety (P1 to P4, P6) is proved.
- **That `CMP` reaches core 1 and not core 0**: a one-line static connection, exercised by the Nano-Tick tests.
- **Timing and layout** (the Tiny Tapeout flow covers those).

## Checking that the proofs can fail

`formal/mutate.sh` reruns all ten of the bugs below, each in a scratch copy of the RTL (`src/` is not touched), and
fails unless every one is caught; it names the assertion that catches each. It takes about a minute.

A proof that cannot fail proves nothing. Five bugs were planted, one at a time, in copies of the RTL, and each is
caught with a counterexample: a prescaler off by one, a wait value off by one, the table SRAM written while running,
the FIFO overflow flag removed, and RESTART clearing `SCR`. The bounded check finds each within 3 to 6 cycles.

Five more were planted against C1 to C4, each caught by the property written for it: the comparator using `<=`
(C1), the comparator ignoring `VALID` (C1), the synchronized pass-through using one flop instead of two (C3), direct
mode ignored (C2), and the ui/uio pin banks swapped (C2). These are caught by the unbounded proof's induction step,
not by the bounded check: reaching a configured comparator or pass-through from reset takes about 100 cycles of
SPI configuration, beyond the bounded depth. The induction counterexamples start from configurations the host can
reach (any `THRESH`, `UOMAP` and `SCR` value), so they are real bugs.

Findings from the proofs: the documentation said `LOAD` from an empty FIFO returns 0; the proof showed it returns
the last loaded byte, and the docs were corrected. The proofs also showed that the OCaml golden model kept its copy
of that byte across RESTART while the RTL clears it; the model now clears it too, with a test (`model/main.ml`).
