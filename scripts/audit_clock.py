# SPDX-License-Identifier: MIT
"""Compare structural clock paths in the synthesized, CTS and routed netlists."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def paths(netlist):
    # Use Yosys connectivity so wire aliases and escaped identifiers are safe.
    with tempfile.TemporaryDirectory() as work:
        view = Path(work) / "net.json"
        subprocess.run(["yosys", "-q", "-p",
                        f'read_verilog "{netlist}"; write_json "{view}"'], check=True)
        top = json.loads(view.read_text())["modules"]["tt_um_proteus"]
    root, = top["ports"]["clk"]["bits"]
    drivers, sinks = {}, {}
    for name, cell in top["cells"].items():
        kind = cell["type"]
        pins = cell["connections"]
        if "CLK" in pins:
            if not kind.startswith(("sg13cmos5l_df", "sg13cmos5l_lgcp_")):
                raise ValueError(f"Unexpected clock sink {name} ({kind})")
            sinks[name] = pins["CLK"][0]
        if kind.startswith("sg13cmos5l_buf_"):
            out, source = "X", "A"
        elif kind == "sg13cmos5l_lgcp_1":
            # GATE carries the synchronous enable. Only CLK distributes the clock.
            out, source = "GCLK", "CLK"
        else:
            continue
        # A CTS dummy load has no output and cannot drive a clock pin.
        if out == "X" and not pins.get(out):
            continue
        bit, = pins[out]
        if bit in drivers or bit == root:
            raise ValueError(f"Multiple clock or buffer drivers at {name}")
        drivers[bit] = (name, kind, pins[source][0])

    result = {}
    for sink, bit in sinks.items():
        chain = []
        visited = set()
        while bit != root:
            if bit in visited or bit not in drivers:
                raise ValueError(f"Broken, cyclic or unexpected clock path to {sink}")
            visited.add(bit)
            name, kind, bit = drivers[bit]
            chain.append((name, kind))
        result[sink] = tuple(reversed(chain))
    counts = Counter(top["cells"][s]["type"] for s in sinks)
    gates = counts["sg13cmos5l_lgcp_1"]
    if not gates or len(sinks) == gates:
        raise ValueError("No clock gates or registers found")
    return result, gates


def compare(reference, observed, stage):
    changed = [pin for pin in sorted(reference.keys() | observed.keys())
               if reference.get(pin) != observed.get(pin)]
    if changed:
        pin = changed[0]
        raise ValueError(f"{stage} changed {len(changed)} clock paths. "
                         f"{pin} was {reference.get(pin)}, now {observed.get(pin)}")


def audit(stages, report):
    before = after = None
    records = []
    for stage, file in stages:
        current, gates = paths(file)
        buffers = {name for path in current.values() for name, cell in path
                   if cell.startswith("sg13cmos5l_buf_")}
        if stage == "cts":
            if before is None or after is not None:
                raise ValueError("Expected a single CTS stage after synthesis")
            # CTS may add buffers, but every sink must keep its original clock gate.
            logical = {pin: tuple(i for i in path if i[1] == "sg13cmos5l_lgcp_1")
                       for pin, path in current.items()}
            compare(before, logical, stage)
            after = current
        elif after is None:
            if buffers:
                raise ValueError(f"Clock buffering before CTS in {stage}")
            if before is None:
                before = current
            compare(before, current, stage)
        else:
            compare(after, current, stage)
        digest = hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest()
        records.append(dict(stage=stage, flops=len(current)-gates, clock_gates=gates,
                            clock_buffers=len(buffers), paths_sha256=digest))
        print(f"Clock audit {stage}  {len(current)-gates} flops  {gates} gates  "
              f"{len(buffers)} buffers  {digest[:12]}", flush=True)
    if after is None or records[-1]["stage"] != "final":
        raise ValueError("Missing CTS or final clock comparison")
    report.write_text(json.dumps(records, indent=2) + "\n")


def check_flow(place, clock, routes, signoff):
    stages = []
    for folder in (place, clock, *routes, signoff):
        if (folder / "state.json").exists():
            state = json.loads((folder / "state.json").read_text())
            file = Path(state["nl"]).resolve(strict=True)
            if file.parent != folder.resolve():
                raise ValueError(f"Stale netlist reference in {folder}")
            stages.append((folder.name, file))
        for file in sorted(folder.glob("[0-9]*-*/**/tt_um_proteus.nl.v")):
            step = file.parent.name
            stages.append(("cts" if step.endswith("-openroad-cts") else f"{folder.name}/{step}", file))
    stages.append(("final", signoff / "final/nl/tt_um_proteus.nl.v"))
    audit(stages, signoff / "clock-paths.json")
