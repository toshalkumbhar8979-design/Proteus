# Proteus-1 RTL tests

The suite uses cocotb 2.x with Icarus Verilog. It drives the chip through its
real SPI loader and checks the pins. Three white-box tests (`test_timer_cosim`,
`test_opcode_sweep`, and `test_random_cosim`) also compare architectural
registers against the Python ISS; they are RTL-only because the hardened
netlist is flattened.

## Run

```sh
python3 -m pip install -r requirements.txt
make -B
```

Expected result: `TESTS=33 PASS=33 FAIL=0 SKIP=0`. Under `GATES=yes` the three
white-box tests are skipped; the gate-level counts quoted elsewhere come from the
last hardened netlist (`TESTS=26 PASS=23 FAIL=0 SKIP=3`), which predates the
16-bit capture timestamp, the differential USB image and the seven new pin-level
tests, so the next run will exercise 30.

## What is covered

| Test | Check |
|---|---|
| `test_reset` | outputs driven low, no floating pins |
| `test_loader_readback` | program write and pipelined readback |
| `test_selftest_basic` | ALU, flags, memory, bit ops, timer signature |
| `test_program_high_half` | `JMP`/`CALL`/`RET` at `0xF0`–`0xFD`, including loader address bit 7 |
| `test_data_high_byte` | data byte 127 through the loader and a direct `LD` |
| `test_stack_depth_16` | nine nested calls return correctly |
| `test_capture_trigger` | masked pattern arms capture; pre-trigger edges are not recorded |
| `test_wait_timing` | exact `WAIT` cycle deltas |
| `test_uart_tx` / `test_uart_rx` | 8N1 at 417 cycles/bit, both directions |
| `test_spi_master` / `test_spi_other_modes` | SPI master modes 0–3 |
| `test_spi_target` / `test_spi_target_modes` | SPI target roles, modes 0–3 |
| `test_i2c_master` / `test_i2c_master_400k` | open-drain I2C master at 100 and 400 kHz |
| `test_i2c_target` / `test_i2c_target_400k` | open-drain I2C target at 100 and 400 kHz |
| `test_ps2_device` / `test_ps2_receive` | PS/2 11-bit frame, both directions |
| `test_jtag_idcode` | JTAG master against a modelled TAP: reset, Shift-DR, 32-bit IDCODE |
| `test_capture` / `test_capture_overflow` / `test_capture_roll` / `test_capture_trigger` | timestamped pin-change buffer, full/overflow status, roll mode keeping the newest 32, mask/value trigger |
| `test_crc_helpers` | CRC-16/USB against the published check value, CRC-5 against a reference |
| `test_usb_line_code` | NRZI + bit-stuffing level sequence against an independent reference |
| `test_usb_data_packet` | firmware emits SYNC, PID, payload and CRC-16/USB; the decoded bytes and the level stream are compared against independent references |
| `test_pin_wait` | level waits on `ui_in` |
| `test_timer_cosim` | timer clear, atomic latch, wrap past 255 cycles |
| `test_opcode_sweep` | all 128 opcode/subop encodings against the ISS |
| `test_random_cosim` | 1,000-clock RTL/ISS lock-step |

## Gate level

`make -B GATES=yes` expects `gate_level_netlist.v` in this directory, produced
by the Tiny Tapeout GDS action. `GATES=yes` is exported to cocotb, which skips
the three tests that read core registers; the remaining 30 tests exercise the
chip only through its pins (23 on the last hardened netlist, which predates the
seven new pin-level tests).

These pass on both the synthesis netlist and the post-place-and-route netlist in
the `gl_test` job, which uses Icarus 13. A local run with Icarus 12 reports X on
every output: the PDK flop models drive their delayed clock only from
`$setuphold`, which Icarus 12 does not implement. That is a simulator limitation,
not an RTL fault — do not "fix" the RTL for it.

## Waveforms

The testbench writes `tb.fst`. View it with `gtkwave tb.fst` or `surfer tb.fst`.
Use `make -B FST=` for a VCD instead.
