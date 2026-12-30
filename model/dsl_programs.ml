(* Programs written directly in the DSL (compiler.ml), independent of the
   earlier Python model's FSM constructions (not in this repo) even though they target
   the same protocols — this is what the compiler is for. State counts here
   are expected to roughly match the earlier Python ones
   since they're the same protocols under the same constraints (prescaler,
   counter, one row per bit), not because anything was copied. *)

open Compiler

let hold ?(out = 0) ?(osel = 0) ?(wait = 0) ?(dir = 0) next = { next; wait; out; osel; op = Hold; dir }
let shift ?(out = 0) ?(osel = 0) ?(wait = 0) ?(dir = 0) next = { next; wait; out; osel; op = Shift; dir }
let load ?(out = 0) ?(osel = 0) ?(wait = 0) ?(dir = 0) next = { next; wait; out; osel; op = Load; dir }
let save ?(out = 0) ?(osel = 0) ?(wait = 0) ?(dir = 0) next = { next; wait; out; osel; op = Save; dir }

let st name inputs rowfn = { name; inputs; rowfn }

(* Bit period in raw cycles at P=1, chosen small so tests run fast; the DSL
   and its compiler don't care what protocol speed this represents. *)
let bp = 40
let bw = bp - 1                        (* wait field for one full bit period *)

(* ---------------------------------------------------------------- UART TX *)
(* Counter version: IDLE waits for TX_FULL, LOAD, 8x SHIFT gated on
   CNT_ZERO, one STOP row, back to IDLE. *)
let uart_tx_with ?(name = "uart_tx_dsl") bw =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load ~wait:bw "DATA" else hold ~out:1 "IDLE");
    (* cnt_zero means the 8th shift already happened on the PREVIOUS fetch:
       this fetch IS the stop bit (drive the line high for one period, then
       straight to IDLE) — it is not a dead cycle before a separate stop
       state. A first draft gave it its own STOP state after a non-shifting
       hold here, which added an unintended 11th bit period to every frame
       (traced by dumping the waveform's run lengths: byte 0x00 showed 400
       low cycles — 10 periods — where 1 start + 8 zero data bits should
       give 9). It must not shift again either, for the same reason. *)
    st "DATA" [CntZero] (fun c -> if c.(0) then hold ~out:1 ~wait:bw "IDLE"
                           else shift ~out:1 ~osel:1 ~wait:bw "DATA");
  ] in
  { pname = name; start = "IDLE"; states; msb_first = false; terminals = [] }

let uart_tx_dsl () = uart_tx_with bw

(* ---------------------------------------------------------------- UART RX *)
(* SAVE at the stop bit (framing checked), counter version. CHK only
   verifies the start bit is still low at its centre — it must NOT shift,
   since sampling there is the start bit itself, not a data bit; the first
   real data-bit sample and shift happens on DATA's own first fetch, a full
   bit period later. (An earlier draft of this program shifted at CHK,
   which would have pulled the start bit into the shift register and put
   every data bit one position out of alignment — a genuine FSM bug, caught
   here before it ever reached the compiler, by tracing through what each
   row's own fetch actually samples.) *)
let uart_rx_with ?(name = "uart_rx_dsl") bw half =
  let states = [
    st "IDLE" [In0] (fun c -> if c.(0) then hold "IDLE" else load ~wait:half "CHK");
    st "CHK" [In0] (fun c -> if c.(0) then hold "IDLE" else hold ~wait:bw "DATA");
    (* The stop-bit sample lands mid-bit, so only about half a bit period of
       stop time is left; IDLE must be polling again well before the next
       start bit can arrive. Waiting a full bit period here (an earlier
       draft did) pushes IDLE's first poll roughly 1.5 periods after the
       stop sample instead of about 0.5, which is late enough to land
       inside a back-to-back next byte's own start bit and misalign every
       sample after it — found by tracing a byte that decoded wrong only at
       a near-zero inter-byte gap, and confirmed by checking the true frame
       boundaries (an independent scan matching the reference decoder's own
       algorithm) against where this FSM actually detected the edge: about
       22 cycles late on a 40-cycle bit. *)
    st "DATA" [In0; CntZero] (fun c ->
        if c.(1) then (if c.(0) then save ~wait:half "IDLE" else hold "FERR")
        else shift ~wait:bw "DATA");
    st "FERR" [In0] (fun c -> if c.(0) then hold "IDLE" else hold "FERR");
  ] in
  { pname = name; start = "IDLE"; states; msb_first = false; terminals = [] }

let uart_rx_dsl () = uart_rx_with bw (bp / 2 - 1)

(* Standard baud rates: one bit = P x 217 cycles. At 50 MHz that is 230400 baud at
   P = 1, 115200 at P = 2, 57600 at 4, 38400 at 6, 19200 at 12, 9600 at 24 and
   4800 at 48, each 0.006% fast. The same table serves every rate; only the P
   register changes. The receiver waits 108 x P cycles (about half a bit) from
   the start edge to its first check. *)
let uart_tx_std () = uart_tx_with ~name:"uart_tx_std_dsl" 216
let uart_rx_std () = uart_rx_with ~name:"uart_rx_std_dsl" 216 107

(* ----------------------------------------------------------------- SPI TX *)
(* Mode 0, MSB first, CS/MOSI/SCK on out[2:0]; hw=0 => half-period = P
   cycles. *)
let cs = 0b100 and sck = 0b010
(* cs = 0b100 is released (idle); asserted is 0. An earlier draft OR'd cs
   into H's output, releasing chip-select every half-clock along with SCK
   instead of holding it low for the whole byte — the decoded waveform's
   CS trace toggled in lockstep with SCK instead of framing all 8 bits,
   caught because the SPI decoder then saw 0 complete bytes. cs must stay
   out of L and H entirely: only IDLE (before) and END (after) release it. *)

(* ----------------------------------------------------- SPI TX, modes 0 to 3 *)
(* The same controller for every SPI mode (CPOL = clock idle level, CPHA = which
   edge samples). Only the clock levels in the rows change:
   - CPHA 0 (modes 0, 2): MOSI changes with SCK at its idle level (row L),
     the target samples on the leading edge (row H).
   - CPHA 1 (modes 1, 3): MOSI changes on the leading edge (row L), the target
     samples on the trailing edge (row H). Here the first leading edge must not
     coincide with CS falling, so a SETUP row holds CS low with SCK idle for one
     half period first.
   With CPHA 0 the last edge of a byte is the trailing edge back to idle; a TAIL
   row keeps CS low for one more half period so CS never rises in the same cycle
   as that edge. (The first spi_tx_dsl had no TAIL: CS rose together with SCK's
   last falling edge in mode 0, found by the mode-aware SPI monitor in
   test_programs.py, which counts 16 edges per byte with CS low.) spi_tx_dsl is
   now mode 0 of this generator. *)
let spi_tx_mode m =
  let cpol = m lsr 1 and cpha = m land 1 in
  let idle = if cpol = 1 then sck else 0 and active = if cpol = 1 then 0 else sck in
  let l_clk, h_clk = if cpha = 0 then idle, active else active, idle in
  let first = if cpha = 0 then "L" else "SETUP" in
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load ~out:(cs lor idle) first else hold ~out:(cs lor idle) "IDLE");
  ] @ (if cpha = 1 then [ st "SETUP" [] (fun _ -> hold ~out:idle "L") ] else []) @ [
    st "L" [] (fun _ -> shift ~out:l_clk ~osel:1 "H");
    st "H" [CntZero] (fun c -> if c.(0) then hold ~out:h_clk ~osel:1 (if cpha = 0 then "TAIL" else "END")
                       else hold ~out:h_clk ~osel:1 "L");
  ] @ (if cpha = 0 then [ st "TAIL" [] (fun _ -> hold ~out:idle ~osel:1 "END") ] else []) @ [
    st "END" [] (fun _ -> hold ~out:(cs lor idle) ~wait:0 "IDLE");
  ] in
  { pname = Printf.sprintf "spi_tx_m%d_dsl" m; start = "IDLE"; states; msb_first = true; terminals = [] }

(* Mode 0, MSB first: the controller the other tests use. *)
let spi_tx_dsl () = { (spi_tx_mode 0) with pname = "spi_tx_dsl" }

(* ----------------------------------------------------------------- I2C ---- *)
(* Write-only I2C master, fast mode (400 kHz) at 50 MHz, P=1, written
   directly in the DSL — independent of the earlier Python construction even though
   it necessarily targets the same wire protocol (the timing constants below
   are the same real-world I2C minimums already used and validated
   elsewhere in this project, not copied FSM code). Pins: In0=SDA, In1=SCL,
   both open-drain (1=release, static per-pin host config); out bit0=SDA,
   bit1=SCL.
   Host protocol: TX <- addr<<1|0, then each data byte; empty TX at ACK ->
   STOP. Ends in DONE (no TX polling there), host RESTARTs to start a new
   transaction — exactly the convention that makes the deadlock-trap check
   meaningful here: an abort path that forgot to route through DONE would
   be exactly the class of bug this compiler is built to catch before it
   ever runs. *)
let rel = 0b11 and sda0 = 0b10 and scl0 = 0b01 and both0 = 0b00
let hold_t = 20 and setup_t = 50 and high_t = 55 and sta_t = 35 and buf_t = 70
let d c = c - 1                        (* wait field for c cycles at P=1 *)

let i2c_wr_with ?(name = "i2c_wr_dsl") sta_t =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load ~out:rel "STA_A" else hold ~out:rel "IDLE");
    st "STA_A" [] (fun _ -> hold ~out:sda0 ~wait:(d sta_t) "STA_B");
    st "STA_B" [] (fun _ -> hold ~out:both0 ~wait:(d hold_t) "W_LO");
    (* SCL must be low here (the "clock low, data setup" phase) — an earlier
       draft used sda0 (SCL=1) by mistake, driving SCL high a full bit
       early. Only W_HW should raise SCL. *)
    st "W_LO" [] (fun _ -> shift ~out:both0 ~osel:1 ~wait:(d setup_t) "W_HW");
    (* poll_high pattern: release SCL and wait for it, in case the slave is
       clock-stretching; self-loop with wait 0 while it's still held low. *)
    st "W_HW" [In1] (fun c -> if c.(0) then hold ~out:sda0 ~osel:1 ~wait:(d high_t) "W_HC"
                       else hold ~out:sda0 ~osel:1 "W_HW");
    (* Neither branch shifts here: the bit was already shifted out on the
       W_LO row that led into this one. This row only holds SCL low for
       hold_t while deciding where to go next. An earlier draft used SHIFT
       (double-shifting every bit) and the wrong wait constant (setup_t
       instead of hold_t) on the "more bits to send" branch. *)
    st "W_HC" [CntZero] (fun c -> if c.(0) then hold ~out:both0 ~osel:1 ~wait:(d hold_t) "DA_LB"
                          else hold ~out:both0 ~osel:1 ~wait:(d hold_t) "W_LO");
    st "DA_LB" [] (fun _ -> hold ~out:scl0 ~wait:(d setup_t) "DA_HW");
    (* Both branches must drive the same output (rel: release SCL and let
       the slave pull it low if it's stretching). An earlier draft drove
       scl0 (SCL low) on the "still low" branch — the master's own output
       then held the bus low forever, so it could never observe its own
       polled signal go high, regardless of what the slave did. *)
    st "DA_HW" [In1] (fun c -> if c.(0) then hold ~out:rel ~wait:(d high_t) "DA_S"
                        else hold ~out:rel "DA_HW");
    st "DA_S" [In0] (fun c -> if c.(0) then hold ~out:scl0 ~wait:(d hold_t) "P_A"    (* NACK *)
                       else hold ~out:scl0 ~wait:(d hold_t) "WC");                   (* ACK *)
    st "WC" [TxFull] (fun c -> if c.(0) then load ~out:scl0 "W_LO" else hold ~out:scl0 "P_A");
    st "P_A" [] (fun _ -> hold ~out:both0 ~wait:(d setup_t) "P_B");
    st "P_B" [In1] (fun c -> if c.(0) then hold ~out:sda0 ~wait:(d sta_t) "P_C"
                      else hold ~out:sda0 "P_B");
    st "P_C" [] (fun _ -> hold ~out:rel ~wait:(d buf_t) "DONE");
    st "DONE" [] (fun _ -> hold ~out:rel "DONE");
  ] in
  { pname = name; start = "IDLE"; states; msb_first = true; terminals = ["DONE"] }

let i2c_wr_dsl () = i2c_wr_with sta_t

(* Standard mode (100 kHz): the same master at P = 4 (every row 4x longer), with
   the START hold and STOP setup row (sta_t) lengthened from 35 to 55 cycles:
   standard mode needs 4.0 us there, and 35 x 4 x 20 ns is only 2.8 us. At P = 4
   a bit is (20 + 50 + 55) x 80 ns = 10 us, so SCL runs at 100 kHz. *)
let i2c_wr_std () = i2c_wr_with ~name:"i2c_wr_std_dsl" 55

(* --------------------------------------------------------- I2C target (write) *)
(* The other side of i2c_wr_dsl: a write-only I2C TARGET at a fixed 7-bit address.
   Pins: SDA on out[0] in PINMODE 2 (open drain: the core only ever pulls it low,
   to ACK) and read back on IN0 and IN3; SCL is an input on IN1 (the target never
   stretches the clock). Every row lasts one cycle, so the engine follows the
   controller's clock edge by edge at any I2C speed.

   START (SDA falls while SCL is high) and STOP (SDA rises while SCL is high) are
   recognised wherever they can occur, by states that remember the SDA level they
   last saw: IDLE/IGN0 while the bus is not addressed to us, and the high-phase
   states of every address and data bit. The address is compared bit by bit as
   it is clocked in (MSB first, then R/W = 0); any mismatch, including a read
   request, drops to the IGN states without driving SDA, which the controller
   sees as a NACK. After a match, and after every data byte, the core pulls SDA
   low for the ACK clock; each data byte is SAVEd for the host (RX_VALID). *)
let i2c_tgt_dsl ?(addr = 0x2A) () =
  let scl = In1 and sda = In3 in
  let rel = 1 and ack = 0 in                                  (* out[0]: 1 releases SDA, 0 pulls it low *)
  let ign v = if v then "IDLE" else "IGN0" in                 (* not addressed; last SDA level seen *)
  (* the 8 address-phase bits: 7 address bits MSB first, then R/W, which must be 0 *)
  let expect i = if i < 7 then (addr lsr (6 - i)) land 1 = 1 else false in
  let wl i = Printf.sprintf "AL%d" i and wh i = Printf.sprintf "AH%d" i in
  let addr_states = List.concat_map (fun i -> [
      (* SCL low: wait for the rising edge, then compare SDA with the expected bit *)
      st (wl i) [scl; sda] (fun c ->
          if not c.(0) then hold ~out:rel (wl i)
          else if c.(1) = expect i then hold ~out:rel (wh i)
          else hold ~out:rel (ign c.(1)));
      (* SCL high: a falling SCL ends the bit; SDA moving instead is START or STOP *)
      st (wh i) [scl; sda] (fun c ->
          if not c.(0) then hold ~out:(if i = 7 then ack else rel) (if i = 7 then "AKL" else wl (i + 1))
          else if c.(1) = expect i then hold ~out:rel (wh i)
          else if c.(1) then hold ~out:rel "IDLE"               (* SDA rose: STOP *)
          else hold ~out:rel "SW") ])                          (* SDA fell: repeated START *)
      (List.init 8 Fun.id) in
  let states = [
    (* not addressed, SDA last seen high: a fall with SCL high is a START *)
    st "IDLE" [scl; sda] (fun c ->
        if c.(1) then hold ~out:rel "IDLE"
        else if c.(0) then hold ~out:rel "SW" else hold ~out:rel "IGN0");
    (* not addressed, SDA last seen low: a rise with SCL high is a STOP *)
    st "IGN0" [scl; sda] (fun c -> if c.(1) then hold ~out:rel "IDLE" else hold ~out:rel "IGN0");
    (* after a START: wait for SCL to fall before the first address bit *)
    st "SW" [scl] (fun c -> if c.(0) then hold ~out:rel "SW" else hold ~out:rel (wl 0));
  ] @ addr_states @ [
    (* ACK clock: SDA held low while SCL goes high and falls again; then LOAD
       (only to set the bit counter to 8) and receive data *)
    st "AKL" [scl] (fun c -> if c.(0) then hold ~out:ack "AKH" else hold ~out:ack "AKL");
    st "AKH" [scl] (fun c -> if c.(0) then hold ~out:ack "AKH" else load ~out:rel "DL");
    (* data bit: SHIFT SDA in at the rising edge, remembering its level *)
    st "DL" [scl; sda] (fun c ->
        if not c.(0) then hold ~out:rel "DL"
        else shift ~out:rel (if c.(1) then "DH1" else "DH0"));
    st "DH0" [scl; sda] (fun c ->
        if not c.(0) then hold ~out:rel "DF"
        else if c.(1) then hold ~out:rel "IDLE" else hold ~out:rel "DH0");   (* SDA rose: STOP *)
    st "DH1" [scl; sda] (fun c ->
        if not c.(0) then hold ~out:rel "DF"
        else if c.(1) then hold ~out:rel "DH1" else hold ~out:rel "SW");     (* SDA fell: repeated START *)
    (* SCL fell: after the eighth bit save the byte and ACK it *)
    st "DF" [CntZero] (fun c -> if c.(0) then save ~out:ack "AKL" else hold ~out:rel "DL");
  ] in
  { pname = "i2c_tgt_dsl"; start = "IDLE"; states; msb_first = true; terminals = [] }

(* ------------------------------------------------------- Nano-Tick trader *)
(* Fixed 3-byte message ("BUY"), independent of the earlier Python construction.
   ARM waits on CMP, LOADs and starts the first byte; each byte is 8 SHIFTs
   gated on CNT_ZERO, with the LOAD for the next byte on the H row that sees
   CNT_ZERO after the 8th SHIFT (so the message length is fixed by the
   program, not by how full the host keeps the FIFO); after the 3rd byte, wait for CMP to clear (WCLR)
   before re-arming, so a sustained crossing fires once, not repeatedly. *)
let nt_trader_dsl () =
  let states = [
    st "ARM" [Cmp] (fun c -> if c.(0) then load ~out:0 "L1" else hold ~out:cs "ARM");
    st "L1" [] (fun _ -> shift ~osel:1 "H1");
    (* The H state's job is to hold SCK high while keeping the already-
       shifted bit steady on MOSI — the shift itself happens once, on the
       following L state's own fetch. An earlier draft used `shift` here
       too, doubling every bit: SR advanced and CNT decremented twice per
       intended bit, so a byte finished after 4 real clock pulses instead
       of 8, with garbled data. Caught because the SPI decoder never saw a
       complete first byte. *)
    st "H1" [CntZero] (fun c -> if c.(0) then load ~out:sck ~osel:1 "L2" else hold ~out:sck ~osel:1 "L1");
    st "L2" [] (fun _ -> shift ~osel:1 "H2");
    st "H2" [CntZero] (fun c -> if c.(0) then load ~out:sck ~osel:1 "L3" else hold ~out:sck ~osel:1 "L2");
    st "L3" [] (fun _ -> shift ~osel:1 "H3");
    st "H3" [CntZero] (fun c -> if c.(0) then hold ~out:sck ~osel:1 "END" else hold ~out:sck ~osel:1 "L3");
    st "END" [] (fun _ -> hold ~out:cs "WCLR");
    st "WCLR" [Cmp] (fun c -> if c.(0) then hold ~out:cs "WCLR" else hold ~out:cs "ARM");
  ] in
  { pname = "nt_trader_dsl"; start = "ARM"; states; msb_first = true; terminals = [] }

(* ------------------------------------------------------- PS/2 receiver *)
(* A protocol the chip was not designed around: PS/2 device-to-host frames (keyboard or mouse).
   The device drives both lines; the host samples DATA on each CLK falling edge. A frame is a
   start bit (0), 8 data bits LSB first, an ODD parity bit and a stop bit (1).

   The core has no parity hardware, so parity is carried in the state number: every data-bit
   state exists twice, once for "even number of ones so far" and once for "odd", and each sampled
   bit picks which copy comes next. The DSL is plain OCaml, so the 30 bit states are generated by
   a loop instead of written out. A good frame is SAVEd; a bad start, parity or stop bit instead
   raises out[3], which sets the sticky FLAG when CFG.flag_mode is on.

   Pin mapping (host INMAP): DATA -> IN0 (the SHIFT input) and also -> IN3, so a state can branch on
   DATA in slot B while CLK -> IN1 sits in slot A. No row waits: every row is one cycle at P=1, so
   the engine follows the device's clock edge by edge, whatever its speed. *)
let ps2_rx_dsl () =
  let clk = In1 and data = In3 in
  let flag = 0b1000 in
  let bit_h i p = Printf.sprintf "B%d_%s_H" i (if p = 0 then "E" else "O")
  and bit_l i p = Printf.sprintf "B%d_%s_L" i (if p = 0 then "E" else "O") in
  (* bit 0 is always reached with even parity: (0, odd) would be unreachable, and the compiler
     rejects unreachable states, so it is not generated *)
  let bits = List.concat_map (fun i -> List.filter_map (fun p ->
      if i = 0 && p = 1 then None else Some (i, p)) [0; 1]) (List.init 8 Fun.id) in
  let after i p d = let p' = p lxor (if d then 1 else 0) in
    if i < 7 then bit_h (i + 1) p' else Printf.sprintf "PAR_%s_H" (if p' = 0 then "E" else "O") in
  let data_states = List.concat_map (fun (i, p) -> [
      (* wait for CLK high, then for its falling edge *)
      st (bit_h i p) [clk] (fun c -> if c.(0) then hold (bit_l i p) else hold (bit_h i p));
      st (bit_l i p) [clk; data] (fun c ->
          if c.(0) then hold (bit_l i p) else shift (after i p c.(1)));
    ]) bits in
  let par p = let tag = if p = 0 then "E" else "O" in [
      st ("PAR_" ^ tag ^ "_H") [clk] (fun c -> if c.(0) then hold ("PAR_" ^ tag ^ "_L") else hold ("PAR_" ^ tag ^ "_H"));
      (* odd parity: ones in data + parity bit must be odd *)
      st ("PAR_" ^ tag ^ "_L") [clk; data] (fun c ->
          if c.(0) then hold ("PAR_" ^ tag ^ "_L")
          else if (p = 1) <> c.(1) then hold "STOP_H" else hold "ERR");
    ] in
  let states = [
    (* CLK falling with DATA low is a start bit *)
    st "IDLE" [clk; data] (fun c ->
        if c.(0) then hold "IDLE" else if c.(1) then hold "ERR" else hold (bit_h 0 0));
  ] @ data_states @ par 0 @ par 1 @ [
    st "STOP_H" [clk] (fun c -> if c.(0) then hold "STOP_L" else hold "STOP_H");
    st "STOP_L" [clk; data] (fun c ->
        if c.(0) then hold "STOP_L" else if c.(1) then save "REL" else hold "ERR");
    st "ERR" [] (fun _ -> hold ~out:flag "REL");
    (* wait for CLK to be released before looking for the next start bit *)
    st "REL" [clk] (fun c -> if c.(0) then hold "IDLE" else hold "REL");
  ] in
  { pname = "ps2_rx_dsl"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* ---------------------------------------------------------- negative controls *)

(* An unreachable state: FERR2 is declared but nothing ever transitions to it. *)
let bad_unreachable () =
  let states = [
    st "IDLE" [In0] (fun c -> if c.(0) then hold "IDLE" else hold "IDLE");
    st "FERR2" [] (fun _ -> hold "IDLE");
  ] in
  { pname = "bad_unreachable"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* A genuine deadlock trap: TRAP can be entered (on tx_full) but has no edge
   back to IDLE at all — exactly the class of bug the I2C abort path had
   before the spec's DONE/RESTART convention (a state the host can never
   recover the engine from). *)
let bad_deadlock () =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load "TRAP" else hold "IDLE");
    st "TRAP" [] (fun _ -> hold "TRAP");
  ] in
  { pname = "bad_deadlock"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* A subtler trap: A and B form a cycle with no edge leaving it, even though
   both are reachable from IDLE. Catches traps that aren't a single
   self-loop. *)
let bad_deadlock_cycle () =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load "A" else hold "IDLE");
    st "A" [] (fun _ -> hold "B");
    st "B" [] (fun _ -> hold "A");
  ] in
  { pname = "bad_deadlock_cycle"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* A row that references a state name never declared. *)
let bad_undeclared_target () =
  let states = [ st "IDLE" [] (fun _ -> hold "NOWHERE") ] in
  { pname = "bad_undeclared_target"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* ------------------------------------------------------------- SPI target *)
(* The other side of spi_tx_dsl: a mode 0, MSB-first SPI TARGET (slave), full duplex.
   Pins: IN0 = MOSI, IN1 = SCK, IN3 = CS_n (active low); MISO = out[0] in PINMODE 3, so it is driven only in
   rows whose dir[0] = 1 and is released while CS_n is high, as a shared bus needs.
   Host side: push the reply bytes into the TX FIFO BEFORE CS_n falls; read each received byte with READ_SCR.
   How the byte is exchanged: SHIFT samples MOSI and, in the same op, moves the next outgoing bit onto OBIT.
   So the byte is pre-shifted once when CS_n falls (LOAD, then one SHIFT that shows bit 7 on MISO before the first
   clock edge). After that every rising SCK edge samples MOSI and puts the next MISO bit on the wire right after
   the edge, which a mode 0 master samples correctly at the following edge. Nine shifts per byte in total: the one
   junk bit sampled by the pre-shift is pushed out of SR by the eighth, so SR then holds exactly the received
   byte. The eight bit positions are unrolled (two states each), so no bit counter is needed and every state
   can watch CS_n: dropping CS_n in mid-byte returns to IDLE. After the last bit the byte is SAVEd and the next
   one is loaded for another byte in the same CS_n frame. An empty FIFO repeats the last byte sent. *)
let spi_tgt_dsl () =
  let sck = In1 and csn = In3 in
  let act = 0b0001 in                          (* dir[0]: drive MISO *)
  let wh i = Printf.sprintf "WH%d" i and wl i = Printf.sprintf "WL%d" i in
  let bit_states = List.concat_map (fun i -> [
      (* wait for the rising edge: sample MOSI and update MISO *)
      st (wh i) [sck; csn] (fun c ->
          if c.(0) then shift ~osel:1 ~dir:act (wl i)
          else if c.(1) then hold "IDLE"
          else hold ~osel:1 ~dir:act (wh i));
      (* wait for the falling edge; after the last bit, save the byte *)
      st (wl i) [sck; csn] (fun c ->
          if not c.(0) then
            (if i = 7 then save ~osel:1 ~dir:act "NEXT" else hold ~osel:1 ~dir:act (wh (i + 1)))
          else if c.(1) then hold "IDLE"
          else hold ~osel:1 ~dir:act (wl i));
    ]) (List.init 8 Fun.id) in
  let states = [
    st "IDLE" [csn] (fun c -> if c.(0) then hold "IDLE" else load ~dir:act "PRE");
    st "PRE" [] (fun _ -> shift ~osel:1 ~dir:act "WH0");
    st "NEXT" [csn] (fun c -> if c.(0) then hold "IDLE" else load ~osel:1 ~dir:act "PRE");
  ] @ bit_states in
  { pname = "spi_tgt_dsl"; start = "IDLE"; states; msb_first = true; terminals = [] }

(* ------------------------------------------------------- JTAG IDCODE reader *)
(* A JTAG host (IEEE 1149.1) that reads a target's 32-bit IDCODE, a protocol the
   chip was not designed around. out[0] = TCK, out[1] = TMS, out[2] = TDI (held
   at 1); TDO comes in on IN0. The target samples TMS and TDI on TCK's rising
   edge and changes TDO on the falling edge, so every pulse is a low row (TMS set
   for the coming rising edge) then a high row, and each data bit is SHIFTed in
   at the falling edge that follows its rising edge: the 2-flop input
   synchronizer means the sample is the TDO the target showed during the high
   phase, before it changes.

   Sequence: at least five TCK pulses with TMS = 1 (Test-Logic-Reset from any
   TAP state, which also selects IDCODE), then TMS 0, 1, 0, 0 (Run-Test/Idle,
   Select-DR-Scan, Capture-DR, Shift-DR), 32 data pulses LSB first with TMS = 1
   on the last (Exit1-DR), then TMS 1, 0 (Update-DR, Run-Test/Idle). Each byte is
   SAVEd as it completes, so the host reads four bytes with READ_SCR.

   The reset loop uses LOAD only to set the bit counter (9 pulses). Bytes 0 to 2
   loop on CNT_ZERO, read in the high-phase state because that is the first fetch
   after the falling-edge SHIFT; when it is 0 that state stays low and SAVEs
   instead of starting a ninth pulse. Byte 3 is unrolled because the counter
   cannot flag the eighth bit before its rising edge, where TMS must already be 1. *)
let jtag_idcode_dsl () =
  let tck = 0b001 and tms = 0b010 and tdi = 0b100 in
  let lo ?(t = 0) () = tdi lor (if t = 1 then tms else 0) in       (* TCK low *)
  let hi ?(t = 0) () = tck lor lo ~t () in                               (* TCK high *)
  let hw = 9 in                                                    (* half period: 10 cycles at P = 1 *)
  let byte_states j next_byte = [
      (* low phase before the byte's first rising edge: reset CNT to 8 *)
      st (Printf.sprintf "LD%d" j) [] (fun _ -> load ~out:(lo ()) ~wait:hw (Printf.sprintf "H%d" j));
      (* rising edge, unless the eighth bit was just shifted: then stay low and
         save the byte (the counter is read here, after the falling-edge shift) *)
      st (Printf.sprintf "H%d" j) [CntZero] (fun c ->
          if c.(0) then save ~out:(lo ()) ~wait:hw next_byte
          else hold ~out:(hi ()) ~wait:hw (Printf.sprintf "L%d" j));
      (* falling edge: sample the bit the target showed while TCK was high *)
      st (Printf.sprintf "L%d" j) [] (fun _ -> shift ~out:(lo ()) ~wait:hw (Printf.sprintf "H%d" j));
    ] in
  let b3 i = Printf.sprintf "B3H%d" i and b3l i = Printf.sprintf "B3L%d" i in
  let last_byte = List.concat_map (fun i ->
      let t = if i = 7 then 1 else 0 in
      [ st (b3 i) [] (fun _ -> hold ~out:(hi ~t ()) ~wait:hw (b3l i));
        (* the falling edge after bit 24+i: sample it; TMS for the next rising
           edge is 1 only before bit 31 *)
        st (b3l i) [] (fun _ ->
            if i = 7 then shift ~out:(lo ~t:1 ()) ~wait:hw "UPD_H"
            else shift ~out:(lo ~t:(if i = 6 then 1 else 0) ()) ~wait:hw (b3 (i + 1))) ])
      (List.init 8 Fun.id) in
  let nav = [ (* TMS for the rising edges after reset: 0 1 0 0 *)
      ("N0", 0, "N1"); ("N1", 1, "N2"); ("N2", 0, "N3"); ("N3", 0, "LD0") ] in
  let nav_states = List.concat_map (fun (n, t, next) -> [
      st (n ^ "L") [] (fun _ -> hold ~out:(lo ~t ()) ~wait:hw (n ^ "H"));
      st (n ^ "H") [] (fun _ -> hold ~out:(hi ~t ()) ~wait:hw (next ^ if next = "LD0" then "" else "L")) ])
      nav in
  let states = [
    st "RST" [] (fun _ -> load ~out:(lo ~t:1 ()) ~wait:hw "RH");
    st "RH" [] (fun _ -> hold ~out:(hi ~t:1 ()) ~wait:hw "RL");
    st "RL" [CntZero] (fun c ->
        if c.(0) then hold ~out:(lo ()) ~wait:hw "N0H"
        else shift ~out:(lo ~t:1 ()) ~wait:hw "RH");
  ] @ List.tl nav_states
    @ byte_states 0 "LD1" @ byte_states 1 "LD2" @ byte_states 2 (b3 0)
    @ last_byte
    @ [ st "UPD_H" [] (fun _ -> hold ~out:(hi ~t:1 ()) ~wait:hw "SAV");   (* rising: Exit1-DR -> Update-DR *)
        st "SAV" [] (fun _ -> save ~out:(lo ()) ~wait:hw "RTI_H");         (* byte 3 complete *)
        st "RTI_H" [] (fun _ -> hold ~out:(hi ()) ~wait:hw "DONE");       (* rising: Update-DR -> Run-Test/Idle *)
        st "DONE" [] (fun _ -> hold ~out:(lo ()) "DONE") ] in
  { pname = "jtag_idcode_dsl"; start = "RST"; states; msb_first = false; terminals = ["DONE"] }

(* ------------------------------------------------------------- SWD read *)
(* An SWD host (ARM Debug Interface v5), a two-wire debug port with one
   bidirectional data line, which the chip was not designed around. out[0] =
   SWDIO on a PINMODE 3 pin (driven only in rows with dir[0] = 1, so `osel` can
   put OBIT on it), out[1] = SWCLK; SWDIO is read back on IN0. out[3] raises FLAG
   (flag mode) when the target does not answer OK.

   The target samples SWDIO on SWCLK's rising edge and drives its bits just
   after a rising edge; the host changes SWDIO while SWCLK is low and samples
   the target's bits in the low phase, just before the next rising edge.

   Sequence: line reset (54 clocks with SWDIO high), 2 idle clocks (low), the
   8-bit request the host pushed into the TX FIFO (for example 0xA5 = read
   DPIDR), one turnaround clock with SWDIO released, the 3-bit ACK checked
   bit by bit (OK = 1, 0, 0; anything else raises FLAG, keeps clocking with SWDIO
   released for the rest of the ACK and the turnaround, then idles), 32
   data bits LSB first saved one byte at a time, the parity bit saved for the
   host to check, one turnaround clock, then 8 idle clocks driving low.
   Every row from the request's park bit to the end of the parity bit releases
   SWDIO; the host drives it everywhere else. *)
let swd_read_dsl () =
  let io = 0b0001 and clk = 0b0010 and flg = 0b1000 in
  let drv = 0b0001 in                                             (* dir[0]: the host drives SWDIO *)
  let hw = 9 in                                                   (* half period: 10 cycles at P = 1 *)
  let row ?(out = 0) ?(osel = 0) ~dir op next = { next; wait = hw; out; osel; op; dir } in
  let lo_d ?(out = 0) op next = row ~out ~dir:drv op next in                 (* SWCLK low, driving *)
  let hi_d ?(out = 0) ?(osel = 0) next = row ~out:(clk lor out) ~osel ~dir:drv Hold next in
  let lo_r ?(out = 0) op next = row ~out ~dir:0 op next in                   (* SWCLK low, released *)
  let hi_r next = row ~out:clk ~dir:0 Hold next in
  (* line reset: 6 rounds of 9 clocks with SWDIO high; LOAD only refills the bit counter *)
  let rst k = Printf.sprintf "R%dH" k and rstl k = Printf.sprintf "R%dL" k in
  let reset = List.concat_map (fun k ->
      let next = if k = 5 then "I0H" else rst (k + 1) in
      [ st (rst k) [] (fun _ -> hi_d ~out:io (rstl k));
        st (rstl k) [CntZero] (fun c ->
            if c.(0) then (if k = 5 then lo_d Hold next else lo_d ~out:io Load next)
            else lo_d ~out:io Shift (rst k)) ])
      (List.init 6 Fun.id) in
  let ack i ok next = [
      st (Printf.sprintf "A%dL" i) [] (fun _ -> lo_r Hold (Printf.sprintf "A%dH" i));
      (* the bit the target shows now decides: rising edge for the next bit, or abort *)
      st (Printf.sprintf "A%dH" i) [In0] (fun c ->
          if c.(0) = ok then hi_r next else lo_r ~out:flg Hold (Printf.sprintf "X%dH" (3 - i))) ] in
  let data j next = [
      st (Printf.sprintf "D%dLD" j) [] (fun _ -> lo_r Load (Printf.sprintf "D%dL" j));
      (* low phase: sample this bit, or after the eighth save the byte *)
      st (Printf.sprintf "D%dL" j) [CntZero] (fun c ->
          if c.(0) then lo_r Save next else lo_r Shift (Printf.sprintf "D%dH" j));
      st (Printf.sprintf "D%dH" j) [] (fun _ -> hi_r (Printf.sprintf "D%dL" j)) ] in
  let states =
    [ st "RST" [] (fun _ -> lo_d ~out:io Load (rst 0)) ] @ reset
    @ [ (* two idle clocks with SWDIO low, then LOAD the request byte *)
        st "I0H" [] (fun _ -> hi_d "I0L");
        st "I0L" [] (fun _ -> lo_d Hold "I1H");
        st "I1H" [] (fun _ -> hi_d "QLD");
        st "QLD" [] (fun _ -> lo_d Load "QL");
        (* request: each bit set at the falling edge (OBIT on SWDIO), sampled by the target on the rising edge *)
        st "QL" [CntZero] (fun c ->
            if c.(0) then lo_r Hold "TRH" else row ~osel:1 ~dir:drv Shift "QH");
        st "QH" [] (fun _ -> hi_d ~osel:1 "QL");
        st "TRH" [] (fun _ -> hi_r "A0L") ]                        (* turnaround: the target drives ACK after this edge *)
    @ ack 0 true "A1L" @ ack 1 false "A2L" @ ack 2 false "D0LD"
    @ data 0 "D1LD" @ data 1 "D2LD" @ data 2 "D3LD" @ data 3 "PL"
    @ [ st "PL" [] (fun _ -> lo_r Shift "PH");                      (* sample the parity bit *)
        st "PH" [] (fun _ -> hi_r "PSAV");                          (* turnaround: the target releases SWDIO *)
        st "PSAV" [] (fun _ -> lo_d Save "ILD");                    (* host drives again; parity to SCR bit 7 *)
        (* abort: the target still drives the rest of its ACK, then one turnaround
           clock; keep clocking with SWDIO released until it has let go *)
        st "X3H" [] (fun _ -> hi_r "X3L"); st "X3L" [] (fun _ -> lo_r Hold "X2H");
        st "X2H" [] (fun _ -> hi_r "X2L"); st "X2L" [] (fun _ -> lo_r Hold "X1H");
        st "X1H" [] (fun _ -> hi_r "ILD");
        st "ILD" [] (fun _ -> lo_d Load "IL");
        st "IL" [CntZero] (fun c -> if c.(0) then lo_d Hold "DONE" else lo_d Shift "IH");
        st "IH" [] (fun _ -> hi_d "IL");
        st "DONE" [] (fun _ -> lo_d Hold "DONE") ] in
  { pname = "swd_read_dsl"; start = "RST"; states; msb_first = false; terminals = ["DONE"] }

(* ------------------------------------------- half-duplex single-wire UART (v1.1) *)
(* One wire: out[0] on a PINMODE 3 pin, read back through IN0. Send one request
   byte from the FIFO while driving the wire (dir[0] = 1 on the start, data and
   stop bits), release it, receive one reply byte on the same wire and SAVE it,
   then wait one more bit period before idling so a fresh request can't start
   while the far end is still in its stop bit. Every other row releases the
   wire. The receive side uses LOAD only to set the bit counter, so the host
   must push the next request after the reply arrives (LOAD would consume it).
   No reply at all leaves the engine in RIDLE; the host recovers with RESTART. *)
let hd_uart_dsl () =
  let half = bp / 2 - 1 in
  let states = [
    st "TIDLE" [TxFull] (fun c -> if c.(0) then load ~dir:1 ~wait:bw "TDATA" else hold ~out:1 "TIDLE");
    st "TDATA" [CntZero] (fun c -> if c.(0) then hold ~out:1 ~dir:1 ~wait:bw "RIDLE"
                           else shift ~out:1 ~osel:1 ~dir:1 ~wait:bw "TDATA");
    st "RIDLE" [In0] (fun c -> if c.(0) then hold "RIDLE" else load ~wait:half "RCHK");
    st "RCHK" [In0] (fun c -> if c.(0) then hold "RIDLE" else hold ~wait:bw "RDATA");
    st "RDATA" [In0; CntZero] (fun c ->
        if c.(1) then (if c.(0) then save ~wait:bw "TIDLE" else hold "RFERR")
        else shift ~wait:bw "RDATA");
    st "RFERR" [In0] (fun c -> if c.(0) then hold "TIDLE" else hold "RFERR");
  ] in
  { pname = "hd_uart_dsl"; start = "TIDLE"; states; msb_first = false; terminals = [] }

let bad_dir_range () =
  let states = [ st "IDLE" [] (fun _ -> hold ~dir:16 "IDLE") ] in
  { pname = "bad_dir_range"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* 65 states in a ring: one more than the chip's 6-bit state field holds. *)
let bad_too_many_states () =
  let name i = Printf.sprintf "S%d" i in
  let states = List.init 65 (fun i -> st (name i) [] (fun _ -> hold (name ((i + 1) mod 65)))) in
  { pname = "bad_too_many_states"; start = "S0"; states; msb_first = false; terminals = [] }

(* A wait field out of range. *)
let bad_wait_range () =
  let states = [ st "IDLE" [] (fun _ -> hold ~wait:999 "IDLE") ] in
  { pname = "bad_wait_range"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* A legitimate DONE-style terminal (declared, host-recoverable) sitting
   right next to a genuine, undeclared trap. The `terminals` mechanism must
   not paper over the real bug just because the program also has a correct
   terminal — the two states are unrelated, and only ONE of them is
   supposed to be unreachable-by-the-FSM-alone. *)
let bad_trap_beside_real_terminal () =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load "WORKING" else hold "IDLE");
    st "WORKING" [CntZero] (fun c -> if c.(0) then hold "DONE" else hold "TRAP");
    st "DONE" [] (fun _ -> hold "DONE");     (* legitimate: host RESTARTs this *)
    st "TRAP" [] (fun _ -> hold "TRAP");     (* bug: nothing recovers this, and it isn't declared *)
  ] in
  { pname = "bad_trap_beside_real_terminal"; start = "IDLE"; states; msb_first = false;
    terminals = ["DONE"] }

(* The same program, but with the real trap ALSO (wrongly) declared as a
   terminal. This must still compile — declaring a terminal is a claim the
   compiler trusts, not one it can check — which is exactly why getting the
   declaration right is the person's responsibility, not the tool's. This
   isn't a `bad_*` control: it's expected to succeed, and demonstrates the
   trust boundary rather than testing a rejection. *)
let trusts_bad_terminal_declaration () =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load "WORKING" else hold "IDLE");
    st "WORKING" [CntZero] (fun c -> if c.(0) then hold "DONE" else hold "TRAP");
    st "DONE" [] (fun _ -> hold "DONE");
    st "TRAP" [] (fun _ -> hold "TRAP");
  ] in
  { pname = "trusts_bad_terminal_declaration"; start = "IDLE"; states; msb_first = false;
    terminals = ["DONE"; "TRAP"] }

(* Three inputs at one state: neither slot can hold all of them. *)
let bad_too_many_inputs () =
  let states = [
    st "IDLE" [In0; In1; In2] (fun _ -> hold "IDLE");
  ] in
  { pname = "bad_too_many_inputs"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* The remaining static checks, one control each (docs/toolchain.md, "What the compiler checks"). *)
let bad_duplicate_state () =
  let states = [ st "IDLE" [] (fun _ -> hold "IDLE"); st "IDLE" [] (fun _ -> hold "IDLE") ] in
  { pname = "bad_duplicate_state"; start = "IDLE"; states; msb_first = false; terminals = [] }

let bad_undeclared_start () =
  let states = [ st "IDLE" [] (fun _ -> hold "IDLE") ] in
  { pname = "bad_undeclared_start"; start = "BEGIN"; states; msb_first = false; terminals = [] }

(* IN0 and IN1 are both slot-A sources, so they cannot go in different slots. *)
let bad_same_slot () =
  let states = [ st "IDLE" [In0; In1] (fun _ -> hold "IDLE") ] in
  { pname = "bad_same_slot"; start = "IDLE"; states; msb_first = false; terminals = [] }

let bad_out_range () =
  let states = [ st "IDLE" [] (fun _ -> hold ~out:16 "IDLE") ] in
  { pname = "bad_out_range"; start = "IDLE"; states; msb_first = false; terminals = [] }

let bad_osel_range () =
  let states = [ st "IDLE" [] (fun _ -> hold ~osel:2 "IDLE") ] in
  { pname = "bad_osel_range"; start = "IDLE"; states; msb_first = false; terminals = [] }

let bad_undeclared_terminal () =
  let states = [ st "IDLE" [] (fun _ -> hold "IDLE") ] in
  { pname = "bad_undeclared_terminal"; start = "IDLE"; states; msb_first = false; terminals = ["DONE"] }

(* ================================================== 10BASE-T Ethernet (docs/ethernet.md) *)
(* All of these assume a 40 MHz chip clock: one bit time is 100 ns = 4 cycles and one Manchester half bit is
   50 ns = 2 cycles. At the 50 MHz signoff clock a half bit would be 2.5 cycles, which whole rows cannot make.
   Line pins of the transmitting core: out[0] = TD+, out[1] = TD-. "HI" is TD+ above TD- (IEEE 802.3 7.3.1.1). *)
let eth_hi = 0b01 and eth_lo = 0b10 and eth_idle = 0b00

(* Core 0 as a timer for core 1. The cores are linked by the comparator CMP = VALID0 & (SCR0 < THRESH), which only
   core 1 can branch on, so the core that needs a counter (core 1) borrows core 0 as one. Core 0 raises CMP by
   SAVEing a byte below THRESH and drops it by SHIFTing that byte left once (MSB first) and SAVEing again:
   with THRESH = 0x80 and a byte in 0x40..0x7F the shifted value is >= 0x80 whatever IN0 reads. *)

(* ---- link pulse timer (core 0, P = 256, MSB first, THRESH = 0x80, one byte 0x40..0x7F pushed at setup) ----
   CMP is high for the S and D rows and low for the rest of the period. The period is fixed by the table:
   (196 + 256 + 255 + 1) + 7 x 256 = 2500 row units of P = 256 cycles = 640 000 cycles = 16.000 ms at 40 MHz.
   The seven long rows are one state looping on the bit counter (LOAD sets it to 8, the D row and each W row
   shift once). The start state is W with the counter at 0, so the first row is the LOAD. After the setup byte
   is popped the FIFO is empty and LOAD reloads the same byte for ever, so nothing further is needed from the
   host. Until that byte is pushed LOAD returns 0, CMP stays high and no pulse is made. (A separate "wait for
   the byte" state would never be re-entered; the compiler rejects that as a deadlock trap.) *)
let nlp_timer_dsl () =
  let states = [
    st "S" [] (fun _ -> save ~wait:255 "D");
    st "D" [] (fun _ -> shift ~wait:254 "E");
    st "E" [] (fun _ -> save "W");
    st "W" [CntZero] (fun c -> if c.(0) then load ~wait:195 "S" else shift ~wait:255 "W");
  ] in
  { pname = "nlp_timer_dsl"; start = "W"; states; msb_first = true; terminals = [] }

(* ---- link pulse generator (core 1, P = 1): one 4-cycle (100 ns) HI pulse per rising edge of CMP ---- *)
let nlp_pulse_dsl () =
  let states = [
    st "IDLE" [Cmp] (fun c -> if c.(0) then hold ~out:eth_hi ~wait:3 "REL" else hold ~out:eth_idle "IDLE");
    st "REL" [Cmp] (fun c -> if c.(0) then hold ~out:eth_idle "REL" else hold ~out:eth_idle "IDLE");
  ] in
  { pname = "nlp_pulse_dsl"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* ---- frame gate (core 0, P = 1, MSB first, THRESH = 0x80): CMP high for a fixed time per pushed byte ----
   The transmitter has no counter that could count the 62 bits of preamble, so core 0 times them: one byte
   0x40..0x7F pushed into core 0's FIFO raises CMP for eth_gate_w + 2 = 242 cycles (the ARM row and one more). The transmitter loops on its
   preamble square wave while CMP is high; it samples CMP every 8 cycles, so the gate edge has +-4 cycles of
   margin and is placed in the middle. *)
let eth_gate_w = 240
let eth_gate_dsl () =
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load "ARM" else hold "IDLE");
    st "ARM" [] (fun _ -> save ~wait:eth_gate_w "DROP");
    st "DROP" [] (fun _ -> shift "END");
    st "END" [] (fun _ -> save "IDLE");
  ] in
  { pname = "eth_gate_dsl"; start = "IDLE"; states; msb_first = true; terminals = [] }

(* ---- Manchester transmitter at 10 Mb/s (core 1, P = 1, LSB first) ----
   Frame: preamble and SFD (IEEE 802.3 3.2.1, 3.2.2: 62 bits 1010...10 then 11), the bytes in the TX FIFO LSB
   first (3.3), then the start of idle: HI for eth_etd cycles (14.3.1.2.1). A 1 is LO then HI, a 0 is HI then LO
   (7.3.1.1). Every row is 2 or 4 cycles, so every edge falls on a 50 ns grid.
   The preamble 1010...10 is a square wave of 4-cycle rows (PH, PL), repeated while CMP is high: 31 times.
   The last two bits (1, 1) are the rows T1..T3; T2 LOADs the first byte and T3 SHIFTs its first bit out.
   Data: a bit needs a row per half, and each row's level depends on the bit, so a state reads OBIT (slot B).
   CNT_ZERO is in slot B too, so the same state cannot also ask "was that the last bit?". The eight bit positions
   are therefore unrolled (F0/S0 .. F7/S7) and no counter is used; F7 reads OBIT with TX_FULL (slot A) to load the
   next byte or end the frame. F rows HOLD (F7 LOADs the next byte when one is waiting), S rows SHIFT the next bit out. *)
let eth_etd = 12                           (* start of idle: 12 cycles = 300 ns HI *)
let eth_tx_dsl () =
  let first b = if b then eth_lo else eth_hi and second b = if b then eth_hi else eth_lo in
  let f i = Printf.sprintf "F%d" i and s i = Printf.sprintf "S%d" i in
  let bit_states = List.concat_map (fun i -> [
      st (f i) [Obit] (fun c -> hold ~out:(first c.(0)) ~wait:1 (s i));
      st (s i) [Obit] (fun c -> shift ~out:(second c.(0)) ~wait:1 (f (i + 1)));
    ]) (List.init 7 Fun.id) in
  let states = [
    st "IDLE" [Cmp] (fun c -> if c.(0) then hold ~out:eth_lo ~wait:1 "PH" else hold ~out:eth_idle "IDLE");
    st "PH" [] (fun _ -> hold ~out:eth_hi ~wait:3 "PL");
    st "PL" [Cmp] (fun c -> hold ~out:eth_lo ~wait:3 (if c.(0) then "PH" else "T1"));
    st "T1" [] (fun _ -> hold ~out:eth_hi ~wait:1 "T2");
    st "T2" [] (fun _ -> load ~out:eth_lo ~wait:1 "T3");
    st "T3" [] (fun _ -> shift ~out:eth_hi ~wait:1 "F0");
  ] @ bit_states @ [
    st "F7" [TxFull; Obit] (fun c ->
        if c.(0) then load ~out:(first c.(1)) ~wait:1 "S7" else hold ~out:(first c.(1)) ~wait:1 "S7E");
    st "S7" [Obit] (fun c -> shift ~out:(second c.(0)) ~wait:1 "F0");
    st "S7E" [Obit] (fun c -> hold ~out:(second c.(0)) ~wait:1 "ETD");
    st "ETD" [] (fun _ -> hold ~out:eth_hi ~wait:(eth_etd - 1) "IDLE");
  ] in
  { pname = "eth_tx_dsl"; start = "IDLE"; states; msb_first = false; terminals = [] }

(* ---- frame-start (SFD) detector (one core, P = 1): IN0 = the receive line as a logic level, out[0] = pulse ----
   Every row is one cycle, so the core samples the line every 25 ns: 4 samples per bit. It measures runs of equal
   samples. In the preamble every run is one bit time (nominally 4 samples); the SFD ends ...L(100 ns) H(50) L(50)
   H(50), so the first short LOW run marks the frame start. With edges anywhere against the sample clock a 100 ns
   run reads 3..5 samples and a 50 ns run 1..3, so a run of 3 is ambiguous on its own. The pair is not: two shorts
   span 100 ns (3..5 samples in total), two longs 200 ns (7..9). The rule, applied when a LOW run ends:
       frame start  <=>  low <= 2,  or  low = 3 and the HIGH run before it was <= 2.
   It only applies when "locked": 8 valid long runs in a row since the last violation, counted with the bit
   counter (LOAD = 8, one SHIFT per long run, CNT_ZERO = locked). The state number holds the run length; the HIGH
   run's class is kept by entering one of three LOW chains (L: after a long, LA: after a 3, LS: after a short).
   After the pulse the core skips the rest of the frame (FH/FL) until the line has been low for 8 samples. *)
let eth_sfd_delay = 2                      (* DET row: cycles between the decision and the pulse row *)
let eth_sfd_dsl () =
  let h n = Printf.sprintf "H%d" n and l n = Printf.sprintf "L%d" n in
  let ls n = Printf.sprintf "LS%d" n and la n = Printf.sprintf "LA%d" n and fl n = Printf.sprintf "FL%d" n in
  let hi_states = List.map (fun n ->
      st (h n) [In0; CntZero] (fun c ->
          if c.(0) then (if n < 5 then hold (h (n + 1)) else load "HO")      (* still high; 6 highs: not preamble *)
          else if n <= 2 then (if c.(1) then hold (ls 1) else load (l 1))     (* short high: SFD candidate if locked *)
          else if n = 3 then shift (if c.(1) then la 1 else l 1)              (* 3: long, or short if a short low follows *)
          else shift (l 1))) [1; 2; 3; 4; 5] in
  let lo_states = List.map (fun n ->
      st (l n) [In0] (fun c ->
          if not c.(0) then (if n < 5 then hold (l (n + 1)) else load "LI")   (* 6 lows: idle *)
          else if n >= 3 then shift (h 1) else load (h 1))) [1; 2; 3; 4; 5] in  (* a short low after a long high: violation *)
  let ls_states = List.map (fun n ->
      st (ls n) [In0] (fun c ->
          if c.(0) then hold "DET" else if n < 3 then hold (ls (n + 1)) else load (l 4))) [1; 2; 3] in
  let la_states = List.map (fun n ->
      st (la n) [In0] (fun c ->
          if c.(0) then hold "DET" else if n < 2 then hold (la (n + 1)) else hold (l 3))) [1; 2] in
  let fl_states = List.map (fun n ->
      st (fl n) [In0] (fun c ->
          if c.(0) then hold "FH" else if n < 7 then hold (fl (n + 1)) else load "LI")) [1; 2; 3; 4; 5; 6; 7] in
  let states = [
    (* idle, and the start state: LOAD on every row keeps CNT at 8 (not locked); the counter is 0 after RUN *)
    st "LI" [In0] (fun c -> if c.(0) then load (h 1) else load "LI");
    st "HO" [In0] (fun c -> if c.(0) then hold "HO" else hold (l 1));
  ] @ hi_states @ lo_states @ ls_states @ la_states @ [
    st "DET" [] (fun _ -> hold ~wait:(eth_sfd_delay - 1) "PUL");
    st "PUL" [] (fun _ -> hold ~out:1 ~wait:3 "FH");
    st "FH" [In0] (fun c -> if c.(0) then hold "FH" else hold (fl 1));
  ] @ fl_states in
  { pname = "eth_sfd_dsl"; start = "LI"; states; msb_first = false; terminals = [] }

(* ============================================= Ethernet MAC transmitter over MII (docs/ethernet.md) *)
(* The standard split: a PHY chip does the line (Manchester code, link pulses, drive); the MAC hands it the frame
   as 4-bit nibbles on TXD[3:0] with TX_EN, sampled by the PHY on the rising edge of its TX_CLK, 2.5 MHz at
   10 Mb/s (IEEE 802.3 clause 22). A nibble lasts 400 ns = 20 cycles of the 50 MHz signoff clock.

   The frame is not sent from the FIFO (3 bytes) but compiled INTO THE TABLE: a program is plain OCaml data, so a
   function turns a frame into states. Equal nibbles in a row share one row with a longer wait, and the host
   loads a new frame by loading a new table.

   One core, P = 1: IN1 = TX_CLK, out[3:0] = TXD[3:0]. TX_EN comes from the other core, which copies CMP to a pin
   (mii_txen_dsl): this core raises CMP with a SAVE three cycles before the first nibble and lowers it three
   cycles before the end of the last, which makes TX_EN and TXD change in the same cycle.

   Using all four rows of a state. A state with no inputs wastes three of its four rows. Here the sequence
   states read TX_FULL (slot A) and CNT_ZERO (slot B), which the program itself moves by its own operations, so
   they act as two extra state bits ("pages") and one state serves up to three steps of the frame:
     page 0: TX_FULL = 1, CNT_ZERO = 0   from the start (the first LOAD set the counter to 8)
     page 1: TX_FULL = 1, CNT_ZERO = 1   after 8 SHIFTs, done in the last 8 rows of page 0
     page 2: TX_FULL = 0, CNT_ZERO = 0   after a second LOAD, in the last row of page 1
   The host pushes two bytes, 0x40 then 0xFF, while the core is stopped, and then sets RUN. THRESH = 0x80: the
   first SAVE stores 0x40 (CMP high), the last stores 0xFF (CMP low). *)
let mii_nib = 20                           (* cycles per nibble at 50 MHz *)
let mii_align = 4                          (* cycles between seeing TX_CLK rise and the SAVE row *)
let mii_skew = 3                           (* a SAVE reaches the TX_EN pin 3 cycles after a row's own outputs *)

let crc32 bytes =
  let c = List.fold_left (fun c b ->
      let c = ref (c lxor b) in
      for _ = 1 to 8 do c := if !c land 1 = 1 then (!c lsr 1) lxor 0xEDB88320 else !c lsr 1 done; !c)
      0xFFFFFFFF bytes in
  c lxor 0xFFFFFFFF

(* destination .. payload, padded to 60 bytes, with the frame check sequence appended (least significant byte first) *)
let eth_frame ~dst ~src ~ethertype payload =
  let body = dst @ src @ [ethertype lsr 8; ethertype land 255] @ payload in
  let body = body @ List.init (max 0 (60 - List.length body)) (fun _ -> 0) in
  let c = crc32 body in
  body @ List.init 4 (fun i -> (c lsr (8 * i)) land 255)

let eth_mac = [0x02; 0; 0; 0; 0; 0x01] and eth_ip = [10; 0; 0; 1]
let eth_bcast = [0xFF; 0xFF; 0xFF; 0xFF; 0xFF; 0xFF]

(* a gratuitous ARP request: "10.0.0.1 is at 02:00:00:00:00:01", to everyone *)
let eth_arp_frame () =
  eth_frame ~dst:eth_bcast ~src:eth_mac ~ethertype:0x0806
    ([0; 1; 8; 0; 6; 4; 0; 1] @ eth_mac @ eth_ip @ [0; 0; 0; 0; 0; 0] @ eth_ip)

(* a UDP datagram to 255.255.255.255:5000 carrying a line of text *)
let eth_udp_text = "TickerTape-Out\n"
let eth_udp_frame () =
  let text = List.init (String.length eth_udp_text) (fun i -> Char.code eth_udp_text.[i]) in
  let be16 v = [v lsr 8; v land 255] in
  let udp = be16 5000 @ be16 5000 @ be16 (8 + List.length text) @ [0; 0] @ text in
  let hdr sum = [0x45; 0] @ be16 (20 + List.length udp) @ [0; 0; 0; 0; 64; 17] @ be16 sum @ eth_ip @ [255; 255; 255; 255] in
  let rec words = function a :: b :: tl -> (a lsl 8 + b) :: words tl | _ -> [] in
  let s = List.fold_left (+) 0 (words (hdr 0)) in
  let s = (s land 0xFFFF) + (s lsr 16) in
  let s = (s land 0xFFFF) + (s lsr 16) in
  eth_frame ~dst:eth_bcast ~src:eth_mac ~ethertype:0x0800 (hdr (s lxor 0xFFFF) @ udp)

let mii_tx_dsl name frame () =
  let octets = [0x55; 0x55; 0x55; 0x55; 0x55; 0x55; 0x55; 0xD5] @ frame in       (* preamble and SFD (22.2.3.2) *)
  let nibbles = List.concat_map (fun b -> [b land 15; b lsr 4]) octets in        (* low nibble first *)
  (* runs of equal nibbles, as (value, cycles) *)
  let runs = List.fold_left (fun acc n -> match acc with
      | (v, c) :: tl when v = n -> (v, c + mii_nib) :: tl
      | _ -> (n, mii_nib) :: acc) [] nibbles |> List.rev in
  (* the last mii_skew cycles are a row of their own (it carries the SAVE that drops TX_EN) *)
  let runs = match List.rev runs with
    | (v, c) :: tl -> List.rev ((v, mii_skew) :: (v, c - mii_skew) :: tl) | [] -> [] in
  (* a row lasts at most 256 cycles *)
  let steps = List.concat_map (fun (v, c) ->
      let rec split c = if c > 256 then (v, 256) :: split (c - 256) else [(v, c)] in split c) runs in
  let n = List.length steps in
  let n0 = max 8 ((n + 2) / 3) in
  let n1 = (n - n0 + 1) / 2 in
  let n2 = n - n0 - n1 in
  if n1 < 1 || n2 < 1 then raise (Compile_error "mii_tx_dsl: frame too short to page");
  let q i = Printf.sprintf "Q%d" i in
  let arr = Array.of_list steps in
  (* the row of step k (page p, position j) *)
  let step_row p j =
    let k = (match p with 0 -> 0 | 1 -> n0 | _ -> n0 + n1) + j in
    let len = (match p with 0 -> n0 | 1 -> n1 | _ -> n2) in
    let v, c = arr.(k) in
    let next = if j < len - 1 then q (j + 1) else if p < 2 then q 0 else "IDLE" in
    let mk = if p = 0 && j >= n0 - 8 then shift
      else if p = 1 && j = n1 - 1 then load
      else if p = 2 && j = n2 - 1 then save else hold in
    mk ~out:v ~wait:(c - 1) next in
  let m = max n0 (max n1 n2) in
  let seq = List.init m (fun j ->
      st (q j) [TxFull; CntZero] (fun c ->
          match c.(0), c.(1) with
          | true, false when j < n0 -> step_row 0 j
          | true, true when j < n1 -> step_row 1 j
          | false, false when j < n2 -> step_row 2 j
          | _ -> hold "IDLE")) in
  let states = [
    st "IDLE" [TxFull] (fun c -> if c.(0) then load "W0" else hold "IDLE");
    (* line up with the PHY's clock once: wait for TX_CLK low, then high *)
    st "W0" [In1] (fun c -> if c.(0) then hold "W0" else hold "W1");
    st "W1" [In1] (fun c -> if c.(0) then hold ~wait:(mii_align - 1) "A" else hold "W1");
    st "A" [] (fun _ -> save ~wait:(mii_skew - 1) (q 0));
  ] @ seq in
  { pname = name; start = "IDLE"; states; msb_first = true; terminals = [] }

let mii_arp_dsl = mii_tx_dsl "mii_arp_dsl" (eth_arp_frame ())
let mii_udp_dsl = mii_tx_dsl "mii_udp_dsl" (eth_udp_frame ())

(* ---- TX_EN (the other core, P = 1): out[0] follows CMP ---- *)
let mii_txen_dsl () =
  let states = [ st "IDLE" [Cmp] (fun c -> if c.(0) then hold ~out:1 "IDLE" else hold ~out:0 "IDLE") ] in
  { pname = "mii_txen_dsl"; start = "IDLE"; states; msb_first = false; terminals = [] }
