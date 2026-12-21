# Capture a waveform and play it back

## On-chip playback with one upload

Load [autonomous_replay.s](../programs/autonomous_replay.s) with UI[4:0]
initially low. Keep CS high and other inputs stable. When UO shows A5,
raise UI4 and keep it high while changing UI[3:0]. Lower UI4 as a separate
final event. Up to 31 data changes and the final marker fit. Leave at least
one clock between changes and keep consecutive intervals below 65,536 clocks.

The CPU stops capture, starts playback and halts. UO[4:0] then reproduces the
recording including the stop marker. No second upload is needed. The test
checks every clock from the first sample through the final hold.

To generate events without an input, load [event_fault.s](../programs/event_fault.s).
The scheduler owns the low nibble. The CPU changes the upper nibble on the
second sample. The middle symbol has an intentional bit flip.

| Relative clock | Timestamp | Stored symbol | Driven UO |
|---:|---:|---:|---:|
| 0 | FFFE | 01 | 81 |
| 1 | FFFF | 02 | 46 |
| 12 | 000A | 03 | 43 |

Set `EV_FAULT 0` to restore the middle output to 42. The fault changes only
the replayed byte, leaving the original table available for comparison.
See [EVENT semantics](isa.md#317-event-opcode-16) for conflict behavior.

## Host-assisted replay

This example uses the same Proteus-1 twice. First the chip records an input
trace. A host script converts the exported timestamps to firmware. The host
reloads the chip, which then reproduces the sequence on four output pins.
Only the host needs to know the file format. Neither side needs a protocol
decoder.

## Reproduce the experiment in Docker

From the repository root in PowerShell, run

```powershell
docker build -t proteus-test:local -f test/Dockerfile test
docker run --rm --network none -v "${PWD}:/work" proteus-test:local
```

The full suite includes `test_capture_replay`. It drives the input, reads
the bytes through the output pins and loads the resulting program through
the serial port. The test measures every change of `uo_out` after reload.

| Clock relative to first change | Input and replayed value | Gap in clocks |
|---:|---:|---:|
| 0 | 0x1 | — |
| 1 | 0x7 | 1 |
| 258 | 0x3 | 257 |
| 675 | 0x9 | 417 |
| 684 | 0x0 | 9 |

## Record and reload a different trace

1. Load [capture_export.s](../programs/capture_export.s). Start with
   `ui[4:0]` low, loader CS high and other inputs stable. Wait for `uo = 0xA5`.
2. Raise `ui[4]` to trigger. This seeds the edge detector. Drive the sequence
   on `ui[3:0]`, then lower `ui[4]` separately to end the window. Each change
   anywhere on the input ports consumes a FIFO slot, including the stop edge.
3. Record one byte from `uo[7:0]` on every rising edge of `uio[0]` using a
   logic analyzer or synchronous receiver. Save the bytes as raw binary.
   The first byte is `CAP_STATUS`. Its low six bits give the record count.
   Each record holds timestamp low byte, timestamp high byte and the UI byte.
   The last record must have `ui[4]` low. The strobe is an output during export.
4. Put the file at `build/trace.bin`. Generate firmware in the container.

```powershell
docker run --rm --network none -v "${PWD}:/work" proteus-test:local bash -ec 'python tools/proteus_replay.py build/trace.bin > build/replay.s && python tools/proteus_asm.py build/replay.s -o build/replay'
```

5. Load `build/replay.json` with the [host loader](../host/proteus_host.py).
   Observe `uo[3:0]`. The upper four output bits remain low during replay.

## Timing and limits

The first recorded data value sets the replay time origin. The trigger sample
and stop marker are excluded. The last output remains driven after HALT.
For a gap of N clocks, the next OUT accounts for one clock. The compiler
emits waits totaling N − 1. A gap of one requires adjacent OUT instructions,
and 257 clocks needs one `WAIT 0` followed by OUT.

At most 31 data events fit with the stop marker. Every adjacent pair must
be less than 65,536 clocks apart (2.048 ms at 32 MHz). Subtraction wraps
modulo 65,536. Additional whole wraps cannot be inferred. The compiler
rejects missing stop markers, incomplete records, zero deltas and programs
larger than 256 words. The example reproduces digital samples at the chip
clock resolution. It does not preserve sub-cycle timing or analog behavior.
