// Testbench for nano_tick_timing.py: one Nano-Tick trade on the chip RTL, recorded cycle by cycle.
// The host only uses the chip's pins (host SPI). Plusargs: P = core 1 prescaler, D = extra idle cycles before the
// second price (shifts the phase between the cores), DIR = folder with core0.hex and core1.hex, and for wave.csv.
`timescale 1ns / 1ps
`default_nettype none
module nanotick_tb;
  reg clk = 0, rst_n = 0, recording = 0;
  reg [7:0] ui_in = 8'h40;    // host SPI idle: CS_n high
  reg [7:0] uio_in = 8'h01;   // UART price line idle high on uio[0]
  wire [7:0] uo_out, uio_out, uio_oe;
  reg [31:0] table0 [0:255];
  reg [31:0] table1 [0:255];
  reg [1023:0] dir;
  integer p, d, f, r;

  tt_um_tickertape_pfst dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe),
                             .ena(1'b1), .clk(clk), .rst_n(rst_n));
  always #10 clk = ~clk;      // 50 MHz

  task spi_byte(input [7:0] b);
    integer k;
    begin
      for (k = 7; k >= 0; k = k - 1) begin
        ui_in[5] = b[k];
        repeat (8) @(negedge clk);
        ui_in[4] = 1;
        repeat (8) @(negedge clk);
        ui_in[4] = 0;
      end
      repeat (8) @(negedge clk);
    end
  endtask

  task cs_n(input v);
    begin
      ui_in[6] = v;
      repeat (10) @(negedge clk);
    end
  endtask

  task send2(input [7:0] a, input [7:0] b);           // CTRL or TX_PUSH
    begin cs_n(0); spi_byte(a); spi_byte(b); cs_n(1); end
  endtask

  task write_reg(input [7:0] a, input [7:0] v);
    begin cs_n(0); spi_byte(8'h01); spi_byte(a); spi_byte(v); cs_n(1); end
  endtask

  task write_table(input c);
    reg [31:0] w;
    begin
      cs_n(0);
      spi_byte(8'h10 + c);
      spi_byte(8'h00);
      for (r = 0; r < 256; r = r + 1) begin
        w = c ? table1[r] : table0[r];
        spi_byte(w[31:24]); spi_byte(w[23:16]); spi_byte(w[15:8]); spi_byte(w[7:0]);
      end
      cs_n(1);
    end
  endtask

  task price(input [7:0] b);                          // 8N1, LSB first, 40 cycles per bit
    integer k;
    begin
      uio_in[0] = 0;
      repeat (40) @(negedge clk);
      for (k = 0; k < 8; k = k + 1) begin
        uio_in[0] = b[k];
        repeat (40) @(negedge clk);
      end
      uio_in[0] = 1;
      repeat (80) @(negedge clk);
    end
  endtask

  initial begin
    if (!$value$plusargs("P=%d", p)) p = 1;
    if (!$value$plusargs("D=%d", d)) d = 0;
    if (!$value$plusargs("DIR=%s", dir)) $fatal(1, "+DIR is required");
    $readmemh({dir, "/core0.hex"}, table0);
    $readmemh({dir, "/core1.hex"}, table1);
    f = $fopen({dir, "/wave.csv"}, "w");
    $fdisplay(f, "uio0,scr0,cmp,cs_n,sck,mosi");
    repeat (5) @(negedge clk);
    rst_n = 1;
    repeat (5) @(negedge clk);
    write_table(0);
    write_table(1);
    write_reg(8'h05, 8'h18);                          // core 0 IN0 <- uio[0]
    write_reg(8'h10, p[7:0]);                         // core 1 P
    write_reg(8'h11, 8'h01);                          // core 1 MSB first
    write_reg(8'h12, 8'h08);                          // core 1 RSEL: slot B <- CMP
    write_reg(8'h14, 8'h15);                          // core 1 pins 2..0 push-pull
    write_reg(8'h1A, 8'h04);                          // core 1 OUT_INIT: CS_n high
    write_reg(8'h20, 8'd100);                         // THRESH
    send2(8'h40, 8'h03);                              // both cores: RUN and RESTART
    send2(8'h41, 8'h03);
    send2(8'h31, "B");
    send2(8'h31, "U");
    send2(8'h31, "Y");
    price(8'd120);
    recording = 1;
    repeat (30 + d) @(negedge clk);
    price(8'd90);
    repeat (600) @(negedge clk);
    $finish;
  end

  always @(posedge clk) begin
    #1;
    if (recording)
      $fdisplay(f, "%b,%0d,%b,%b,%b,%b", uio_in[0], dut.chip.scr[0], dut.chip.cmp_q, uio_out[6], uio_out[5], uio_out[4]);
  end
endmodule
`default_nettype wire
