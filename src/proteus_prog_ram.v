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

  reg [DW-1:0] mem [0:(1<<AW)-1];

`ifdef PROTEUS_ECP5
  // ECP5 distributed RAM has no array reset. Invalidate every address on
  // chip reset and expose zero until the first write to that address.
  reg [(1<<AW)-1:0] valid;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) valid <= {(1<<AW){1'b0}};
    else if (we) valid[waddr] <= 1'b1;
  end
  always @(posedge clk) begin
    if (we) mem[waddr] <= wdata;
  end
  assign rdata = valid[raddr] ? mem[raddr] : {DW{1'b0}};
`else
  // Use the standard cell's reset pin without adding a mux to the data path.
  integer i;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (i = 0; i < (1<<AW); i = i + 1) begin
        mem[i] <= {DW{1'b0}};
      end
    end else if (we) begin
      mem[waddr] <= wdata;
    end
  end

  assign rdata = mem[raddr];
`endif

endmodule

`default_nettype wire
