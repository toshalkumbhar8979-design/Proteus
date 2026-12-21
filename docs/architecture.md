# Proteus-1 Architecture

## 1. The problem

A protocol emulator is not a protocol checklist. It is a machine that has to
produce and sample edges with a known delay, then change its behaviour when a
new protocol appears. Fixed UART/SPI/I2C blocks are easy to add and impossible
to make future-proof. A general-purpose CPU is reprogrammable but usually hides
its timing behind a pipeline, interrupts, and variable-length instructions.

Proteus-1 takes the third path: a **single-cycle protocol CPU**. Every ordinary
instruction has a published one-clock cost, the pin registers are architectural
state, and the only multi-cycle instructions are explicit waits. Firmware can
therefore be written as a timing diagram.

## 2. Block diagram

![Proteus-1 data paths, trigger, event scheduler and masked outputs](images/block_diagram.png)

[Vector diagram](images/block_diagram.pdf) · [Source](figures/block_diagram.tex) · [Firmware demos](replay.md)

### How scheduled outputs work

1. **Fill the table.** The capture engine records 32-bit entries consisting
   of a 16-bit timestamp and two sampled bytes. Alternatively, firmware
   appends entries using EV_PUSH. Capture and scheduling reuse the same
   storage and read port to limit area.
2. **Select a trigger.** The original mask and value comparison is still
   the default. Entry, exit and consecutive-match modes qualify a recording
   without polling. The triggering sample establishes a baseline.
3. **Play from the oldest entry.** EV_PLAY immediately emits the first
   sample. A separate cursor advances once per enabled clock and compares
   against the next timestamp. The scheduler has its own read pointer.
   Neither the FIFO contents nor the CPU timer are consumed.
4. **Select the output.** For one configured index, a programmable XOR
   mask can invert data bits. The final selector combines scheduled bits
   with the CPU output latch. UIO direction and open-drain control remain
   with firmware. The loader overrides UO and pauses both engines.
5. **Finish or cancel.** WAIT and HALT leave playback running. The final
   sample remains visible until release. EV_STOP exposes the CPU latch.
   CAP_CLR also clears the table. While playing, incompatible operations
   are rejected and firmware can detect the rejection via EV_STAT.

An independent pin-wait budget lets software recover when a peripheral
stops responding. A match on the final permitted sample succeeds. A zero
budget preserves indefinite waits. See [ISA 1.2](isa.md#317-event-opcode-16)
for reset behavior, flag assignments and exact clock counts.

## 3. Core

### 3.1 State

| State | Width | Reset |
|---|---|---|
| `A`, `X`, `Y` | 8 | 0 |
| `PC` | 8 | 0 |
| Return stack | 16 x 8, circular | 0 |
| `SP` | 4 | 0 |
| `Z`, `C`, `N` | 1 each | 0 |
| `uo_out`, `uio_out` | 8 each | 0 |
| `uio_oe`, `uio_od` | 8 each | 0 |
| Cycle timer | 16 | 0 |
| Capture pointers/count | 5 + 5 + 6 | 0 |

Chip reset asserts asynchronously. A two-flop release synchronizer drives the
loader and both RAM arrays. The loader's registered `run` releases the CPU
and capture engine. A software stop preserves both arrays for restart.

For the optional ECP5 build, `PROTEUS_ECP5` selects distributed RAM with
one valid bit per address. Chip reset invalidates every word. Reads return
zero until a write sets that word's valid bit. This keeps the same visible
reset behavior on FPGA hardware that lacks a whole-array clear. The ASIC
uses the reset pins of its storage flops directly.

### 3.2 Single-cycle execution

The instruction memory has an asynchronous read port. At each enabled rising
edge the core decodes the word at `PC`, updates the architectural state, and
loads `PC+1` unless the instruction says otherwise. There is no pipeline and no
branch penalty. The critical path is therefore:

```
PC -> 256:1 instruction mux -> decode -> ALU/next-PC mux -> PC
```

This is the path the area report and the future place-and-route run have to
close at the target clock. The 8-bit PC doubles the fetch mux, which the 8×4
allocation absorbs: D-009 rejected 256 words when the budget was 6×4, but the
standalone ungated estimate is 526,653 µm², 52.6% of nominal 8×4 area. The last
hardened 8×4 netlist closed timing with 8.90 ns of slow-corner slack (D-032).

### 3.3 Cycle accounting

| Instruction class | Cycles |
|---|---|
| ALU, shifts, loads, stores, I/O, bit ops, branches, calls, returns | 1 |
| `WAIT n` | n (0 means 256) |
| `WAIT_PIN0/1` | at least 1, until the masked level matches |
| `WAIT_EDGE` | at least 1, until a masked input changes |
| `HALT` | 1, then the core holds |

`WAIT n` includes the instruction's own cycle. A sequence of `WAIT`
instructions therefore adds exactly. This property is what makes the UART
firmware possible without a hardware baud generator: `WAIT 255` + `WAIT 160`
is 415 cycles, and the two-instruction pin write in front of it makes a 417-cycle
bit.

### 3.4 Flags

`Z` and `N` are the zero and sign of the last flag-affecting result. `C` is the
carry/borrow or the shifted-out bit. `INC`/`DEC`, `LDI`, `LOAD`, `ST`, `TFR`,
`IO`, `BIT`, and non-`DJNZ` branches preserve `C`. The flags are visible to the
ISS and the co-simulation; there is no conditional branch on `N` in ISA v1.

### 3.5 Pin model

- `ui_in` is always an input.
- `uo_out` is always an output.
- `uio` has per-bit `uio_oe` and per-bit `uio_od`.
- `IN UI` and `IN UIO` read the actual pad.

Open-drain is implemented in the top level:

```
uio_oe_pad = uio_oe & ~(uio_out & uio_od)
```

When `uio_oe=1`, `uio_od=1`, and `uio_out=1`, the pad driver is disabled and an
external pull-up wins. When `uio_out=0`, the pad drives low. This is the exact
behaviour I2C needs, and it is also useful for wired-OR buses and target-role
SPI.

### 3.6 Timer and capture

The 16-bit timer increments once per enabled core clock. `TMR_LO` reads the low
byte and latches the high byte; `TMR_HI` reads the latched byte. This gives an
atomic 16-bit timestamp without a critical-section dance.

The capture engine samples `{uio_in, ui_in}` every enabled clock while
`CAP_EN=1`. When the 16-bit vector changes it pushes
`{timer[15:0], uio_in, ui_in}` into a 32-entry buffer, which is the deepest it can
go and still describe itself in one status byte: full, empty, and a six-bit
count. Thirty-two edges is a whole I2C or SPI transaction, or a UART byte with
its framing.

Two modes share the buffer. In FIFO mode new events are dropped once it is full
and `CAP_STATUS` says so, which is what a directed test wants. In roll mode the
oldest entry is overwritten instead, so the buffer always holds the newest 32
edges: run the protocol, stop, and drain the window that just happened without
having armed the capture in advance or known where the interesting edge would
be. `CAP_STATUS` reports full/empty/count; `CAP_POP` reads the oldest entry and
advances the pointer in the same cycle.

A 16-bit mask/value qualifier can hold the engine off until the pins match. It
is a trigger, not a filter: `CAP_EN` with `imm[2]=1` arms it, the first sample
whose masked vector equals `qual_val` starts recording, and that trigger sample
is seeded into the edge detector rather than pushed. `QUAL_MASK`/`QUAL_VAL`
write the two bytes of each 16-bit word from `A`, and `QUAL_STAT` reads
`{fired, armed}` back. `CAP_CLR` re-arms the trigger, so a buffer can be reused
without rewriting the pattern. The use case is a protocol frame: arm the scope
on the chip-select and command byte, and the buffer holds the transaction that
follows instead of whatever happened before it.

### 3.7 Protocol helpers

Two blocks exist because a protocol is not only timing: line coding and checksums
are what separate "bit-banged" from "the chip does it".

The CRC block holds two reflected registers, a 16-bit one that consumes a whole
byte per instruction (polynomial 0x8005, init 0xFFFF, final XOR 0xFFFF) and a
5-bit one that consumes one bit (polynomial 0x05, init 0x1F), because a USB token
field is 11 bits rather than a byte. Both use the USB conventions, and the 16-bit
one reproduces the published check value 0xB4C8 for `123456789`.

The serialiser holds the byte being sent, a count of bits left, a count of
consecutive ones, the current line level, and whether a stuffed zero is owed.
`SER_NEXT` advances one bit time and returns the next level in `A`; it drives no
pad, so firmware still owns the pins and the pin rules of section 3.3 are
unchanged. A bit is therefore `SER_NEXT` plus an `OUT`, and the `WAIT` that sets
the bit period is the same instruction UART uses.

`SER_LD` deliberately keeps the running level and ones count rather than
restarting them: a packet is one continuous NRZI stream and one continuous
stuffing window, so a byte boundary must not inject a transition or reset the run
of ones. Clear both with `SER_SET` when starting a fresh packet. This distinction
is what makes a multi-byte packet correct, and it was found by writing one: the
first version reset the line state per byte, which the single-byte test could not
see.

The blocks are exercised at packet level, not just symbol level.
`programs/usb_data_tx.s` sends a complete low-speed data packet on `uio[0]` — SYNC,
PID DATA0, two payload bytes and the complemented CRC-16/USB — using nothing but
`SER_LD`/`SER_NEXT` for the wire and `CRC16_ADD`/`CRC16_LO`/`CRC16_HI` for the
checksum. `test_usb_data_packet` compares the entire emitted level stream against
an independent multi-byte NRZI + stuffing encoder, then decodes it back to bytes
and compares those against the packet it asked for, so a boundary error cannot
hide inside a per-byte view.

The three blocks cost 4,749 um2 together, 1.5% of the mapped area, and all are
covered by tests rather than asserted: the CRC test checks the standard check
value and a reference CRC-5, the line-coder test compares the emitted level
sequence against an independent NRZI + stuffing reference including the stuffed
zero after six ones, the packet test covers the stream across byte boundaries,
and the receiver test drives a reference encoder into `RX_BIT` and checks both
the decoded bytes and the violation latch.

## 4. Host loader

The loader is a write-mostly SPI mode-0 target on `ui_in[7:5]` and `uo_out[7]`.
It is independent of the CPU and remains alive across core resets.

- 32-bit frame: `{command[7:0], address[7:0], data[15:0]}`, MSB first.
- `0x01` writes a 16-bit program word.
- `0x02` writes an 8-bit data byte.
- `0x03` controls `run` (bit 0).
- `0x04` latches a program word for the next frame's MISO readback.
- `0x00` is a no-op / readback frame.

`SCK`, `CS_N`, and `MOSI` are synchronized with two flops. Only the second
stage controls the CPU and loader. The read address is available after 16
bits so the final edge can publish MISO even at the maximum SCK rate. The host must keep
`SCK <= clk/4` and hold `CS_N` for at least two clocks around a frame. The CPU
is held while `CS_N` is low, and held in reset while `run=0`. The normal
sequence is: write control 0, load words/bytes, write control 1.

The configuration pins are still readable as GPIO in run mode. The host must
leave them static while the CPU is running if the firmware uses them.

## 5. Program memory choice

| Configuration | Mapped cell area (D-009) | Fraction of nominal 6x4 | Decision |
|---|---:|---:|---|
| 256 x 16 program, 64 x 8 data | 420,028 µm² | 56% | rejected (D-009) |
| 128 x 16 program, 64 x 8 data | 257,363 µm² | 34% | selected for the earlier 6×4 build |

The table records the program-memory decision as it was measured (D-009), when
the budget was 6×4. At 8×4 that trade-off was revisited (D-032): doubling the
array to 256 words adds 162k µm², and the current design — 256 x 16 program,
128 x 8 data, a 16-entry stack, the 32-entry capture buffer with its trigger,
the CRC registers and the line coder — maps to 526,653 µm² without clock gating, 52.6% of the 8×4
allocation. The first hardened attempt placed 880,759 µm², 72.9% of the core
after timing repair; that was too dense for Metal3 and detailed routing failed,
and two later attempts exceeded six hours. See [verification](verification.md).

The 128-word build was the right answer for 6×4 and is kept as the measured
history. The 256-word build removes the code-size ceiling that forced every
protocol demo into a separate image; a whole protocol pair or a bridge now fits
in one image. A future revision can still use the IHP SRAM macro for a larger
program memory, but only after the LibreLane macro placement/power/LVS flow is
verified (see D-006).

## 6. Why this is not just another 8-bit CPU

- The ISA has **pin-level operations** (`SETB`/`CLRB`/`TGLB`, immediate pin
  writes, `WAIT_PIN`, `WAIT_EDGE`) rather than a memory-mapped GPIO block that
  costs a load/store pair per edge.
- **Exact cycle costs** are an architectural promise, not a compiler hope.
- **Open-drain is part of the pin model**, so target-role I2C is firmware, not a
  board hack.
- The **capture FIFO** makes the same chip a protocol analyzer; the emulator can
  observe the bus it is about to emulate.
- The **loader is simple enough to bit-bang** from any host microcontroller,
  including the RP2350 on the Tiny Tapeout demo board.

Compared with an RP2040 PIO state machine, Proteus-1 has a conventional
processor programming model and a real assembler/ISS, at the cost of less
parallelism. Compared with a fixed peripheral set, it can become a protocol
that did not exist at tapeout. A second execution context would need new architectural
state and a fresh routing and timing assessment.

## 7. Timing and clocking

All RTL uses the rising edge of `clk`. The ASIC synthesis flow maps groups
of eight or more registers sharing an enable to the IHP `sg13cmos5l_lgcp_1`
integrated clock gate. Its internal latch holds the enable stable during
the high phase of the clock. An inactive memory row can therefore retain
its contents without a feedback multiplexer on every bit. Chip reset still
clears the rows when their clock is stopped. No RTL logic generates another
clock. The timing flow checks the clock-gate enables, and gate-level tests
cover reset, writes, readback and restart.

Target: **32 MHz** (31.25 ns). The first hardened run at 48 MHz passed DRC,
LVS, and antenna checks but missed the slow-corner setup constraint by 4.17 ns
over 346 paths; the critical path needs 25.0 ns. That earlier path would have 6.25 ns of margin
at 32 MHz. The expanded design needs its own post-route timing report. The UART examples keep 417 cycles/bit, which is 76.8 kbaud
with 0.08% error. `i2c_master.s` uses `WAIT 156` for roughly 100 kHz, and
`i2c_master_400k.s` uses `WAIT 38` for roughly 386 kHz. `ps2_device.s` uses
`WAIT 167` to stay near 10.5 kHz. SPI master uses a slower, branchy bit loop for
easy probing; the target role samples on `SCK` and can be sped up by shortening
the waits.

The local Yosys/ABC area run does not include place-and-route parasitics. The
Tiny Tapeout GDS action is the authority for the final timing and precheck, and
the 32 MHz build passed it: slow-corner setup slack is +8.90 ns with 0 violating
paths, and the signed-off 8×4 netlist uses 469,393 µm² of placed cells in a
1,208,170 µm² core, 38.9% utilisation. That run predates the 256-word memory,
the 16-entry stack and the trigger. The standalone ungated estimate is
526,653 µm². LibreLane with integrated gating maps to 430,392 µm².
The expanded design needs its own post-route signoff.
`src/config.json`
and `info.yaml` declare 31.25 ns / 32 MHz; do not raise the clock without a new
hardened timing run and a fresh protocol-rate check.

## 8. Risks and limitations

- 256 instruction words is still a finite budget: a complete protocol stack
  fits, but a multi-protocol application still has to choose what to leave out.
  The previous 128-word build forced every demo into a separate image.
- The loader is write-only except for program readback; there is no data-memory
  readback command. Firmware can report data on pins.
- The capture FIFO is 32 entries with 16-bit timestamps; it is for bursts, not
  long traces.
- No interrupts. A blocking `WAIT_PIN` stalls the CPU; concurrent protocols
  require interleaving by hand.
- No SRAM macro. The flop-based program memory is the largest block at 310k µm²,
  and the reason a future revision would need the SRAM flow rather than more
  tiles: 8x4 is already the declared allocation.
- The I2C examples require external pull-ups and a shared ground, as any I2C bus
  does.

## 9. Future work

1. SRAM-backed 512-word program memory after a verified LibreLane macro flow.
2. Dual core or four contexts for concurrent protocols.
3. A receive counterpart to the line coder (NRZI decode plus unstuffing), which a
   USB device role needs for its own tokens, and a Manchester encoder/decoder for
   10BASE-T. The transmit line coder and both CRC registers already exist; there
   is no receive path and no 10BASE-T work at all.
4. A host GUI that loads images and plots capture FIFO traces.
5. An ISA-equivalence proof, or a full formal model of the loader FSM. The six
   proven invariants cover PC freeze, the timer, the capture bound, loader
   framing, idle outputs, and the CALL/RET return stack.
