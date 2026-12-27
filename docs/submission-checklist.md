# Submission Checklist

Mapped against the competition rules and the "What do I submit?" FAQ. Update
the status column only with evidence; do not tick an item because it is planned.

| Requirement | Where it lives | Status |
|---|---|---|
| Public open-source repository | this repository, MIT | **done (public GitHub repository)** |
| RTL for a reprogrammable protocol emulator | `src/` | **done** |
| 8×4 tile allocation (the rules' maximum) | `info.yaml` (`tiles: "8x4"`) | **done** (verified against the template) |
| IHP CMOS5L target | `info.yaml`, `src/config.json`, `.github/workflows/gds.yaml` | **done** |
| Architecture documentation | `docs/architecture.md` | **done** |
| Instruction-set documentation | `docs/isa.md` | **done** |
| Assembler or toolchain | `tools/proteus_asm.py`, `tools/proteus_isa.py` | **done** |
| Example programs | `programs/*.s` (22 images) | **done** |
| Verification write-up | `docs/verification.md` | **done** |
| UART demonstrated | `programs/uart_tx.s`, `uart_rx.s`; tests | **done (RTL)** |
| SPI demonstrated | `programs/spi_master*.s`, `spi_target*.s`; tests | **done (master and target modes 0–3)** |
| I2C demonstrated | `programs/i2c_master.s`, `i2c_master_400k.s`, `i2c_target.s`; tests | **done (RTL, master and target 100/400 kHz)** |
| Both controller and target roles | UART, SPI, I2C firmware and tests | **done** |
| Other protocol beyond the headline three | PS/2 device transmitter and receiver, and a JTAG master, each with a test | **done** |
| Host loader documented | `docs/info.md`, `host/proteus_host.py` | **done** |
| GDS build | [Local archive](../hardened/) and [full hosted flow](../.github/workflows/gds.yaml) | Local DRC, LVS and antenna checks passed. Check Actions for hosted status. |
| Tiny Tapeout precheck | [Fallback workflow](../.github/workflows/verified-gds.yaml) | 10/10 passed locally |
| Post-route timing | [Verification report](verification.md#4-hardened-build) | 32 MHz, +7.0175 ns setup, +0.0774 ns hold. Zero slew, capacitance and fanout violations across three corners. |
| Gate-level smoke test | `test/Makefile GATES=yes` | 36/36 pin-level tests passed on both synthesis and routed netlists. Four internal checks run at RTL only. |
| Formal verification | `scripts/formal.sh`, `formal` CI job | **6 invariants proved** (BMC + induction), including the return stack |
| FPGA check without hardware | `scripts/synth_fpga.sh` | **ECP5 map and route passed** at 49.83 MHz estimated, 32 MHz target |
| AI-use disclosure | `docs/competition.md` | **done** |
| Stretch protocols (USB, 10BASE-T) | `usb_data_tx.s`, `docs/isa.md` §3.14 | **USB low-speed framing done**: NRZI + stuffing, differential J/K, SE0, CRC-16, dithered to 1.506 Mbit/s; 10BASE-T not attempted |
| FPGA board run | no hardware available | **honest gap** (mapping, PnR, and timing verified instead) |
| Optional demo video | [Nine-scene trace GIF](images/demo.gif) and [five-scene video](demo.mp4) | **available** |
| Competition submission form | Private link sent by email | **entrant submits** |

## Submission evidence

The [verified 8×4 layout](../hardened/closed/manifest.json) passed
[Tiny Tapeout packaging, precheck and gate-level simulation](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/52158766920).
The [full build history](https://github.com/toshalkumbhar8979-design/Proteus/actions/workflows/gds.yaml)
tracks the independent rebuild from RTL. See the [clock audit and timing report](verification.md#4-hardened-build)
and the [replay demonstration](replay.md).

Submit [the public repository](https://github.com/toshalkumbhar8979-design/Proteus)
through the emailed form by January 18, 2027 at 11:59 pm AoE. The
[official FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/)
allows local hardening and Tiny Tapeout's custom GDS action with a passing precheck.
The entrant handles contact details, team information and submission.

## Claims to keep honest

- LibreLane maps 429,556 µm² with banked program memory and integrated gates. The 526,653 µm² figure
  is the standalone ungated synthesis estimate for the same design
  (256-word program, 128-byte data, 16-entry stack, capture trigger); the
  corrected layout places 523,055 µm² of cells in a 1,208,170 µm² core.
- The SPI target covers modes 0–3 as four firmware images; the controller uses two.
- The 48 MHz build failed slow-corner setup. The declared clock is 32 MHz, and
  the earlier 128-word build passed post-route timing with +8.90 ns of slow-corner slack.
- No silicon exists. Timing, power, DRC, and LVS are signoff-tool results on the
  hardened netlist, and every protocol result is simulation.
- Formal coverage is six invariants, not ISA equivalence or liveness.
- JTAG is a master-side bit-banger checked against a modelled TAP: no IR scan,
  no boundary scan, no multi-device chain, and no target role.
- The FPGA result is synthesis, place-and-route, and an Fmax estimate without a
  board; it is not a hardware run.
