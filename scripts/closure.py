# SPDX-License-Identifier: MIT
"""Physical implementation for Proteus-1 at 32 MHz with equivalent banked memory.

This flow imports the pinned template and initial placement settings from
harden.py. That script also reproduces the archived pre-closure layout.
"""
import json
import math
import subprocess

from audit_clock import check_flow
from data_repair import apply, data_overloads, short_paths
from harden import RUNS, configs, run

CORNERS = ("nom_slow_1p08V_125C", "nom_fast_1p32V_m40C", "nom_typ_1p20V_25C")
FALLBACK_HOLD_NS = 0.05648087712950497  # hardened/manifest.json


def electrical_configs():
    original = configs()
    for config in original.values():
        files = config["VERILOG_FILES"].copy()
        config["VERILOG_FILES"] = files
        files[files.index("dir::proteus_prog_ram.v")] = "dir::../physical/proteus_prog_ram.v"
    # RCX on the first layout measured about 0.20 fF/um on long wires.
    # Use 0.24 fF/um during optimization to allow for detours. Signoff
    # reads the PDK extraction rules and all original timing corners.
    slow = CORNERS[0]
    optimization = dict(
        PNR_CORNERS=[slow],
        RSZ_CORNERS=list(CORNERS),
        CTS_CORNERS=[slow],
        MAX_FANOUT_CONSTRAINT=8,
        DESIGN_REPAIR_BUFFER_INPUT_PORTS=False,
        DESIGN_REPAIR_MAX_WIRE_LENGTH=0,
        DESIGN_REPAIR_MAX_SLEW_PCT=0,
        DESIGN_REPAIR_MAX_CAP_PCT=0,
        # Use standard PDK spacing on every branch. Global routing otherwise
        # repeatedly falls back from double spacing on congested clock nets.
        CTS_APPLY_NDR="none",
        PL_RESIZER_HOLD_SLACK_MARGIN=0.13,
        GRT_RESIZER_HOLD_SLACK_MARGIN=0.13,
        CTS_SINK_CLUSTERING_SIZE=8,
        # CTS splits the register root into eight branches at this spacing.
        CTS_DISTANCE_BETWEEN_BUFFERS=275,
        CTS_CLK_MAX_WIRE_LENGTH=660,
        LAYERS_RC={"*": {
            f"Metal{i}": {"res": 0.00084375 if i == 1 else 0.000515, "cap": 0.00024}
            for i in range(1, 5)
        }},
    )
    routing = dict(
        GRT_LAYER_ADJUSTMENTS=[0.35, 0.22, 0.03, 0.12, 0],
        RUN_POST_GRT_DESIGN_REPAIR=True,
        GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH=0,
        GRT_DESIGN_REPAIR_MAX_SLEW_PCT=0,
        GRT_DESIGN_REPAIR_MAX_CAP_PCT=0,
        GRT_ANTENNA_REPAIR_MARGIN=12,
        DRT_ANTENNA_REPAIR_MARGIN=12,
        DRT_ANTENNA_REPAIR_ITERS=8,
    )
    return {
        "placement": original["place"],
        "clock": {**original["place"], **optimization},
        "route": {**original["signoff"], **optimization, **routing},
        "signoff": original["signoff"],
    }


def check_signoff(metrics):
    physical = (
        "antenna__violating__nets", "antenna__violating__pins",
        "route__antenna_violation__count", "magic__drc_error__count",
        "design__lvs_error__count", "route__drc_errors",
        "design__critical_disconnected_pin__count",
    )
    electrical = (
        "timing__setup_vio__count", "timing__hold_vio__count",
        "design__max_cap_violation__count", "design__max_slew_violation__count",
        "design__max_fanout_violation__count",
    )
    for key in physical:
        if metrics[key] != 0:
            raise ValueError(f"{key} = {metrics[key]}")
    # Check both the aggregate and the individual corners. Missing metrics
    # must fail the job even if another corner happens to pass.
    for suffix in ("", *("__corner:" + name for name in CORNERS)):
        for name in electrical:
            key = name + suffix
            if metrics[key] != 0:
                raise ValueError(f"{key} = {metrics[key]}")
        setup = metrics["timing__setup__ws" + suffix]
        hold = metrics["timing__hold__ws" + suffix]
        if not (math.isfinite(setup) and math.isfinite(hold)
                and setup >= 0 and hold > FALLBACK_HOLD_NS):
            raise ValueError(f"Timing failed {suffix} setup {setup} ns, hold {hold} ns")


def routing_stages(config, start):
    """Repair measured data and reset loads, using the original CTS tree."""
    stages = []
    timing = "OpenROAD.STAMidPNR-3"
    repair = "OpenROAD.RepairDesignPostGRT"
    stage = run("global", config, "--from", "OpenROAD.GlobalRouting",
                "-i", start, "--to", timing)
    stages.append(stage)

    # Antenna diodes consume fanout. Recheck antenna protection after
    # repartitioning overloaded nets, then let the detailed router handle
    # final diode insertion. A new route can move the remaining violations.
    for index in range(5):
        metrics = json.loads((stage / "final/metrics.json").read_text())
        kinds = ("slew", "cap", "fanout")
        counts = [metrics[f"design__max_{kind}_violation__count"] for kind in kinds]
        print("Estimated electrical violations", dict(zip(kinds, counts)), flush=True)
        if not any(counts):
            break
        state, = stage.glob("*-openroad-stamidpnr-3/state_out.json")
        tag = f"repair{index + 1}"
        if index < 2:
            stage = run(tag, config, "--from", repair, "-i", state, "--to", timing)
        else:
            # Bound the extra work. The full antenna and timing checks still
            # run on the detailed layout and all three extracted corners.
            fixed = run(tag, config, "--from", repair, "-i", state, "--to", repair)
            stages.append(fixed)
            state, = fixed.glob("*-openroad-repairdesignpostgrt/state_out.json")
            stage = run(tag + "_sta", config, "--from", timing, "-i", state,
                        "--to", timing)
        stages.append(stage)
    return stages


def route_and_measure(cfg, stages, state, tag):
    # Measure the initial detailed route before changing its placement.
    # These two extractions supply the targets for the local repairs. The
    # final route still runs the full antenna loop and all signoff checks.
    probe = dict(cfg["route"], DRT_ANTENNA_REPAIR_ITERS=0)
    route = run(tag, probe, "--from", "OpenROAD.DetailedRouting", "-i", state,
                "--to", "OpenROAD.DetailedRouting")
    stages.append(route)
    step, = route.glob("*-openroad-detailedrouting")
    outputs = json.loads((step / "state_out.json").read_text())
    outputs["odb"] = str((step / "drt-run-0/tt_um_proteus.odb").resolve(strict=True))
    checkpoint = step / "checkpoint.json"
    checkpoint.write_text(json.dumps(outputs))
    measured = run(tag + "_rcx", cfg["signoff"], "--from", "OpenROAD.FillInsertion",
                   "-i", checkpoint, "--to", "OpenROAD.STAPostPNR")
    stages.append(measured)
    sta, = measured.glob("*-openroad-stapostpnr")
    print((sta / "summary.rpt").read_text(), flush=True)
    return step, checkpoint, sta


def finish_route(cfg, stages):
    state, = stages[-1].glob("*-openroad-stamidpnr-3/state_out.json")
    fast = CORNERS[1]
    step, state, sta = route_and_measure(cfg, stages, state, "initial")
    original = json.loads(state.read_text())["def"]
    sinks = short_paths(sta / fast / "min.rpt")
    state = apply(step, state, RUNS / "protection", "antenna", sinks)
    stages.append(state.parent)

    step, state, sta = route_and_measure(cfg, stages, state, "protected")
    # Measure fanout *after* protecting the remaining antenna violations.
    # Each extra diode is also a load on its driver.
    state = apply(step, state, RUNS / "diodes", "protection", "")
    stages.append(state.parent)
    drivers = data_overloads(state.parent / "fanout.rpt")
    loads = short_paths(sta / fast / "min.rpt", capture=True)
    for operation, targets in (("data", drivers), ("capture", loads)):
        if targets:
            state = apply(step, state, RUNS / operation, operation, targets, original)
            stages.append(state.parent)
    routed = run("routing", cfg["route"], "--from", "OpenROAD.DetailedRouting",
                 "-i", state, "--to", "OpenROAD.DetailedRouting")
    stages.append(routed)
    final, = routed.glob("*-openroad-detailedrouting/state_out.json")
    # Break up the continuous filler diffusion at the lower ground rail
    # before standard filler insertion and the full physical checks.
    aligned = apply(final.parent, final, RUNS / "aligned", "align", "")
    stages.append(aligned.parent)
    return aligned


def main():
    subprocess.run(["python3", "scripts/prove_memory.py"], check=True)
    cfg = electrical_configs()
    placed = run("placement", cfg["placement"], "--to", "OpenROAD.STAMidPNR")
    state, = placed.glob("*-openroad-stamidpnr/state_out.json")
    clock = run("clock", cfg["clock"], "--from", "OpenROAD.RepairDesignPostGPL",
                "-i", state, "--to", "OpenROAD.STAMidPNR-2")
    start, = clock.glob("*-openroad-stamidpnr-2/state_out.json")
    routes = routing_stages(cfg["route"], start)
    routed = finish_route(cfg, routes)
    out = run("signoff", cfg["signoff"], "--from", "Odb.RemoveRoutingObstructions",
              "-i", routed)
    check_flow(placed, clock, routes, out)
    check_signoff(json.loads((out / "final/metrics.json").read_text()))


if __name__ == "__main__":
    main()
