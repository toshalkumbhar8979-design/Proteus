# SPDX-License-Identifier: MIT
"""Verify the input and output hashes of a local Tiny Tapeout build."""

import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = ROOT / "hardened"
OUTPUT = ROOT / "build/verified"
TOP = "tt_um_proteus"


def sources():
    paths = [ROOT / "info.yaml", ROOT / "src/config.json",
             ROOT / "scripts/harden.py", ROOT / "scripts/diode.tcl"]
    for ext in ("*.v", "*.vh", "*.sv", "*.svh", "*.sdc", "*.tcl"):
        paths.extend((ROOT / "src").glob(ext))
    return {p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in sorted(paths)}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    record = json.loads((ARCHIVE / "manifest.json").read_text(encoding="utf-8"))
    current = sources()
    if current != record["sources"]:
        changed = sorted(k for k in set(current) | set(record["sources"])
                         if current.get(k) != record["sources"].get(k))
        raise SystemExit("Re-harden before publishing. Changed inputs: " + ", ".join(changed))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for suffix in ("gds", "lef", "v"):
        name = f"{TOP}.{suffix}"
        data = gzip.decompress((ARCHIVE / (name + ".gz")).read_bytes())
        if not data or digest(data) != record["files"][name]:
            raise SystemExit(f"Layout checksum mismatch for {name}")
        (OUTPUT / name).write_bytes(data)
        print(f"Verified {name} ({len(data):,} bytes)")


if __name__ == "__main__":
    main()
