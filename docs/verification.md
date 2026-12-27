# Verification Report

This report records what was actually run, what each check proves, and what
remains unproven. It describes the RTL at commit time, not an aspiration.

## 1. Method

Proteus-1 is verified at three levels:

1. **Directed cocotb tests** drive the chip through its real host loader, then
   observe pins the way a logic analyzer or a protocol peer would. The tests do
   not peek at internal state to decide pass/fail, except in the co-simulation
   test, which compares every architectural register.
2. **A cycle-accurate Python ISS** is an independently written golden model.
   The same assembled image runs on both; after every enabled clock the RTL and
   ISS must agree on `PC`, `A`, `X`, `Y`, flags, `SP`, pin registers, timer,
   wait state, halt state, and capture count.
3. **Toolchain unit tests** check the assembler, disassembler, encoder, and ISS
   without a simulator, so a broken tool cannot hide behind a passing RTL test.

The randomized program exercises a subset of instructions generated with the
ISA encoder. A separate sweep exercises all 17 × 8 opcode/subop combinations,
including unused subops, with a fixed preamble and immediate.

## 2. Results

Docker environment with Icarus Verilog 13.0, cocotb 2.0.1, Python 3.13,
Yosys 0.71, Verilator 5.054 and IHP-Open-PDK `2bbec75`.

```
TESTS=40 PASS=40 FAIL=0 SKIP=0
TOTAL SIM TIME=6,916,090 ns
```

| Test | Stimulus | What it proves |
|---|---|---|
| `test_reset` | `rst_n` low, then release | `uo_out`, `uio_out`, `uio_oe` are driven to 0; no floating outputs |
| `test_loader_readback` | Load `selftest_basic`, read first and last words with command `0x04` | 32-bit frame framing, write port, pipelined MISO readback |
| `test_loader_max_rate_and_reset` | Alternating bits, four clocks per SCK period, consecutive reads under one CS | Correct MSB at the frame boundary, independent high addresses, RAM retention on software stop, zero after chip reset |
| `test_capture_replay` | Export a trace on pins, compile it and reload via the real loader | Four-bit values and every relative output edge agree for gaps of 1, 257, 417 and 9 clocks |
| `test_selftest_basic` | Run the self-test image | Exact output sequence `55 AA 07 C3 03 04 11 91 90 10 A1`: ALU, direct/indexed memory, bit ops, loop, timer signature |
| `test_program_high_half` | `JMP`/`CALL`/`RET` at `0xF0`–`0xFD`, loaded through the real frame interface | Fetch, call and return above the old 128-word boundary; readback at `0xFD` also proves loader address bit 7 reaches the memory |
| `test_data_high_byte` | `.data .org 127` loaded by the host, then `LD A, (127)` | Data address bit 6 crosses both the loader and the core's direct-address path |
| `test_stack_depth_16` | Nine nested calls, then a full 16-level call chain | The nine-level sum is 45. Each of the 16 returns produces its own marker in descending order, including the pointer wrap at full depth. |
| `test_capture_trigger` | Mask/value select `ui[2]`; edges before the match, one edge after, then the release pin | Pre-trigger edges are not recorded, the match itself is not recorded, the post-match edge is, and `QUAL_STAT` reports fired with armed clear |
| `test_wait_timing` | `WAIT 10`, `WAIT 20` | Edge-to-edge deltas are exactly 11 and 21 clocks, including the instruction after the wait |
| `test_timer_cosim` | Directed `TMR_CLR`, `TMR_LO`/`TMR_HI`, and two waits past 255 cycles | Timer clear, atomic high-byte latch, increment while running/halted; every clock compared to the ISS |
| `test_uart_tx` | Run `uart_tx.s`, decode `uo_out[7]` at 417 cycles/bit | 8N1 framing, start/stop bits, LSB-first data `P1\n`, exact baud period |
| `test_uart_rx` | Drive `ui_in[3]` with an 8N1 `0x5A` frame | Start-bit detection, centre sampling, stop-bit handling, output match |
| `test_spi_master` | Run `spi_master.s`, sample MOSI on SCK rising | Mode 0, MSB-first `0xA5`, CS framing, done marker |
| `test_spi_other_modes` | Reload CPOL=0 and CPOL=1 images, sample on the CPHA edge | Modes 1–3: `0xA5` recovered on the falling/rising sampling edges |
| `test_spi_target` | Drive `ui_in` as an SPI controller, shift `0xA5` | Target-role sampling and receive path, mode 0 |
| `test_spi_target_modes` | Reload the mode 1–3 images; drive each with its idle SCK level and sampling edge | CPOL selects the idle level and CPHA the sampled edge; all four modes return `0xA5` |
| `test_i2c_master` | Run `i2c_master.s` against a cocotb target model | START, write byte `0x50` for address `0x28`, data `0x42`, ACK sampling, STOP |
| `test_i2c_master_400k` | Run `i2c_master_400k.s`, measure SCL rising-to-rising periods | Same exchange at ~400 kHz; every measured bit period is 80–84 clocks (381–400 kHz at 32 MHz) |
| `test_ps2_device` | Run `ps2_device.s`, decode DATA on CLK falling edges | Start, eight LSB-first data bits, odd parity, stop; data `0x5A` |
| `test_ps2_receive` | Drive a host frame on `ui_in[0]`/`ui_in[1]` with loader CS held high | `ps2_receive.s` shifts eight LSB-first bits and publishes `0x5A` |
| `test_jtag_idcode` | Run `jtag_idcode.s` against a modelled 1149.1 TAP | Test-Logic-Reset, 32 TCK, path to Shift-DR, TDO sampled LSB-first, `0x1A5A5A5D` compared in firmware; a match writes `0xC3` |
| `test_i2c_target` | Run `i2c_target.s` with the original stress waveform and a 100 kHz exchange | 18 measured SCL intervals of 320 clocks, ACKs and received byte `0x42` |
| `test_i2c_target_400k` | Same target with the original stress waveform and a 400 kHz exchange | 18 measured SCL intervals of 80 clocks, address/data ACKs and `0x42` |
| `test_capture` | Toggle pins with `CAP_EN=1`, drain with `CAP_POP` | Edge detection, timestamped entries, FIFO count/empty status, data ordering |
| `test_capture_timestamp_span` | `capture_span.s` records two `ui[2]` edges 300 clocks apart and reports both 16-bit timestamps | The reported span is 300 ± 10 clocks, which eight bits could not hold: it proves the timestamp is the whole cycle counter and not its low byte |
| `test_capture_overflow` | 34 pin changes into the 32-entry FIFO | Full flag set, count saturates at 32, extra events dropped |
| `test_capture_roll` | 49 pin changes with `CAP_EN 3` | Roll mode keeps the newest 32 events: full flag set, count 32, and the oldest survivor carries the phase-2 pin state, so the early entries were overwritten rather than dropped |
| `test_pin_wait` | `WAIT_PIN0/1` on `ui_in[0]` | Level-sensitive stall and release, no missed edge |
| `test_crc_helpers` | Feed `123456789` through `CRC16_ADD`, then 11 token bits through `CRC5_BIT` | CRC-16/USB equals the published check value `0xB4C8`; CRC-5 equals a reference implementation in the test file |
| `test_usb_line_code` | `SER_LD 0xFF`, then `SER_NEXT` with a bit strobe on `uo[7]` | The emitted level sequence is bit-for-bit the NRZI + stuffing sequence an independent reference produces, including the stuffed 0 after six ones |
| `test_nrzi_receive` | A reference encoder drives the line; `RX_BIT` samples it over a handshake pin | Three bytes decode back exactly, the stuffed zero produces no data bit, and seven ones with no stuffed zero raise the sticky violation latch |
| `test_usb_data_packet` | `usb_data_tx.s` sends SYNC, PID DATA0, two payload bytes and CRC-16/USB differentially on D-/D+; the pair and the bit strobe are sampled every clock | The decoded bytes equal `{0x80, 0xC3, 0x11, 0x22}` plus the CRC the reference computes; every bit time is 21 or 22 clocks with both lengths present (the dither), the packet average is inside ±1.5% of 1.5 Mbit/s, both lines are driven for every bit, SE0 appears after the CRC, and the bus returns to J |
| `test_scheduled_fault` | Three timestamps across wrap, concurrent CPU writes and HALT | Exact masked edges at 0, 1 and 12 clocks, with one corrupted symbol |
| `test_autonomous_replay` | Capture, stop, replay without host reload | Adjacent and long gaps match on every output clock, including playback of all 32 slots |
| `test_trigger_timeout` | Two-clock glitch, three-clock qualification, silent and responding peers | Glitch rejected, exit trigger fires, silent peer times out on schedule and a reply on the final sample wins |
| `test_replay_conflict_and_release` | UIO replay, rejected pop and append, release and UI replay | Contents, ownership, busy and rejection status |
| `test_event_cosim` | Wrapped schedule and pin waits | RTL and ISS agree on engine state and output each clock |
| `test_opcode_sweep` | Every opcode/subop pair, fixed preamble, 30-cycle window | All 136 encodings execute identically on RTL and ISS |
| `test_random_cosim` | 48-instruction random program, 1,000 enabled clocks | Full architectural lock-step against the ISS after every clock |

The protocol tests use real timing relationships: UART at 417 cycles/bit, SPI
edges separated by `WAIT 2`, I2C open-drain with a bus model that pulls SDA low
for ACKs. They are not unit tests of isolated combinational blocks.

### Toolchain tests

```
14 passed
```

These cover encode/decode round-trip for all 136 opcode/subop combinations, every
assembler mnemonic, directives and data layout, assembler error handling, ISS
arithmetic/memory, exact `WAIT` semantics, `DJNZ`/stack behaviour, sparse HEX
addresses and checksums, host padding, timestamp wrap and replay limits.

## 3. Synthesis and lint

The standalone `scripts/synth_area.sh` comparison uses Yosys with the IHP
SG13CMOS5L `typ_1p20V_25C` liberty, `abc` mapping and `check -assert`.
It measures the ungated RTL. LibreLane results follow separately.

| Metric | Value |
|---|---:|
| Mapped cell area | 526,653 µm² |
| Nominal 8×4 tile area | 1,001,920 µm² (32 × 202 × 155 µm) |
| Fraction of nominal 8×4 area | 52.6% |
| Sequential cells | 330,576 µm² (62.8%) |
| Program RAM | 310k µm² (59% of the design) |
| Latches inferred | 0 |
| Multiply/divide cells | 0 |

### ISA 1.2 implementation

The banked implementation maps to **429,556 µm²**. It keeps the full
256 × 16 program store and 128 × 8 data RAM. The placement and global
routing hold targets are both 0.13 ns. Final margins come from extraction.

The earlier flat implementation mapped to **430,392 µm²** in LibreLane.
This is 8,647 µm² above the preceding clock-gated design. The 44% placement
trial used 516,741 µm² after clock-tree and hold repair, or 42.77% of
the core, with 405 hold buffers. This leaves about 691,429 µm² of distributed
row space. The earlier routing trial reserved 36%, 10% and 15% of tracks on Metal2,
Metal3 and Metal4 respectively. It reported 1,654 global overflow units
before antenna repair, compared with 21,085 with the default layer reserves
on the same placement. That experiment used post-global-route timing repair with
a 0.075 ns hold margin. The 100 global and 32 detailed iteration limits
remain in place.

The numbers below document the experiments
that led to this build. Earlier layouts cannot establish signoff for ISA 1.2.

### Six-hour routing limit

[Run 48383241369](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/48383241369)
hit the six-hour job limit during detailed routing. Global routing reported
94 overflow units. The first three detailed passes reported 216,101, 213,400
and 202,739 violations. The router never reached the 32-iteration cap.
The separate test job finished in under 24 minutes.

| LibreLane 3.1.0rc1 at 31.25 ns | Hosted `17b9a7f` | Local reset and synthesis changes | Local with integrated clock gates |
|---|---:|---:|---:|
| Mapped cell area | 735,392 µm² | 533,366 µm² | 421,745 µm² |
| Synthesis buffers across drive strengths | 11,055 | 2,014 | 714 |
| Hold buffers after clock-tree synthesis | 6,601 | 6,695 | 402 |

The second column of results uses standard-cell reset pins and the `DEFAULT`
synthesis strategy. The third adds 458 integrated clock gates for 6,600
flip-flops with shared enables. This preserves one input clock, the timing
constraints and all storage. After clock-tree and hold repair, placed cell
area fell from 697,758 µm² to 506,737 µm² (41.94% of the 1,208,170 µm²
core). These are intermediate placement results.

Three ungated local trials ended with disconnected detailed-route guides
(`DRT-0218`). The default routing reserve left 79,948 overflow units.
Changing the layer reserves reduced that to 48,728 and then 31,355.
The hosted configuration had increased Metal3 capacity above the physical
track count, so its 94 overflow units are not directly comparable.

With the same 10% / 1% / 10% layer adjustments on Metal2 / Metal3 /
Metal4, the clock-gated netlist reduced global overflow from 31,355 to
364 units. The first detailed-routing pass completed in 14 min 31 s with
97,815 violations locally. The corresponding hosted pass took 79 min 34 s
with 216,101 violations. The machines differ and the local run resumed
from checkpoints. These measurements cannot establish a hosted runtime.

### Area budget before the EVENT extension

The [competition rules](https://blog.janestreet.com/protocol-emulator-asic-competition/)
limit the allocation to 8×4 tiles. The published 1.0 mm² is a nominal
estimate. The local flow uses the dimensions in Tiny Tapeout's
`tt_block_8x4_pgvdd.def`. The following snapshot is after antenna repair
and before detailed routing at the 60% placement target.

| Measurement | Area | Interpretation |
|---|---:|---|
| Template boundary | 1,225,260 µm² | 1,724.16 × 710.64 µm, rounded area |
| Placeable core | 1,208,170 µm² | Denominator for core utilization |
| Placed cells | 507,934 µm² | 42.04% of the core, 41.46% of the boundary |
| Unoccupied row area | 700,236 µm² | 57.96% of the core, distributed across the layout |

The 60% setting guides placement. It does not specify how many cells are
present. Empty sites help spread out connections and give the tools space
to insert buffers and diodes. Wiring also has separate limits on each
metal layer. Before adding logic, check routing and timing at all corners.
For example, at this checkpoint the estimated typical hold slack was
+0.016 ns, while the fast corner gave −0.208 ns using global-route
parasitics. Extracted post-route timing is still required.

The 256 × 16 program RAM, 128 × 8 data RAM, 16-entry stack and triggered
32-entry capture remain intact. The
[competition FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/)
also allows local Tiny Tapeout hardening followed by the custom GDS action
and precheck.

Verilator reports one unused signal. The architectural `N` flag is checked
by the simulator, though no instruction branches on it.

## 4. Hardened build

### 32 MHz build checks

The [full build](../scripts/closure.py) keeps the clock period at 31.25 ns and
uses 16 banks of 16 words for the program store. The [equivalence proof](../scripts/prove_memory.py)
checks all 4,096 stored bits and the 16-bit asynchronous read port against the
flat array. Both implementations run the same 40 RTL tests.

The [clock audit](../scripts/audit_clock.py) traces each flip-flop and integrated
gate clock pin back to `clk`. It checks the gate sequence against synthesis
and compares the ordered buffer and gate instances, including their cell types,
against CTS at each saved netlist. The report is `stats/clock-paths.json`
in the full build submission. This checks the logical clock paths. Wire delays
and the loads of any protection diodes still require extracted timing analysis.

Two preliminary detailed routes provide parasitics for choosing short data
paths. Local repair keeps all original cells fixed. Four new data protection
diodes are placed near their loads after fanout repair to shorten detours. OpenROAD protects
antenna violations before measuring fanout again. The [repair script](../scripts/data_repair.tcl)
limits the resizer to named data drivers that exceed the fanout limit and
checks the driver, net type and load count. Hold adjustments target flip-flop
D pins and two capture logic inputs. A placement comparison rejects changes
to existing cells or extra cell types.

The final detailed route retains the 32-iteration limit and up to eight
antenna repair rounds. The build checks all three extracted corners for
setup, hold, slew, fanout and capacitance. It requires hold slack above the
archived 56.48 ps as well as clean routing, antenna, DRC and LVS results.

### Routing time on GitHub Actions

[Run 52005655153](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/52005655153)
reached six hours during the final route. The first two detailed routes
took 154 min 50 s and 100 min 40 s. The [concurrent workflow](../physical/routes/)
keeps both detailed measurements, both extractions, the final route and
all signoff checks. Each job runs the same RTL-to-global-routing sequence.
The two intermediate inputs are checked against fresh outputs from the
same workflow before packaging. Clock-path audits for the intermediate
stages are in the corresponding GDS logs. Only the independent
[verified layout workflow](../.github/workflows/verified-gds.yaml)
packages an archived layout.

### Banked 8×4 layout

[Manifest](../hardened/closed/manifest.json) · [Clock paths](../hardened/closed/reports/clock-paths.json) · [Timing](../hardened/closed/reports/timing.rpt) · [Layout checks](../hardened/closed/reports/)

| Extracted corner | Worst setup | Worst hold | Setup / hold violations | Slew / capacitance / fanout violations |
|---|---:|---:|---:|---:|
| Slow, 1.08 V, 125 °C | +7.0175 ns | +0.5861 ns | 0 / 0 | 0 / 0 / 0 |
| Typical, 1.20 V, 25 °C | +16.0714 ns | +0.2709 ns | 0 / 0 | 0 / 0 / 0 |
| Fast, 1.32 V, −40 °C | +21.3758 ns | +0.0774 ns | 0 / 0 | 0 / 0 / 0 |

At 32 MHz, minimum hold slack increased by 20.9 ps over the flat layout.
The audit found 465 integrated gates at synthesis, no clock buffers before
CTS and 2,344 buffers on active clock paths after CTS. The ordered paths
to all 6,751 flip-flops and 465 gates stayed identical through routing.

Before filler insertion, 22,845 instances occupy 523,055 µm² of the
1,208,170 µm² core (43.29%). The other 685,115 µm² is distributed across
the rows. The 6,626 buffer cells use 88,829 µm² including clock distribution.
The 527 delay cells use 8,606 µm². These totals already include the final
local repairs. Eight overloaded data drivers required 11 small buffers,
and six D pins and two capture inputs each received one delay cell.
Together those 19 cells occupy 210.47 µm².

A mirrored pair of supply-only decoupling cells interrupts a continuous
stretch of filler diffusion along the lower ground rail. The final layout
passed router and Magic DRC, antenna, LVS, 10 Tiny Tapeout prechecks and
36 pin-level tests. The unused `ena` input is the one noncritical disconnected
pin. OpenSTA estimates 1.811 mW typical under default switching activity.
The supply analysis assumes default source locations. It does not model
dynamic supply noise.

### Earlier flat 8×4 layout

The [flat archive](../hardened/manifest.json) contains the GDS, LEF and logical
gate netlist for ISA 1.2. Its manifest binds the design inputs and outputs.
The build used IHP SG13CMOS5L, LibreLane 3.1.0rc1 and a 31.25 ns period.

| Extracted corner | Worst setup | Worst hold | Setup / hold violations | Max cap | Max slew |
|---|---:|---:|---:|---:|---:|
| Slow, 1.08 V, 125 °C | +0.8234 ns | +0.5350 ns | 0 / 0 | 89 | 1,903 |
| Typical, 1.20 V, 25 °C | +12.6381 ns | +0.2300 ns | 0 / 0 | 91 | 269 |
| Fast, 1.32 V, −40 °C | +18.8878 ns | +0.0565 ns | 0 / 0 | 93 | 10 |

OpenROAD also flagged 82 fanout violations and the unused `ena` input.
The slew, load and fanout warnings warrant review, especially with the
small fast-corner hold margin. The positive slack is an STA result for
the supplied models. No silicon measurements exist.

The 22,308 instances before filler insertion include 6,751 sequential
cells, 465 integrated gates and 386 protection diodes. They occupy
519,838 µm² of the 1,208,170 µm² core. The remaining 688,332 µm² is
distributed across rows. It includes space needed for routing and fill.
OpenSTA estimates 1.825 mW typical at 32 MHz with default activity.
Both supply grids are connected. Static drop estimates assume the
tool's default source locations and do not cover dynamic supply noise.

[Hosted run 50826197361](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/50826197361)
exceeded six hours. The revised flow keeps the default layer model through
clock-tree synthesis, then opens Metal1 for local signals and keeps clocks
on Metal2 and above. The 100 global and 32 detailed iteration limits and
all verification stages remain. Rail-only filler cells avoid introducing
new Metal1 shapes across routed signals. This sacrifices automatic decap
fill, so transient power integrity remains an open question.

The router reached zero routing errors with one antenna violation.
A single diode, a 3.84 µm Metal1 connection and one via on `net1871`
cleared the violation. In a rejected first attempt the diode touched the
reset route on `net2595`. LVS caught the short even though geometry checks
and simulation passed. The corrected diode sits west of the reset wire. The route
error count describes the router output before that change. Placement,
antenna checks, extraction, timing, Magic DRC, LVS and the 10 Tiny Tapeout
prechecks were run on the corrected design. All 36 pin-level tests passed.

Two subsequent hosted runs completed the full archived flow including
precheck, gate-level tests and the viewer. [Run 51050882454](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/51050882454)
took 4 h 11 min 45 s and [run 51053355662](https://github.com/toshalkumbhar8979-design/Proteus/actions/runs/51053355662)
took 5 h 1 min 46 s. These times include queueing and apply to the flat memory.

### Historical 8×4 build before the memory expansion

> The numbers in this section come from the **8×4** hardening of commit `18f08e0`,
> which is the design that includes the 32-entry capture buffer, the CRC
> registers, the line coder and the NRZI receiver. Run:
> `actions/runs/43957356626`. `gds`, `precheck`, `gl_test` and `viewer` all passed.

The Tiny Tapeout GDS action produced a GDS, LEF, SPEF, and OASIS for the 8×4
SG13CMOS5L allocation. This is the authority for the numbers below; the local
synthesis figure is only an estimate of them.

| Metric | Value |
|---|---:|
| Die bounding box | 1,724.16 × 710.64 µm (1,225,260 µm²) |
| Core area | 1,208,170 µm² |
| Placed standard-cell area | 469,393 µm² (38.9% core utilisation) |
| Setup slack, slow `1p08V/125C` | **+8.895 ns** (0 violating paths) |
| Setup slack, typical `1p20V/25C` | +14.595 ns (0 violating paths) |
| Setup slack, fast `1p32V/-40C` | +18.071 ns (0 violating paths) |
| Hold slack, slow / typical / fast | +0.654 / +0.313 / +0.108 ns |
| Total power, typical | 8.71 mW (7.27 internal, 1.38 switching, 0.05 leakage) |
| DRC errors | 0 |
| LVS errors | 0 |
| Antenna, power-grid violations | 0 / 0 |
| Gate-level tests | 23/23 pin-level pass; 3 white-box tests skipped by design. The current RTL adds 13 pin-level tests, bringing the new total to 36 |

The worst path that broke the 48 MHz run needed 25.0 ns. At the declared 31.25 ns
period the slow corner reports 8.89 ns of margin on the 8×4 build, which is more
than the 6×4 build had (6.10 ns) even with the larger capture buffer and the two
helper opcodes: the extra tile row gave the placer room to spread the logic.
The earlier occupancy does not predict routability of the expanded design.

OpenROAD reports three classes of non-timing violations on this build, recorded
here rather than rounded away: 41 max-slew and 2 max-cap reports at the slow
corner, 293 max-fanout reports across corners, and one disconnected (non
critical) pin. None of them is a setup or hold violation, the flow's own error
count is 0, and `precheck` passed; they are reported by the flow as warnings.

Every job passed: `gds`, `precheck`, `gl_test`, and the optional Pages `viewer`.
The viewer first failed with HTTP 404 because GitHub Pages had never been
enabled for the repository; after enabling Pages with the `workflow` build type
and re-running that job, the run is fully green and the layout viewer is served
at `https://toshalkumbhar8979-design.github.io/Proteus/`.

### Gate-level tests

The `GATES=yes` path runs the same cocotb suite against a flattened netlist.
Four co-simulation tests read named core registers and are skipped there.
All 36 pin-level tests passed on the integrated-clock-gate synthesis netlist
using Icarus 13 in Docker, including capture/replay, maximum-rate loader
readback and the full 16-level stack unwind. The same tests passed on
the final routed netlist after the antenna repair.

```
Current synthesis netlist       36 passed, 4 skipped, 0 failed
Current routed netlist          36 passed, 4 skipped, 0 failed
18f08e0 post-route netlist      23 passed, 3 skipped, 0 failed
```

## 5. Formal properties

Properties live in `` `ifdef FORMAL `` blocks next to the RTL they describe, so
they can read internal state without changing the synthesized logic. Yosys's
built-in SAT engine proves each one twice: a 40-cycle bounded model check from
an arbitrary power-up state, and a temporal-induction proof that the property
holds in every reachable state after reset.

```
pc_freeze  PASS   the PC does not move while the core is disabled
 timer     PASS   the cycle timer advances by one or is cleared, never jumps
 capture   PASS   the capture FIFO count never exceeds its depth
 loader    PASS   an idle loader has an empty frame shifter after one clock
 outputs   PASS   stopped, out-of-frame outputs and enables are all low
 stack     PASS   CALL pushes PC+1 and RET restores exactly that address
```

All six properties passed individually in Docker on 2026-12-21 with ISA 1.2.
Each passed both the 40-clock check and temporal induction. All six passed
the combined 40-clock check. Pin-level tests and cycle comparison with the
ISS cover the new EVENT operations.

These are the properties the firmware and the host loader depend on. `pc_freeze`
is what makes host reprogramming safe: `en` is low for the whole time `CFG_CS_N`
is asserted, so a frame cannot race a fetch. `loader` is what makes back-to-back
frames independent. `capture` bounds the only array whose index comes from a
counter, so `CAP_STATUS` can never report a depth that walks past the FIFO.
`stack` ties the two halves of the return stack together: after a CALL the slot
below the new pointer must hold `PC+1`, and after a RET the PC must equal the
slot the pointer popped. Without the second half, a pointer that moved without
the data moving would still look balanced.

Two things about this proof are worth stating plainly. First, the harness was
validated: during development it produced counterexamples that turned out to be
off-by-one errors in the properties themselves, not in the RTL. `$past` samples
an expression one edge back, so `pc == $past(pc)` is not "the PC moved" — it
compares the PC with itself a cycle earlier and looks like a violation whenever
the core is enabled. The capture bound likewise only holds after reset has been
observed. The `stack` property produced the same class of mistake twice: it
sampled `stack[$past(sp) - 1]`, which indexes with `sp` from two cycles back,
and, in the 7-bit build, it compared a full byte against a PC that `RET`
truncated. In all three cases the assertion was corrected and the RTL was left
alone. With the 8-bit PC the RET comparison is whole-byte and the mask is gone.

Second, the proof is not exhaustive: it covers the listed invariants with free
inputs, but it does not prove ISA equivalence, branch reachability, or liveness.
The return stack is now included, but the loader FSM still has a hand-written
property rather than a full equivalence check.

## 6. FPGA portability check

The competition suggests trying the RTL on an FPGA before the ASIC flow. No
board is available here, so the next best thing was done instead: the design is
synthesized and placed-and-routed for a real FPGA fabric, and the tool reports
what a board would tell us first — does it map, does it fit, and does it close
timing.

Yosys `synth_ecp5` followed by `nextpnr-ecp5` targeting an LFE5U-25F in a
CABGA256 package at speed grade 6:

| Metric | Value |
|---|---:|
| TRELLIS_COMB | 4,492 / 24,288 (18%) |
| Flip-flops | 2,015 / 24,288 (8%) |
| I/O | 43 / 197 (21%) |
| Block RAM / DSP | 0 / 0 (RAM maps to distributed LUT RAM) |
| Achieved Fmax | **49.83 MHz** (nextpnr estimate) |
| Required | 32 MHz target met |

The ECP5 target uses distributed RAM and a resettable valid bit per word
so reads of unwritten addresses return zero after chip reset. Both memory
configurations passed the same 40 RTL tests in Docker. The ECP5 option is selected only for FPGA builds.
Yosys 0.52 and nextpnr-ecp5 0.7 produced the FPGA figures above. The final
routed estimate supersedes the placement estimate. No board was programmed
and the pin assignment is unconstrained.

## 7. What is not proven

These are the honest gaps. They are not covered by the numbers above.

- **No silicon measurement.** Every timing and power number above is a
  signoff-tool result on the hardened netlist, not a measurement of a chip.
- **No FPGA board run.** The design is mapped and placed-and-routed for an ECP5
  and closes timing at 49.83 MHz, but it has never driven a physical FPGA pin, and
  the I/O constraints are not written.
- **The SPI target covers modes 0–3 as four firmware images.** There is no
  hardware SPI block; CPOL and CPHA are image choices, not runtime
  configuration.
- **PS/2 has no scan-code table and no inhibit handling.** The device can send
  and receive 11-bit frames, but it does not translate scan codes or manage a
  keyboard/host handshake.
- **JTAG is a master only, and a minimal one.** The firmware walks a TAP to
  Shift-DR, clocks out a default IDCODE, and checks it; it does not scan an
  instruction register, do boundary scan, drive a multi-device chain, or act as
  a TAP target itself. The demo samples TDO on `ui_in[4]` so the cocotb I2C bus
  model, which owns `uio_in`, cannot collide with it; on a board the same two
  constants can point it at a `uio` pin.
- **Formal coverage is a small set of invariants.** Six properties are proven,
  including the return stack; there is no ISA-equivalence proof and no liveness
  proof. Simulation, not a proof, is still what covers most of the behaviour.
- **Coverage is behavioural, not line/branch coverage.** No coverage tool was
  run, so no percentage is claimed.
- **The 48 MHz target was not met, and 32 MHz is the declared clock.** The
  first hardened run completed routing, DRC, LVS, and antenna checks, then
  failed post-route setup at the slow corner: WNS -4.1715 ns over 346 paths,
  with a 25.0 ns critical path. The historical 6×4 build passed at 32 MHz
  with +6.10 ns of slow-corner slack. The prior 8×4 build passed with
  +8.90 ns. The banked 8×4 design has +7.0175 ns at 32 MHz locally.
- **Four co-simulation tests are RTL-only.** `test_event_cosim`, `test_timer_cosim`,
  `test_opcode_sweep`, and `test_random_cosim` read named core registers, which
  the flattened gate-level netlist does not preserve. They are skipped when
  `GATES=yes`; the other 36 pin-level tests exercise the netlist.

## 8. Reproducing

The [Docker quick start](replay.md#reproduce-the-experiment-in-docker)
runs the Python, firmware and RTL checks. Pass `-e PROTEUS_ECP5=yes` to
`docker run` to exercise the ECP5 memory implementation. The individual
commands below assume a build environment with the named tools and PDK.

```sh
cd test
make -B

cd ..
python3 -m pytest -q tools/test_isa.py

PDK_ROOT=$HOME/pdk/IHP-Open-PDK ./scripts/synth_area.sh
./scripts/formal.sh        # 6 properties, BMC + induction
./scripts/synth_fpga.sh    # ECP5 map, place, route, Fmax
verilator --lint-only -Wall -Wno-fatal --top-module tt_um_proteus -Isrc \
  src/tt_um_proteus.v src/proteus_core.v src/proteus_loader.v \
  src/proteus_prog_ram.v src/proteus_data_ram.v src/proteus_capture.v
```

The exact pass/fail table is printed by cocotb at the end of `make -B`.
