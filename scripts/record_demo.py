# SPDX-License-Identifier: MIT
"""Record settled RTL samples from one existing protocol regression."""

import os
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge


@cocotb.test()
async def record(dut):
    import test as regression

    name = os.environ["DEMO_CASE"]
    core = dut.user_project.u_core
    cap = core.u_capture
    signals = (dut.ui_in, dut.uo_out, dut.uio_out, dut.uio_oe, dut.uio_in,
               cap.count, cap.playing, core.halt, cap.injected, core.timed_out,
               cap.fired, cap.owning)
    trace = bytearray()

    async def sample():
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            if int(dut.rst_n.value):
                trace.extend(int(signal.value) for signal in signals)

    task = cocotb.start_soon(sample())
    await getattr(regression, "test_" + name).func(dut)
    task.cancel()
    Path(os.environ["DEMO_DIR"], name + ".bin").write_bytes(trace)
