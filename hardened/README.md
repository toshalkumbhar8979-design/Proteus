# Proteus-1 layout for ISA 1.2

This archive holds the local 8×4 CMOS5L fallback for the complete design.
The [manifest](manifest.json) records the input hashes, uncompressed file
hashes and measured checks. The [verification report](../docs/verification.md#4-hardened-build)
explains the margins and the outstanding slew, capacitance and fanout warnings.

## Check a local copy

From the repository root, run the following in a shell with Docker.

```sh
docker run --rm --network none -v "$PWD:/work" -w /work \
  python:3.13-slim-trixie python scripts/verified_layout.py
```

This verifies the inputs and extracts the GDS, LEF and logical gate netlist
under `build/verified/`. The [fallback workflow](../.github/workflows/verified-gds.yaml)
passes these files to Tiny Tapeout's custom GDS action, runs precheck and
compares the submitted files with the archive before gate-level simulation.

## Rebuild from RTL

The [full workflow](../.github/workflows/gds.yaml) also runs on every push.
It starts with a clean checkout. See its pinned IHP and Tiny Tapeout
revisions. To reproduce it, mount the IHP repository as `/pdk` and the
Tiny Tapeout support tools as `/work/tt` in a fresh working copy.

```sh
docker run --rm --network none -v "$PWD:/work" -w /work \
  -v "$IHP_PDK:/pdk:ro" -v "$TT_SUPPORT:/work/tt:ro" \
  ghcr.io/librelane/librelane:3.1.0rc1 python3 -u scripts/harden.py
```

LibreLane runs placement through clock-tree timing repair, then routes
using local Metal1 tracks. [The diode repair](../scripts/diode.tcl) runs
only on the exact routed DEF it was checked against. The script requests
extended automatic antenna repair if a different route still needs repair.
The signoff stage starts before filler insertion and reruns extraction,
timing, supply analysis, stream-out, antenna, Magic DRC and Netgen LVS.
The upstream single-action build remains selectable under **Run workflow**.

## Evidence for the archived files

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
the reports alongside the manifest. A change to the design or hardening
scripts invalidates the existing fallback.
