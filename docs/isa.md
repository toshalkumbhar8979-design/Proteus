# Proteus-1 Instruction Set Architecture (v1.2)

Status: **normative for RTL, assembler, and ISS.** If this document and the RTL
disagree, that is a bug; fix one of them in the same commit.

## 1. Programming model

| Resource | Size | Notes |
|---|---|---|
| `A` accumulator | 8 bits | Main data register |
| `X` index | 8 bits | Data memory index, loop counter, second operand |
| `Y` index | 8 bits | Loop counter (`DJNZ`), second operand |
| `PC` | 8 bits | 256 instruction words |
| Return stack | 16 × 8 bits | Circular; `CALL` pushes `PC+1`, `RET` pops |
| Flags | `Z`, `C`, `N` | Zero, carry/borrow, negative (bit 7) |
| Program memory | 256 × 16 bits | Loaded by host; 8-bit address |
| Data memory | 128 × 8 bits | Byte-addressed; `X[6:0]` or direct `imm[6:0]` |
| Cycle counter | 16 bits | Free-running when the core is enabled |
| Capture | 32 × 32 bits | `{cycle[15:0], uio_in[7:0], ui_in[7:0]}` |

All ordinary instructions retire in **one enabled clock**. The only instructions
that hold `PC` are `WAIT`, `WAIT_PIN0/1`, `WAIT_EDGE`, and `HALT`.

The CPU is held in reset while the host loader's `run` bit is 0. Releasing
`run` starts execution at `PC = 0`. The program counter is 8 bits wide, so a
sequential fetch from address 255 wraps to 0. Branch and call targets use the
whole `imm[7:0]`; the assembler rejects programs that need more than 256 words.

## 2. Instruction encoding

Every instruction is 16 bits:

```
 15   14   13   12   11 | 10   9   8 | 7 ............ 0
+----+----+----+----+---+----+----+--+------------------+
|      opcode (5)       | subop (3) |     immediate     |
+-----------------------+-----------+-------------------+
```

- `opcode = instr[15:11]`
- `subop  = instr[10:8]`
- `imm    = instr[7:0]`

The assembler accepts labels, numeric literals (`0x..`, `0b..`, decimal), and
the directives in §8.

## 3. Opcode map

### 3.1 `ALU` — immediate arithmetic/logic (`opcode = 0`)

`A ← A op imm`; updates `Z`, `C`, `N`.

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `ADD A, imm` | `A + imm`; `C` = carry |
| 1 | `ADC A, imm` | `A + imm + C`; `C` = carry |
| 2 | `SUB A, imm` | `A - imm`; `C` = borrow |
| 3 | `SBC A, imm` | `A - imm - C`; `C` = borrow |
| 4 | `AND A, imm` | bitwise AND; `C = 0` |
| 5 | `OR  A, imm` | bitwise OR; `C = 0` |
| 6 | `XOR A, imm` | bitwise XOR; `C = 0` |
| 7 | `CMP A, imm` | flags from `A - imm`; `A` unchanged |

### 3.2 `SHIFT` — shifts, rotates, increment/decrement (`opcode = 1`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `SHL A` | `A ← {A[6:0], 1'b0}`; `C ← A[7]` |
| 1 | `SHR A` | `A ← {1'b0, A[7:1]}`; `C ← A[0]` |
| 2 | `ROL A` | `A ← {A[6:0], C}`; `C ← A[7]` |
| 3 | `ROR A` | `A ← {C, A[7:1]}`; `C ← A[0]` |
| 4 | `ASR A` | arithmetic right shift; `C ← A[0]` |
| 5 | `SWAP A` | `A ← {A[3:0], A[7:4]}`; `C` unchanged |
| 6 | `INC A` | `A ← A + 1`; `C` unchanged |
| 7 | `DEC A` | `A ← A - 1`; `C` unchanged |

All except `SWAP`, `INC`, and `DEC` update `C`. All update `Z` and `N`.

### 3.3 `LOAD` — constants, memory, register moves (`opcode = 2`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `LDI A, imm` | `A ← imm` |
| 1 | `LDI X, imm` | `X ← imm` |
| 2 | `LDI Y, imm` | `Y ← imm` |
| 3 | `LD A, (X)` | `A ← data[X[6:0]]` |
| 4 | `ST (X), A` | `data[X[6:0]] ← A` |
| 5 | `LD A, (imm)` | `A ← data[imm[6:0]]` |
| 6 | `ST (imm), A` | `data[imm[6:0]] ← A` |
| 7 | `TFR` | register move selected by `imm[2:0]`, see below |

`TFR` codes:

| imm[2:0] | Operation |
|---|---|
| 0 | `A ← X` |
| 1 | `X ← A` |
| 2 | `A ← Y` |
| 3 | `Y ← A` |
| 4 | `X ← Y` |
| 5 | `Y ← X` |
| 6 | reserved (no effect) |
| 7 | reserved (no effect) |

`LOAD` does not affect flags.

### 3.4 `IO` — pins (`opcode = 3`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `OUT UO, A` | `uo_out ← A` |
| 1 | `OUT UIO, A` | `uio_out ← A` |
| 2 | `OUT UIO_OE, A` | `uio_oe ← A` (1 = drive) |
| 3 | `OUT UIO_OD, A` | `uio_od ← A` (1 = open-drain) |
| 4 | `IN UI` | `A ← ui_in` |
| 5 | `IN UIO` | `A ← uio_in` |
| 6 | `OUT UO, imm` | `uo_out ← imm` |
| 7 | `OUT UIO, imm` | `uio_out ← imm` |

`IN` reads the actual pad. `OUT UIO` changes only the output data register; a
pin is driven only where `uio_oe` is 1. `IO` does not affect flags.

**Open-drain rule:** if `uio_oe[i] = 1` and `uio_od[i] = 1`, the pad driver is
disabled whenever `uio_out[i] = 1`, and drives 0 when `uio_out[i] = 0`. This
implements a wired-AND/open-drain pin without external direction juggling.

### 3.5 `BRANCH` — control flow (`opcode = 4`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `JMP imm` | `PC ← imm[7:0]` |
| 1 | `JZ imm` | if `Z`, `PC ← imm[7:0]`, else `PC ← PC+1` |
| 2 | `JNZ imm` | if `!Z`, `PC ← imm[7:0]` |
| 3 | `JC imm` | if `C`, `PC ← imm[7:0]` |
| 4 | `JNC imm` | if `!C`, `PC ← imm[7:0]` |
| 5 | `CALL imm` | push `PC+1`; `PC ← imm[7:0]` |
| 6 | `RET` | pop `PC[7:0]` |
| 7 | `DJNZ Y, imm` | `Y ← Y-1`; if `Y != 0`, `PC ← imm[7:0]`, else `PC ← PC+1` |

All branches retire in one clock. `DJNZ` updates `Z` and `N` from the new `Y`;
`C` is unchanged. The return stack is circular and 16 entries deep; overflow
wraps. Firmware should keep call depth ≤ 16.

### 3.6 `TIME` — delays and pin waits (`opcode = 5`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `WAIT imm` | wait exactly `imm` cycles; `imm = 0` means 256 |
| 1 | `WAIT_PIN0 UI, mask` | wait until `(ui_in & mask) == 0` |
| 2 | `WAIT_PIN1 UI, mask` | wait until `(ui_in & mask) == mask` |
| 3 | `WAIT_PIN0 UIO, mask` | wait until `(uio_in & mask) == 0` |
| 4 | `WAIT_PIN1 UIO, mask` | wait until `(uio_in & mask) == mask` |
| 5 | `WAIT_EDGE UI, mask` | wait until any masked `ui_in` bit changes |
| 6 | `WAIT_EDGE UIO, mask` | wait until any masked `uio_in` bit changes |
| 7 | `HALT` | stop the CPU until the core is reset |

`WAIT n` includes the instruction's own cycle: `WAIT 1` is one cycle, `WAIT 0`
is 256 cycles. `WAIT_PIN*` and `WAIT_EDGE` retire in one cycle if the condition
is already true; otherwise they hold `PC` and sample the pins once per clock.
`WAIT_EDGE` captures the reference pin value on the first cycle of the
instruction and completes when a masked bit differs from that reference.

### 3.7 `BIT` — atomic pin bit operations (`opcode = 6`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `SETB UO, imm` | `uo_out ← uo_out | imm` |
| 1 | `CLRB UO, imm` | `uo_out ← uo_out & ~imm` |
| 2 | `TGLB UO, imm` | `uo_out ← uo_out ^ imm` |
| 3 | `SETB UIO, imm` | `uio_out ← uio_out | imm` |
| 4 | `CLRB UIO, imm` | `uio_out ← uio_out & ~imm` |
| 5 | `TGLB UIO, imm` | `uio_out ← uio_out ^ imm` |
| 6 | `SETB UIO_OE, imm` | `uio_oe ← uio_oe | imm` |
| 7 | `CLRB UIO_OE, imm` | `uio_oe ← uio_oe & ~imm` |

These do not touch `A` and do not affect flags. They are the fastest way to
toggle a clock or chip-select line: one instruction, one cycle.

### 3.8 `MISC` — register and small operations (`opcode = 7`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `NOP` | no effect; 1 cycle |
| 1 | `INC X` | `X ← X+1`; updates `Z`, `N` |
| 2 | `DEC X` | `X ← X-1`; updates `Z`, `N` |
| 3 | `INC Y` | `Y ← Y+1`; updates `Z`, `N` |
| 4 | `DEC Y` | `Y ← Y-1`; updates `Z`, `N` |
| 5 | `A = X` | alias for `TFR 0` |
| 6 | `X = A` | alias for `TFR 1` |
| 7 | `Y = A` | alias for `TFR 3` |

`INC`/`DEC` of `X`/`Y` leave `C` unchanged.

### 3.9 `ALUX` — accumulator with `X` (`opcode = 8`)

Same suboperations as `ALU`, but the operand is `X` instead of `imm`:
`ADD A,X`, `ADC A,X`, `SUB A,X`, `SBC A,X`, `AND A,X`, `OR A,X`,
`XOR A,X`, `CMP A,X`.

### 3.10 `ALUY` — accumulator with `Y` (`opcode = 9`)

Same table as `ALUX`, with `Y` as the operand.

### 3.11 `TIMER` — cycle counter (`opcode = 10`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `TMR_LO` | `A ← timer[7:0]`; latch `timer[15:8]` |
| 1 | `TMR_HI` | `A ← latched timer[15:8]` |
| 2 | `TMR_CLR` | `timer ← 0` |
| 3 | reserved | no effect |
| 4 | reserved | no effect |
| 5 | reserved | no effect |
| 6 | reserved | no effect |
| 7 | `ID` | `A ← 0xA1` (Proteus-1 signature) |

`TMR_LO` followed by `TMR_HI` gives an atomic 16-bit read. The counter
increments once per enabled clock. It is cleared by core reset and `TMR_CLR`.

### 3.12 `CAP` — capture FIFO (`opcode = 11`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `CAP_EN imm` | `cap_en ← imm[0]`; roll mode ← `imm[1]`; trigger mode ← `imm[2]`; enabling resets the edge detector and arms the trigger |
| 1 | `CAP_POP` | `cap_rd ← oldest entry`; advance read pointer |
| 2 | `CAP_UI` | `A ← cap_rd[7:0]` (ui_in byte) |
| 3 | `CAP_UIO` | `A ← cap_rd[15:8]` (uio_in byte) |
| 4 | `CAP_TS` | `A ← cap_rd[23:16]` (timestamp low byte) |
| 5 | `CAP_STATUS` | `A ← {full, empty, count[5:0]}` |
| 6 | `CAP_CLR` | clear FIFO, pointers, and `cap_rd`; re-arm a triggered capture |
| 7 | `CAP_TSH` | `A ← cap_rd[31:24]` (timestamp high byte) |

The capture engine samples `{uio_in, ui_in}` every enabled clock while
`cap_en=1`. Whenever the 16-bit pin vector differs from the previous sample, it
pushes `{timer[15:0], uio_in, ui_in}`. The buffer holds 32 entries.

The timestamp is the whole 16-bit cycle counter: `CAP_TS` returns the low byte
and `CAP_TSH` the high byte, so a program reads one entry with `CAP_POP`,
`CAP_TS`, `CAP_TSH`, `CAP_UIO`, `CAP_UI` and can subtract two timestamps to get a
16-bit interval. Eight bits would alias every 256 clocks, which is shorter than
one bit time at the rates this engine demonstrates (a 76.8 kbaud UART bit is 417
clocks), so a low-byte-only timestamp could not time the traffic it had just
recorded. Firmware that only reads `CAP_TS` sees exactly the low byte it saw
before this field was widened. In the default
FIFO mode (`imm[1]=0`) new events are dropped once it is full; in roll mode
(`imm[1]=1`, written `CAP_EN 3`) the oldest entry is overwritten instead, so when
the program stops the buffer holds the last 32 edges before the stop. `CAP_POP`
on an empty buffer is a no-op (the previous `cap_rd` is retained). `CAP_STATUS`
bits: `[7]=full`, `[6]=empty`, `[5:0]=count`.

**Trigger.** `CAP_EN` with `imm[2]=1` arms a pattern trigger instead of starting
at once. The engine compares the 16-bit pin vector `{uio_in, ui_in}` against the
qualifier every enabled clock and begins recording on the first match of
`(pins & mask) == (value & mask)`. The match cycle seeds the edge detector and is
not itself pushed: a capture starts with the event that follows the trigger, not
with the trigger sample. Until the match the buffer stays empty, so a scope can
be armed before the transaction begins. `CAP_CLR` re-arms it (clears the FIFO and
returns to waiting) without rewriting the mask or calling `CAP_EN` again. The
32-bit pattern is written and read with the `QUAL` instructions in §3.16.

`CAP_POP` and the subsequent `CAP_UI/UIO/TS` are separated by one instruction
boundary; the popped value is available to the next instruction.

### 3.13 `CRC` — CRC helpers (`opcode = 12`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `CRC16_RST` | `crc16 ← 0xFFFF` |
| 1 | `CRC16_ADD` | `crc16 ← step(crc16, A)`; one whole byte per instruction |
| 2 | `CRC16_LO` | `A ← crc16[7:0] ^ 0xFF`; sets `Z`, `N` |
| 3 | `CRC16_HI` | `A ← crc16[15:8] ^ 0xFF`; sets `Z`, `N` |
| 4 | `CRC5_RST` | `crc5 ← 0x1F` |
| 5 | `CRC5_BIT imm` | `crc5 ← step(crc5, imm[0])`; one bit per instruction |
| 6 | `CRC5` | `A ← {3'b0, crc5 ^ 0x1F}`; sets `Z`, `N` |
| 7 | reserved | no effect |

Both CRCs use the reflected USB conventions, so a data packet and a token packet
are each a short instruction sequence rather than a bit-twiddling loop. CRC-16
uses polynomial 0x8005 (reflected 0xA001) with init 0xFFFF and a final XOR of
0xFFFF, and reproduces the published check value `0xB4C8` for the ASCII string
`123456789`. CRC-5 uses polynomial 0x05 (reflected 0x14) with init 0x1F and a
final XOR of 0x1F; a token field is 11 bits rather than a byte, which is why it
steps one bit at a time. Core reset leaves `crc16` at 0xFFFF and `crc5` at 0x1F,
so a program that never issues the reset instruction still starts from the USB
initial value.

### 3.14 `SER` — NRZI line coder with bit stuffing (`opcode = 13`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `SER_LD` | latch `A` (8 bits, LSB first); keeps the line level and ones count |
| 1 | `SER_NEXT` | one bit time: `A ← next line level`, advancing the shifter or emitting a stuffed 0 |
| 2 | `SER_LEVEL` | `A ← line level` |
| 3 | `SER_BUSY` | `A ← 1` while data bits or a stuffed 0 remain; sets `Z`, `N` |
| 4 | `SER_ONES` | `A ← consecutive ones since the last stuffed 0` |
| 5 | `SER_SET imm` | line level ← `imm[0]`; clears the stuffing state |
| 6 | `SER_JK` | `A ← 0x01` when the line level is 1 (J), `0x02` when it is 0 (K) |
| 7 | reserved | no effect |

`SER_NEXT` implements the USB low-speed line code: a data bit of 0 is a
transition, a 1 holds the line, and after six consecutive ones a stuffed 0 (also
a transition) is sent without consuming a data bit. The instruction returns the
new level in `A` and drives no pad, so firmware chooses the pin and the pin
ownership rules of section 3.4 stay intact:

```
loop:  SER_BUSY
       CMP A, 0x01
       JNZ done
       SER_NEXT
       OUT UIO, A
       JMP loop
```

With nothing left to send, `SER_NEXT` returns the current level without advancing,
so a program that ignores `SER_BUSY` repeats a level instead of fabricating a bit
that was never in the byte.

`SER_JK` turns the single line level into the differential pair a USB cable
actually carries: bit 0 is `D-`, bit 1 is `D+`, so level 1 is the J state (D-
high) and level 0 is K (D+ high). Writing the result to `uio_out` with both pins
enabled drives a real J or K, and writing `0x00` drives SE0, which is exactly what
an end-of-packet and a bus reset look like. It drives no pad itself, like the
other `SER` sub-ops, so the two pins stay firmware's choice.

`SER_LD` deliberately **keeps** the running level and the ones count: loading the
next byte of a packet continues the same NRZI stream and the same stuffing
window, which is what USB requires across byte boundaries. Restarting either one
per byte would inject a false transition and could produce seven consecutive
ones. To begin a fresh packet, put the line where it belongs with `SER_SET imm`,
which also clears the stuffing state; a core reset leaves the line at level 1
with no ones counted, so a program that starts from reset needs nothing else.

### 3.15 `RX` — NRZI receiver with stuffing removal (`opcode = 14`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `RX_RST` | clear the reference level, the ones count, the stuffed-bit state and the error latch |
| 1 | `RX_BIT` | one bit time: sample `A[0]` as the line level; `A` ← decoded data bit; `C = 1` when a data bit was produced, `0` when the sample was consumed; `Z = 1` on a stuffing violation |
| 2 | `RX_ONES` | `A ← consecutive decoded ones` |
| 3 | `RX_ERR` | `A ←` the sticky violation latch; sets `Z` when there was no violation |
| 4 | reserved | no effect |
| 5 | reserved | no effect |
| 6 | reserved | no effect |
| 7 | reserved | no effect |

`RX_BIT` is the inverse of `SER_NEXT`, and like it, it drives no pad: the firmware
samples the line with `IN` and passes the level in `A[0]`, so pin ownership stays
with the program.

```
loop:  WAIT_EDGE UI, 0x01   ; a bit time has started on the line pin
       IN UI               ; A = the pins, A[0] is the line level
       RX_BIT              ; A = data bit, C = 1 if this sample was data
       JNC loop            ; C = 0: it was a stuffed bit or the first sample
       ...
```

(`WAIT_PIN0`/`WAIT_PIN1` take a pin **mask**, so a single pin is `0x01`, `0x02`
and so on, not a bit number.)

Three cases return `C = 0`: the very first sample after `RX_RST`, which only
establishes the reference level (a receiver cannot know whether the line moved
before it started listening); the stuffed zero after six ones, which consumes a
bit time without producing data; and a sample taken while an outstanding stuffed
bit was owed. A transition on the wire decodes as `0`, a held level as `1`.

If the stuffed bit turns out to be a one, the run of ones has been violated. That
sets `Z` on the sample and latches `RX_ERR`, and it is deliberately sticky until
`RX_RST`: a receiver that resynchronises silently after bad stuffing turns one
corrupt packet into several plausible ones, and the failure surfaces far from its
cause.

Core reset clears all of it, so a program that starts from reset needs no
`RX_RST` before its first packet.

### 3.16 `QUAL` — capture trigger qualifier (`opcode = 15`)

| sub | Mnemonic | Operation |
|---|---|---|
| 0 | `QUAL_MASK imm` | `qual_mask[8*imm[0] +: 8] ← A` |
| 1 | `QUAL_VAL imm` | `qual_val[8*imm[0] +: 8] ← A` |
| 2 | `QUAL_STAT` | `A ← {6'b0, fired, armed}` |
| 3–7 | reserved | no effect |

`imm[0]` selects the low or high byte and `A` carries the data, so a 16-bit
pattern costs four two-instruction pairs and needs no second operand field. The
qualifier covers both ports: bit 0 of the pattern is `ui_in[0]` and bit 8 is
`uio_in[0]`. `QUAL_STAT` returns `armed = cap_en && trigger mode && !fired` in
bit 0 and the sticky `fired` flag in bit 1. See §3.12 for the matching rule and
for the fact that the match sample is not itself recorded.

`QUAL` does not affect `Z`, `C`, or `N`. The mask and value reset to zero, so an
unwritten qualifier matches every pin vector on the first enabled clock; write
at least the mask before arming a trigger.

### 3.17 EVENT (opcode 16)

All eight instructions take one clock and preserve Z, C and N. The event
table is the existing 32-entry capture FIFO. Only one engine may write
or traverse it at a time. The scheduler never modifies a stored sample.

| Sub | Instruction | Effect |
|---:|---|---|
| 0 | `EV_PUSH imm` | Append timestamp X:Y (X high) and sample A:imm (A high) when capture is off and space is available. |
| 1 | `EV_PLAY imm` | Start at the oldest entry. Bit 0 selects UI/imm (0) or UIO/A (1). Other bits are ignored. |
| 2 | `EV_STOP` | Abort playback, release UO to the CPU and clear injected/rejected flags. Keep the table and configuration. |
| 3 | `EV_MASK imm` | Select UO bits driven during playback and after completion. Reset mask is FF. |
| 4 | `EV_FAULT imm` | Set XOR mask at zero-based entry X[4:0]. Zero disables injection. Configuration persists across plays. |
| 5 | `EV_STAT` | Read status into A. Bits 7:5 are zero. |
| 6 | `TRIG_MODE imm` | Set the pattern qualifier rule for triggered capture. Configure before arming. |
| 7 | `PIN_LIMIT imm` | Set the additional pin-wait sample budget. Zero restores indefinite waiting. Clear timeout. |

**Status.** Bit 0 indicates playback in progress, bit 1 indicates overlay
ownership, bit 2 records the last pin wait timeout, bit 3 indicates a
nonzero XOR applied to the selected sample this play, and bit 4 latches
a rejected command. A mask of zero can hide an active overlay. The CPU
continues writing its UO register underneath the mask. The loader takes
priority over all UO bits and pauses the scheduler with the CPU.

**Time origin.** EV_PLAY emits entry zero on its own edge and sets the
next cursor value to that timestamp plus one. Each enabled clock compares
the cursor to the next timestamp, emits on equality and increments the
cursor modulo 65,536. The first timestamp sets the origin, not a delay.
Equal successive timestamps are separated by one full wrap. WAIT, HALT
and TMR_CLR do not interrupt playback. The last value remains driven until
EV_STOP, CAP_CLR, another successful play or core reset. A single-entry
play acquires ownership and completes on the same edge.

**Conflicts.** Disable capture before EV_PUSH or EV_PLAY. A full append,
empty play, either operation during capture or playback, and CAP_POP or
CAP_EN during playback set rejected and leave the table intact. A blocked
pop returns a zero record. CAP_CLR aborts playback, releases the overlay,
clears injected and rejected, and empties the table. EV_STOP leaves the
capture enable unchanged. A simultaneous scheduled edge uses the previous
fault settings. A stop or clear takes priority over that edge.

**Trigger rules.** With CAP_EN bit 2 set, mode 0 fires on the first masked
match, mode 1 on entry into the matching pattern, mode 2 on exit from it,
and modes 3 through 255 after that many consecutive matches. The arm or
clear cycle seeds the previous match and resets the streak. The firing
sample seeds change detection and is excluded from the recording.

**Timeout.** A level that already matches retires in one clock. Otherwise
PIN_LIMIT N permits N further samples after the initial level check or
edge reference. A match on sample N wins. On expiry the PC advances and
EV_STAT bit 2 sets. A new pin wait, PIN_LIMIT or reset clears it. Ordinary
WAIT and HALT are unaffected. All new controls except the output mask
reset to zero, so older programs retain their original behavior.

### 3.18 Reserved opcodes

`opcode = 17..31` are reserved. They execute as `NOP` and must not be used.
The assembler emits an error for them.

## 4. Flags

- `Z` = 1 when the last flag-affecting result is zero.
- `N` = bit 7 of the last flag-affecting result.
- `C` = carry/borrow for arithmetic, shifted-out bit for shifts/rotates, 0 for
  logic operations. `INC`/`DEC`, `SWAP`, `LDI`, `LOAD`, `ST`, `TFR`, `IO`,
  `BIT`, `BRANCH` (except `DJNZ`), `WAIT`, `TIMER`, `CAP`, and `QUAL` do not
  change `C`.

## 5. Cycle-accurate timing

The core executes on rising `clk` edges while `run=1`, the synchronized
loader chip select is inactive and `HALT=0`. The scheduler continues during
waits and HALT whenever the loader leaves the running core enabled.

| Instruction | Cycles |
|---|---|
| all ordinary instructions | 1 |
| `WAIT n` | `n` (n=1..255; n=0 → 256) |
| `WAIT_PIN*`, `WAIT_EDGE` | ≥1, until match or configured timeout |
| `HALT` | 1, then no further execution |

Pin writes take effect at the clock edge that retires the instruction. Software
therefore sees a stable one-cycle grid: a `TGLB UO, 1` instruction toggles the
pin once every cycle when placed in a loop, and a `WAIT` sequence produces exact
delays.

## 6. Reset

`rst_n` low resets the entire chip, including the loader. The loader's `run`
bit is also cleared. Chip reset zeroes program and data RAM. Leave CS high
for at least two clocks after releasing reset so the loader is ready. A
software stop preserves both RAMs. The reference host fills unused words with
`NOP` (`0x3800`). A zero word executes `ADD A, 0` and can change flags.
The core is held in reset while `run=0`, so writing
`run=0` is the software reset. On `run=1`, the core starts at `PC=0` with
`A=X=Y=0`, flags clear, outputs 0, `cap_en=0`, and the qualifier mask/value
clear with the trigger disarmed.

## 7. Host loader protocol

The configuration port is a write-mostly synchronous serial target:

| Signal | Pin | Direction |
|---|---|---|
| `CFG_CS_N` | `ui_in[7]` | host → chip, active low |
| `CFG_SCK` | `ui_in[6]` | host → chip |
| `CFG_MOSI` | `ui_in[5]` | host → chip |
| `CFG_MISO` | `uo_out[7]` | chip → host (readback) |

`CFG_SCK` is synchronized to `clk`; use `f_SCK ≤ f_clk/4`.

Each frame is 32 bits, MSB first:

```
bit 31..24   bit 23..16   bit 15..0
 command      address      data
```

| Command | Meaning |
|---|---|
| `0x01` | write program word: `prog[address] ← data[15:0]` |
| `0x02` | write data byte: `data[address[6:0]] ← data[7:0]` |
| `0x03` | control: `run ← data[0]` (all other bits ignored) |
| `0x04` | read program word at `address[7:0]` into the MISO holding register |
| `0x00` | no operation (useful as a read-response frame) |

Readback is pipelined. Command `0x04` loads the 16-bit holding register; the
**next** frame shifts it out on `CFG_MISO`, MSB first, during its first 16 SCK
rising edges. The host samples MISO on the rising edge (SPI mode 0). The two
frames may share a single CS assertion or use separate assertions. Allow at
least two system clocks on each side of the frame when changing CS.

The loader carries an 8-bit address on the wire. For a program word all eight
bits reach the 256-word memory; for a data byte `address[6:0]` selects one of the
128 bytes. The CPU is halted while `CFG_CS_N` is low. To reprogram safely:

1. Send control `0x03` with `data=0x0000` (run=0, core reset).
2. Send program/data frames.
3. Send control `0x03` with `data=0x0001` (run=1).

`uo_out[7]` is MISO only while `CFG_CS_N` is low. After configuration it is a
normal CPU-controlled output. The host must leave `ui_in[7:5]` static while the
CPU is running if the firmware uses them as GPIO.

## 8. Assembler syntax

```asm
; comment
.equ NAME, value
.org 0x00
start:
    LDI A, 0x55
    OUT UO, A
    WAIT 10
    JMP start
```

- Labels end with `:` and resolve to word addresses.
- `.equ` defines a constant (no forward references).
- `.org` sets the current word address.
- `.byte`, `.word`, `.fill`, `.align` emit data into the program image; they
  are useful for lookup tables and self-test vectors.
- `DB`/`DW` are aliases for `.byte`/`.word`.
- `TFR n` accepts a numeric code or the symbolic names in §3.3.
- Immediate operands may be labels (low 8 bits are used), numbers, or
  expressions with `+ - * / & | ^ << >>` and parentheses.

The assembler emits Intel HEX, a listing, and a JSON metadata file with the
symbol table and cycle count. `tools/proteus_asm.py --help` is the authority for
command-line flags.

## 9. Version

ISA v1.2, 2026-12-21, adds EVENT. Program memory is 256 x 16, data memory is 128 x 8, the
return stack is 16 entries, and the PC is 8 bits. An ISA change is one atomic
commit that updates this document, the RTL, the assembler, the ISS, and the
tests together.

## 10. Reference firmware pinouts

These are the pin assignments used by the example programs. They are firmware
choices, not silicon constraints; the CPU can read and drive any pin.

| Example | Pins |
|---|---|
| `uart_tx.s` | TX on `uo_out[7]` (bit-rotated byte), 8N1, 417 cycles/bit at 32 MHz (76.8 kbaud) |
| `uart_rx.s` | RX on `ui_in[3]`, 8N1, 417 cycles/bit at 32 MHz (76.8 kbaud) |
| `spi_master.s` | `uio[0]=CS_N`, `uio[1]=MOSI`, `uio[2]=MISO`, `uio[3]=SCK`; CPOL=0, modes 0–1 |
| `spi_master_cpol1.s` | same pins; SCK idles high, CPOL=1, modes 2–3 |
| `spi_target.s` | `ui[0]=CS_N`, `ui[1]=MOSI`, `ui[2]=SCK`; received byte on `uo_out`, mode 0 |
| `i2c_master.s` | `uio[2]=SCL`, `uio[3]=SDA`, open-drain, external pull-ups, ~100 kHz |
| `i2c_master_400k.s` | same pins; WAIT 38 bit loop, ~386 kHz at 32 MHz |
| `i2c_target.s` | `uio[2]=SCL`, `uio[3]=SDA`, address 0x28, received byte on `uo_out[6:0]` |
| `ps2_device.s` | `uio[0]=DATA`, `uio[1]=CLK`, open-drain, 11-bit device frame |
| `capture_demo.s` | captures `ui_in[1:0]` changes; reports on `uo_out` |

The configuration port is always `ui_in[7]=CS_N`, `ui_in[6]=SCK`,
`ui_in[5]=MOSI`, and `uo_out[7]=MISO` while CS_N is low.
