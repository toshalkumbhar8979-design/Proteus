# SPDX-License-Identifier: MIT
"""Run the complete CMOS5L flow in the pinned LibreLane Docker image.

Keep placement on the PDK routing defaults. Expose local Metal1 tracks
only after CTS, so the placer doesn't cluster too many pins together.
"""
import hashlib
import json
from pathlib import Path
import subprocess

import yaml

PDK = "ihp-sg13cmos5l"
SRC = Path("src")
RUNS = SRC / "runs"
TOP = "tt_um_proteus"
TEMPLATE = Path("tt/tech") / PDK / "def/tt_block_8x4_pgvdd.def"
# Never reuse the diode coordinates on a different placement or route.
ROUTED_DEF = "aff3a8b954a9ac0eb2272d1b217dd488ea1d84f37c7dcfa40d556c17bcd10b81"


def configs():
    project = yaml.safe_load(Path("info.yaml").read_text())["project"]
    if project["top_module"] != TOP or project["tiles"] != "8x4":
        raise ValueError("Review the template for the new project dimensions")
    template_hash = hashlib.sha256(TEMPLATE.read_text().encode()).hexdigest()
    if template_hash != "64b52f2150f699edc7fb500c2f486a51eca66fd91d3efb7347200bd2cf83a2ee":
        raise ValueError("Unexpected Tiny Tapeout DEF template")
    full = {
        "DESIGN_NAME": TOP,
        "VERILOG_FILES": ["dir::" + f for f in project["source_files"]],
        "DIE_AREA": "0 0 1724.16 710.64",
        "FP_DEF_TEMPLATE": "dir::../" + TEMPLATE.as_posix(),
        "VDD_PIN": "VPWR", "GND_PIN": "VGND", "RT_MAX_LAYER": "Metal4",
        **json.loads((SRC / "config.json").read_text()),
    }
    if project["clock_hz"] * full["CLOCK_PERIOD"] != 1e9:
        raise ValueError("Clock mismatch")
    route_keys = {"RT_MIN_LAYER", "RT_CLOCK_MIN_LAYER", "GRT_LAYER_ADJUSTMENTS"}
    # Use the PDK's three automatic repair rounds before the local ECO.
    # Fill cells are inserted during the last stage only.
    early = {k: v for k, v in full.items()
             if k not in {"DRT_ANTENNA_REPAIR_ITERS", "FILL_CELLS", "DECAP_CELLS"}}
    place = {k: v for k, v in early.items() if k not in route_keys}
    return {"place": place, "route": early, "signoff": full}


def run(tag, config, *args):
    path = SRC / f"{tag}.json"
    path.write_text(json.dumps(config))
    subprocess.run(["librelane", "--manual-pdk", "--pdk-root", "/pdk", "-p", PDK,
                    "-j", "4", "--run-tag", tag, "--hide-progress-bar", *args, path],
                   check=True)
    return RUNS / tag


def repair(step):
    state = json.loads((step / "state_out.json").read_text())
    if state["metrics"]["route__drc_errors"]:
        raise ValueError("Detailed routing failed")
    if not state["metrics"]["route__antenna_violation__count"]:
        return step / "state_out.json"
    if hashlib.sha256(Path(state["def"]).read_bytes()).hexdigest() != ROUTED_DEF:
        return None
    print("Connecting a protection diode to the checked net1871 route", flush=True)
    work = (RUNS / "diode").resolve()
    work.mkdir()
    # Load the exact routed database and write every affected view together.
    env = (step / "_env.tcl").read_text().replace(str(step.resolve()), str(work))
    env += f'\nset ::env(CURRENT_ODB) {{{state["odb"]}}}\n'
    (work / "inputs.tcl").write_text(env)
    subprocess.run(["openroad", "-exit", "-threads", "2", "-no_splash",
                    "-metrics", "metrics.json", Path("scripts/diode.tcl").resolve()],
                   cwd=work, check=True)
    for key in ("nl", "pnl", "odb", "def", "sdc"):
        view = work / Path(state[key]).name
        if not view.is_file():
            raise FileNotFoundError(view)
        state[key] = str(view)
    state["metrics"].update(json.loads((work / "metrics.json").read_text()))
    result = work / "state.json"
    result.write_text(json.dumps(state))
    return result


def main():
    cfg = configs()
    place = run("placement", cfg["place"], "--to", "OpenROAD.STAMidPNR-2")
    initial, = place.glob("*-openroad-stamidpnr-2/state_out.json")
    route = run("routing", cfg["route"], "--from", "OpenROAD.GlobalRouting",
                "-i", initial, "--to", "OpenROAD.DetailedRouting")
    step, = route.glob("*-openroad-detailedrouting")
    checked = repair(step)
    if checked is None:
        # A changed route requires fresh automatic repair, never a blind edit.
        print("Different route. Running extended automatic antenna repair.", flush=True)
        run("signoff", cfg["signoff"], "--from", "OpenROAD.DetailedRouting",
            "-i", step / "state_in.json")
    else:
        run("signoff", cfg["signoff"], "--from", "Odb.RemoveRoutingObstructions",
            "-i", checked)
    metrics = json.loads((RUNS / "signoff/final/metrics.json").read_text())
    for key in ("antenna__violating__nets", "antenna__violating__pins",
                "magic__drc_error__count", "design__lvs_error__count",
                "route__drc_errors", "design__critical_disconnected_pin__count",
                "timing__setup_vio__count", "timing__hold_vio__count"):
        if metrics[key] != 0:
            raise ValueError(f"{key} = {metrics[key]}")


if __name__ == "__main__":
    main()
