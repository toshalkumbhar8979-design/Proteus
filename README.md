# Proteus-1

**Record a bus transaction, replay its edges, then flip one bit to test how a device reacts.**
Proteus-1 is a field-reprogrammable 8-bit protocol processor for the Jane Street ×
Tiny Tapeout ASIC competition. A host loads firmware over SPI. The same chip can
play either end of a UART, SPI or I²C exchange.

**32 MHz** · **8×4 IHP SG13CMOS5L** · **24 digital pins** · **22 firmware images** · **Pre-silicon**

[Run the tests](#quick-start) · [Replay a waveform](docs/replay.md) · [Datasheet](docs/datasheet.pdf) · [Routed layout](#the-layout) · [Verification](docs/verification.md)

## Watch the chip in simulation

[![Nine simulated traces, starting with an input waveform replayed while the CPU is halted](https://raw.githubusercontent.com/toshalkumbhar8979-design/Proteus/b3992e31e679605d069e0b34e2e883c34874853b/docs/images/demo.gif)](https://raw.githubusercontent.com/toshalkumbhar8979-design/Proteus/b3992e31e679605d069e0b34e2e883c34874853b/docs/images/demo.gif)

[Open the 52-second GIF](https://raw.githubusercontent.com/toshalkumbhar8979-design/Proteus/b3992e31e679605d069e0b34e2e883c34874853b/docs/images/demo.gif) · [Trace recorder](scripts/record_demo.py) · [Renderer](scripts/render_demo.py) · [Earlier five-scene video](docs/demo.mp4) · [Video source](scripts/make_demo_video.py)

The nine scenes use signals recorded from passing cocotb tests. Playback is
slowed so you can follow the clock cursor. The first scene aligns the input
and replay at their first events.

| Scene | What to watch |
|---|---|
| 1 · [Replay](programs/autonomous_replay.s) | The CPU halts. Five events on the output match the input over 685 clock samples. |
| 2 · [Fault injection](programs/event_fault.s) | Flipping bit 2 changes only the second output from `0x42` to `0x46`. The timer wraps before the final event. |
| 3 · [Missing edge](programs/pin_guard.s) | A two-clock glitch is ignored. Three high samples arm the wait. If no reply arrives in 64 further samples, firmware reports `0xE1`. |
| 4–8 · Protocols | Follow a UART character, SPI transfer, I²C exchange, PS/2 frame and USB DATA0 packet. |
| 9 · Rolling capture | After 49 changes the table holds the most recent 32 events. |

## How it works

![Proteus-1 architecture showing capture, scheduler and output selection](docs/images/block_diagram.png)

[Architecture](docs/architecture.md) · [LaTeX diagram source](docs/figures/block_diagram.tex) · [Vector diagram](docs/images/block_diagram.pdf)

- **Time each edge.** Ordinary instructions retire in one clock. `WAIT n` takes
  exactly `n` clocks, with zero encoding 256. `SETB`, `CLRB` and `TGLB` change
  pins without touching the accumulator.
- **Wait for a peer.** `WAIT_PIN0/1` and `WAIT_EDGE` sample a pin mask. Use
  `PIN_LIMIT` to bound the wait and `EV_STAT` to check for a timeout.
- **Choose what to record.** Trigger on a masked match, entry, exit or a
  configurable number of consecutive matches. Each recorded change stores a
  16-bit timestamp and both eight-bit input banks.
- **Replay with one upload.** Capture and playback share a 32-entry table.
  After capture stops, the scheduler can drive selected outputs while the CPU
  halts or controls other pins. Firmware can also queue events directly.
  The [replay guide](docs/replay.md) covers both on-chip and host-edited playback.
- **Share a bus.** Each bidirectional pin has its own output enable and
  open-drain control for I²C and shared connections.

## Verification results

The [full build](https://github.com/toshalkumbhar8979-design/Proteus/actions/workflows/gds.yaml) starts from RTL.
It proves that the [banked program memory](physical/proteus_prog_ram.v) matches the
original 256 × 16 array, then checks each flip-flop and clock-gate path against
the output of clock-tree synthesis (CTS). The [three routing jobs](physical/routes/)
run concurrently. Each intermediate database must match the one rebuilt
from the current RTL before the new GDS can be packaged. [Build checks](docs/verification.md#32-mhz-build-checks)

The [fallback](https://github.com/toshalkumbhar8979-design/Proteus/actions/workflows/verified-gds.yaml) checks the source
and layout hashes before packaging the [locally verified GDS](hardened/).
Both workflows run Tiny Tapeout precheck and exercise the submitted gate netlist.
The results below come from the [banked 8×4 layout](hardened/closed/manifest.json). The original [flat layout](hardened/manifest.json) remains available. See hosted runtime
in the [full build history](https://github.com/toshalkumbhar8979-design/Proteus/actions/workflows/gds.yaml).

| Item | Result |
|---|---|
| RTL | 6 Verilog-2001 modules, one clock, every flop reset or loaded before use |
| Cocotb tests | **40/40 passed** across the loader, CPU, memory, timing, protocols, capture, replay and fault injection. [Test-by-test coverage](docs/verification.md) |
| RTL vs ISS | all 136 opcode/subop encodings executed in lock-step, plus 1,000 randomized cycles; every architecturally visible register compared |
| Assembler/ISS tests | **14/14 pass** |
| Synthesis | **429,556 µm²** mapped in LibreLane with IHP integrated clock gates. The standalone ungated comparison measured 526,653 µm². See [verification](docs/verification.md#3-synthesis-and-lint). |
| Latches / multiply / divide | none (`check -assert` passes) |
| Lint | Verilator reports one unused architectural flag, `N`. |
| GDS / precheck | Local 8×4 CMOS5L build passed 10/10 Tiny Tapeout prechecks, Magic DRC and LVS. OpenROAD reports zero antenna violations. |
| Post-route timing | **32 MHz** with **+7.0175 ns** worst setup and **+0.0774 ns** worst hold. All three corners have [zero slew, capacitance and fanout violations](docs/verification.md#4-hardened-build). |
| Hardened area | 523,055 µm² of standard cells, **43.29%** of the 1,208,170 µm² core. The 8×4 template measures 1,724.16 × 710.64 µm. |
| Gate-level | **36/36 pin-level tests pass** on both the synthesis and routed netlists. Four internal state checks run at RTL only. |
| Formal | **6 invariants proved** with yosys SAT, bounded and by induction (PC freeze, timer monotonicity, FIFO bound, loader frame isolation, idle outputs, CALL/RET return stack) |
| FPGA portability | ECP5 25k, 4,492 combinational cells, 2,015 flip-flops, **49.83 MHz** routed estimate against a 32 MHz target. No board run. |

## The layout

[![Routed 8×4 Proteus-1 macro with local metal wiring and vertical power straps](docs/images/die.png)](docs/images/die.png)

[Full-resolution die image](docs/images/die.png) · [GDS, LEF and netlist](hardened/closed/) · [Timing](hardened/closed/reports/timing.rpt) · [DRC](hardened/closed/reports/drc.magic.rpt) · [LVS](hardened/closed/reports/lvs.netgen.rpt)

KLayout shows the four routing layers of the archived 8×4 macro. The dark vertical
bars on Metal4 carry power. The carrier and pad ring sit outside this boundary.
Standard cells occupy **43.29% of the core** before fill. The remaining space
is spread across the rows and helps the router reach individual pins.

The [clock-path comparison](hardened/closed/reports/clock-paths.json) checks
6,751 flip-flops and 465 integrated clock gates. Every path from the clock pin
kept the same buffers and gates from CTS through final routing. The
[verification report](docs/verification.md#4-hardened-build) explains the data
path repairs and the 77.4 ps minimum hold margin.

## Protocol and timing tests

The [testbench](test/test.py) loads firmware through the configuration pins.
These tests exercise the same CPU and pin hardware across all roles.

| Protocol | Role | Timing at 32 MHz | Mechanism in firmware | Test |
|---|---|---|---|---|
| UART 8N1 | transmitter | 76.8 kbaud, 417 clocks per bit | `ROR`, `OUT UO`, two waits and loop control | `test_uart_tx` |
| UART 8N1 | receiver | 76.8 kbaud | `WAIT` to the bit centre, sample `ui_in` | `test_uart_rx` |
| SPI | controller | modes 0–3, both clock polarities | drive SCK and MOSI, verify `0xA5` with a mode-aware receiver | `test_spi_master`, `test_spi_other_modes` |
| SPI | target | modes 0–3 | `WAIT_PIN` on the selected SCK edge, shift on the pad | `test_spi_target`, `test_spi_target_modes` |
| I2C | controller | ~100 kHz and ~386 kHz (156 and 38 wait clocks per phase) | open-drain `uio`, `WAIT` per phase | `test_i2c_master`, `test_i2c_master_400k` |
| I2C | target | 100 kHz and 400 kHz | open-drain ACK, edge waits on SCL | `test_i2c_target`, `test_i2c_target_400k` |
| PS/2 | device | ~10.5 kHz (9 × `WAIT 167`) | open-drain clock and data, odd parity | `test_ps2_device` |
| PS/2 | device receiver | host-paced | sample DATA on the falling edge, start/8 data/parity/stop | `test_ps2_receive` |
| JTAG | master | TCK half period from `WAIT` | TAP walk to Shift-DR, 32-bit DR scan | `test_jtag_idcode` |
| USB low speed | data packet | 21/22-clock dither, 1.506 Mbit/s (inside ±1.5%) | `SER_LD`/`SER_NEXT` line code, `SER_JK` differential pair on D-/D+, SE0 end-of-packet, `CRC16_ADD`/`LO`/`HI` payload CRC | `test_usb_data_packet` |
| USB line coding | NRZI decoder | testbench-strobed samples | `RX_RST`/`RX_BIT` undo NRZI and stuffing, violation latched | `test_nrzi_receive` |
| Trigger and timeout | pin monitoring | 3 consecutive matches, then 64 additional samples | Reject a glitch and distinguish a late edge from a timeout | `test_trigger_timeout` |
| Scheduler | replay | one output update per clock | Masked output, timed events, indexed bit flips | `test_scheduled_fault`, `test_autonomous_replay` |
| Capture | analyzer | every pin change, 32 entries deep with 16-bit timestamps; FIFO or roll mode | `CAP_EN`, drain through `CAP_UI`/`CAP_UIO`/`CAP_TS`/`CAP_TSH` | `test_capture`, `test_capture_overflow`, `test_capture_roll`, `test_capture_timestamp_span` |

Instruction timing determines the maximum firmware bit rate. USB coverage
includes framing, line coding and CRC checks. A complete USB device, SWD
and 10BASE-T remain outside the demonstrated scope.

![JTAG scan waveform: TCK, TMS, TDI and TDO captured from the cocotb run, with
the sampled bits under the clock edges](docs/images/jtag_waveform.png)

*Eight of 32 shift clocks from `test_jtag_idcode`. The firmware pulses TCK
low and the modelled TAP shifts its IDCODE onto TDO. Regenerate with
`python scripts/make_waveform.py` after `fst2vcd test/tb.fst > test/tb.vcd`.*

## ISA at a glance

Each 16-bit instruction has a 5-bit opcode, a 3-bit sub-opcode and an
8-bit immediate. The [ISA 1.2 reference](docs/isa.md) documents all 17 classes,
their flags and cycle counts.

This excerpt from [pin_guard.s](programs/pin_guard.s) shows how firmware
detects a missing reply. An edge on the last permitted sample still succeeds.

```asm
PIN_LIMIT 64
OUT UO, 0x55
WAIT_EDGE UI, 2
EV_STAT
AND A, 4
JZ success
OUT UO, 0xE1
HALT
success:
OUT UO, 0xC3
HALT
```

## Protocol helpers on the die

The CPU handles framing and pin timing. Single-cycle helper instructions
update the CRC, encode NRZI or decode a sampled level.

| Block | Instructions | What it does |
|---|---|---|
| CRC-16/USB | `CRC16_RST`, `CRC16_ADD`, `CRC16_LO/HI` | one byte per instruction, reflected poly 0xA001, init 0xFFFF; reproduces the published check value `0xB4C8` for `123456789` |
| CRC-5/USB | `CRC5_RST`, `CRC5_BIT n`, `CRC5` | one bit per instruction for 11-bit token fields, reflected poly 0x14 |
| USB line coder | `SER_LD`, `SER_NEXT`, `SER_BUSY` | NRZI with bit stuffing: returns the next line level in `A`, so firmware picks the pad |
| USB line decoder | `RX_RST`, `RX_BIT`, `RX_ONES`, `RX_ERR` | the inverse: takes the sampled level in `A[0]`, returns the data bit, consumes the stuffed zero, flags a violation |

[usb_data_tx.s](programs/usb_data_tx.s) sends a DATA0 packet with payload
`0x11 0x22`. It alternates 21- and 22-clock bit intervals, drives the
differential pair with `SER_JK` and ends the packet with both lines low.

## Memory and I/O map

| Region | Size | Notes |
|---|---|---|
| Program | 256 × 16 | asynchronous read, loader write |
| Data | 128 × 8 | direct and `X`-indexed addressing |
| Pins | 24 | `ui_in`, `uo_out`, `uio` with OE/OD |
| Return stack | 16 × 8 | Return addresses for nested calls |
| Timer | 16 bits | free-running, atomic low/high read |
| Capture / scheduler | 32 × 32 | `{timer[15:0], uio_in, ui_in}` per change, shared with scheduled events |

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
| [`i2c_target.s`](programs/i2c_target.s) | Target role, address `0x28` (write byte `0x50`), open-drain ACK |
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
stay in the mounted checkout. The [hardening guide](hardened/) covers both layout workflows.

### Rebuild the nine-scene GIF in Docker

After building the test image above, run these commands in PowerShell.

```powershell
docker build -t proteus-demo:local -f scripts/Demo.Dockerfile scripts
docker run --rm --network none -v "${PWD}:/work" proteus-demo:local
```

The renderer writes `docs/images/demo.gif`. The README embeds the
[verified revision](https://github.com/toshalkumbhar8979-design/Proteus/commit/b3992e31e679605d069e0b34e2e883c34874853b)
of the GIF and die image so they remain paired with the reported layout.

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

# 5. Regenerate the block diagram from its LaTeX source.
make figures
```

### Writing your own program

Start with an existing firmware image and inspect its cycle trace.

```sh
mkdir -p build/programs
python3 tools/proteus_asm.py programs/uart_tx.s -o build/programs/uart_tx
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
hardened/  checked GDS, LEF, logical netlist, manifest and reports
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

The design has been simulated and routed. No silicon or FPGA board
measurements are available. The 256-word program store fits all 22 examples
individually. The chip runs one firmware image at a time and has no SRAM
macro, interrupt controller or data-memory readback command.

[Tiny Tapeout GDS, precheck and gate-level tests](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/52158766920)
passed for the archived banked layout. The [submission checklist](docs/submission-checklist.md)
links to the design evidence. The [capture and replay demo](docs/replay.md) runs in Docker.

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
