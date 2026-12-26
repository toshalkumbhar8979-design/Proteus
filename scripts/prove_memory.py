# SPDX-License-Identifier: MIT
"""Match every stored bit and asynchronous output against the original RAM."""
import subprocess

commands = [
    "read_verilog src/proteus_prog_ram.v",
    "prep -top proteus_prog_ram",
    "rename proteus_prog_ram gold",
    "design -stash original",
    "read_verilog physical/proteus_prog_ram.v",
    "prep -top proteus_prog_ram",
    "rename proteus_prog_ram gate",
    "cd gate",
]
# Expose the word-to-bank correspondence before matching state points.
commands.extend(
    f"rename bank[{address // 16}].words[{address % 16}] mem[{address}]"
    for address in range(256)
)
commands.extend([
    "cd ..",
    "design -copy-from original gold",
    "equiv_make gold gate check",
    "hierarchy -top check",
    "async2sync",
    "opt_clean",
    "equiv_simple -short -seq 1",
    "select -assert-count 4112 t:$equiv",
    "equiv_status -assert",
])
subprocess.run(["yosys", "-Q", "-p", "; ".join(commands)], check=True)
