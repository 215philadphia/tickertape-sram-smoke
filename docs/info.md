<!---
This file is used to generate your project datasheet.
-->

## How it works

TickerTape-Out is a protocol emulator built from two programmable finite state transducers (PFSTs).
Each core is a table-driven state machine whose transition table lives in its own IHP 256x32 SRAM macro:
every row it fetches sets the next state, four output pins, a wait time, and one datapath operation
(hold, shift, load from a 3-byte TX FIFO, save to a scratch register). The address of the next row is the
current state plus two input bits chosen per row, so a protocol is firmware: UART, SPI and I2C are tables,
not hardware blocks. A host loads tables and configuration over an SPI port; core 0's saved byte feeds a
comparator whose result core 1 can branch on, so the two cores can react to each other without the host.

Every row lasts exactly P x (1 + wait) clock cycles.

Two features make it a literal bump-in-the-wire and let it drive bidirectional buses. Any of uo_out[5:0] can
forward an input pin (UOMAP bit 7): directly, with only gate delay, or through a 2-flop synchronizer (1-2 clock
cycles), while a core parses the same line. And a pin in PINMODE 3 is driven only in rows whose direction bits
say so, so a program can turn a line around mid-transaction. Half-duplex serial on a single wire is demonstrated; other shared-wire
protocols such as SWD need the same kind of turnaround. The SRAM returns data one cycle after the address, so the next row is read
in the last cycle of the current one.

## How to test

Host SPI is mode 0, MSB first, on ui_in[4] SCK, ui_in[5] MOSI, ui_in[6] CS_n, with MISO on uo_out[7]; keep SCK
at or below 4 MHz with a 50 MHz clock. Commands (c is the core number, 0 or 1): 0x01 WRITE_REG addr, data...;
0x02 READ_REG addr, dummy...; 0x10+c WRITE_TABLE row, 4 bytes per word...; 0x20+c READ_TABLE; 0x30+c TX_PUSH;
0x40+c CTRL (bit 0 RUN, bit 1 RESTART); 0x50+c READ_SCR. Load a table while the core is stopped, set P, CFG, RSEL, pin
modes and OUT_INIT, then send CTRL with RUN and RESTART.

The chip is powered down when its design is deselected and loses its tables and registers, so the host must reload
them each time the design is selected, and after any reset (rst_n). Tables come from the OCaml toolchain in model/ (run
model/run_tests.sh to produce compiled_tables.json; see docs/toolchain.md).

The cocotb tests in test/ (29 in all) drive the chip only through these pins, as the demo board's microcontroller
would. test_pfst.py checks the chip's features. test_programs.py loads each program compiled by the toolchain onto the
chip and decodes the pins: UART transmit and receive (at standard baud rates set by P), SPI transmit in all four modes, I2C write in standard and fast mode, an I2C target (also driven by the chip's own controller on the other core), half-duplex UART on one wire, a PS/2
receiver, an SPI target, a JTAG host reading an IDCODE, an SWD host reading debug-port registers, two protocols running at once on the two cores, and a two-core price watcher in which core 0 receives prices and core 1 sends an SPI order when a price falls
below a threshold. test_ethernet.py runs parts of 10BASE-T Ethernet with a 40 MHz clock: link test pulses, a Manchester
transmitter and a frame-start detector. test_mii.py sends complete Ethernet frames as MII nibbles to a model of a PHY
chip. Driving the line itself the chip cannot send a full frame; through a PHY chip it can (docs/ethernet.md).

## Clock

Timing is closed for a 50 MHz clock (`CLOCK_PERIOD` 20 ns), with 6.2 ns of worst setup slack across corners in the
signoff run. Higher clocks have not been checked by the flow.

On the Tiny Tapeout demo board the RP2350 generates the clock. Tiny Tapeout measured 60 MHz from it (120 MHz divided
by 2) and a crystal error of +92 ppm on one board, according to the competition FAQ. The 50 MHz and 40 MHz clocks the
tests use have not been measured on a board.

What each program needs from the clock:

- UART, SPI, I2C, PS/2 and Nano-Tick: any clock for which the table was compiled; bit times are counted in clock
  cycles, so the error is the clock's own (UART RX is tested at ±1% baud error).
- MII Ethernet (through a PHY chip): the chip clock may differ from the PHY's; the tests pass at ±1000 ppm.
- 10BASE-T driven or received directly: exactly 40 MHz, and Ethernet allows about ±100 ppm. The competition FAQ
  recommends a dedicated oscillator for that accuracy rather than the RP2350's clock.

## External hardware

None required for the tests: the demo board's RP2350 can act as the SPI host. Protocol pins are uio[3:0] for
core 0 and uio[7:4] for core 1; open-drain lines (I2C) need pull-ups, and a CS line should have a pull-up so it
idles high before the chip is configured.

Pins used by each demonstrated program (all I/O is 3.3 V; the tests drive these pins directly, nothing here has been
connected to a real device yet):

| Program | Chip pins | External parts |
|---|---|---|
| UART TX | TX on uio[0] (core 0) | USB-UART adapter RX to uio[0], common ground |
| UART RX | RX on any input chosen by INMAP; the tests use uio[4] and uio[0] | USB-UART adapter TX, 3.3 V |
| SPI controller | CS_n uio[2], SCK uio[1], MOSI uio[0] | A 3.3 V SPI device; a pull-up on CS_n |
| SPI target | MOSI ui_in[0], SCK ui_in[1], CS_n ui_in[2] in; MISO uio[0] out, released while CS_n is high | A 3.3 V SPI master; MISO shares a bus, so no pull-down on it; SCK at or below about 4 MHz with a 50 MHz clock |
| I2C write | SDA uio[0], SCL uio[1], both open drain (the chip only pulls low) | **Pull-ups to 3.3 V on SDA and SCL, 2.2 to 4.7 kOhm**; a 3.3 V target |
| PS/2 receiver | DATA uio[0], CLK uio[1], both inputs; the chip only receives | A PS/2 keyboard or mouse uses 5 V open-collector lines: a **level shifter to 3.3 V and pull-ups** are needed. Untested on a real device |
| Half-duplex UART | One wire on uio[0] in PINMODE 3 (driven only while transmitting) | Pull-up on the wire; the far end must release it when the chip transmits |
| Ethernet MAC transmitter (both cores) | TXD[3:0] on uio[3:0], TX_EN on uio[4], TX_CLK in on ui_in[7] | **An Ethernet PHY board with an MII interface** (3.3 V, RJ45 and magnetics on the board), set to MII and 10 Mb/s. Untested on hardware: verified only against a model of the PHY in simulation |
| 10BASE-T link pulses (both cores) | TD+ uio[4], TD- uio[5] (core 1) | **A 40 MHz clock from a dedicated oscillator** (see Clock); to reach a real line, a 10BASE-T transformer or magnetic jack, about 50 ohm in series with each pin, and a transmit filter. Untested on hardware: verified only in simulation |
| 10BASE-T Manchester transmit (both cores) | TD+ uio[4], TD- uio[5] (core 1) | As for link pulses. Sends the preamble, SFD and up to 3 bytes, not a full frame |
| 10BASE-T frame-start detector | Line in on ui_in[7]; start-of-frame pulse on uio[0]; the line passed through on uo_out[0] (direct) and uo_out[1] (synchronized) | **A 40 MHz clock from a dedicated oscillator** (see Clock) and a line receiver (differential comparator with squelch, 100 ohm termination) turning the receive pair into a 3.3 V logic level. Untested on hardware |
| JTAG IDCODE reader | TCK uio[0], TMS uio[1], TDI uio[2] (push-pull); TDO in on uio[3] (INMAP) | A JTAG target at 3.3 V (or a level shifter); a 10-pin or 20-pin debug header to uio[3:0] and ground. Untested on hardware: verified against a TAP model in simulation |
| SWD read | SWDIO uio[0] (PINMODE 3, driven only in the program's `dir` rows, read back through INMAP), SWCLK uio[1] (push-pull) | An SWD target at 3.3 V; a pull-up on SWDIO, and a 10-pin Cortex debug header. Untested on hardware: verified against an SW-DP model in simulation |
| I2C target | SDA uio[4] (open drain, pulled low only to ACK), SCL uio[5] (input), on core 1 | **Pull-ups to 3.3 V on SDA and SCL**, an I2C controller. To run controller and target on one chip, wire uio[0] to uio[4] and uio[1] to uio[5] |
| Nano-Tick (both cores) | Prices in on uio[0] (UART); SPI order out on uio[6:4] (CS_n, SCK, MOSI) | USB-UART or the RP2350 as the price source; optional logic analyzer on uio[6:4] |
