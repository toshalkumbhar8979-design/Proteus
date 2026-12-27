# Concurrent detailed routing

The three jobs in [gds.yaml](../../.github/workflows/gds.yaml) each start from
RTL, prove program-memory equivalence, and run synthesis, placement,
clock-tree synthesis and global routing. Every job checks its global
OpenDB and SDC hashes against [inputs.json](inputs.json).

| Job | Work on this run | Required result |
|---|---|---|
| initial | Detailed route, extraction, timing and first data-path repairs | Reproduce the protected input |
| protected | Detailed route, extraction, diode insertion, fanout and hold repair | Reproduce the routing input |
| routing | Final detailed route, antenna repair, filler placement, extraction and all signoff checks | Clean signoff and fresh GDS, LEF and netlist |

The two Zstandard files store differences between consecutive OpenDB
inputs. The global routing database serves as the first dictionary.
This lets the next runner start work before its predecessor finishes.
Each producer and consumer checks the exact database and constraint hashes.
The clock audit runs on every job. A missing or mismatched input, failed
audit or failed signoff blocks packaging. The custom GDS step uses only
the current run's new output. It never reads the verified fallback.

To reproduce a single job, run `python3 -u scripts/parallel.py initial`,
`protected` or `routing` in separate clean checkouts using the mounts and
versions in [the Docker instructions](../../hardened/README.md#rebuild-from-rtl).
For a new placement, run `python3 -u scripts/closure.py` first to build
all three routes sequentially. After signoff passes, run
`python3 scripts/parallel.py record` in the same container workspace.
Review the new hashes and the clock audit before replacing the two files.

The encoded changes describe Proteus-1 layouts built with IHP Open PDK
revision `2bbec755dc67ca3db0261c3d6163e15735d66710`. The IHP technology
and standard-cell data are copyright 2025 IHP PDK Authors and distributed
under [Apache-2.0](LICENSE-IHP).
