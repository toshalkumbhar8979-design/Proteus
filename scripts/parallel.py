# SPDX-License-Identifier: MIT
"""Run the three dependent routes concurrently, checking both predictions.

Each runner builds the same RTL through global routing. Only the next
OpenDB input is predicted. The producer has to regenerate that database
byte for byte before the workflow may publish the final layout.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import zstandard as zstd

from audit_clock import check_flow
from closure import (CORNERS, check_signoff, electrical_configs,
                     route_and_measure, routing_stages)
from data_repair import apply, data_overloads, short_paths
from harden import RUNS, run

CACHE = Path("physical/routes")
NAMES = ("initial", "protected", "routing")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inputs(state):
    views = json.loads(state.read_text())
    return Path(views["odb"]).read_bytes(), Path(views["sdc"]).read_bytes()


def check_input(name, database, sdc, expected):
    if sha(database) != expected[name] or sha(sdc) != expected["sdc"]:
        raise ValueError(f"{name} checkpoint mismatch. Run the serial flow and refresh routes.")
    print(f"Verified {name} input {expected[name]}", flush=True)


def dictionary(data):
    return zstd.ZstdCompressionDict(data, dict_type=zstd.DICT_TYPE_RAWCONTENT)


def encode(states, directory):
    """Store layout changes relative to the freshly built global route."""
    directory.mkdir(parents=True, exist_ok=True)
    previous, constraints = inputs(states[0])
    digests = {"sdc": sha(constraints), "initial": sha(previous)}
    options = zstd.ZstdCompressionParameters.from_level(12, window_log=26, enable_ldm=True)
    for name, state in zip(NAMES[1:], states[1:], strict=True):
        data, sdc = inputs(state)
        if sdc != constraints:
            raise ValueError(f"Unexpected constraint change in {name}")
        codec = zstd.ZstdCompressor(dict_data=dictionary(previous), compression_params=options)
        (directory / f"{name}.zst").write_bytes(codec.compress(data))
        digests[name] = sha(data)
        previous = data
    (directory / "inputs.json").write_text(json.dumps(digests, indent=2) + "\n")


def start_route(name, base, expected):
    database, sdc = inputs(base)
    check_input("initial", database, sdc, expected)
    if name == "initial":
        return base
    for target in NAMES[1:]:
        codec = zstd.ZstdDecompressor(dict_data=dictionary(database))
        database = codec.decompress((CACHE / f"{target}.zst").read_bytes())
        check_input(target, database, sdc, expected)
        if target == name:
            break
    folder = RUNS / "route_input"
    folder.mkdir()
    odb = folder.resolve() / "tt_um_proteus.odb"
    odb.write_bytes(database)
    # DetailedRouting consumes OpenDB and writes fresh DEF and netlists.
    # Never pass through older layout views from global routing.
    views = json.loads(base.read_text())
    views.update(odb=str(odb), nl=None, pnl=None)
    views["def"] = None
    state = folder / "input.json"
    state.write_text(json.dumps(views))
    return state


def global_route(cfg):
    subprocess.run(["python3", "scripts/prove_memory.py"], check=True)
    placed = run("placement", cfg["placement"], "--to", "OpenROAD.STAMidPNR")
    state, = placed.glob("*-openroad-stamidpnr/state_out.json")
    clock = run("clock", cfg["clock"], "--from", "OpenROAD.RepairDesignPostGPL",
                "-i", state, "--to", "OpenROAD.STAMidPNR-2")
    start, = clock.glob("*-openroad-stamidpnr-2/state_out.json")
    return placed, clock, routing_stages(cfg["route"], start)


def measure(name, cfg, stages, state, original, expected):
    step, state, sta = route_and_measure(cfg, stages, state, name)
    measured = stages.pop()  # Audit this extraction as the last STA snapshot.
    report = sta / CORNERS[1] / "min.rpt"
    if name == "initial":
        state = apply(step, state, RUNS / "protection", "antenna", short_paths(report))
        stages.append(state.parent)
        check_input("protected", *inputs(state), expected)
    else:
        state = apply(step, state, RUNS / "diodes", "protection", "")
        stages.append(state.parent)
        drivers = data_overloads(state.parent / "fanout.rpt")
        loads = short_paths(report, capture=True)
        for operation, targets in (("data", drivers), ("capture", loads)):
            if targets:
                state = apply(step, state, RUNS / operation, operation, targets, original)
                stages.append(state.parent)
        check_input("routing", *inputs(state), expected)
    return measured


def signoff(cfg, stages, state):
    routed = run("routing", cfg["route"], "--from", "OpenROAD.DetailedRouting",
                 "-i", state, "--to", "OpenROAD.DetailedRouting")
    stages.append(routed)
    final, = routed.glob("*-openroad-detailedrouting/state_out.json")
    aligned = apply(final.parent, final, RUNS / "aligned", "align", "")
    stages.append(aligned.parent)
    out = run("signoff", cfg["signoff"], "--from", "Odb.RemoveRoutingObstructions",
              "-i", aligned)
    check_signoff(json.loads((out / "final/metrics.json").read_text()))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=(*NAMES, "record"))
    name = parser.parse_args().stage
    if name == "record":
        check_signoff(json.loads((RUNS / "signoff/final/metrics.json").read_text()))
        states = []
        for tag in NAMES:
            state, = (RUNS / tag).glob("*-openroad-detailedrouting/state_in.json")
            states.append(state)
        encode(states, CACHE)
        return

    cfg = electrical_configs()
    placed, clock, stages = global_route(cfg)
    base, = stages[-1].glob("*-openroad-stamidpnr-3/state_out.json")
    expected = json.loads((CACHE / "inputs.json").read_text())
    state = start_route(name, base, expected)
    if name == "routing":
        out = signoff(cfg, stages, state)
    else:
        original = json.loads(base.read_text())["def"]
        out = measure(name, cfg, stages, state, original, expected)
    check_flow(placed, clock, stages, out)


if __name__ == "__main__":
    main()
