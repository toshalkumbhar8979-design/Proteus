# SPDX-License-Identifier: MIT
"""Archive an accepted local build after simulation and precheck.

Usage: python scripts/package_layout.py build/tt-check/NAME
The input directory contains the GDS, LEF, logical .v, metrics.json,
route.json from the detailed routing step (state_out.json),
reports/results.xml from precheck and the gate simulation results.xml.
"""
import gzip
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from verified_layout import ARCHIVE, TOP, digest, sources


def check_tests(path, expected):
    root = ET.parse(path).getroot()
    tests = root.findall(".//testcase")
    if len({t.get("name") for t in tests}) != len(tests):
        raise ValueError(f"Duplicate test names in {path}")
    if any(t.find("error") is not None or t.find("failure") is not None for t in tests):
        raise ValueError(f"Failing tests in {path}")
    passed = sum(t.find("skipped") is None for t in tests)
    if passed != expected:
        raise ValueError(f"Expected {expected} passes in {path}, got {passed}")
    return passed


def package(folder):
    metrics = json.loads((folder / "metrics.json").read_text())
    record = {"sources": sources(), "files": {}, "checks": {}}
    checks = record["checks"]
    for k in ("route__drc_errors", "route__antenna_violation__count", "antenna__violating__nets", "antenna__violating__pins",
              "design__critical_disconnected_pin__count", "design__lvs_error__count",
              "magic__drc_error__count", "timing__hold_vio__count", "timing__setup_vio__count"):
        if metrics[k] != 0:
            raise ValueError(f"{k} = {metrics[k]}")
        checks[k] = metrics[k]
    for k in ("timing__hold__ws", "timing__setup__ws"):
        if not metrics[k] >= 0:
            raise ValueError(f"Negative slack for {k}")
        checks[k] = metrics[k]
    for k in ("design__instance__area__stdcell", "design__instance__utilization",
              "design__max_cap_violation__count", "design__max_slew_violation__count",
              "design__max_fanout_violation__count", "design__disconnected_pin__count",
              "ir__drop__worst"):
        checks[k] = metrics[k]
    # This count belongs to the router, before the separately checked
    # protection diode. Keep both measurements to make the ECO visible.
    route = json.loads((folder / "route.json").read_text())
    checks["before_eco_antenna_count"] = route["metrics"]["route__antenna_violation__count"]
    checks["precheck_passes"] = check_tests(folder / "reports/results.xml", 10)
    checks["gate_test_passes"] = check_tests(folder / "results.xml", 36)
    ARCHIVE.mkdir(exist_ok=True)
    for suffix in ("gds", "lef", "v"):
        name = TOP + "." + suffix
        data = (folder / name).read_bytes()
        record["files"][name] = digest(data)
        (ARCHIVE / (name + ".gz")).write_bytes(gzip.compress(data, mtime=0))
    (ARCHIVE / "manifest.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    package(Path(sys.argv[1]))
