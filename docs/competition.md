# Proteus-1 — Competition Write-Up

## The thesis

The competition asks for a general-purpose protocol emulator: a chip that can
become a protocol it was not designed for. The easy answer is to put a UART, an
SPI block, and an I2C block on the die and call it flexible. That answer fails
the actual test. A fixed peripheral set can only emulate the protocols someone
anticipated at tapeout.

Proteus-1 starts from the opposite direction. Protocol emulation is a **timing**
problem: drive a pin, wait a known number of clocks, sample a pin, repeat. So
the chip is a CPU whose instruction set makes pins and time first-class, and
whose timing is an architectural promise rather than a compiler hope. Every
ordinary instruction retires in exactly one clock. The only multi-cycle
instructions are explicit waits. Firmware can be read as a timing diagram.

That is the whole design argument. Everything else — the assembler, the ISS, the
loader, the capture FIFO — exists to make that argument usable and checkable.

## What is on the chip

| Block | Implementation |
|---|---|
| Core | 8-bit single-cycle CPU, `A`/`X`/`Y`, 8-bit `PC`, 16-deep return stack, `Z`/`C`/`N` |
| Program | 256 × 16 asynchronous-read RAM, host write port |
| Data | 128 × 8 RAM, direct and `X`-indexed |
| Pins | 8 in, 8 out, 8 bidir with per-bit output enable and open-drain |
| Timing | 16-bit free-running cycle counter; `WAIT`, `WAIT_PIN`, `WAIT_EDGE` |
| Capture | 32 × 32 FIFO of `{timer[15:0], uio_in, ui_in}` on pin changes |
| Host port | SPI mode-0 loader, 32-bit frames, program readback |
| Helpers | CRC-16/USB per byte, CRC-5/USB per bit, NRZI + bit-stuffing serialiser with its receiver, and the differential J/K mapper, for about 4,749 µm² |

The ISA has seventeen instruction classes and 136 opcode/subop combinations. The encoding is
regular enough for a small decoder and readable enough for hand-written
firmware. The complete reference is in [`isa.md`](isa.md).

## What is novel

**The same table records and plays back an unfamiliar bus.** The scheduler
can replay one byte of a captured trace or generate a firmware-defined
sequence. The CPU can work on other pins during playback. A programmable
XOR mask allows one recorded event to be perturbed without losing the
original. The [two replay workflows](replay.md) exercise autonomous and
host-assisted operation.

**Timing is part of the ISA, not a peripheral.** `WAIT n` is exactly `n` clocks,
including its own cycle. This makes a 417-cycle UART bit two waits
(`WAIT 255` + `WAIT 158`) plus four single-cycle instructions, with no baud generator,
no prescaler, and no interrupt jitter. The same arithmetic produces I2C delays
and SPI edges.

**Open-drain is a first-class pin mode.** Each bidirectional pin has an output
enable bit and an open-drain bit. The pad driver is disabled when the pin is
released, so I2C and wired-OR buses need no external glue and no board hack.
Target-role I2C is firmware, not a special case in silicon.

**The emulator can observe.** The capture FIFO records 32 pin transitions with
16-bit timestamps while the CPU runs. The same chip that drives a bus can capture
it, drain the FIFO, and decode or replay the waveform. That is the "protocol
analyzer" half of the tool, and it is useful before a protocol is understood
well enough to emulate it.

**The host loader is deliberately simple.** A 32-bit SPI frame writes one
program word, one data byte, or the run bit. Program readback is pipelined so a
host can verify what it loaded. Any microcontroller can bit-bang it; the
reference host is a single MicroPython file.

**The golden model is independent.** The Python ISS was written from the ISA
document, not generated from the RTL. The randomized co-simulation compares
every architectural register after every clock, so a decoder or flag bug cannot
hide behind a protocol test that only checks the final byte.

## Protocols demonstrated

All of these run on the RTL through the real loader and are checked by cocotb:

| Protocol | Role | Result |
|---|---|---|
| UART 8N1, 76.8 kbaud at 32 MHz | Transmitter | `P1\n` decoded at 417 cycles/bit |
| UART 8N1, 76.8 kbaud at 32 MHz | Receiver | `0x5A` received with centre sampling |
| SPI modes 0–3, MSB first | Controller | `0xA5` sampled on each mode's edge |
| SPI modes 0–3, MSB first | Target | `0xA5` received in each mode from a cocotb controller |
| I2C ~100 kHz, address `0x28` | Controller | START, address, `0x42`, ACK, STOP |
| I2C ~400 kHz, address `0x28` | Controller | Same exchange; SCL period measured at 80–84 clocks |
| PS/2 device-to-host | Device | 11-bit frame, odd parity, open-drain clock/data, `0x5A` |
| PS/2 host-to-device | Device receiver | 11-bit frame sampled on the host clock, `0x5A` |
| JTAG 1149.1 | Master | TAP reset, 32 TCK, Shift-DR, `0x1A5A5A5D` IDCODE clocked out and checked |
| I2C ~100 kHz, address `0x50` | Target | Address match, ACK, data `0x42` |
| I2C ~400 kHz, address `0x50` | Target | Same target with 80-clock SCL periods |
| Capture FIFO | Analyzer | 32 timestamped pin changes, drained in order, FIFO or roll mode |
| Pin waits | Timing | Level and edge stalls released exactly |

Both ends of UART, SPI, and I2C are implemented in firmware. That matters for
the flexibility claim: the chip is not relying on a hardware block to be the
hard part of either role.

## Replaying an unfamiliar waveform

The [capture and replay demo](replay.md) learns the timing of a four-bit
sequence through the pins. Firmware exports the trace and a host script
turns it into an assembly program. The test reloads that program into the
same chip and measures the replay, including two changes one clock apart.
The host needs no protocol decoder. A 32-entry FIFO and 256-word program
store bound the recording and replay lengths.

## Verification

The verification story is the part most likely to decide a close competition.
Proteus-1 uses five checks:

1. **Directed cocotb tests through the loader.** Thirty-six pin-level tests drive real
   frames, real pin waveforms, and real bus models. They check what a scope
   would see, not internal signals.
2. **Exhaustive and randomized RTL/ISS lock-step.** Every opcode/subop pair in
   the 17 x 8 encoding space runs on both models for 30 clocks, then a generated
   program with randomized instructions runs for 1,000 enabled clocks.
   After every clock, every architectural register must match the Python model.
   A mismatch prints the instruction, PC, and the first differing state.
3. **Toolchain unit tests.** Fourteen tests cover all 136 encodings, every mnemonic,
   directives, assembler errors, ISS arithmetic, exact `WAIT` semantics, and
   stack behaviour.
4. **Formal properties.** Six invariants are proven with yosys SAT, each as a
   bounded model check and as a temporal-induction proof: the PC is frozen while
   the core is disabled, the cycle timer only advances by one or is cleared, the
   capture FIFO never reports more entries than it holds, an idle loader has an
   empty frame shifter, stopped out-of-frame outputs are all low, and a CALL/RET
   pair moves the return-stack pointer and its data together. These are the
   properties the host loader and the firmware rely on, not decoration.
5. **FPGA portability.** The ECP5-25F build places and routes at an
   estimated 49.83 MHz against the 32 MHz target. It uses 4,492 combinational
   cells and 2,015 flip-flops. Both memory implementations pass the same 40
   RTL tests. Physical pins and board behavior remain unverified.

The 256-word build hit GitHub’s six-hour limit in detailed routing.
The revised reset network, synthesis strategy and integrated clock gates
reduced mapped area from 735,392 to **430,392 µm²** in the [LibreLane
comparison](verification.md#six-hour-routing-limit). The gates share a
write enable across a row of storage. This removed thousands of feedback
paths and reduced the number of hold buffers needed after clock-tree
synthesis. The banked program store maps the full design to 429,556 µm².
The [routed layout](../hardened/closed/) uses 523,055 µm² and meets 32 MHz with
+7.0175 ns worst setup and +0.0774 ns worst hold. All three extracted corners
passed slew, capacitance and fanout checks. The layout passed Magic DRC,
LVS, antenna checks, 10 Tiny Tapeout prechecks and 36 pin-level tests.
The [report](verification.md#4-hardened-build) includes the clock-path comparison.

The following results describe only the earlier **8×4** build of
`18f08e0`, before the larger memories, stack and trigger. The Tiny Tapeout GDS action
([run 43957356626](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/43957356626))
produced a clean 8×4 SG13CMOS5L layout: 469,393 µm² of placed cells (38.9%) in a
1,208,170 µm² core, 0 DRC errors, 0 LVS errors, 0 antenna violations, and a
passing precheck. Because the first run missed setup at 48 MHz, the clock was
re-declared at 32 MHz; this build closes timing at every corner with
**+8.90 ns** of slow-corner setup slack and 0 violating paths, and burns 8.71 mW
typical. The 23 pin-level tests of that build also pass on its hardened netlist;
the current suite has 40 tests, including 36 pin-level tests.

## What a judge can reproduce

The [capture and replay experiment](replay.md) uses two programs on the
same chip. One captures timestamped changes. A host translates that trace
into a new program, and the chip replays the edges without knowing the
protocol. The test measures all five output values and their timing at the
pins, including adjacent clocks and a delay longer than one WAIT can encode.

UART, SPI and I2C use the same instruction set and pin hardware. Their
firmware shows both sides of an exchange. The PS/2, JTAG and USB examples
show where firmware alone suffices and where CRC and line coding help.
The USB demonstration covers packet framing. A complete USB device and
10BASE-T remain outside the demonstrated scope.

## What comes next

Review the electrical warnings and verify both Actions runs on the
submission revision. A physical board run would check the loader and
pin timing against real peripherals. The [verification report](verification.md)
separates the measured results from the remaining work.

## How AI was used

AI coding assistants were used to draft documentation, propose RTL and test
structures, and help debug simulation failures. Every RTL change was elaborated,
linted, and exercised by the test suite; every number in this repository comes
from a command that can be rerun. No claim in the write-up is based on an
unexecuted suggestion. The design decisions, trade-offs, and final review are
the author's.

## Reproduce it

```sh
(cd test && make -B)                           # 40 RTL tests
python3 -m pytest -q tools/test_isa.py          # 14 toolchain tests
./scripts/build_programs.sh                     # all example images
./scripts/formal.sh                             # 6 proven invariants
./scripts/synth_fpga.sh                         # ECP5 map, place, route, Fmax
PDK_ROOT=$HOME/pdk/IHP-Open-PDK ./scripts/synth_area.sh
```

Repository: see the project README for the layout and the loader pinout.
