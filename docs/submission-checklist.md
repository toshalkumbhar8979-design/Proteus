# Submission Checklist

Mapped against the competition rules and the "What do I submit?" FAQ. Update
the status column only with evidence; do not tick an item because it is planned.

| Requirement | Where it lives | Status |
|---|---|---|
| Public open-source repository | this repository, MIT | **done (public GitHub repository)** |
| RTL for a reprogrammable protocol emulator | `src/` | **done** |
| 8×4 tile allocation (the rules' maximum) | `info.yaml` (`tiles: "8x4"`) | **done** (declared, new signoff pending) |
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
| GDS build | [Previous hosted attempt](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/48383241369) | **Blocked on current signoff.** The job timed out in detailed routing. The last passing build was `18f08e0`. |
| Tiny Tapeout precheck | `precheck` job in `gds.yaml` | **Pending** for the expanded design |
| Post-route timing | GDS action report | **Pending** for the expanded design at 32 MHz |
| Gate-level smoke test | `test/Makefile GATES=yes`, `gl_test` job | **36/36 pin-level tests pass** on the current synthesis netlist. The post-route 23/23 result belongs to `18f08e0`. Four white-box tests run at RTL only. |
| Formal verification | `scripts/formal.sh`, `formal` CI job | **6 invariants proved** (BMC + induction), including the return stack |
| FPGA check without hardware | `scripts/synth_fpga.sh` | **ECP5 map and route passed** at 49.83 MHz estimated, 32 MHz target |
| AI-use disclosure | `docs/competition.md` | **done** |
| Stretch protocols (USB, 10BASE-T) | `usb_data_tx.s`, `docs/isa.md` §3.14 | **USB low-speed framing done**: NRZI + stuffing, differential J/K, SE0, CRC-16, dithered to 1.506 Mbit/s; 10BASE-T not attempted |
| FPGA board run | no hardware available | **honest gap** (mapping, PnR, and timing verified instead) |
| Optional demo video | [Five simulated protocol and capture traces](demo.mp4) | **available** |
| Competition submission form | Jane Street, closer to 2027-01-18 | **external** |

## Remaining before submission

1. Keep `test`, `gds`, `precheck`, and `gl_test` green on every push. A change
   that touches timing constants must update the firmware, its test, and the
   documentation together.
2. If `gds` fails on timing or density, fix the RTL/config and rerun; never
   lower the declared clock alone.
3. Pages is enabled with the `workflow` build type, so the layout `viewer` job
   deploys to `https://toshalkumbhar8979-design.github.io/Proteus/`. If that job
   ever reports HTTP 404 from the Pages API, check Settings → Pages first; it is
   configuration, not a design failure.
4. Record the final passing run URL in the README and the competition write-up.
5. Submit the repository link through the official form.

## Bottom line

**Submission is pending.** The expanded design needs a passing Tiny Tapeout
GDS and precheck on the submitted revision. Retain the full gate-level suite.
The [official FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/)
allows local Tiny Tapeout hardening and the custom GDS action if the hosted
job times out. Submit the public repository by January 18, 2027 at 11:59 pm AoE.

The two engineering items that were on this list are done:

- **JTAG master.** `programs/jtag_idcode.s` resets a TAP, walks it to Shift-DR
  with the existing pin instructions, clocks out 32 bits, and checks a default
  IDCODE. `test_jtag_idcode` models the TAP, asserts the state path, the
  31 shift clocks, and the `0xC3` success marker.
- **Return-stack property.** `scripts/formal.sh` now proves the sixth
  invariant: after a CALL, the slot below the new `sp` holds `PC+1`; after a
  RET, the PC equals the slot the pointer popped. With the 8-bit PC and
  16-entry stack the comparison is the whole byte, not a truncated 7-bit value.

If there is one more push before January, the remaining high-value addition is
a short capture/replay demo video — the cheapest way to make the chip legible
to a human judge.

## Claims to keep honest

- LibreLane maps 430,392 µm² with integrated gates. The 526,653 µm² figure
  is the standalone ungated synthesis estimate for the same design
  (256-word program, 128-byte data, 16-entry stack, capture trigger); the
  hardened numbers are 469,393 µm² of placed cells in a 1,208,170 µm² core,
  from the signed-off 8×4 run, which predates those blocks.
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
