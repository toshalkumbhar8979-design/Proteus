# Proteus-1

**A field-reprogrammable protocol engine for the Jane Street × Tiny Tapeout ASIC
competition.** One 8×4 CMOS5L tile set, reprogrammable after fabrication, with
an assembler, a cycle-accurate ISS, and a cocotb verification suite.

Proteus-1 is not a bag of fixed UART, SPI, and I2C peripherals. It is a
cycle-deterministic 8-bit CPU whose instruction set is built around pins, edges,
and time, plus a host loader and a capture FIFO for looking at live buses.

## In sixty seconds

Proteus-1 turns one 8×4 chip into a UART, an SPI controller or target, an
I2C peer, a PS/2 interface or a JTAG controller by loading different firmware.
Ordinary instructions take one clock. The assembler, simulator and RTL share
a timing model that lets a program specify the spacing between pin changes.

**[Capture and replay with one upload](docs/replay.md).** A trigger starts
recording, then an independent scheduler reproduces the captured waveform
while the CPU is halted. Firmware can also queue its own events, change one
symbol with an XOR mask, and keep driving unrelated pins. A separate host
compiler remains available for editing a recording before replay.

The test suite also checks UART, SPI and I2C waveforms, exercises the USB
line coder and CRC helpers, and compares all 136 opcode/subop pairs against
the instruction-set simulator. Six formal properties cover specific control
and storage invariants. The [local layout](hardened/) includes the complete event engine.

![Proteus-1 architecture showing capture, scheduler and output selection](docs/images/block_diagram.png)

*Capture and replay share the 32-entry table below the core.
[Architecture](docs/architecture.md) · [Diagram source](docs/figures/block_diagram.tex) · [Vector PDF](docs/images/block_diagram.pdf)*

![Nine simulated Proteus-1 traces with a moving clock cursor and decoded pin values](docs/images/demo.gif)

**Watch the signals.** The first three scenes show autonomous replay, a
single injected fault and recovery from a missing edge. The next six show
UART, SPI, I²C, PS/2, a USB DATA0 packet and rolling capture. Each trace
comes from a passing cocotb test. Playback is slowed for readability. The
input and replay traces in the first scene are aligned at their first event.

The earlier [five-scene video](docs/demo.mp4) is also available (1320 × 720,
38 s). Its source is [make_demo_video.py](scripts/make_demo_video.py).

## Why a protocol CPU?

Protocol emulation is a **timing** problem, not a peripheral checklist.

- Every ordinary instruction retires in **exactly one clock**. No pipeline, no
  branch penalty, no hidden wait state.
- `WAIT n` burns exactly `n` clocks (0 means 256).
- `WAIT_PIN0/1` and `WAIT_EDGE` stall on a masked pin level or edge.
- `SETB` / `CLRB` / `TGLB` change pins without touching the accumulator.
- A 16-bit cycle counter timestamps every capture.
- The 32-entry capture FIFO records `{timer[15:0], uio_in, ui_in}` on every pin
  change, with a masked pattern trigger, so the same chip can **observe** a bus
  as well as drive it.
- Each bidirectional pin has output enable **and open-drain** control, which is
  what I2C, wired-OR buses, and target-role emulation need.

New protocols are firmware loaded over the configuration port after
fabrication. The same chip can be a UART, an SPI controller in modes 0–3, an
I2C target, a PS/2 device or host receiver, a JTAG/SWD bit-banger, or a small logic analyzer.

## Verified today

The [full build](https://github.com/toshalkumbhar8979-design/Proteus/actions/workflows/gds.yaml) starts from RTL.
The [fallback](https://github.com/toshalkumbhar8979-design/Proteus/actions/workflows/verified-gds.yaml) checks the source
and layout hashes before packaging the [locally verified GDS](hardened/).
Both run Tiny Tapeout precheck and exercise the submitted gate netlist.

| Item | Result |
|---|---|
| RTL | 6 Verilog-2001 modules, one clock, every flop reset or loaded before use |
| Cocotb tests | **40/40 pass** (scheduler, autonomous replay, indexed faults, bounded waits, reset, back-to-back loader at clk/4, replay, 256-word program/128-byte data/16-deep stack, ALU/memory, waits, timer, UART, SPI controller/target modes 0–3, I2C master/target 100/400 kHz, PS/2 both directions, JTAG master, capture + trigger + overflow + roll + 16-bit timestamp span, CRC-16/CRC-5, USB line code transmit and receive, a differential USB packet with SE0, opcode sweep, co-simulation) |
| RTL vs ISS | all 136 opcode/subop encodings executed in lock-step, plus 1,000 randomized cycles; every architecturally visible register compared |
| Assembler/ISS tests | **14/14 pass** |
| Synthesis | **430,392 µm²** mapped in LibreLane with IHP integrated clock gates. The standalone ungated comparison measured 526,653 µm². See [verification](docs/verification.md#3-synthesis-and-lint). |
| Latches / multiply / divide | none (`check -assert` passes) |
| Lint | Verilator reports one unused architectural flag, `N`. |
| GDS / precheck | Local 8×4 CMOS5L build passed 10/10 Tiny Tapeout prechecks, Magic DRC and LVS. OpenROAD reports zero antenna violations. |
| Post-route timing | **32 MHz** with **+0.8234 ns** worst setup and **+0.0565 ns** worst hold. See [electrical warnings](docs/verification.md#4-hardened-build) before relying on these margins. |
| Hardened area | 519,838 µm² of standard cells, **43.03%** of the 1,208,170 µm² core. The 8×4 template measures 1,724.16 × 710.64 µm. |
| Gate-level | **36/36 pin-level tests pass** on both the synthesis and routed netlists. Four internal state checks run at RTL only. |
| Formal | **6 invariants proved** with yosys SAT, bounded and by induction (PC freeze, timer monotonicity, FIFO bound, loader frame isolation, idle outputs, CALL/RET return stack) |
| FPGA portability | ECP5 25k, 4,492 combinational cells, 2,015 flip-flops, **49.83 MHz** routed estimate against a 32 MHz target. No board run. |

## The layout

![Routed Proteus-1 core showing four metal layers and vertical power straps](docs/images/die.png)

*KLayout rendering of the [8×4 GDS](hardened/). Metal1 through Metal3 show
local wiring. The dark vertical bars on Metal4 carry power. This view
covers the user macro. The carrier and pad ring are outside its boundary.*

## One core, every protocol

There is no UART block, no SPI block, no I2C block. The table below is the same
core running 22 firmware images across ten protocol roles.
Every row is a cocotb test against the RTL through the real loader, not a
hand-written waveform.

| Protocol | Role | Timing at 32 MHz | Mechanism in firmware | Test |
|---|---|---|---|---|
| UART 8N1 | transmitter | 76.8 kbaud, 417 clocks per bit | `ROR`, `OUT UO`, two waits and loop control | `test_uart_tx` |
| UART 8N1 | receiver | 76.8 kbaud | `WAIT` to the bit centre, sample `ui_in` | `test_uart_rx` |
| SPI | controller | modes 0–3, both clock polarities | drive SCK, sample on the active edge | `test_spi_master`, `test_spi_other_modes` |
| SPI | target | modes 0–3 | `WAIT_PIN` on the selected SCK edge, shift on the pad | `test_spi_target`, `test_spi_target_modes` |
| I2C | controller | ~100 kHz and ~386 kHz (156 and 38-clock half periods) | open-drain `uio`, `WAIT` per phase | `test_i2c_master`, `test_i2c_master_400k` |
| I2C | target | 100 kHz and 400 kHz | open-drain ACK, edge waits on SCL | `test_i2c_target`, `test_i2c_target_400k` |
| PS/2 | device | ~10.5 kHz (9 × `WAIT 167`) | open-drain clock and data, odd parity | `test_ps2_device` |
| PS/2 | device receiver | host-paced | sample DATA on the falling edge, start/8 data/parity/stop | `test_ps2_receive` |
| JTAG | master | TCK half period from `WAIT` | TAP walk to Shift-DR, 32-bit DR scan | `test_jtag_idcode` |
| USB low speed | data packet | 21/22-clock dither, 1.506 Mbit/s (inside ±1.5%) | `SER_LD`/`SER_NEXT` line code, `SER_JK` differential pair on D-/D+, SE0 end-of-packet, `CRC16_ADD`/`LO`/`HI` payload CRC | `test_usb_data_packet` |
| USB low speed | packet receiver | 21 clocks per bit | `RX_RST`/`RX_BIT` undo NRZI and stuffing, violation latched | `test_nrzi_receive` |
| Scheduler | replay | one output update per clock | Masked output, timed events, indexed bit flips | `test_scheduled_fault`, `test_autonomous_replay` |
| Capture | analyzer | every pin change, 32 entries deep with 16-bit timestamps; FIFO or roll mode | `CAP_EN`, drain through `CAP_UI`/`CAP_UIO`/`CAP_TS`/`CAP_TSH` | `test_capture`, `test_capture_overflow`, `test_capture_roll`, `test_capture_timestamp_span` |

Both ends of UART, SPI and I2C are firmware. That is the flexibility claim made
concrete: the hard part of either role is a program, not a hard macro. The price
is that peak throughput is set by the instruction loop, so this design competes
on exactness and reconfigurability, not on raw bit rate.

![JTAG scan waveform: TCK, TMS, TDI and TDO captured from the cocotb run, with
the sampled bits under the clock edges](docs/images/jtag_waveform.png)

*Captured from the simulation, not drawn: eight of the 32 shift clocks of
`test_jtag_idcode`. `TCK` idles high and is pulsed low by the firmware, `TMS` is
held low for the whole scan, and `TDO` is the modelled TAP shifting out its
IDCODE. Regenerate with `python scripts/make_waveform.py` after
`fst2vcd test/tb.fst > test/tb.vcd`.*

## ISA at a glance

Sixteen-bit words: 5-bit opcode, 3-bit sub-opcode,
8-bit immediate. Seventeen instruction classes cover ALU, shifts, load/store, pin I/O, branches, calls, waits, timer, capture, events, CRC, and the USB line coder. The full encoding, flag rules,
and cycle costs are in [`docs/isa.md`](docs/isa.md).

```
LDI A, 0x50        ; one cycle
OUT UO, A          ; one cycle
WAIT 255           ; exactly 255 cycles
SETB UIO, 0x08     ; one cycle, no accumulator clobber
WAIT_PIN1 UI, 0x08 ; stall until the pin is high
CALL uart_tx       ; one cycle, 16-deep return stack
```

## Protocol helpers on the die

Three small blocks make line-coded protocols firmware-shaped instead of a timing
argument. All are original RTL, all are single-cycle, and together they cost
**4,749 µm²** — 1.5% of the mapped area.

| Block | Instructions | What it does |
|---|---|---|
| CRC-16/USB | `CRC16_RST`, `CRC16_ADD`, `CRC16_LO/HI` | one byte per instruction, reflected poly 0xA001, init 0xFFFF; reproduces the published check value `0xB4C8` for `123456789` |
| CRC-5/USB | `CRC5_RST`, `CRC5_BIT n`, `CRC5` | one bit per instruction for 11-bit token fields, reflected poly 0x14 |
| USB line coder | `SER_LD`, `SER_NEXT`, `SER_BUSY` | NRZI with bit stuffing: returns the next line level in `A`, so firmware picks the pad |
| USB line decoder | `RX_RST`, `RX_BIT`, `RX_ONES`, `RX_ERR` | the inverse: takes the sampled level in `A[0]`, returns the data bit, consumes the stuffed zero, flags a violation |

A shift-out loop becomes `SER_NEXT` plus an `OUT`, and each CRC is one
instruction per byte or bit instead of a software loop. That is what makes the
low-speed USB story credible: the chip does the line coding and the CRC itself,
which is exactly what the competition asks for on the stretch protocols, while
the timing still comes from `WAIT`.

## Memory and I/O map

| Region | Size | Notes |
|---|---|---|
| Program | 256 × 16 | asynchronous read, loader write |
| Data | 128 × 8 | direct and `X`-indexed addressing |
| Pins | 24 | `ui_in`, `uo_out`, `uio` with OE/OD |
| Timer | 16 | free-running, atomic low/high read |
| Capture | 32 × 32 | `{timer[15:0], uio_in, ui_in}` per pin change, optional pattern trigger |

## Host loader

SPI mode 0, 32-bit frames `{command, address, data}`, MSB first:

| Command | Action |
|---|---|
| `0x01` | write program word |
| `0x02` | write data byte |
| `0x03` | control (bit 0 = run) |
| `0x04` | latch program word for the next frame's MISO readback |
| `0x00` | no-op / readback frame |

`SCK ≤ clk/4`. The CPU is held in reset while `run=0` and held while `CS_N` is
low. The reference MicroPython host in [`host/proteus_host.py`](host/proteus_host.py)
fills unused program words with `NOP` and data bytes with zero before loading,
so a software restart cannot inherit code or data from an earlier image. Chip
reset clears both arrays. Keep CS high for two clocks after reset release.

## Example firmware

| Program | Demonstrates |
|---|---|
| [`selftest_basic.s`](programs/selftest_basic.s) | ALU, flags, direct/indexed memory, bit ops, timer signature |
| [`autonomous_replay.s`](programs/autonomous_replay.s) | Record a UI waveform and replay it directly on UO |
| [`event_fault.s`](programs/event_fault.s) | Cross a timestamp wrap and corrupt one symbol |
| [`pin_guard.s`](programs/pin_guard.s) | Reject glitches and detect a silent peer |
| [`uart_tx.s`](programs/uart_tx.s) | 8N1 transmitter, 76.8 kbaud at 32 MHz, exact 417-cycle bits |
| [`uart_rx.s`](programs/uart_rx.s) | 8N1 receiver, centre sampling, 76.8 kbaud |
| [`spi_master.s`](programs/spi_master.s) | SPI modes 0–1 (CPOL=0), MSB first, `0xA5` |
| [`spi_master_cpol1.s`](programs/spi_master_cpol1.s) | SPI modes 2–3 (CPOL=1), MSB first, `0xA5` |
| [`spi_target.s`](programs/spi_target.s) | SPI target role on `ui_in`, mode 0 |
| [`spi_target_mode1.s`](programs/spi_target_mode1.s) | SPI target, mode 1: CPOL=0, sample on the falling edge |
| [`spi_target_mode2.s`](programs/spi_target_mode2.s) | SPI target, mode 2: CPOL=1, sample on the falling edge |
| [`spi_target_mode3.s`](programs/spi_target_mode3.s) | SPI target, mode 3: CPOL=1, sample on the rising edge |
| [`i2c_master.s`](programs/i2c_master.s) | START/STOP, address `0x28`, write `0x42`, ACK, ~100 kHz |
| [`i2c_master_400k.s`](programs/i2c_master_400k.s) | Same exchange at ~400 kHz; SCL period is measured by the test |
| [`i2c_target.s`](programs/i2c_target.s) | Target role, address `0x50`, open-drain ACK |
| [`ps2_device.s`](programs/ps2_device.s) | PS/2 device transmit: 11-bit frame, odd parity, open-drain clock/data |
| [`ps2_receive.s`](programs/ps2_receive.s) | PS/2 device receive: host clock on `ui_in[0]`, data on `ui_in[1]`, 11-bit frame |
| [`jtag_idcode.s`](programs/jtag_idcode.s) | JTAG master: resets a TAP, walks to Shift-DR, clocks 32 bits, checks a default IDCODE |
| [`capture_demo.s`](programs/capture_demo.s) | Capture FIFO records pin changes, firmware drains it |
| [`capture_export.s`](programs/capture_export.s) | Triggered trace export for [cycle-exact replay](docs/replay.md) |
| [`capture_span.s`](programs/capture_span.s) | Two `ui[2]` edges 300 clocks apart; proves the 16-bit capture timestamp span |
| [`usb_data_tx.s`](programs/usb_data_tx.s) | USB low-speed data packet: SYNC, PID, two payload bytes, CRC-16/USB, NRZI + stuffing |

## Quick start

### Run the tests in Docker

From the repository root in PowerShell, run

```powershell
docker build -t proteus-test:local -f test/Dockerfile test
docker run --rm --network none -v "${PWD}:/work" proteus-test:local
```

The image includes Icarus 13 from the LibreLane toolchain. It runs the Python
tests, assembles every example and runs the complete RTL suite. Build products
stay in the mounted checkout. The GDS workflow uses the Tiny Tapeout action.

### Local tools

Prerequisites: Icarus Verilog 12+, Python 3.11+, `cocotb` 2.x, `pytest`, and
Yosys for synthesis. Everything below runs from the repository root unless the
comment says otherwise.

```sh
# 1. Toolchain unit tests (fast): assembler, disassembler, ISS round-trip.
python3 -m pytest -q tools/test_isa.py

# 2. The whole firmware set, then one image in the ISS with a cycle trace.
./scripts/build_programs.sh
python3 tools/proteus_iss.py build/programs/uart_tx.json --cycles 2000 --trace

# 3. RTL simulation: 40 cocotb tests, no gate-level netlist needed.
cd test && python3 -m pip install -r requirements.txt && make -B && cd ..

# 4. Area against the IHP cells (PDK_ROOT must point at IHP-Open-PDK).
PDK_ROOT=$HOME/pdk/IHP-Open-PDK ./scripts/synth_area.sh

# 5. Regenerate the block diagram and the demonstration animation.
make figures
docker build -t proteus-test:local -f test/Dockerfile test
docker build -t proteus-demo:local -f scripts/Demo.Dockerfile scripts
docker run --rm --network none -v "${PWD}:/work" proteus-demo:local
```

### Writing your own program

A new protocol is an assembly file, not an RTL change:

```sh
python3 tools/proteus_asm.py programs/uart_tx.s -o build/programs/uart_tx.json
python3 tools/proteus_iss.py build/programs/uart_tx.json --cycles 2000 --trace
```

The assembler errors on anything outside the encoding space, and the ISS runs the
same image the loader will write, so you can check pin timing against the clock
trace before touching hardware. `programs/*.s` are all under the 256-word budget;
the disassembler round-trips every encoding (`tools/test_isa.py`).

## Repository layout

```
src/       synthesizable Verilog and the Tiny Tapeout top module
tools/     assembler, disassembler, ISS, toolchain tests
programs/  assembly sources for UART, SPI, I2C, USB packets, capture, self-test
test/      cocotb testbench and protocol tests
docs/      architecture, ISA, datasheet, bring-up note, verification report, competition write-up
host/      MicroPython loader for RP2350 / any SPI host
scripts/   synthesis, area, formal and figure/animation helpers
```

## Documentation

- [Architecture](docs/architecture.md) — blocks, cycle accounting, pin model, area trade-offs
- [ISA reference](docs/isa.md) — every encoding, flag, and cycle count
- [Datasheet](docs/datasheet.md) — pinout, power and timing limits, ISA summary, protocol matrix, errata · **[PDF](docs/datasheet.pdf)** ([LaTeX source](docs/datasheet.tex))
- [Bring-up note](docs/info.md) — hooking each protocol up to real hardware
- [Verification report](docs/verification.md) — what each test proves, and what it does not
- [Competition write-up](docs/competition.md) — design rationale, novelty, AI-use disclosure
- [Submission checklist](docs/submission-checklist.md) — every competition requirement and its evidence
- [Layout viewer](https://toshalkumbhar8979-design.github.io/Proteus/) — interactive 3D view of the hardened GDS

## Status and limitations

The RTL, assembler, ISS, and tests are complete for the competition baseline.
The program memory is 256 words, doubled from the 128-word build that was the
right answer at 6×4. The USB demo alone is 116 instructions. With the larger memories and
shared clock enables, LibreLane maps the full design to 430,392 µm².
The 32 MHz clock leaves a small positive hold margin after routing.
The [verification report](docs/verification.md#4-hardened-build) lists the
remaining electrical warnings. There is no SRAM macro, interrupt controller
or data-memory readback command.

**Submission is pending.** Check the [submission checklist](docs/submission-checklist.md)
and the Actions results for the chosen revision before submitting. The
[capture and replay demo](docs/replay.md) runs in Docker.

## Competition context

- [Jane Street protocol emulator competition](https://blog.janestreet.com/protocol-emulator-asic-competition/)
- [Tiny Tapeout competition rules](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/)
- [Tiny Tapeout IHP template](https://github.com/TinyTapeout/ttihp-verilog-template)
- [IHP Open PDK](https://github.com/IHP-GmbH/IHP-Open-PDK)

Target: 8×4 tiles (the rules' maximum), IHP SG13CMOS5L, March 2027 shuttle,
deadline 2027-01-18.

## License

© 2026 Toshal Kumbhar. MIT — see [`LICENSE`](LICENSE).

The text is deliberately short: the RTL, tools, tests and documentation are
meant to be copied, modified and reused, including in hardware. Contributions
are accepted under the same terms.
