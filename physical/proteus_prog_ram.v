// SPDX-FileCopyrightText: 2026 Toshal Kumbhar
// SPDX-License-Identifier: MIT
// Proteus-1 program memory.
//
// One asynchronous read port (the CPU fetches one instruction per cycle) and
// one synchronous write port (the host loader). This is inferred as a
// distributed RAM: flops plus a read mux. Chip reset clears the array.
// A loader stop resets the CPU alone so a loaded image survives a restart.

`default_nettype none

module proteus_prog_ram #(
    parameter integer AW = 8,
    parameter integer DW = 16
) (
    input  wire              clk,
    input  wire              rst_n,
    input  wire              we,
    input  wire [AW-1:0]     waddr,
    input  wire [DW-1:0]     wdata,
    input  wire [AW-1:0]     raddr,
    output wire [DW-1:0]     rdata
);

  // Each bank sees only its own write enable. The intermediate
  // read buses give the placer a local decoder and mux for each bank.
  localparam integer LOW = 4;
  localparam integer BANKS = 1 << (AW - LOW);
  wire [DW*BANKS-1:0] bank_data;
  genvar b;
  generate
    for (b = 0; b < BANKS; b = b + 1) begin : bank
      reg [DW-1:0] words [0:(1<<LOW)-1];
      integer i;
      always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
          for (i = 0; i < (1<<LOW); i = i + 1)
            words[i] <= {DW{1'b0}};
        end else if (we && waddr[AW-1:LOW] == b) begin
          words[waddr[LOW-1:0]] <= wdata;
        end
      end
      assign bank_data[b*DW+:DW] = words[raddr[LOW-1:0]];
    end
  endgenerate
  assign rdata = bank_data[raddr[AW-1:LOW]*DW+:DW];
endmodule

`default_nettype wire
