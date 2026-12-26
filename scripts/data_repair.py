# SPDX-License-Identifier: MIT
"""Localized data repairs for the extracted CMOS5L checkpoints."""

from collections import Counter
import json
from pathlib import Path
import re
import subprocess

from librelane.common import get_script_dir


# The allowlist is specific to this netlist. OpenROAD may only repair
# the named data driver if the post-diode STA report confirms a violation.
DATA = {
    "fanout1340/X": "net1340",  # event timestamp bit 10
    "fanout1341/X": "net1341",  # event timestamp bit 8
    "fanout376/X": "net376",    # instruction bit 1
    "hold3753/X": "net3752",    # host write data bit 7
    "fanout214/X": "net214",
    "fanout906/X": "net906",
    "fanout630/X": "net630",
    "ui_in[5]": "ui_in[5]",    # loader data
}


def data_overloads(report):
    text = report.read_text()
    result = []
    for driver, net in DATA.items():
        found = re.search(r"^" + re.escape(driver) + r"\s+8\s+(\d+)\s+.*VIOLATED", text, re.M)
        if found and int(found[1]) > 8:
            result.append(f"{{{driver} {net} {found[1]}}}")
    return " ".join(result)


def short_paths(report, capture=False):
    targets = []
    for path in report.read_text().split("Startpoint:")[1:]:
        endpoint = re.search(r"^Endpoint: (\w+) \(.*flip-flop", path, re.M)
        slack = re.search(r"^\s*(-?\d+\.\d+)\s+slack \(", path, re.M)
        if not slack or float(slack[1]) >= (0.065 if capture else 0.075):
            continue
        if capture:
            # Only the first data input after the register Q. Do not
            # touch the downstream clock gate or any of its clock pins.
            for load, pin, source in [("_13814_", "A", "_24032_"), ("_13862_", "B", "_24061_")]:
                if (path.startswith(" " + source + " ") and f" {load}/{pin} " in path
                        and (load, pin, source) not in targets):
                    targets.append((load, pin, source))
        elif endpoint and endpoint[1] not in targets:
            sink = endpoint[1]
            if re.search(rf"\s{sink}/D\s+\(sg13cmos5l_df", path):
                targets.append(sink)
    if len(targets) > 12:
        raise ValueError("Unexpected number of short paths for a local repair")
    if capture:
        return " ".join(" ".join(item) for item in targets)
    return " ".join(targets)


def placed_cells(layout):
    """Read all cell locations, orientations and masters from OpenROAD DEF."""
    text = Path(layout).read_text().split("END COMPONENTS", 1)[0]
    count = re.search(r"^COMPONENTS (\d+) ;", text, re.M)
    pattern = (r"^    - (\S+) (\S+).*?\+ (?:PLACED|FIXED) "
               r"\( (-?\d+) (-?\d+) \) (\S+) ")
    cells = {row[0]: row[1:] for row in re.findall(pattern, text, re.M)}
    if not cells or not count or len(cells) != int(count[1]):
        raise ValueError(f"Incomplete placement in {layout}")
    return cells


def verify_changes(before, after, operation, targets, original=None):
    """Reject displacement, resizing and unintended extra repeaters."""
    old, new = placed_cells(before), placed_cells(after)
    # Only these four new antenna diodes have their loads changed by
    # fanout repair. No original cell may move, even if names are reused.
    moved = set()
    if operation == "data":
        if original is None:
            raise ValueError("Missing original placement")
        initial = placed_cells(original)
        for name, cell in initial.items():
            if new.get(name) != cell:
                raise ValueError(f"Original cell changed: {name}")
    for name, cell in old.items():
        if new.get(name) == cell:
            continue
        if (operation == "data" and name not in initial
                and name in {"ANTENNA_321", "ANTENNA_322", "ANTENNA_324", "ANTENNA_360"}
                and name in new and cell[0] == new[name][0] == "sg13cmos5l_antennanp"):
            moved.add(name)
        else:
            raise ValueError(f"{operation} moved, replaced or removed {name}")
    additions = Counter(new[n][0] for n in new.keys() - old.keys())
    delay = "sg13cmos5l_dlygate4sd3_1"
    diode = "sg13cmos5l_antennanp"
    allowed = {"antenna": {diode, delay}, "protection": {diode},
               "data": {"sg13cmos5l_buf_1"}, "capture": {delay}}
    if operation == "align":
        if additions != {"sg13cmos5l_decap_4": 2} or new.keys() - old.keys() != {"TAP_DECAP_1", "TAP_DECAP_2"}:
            raise ValueError("Expected two new ground-rail decoupling cells")
        print(f"Placement audit {operation}  {len(old)} unchanged  two decoupling cells", flush=True)
        return
    if additions.keys() - allowed[operation]:
        raise ValueError(f"Unexpected cells in {operation}: {additions}")
    if operation == "data" and additions.total() > 11:
        raise ValueError("Data repair grew beyond the measured 11 buffers")
    if operation in ("antenna", "capture"):
        per_sink = 3 if operation == "capture" else 1
        if additions[delay] * per_sink != len(targets.split()):
            raise ValueError(f"Unexpected hold cell count for {operation}")
    print(f"Placement audit {operation}  {len(old)-len(moved)} unchanged  "
          f"relocated {sorted(moved)}  added {dict(additions)}",
          flush=True)


def apply(step, state_file, work, operation, targets, original=None):
    # Keep each checkpoint immutable. Use the pre-fill layout for changes,
    # with targets selected from timing on its extracted, filled copy.
    work.mkdir()
    out, step = work.resolve(), step.resolve()
    state = json.loads(state_file.read_text())
    before = state["def"]
    env = (step / "_env.tcl").read_text().replace(str(step), str(out))
    args = dict(SCRIPTS_DIR=get_script_dir(), STEP_DIR=out,
                CURRENT_ODB=state["odb"], ECO_SDC=step / "resolved.sdc",
                OPERATION=operation, TARGETS=targets)
    for key in ("odb", "sdc", "nl", "pnl", "def"):
        target = out / Path(state[key]).name
        args["SAVE_" + key.upper()] = target
        state[key] = str(target)
    env += "".join(f"\nset ::env({k}) {{{v}}}" for k, v in args.items())
    (out / "inputs.tcl").write_text(env + "\n")
    script = "align.tcl" if operation == "align" else "data_repair.tcl"
    subprocess.run(["openroad", "-exit", "-threads", "2", "-no_splash",
                    Path(__file__).with_name(script).resolve()],
                   cwd=out, check=True)
    for key in ("odb", "sdc", "nl", "pnl", "def"):
        if not Path(state[key]).is_file():
            raise FileNotFoundError(state[key])
    verify_changes(before, state["def"], operation, targets, original)
    result = out / "state.json"
    result.write_text(json.dumps(state))
    return result
