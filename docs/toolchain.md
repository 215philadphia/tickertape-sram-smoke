# Toolchain and example programs

Programs for the PFST are written in a small OCaml DSL and compiled to table words by
[`model/compiler.ml`](../model/compiler.ml). The word format the compiler emits is described in
[architecture.md](architecture.md#table-word-format-the-instruction-set).

## Writing a program

A program is plain data: a list of named states. Each state names the (at most two) input signals it
reads and gives a total function from their values to a row. There is no monadic bind and no hidden
continuation, so the compiler can walk every state and every input combination without running anything.

A complete UART transmitter, from [`model/dsl_programs.ml`](../model/dsl_programs.ml):

```ocaml
let uart_tx_dsl () =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load ~wait:bw "DATA" else hold ~out:1 "IDLE");
    st "DATA" [CntZero] (fun c -> if c.(0) then hold ~out:1 ~wait:bw "IDLE"
                           else shift ~out:1 ~osel:1 ~wait:bw "DATA");
  ] in
  { pname = "uart_tx_dsl"; start = "IDLE"; states; msb_first = false; terminals = [] }
```

`IDLE` waits for the host to push a byte, then `LOAD`s it (driving the start bit, `out[0] = 0`). `DATA`
shifts the byte out one bit period per row, showing `OBIT` on `out[0]` (`osel`), and drives the stop bit
when the bit counter reaches 0. `bw` is the wait field for one bit period, so the baud rate is set by `wait`
and the prescaler `P`, not by hardware.

Row constructors: `hold`, `shift`, `load`, `save`, each taking `?out`, `?osel`, `?wait`, `?dir` and the
next state's name. Input signals: `In0`..`In3`, `TxFull`, `CntZero`, `Obit`, `Cmp`.

## What the compiler checks

Before emitting anything, `compile` rejects:

- duplicate, undeclared or unreachable states, an undeclared start state, and a declared terminal that is not a state
- **deadlock traps**: a reachable state from which neither the start state nor a declared terminal can be
  reached (terminals are sinks the host recovers with RESTART, such as an I2C `DONE` state)
- states reading more than two inputs, or two inputs that cannot go in different slots
- `wait`, `out`, `osel` or `dir` out of range
- more than 64 states (the chip's state field is 6 bits)

Each check has a program that must be rejected for that reason (below). The reachability and deadlock checks are
**structural**: they walk the state graph with every input a state reads treated as free, including the internal
flags (`CNT_ZERO`, `OBIT`, `TX_FULL`) whose values the program itself determines. A state that waits for a flag
that can no longer change, for example `CNT_ZERO` after a `LOAD` with no `SHIFT` in the loop, passes the compiler;
such a bug is found by running the program, on the golden model or the chip.

It then numbers the states (start state = 0), places each state's inputs in slot A or B, and fills all
four rows of every state. Rows for a slot the state does not read are duplicated, not left empty, because
the hardware still samples that slot. The `selA`/`selB` of each row are set from the **next** state's
inputs.

## Example programs

All are in [`model/dsl_programs.ml`](../model/dsl_programs.ml). Every one is compiled by `model/run_tests.sh` and
run on the chip RTL ([verification.md](verification.md#every-compiled-program-on-the-chip)).
[`model/compile_test.ml`](../model/compile_test.ml) also runs many of them on the golden model with an
independent decoder; the I2C target, JTAG, SWD, the standard-rate UART and I2C variants, SPI modes 1 to 3 and
`mii_txen_dsl` are tested on the RTL only.

| Program | States | What it does |
|---|---|---|
| `uart_tx_dsl` | 2 | UART transmitter, 8N1, LSB first |
| `uart_tx_std_dsl`, `uart_rx_std_dsl` | 2, 4 | The same UART at standard rates: a bit is P x 217 cycles, so at 50 MHz `P` = 1, 2, 4, 6, 12, 24, 48 gives 230400, 115200, 57600, 38400, 19200, 9600, 4800 baud (each 0.006% fast). One table for every rate; the rate is a register |
| `uart_rx_dsl` | 4 | UART receiver with start-bit check and framing-error state; tested at 0 and ±1% baud error |
| `spi_tx_dsl`, `spi_tx_m1_dsl` to `spi_tx_m3_dsl` | 5 each | SPI controller transmit in modes 0 to 3, MSB first (CS, SCK, MOSI on `out[2:0]`), from one generator, `spi_tx_mode`: the modes differ only in the SCK level each row drives. CPHA 1 adds a setup row so the first edge never coincides with CS falling; CPHA 0 adds a tail row so CS never rises with the last edge |
| `i2c_wr_dsl`, `i2c_wr_std_dsl` | 14 | I2C controller write, open drain, ends in a `DONE` terminal: fast mode (400 kHz) at `P` = 1, standard mode (100 kHz) at `P` = 4 with a longer START hold and STOP setup row |
| `i2c_tgt_dsl` | 25 | I2C **target** (the other side of `i2c_wr_dsl`), write-only, address fixed at compile time (default 0x2A): SDA open drain (pulled low only to ACK), SCL an input; START, repeated START and STOP recognised by states that remember SDA's last level; the address compared bit by bit as it arrives; each data byte ACKed and saved |
| `nt_trader_dsl` | 9 | "Nano-Tick" trader on core 1: when core 0's received price drops below `THRESH` (`CMP`), send a fixed 3-byte SPI order, then wait for `CMP` to clear before re-arming |
| `hd_uart_dsl` | 6 | Half-duplex single-wire UART: send a request, release the wire (`dir`), receive and save the reply |
| `spi_tgt_dsl` | 19 | SPI **target** (the other side of `spi_tx_dsl`): mode 0, MSB first, full duplex, MISO released while CS is high (`dir`), several bytes per CS frame |
| `mii_arp_dsl`, `mii_udp_dsl` + `mii_txen_dsl` | 20, 30 + 1 | Ethernet MAC transmitter over MII: a whole frame compiled into the table by `mii_tx_dsl`, a function from a frame to a program. The sequence states read `TX_FULL` and `CNT_ZERO`, which the program moves itself, so each state serves three steps ([ethernet.md](ethernet.md)) |
| `nlp_timer_dsl` + `nlp_pulse_dsl` | 4 + 2 | 10BASE-T link test pulses at a 40 MHz clock: core 0 times 16 ms, core 1 makes the 100 ns pulse ([ethernet.md](ethernet.md)) |
| `eth_gate_dsl` + `eth_tx_dsl` | 4 + 24 | 10BASE-T Manchester transmitter at 10 Mb/s: preamble, SFD, up to 3 bytes, start of idle. The bit positions are unrolled because `OBIT` and `CNT_ZERO` share slot B; core 0 times the preamble |
| `eth_sfd_dsl` | 27 | 10BASE-T frame-start detector: measures runs of samples, 4 per bit, and pulses when the SFD ends |
| `jtag_idcode_dsl` | 39 | JTAG host (IEEE 1149.1): resets the TAP from any state with TMS high, walks to Shift-DR, reads the 32-bit IDCODE LSB first (four SAVEs), returns to Run-Test/Idle. Bytes 0 to 2 loop on the bit counter; the last byte is unrolled so TMS is already high at bit 31's rising edge |
| `swd_read_dsl` | 50 | SWD host (ARM ADIv5): line reset, two idle clocks, the read request the host pushed (e.g. `0xA5`, read DPIDR) on SWDIO via `OBIT`, turnaround by the `dir` bits, ACK checked bit by bit (anything but OK raises `FLAG` and keeps clocking, released, until the target lets go), 32 data bits and the parity bit saved for the host, turnaround, 8 idle clocks |
| `ps2_rx_dsl` | 39 | PS/2 device-to-host receiver (keyboard/mouse), a protocol the chip was not designed around: follows the device's clock edge by edge, checks start, odd parity and stop bits, raises `FLAG` on an error |

### Taking part in a protocol from the other side: `spi_tgt_dsl`

The SPI controller drives the clock; the target has to follow it. `SHIFT` samples MOSI and, in the same
operation, moves the next outgoing bit onto `OBIT`, so a naive target answers one bit late. The program
**pre-shifts** once when CS falls (a `LOAD`, then one `SHIFT` that puts bit 7 on MISO before the first clock
edge). After that every rising SCK edge samples MOSI and updates MISO just after the edge, which a mode 0
master samples correctly at the next edge. The one junk bit the pre-shift samples is pushed out of the shift
register by the eighth shift, so it then holds exactly the received byte. The eight bit positions are unrolled
(two states each), so no bit counter is needed and every state can watch CS: dropping CS mid-byte returns to
`IDLE`. MISO sits on a PINMODE 3 pin and is driven only in rows with `dir[0] = 1`, so it is released while the
target is not selected, as a shared bus needs.

Measured limits: the RTL test passes from an 80-cycle down to a 12-cycle SCK period (4.2 MHz at 50 MHz).
In the golden model an 8-cycle period fails: the reload between bytes is too late and the first bit of a
second byte is wrong (recorded there as a must-fail control). The RTL was not run at 8 cycles. The host must push the reply bytes before CS falls;
an empty FIFO repeats the last byte; only the last received byte of a multi-byte frame is still in `SCR` when
the frame ends, so a host that needs every byte reads `SCR` between frames or lets frames be one byte long.

### Parity without parity hardware: `ps2_rx_dsl`

The core has a shift register and a bit counter, but nothing that computes parity. The PS/2 receiver
gets it anyway by **carrying the parity in the state number**: every data-bit state exists twice, once
for "even number of ones so far" and once for "odd", and each sampled bit chooses which copy comes next.
After eight bits the machine is in `PAR_E` or `PAR_O`, and the parity bit is checked against that.

Because a program is ordinary OCaml data, those 30 states are generated by a loop, not written out:

```ocaml
let data_states = List.concat_map (fun (i, p) -> [
    st (bit_h i p) [clk] (fun c -> if c.(0) then hold (bit_l i p) else hold (bit_h i p));
    st (bit_l i p) [clk; data] (fun c ->
        if c.(0) then hold (bit_l i p) else shift (after i p c.(1)));
  ]) bits
```

Two more tricks make it fit the hardware. The host maps the DATA pin to **both** `IN0` (the input `SHIFT`
reads) and `IN3` (slot B), so a state can branch on CLK (slot A) and DATA at once. And no row waits: every
row lasts one cycle, so the engine follows the device's clock edge by edge at any PS/2 speed. The
generated state `B0_O` (bit 0 with odd parity) can never be reached, and the compiler rejects unreachable
states, so the generator leaves it out: the program has 39 of the chip's 64 states.

`model/dsl_programs.ml` also holds programs that must be rejected, one for each static check above, and
`model/compile_test.ml` requires each to be rejected for the right reason. They prove the static checks work.

## Building and exporting

```bash
cd model && ./run_tests.sh
```

Needs `ocamlfind` with the `str` package. This builds and runs the golden-model suite and the compiler
suite, then writes every example program as JSON to `model/compiled_tables.json`: the table (row-indexed
words), state names in numbering order, reset selects and bit order. CI runs the same script on every push
and uploads the JSON as the `model_results` artifact.

## Loading a program onto the chip

Over the host SPI port ([architecture.md](architecture.md#host-interface)), with the core stopped:

1. `WRITE_TABLE` (`0x10 + c`, starting row, then 4 bytes per word, MSB first)
2. `WRITE_REG` `P`, `CFG` (MSB-first flag from the program), `RSEL` (the program's reset selects), the pin
   mux registers and `OUT_INIT`
3. `CTRL` (`0x40 + c`) with RUN and RESTART

[`test/test_pfst.py`](../test/test_pfst.py) does exactly this for a UART transmitter (`test_uart_tx`) and
decodes the result from the pin. On the Tiny Tapeout demo board, the RP2350 can act as the SPI host.
