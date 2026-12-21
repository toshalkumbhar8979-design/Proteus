#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Turn capture_export.s strobe bytes into cycle-exact four-pin replay firmware."""

import argparse
from pathlib import Path

from proteus_asm import PROG_WORDS


def replay_source(raw: bytes) -> str:
    """Preserve relative edge times. Adjacent events must be <65536 clocks apart."""
    if not raw:
        raise ValueError("missing capture status")
    count = raw[0] & 0x3F
    if not 2 <= count <= 32 or len(raw) != 1 + 3 * count:
        raise ValueError("expected one or more edges and the stop record")
    if raw[-1] & 0x10:
        raise ValueError("missing stop edge, capture may have overflowed")
    lines = []
    previous = None
    for i in range(1, len(raw) - 3, 3):
        lo, hi, pins = raw[i:i + 3]
        if not pins & 0x10:
            raise ValueError("unexpected record after stop edge")
        tick = lo | (hi << 8)
        if previous is not None:
            delta = (tick - previous) & 0xFFFF
            if not delta:
                raise ValueError("ambiguous timestamp interval")
            # OUT takes one cycle. WAIT 0 encodes a full 256-cycle delay.
            blocks, tail = divmod(delta - 1, 256)
            lines.extend(["WAIT 0"] * blocks)
            if tail:
                lines.append(f"WAIT {tail}")
        lines.append(f"OUT UO, 0x{pins & 0x0F:02X}")
        previous = tick
    lines.append("HALT")
    if len(lines) > PROG_WORDS:
        raise ValueError(f"replay needs {len(lines)} words, limit is {PROG_WORDS}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="binary bytes sampled on UIO[0] rises")
    args = parser.parse_args()
    try:
        print(replay_source(args.capture.read_bytes()), end="")
    except (OSError, ValueError) as error:
        parser.error(str(error))
