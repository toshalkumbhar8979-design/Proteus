# Proteus-1 — Competition Write-Up

## Can we reproduce a fault before we understand the bus?

A peripheral fails on one short exchange. Capturing the trace tells us what
the pins did. To isolate the fault, we also want to replay those edges and
change a single bit on a single clock. Proteus-1 does both with a 32-entry
table shared between capture and playback.

In the [fault injection example](../programs/event_fault.s), three events
are one and then eleven clocks apart. The timer wraps between the last two.
The scheduler drives the low nibble while the CPU updates the high nibble.
With the fault enabled, the pins show `81 46 43` in hexadecimal. Clearing
the fault mask restores `81 42 43` without changing the recorded data.
The [replay guide](replay.md) explains how to repeat the experiment.

The same hardware runs a UART, either end of an SPI or I²C exchange, or
new firmware loaded after fabrication. At 32 MHz, every ordinary instruction
takes 31.25 ns. The programmer can count clocks directly from the assembly.
[Watch nine simulated traces](images/demo.gif) or inspect the
[verified layout and test results](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/52158766920).

## What is on the chip

| Block | Implementation |
|---|---|
| Core | 8-bit single-cycle CPU, `A`/`X`/`Y`, 8-bit `PC`, 16-deep return stack, `Z`/`C`/`N` |
| Program | 256 × 16 asynchronous-read RAM, host write port |
| Data | 128 × 8 RAM, direct and `X`-indexed |
| Pins | 8 in, 8 out, 8 bidir with per-bit output enable and open-drain |
| Timing | 16-bit cycle counter, fixed waits and programmable pin-wait deadlines |
| Capture and replay | 32 × 32 table of `{timer[15:0], uio_in, ui_in}`, trigger filters, masked output and indexed XOR |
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

**Timing is part of the ISA.** For 1–255, `WAIT n` takes exactly `n` clocks,
including its own cycle. This makes a 417-cycle UART bit two waits
(`WAIT 255` + `WAIT 158`) plus four single-cycle instructions, with no baud generator,
no prescaler, and no interrupt jitter. The same arithmetic produces I2C delays
and SPI edges.

**Open-drain is a first-class pin mode.** Each bidirectional pin has an output
enable bit and an open-drain bit. The pad driver is disabled when the pin is
released. The I²C examples require external pull-ups on SDA and SCL.
Firmware handles target address matching, acknowledgements and data sampling.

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
| I2C 100 kHz, address `0x28` | Target | 320 clocks per period, write byte `0x50`, two ACKs, data `0x42` |
| I2C 400 kHz, address `0x28` | Target | Same firmware with 80 clocks per period |
| Capture FIFO | Analyzer | 32 timestamped pin changes, drained in order, FIFO or roll mode |
| Pin waits | Timing | Level and edge waits, deadline expiry and recovery |
| Replay | Stimulus generator | On-chip capture followed by autonomous playback while the CPU halts |
| USB low-speed framing | Packet transmitter | CRC, NRZI, stuffing logic, J/K mapping and end of packet. No PHY compliance claim |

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

An SPI loader transaction starts each pin-level experiment. The same test
can therefore run on the RTL and on a flattened netlist. Four additional
RTL tests compare internal state against an independent Python model.

1. **Directed cocotb tests through the loader.** Thirty-six pin-level tests drive real
   frames and sample the output pins. In the I²C target tests, a separate
   monitor counts 18 SCL intervals per transaction, including ACKs and the
   rise before STOP. This catches extra setup delays in the bus model itself.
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
   properties the loader and firmware rely on.
5. **FPGA portability.** The ECP5-25F build places and routes at an
   estimated 49.83 MHz against the 32 MHz target. It uses 4,492 combinational
   cells and 2,015 flip-flops. Both memory implementations pass the same 40
   RTL tests. Physical pins and board behavior remain unverified.

## Physical implementation

An early 256-word build hit GitHub’s six-hour limit in detailed routing.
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

The first two detailed routes identify antenna loads and short data paths.
Running those routes consecutively left too little time for the final route.
The [concurrent flow](../physical/routes/) builds the same global layout in
each job. It lets the next job start using the previously measured changes.
The preceding job must then reproduce that exact input from scratch. A
mismatch blocks publication. The final job routes the design and runs
extraction, timing, DRC and LVS. The [independent fallback](../hardened/)
uses Tiny Tapeout's custom GDS action on the locally verified files.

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

The next hardware experiment would load the same firmware on the demo
board and measure SCL and SDA with real pull-ups. This would test analog
rise time and board loading beyond the digital bus model. The [verification report](verification.md)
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
