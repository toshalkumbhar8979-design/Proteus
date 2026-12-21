// SPDX-FileCopyrightText: 2026 Toshal Kumbhar
// SPDX-License-Identifier: MIT
// Proteus-1 core.
//
// A single-cycle 8-bit accumulator CPU built for pin timing. Every ordinary
// instruction retires in one enabled clock. WAIT, WAIT_PIN*, WAIT_EDGE, and
// HALT are the only instructions that hold the program counter.
//
// The core is held in reset while run=0 (rst_n low). The loader releases run
// only after the program has been written, so the first fetch is always a word
// the host loaded.
//
// Data-memory writes and capture-FIFO pops are combinational from the decoded
// instruction, not registered. That makes ST followed by LD observe the new
// byte on the very next instruction, and makes CAP_POP followed by CAP_UI
// observe the popped entry without a pipeline bubble.

`default_nettype none

module proteus_core #(
    parameter integer PROG_AW = 8,
    parameter integer DATA_AW = 7
) (
    input  wire                  clk,
    input  wire                  rst_n,       // core reset, active low
    input  wire                  en,          // run && !cfg_busy

    input  wire [7:0]            ui_in,
    input  wire [7:0]            uio_in,

    output wire [7:0]            uo_out,
    output wire [7:0]            uio_out,
    output wire [7:0]            uio_oe,
    output wire [7:0]            uio_od,

    output wire [PROG_AW-1:0]    pc_out,
    input  wire [15:0]           instr,

    output wire [DATA_AW-1:0]    data_waddr,
    output wire [7:0]            data_wdata,
    output wire                  data_we,
    output wire [DATA_AW-1:0]    data_raddr,
    input  wire [7:0]            data_rdata
);

  // ---------------------------------------------------------------------------
  // Opcode map (ISA v1.2)
  // ---------------------------------------------------------------------------
  localparam [4:0] OP_ALU    = 5'd0;
  localparam [4:0] OP_SHIFT  = 5'd1;
  localparam [4:0] OP_LOAD   = 5'd2;
  localparam [4:0] OP_IO     = 5'd3;
  localparam [4:0] OP_BRANCH = 5'd4;
  localparam [4:0] OP_TIME   = 5'd5;
  localparam [4:0] OP_BIT    = 5'd6;
  localparam [4:0] OP_MISC   = 5'd7;
  localparam [4:0] OP_ALUX   = 5'd8;
  localparam [4:0] OP_ALUY   = 5'd9;
  localparam [4:0] OP_TIMER  = 5'd10;
  localparam [4:0] OP_CAP    = 5'd11;
  localparam [4:0] OP_CRC    = 5'd12;
  localparam [4:0] OP_SER    = 5'd13;
  localparam [4:0] OP_RX     = 5'd14;
  localparam [4:0] OP_QUAL   = 5'd15;
  localparam [4:0] OP_EVENT  = 5'd16;

  // ---------------------------------------------------------------------------
  // Architectural state
  // ---------------------------------------------------------------------------
  reg [7:0]          a;
  reg [7:0]          x;
  reg [7:0]          y;
  reg [PROG_AW-1:0]  pc;
  reg [3:0]          sp;
  reg [7:0]          stack [0:15];
  reg                z;
  reg                c;
  reg                n;

  reg [7:0]          uo_r;
  reg [7:0]          uio_r;
  reg [7:0]          uio_oe_r;
  reg [7:0]          uio_od_r;

  reg [15:0]         timer;
  reg [7:0]          timer_hi;

  reg                halt;
  reg                wait_active;
  reg [8:0]          wait_cnt;
  reg [2:0]          wait_kind;
  reg [7:0]          wait_mask;
  reg [15:0]         wait_ref;

  reg [31:0]         cap_rd;
  reg [7:0]          pin_limit;
  reg                timed_out;

  // Protocol helpers. crc16 is one byte step away from a USB data-packet CRC;
  // the serialiser holds the byte being line-coded, how much of it is left, how
  // many consecutive ones have been sent, the current line level, and whether a
  // stuffed zero is owed.
  reg [15:0]         crc16;
  reg [4:0]          crc5;
  reg [7:0]          ser_shift;
  reg [3:0]          ser_bits;
  reg [2:0]          ser_ones;
  reg                ser_level;
  reg                ser_pend;

  // NRZI receiver: the last level seen, whether a reference level is known, the
  // run of decoded ones, whether the next bit is a stuffed zero, and a sticky
  // violation latch. This is the mirror of the serialiser above.
  reg                rx_last;
  reg                rx_have;
  reg [2:0]          rx_ones;
  reg                rx_pend;
  reg                rx_err;

  // ---------------------------------------------------------------------------
  // Decode
  // ---------------------------------------------------------------------------
  wire [4:0] op  = instr[15:11];
  wire [2:0] sub = instr[10:8];
  wire [7:0] imm = instr[7:0];

  wire [15:0] pins = {uio_in, ui_in};
  wire        cpu_active = en && !halt && !wait_active;

  // ---------------------------------------------------------------------------
  // Protocol helper functions (opcodes CRC and SER)
  // ---------------------------------------------------------------------------

  // CRC-16/USB: reflected polynomial 0x8005 (0xA001), init 0xFFFF, xorout 0xFFFF
  // applied on read. A whole byte is consumed per instruction, so the eight bit
  // steps are unrolled combinationally. The published check value for the ASCII
  // string "123456789" is 0xB4C8, and the test asserts it.
  function [15:0] crc16_byte;
    input [15:0] crc_in;
    input [7:0]  d;
    integer      k;
    reg   [15:0] v;
    begin
      v = crc_in ^ {8'h00, d};
      for (k = 0; k < 8; k = k + 1) begin
        v = v[0] ? ((v >> 1) ^ 16'hA001) : (v >> 1);
      end
      crc16_byte = v;
    end
  endfunction

  // USB token CRC-5: reflected polynomial 0x05 (0x14), init 0x1F, xorout 0x1F.
  // A USB token field is 11 bits, not a whole byte, so this steps one bit at a
  // time and the immediate carries the bit.
  function [4:0] crc5_bit;
    input [4:0] crc_in;
    input       b;
    reg   [4:0] v;
    begin
      v = crc_in >> 1;
      if (crc_in[0] ^ b) v = v ^ 5'h14;
      crc5_bit = v;
    end
  endfunction

  // ---------------------------------------------------------------------------
  // Combinational ALU / shifts
  // ---------------------------------------------------------------------------
  reg [7:0]  alu_rhs;
  reg        alu_cin;
  reg [8:0]  alu_res;
  reg [8:0]  shift_res;

  always @* begin
    alu_rhs = imm;
    case (op)
      OP_ALUX: alu_rhs = x;
      OP_ALUY: alu_rhs = y;
      default: alu_rhs = imm;
    endcase

    alu_cin = 1'b0;
    if ((op == OP_ALU) || (op == OP_ALUX) || (op == OP_ALUY)) begin
      if ((sub == 3'd1) || (sub == 3'd3)) begin
        alu_cin = c;
      end
    end

    case (sub)
      3'd0: alu_res = {1'b0, a} + {1'b0, alu_rhs} + {8'b0, alu_cin};
      3'd1: alu_res = {1'b0, a} + {1'b0, alu_rhs} + {8'b0, alu_cin};
      3'd2: alu_res = {1'b0, a} - {1'b0, alu_rhs} - {8'b0, alu_cin};
      3'd3: alu_res = {1'b0, a} - {1'b0, alu_rhs} - {8'b0, alu_cin};
      3'd4: alu_res = {1'b0, (a & alu_rhs)};
      3'd5: alu_res = {1'b0, (a | alu_rhs)};
      3'd6: alu_res = {1'b0, (a ^ alu_rhs)};
      3'd7: alu_res = {1'b0, a} - {1'b0, alu_rhs};
      default: alu_res = {1'b0, a};
    endcase
  end

  always @* begin
    case (sub)
      3'd0: shift_res = {a[7], a[6:0], 1'b0};       // SHL
      3'd1: shift_res = {a[0], 1'b0, a[7:1]};       // SHR
      3'd2: shift_res = {a[7], a[6:0], c};          // ROL
      3'd3: shift_res = {a[0], c, a[7:1]};          // ROR
      3'd4: shift_res = {a[0], a[7], a[7:1]};       // ASR
      3'd5: shift_res = {c, a[3:0], a[7:4]};        // SWAP
      3'd6: shift_res = {c, (a + 8'd1)};            // INC A
      3'd7: shift_res = {c, (a - 8'd1)};            // DEC A
      default: shift_res = {c, a};
    endcase
  end

  wire [7:0] x_inc = x + 8'd1;
  wire [7:0] x_dec = x - 8'd1;
  wire [7:0] y_inc = y + 8'd1;
  wire [7:0] y_dec = y - 8'd1;

  wire [8:0] wait_n = (imm == 8'd0) ? 9'd256 : {1'b0, imm};

  // ---------------------------------------------------------------------------
  // Data-memory port: write is combinational so ST is visible to the next LD.
  // ---------------------------------------------------------------------------
  wire load_st_x   = (op == OP_LOAD) && (sub == 3'd4);
  wire load_st_dir = (op == OP_LOAD) && (sub == 3'd6);
  wire load_ld_x   = (op == OP_LOAD) && (sub == 3'd3);

  assign data_we    = cpu_active && (load_st_x || load_st_dir);
  assign data_waddr = load_st_x ? x[DATA_AW-1:0] : imm[DATA_AW-1:0];
  assign data_wdata = a;
  assign data_raddr = load_ld_x ? x[DATA_AW-1:0] : imm[DATA_AW-1:0];

  // ---------------------------------------------------------------------------
  // Capture FIFO. Control signals are combinational from the CAP instruction so
  // the FIFO advances on the same edge that the core consumes the head.
  // ---------------------------------------------------------------------------
  wire cap_insn    = cpu_active && (op == OP_CAP);
  wire cap_set_en  = cap_insn && (sub == 3'd0);
  wire cap_pop     = cap_insn && (sub == 3'd1);
  wire cap_clear   = cap_insn && (sub == 3'd6);
  wire cap_en_val  = imm[0];
  wire cap_roll_val = imm[1];
  wire cap_trig_val = imm[2];

  // Trigger qualifier writes: QUAL_MASK selects the mask byte and QUAL_VAL the
  // value byte with imm[0]; the data comes from A, so a 16-bit pattern is four
  // instructions rather than a second instruction format. QUAL_STAT reads the
  // armed/fired pair in A[1:0].
  wire qual_insn = cpu_active && (op == OP_QUAL);
  wire qual_we   = qual_insn && (sub <= 3'd1);
  wire [1:0] qual_sel = {sub[0], imm[0]};

  wire [31:0] cap_head;
  wire [7:0]  cap_status;
  wire [1:0]  qual_stat;
  wire [7:0]  drive_mask, drive_value;
  wire [3:0]  event_status;
  wire [7:0]  wait_port = (wait_kind == 3 || wait_kind == 4 || wait_kind == 6)
                           ? uio_in : ui_in;
  wire [7:0]  reference_level = wait_kind == 6 ? wait_ref[15:8] : wait_ref[7:0];
  wire pin_ready = wait_kind >= 5 ? |((wait_port ^ reference_level) & wait_mask) :
                   ((wait_port & wait_mask) == ((wait_kind == 2 || wait_kind == 4)
                                                 ? wait_mask : 8'b0));

  // ---------------------------------------------------------------------------
  // Protocol helper datapath. The serialiser is NRZI with USB bit stuffing: a
  // data bit of 0 is a transition and a 1 holds the line, and after six
  // consecutive ones a stuffed 0 (which is a transition) is inserted. The core
  // returns the next line level in A and leaves the pin to firmware, so an
  // OUT/SETB decides which pad the protocol uses.
  // ---------------------------------------------------------------------------
  wire        ser_busy = (ser_bits != 4'd0) || ser_pend;

  // Receiver decode: A carries the sampled line level, so the pad stays owned by
  // firmware exactly as it does for the serialiser.
  wire        rx_level = a[0];
  wire        rx_bit   = (rx_level == rx_last);
  wire        ser_bit  = ser_shift[0];
  wire        ser_next = ser_pend ? ~ser_level : (ser_bit ? ser_level : ~ser_level);
  wire [7:0]  crc16_lo = crc16[7:0]  ^ 8'hFF;
  wire [7:0]  crc16_hi = crc16[15:8] ^ 8'hFF;
  wire [7:0]  crc5_val = {3'b000, crc5 ^ 5'h1F};

  proteus_capture #(
      .CAP_AW(5)
  ) u_capture (
      .clk       (clk),
      .rst_n     (rst_n),
      .en        (en),
      .pins      (pins),
      .timestamp (timer),
      .set_en    (cap_set_en),
      .en_val    (cap_en_val),
      .roll_val  (cap_roll_val),
      .trig_val  (cap_trig_val),
      .pop       (cap_pop),
      .clear     (cap_clear),
      .qual_we   (qual_we),
      .qual_sel  (qual_sel),
      .qual_data (a),
      .event_we  (cpu_active && op == OP_EVENT),
      .event_cmd (sub),
      .event_imm (imm),
      .event_time({x,y}),
      .drive_mask(drive_mask),
      .drive_value(drive_value),
      .event_status(event_status),
      .head_data (cap_head),
      .status    (cap_status),
      .qual_stat (qual_stat)
  );

  // ---------------------------------------------------------------------------
  // Outputs
  // ---------------------------------------------------------------------------
  // CPU writes continue behind the overlay and appear on release.
  assign uo_out   = (uo_r & ~drive_mask) | (drive_value & drive_mask);
  assign uio_out  = uio_r;
  assign uio_oe   = uio_oe_r;
  assign uio_od   = uio_od_r;
  assign pc_out   = pc;

  // ---------------------------------------------------------------------------
  // Sequential core
  // ---------------------------------------------------------------------------
  integer i;

  // Asynchronous reset drives the flop reset pin directly. The old synchronous
  // reset synthesized a reset multiplexer and a tie-high cell on every flop;
  // the reset pin removes both without changing the architectural state that
  // reset defines.
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      a          <= 8'b0;
      x          <= 8'b0;
      y          <= 8'b0;
      pc         <= {PROG_AW{1'b0}};
      sp         <= 4'b0;
      z          <= 1'b0;
      c          <= 1'b0;
      n          <= 1'b0;
      uo_r       <= 8'b0;
      uio_r      <= 8'b0;
      uio_oe_r   <= 8'b0;
      uio_od_r   <= 8'b0;
      timer      <= 16'b0;
      timer_hi   <= 8'b0;
      halt       <= 1'b0;
      wait_active <= 1'b0;
      wait_cnt   <= 9'b0;
      wait_kind  <= 3'b0;
      wait_mask  <= 8'b0;
      wait_ref   <= 16'b0;
      pin_limit  <= 8'b0;
      timed_out  <= 1'b0;
      cap_rd     <= 32'b0;
      crc16      <= 16'hFFFF;
      crc5       <= 5'h1F;
      ser_shift  <= 8'b0;
      ser_bits   <= 4'b0;
      ser_ones   <= 3'b0;
      ser_level  <= 1'b1;
      ser_pend   <= 1'b0;
      rx_last    <= 1'b1;
      rx_have    <= 1'b0;
      rx_ones    <= 3'b0;
      rx_pend    <= 1'b0;
      rx_err     <= 1'b0;
      for (i = 0; i < 16; i = i + 1) begin
        stack[i] <= 8'b0;
      end
    end else if (en) begin
      // The cycle timer free-runs whenever the core is enabled, including while
      // the CPU is waiting or halted. A TMR_CLR instruction below overrides the
      // increment on that edge.
      timer <= timer + 16'd1;

      if (!halt) begin
        if (wait_active) begin
          // -----------------------------------------------------------------
          // Multi-cycle wait state
          // -----------------------------------------------------------------
          if (wait_kind == 0) begin
            if (wait_cnt == 1) begin
              wait_active <= 0;
              pc <= pc + 1'b1;
            end else wait_cnt <= wait_cnt - 9'd1;
          end else if (pin_ready || (pin_limit != 0 && wait_cnt == 1)) begin
            // The final sample still counts. A simultaneous edge wins.
            timed_out <= !pin_ready;
            wait_active <= 0;
            pc <= pc + 1'b1;
          end else if (pin_limit != 0) wait_cnt <= wait_cnt - 9'd1;
        end else begin
          // -----------------------------------------------------------------
          // Normal single-cycle instruction
          // -----------------------------------------------------------------
          pc <= pc + 1'b1;

          case (op)
            // ---------------------------------------------------------------
            OP_ALU, OP_ALUX, OP_ALUY: begin
              if (sub != 3'd7) begin
                a <= alu_res[7:0];
              end
              z <= (alu_res[7:0] == 8'b0);
              c <= alu_res[8];
              n <= alu_res[7];
            end

            // ---------------------------------------------------------------
            OP_SHIFT: begin
              a <= shift_res[7:0];
              z <= (shift_res[7:0] == 8'b0);
              n <= shift_res[7];
              if (sub <= 3'd4) begin
                c <= shift_res[8];
              end
            end

            // ---------------------------------------------------------------
            OP_LOAD: begin
              case (sub)
                3'd0: a <= imm;
                3'd1: x <= imm;
                3'd2: y <= imm;
                3'd3: a <= data_rdata;
                3'd4: ; // ST (X),A
                3'd5: a <= data_rdata;
                3'd6: ; // ST imm,A
                3'd7: begin
                  case (imm[2:0])
                    3'd0: a <= x;
                    3'd1: x <= a;
                    3'd2: a <= y;
                    3'd3: y <= a;
                    3'd4: x <= y;
                    3'd5: y <= x;
                    default: ; // reserved, no effect
                  endcase
                end
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_IO: begin
              case (sub)
                3'd0: uo_r      <= a;
                3'd1: uio_r     <= a;
                3'd2: uio_oe_r  <= a;
                3'd3: uio_od_r  <= a;
                3'd4: a         <= ui_in;
                3'd5: a         <= uio_in;
                3'd6: uo_r      <= imm;
                3'd7: uio_r     <= imm;
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_BRANCH: begin
              case (sub)
                3'd0: pc <= imm[PROG_AW-1:0];
                3'd1: if (z)  pc <= imm[PROG_AW-1:0];
                3'd2: if (!z) pc <= imm[PROG_AW-1:0];
                3'd3: if (c)  pc <= imm[PROG_AW-1:0];
                3'd4: if (!c) pc <= imm[PROG_AW-1:0];
                3'd5: begin
                  stack[sp] <= pc + 8'd1;
                  sp        <= sp + 4'd1;
                  pc        <= imm[PROG_AW-1:0];
                end
                3'd6: begin
                  pc <= stack[sp - 4'd1];
                  sp <= sp - 4'd1;
                end
                3'd7: begin
                  y <= y_dec;
                  z <= (y_dec == 8'b0);
                  n <= y_dec[7];
                  if (y != 8'd1) begin
                    pc <= imm[PROG_AW-1:0];
                  end
                end
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_TIME: begin
              if (sub != 0 && sub != 7) begin
                timed_out <= 0;
                wait_cnt <= {1'b0, pin_limit};
              end
              case (sub)
                3'd0: begin // WAIT imm (0 = 256)
                  if (wait_n != 9'd1) begin
                    wait_cnt    <= wait_n - 9'd1;
                    wait_kind   <= 3'd0;
                    wait_active <= 1'b1;
                    pc          <= pc;
                  end
                end
                3'd1: begin // wait UI low
                  wait_kind <= 3'd1;
                  wait_mask <= imm;
                  if ((ui_in & imm) != 8'b0) begin
                    wait_active <= 1'b1;
                    pc          <= pc;
                  end
                end
                3'd2: begin // wait UI high
                  wait_kind <= 3'd2;
                  wait_mask <= imm;
                  if ((ui_in & imm) != imm) begin
                    wait_active <= 1'b1;
                    pc          <= pc;
                  end
                end
                3'd3: begin // wait UIO low
                  wait_kind <= 3'd3;
                  wait_mask <= imm;
                  if ((uio_in & imm) != 8'b0) begin
                    wait_active <= 1'b1;
                    pc          <= pc;
                  end
                end
                3'd4: begin // wait UIO high
                  wait_kind <= 3'd4;
                  wait_mask <= imm;
                  if ((uio_in & imm) != imm) begin
                    wait_active <= 1'b1;
                    pc          <= pc;
                  end
                end
                3'd5: begin // wait for UI edge
                  wait_ref    <= pins;
                  wait_kind   <= 3'd5;
                  wait_mask   <= imm;
                  wait_active <= 1'b1;
                  pc          <= pc;
                end
                3'd6: begin // wait for UIO edge
                  wait_ref    <= pins;
                  wait_kind   <= 3'd6;
                  wait_mask   <= imm;
                  wait_active <= 1'b1;
                  pc          <= pc;
                end
                3'd7: begin // HALT
                  halt <= 1'b1;
                  pc   <= pc;
                end
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_BIT: begin
              case (sub)
                3'd0: uo_r     <= uo_r | imm;
                3'd1: uo_r     <= uo_r & ~imm;
                3'd2: uo_r     <= uo_r ^ imm;
                3'd3: uio_r    <= uio_r | imm;
                3'd4: uio_r    <= uio_r & ~imm;
                3'd5: uio_r    <= uio_r ^ imm;
                3'd6: uio_oe_r <= uio_oe_r | imm;
                3'd7: uio_oe_r <= uio_oe_r & ~imm;
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_MISC: begin
              case (sub)
                3'd0: ; // NOP
                3'd1: begin x <= x_inc; z <= (x_inc == 8'b0); n <= x_inc[7]; end
                3'd2: begin x <= x_dec; z <= (x_dec == 8'b0); n <= x_dec[7]; end
                3'd3: begin y <= y_inc; z <= (y_inc == 8'b0); n <= y_inc[7]; end
                3'd4: begin y <= y_dec; z <= (y_dec == 8'b0); n <= y_dec[7]; end
                3'd5: a <= x;
                3'd6: x <= a;
                3'd7: y <= a;
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_TIMER: begin
              case (sub)
                3'd0: begin
                  a        <= timer[7:0];
                  timer_hi <= timer[15:8];
                end
                3'd1: a <= timer_hi;
                3'd2: begin
                  timer    <= 16'b0;
                  timer_hi <= 8'b0;
                end
                3'd7: a <= 8'hA1; // Proteus-1 signature
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_CAP: begin
              case (sub)
                3'd0: ; // CAP_EN, combinational control
                3'd1: cap_rd <= cap_head;
                3'd2: a <= cap_rd[7:0];
                3'd3: a <= cap_rd[15:8];
                3'd4: a <= cap_rd[23:16];        // timestamp low byte
                3'd5: a <= cap_status;
                3'd6: cap_rd <= 32'b0;
                3'd7: a <= cap_rd[31:24];        // timestamp high byte
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_EVENT: begin
              if (sub == 5) a <= {3'b0, event_status[3:2], timed_out, event_status[1:0]};
              if (sub == 7) begin
                pin_limit <= imm;
                timed_out <= 0;
              end
            end

            OP_QUAL: begin
              case (sub)
                3'd0: ; // QUAL_MASK, combinational
                3'd1: ; // QUAL_VAL, combinational
                3'd2: a <= {6'b0, qual_stat};
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_CRC: begin
              case (sub)
                3'd0: crc16 <= 16'hFFFF;                       // CRC16_RST
                3'd1: crc16 <= crc16_byte(crc16, a);            // CRC16_ADD
                3'd2: begin                                       // CRC16_LO
                  a <= crc16_lo;
                  z <= (crc16_lo == 8'b0);
                  n <= crc16_lo[7];
                end
                3'd3: begin                                       // CRC16_HI
                  a <= crc16_hi;
                  z <= (crc16_hi == 8'b0);
                  n <= crc16_hi[7];
                end
                3'd4: crc5 <= 5'h1F;                            // CRC5_RST
                3'd5: crc5 <= crc5_bit(crc5, imm[0]);            // CRC5_BIT
                3'd6: begin                                       // CRC5
                  a <= crc5_val;
                  z <= (crc5_val == 8'b0);
                  n <= crc5_val[7];
                end
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            OP_SER: begin
              case (sub)
                3'd0: begin                       // SER_LD: latch A, keep line state
                  ser_shift <= a;
                  ser_bits  <= 4'd8;
                  ser_pend  <= 1'b0;              // abandon a pending stuff bit
                end
                3'd1: begin                       // SER_NEXT: one bit time
                  if (ser_pend) begin
                    ser_level <= ser_next;
                    ser_pend  <= 1'b0;
                    ser_ones  <= 3'd0;
                    a         <= {7'b0, ser_next};
                  end else if (ser_bits != 4'd0) begin
                    ser_shift <= {1'b0, ser_shift[7:1]};
                    ser_bits  <= ser_bits - 4'd1;
                    ser_level <= ser_next;
                    a         <= {7'b0, ser_next};
                    if (ser_bit) begin
                      ser_ones <= ser_ones + 3'd1;
                      if (ser_ones == 3'd5) begin
                        ser_pend <= 1'b1;
                        ser_ones <= 3'd0;
                      end
                    end else begin
                      ser_ones <= 3'd0;
                    end
                  end else begin
                    a <= {7'b0, ser_level};       // nothing left to send
                  end
                end
                3'd2: a <= {7'b0, ser_level};     // SER_LEVEL
                3'd3: begin                       // SER_BUSY
                  a <= {7'b0, ser_busy};
                  z <= ~ser_busy;
                  n <= 1'b0;
                end
                3'd4: a <= {5'b0, ser_ones};      // SER_ONES
                3'd5: begin                       // SER_SET: force the line level
                  ser_level <= imm[0];
                  ser_pend  <= 1'b0;
                  ser_ones  <= 3'd0;
                end
                // SER_JK: the differential pair for the current line state,
                // D- in bit 0 and D+ in bit 1. J (idle for low speed) is D-
                // high, K is D- low, so a two-pin transmitter reaches J, K and
                // SE0 (write 0x00) without a second helper or a branch.
                3'd6: a <= ser_level ? 8'h01 : 8'h02;
                default: ;
              endcase
            end

            // ---------------------------------------------------------------
            // NRZI receiver, the mirror of OP_SER. The line level arrives in A[0]
            // and the decoded bit leaves in A[0]: a transition is a 0, a held
            // level is a 1. After six ones the next bit is the stuffed zero, so it
            // is consumed with C = 0 rather than returned as data. A stuffed bit
            // that is not a zero is a violation and is latched in rx_err, because
            // a receiver that silently resynchronises on bad stuffing turns one
            // corrupt packet into plausible data.
            OP_RX: begin
              case (sub)
                3'd0: begin                       // RX_RST
                  rx_last <= 1'b1;
                  rx_have <= 1'b0;
                  rx_ones <= 3'd0;
                  rx_pend <= 1'b0;
                  rx_err  <= 1'b0;
                end
                3'd1: begin                       // RX_BIT: one bit time
                  if (!rx_have) begin
                    rx_last <= rx_level;          // first level is the reference
                    rx_have <= 1'b1;
                    a       <= 8'b0;
                    c       <= 1'b0;
                    z       <= 1'b0;
                  end else if (rx_pend) begin
                    rx_pend <= 1'b0;
                    rx_ones <= 3'd0;
                    rx_last <= rx_level;
                    a       <= 8'b0;
                    c       <= 1'b0;
                    z       <= rx_bit;            // a stuffed bit must be zero
                    if (rx_bit) rx_err <= 1'b1;
                  end else begin
                    rx_last <= rx_level;
                    a       <= {7'b0, rx_bit};
                    c       <= 1'b1;
                    z       <= 1'b0;
                    if (rx_bit) begin
                      if (rx_ones == 3'd5) begin
                        rx_pend <= 1'b1;
                        rx_ones <= 3'd0;
                      end else begin
                        rx_ones <= rx_ones + 3'd1;
                      end
                    end else begin
                      rx_ones <= 3'd0;
                    end
                  end
                end
                3'd2: a <= {5'b0, rx_ones};       // RX_ONES
                3'd3: begin                       // RX_ERR
                  a <= {7'b0, rx_err};
                  z <= ~rx_err;
                  n <= 1'b0;
                end
                default: ;
              endcase
            end

            default: ;
          endcase
        end
      end
    end
  end

`ifdef FORMAL
  // ---------------------------------------------------------------------------
  // Formal-only properties. Not synthesized; proven by scripts/formal.sh.
  // ---------------------------------------------------------------------------
  reg f_past_valid;
  initial f_past_valid = 1'b0;
  always @(posedge clk) f_past_valid <= 1'b1;

  always @(posedge clk) begin
    if (f_past_valid && rst_n) begin
      // Each property can be excluded with a define so scripts/formal.sh can
      // report them one at a time instead of letting the first failure mask the
      // rest.
`ifndef F_NO_PC
      // While the core is disabled (the loader owns the pins, or run=0), the
      // program counter must not move. Otherwise a host writing a new image
      // would race a fetch it thinks is stopped. `$past` is the value before the
      // edge just taken, so the guard is the previous cycle's enable: that is
      // the signal that decided whether this edge updated the register.
      if ($past(rst_n) && !$past(en)) assert (pc == $past(pc));
`endif
`ifndef F_NO_TIMER
      // The cycle timer either advances by exactly one or is cleared by TMR_CLR.
      // No instruction may make it jump or run backwards. Again the guard is the
      // previous cycle's enable, which is what gated the update being observed.
      if ($past(rst_n) && $past(en))
        assert ((timer == ($past(timer) + 16'd1)) || (timer == 16'd0));
`endif
`ifndef F_NO_STACK
      // CALL pushes PC+1 into stack[sp] and bumps sp; RET reads stack[sp-1] into
      // PC and drops sp. These two assertions tie the pointer arithmetic to the
      // data so neither half can drift: right after a CALL the slot below the
      // new sp must hold the return address, and right after a RET the PC must
      // be exactly the slot the popped pointer addresses. sp is four bits, so
      // an overflow wraps to entry 0 on purpose; the modulo-16 index below is the
      // same arithmetic the RTL performs, including that wrap.
      if ($past(rst_n) && $past(cpu_active)) begin
        if (($past(op) == OP_BRANCH) && ($past(sub) == 3'd5)) begin
          assert (sp == ($past(sp) + 4'd1));
          assert (stack[sp - 4'd1] == ($past(pc) + 8'd1));
        end
        if (($past(op) == OP_BRANCH) && ($past(sub) == 3'd6)) begin
          assert (sp == ($past(sp) - 4'd1));
          // The PC is now the full eight bits of the return address, so this
          // compares the whole byte; the old 7-bit truncation is gone.
          //
          // The index is the *current* sp: $past samples the whole expression
          // one edge back, and in that cycle sp was one higher than it is now,
          // so stack[sp - 1] here is exactly the slot RET read. Writing
          // $past(stack[$past(sp) - 1]) instead would sample with sp from two
          // cycles back and be off by one frame.
          assert (pc == $past(stack[sp - 4'd1]));
        end
      end
`endif
    end
  end
`endif

endmodule

`default_nettype wire
