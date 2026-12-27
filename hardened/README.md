# Proteus-1 layout for ISA 1.2

The [banked layout](closed/manifest.json) is the default for the
[verified GDS workflow](../.github/workflows/verified-gds.yaml). See the
[check reports](closed/reports/) and [three-corner comparison](../docs/verification.md#4-hardened-build).
The earlier [flat layout](manifest.json) remains selectable as `baseline`
under **Run workflow**. It has outstanding electrical warnings.

## Check a local copy

From the repository root, run the following in a shell with Docker.

```sh
docker run --rm --network none -v "$PWD:/work" -w /work \
  python:3.13-slim-trixie python scripts/verified_layout.py --layout closed
```

Use `--layout baseline` for the flat archive. The command verifies the inputs and extracts the GDS, LEF and logical gate netlist
under `build/verified/`. The [fallback workflow](../.github/workflows/verified-gds.yaml)
passes these files to Tiny Tapeout's custom GDS action, runs precheck and
compares the submitted files with the archive before gate-level simulation.

## Rebuild from RTL

The [full workflow](../.github/workflows/gds.yaml) also runs on every push.
It uses [three concurrent routing jobs](../physical/routes/) and requires
the intermediate layouts to match exactly. To run the same stages in
sequence without stored route inputs, mount the IHP repository as `/pdk` and the
Tiny Tapeout support tools as `/work/tt` in a fresh working copy.

```sh
docker run --rm --network none -v "$PWD:/work" -w /work \
  -v "$IHP_PDK:/pdk:ro" -v "$TT_SUPPORT:/work/tt:ro" \
  ghcr.io/librelane/librelane:3.1.0rc1 python3 -u scripts/closure.py
```

The full build proves the [banked memory](../physical/proteus_prog_ram.v)
against the original RTL before synthesis. Clock-tree synthesis (CTS) distributes the clock. The build compares every
clock path with its CTS reference after repair and routing, then checks the extracted
results at all three corners. The build rejects any slew, capacitance or
fanout violation and requires better hold slack than the archived result.
See the [verification report](../docs/verification.md#4-hardened-build).

To reproduce the flat archive, use the same command with
`scripts/harden.py` in a separate clean checkout. This older flow uses the
original flat program memory. It runs placement through clock-tree timing
repair, then routes
using local Metal1 tracks. [The diode repair](../scripts/diode.tcl) runs
only on the exact routed DEF it was checked against. The script requests
extended automatic antenna repair if a different route still needs repair.
The signoff stage starts before filler insertion and reruns extraction,
timing, supply analysis, stream-out, antenna, Magic DRC and Netgen LVS.
The upstream single-action build remains selectable under **Run workflow**.

## Evidence for the earlier flat layout

- [Antenna](reports/antenna_summary.rpt), [Magic DRC](reports/drc.magic.rpt)
  and [Netgen LVS](reports/lvs.netgen.rpt)
- [Extracted timing across three corners](reports/timing.rpt)
- [Tiny Tapeout precheck](reports/precheck.xml) and
  [pin-level simulation](reports/gates.xml)

The detailed router reported one antenna violation before the diode
connection. The subsequent antenna check on the corrected database
reported zero. Both counts are preserved. The layout has no automatic
decap fill because the decap cells would overlap routed Metal1 wires.
Static supply checks do not characterize transient supply noise.

To refresh the archive, use the current build's final GDS, LEF, logical
netlist, metrics and results as described in [package_layout.py](../scripts/package_layout.py).
Verify all three exported files against the signoff output and update
the reports alongside the manifest. Changes to any of the inputs in the
manifest invalidate the archive. For the banked design, run the packager with `--closed` inside the LibreLane image.
This keeps the baseline files intact and includes report hashes in the new manifest.
