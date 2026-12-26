# SPDX-License-Identifier: MIT
"""Verify the input and output hashes of a local Tiny Tapeout build."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "hardened"
OUTPUT = ROOT / "build/verified"
TOP = "tt_um_proteus"


def sources(closed=False):
    paths = [ROOT / "info.yaml", ROOT / "src/config.json",
             ROOT / "scripts/harden.py", ROOT / "scripts/diode.tcl"]
    if closed:
        paths.append(ROOT / "physical/proteus_prog_ram.v")
        paths.extend(ROOT / "scripts" / name for name in (
            "closure.py", "audit_clock.py", "prove_memory.py",
            "data_repair.py", "data_repair.tcl", "align.tcl",
        ))
    for ext in ("*.v", "*.vh", "*.sv", "*.svh", "*.sdc", "*.tcl"):
        paths.extend((ROOT / "src").glob(ext))
    return {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in sorted(paths)}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", choices=("baseline", "closed"), default="baseline")
    closed = parser.parse_args().layout == "closed"
    archive = ARCHIVE / "closed" if closed else ARCHIVE
    record = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    current = sources(closed)
    if current != record["sources"]:
        changed = sorted(k for k in set(current) | set(record["sources"])
                         if current.get(k) != record["sources"].get(k))
        raise SystemExit("Re-harden before publishing. Changed inputs: " + ", ".join(changed))
    for name, expected in record.get("reports", {}).items():
        if digest((archive / "reports" / name).read_bytes()) != expected:
            raise SystemExit(f"Report checksum mismatch for {name}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for suffix in ("gds", "lef", "v"):
        name = f"{TOP}.{suffix}"
        data = gzip.decompress((archive / (name + ".gz")).read_bytes())
        if not data or digest(data) != record["files"][name]:
            raise SystemExit(f"Layout checksum mismatch for {name}")
        (OUTPUT / name).write_bytes(data)
        print(f"Verified {name} ({len(data):,} bytes)")


if __name__ == "__main__":
    main()
