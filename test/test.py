# SPDX-FileCopyrightText: 2026 Proteus-1 contributors
# SPDX-License-Identifier: MIT

"""Cocotb tests for the Proteus-1 chip.

The tests use the real SPI loader, not a simulation backdoor, so they exercise
the same path the RP2350 host uses on the demo board.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import proteus_isa as isa  # noqa: E402
from proteus_asm import AsmError, Image, assemble  # noqa: E402
from proteus_iss import ProteusISS  # noqa: E402
from proteus_replay import replay_source  # noqa: E402

CLK_NS = 10                  # 100 MHz simulation clock
SPI_HALF = 4                 # SCK half-period in clocks (<= clk/4 requirement)

# The hardened netlist is flattened, so the four white-box tests that read
# core registers cannot run against it. They stay enabled for every RTL run;
# the gate-level run executes the pin-level tests instead. test/Makefile
# exports GATES=yes for the gate-level branch.
GATE_LEVEL = os.environ.get("GATES", "").lower() == "yes"

CS_BIT = 7
SCK_BIT = 6
MOSI_BIT = 5


def ui_word(cs: int, sck: int, mosi: int, low: int = 0) -> int:
    return ((cs & 1) << CS_BIT) | ((sck & 1) << SCK_BIT) | ((mosi & 1) << MOSI_BIT) | (low & 0x1F)


async def reset_dut(dut, *, start_clock=True) -> None:
    if start_clock:
        cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = ui_word(1, 0, 0)
    dut.sda_pull.value = 0
    dut.scl_drive_low.value = 0
    dut.sda_drive_low.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 8)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)


async def spi_frame(
    dut,
    cmd: int,
    addr: int = 0,
    data: int = 0,
    *,
    read: bool = False,
    hold_cs: bool = False,
    post_wait: int = 4,
) -> int | None:
    """Send one 32-bit loader frame. Optionally sample the 16-bit read reply."""
    word = ((cmd & 0xFF) << 24) | ((addr & 0xFF) << 16) | (data & 0xFFFF)
    dut.ui_in.value = ui_word(0, 0, 0)
    await ClockCycles(dut.clk, 4)

    reply = 0
    for i in range(32):
        bit = (word >> (31 - i)) & 1
        dut.ui_in.value = ui_word(0, 0, bit)
        await ClockCycles(dut.clk, 2)
        if read and i < 16:
            reply = (reply << 1) | (int(dut.uo_out.value) >> 7 & 1)
        dut.ui_in.value = ui_word(0, 1, bit)
        await ClockCycles(dut.clk, 2)
        dut.ui_in.value = ui_word(0, 0, bit)
        await ClockCycles(dut.clk, 2)

    if hold_cs:
        dut.ui_in.value = ui_word(0, 0, 0)
        return reply if read else None

    dut.ui_in.value = ui_word(1, 0, 0)
    if post_wait:
        await ClockCycles(dut.clk, post_wait)
    return reply if read else None


async def read_program_word(dut, addr: int) -> int:
    await spi_frame(dut, 0x04, addr, 0)
    got = await spi_frame(dut, 0x00, 0, 0, read=True)
    assert got is not None
    return got


async def load_image(dut, image: Image, *, verify: bool = True, settle: int = 1) -> None:
    # Stop and reset the core before touching memory.
    await spi_frame(dut, 0x03, 0, 0)
    for addr, word in sorted(image.program.items()):
        await spi_frame(dut, 0x01, addr, word)
    for addr, byte in sorted(image.data.items()):
        await spi_frame(dut, 0x02, addr, byte)

    if verify and image.program:
        first = sorted(image.program)[0]
        last = sorted(image.program)[-1]
        got = await read_program_word(dut, first)
        assert got == image.program[first], f"readback {first:02X}: {got:04X} != {image.program[first]:04X}"
        got = await read_program_word(dut, last)
        assert got == image.program[last], f"readback {last:02X}: {got:04X} != {image.program[last]:04X}"

    # Release run and do not burn clocks here; the caller starts monitoring.
    await spi_frame(dut, 0x03, 0, 1, post_wait=0)
    if settle:
        await ClockCycles(dut.clk, settle)


async def wait_for_uo(dut, value: int, limit: int = 20000) -> int:
    for cycle in range(limit):
        await RisingEdge(dut.clk)
        if int(dut.uo_out.value) == value:
            return cycle
    raise AssertionError(f"uo_out never became 0x{value:02X}")


async def collect_uo_changes(dut, stop_value: int, limit: int = 20000) -> list[int]:
    seen: list[int] = []
    last = int(dut.uo_out.value)
    for _ in range(limit):
        await RisingEdge(dut.clk)
        v = int(dut.uo_out.value)
        if v != last:
            seen.append(v)
            last = v
        if v == stop_value:
            return seen
    raise AssertionError(f"did not reach 0x{stop_value:02X}; saw {[hex(x) for x in seen]}")


def load_source(name: str) -> Image:
    path = ROOT / "programs" / name
    return assemble(path.read_text(encoding="utf-8"), str(path))


@cocotb.test()
async def test_reset(dut):
    await reset_dut(dut)
    assert int(dut.uo_out.value) == 0
    assert int(dut.uio_out.value) == 0
    assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def test_loader_readback(dut):
    await reset_dut(dut)
    image = load_source("selftest_basic.s")
    await spi_frame(dut, 0x03, 0, 0)
    for addr, word in sorted(image.program.items()):
        await spi_frame(dut, 0x01, addr, word)
    first = sorted(image.program)[0]
    last = sorted(image.program)[-1]
    assert await read_program_word(dut, first) == image.program[first]
    assert await read_program_word(dut, last) == image.program[last]


@cocotb.test()
async def test_loader_max_rate_and_reset(dut):
    """Back-to-back frames at clk/4, a software restart and a chip reset."""
    await reset_dut(dut)
    dut.ui_in.value = ui_word(0, 0, 0)
    await ClockCycles(dut.clk, 4)

    async def transfer(word):
        reply = 0
        for index in range(31, -1, -1):
            bit = (word >> index) & 1
            dut.ui_in.value = ui_word(0, 0, bit)
            await ClockCycles(dut.clk, 2)
            reply = (reply << 1) | (int(dut.uo_out.value) >> 7)
            dut.ui_in.value = ui_word(0, 1, bit)
            await ClockCycles(dut.clk, 2)
        return reply >> 16

    # Alternating bits expose a one-cycle misalignment between SCK and MOSI.
    await transfer(0x01FFA55A)
    await transfer(0x017F5AA5)
    await transfer(0x04FF0000)
    assert await transfer(0x047F0000) == 0xA55A
    assert await transfer(0) == 0x5AA5
    dut.ui_in.value = ui_word(0, 0, 0)
    await ClockCycles(dut.clk, 2)
    dut.ui_in.value = ui_word(1, 0, 0)
    await ClockCycles(dut.clk, 4)

    image = assemble("LD A, (127)\nOUT UO, A\nHALT")
    await spi_frame(dut, 0x02, 127, 0x36)
    await load_image(dut, image)
    await wait_for_uo(dut, 0x36, limit=30)
    await spi_frame(dut, 0x03, 0, 0)
    assert await read_program_word(dut, 255) == 0xA55A
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 4)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)
    assert await read_program_word(dut, 255) == 0
    await load_image(dut, assemble("LD A, (127)\nADD A, 1\nOUT UO, A\nHALT"))
    await wait_for_uo(dut, 1, limit=30)


@cocotb.test()
async def test_selftest_basic(dut):
    await reset_dut(dut)
    image = load_source("selftest_basic.s")
    await load_image(dut, image)
    seen = await collect_uo_changes(dut, 0xA1)
    expected = [0x55, 0xAA, 0x07, 0xC3, 0x03, 0x04, 0x11, 0x91, 0x90, 0x10, 0xA1]
    assert seen == expected, f"saw {[hex(x) for x in seen]}, expected {[hex(x) for x in expected]}"


@cocotb.test()
async def test_program_high_half(dut):
    """Fetch, CALL and RET above the old 128-word boundary."""
    src = """
        JMP high
        .org 0xF0
high:
        LDI A, 0x40
        CALL sub
        ADD A, 0x02
        OUT UO, A
        HALT
        .org 0xFC
sub:
        ADD A, 0x01
        RET
    """
    image = assemble(src)
    assert image.max_program > 0xF0
    await reset_dut(dut)
    await load_image(dut, image)

    # Loading verifies readback at 0xFD, so address bit 7 crosses the loader too.
    await wait_for_uo(dut, 0x43, limit=500)
    assert int(dut.uo_out.value) == 0x43


@cocotb.test()
async def test_data_high_byte(dut):
    """Data byte 127 is reachable from the host loader and from a direct LD."""
    src = """
        LD A, (127)
        OUT UO, A
        HALT
        .data
        .org 127
        .byte 0x3C
    """
    image = assemble(src)
    assert image.data[127] == 0x3C
    await reset_dut(dut)
    await load_image(dut, image)
    await wait_for_uo(dut, 0x3C, limit=500)


@cocotb.test()
async def test_stack_depth_16(dut):
    """Cross the old eight-entry boundary, then check all sixteen returns."""
    src = """
        LDI A, 0
        CALL s1
        OUT UO, A
        HALT
s1:
        ADD A, 1
        CALL s2
        RET
s2:
        ADD A, 2
        CALL s3
        RET
s3:
        ADD A, 3
        CALL s4
        RET
s4:
        ADD A, 4
        CALL s5
        RET
s5:
        ADD A, 5
        CALL s6
        RET
s6:
        ADD A, 6
        CALL s7
        RET
s7:
        ADD A, 7
        CALL s8
        RET
s8:
        ADD A, 8
        CALL s9
        RET
s9:
        ADD A, 9
        RET
    """
    await reset_dut(dut)
    await load_image(dut, assemble(src))
    await wait_for_uo(dut, 0x2D, limit=500)
    assert int(dut.uo_out.value) == 0x2D

    # Fill every slot so SP wraps to zero. Emit a distinct value after
    # each return to catch a skipped frame even if execution reaches HALT.
    lines = ["CALL level1", "OUT UO, 1", "HALT"]
    for level in range(1, 16):
        lines.extend([f"level{level}:", f"CALL level{level + 1}",
                      f"OUT UO, {level + 1}", "RET"])
    lines.extend(["level16:", "RET"])
    await load_image(dut, assemble("\n".join(lines)))
    assert await collect_uo_changes(dut, 1, limit=100) == list(range(16, 0, -1))


@cocotb.test()
async def test_wait_timing(dut):
    await reset_dut(dut)
    src = """
        OUT UO, 0x01
        WAIT 10
        OUT UO, 0x02
        WAIT 20
        OUT UO, 0x03
        HALT
    """
    image = assemble(src)
    await load_image(dut, image, verify=False)

    await wait_for_uo(dut, 0x01)
    # Count clocks from the edge that made 0x01 visible.
    t2 = None
    t3 = None
    cycle = 0
    while t3 is None and cycle < 5000:
        await RisingEdge(dut.clk)
        cycle += 1
        v = int(dut.uo_out.value)
        if v == 0x02 and t2 is None:
            t2 = cycle
        elif v == 0x03 and t3 is None:
            t3 = cycle
    assert t2 is not None and t3 is not None
    assert t2 == 11, f"WAIT 10 delta {t2}, expected 11"
    assert t3 - t2 == 21, f"WAIT 20 delta {t3 - t2}, expected 21"


async def wait_cycles(dut, n: int) -> int:
    """Advance n rising edges and return uo_out afterwards."""
    for _ in range(n):
        await RisingEdge(dut.clk)
    return int(dut.uo_out.value)


async def uart_decode_byte(dut, bit_cycles: int = 417) -> int:
    """Wait for a start bit and decode one 8N1 byte from uo_out[7]."""
    # Find the falling edge that starts the frame.
    for _ in range(20000):
        await RisingEdge(dut.clk)
        if ((int(dut.uo_out.value) >> 7) & 1) == 0:
            break
    else:
        raise AssertionError("no UART start bit")

    # Sample at the middle of each bit. The start edge was just seen.
    await ClockCycles(dut.clk, bit_cycles // 2)
    assert ((int(dut.uo_out.value) >> 7) & 1) == 0, "start bit not low"

    value = 0
    for i in range(8):
        await ClockCycles(dut.clk, bit_cycles)
        bit = (int(dut.uo_out.value) >> 7) & 1
        value |= bit << i
    await ClockCycles(dut.clk, bit_cycles)
    stop = (int(dut.uo_out.value) >> 7) & 1
    assert stop == 1, "stop bit not high"
    return value


@cocotb.test()
async def test_uart_tx(dut):
    await reset_dut(dut)
    image = load_source("uart_tx.s")
    await load_image(dut, image)
    got = [await uart_decode_byte(dut) for _ in range(3)]
    assert got == [0x50, 0x31, 0x0A], f"UART decoded {[hex(x) for x in got]}"


async def spi_slave_receive(dut, nbits: int = 8, cpol: int = 0, cpha: int = 0,
                            limit: int = 20000) -> int:
    """Wait for CS low and sample MOSI on the mode's sample edge.

    CPHA=0 samples the first clock edge, CPHA=1 samples the second. The first
    edge is rising when CPOL=0 and falling when CPOL=1, so the sample edge is
    rising exactly when CPOL == CPHA.
    """
    for _ in range(limit):
        await RisingEdge(dut.clk)
        if (int(dut.uio_oe.value) & 0x01) and ((int(dut.uio_out.value) & 0x01) == 0):
            break
    else:
        raise AssertionError("SPI CS never asserted")

    value = 0
    count = 0
    sample_rising = cpol == cpha
    last_sck = (int(dut.uio_out.value) >> 3) & 1
    for _ in range(limit):
        await RisingEdge(dut.clk)
        uio = int(dut.uio_out.value)
        sck = (uio >> 3) & 1
        edge = (sck and not last_sck) if sample_rising else (last_sck and not sck)
        if edge:
            value = (value << 1) | ((uio >> 1) & 1)
            count += 1
            if count == nbits:
                break
        last_sck = sck
    else:
        raise AssertionError(f"only saw {count} SPI edges")

    for _ in range(limit):
        await RisingEdge(dut.clk)
        if int(dut.uio_out.value) & 0x01:
            break
    else:
        raise AssertionError("SPI CS never deasserted")
    return value


async def uart_send_byte(dut, value: int, bit_cycles: int = 417) -> None:
    """Drive one 8N1 byte on ui_in[3], LSB first."""
    dut.ui_in.value = ui_word(1, 0, 0, low=0x00)  # start bit low
    await ClockCycles(dut.clk, bit_cycles)
    for i in range(8):
        bit = (value >> i) & 1
        dut.ui_in.value = ui_word(1, 0, 0, low=(bit << 3))
        await ClockCycles(dut.clk, bit_cycles)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x08)  # stop bit high
    await ClockCycles(dut.clk, bit_cycles)


@cocotb.test()
async def test_uart_rx(dut):
    await reset_dut(dut)
    image = load_source("uart_rx.s")
    await load_image(dut, image)
    await uart_send_byte(dut, 0x5A)
    await wait_for_uo(dut, 0x5A, limit=5000)
    assert int(dut.uo_out.value) == 0x5A


async def ps2_receive(dut, nbits: int = 11, limit: int = 200000) -> list[int]:
    """Decode a PS/2 frame from the open-drain uio[0]=DATA, uio[1]=CLK lines."""
    bits: list[int] = []
    last_clk = 1
    for _ in range(limit):
        await RisingEdge(dut.clk)
        oe = int(dut.uio_oe.value)
        out = int(dut.uio_out.value)
        clk = 0 if ((oe & 0x02) and not (out & 0x02)) else 1
        data = 0 if ((oe & 0x01) and not (out & 0x01)) else 1
        if last_clk and not clk:
            bits.append(data)
            if len(bits) == nbits:
                break
        last_clk = clk
    return bits


@cocotb.test()
async def test_ps2_device(dut):
    await reset_dut(dut)
    image = load_source("ps2_device.s")
    await load_image(dut, image)
    bits = await ps2_receive(dut, 11)
    assert len(bits) == 11, f"PS/2 frame had {len(bits)} bits"
    assert bits[0] == 0, "PS/2 start bit not low"
    value = 0
    for i, bit in enumerate(bits[1:9]):
        value |= bit << i
    assert value == 0x5A, f"PS/2 data 0x{value:02X}"
    assert (sum(bits[1:9]) + bits[9]) & 1 == 1, "PS/2 odd parity failed"
    assert bits[10] == 1, "PS/2 stop bit not high"
    await wait_for_uo(dut, 0x5A, limit=5000)


async def ps2_host_send_ui(dut, value: int) -> None:
    """Drive a host-to-device PS/2 frame on ui[0]=CLK, ui[1]=DATA.

    ui[7] is the loader's CS and must stay high: pulling it low makes the
    loader take the pins for a frame and stops the core.
    """
    cs = 0x80
    dut.ui_in.value = cs | 0x03    # both lines idle high
    await ClockCycles(dut.clk, 20)
    dut.ui_in.value = cs | 0x02    # start bit: DATA low while CLK high
    await ClockCycles(dut.clk, 20)
    dut.ui_in.value = cs           # CLK falls: device sees the start bit
    await ClockCycles(dut.clk, 40)
    bits = [(value >> i) & 1 for i in range(8)]
    parity = 1 - (sum(bits) & 1)    # odd parity
    for bit in bits + [parity, 1]:
        dut.ui_in.value = cs | 0x01 | (bit << 1)   # CLK high, DATA setup
        await ClockCycles(dut.clk, 40)
        dut.ui_in.value = cs | (bit << 1)          # CLK low: device samples
        await ClockCycles(dut.clk, 40)


@cocotb.test()
async def test_ps2_receive(dut):
    await reset_dut(dut)
    await load_image(dut, load_source("ps2_receive.s"))
    dut.ui_in.value = 0x83
    await ClockCycles(dut.clk, 20)
    await ps2_host_send_ui(dut, 0x5A)
    await wait_for_uo(dut, 0x5A, limit=20000)
    assert int(dut.uo_out.value) == 0x5A


@cocotb.test()
async def test_spi_master(dut):
    await reset_dut(dut)
    image = load_source("spi_master.s")
    await load_image(dut, image)
    got = await spi_slave_receive(dut, 8)
    assert got == 0xA5, f"SPI received 0x{got:02X}"
    await ClockCycles(dut.clk, 4)
    assert int(dut.uo_out.value) == 0x5A, f"done marker 0x{int(dut.uo_out.value):02X}"


@cocotb.test()
async def test_spi_other_modes(dut):
    """SPI modes 1-3: the same data waveform, three other sampling edges."""
    cases = [
        ("spi_master.s", 0, 1),
        ("spi_master_cpol1.s", 1, 0),
        ("spi_master_cpol1.s", 1, 1),
    ]
    for name, cpol, cpha in cases:
        await reset_dut(dut)
        image = load_source(name)
        await load_image(dut, image)
        got = await spi_slave_receive(dut, 8, cpol=cpol, cpha=cpha)
        assert got == 0xA5, (
            f"SPI mode CPOL={cpol} CPHA={cpha} received 0x{got:02X}"
        )
        await ClockCycles(dut.clk, 4)
        assert int(dut.uo_out.value) == 0x5A, (
            f"mode CPOL={cpol} CPHA={cpha} done marker "
            f"0x{int(dut.uo_out.value):02X}"
        )


async def i2c_target_model(dut, expected_addr: int = 0x50, expected_data: int = 0x42):
    """Minimal I2C target: detect START, ACK address/data, detect STOP."""
    dut.sda_pull.value = 0

    def bus():
        v = int(dut.uio_in.value)
        return (v >> 2) & 1, (v >> 3) & 1  # SCL, SDA

    last_scl = bus()[0]

    async def wait_scl(level: int):
        nonlocal last_scl
        for _ in range(20000):
            await RisingEdge(dut.clk)
            scl, _ = bus()
            if scl != last_scl and scl == level:
                last_scl = scl
                return
            last_scl = scl
        raise AssertionError(f"SCL never reached {level}")

    async def receive_byte() -> int:
        value = 0
        for _ in range(8):
            await wait_scl(1)
            _, sda = bus()
            value = (value << 1) | sda
        return value

    async def ack() -> None:
        dut.sda_pull.value = 1
        await wait_scl(0)   # end of the eighth bit
        await wait_scl(1)   # ACK clock high
        await wait_scl(0)   # ACK clock low; release SDA
        dut.sda_pull.value = 0

    # START: SDA falls while SCL is high.
    prev_sda = 1
    for _ in range(20000):
        await RisingEdge(dut.clk)
        scl, sda = bus()
        if scl and prev_sda and not sda:
            break
        prev_sda = sda
    else:
        raise AssertionError("no I2C START")

    addr = await receive_byte()
    await ack()
    data = await receive_byte()
    await ack()

    # STOP: SDA rises while SCL is high.
    prev_sda = 0
    prev_scl = 0
    for _ in range(20000):
        await RisingEdge(dut.clk)
        scl, sda = bus()
        if scl and prev_scl and (not prev_sda) and sda:
            break
        prev_sda, prev_scl = sda, scl
    else:
        raise AssertionError("no I2C STOP")

    assert addr == expected_addr, f"I2C address 0x{addr:02X} != 0x{expected_addr:02X}"
    assert data == expected_data, f"I2C data 0x{data:02X} != 0x{expected_data:02X}"


@cocotb.test()
async def test_capture_overflow(dut):
    """More than 32 pin changes must assert full and drop new entries."""
    src = """
        CAP_EN 1
        WAIT_PIN1 UI, 0x02
        CAP_STATUS
        OUT UO, A
        HALT
    """
    image = assemble(src)
    await reset_dut(dut)
    await load_image(dut, image)
    await ClockCycles(dut.clk, 5)

    # 34 toggles of ui[0] fill the 32-entry FIFO; the last two are dropped.
    # Then ui[1] releases the firmware to read the status byte.
    for i in range(34):
        dut.ui_in.value = ui_word(1, 0, 0, low=(0x01 if i % 2 == 0 else 0x00))
        await ClockCycles(dut.clk, 3)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x02)

    await wait_for_uo(dut, 0xA0, limit=9000)
    status = int(dut.uo_out.value)
    assert status == 0xA0, f"capture status 0x{status:02X}, expected full+32"


@cocotb.test()
async def test_capture_roll(dut):
    """Roll mode keeps the newest 32 edges instead of dropping new ones."""
    src = """
        CAP_CLR
        CAP_EN 3
        WAIT_PIN1 UI, 0x08
        CAP_STATUS
        OUT UO, A
        CAP_POP
        CAP_UI
        OUT UO, A
        OUT UO, 0xAA
        HALT
    """
    image = assemble(src)
    await reset_dut(dut)
    await load_image(dut, image)
    await ClockCycles(dut.clk, 5)

    # Phase 1: eight changes with ui[1] low. Phase 2: forty changes with ui[1]
    # high. That is 49 events into a 32-entry buffer, so if the buffer rolled the
    # phase-1 entries must be gone and the oldest survivor must carry ui[1].
    for i in range(8):
        dut.ui_in.value = ui_word(1, 0, 0, low=(0x01 if i % 2 == 0 else 0x00))
        await ClockCycles(dut.clk, 3)
    for i in range(40):
        dut.ui_in.value = ui_word(1, 0, 0, low=0x02 | (0x01 if i % 2 == 0 else 0x00))
        await ClockCycles(dut.clk, 3)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x0A)

    seen = await collect_uo_changes(dut, 0xAA, limit=9000)
    assert len(seen) == 3, f"roll outputs {[hex(x) for x in seen]}"
    assert seen[0] == 0xA0, f"roll status 0x{seen[0]:02X}, expected full+32"
    assert seen[1] & 0x02, f"oldest retained ui byte 0x{seen[1]:02X} is from phase 1"
    assert seen[2] == 0xAA, f"roll sentinel 0x{seen[2]:02X}"


@cocotb.test()
async def test_capture_trigger(dut):
    """A masked pin pattern arms capture; edges before the match are ignored."""
    src = """
        LDI A, 0x04
        QUAL_MASK 0
        QUAL_VAL 0
        LDI A, 0x00
        QUAL_MASK 1
        QUAL_VAL 1
        CAP_EN 5
        WAIT_PIN1 UI, 0x08
        CAP_STATUS
        OUT UO, A
        QUAL_STAT
        OR A, 0x10
        OUT UO, A
        CAP_POP
        CAP_UI
        OUT UO, A
        OUT UO, 0xAA
        HALT
    """
    await reset_dut(dut)
    await load_image(dut, assemble(src))
    await ClockCycles(dut.clk, 5)

    # Two edges while ui[2] is low: an untriggered engine would already have
    # recorded them, so the count below proves the qualifier is holding it off.
    for low in (0x01, 0x00, 0x01):
        dut.ui_in.value = ui_word(1, 0, 0, low=low)
        await ClockCycles(dut.clk, 3)

    dut.ui_in.value = ui_word(1, 0, 0, low=0x04)   # trigger: mask/value ui[2]
    await ClockCycles(dut.clk, 3)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x05)   # first captured edge
    await ClockCycles(dut.clk, 3)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x0D)   # second edge and release

    seen = await collect_uo_changes(dut, 0xAA, limit=5000)
    assert len(seen) == 4, f"trigger outputs {[hex(x) for x in seen]}"
    assert seen[0] == 0x02, f"count {seen[0]:02X}, expected 2 (pre-trigger edges recorded)"
    assert seen[1] == 0x12, f"QUAL_STAT {seen[1]:02X}, expected fired with armed clear"
    # ui[7] is CS_N, which stays high while the loader idles, so the captured
    # byte is 0x80 | ui[2] | ui[0].
    assert seen[2] == 0x85, f"oldest entry ui byte {seen[2]:02X}, expected 0x85"
    assert seen[3] == 0xAA


def crc16_ref(data: bytes) -> int:
    """CRC-16/USB, written from the spec as an independent check on the RTL."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def crc5_ref(bits: list[int]) -> int:
    """USB token CRC-5 over an explicit bit list, LSB first."""
    crc = 0x1F
    for b in bits:
        mix = (crc & 1) ^ b
        crc >>= 1
        if mix:
            crc ^= 0x14
    return crc ^ 0x1F


def nrzi_encode_ref(data: bytes) -> list[int]:
    """Line levels for a byte stream: one NRZI + stuffing run across the bytes."""
    levels: list[int] = []
    level = 1
    ones = 0
    for byte in data:
        for i in range(8):
            bit = (byte >> i) & 1
            level = level if bit else 1 - level
            levels.append(level)
            if bit:
                ones += 1
                if ones == 6:
                    level = 1 - level          # a stuffed zero is a transition
                    levels.append(level)
                    ones = 0
            else:
                ones = 0
    return levels


def nrzi_levels_ref(byte: int) -> list[int]:
    """Line levels a USB NRZI + bit-stuffing coder emits for one byte."""
    return nrzi_encode_ref(bytes([byte]))


def nrzi_decode_ref(levels: list[int]) -> list[int]:
    """Inverse of nrzi_encode_ref: remove the stuffed bits, then undo NRZI."""
    raw: list[int] = []
    level = 1
    for lv in levels:
        raw.append(1 if lv == level else 0)
        level = lv
    bits: list[int] = []
    ones = 0
    for bit in raw:
        if ones == 6 and bit == 0:
            ones = 0                        # the stuffed zero consumed no data
            continue
        bits.append(bit)
        ones = ones + 1 if bit else 0
    return bits


@cocotb.test()
async def test_crc_helpers(dut):
    """CRC-16/USB hits the published check value; CRC-5 matches a reference."""
    src = """
        CRC16_RST
        LDI A, 0x31
        CRC16_ADD
        LDI A, 0x32
        CRC16_ADD
        LDI A, 0x33
        CRC16_ADD
        LDI A, 0x34
        CRC16_ADD
        LDI A, 0x35
        CRC16_ADD
        LDI A, 0x36
        CRC16_ADD
        LDI A, 0x37
        CRC16_ADD
        LDI A, 0x38
        CRC16_ADD
        LDI A, 0x39
        CRC16_ADD
        CRC16_LO
        OUT UO, A
        CRC16_HI
        OUT UO, A
        CRC5_RST
        CRC5_BIT 0
        CRC5_BIT 1
        CRC5_BIT 0
        CRC5_BIT 1
        CRC5_BIT 0
        CRC5_BIT 1
        CRC5_BIT 0
        CRC5_BIT 0
        CRC5_BIT 0
        CRC5_BIT 0
        CRC5_BIT 0
        CRC5
        OUT UO, A
        OUT UO, 0xAA
        HALT
    """
    image = assemble(src)
    await reset_dut(dut)
    await load_image(dut, image)

    seen = await collect_uo_changes(dut, 0xAA, limit=9000)
    assert len(seen) == 4, f"crc outputs {[hex(x) for x in seen]}"
    lo, hi, crc5_rtl, sentinel = seen

    expected16 = crc16_ref(b"123456789")
    assert expected16 == 0xB4C8, f"reference CRC-16 is wrong: 0x{expected16:04X}"
    assert (lo | (hi << 8)) == expected16, f"crc16 0x{hi:02X}{lo:02X} != 0x{expected16:04X}"

    token_bits = [(0x2A >> i) & 1 for i in range(7)] + [0, 0, 0, 0]
    expected5 = crc5_ref(token_bits)
    assert crc5_rtl == expected5, f"crc5 0x{crc5_rtl:02X} != 0x{expected5:02X}"
    assert sentinel == 0xAA


@cocotb.test()
async def test_usb_line_code(dut):
    """NRZI plus bit stuffing emits the exact stuffed level sequence."""
    src = """
        SER_SET 1
        LDI A, 0x01
        OUT UIO_OE, A
        LDI A, 0xFF
        SER_LD
loop:
        SER_BUSY
        CMP A, 0x01
        JNZ done
        SER_NEXT
        OUT UIO, A
        OUT UO, 0x01
        OUT UO, 0x00
        JMP loop
done:
        HALT
    """
    image = assemble(src)
    await reset_dut(dut)
    await load_image(dut, image)

    levels: list[int] = []
    prev = 0
    for _ in range(600):
        await RisingEdge(dut.clk)
        uo = int(dut.uo_out.value)
        if uo == 0x01 and prev != 0x01:
            levels.append(int(dut.uio_out.value) & 0x01)
        prev = uo

    expected = nrzi_levels_ref(0xFF)
    assert levels == expected, f"line levels {levels} != {expected}"


@cocotb.test()
async def test_nrzi_receive(dut):
    """The receiver undoes NRZI and stuffing across bytes and flags a violation."""
    src = """
        RX_RST
loop:
        WAIT_PIN1 UI, 0x02
        WAIT_PIN0 UI, 0x02
        IN UI
        RX_BIT
        JNC no_bit
        SHL A
        OR A, 0x01
        OUT UO, A
        OUT UO, 0x00
no_bit:
        RX_ERR
        SHL A
        SHL A
        OR A, 0x08              ; bit2 = sticky error, bit3 = loop alive
        OUT UO, A
        JMP loop
    """
    image = assemble(src)
    await reset_dut(dut)
    await load_image(dut, image)

    # Three bytes, chosen so the stream crosses a stuffed bit: 0xF0 ends in four
    # ones and 0xFF adds six more.
    data = bytes([0xFF, 0x00, 0xF0])
    encoded = nrzi_encode_ref(data)
    # The first level is the reference level, not data: a receiver needs to know
    # where the line was before the first bit arrives.
    data_levels = [1] + encoded
    # Then a deliberate violation: one transition to clear the run of ones, then a
    # run of held levels, which is more ones than six with no stuffed zero after
    # them. Ten rather than seven so the violation is still reached if the poll
    # loop drops one pulse.
    tail = [1 - encoded[-1]] + [encoded[-1]] * 10

    bits: list[int] = []
    prev = 0

    async def tick(n: int) -> None:
        nonlocal prev
        for _ in range(n):
            await RisingEdge(dut.clk)
            uo = int(dut.uo_out.value)
            if (uo & 0x01) and not (prev & 0x01):
                bits.append((uo >> 1) & 0x01)
            prev = uo

    # The handshake period is deliberately far slower than the 21-clock bit time a
    # real link would use: this test checks that the decoder is correct, not how
    # fast the firmware can poll, and a period the loop cannot keep up with would
    # silently drop bits instead of failing.
    async def pulse(level: int) -> None:
        # Bit 7 is CS_N: it must stay high or the loader holds the core in reset.
        dut.ui_in.value = 0x80 | level | 0x02   # line level plus the bit-valid pulse
        await tick(30)
        dut.ui_in.value = 0x80 | level          # valid low until the next bit
        await tick(90)

    for level in data_levels:
        await pulse(level)
    await tick(120)

    packed = bytes(
        sum(b << k for k, b in enumerate(bits[i:i + 8]))
        for i in range(0, len(data) * 8, 8)
    )
    assert len(bits) == len(data) * 8, f"{len(bits)} data bits, expected {len(data) * 8}"
    assert packed == data, f"decoded {packed.hex()} != {data.hex()}"
    assert (int(dut.uo_out.value) >> 2) & 0x01 == 0, "clean stream raised a violation"

    # Seven held levels after six ones is seven ones with no stuffed zero, which
    # the receiver must report rather than resynchronise on.
    for level in tail:
        await pulse(level)
    await tick(120)
    err = (int(dut.uo_out.value) >> 2) & 0x01
    assert err == 1, "stuffing violation was not flagged"


@cocotb.test()
async def test_usb_data_packet(dut):
    """A dithered differential packet decodes, holds the LS rate, and ends in SE0."""
    await reset_dut(dut)
    image = load_source("usb_data_tx.s")
    await load_image(dut, image)

    # One line state per bit strobe. uio[0] is D- and uio[1] is D+, so J (D- high)
    # is the encoded level 1 and K (D+ high) is level 0. Sampling the pair instead
    # of one pin is what makes SE0 (both low) observable at all.
    levels: list[int] = []
    strobe_cycles: list[int] = []
    se0_seen = False
    prev = 0
    for cycle in range(9000):
        await RisingEdge(dut.clk)
        uo = int(dut.uo_out.value)
        pair = int(dut.uio_out.value) & 0x03
        if uo == 0x01 and prev != 0x01:
            assert int(dut.uio_oe.value) & 0x03 == 0x03, "a bit time left a line undriven"
            assert pair in (0b01, 0b10), f"state {pair:02b} is neither J nor K"
            levels.append(1 if pair == 0b01 else 0)
            strobe_cycles.append(cycle)
        elif levels and uo == 0x00 and pair == 0b00:
            se0_seen = True
        prev = uo
        if uo == 0xAA:
            break
    else:
        raise AssertionError("the packet never reached its sentinel")

    payload = bytes([0x11, 0x22])
    expected_bytes = [0x80, 0xC3] + list(payload) + list(crc16_ref(payload).to_bytes(2, "little"))
    expected_levels = nrzi_encode_ref(bytes(expected_bytes))
    assert levels == expected_levels, f"levels {levels} != {expected_levels}"

    bits = nrzi_decode_ref(levels)
    assert len(bits) % 8 == 0, f"{len(bits)} bits is not a whole number of bytes"
    got = [sum(bits[i * 8 + k] << k for k in range(8)) for i in range(len(bits) // 8)]
    assert got == expected_bytes, f"packet {[hex(x) for x in got]} != {[hex(x) for x in expected_bytes]}"

    # Dither and byte-boundary absorption together decide the wire rate. Every bit
    # time has to be 21 or 22 clocks, both must occur, and the packet average has to
    # sit inside the +-1.5% low-speed tolerance. A fixed 21 clocks is 1.524 Mbit/s.
    gaps = [b - a for a, b in zip(strobe_cycles, strobe_cycles[1:])]
    assert set(gaps) <= {21, 22}, f"bit times {sorted(set(gaps))} are not 21/22"
    assert 21 in gaps and 22 in gaps, f"no dither: {sorted(set(gaps))}"
    mean_clocks = sum(gaps) / len(gaps)
    bit_rate = 32_000_000 / mean_clocks
    assert abs(mean_clocks - 21.3333) / 21.3333 < 0.01, f"mean bit time {mean_clocks:.3f} clocks"
    assert abs(bit_rate - 1_500_000) / 1_500_000 < 0.015, f"bit rate {bit_rate:.0f} outside 1.5%"

    # End of packet: SE0 after the CRC, then the bus returns to J.
    assert se0_seen, "no SE0 was driven after the last bit"
    assert int(dut.uio_out.value) & 0x03 == 0b01, "the bus did not return to J"


@cocotb.test()
async def test_capture_replay(dut):
    """Capture a waveform, reprogram through the loader and compare pin timing."""
    await reset_dut(dut)
    await load_image(dut, load_source("capture_export.s"))
    await wait_for_uo(dut, 0xA5)
    dut.ui_in.value = 0x90  # Trigger on bit 4, loader CS stays high.
    await ClockCycles(dut.clk, 8)
    edges = [(0, 1), (1, 7), (258, 3), (675, 9), (684, 0)]
    previous = 0
    for tick, value in edges:
        if tick > previous:
            await ClockCycles(dut.clk, tick - previous)
        dut.ui_in.value = 0x90 | value
        previous = tick
    await ClockCycles(dut.clk, 8)
    dut.ui_in.value = 0x80

    raw = bytearray()
    last = 0
    for _ in range(800):
        await RisingEdge(dut.clk)
        strobe = int(dut.uio_out.value) & int(dut.uio_oe.value) & 1
        if strobe and not last:
            raw.append(int(dut.uo_out.value))
        last = strobe
    assert raw and raw[0] == len(edges) + 1, raw
    await load_image(dut, assemble(replay_source(raw)), settle=0)
    observed = []
    last = 0
    for tick in range(740):
        await RisingEdge(dut.clk)
        value = int(dut.uo_out.value)
        if value != last:
            if not observed:
                origin = tick
            observed.append((tick - origin, value))
            last = value
    assert observed == edges


@cocotb.test()
async def test_capture_timestamp_span(dut):
    """A gap longer than 256 clocks keeps its true length in the timestamp."""
    await reset_dut(dut)
    image = load_source("capture_span.s")
    await load_image(dut, image)

    await ClockCycles(dut.clk, 5)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x00)
    await ClockCycles(dut.clk, 20)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x04)   # first edge
    await ClockCycles(dut.clk, 300)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x00)   # second edge, 300 clocks later

    seen = await collect_uo_changes(dut, 0xAA, limit=8000)
    assert len(seen) == 5, f"capture span outputs {[hex(x) for x in seen]}"
    ts1 = seen[0] | (seen[1] << 8)
    ts2 = seen[2] | (seen[3] << 8)
    span = (ts2 - ts1) & 0xFFFF
    assert span > 256, f"span {span} fits in eight bits, so the test proves nothing"
    assert 290 <= span <= 310, f"timestamp span {span}, expected about 300"
    assert seen[4] == 0xAA


@cocotb.test()
async def test_capture(dut):
    await reset_dut(dut)
    image = load_source("capture_demo.s")
    await load_image(dut, image)

    # The program enables capture, then waits 40 cycles. Toggle two ui bits
    # three times inside that window. CS_N stays high, so the loader is idle.
    await ClockCycles(dut.clk, 5)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x01)
    await ClockCycles(dut.clk, 5)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x03)
    await ClockCycles(dut.clk, 5)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x02)

    seen = await collect_uo_changes(dut, 0xAA, limit=5000)
    assert len(seen) == 5, f"capture outputs {[hex(x) for x in seen]}"
    assert seen[0] == 0x03, f"capture count 0x{seen[0]:02X}, expected 3"
    assert seen[1] == 0x81, f"capture ui 0x{seen[1]:02X}, expected 0x81"
    assert seen[2] == 0x0C, f"capture uio 0x{seen[2]:02X}, expected 0x0C"
    assert 0 < seen[3] < 80, f"capture timestamp {seen[3]} out of range"
    assert seen[4] == 0xAA


async def spi_master_send_ui(dut, value: int, mode: int = 0) -> None:
    """Bit-bang an SPI byte on ui[0]=CS, ui[1]=MOSI, ui[2]=SCK.

    MOSI is held stable across both edges of every bit, which is valid for all
    four modes: CPOL selects the idle SCK level, and CPHA selects which of the
    two edges the target's firmware samples. The waveform is therefore the same
    for every mode; only the target image changes.
    """
    idle = 0x04 if mode & 2 else 0x00  # CPOL
    # Present the idle clock level before selecting the target: a CPOL=1 image
    # starts by waiting for the first falling edge, so it must not see CS go
    # low while SCK is still at the level the loader left behind.
    dut.ui_in.value = ui_word(1, 0, 0, low=idle | 0x01)  # CS high, SCK idle
    await ClockCycles(dut.clk, 8)
    dut.ui_in.value = ui_word(1, 0, 0, low=idle)  # CS low
    await ClockCycles(dut.clk, 8)
    for i in range(7, -1, -1):
        bit = (value >> i) & 1
        dut.ui_in.value = ui_word(1, 0, 0, low=idle | (bit << 1))  # MOSI
        await ClockCycles(dut.clk, 8)
        dut.ui_in.value = ui_word(1, 0, 0, low=(idle ^ 0x04) | (bit << 1))
        await ClockCycles(dut.clk, 10)
        dut.ui_in.value = ui_word(1, 0, 0, low=idle | (bit << 1))
        await ClockCycles(dut.clk, 24)
    dut.ui_in.value = ui_word(1, 0, 0, low=idle | 0x01)  # CS high
    await ClockCycles(dut.clk, 8)


@cocotb.test()
async def test_spi_target(dut):
    await reset_dut(dut)
    image = load_source("spi_target.s")
    await load_image(dut, image)
    await spi_master_send_ui(dut, 0xA5)
    await wait_for_uo(dut, 0xA5, limit=5000)
    assert int(dut.uo_out.value) == 0xA5


@cocotb.test()
async def test_spi_target_modes(dut):
    """Modes 1-3: same shift path, different idle level and sampling edge."""
    await reset_dut(dut)
    for mode, name in ((1, "spi_target_mode1.s"),
                       (2, "spi_target_mode2.s"),
                       (3, "spi_target_mode3.s")):
        dut._log.info(f"SPI target mode {mode}")
        await load_image(dut, load_source(name))
        # Deselect and present the mode's idle clock before letting the image
        # run: the loader leaves CS low, and a CPOL=1 image would otherwise
        # start on that stale low SCK and shift one bit out of alignment. Then
        # let the leading OUT UO,0 retire so a stale 0xA5 cannot satisfy the
        # wait before this run starts.
        idle = 0x04 if mode & 2 else 0x00
        dut.ui_in.value = ui_word(1, 0, 0, low=idle | 0x01)  # CS high, SCK idle
        await ClockCycles(dut.clk, 50)
        assert int(dut.uo_out.value) != 0xA5
        await spi_master_send_ui(dut, 0xA5, mode=mode)
        await wait_for_uo(dut, 0xA5, limit=5000)
        assert int(dut.uo_out.value) == 0xA5, f"mode {mode} decoded the wrong byte"


@cocotb.test()
async def test_i2c_master(dut):
    await reset_dut(dut)
    image = load_source("i2c_master.s")
    target = cocotb.start_soon(i2c_target_model(dut))
    await load_image(dut, image)
    await wait_for_uo(dut, 0x5A, limit=50000)
    await target


async def i2c_scl_periods(dut, cycles: int = 2400) -> list[int]:
    """Return the clock counts between consecutive SCL rising edges."""
    periods: list[int] = []
    last_scl = 1
    last_rise = None
    for cycle in range(cycles):
        await RisingEdge(dut.clk)
        scl = (int(dut.uio_in.value) >> 2) & 1
        if scl and not last_scl:
            if last_rise is not None:
                periods.append(cycle - last_rise)
            last_rise = cycle
        last_scl = scl
    return periods


@cocotb.test()
async def test_i2c_master_400k(dut):
    """400 kHz variant: verify the exchange and the SCL bit period."""
    await reset_dut(dut)
    image = load_source("i2c_master_400k.s")
    target = cocotb.start_soon(i2c_target_model(dut))
    await load_image(dut, image)
    monitor = cocotb.start_soon(i2c_scl_periods(dut, 2400))
    await wait_for_uo(dut, 0x5A, limit=20000)
    periods = await monitor
    await target

    # At 32 MHz, 400 kHz is 80 clocks per SCL period. The firmware targets
    # 83; allow 80-84 for the instruction path and the ACK stretch.
    bit_periods = [p for p in periods if 76 <= p <= 86]
    assert len(bit_periods) >= 8, f"too few SCL periods: {periods}"
    assert all(80 <= p <= 84 for p in bit_periods), (
        f"SCL periods outside the 400 kHz window: {periods}"
    )


async def i2c_controller_exchange(dut, scl_half: int, *, exact: bool) -> tuple[bool, bool]:
    """Write 0x42 to address 0x28 and check the actual SCL pin in timed cases.

    Keep the original variable-low-time waveforms as additional stress cases.
    For a fixed period, data setup consumes the last quarter of the low phase.
    """
    monitor = None
    if exact:
        monitor = cocotb.start_soon(i2c_scl_periods(dut, cycles=44 * scl_half))
    dut.sda_pull.value = 0

    def sda() -> int:
        return (int(dut.uio_in.value) >> 3) & 1

    async def wait(n: int) -> None:
        await ClockCycles(dut.clk, n)

    quarter = max(1, scl_half // 2)

    low_hold = scl_half - quarter if exact else scl_half

    def drive_scl(low: bool) -> None:
        dut.scl_drive_low.value = 1 if low else 0

    def drive_sda(low: bool) -> None:
        dut.sda_drive_low.value = 1 if low else 0

    # Idle high.
    drive_scl(False)
    drive_sda(False)
    await wait(scl_half + quarter)

    # START.
    drive_sda(True)
    await wait(scl_half)
    drive_scl(True)
    await wait(low_hold)

    async def send_bit(bit: int) -> None:
        drive_sda(bit == 0)
        await wait(quarter)
        drive_scl(False)   # release SCL high
        await wait(scl_half)
        drive_scl(True)    # pull SCL low
        await wait(low_hold)

    async def read_ack() -> bool:
        drive_sda(False)   # release SDA so the target can ACK
        await wait(quarter)
        drive_scl(False)   # ACK clock high
        await wait(scl_half)
        ack = sda() == 0
        drive_scl(True)
        await wait(low_hold)
        drive_sda(False)
        if not exact:
            await wait(quarter)
        return ack

    async def send_byte(value: int) -> bool:
        for i in range(7, -1, -1):
            await send_bit((value >> i) & 1)
        return await read_ack()

    ack_addr = await send_byte(0x50)
    ack_data = await send_byte(0x42)

    # STOP. The last rising edge follows the same low phase as a data bit.
    drive_sda(True)
    await wait(quarter if exact else scl_half)
    drive_scl(False)
    await wait(scl_half)
    drive_sda(False)
    await wait(scl_half + quarter)
    if monitor is not None:
        periods = await monitor
        # Two bytes, two ACKs and the SCL rise before STOP give 18 intervals.
        assert periods == [2 * scl_half] * 18, f"Unexpected SCL intervals: {periods}"
    return ack_addr, ack_data


@cocotb.test()
async def test_i2c_target(dut):
    for half, exact in ((20, False), (160, True)):
        await reset_dut(dut, start_clock=not exact)
        image = load_source("i2c_target.s")
        await load_image(dut, image)
        ack_addr, ack_data = await i2c_controller_exchange(dut, half, exact=exact)
        assert ack_addr, "target did not ACK its address"
        assert ack_data, "target did not ACK the data byte"
        for _ in range(1000):
            await RisingEdge(dut.clk)
            if int(dut.uo_out.value) & 0x80:
                break
        else:
            raise AssertionError("target never set the done flag")
        assert (int(dut.uo_out.value) & 0x7F) == 0x42, f"target received 0x{int(dut.uo_out.value) & 0x7F:02X}"


@cocotb.test()
async def test_i2c_target_400k(dut):
    """Same target firmware with an 80-clock SCL period (400 kHz at 32 MHz)."""
    for half, exact in ((40, False), (40, True)):
        await reset_dut(dut, start_clock=not exact)
        image = load_source("i2c_target.s")
        await load_image(dut, image)
        ack_addr, ack_data = await i2c_controller_exchange(dut, half, exact=exact)
        assert ack_addr, "400 kHz target did not ACK its address"
        assert ack_data, "400 kHz target did not ACK the data byte"
        for _ in range(2000):
            await RisingEdge(dut.clk)
            if int(dut.uo_out.value) & 0x80:
                break
        else:
            raise AssertionError("400 kHz target never set the done flag")
        assert (int(dut.uo_out.value) & 0x7F) == 0x42, (
            f"400 kHz target received 0x{int(dut.uo_out.value) & 0x7F:02X}"
        )


def random_instruction(rng) -> int:
    """Generate one safe instruction for RTL/ISS co-simulation."""
    kind = rng.randrange(12)
    if kind < 4:
        return isa.encode(isa.OP_ALU, rng.randrange(8), rng.randrange(256))
    if kind == 4:
        return isa.encode(isa.OP_ALUX, rng.randrange(8), 0)
    if kind == 5:
        return isa.encode(isa.OP_ALUY, rng.randrange(8), 0)
    if kind == 6:
        return isa.encode(isa.OP_SHIFT, rng.randrange(8), 0)
    if kind == 7:
        sub = rng.randrange(8)
        imm = rng.randrange(6) if sub == 7 else rng.randrange(256)
        return isa.encode(isa.OP_LOAD, sub, imm)
    if kind == 8:
        # UO only: avoid changing the testbench bus model.
        sub = rng.choice([0, 4, 5, 6])
        return isa.encode(isa.OP_IO, sub, rng.randrange(256))
    if kind == 9:
        sub = rng.randrange(8)
        return isa.encode(isa.OP_BRANCH, sub, rng.randrange(256))
    if kind == 10:
        # WAIT or the UO-only BIT operations. Do not touch UIO here: the
        # testbench bus model would change uio_in and the ISS would need a
        # bus model too.
        which = rng.randrange(4)
        if which == 0:
            return isa.encode(isa.OP_TIME, 0, rng.randrange(9))
        return isa.encode(isa.OP_BIT, which - 1, rng.randrange(256))
    if kind == 11:
        which = rng.randrange(3)
        if which == 0:
            return isa.encode(isa.OP_MISC, rng.randrange(8), 0)
        if which == 1:
            return isa.encode(isa.OP_TIMER, rng.choice([0, 1, 2, 7]), 0)
        return isa.encode(isa.OP_CAP, rng.randrange(7), 0)
    return isa.encode(isa.OP_MISC, 0, 0)


def core_matches_iss(core, iss) -> tuple[bool, str]:
    pairs = [
        ("pc", int(core.pc.value), iss.pc),
        ("a", int(core.a.value), iss.a),
        ("x", int(core.x.value), iss.x),
        ("y", int(core.y.value), iss.y),
        ("z", int(core.z.value), iss.z),
        ("c", int(core.c.value), iss.c),
        ("n", int(core.n.value), iss.n),
        ("sp", int(core.sp.value), iss.sp),
        ("uo", int(core.uo_r.value), iss.uo),
        ("uio", int(core.uio_r.value), iss.uio),
        ("uio_oe", int(core.uio_oe_r.value), iss.uio_oe),
        ("uio_od", int(core.uio_od_r.value), iss.uio_od),
        ("timer", int(core.timer.value), iss.timer),
        ("wait", int(core.wait_active.value), int(iss.wait_active)),
        ("halt", int(core.halt.value), int(iss.halt)),
        ("cap_count", int(core.u_capture.count.value), iss.cap_count),
        ("cap_mode", int(core.u_capture.cap_mode.value), iss.cap_mode),
        ("qual_mask", int(core.u_capture.qual_mask.value), iss.cap_qual_mask),
        ("qual_val", int(core.u_capture.qual_val.value), iss.cap_qual_val),
        ("cap_fired", int(core.u_capture.fired.value), iss.cap_fired),
    ]
    pairs.extend([
        ("visible_uo", int(core.uo_out.value), iss.visible_uo),
        ("pin_limit", int(core.pin_limit.value), iss.pin_limit),
        ("timed_out", int(core.timed_out.value), iss.timed_out),
        ("event_status", int(core.event_status.value), iss.event_bits),
        ("drive_value", int(core.drive_value.value), iss.drive_value),
    ])
    for field in ("trig_mode", "streak", "cursor", "event_index", "play_ptr",
                  "mask", "fault_mask", "fault_index", "prev_match", "source_hi"):
        pairs.append((field, int(getattr(core.u_capture, field).value), getattr(iss, field)))
    for name, rtl, model in pairs:
        if rtl != model:
            return False, f"{name}: RTL={rtl} ISS={model}"
    return True, ""


@cocotb.test()
async def test_scheduled_fault(dut):
    """The overlay preserves CPU-owned bits, flips one symbol and runs at HALT."""
    await reset_dut(dut)
    await load_image(dut, load_source("event_fault.s"))
    await wait_for_uo(dut, 0x81, limit=60)
    for tick in range(1, 18):
        await RisingEdge(dut.clk)
        assert int(dut.uo_out.value) == (0x46 if tick < 12 else 0x43), tick


@cocotb.test()
async def test_autonomous_replay(dut):
    """Reproduce adjacent and widely spaced transitions without a second upload."""
    await reset_dut(dut)
    await load_image(dut, load_source("autonomous_replay.s"))
    await wait_for_uo(dut, 0xA5, limit=60)
    dut.ui_in.value = 0x90
    await ClockCycles(dut.clk, 8)
    trace = [(0, 0x11), (1, 0x17), (258, 0x13), (675, 0x19), (684, 0)]
    last = 0
    for tick, value in trace:
        if tick > last:
            await ClockCycles(dut.clk, tick - last)
        dut.ui_in.value = 0x80 | value
        last = tick
    await wait_for_uo(dut, 0x11, limit=40)
    expected = dict(trace)
    value = expected[0]
    for tick in range(1, 700):
        await RisingEdge(dut.clk)
        value = expected.get(tick, value)
        assert int(dut.uo_out.value) == value, tick

    # Exercise all 32 slots at one event per clock. The last slot must
    # terminate playback even as the five-bit event index wraps to zero.
    schedule = "\n".join(f"LDI Y, {i}\nEV_PUSH {i + 1}" for i in range(32))
    await load_image(dut, assemble(schedule + "\nEV_PLAY 0\nHALT"))
    await wait_for_uo(dut, 1, limit=90)
    for tick in range(1, 36):
        await RisingEdge(dut.clk)
        assert int(dut.uo_out.value) == min(tick + 1, 32), tick


@cocotb.test()
async def test_trigger_timeout(dut):
    """Reject a two-clock glitch and distinguish a missing edge from a late reply."""
    await reset_dut(dut)
    for response_delay in (None, 15, 63):
        dut.ui_in.value = 0x80
        await load_image(dut, load_source("pin_guard.s"))
        await wait_for_uo(dut, 0xA5, limit=50)
        dut.ui_in.value = 0x81
        await ClockCycles(dut.clk, 2)
        dut.ui_in.value = 0x80
        await ClockCycles(dut.clk, 20)
        assert int(dut.uo_out.value) == 0xA5
        dut.ui_in.value = 0x81
        await wait_for_uo(dut, 0x55, limit=20)
        if response_delay is not None:
            # Driving after 63 clocks places the edge on sample 64.
            await ClockCycles(dut.clk, response_delay)
            dut.ui_in.value = 0x83
            await wait_for_uo(dut, 0xC3, limit=12)
        else:
            for tick in range(1, 70):
                await RisingEdge(dut.clk)
                assert int(dut.uo_out.value) == (0x55 if tick < 69 else 0xE1), tick

    # Arm while UI0 matches zero. Leaving the match fires the exit trigger.
    await load_image(dut, assemble("""
        LDI A, 1
        QUAL_MASK 0
        TRIG_MODE 2
        CAP_EN 5
    poll:
        QUAL_STAT
        OUT UO, A
        JMP poll
    """))
    await wait_for_uo(dut, 1, limit=30)
    await ClockCycles(dut.clk, 6)
    assert int(dut.uo_out.value) == 1
    dut.ui_in.value = 0x81
    await wait_for_uo(dut, 2, limit=8)


@cocotb.test()
async def test_replay_conflict_and_release(dut):
    """The clocked overlay protects its table, releases the port and can replay again."""
    await reset_dut(dut)
    image = assemble("""
        LDI A, 0x32
        EV_PUSH 0x11
        LDI A, 0x53
        LDI Y, 8
        EV_PUSH 0x22
        OUT UO, 0x77
        EV_PLAY 1
        CAP_POP
        EV_PUSH 0xFF
        EV_STAT
        OUT UO, A
        WAIT 8
        EV_STOP
        CAP_STATUS
        OUT UO, A
        EV_PLAY 0
        HALT
    """)
    await load_image(dut, image)
    seen = await collect_uo_changes(dut, 0x22, limit=65)
    assert seen == [0x77, 0x32, 0x53, 0x13, 2, 0x11, 0x22], seen


@cocotb.test(skip=GATE_LEVEL)
async def test_event_cosim(dut):
    """Compare a wrapped event schedule, persistent faults and timeouts cycle by cycle."""
    await reset_dut(dut)
    image = assemble("""
        EV_PLAY 0
        EV_STAT
        EV_STOP
        LDI X, 255
        LDI Y, 255
        EV_PUSH 1
        LDI X, 0
        LDI Y, 0
        EV_PUSH 2
        LDI Y, 14
        EV_PUSH 3
        LDI X, 1
        EV_MASK 15
        EV_FAULT 4
        EV_PLAY 0
        CAP_EN 1
        PIN_LIMIT 3
        WAIT_PIN0 UIO, 4
        EV_STAT
        OUT UO, A
        WAIT_EDGE UI, 2
        WAIT 8
        EV_STOP
        EV_PLAY 0
        HALT
    """)
    await load_image(dut, image, settle=0)
    core = dut.user_project.u_core
    iss = ProteusISS(image.program, image.data)
    for _ in range(16):
        await RisingEdge(dut.clk)
        if int(core.pc.value) != 0:
            break
    else:
        raise AssertionError("event program never started")
    for tick in range(60):
        iss.step(ui=0x80, uio=0x0C)
        ok, why = core_matches_iss(core, iss)
        assert ok, f"event cycle {tick}: {why}"
        await RisingEdge(dut.clk)
    assert iss.halt and iss.injected and iss.timed_out and not iss.playing


@cocotb.test(skip=GATE_LEVEL)
async def test_timer_cosim(dut):
    """Directed timer program, compared to the ISS every enabled clock.

    RTL-only: reads core registers, which a flattened gate-level netlist does
    not preserve.
    """
    src = """
        TMR_CLR
        TMR_LO
        OUT UO, A
        TMR_HI
        OUT UO, A
        WAIT 20
        TMR_LO
        OUT UO, A
        TMR_HI
        OUT UO, A
        WAIT 255
        WAIT 20
        TMR_LO
        OUT UO, A
        TMR_HI
        OUT UO, A
        HALT
    """
    image = assemble(src)
    await reset_dut(dut)
    await load_image(dut, image, verify=False, settle=0)

    core = dut.user_project.u_core
    iss = ProteusISS(image.program, image.data)

    aligned = False
    for _ in range(16):
        await RisingEdge(dut.clk)
        if int(core.pc.value) != 0:
            iss.step(ui=0x80, uio=0x0C)
            ok, why = core_matches_iss(core, iss)
            assert ok, f"timer alignment mismatch: {why}"
            aligned = True
            break
    assert aligned, "core never started the timer program"

    for cycle in range(400):
        await RisingEdge(dut.clk)
        iss.step(ui=0x80, uio=0x0C)
        ok, why = core_matches_iss(core, iss)
        assert ok, f"timer mismatch at cycle {cycle}: {why}"

    assert iss.timer >= 270, f"timer only reached {iss.timer}"


@cocotb.test(skip=GATE_LEVEL)
async def test_opcode_sweep(dut):
    """Run every opcode/subop encoding and compare RTL to the ISS.

    RTL-only: the comparison reads architectural registers inside the core.
    """
    nop = isa.encode(isa.OP_MISC, 0, 0)
    for op in range(17):
        for sub in range(8):
            image = Image()
            # Prime data[5] with a nonzero byte to exercise the direct LD
            # data path independently of the reset value.
            image.program = {
                0: nop,
                1: isa.encode(isa.OP_LOAD, 0, 0xA5),
                2: isa.encode(isa.OP_LOAD, 1, 0x3C),
                3: isa.encode(isa.OP_LOAD, 2, 0x81),
                4: isa.encode(isa.OP_LOAD, 6, 0x05),   # ST (5),A
                5: isa.encode(op, sub, 0x05),
                6: isa.encode(isa.OP_TIME, 7, 0),  # HALT
            }
            image.max_program = 7
            image.max_data = 0

            # Cocotb keeps background tasks alive until the test ends.
            # Reset for every case, but use one clock for the entire sweep.
            await reset_dut(dut, start_clock=(op == 0 and sub == 0))
            await load_image(dut, image, verify=False, settle=0)

            core = dut.user_project.u_core
            iss = ProteusISS(image.program, image.data)
            aligned = False
            for _ in range(16):
                await RisingEdge(dut.clk)
                if int(core.pc.value) != 0:
                    iss.step(ui=0x80, uio=0x0C)
                    ok, why = core_matches_iss(core, iss)
                    assert ok, f"opcode {op}/{sub} alignment: {why}"
                    aligned = True
                    break
            assert aligned, f"opcode {op}/{sub} never started"

            for cycle in range(30):
                await RisingEdge(dut.clk)
                iss.step(ui=0x80, uio=0x0C)
                ok, why = core_matches_iss(core, iss)
                if not ok:
                    dut._log.error(
                        "opcode op=%d sub=%d instr=0x%04X cycle=%d: %s",
                        op, sub, isa.encode(op, sub, 0x05), cycle, why,
                    )
                    assert False, f"opcode {op}/{sub}: {why}"


@cocotb.test(skip=GATE_LEVEL)
async def test_random_cosim(dut):
    """Randomized lock-step comparison against the Python ISS.

    RTL-only: the comparison reads architectural registers inside the core.
    """
    import random

    rng = random.Random(0xC0DE)
    image = Image()
    image.program = {i: isa.encode(isa.OP_MISC, 0, 0) for i in range(256)}
    for i in range(1, 49):
        image.program[i] = random_instruction(rng)
    image.data = {i: 0 for i in range(128)}
    image.max_program = 256
    image.max_data = 128

    await reset_dut(dut)
    await load_image(dut, image, verify=False, settle=0)

    core = dut.user_project.u_core
    iss = ProteusISS(image.program, image.data)

    # Align on the first executed instruction (address 0 is a NOP, so PC=1).
    aligned = False
    for _ in range(32):
        await RisingEdge(dut.clk)
        if int(core.pc.value) != 0:
            iss.step(ui=0x80, uio=0x0C)
            ok, why = core_matches_iss(core, iss)
            assert ok, f"co-sim alignment mismatch: {why}"
            aligned = True
            break
    assert aligned, "core never started"

    for cycle in range(1000):
        prev_pc = iss.pc
        prev_instr = iss.prog[prev_pc]
        await RisingEdge(dut.clk)
        iss.step(ui=0x80, uio=0x0C)
        ok, why = core_matches_iss(core, iss)
        if not ok:
            dut._log.error(
                "mismatch cycle %d after pc=0x%02X instr=0x%04X (%s): %s",
                cycle, prev_pc, prev_instr,
                isa.disassemble(prev_instr, prev_pc).text, why,
            )
            assert False, f"co-sim mismatch at cycle {cycle}: {why}"


@cocotb.test()
async def test_pin_wait(dut):
    await reset_dut(dut)
    src = """
        OUT UO, 0x01
        WAIT_PIN1 UI, 0x01
        OUT UO, 0x02
        WAIT_PIN0 UI, 0x01
        OUT UO, 0x04
        HALT
    """
    image = assemble(src)
    await load_image(dut, image, verify=False)

    await wait_for_uo(dut, 0x01)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x01)
    await wait_for_uo(dut, 0x02)
    dut.ui_in.value = ui_word(1, 0, 0, low=0x00)
    await wait_for_uo(dut, 0x04)


# ---------------------------------------------------------------------------
# JTAG
# ---------------------------------------------------------------------------

JTAG_TCK = 0x01
JTAG_TMS = 0x02
JTAG_TDI = 0x04
JTAG_TDO = 0x10

# IEEE 1149.1 TAP state transitions, keyed by (state, TMS).
JTAG_NEXT = {
    ("TLR", 0): "RTI", ("TLR", 1): "TLR",
    ("RTI", 0): "RTI", ("RTI", 1): "SELECT_DR",
    ("SELECT_DR", 0): "CAPTURE_DR", ("SELECT_DR", 1): "SELECT_IR",
    ("CAPTURE_DR", 0): "SHIFT_DR", ("CAPTURE_DR", 1): "EXIT1_DR",
    ("SHIFT_DR", 0): "SHIFT_DR", ("SHIFT_DR", 1): "EXIT1_DR",
    ("EXIT1_DR", 0): "PAUSE_DR", ("EXIT1_DR", 1): "UPDATE_DR",
    ("PAUSE_DR", 0): "PAUSE_DR", ("PAUSE_DR", 1): "EXIT2_DR",
    ("EXIT2_DR", 0): "SHIFT_DR", ("EXIT2_DR", 1): "UPDATE_DR",
    ("UPDATE_DR", 0): "RTI", ("UPDATE_DR", 1): "SELECT_DR",
    ("SELECT_IR", 0): "CAPTURE_IR", ("SELECT_IR", 1): "TLR",
    ("CAPTURE_IR", 0): "SHIFT_IR", ("CAPTURE_IR", 1): "EXIT1_IR",
    ("SHIFT_IR", 0): "SHIFT_IR", ("SHIFT_IR", 1): "EXIT1_IR",
    ("EXIT1_IR", 0): "PAUSE_IR", ("EXIT1_IR", 1): "UPDATE_IR",
    ("PAUSE_IR", 0): "PAUSE_IR", ("PAUSE_IR", 1): "EXIT2_IR",
    ("EXIT2_IR", 0): "SHIFT_IR", ("EXIT2_IR", 1): "UPDATE_IR",
    ("UPDATE_IR", 0): "RTI", ("UPDATE_IR", 1): "SELECT_DR",
}


class JtagTapModel:
    """Minimal 1149.1 target: TAP FSM, default IDCODE, 32-bit DR."""

    def __init__(self, dut, idcode: int = 0x1A5A5A5D) -> None:
        self.dut = dut
        self.idcode = idcode
        self.state = "TLR"
        self.ir = 0x01          # IEEE default out of Test-Logic-Reset
        self.dr_capture = 0
        self.shift = 0
        self.width = 0
        self.tdo = 0
        self.prev_tck = 0
        self.rises = 0
        self.shifts = 0

    def on_rising(self, tms: int, tdi: int) -> None:
        self.rises += 1
        pre = self.state
        nxt = JTAG_NEXT[(pre, tms)]

        if pre == "CAPTURE_DR" and nxt == "SHIFT_DR":
            self.dr_capture = self.idcode if self.ir == 0x01 else 0
            self.shift = self.dr_capture
            self.width = 32
            self.tdo = self.shift & 1
        elif pre == "CAPTURE_IR" and nxt == "SHIFT_IR":
            self.shift = 0b01
            self.width = 4
            self.tdo = self.shift & 1
        elif pre in ("SHIFT_DR", "SHIFT_IR"):
            mask = (1 << self.width) - 1
            self.shift = ((self.shift >> 1) | (tdi << (self.width - 1))) & mask
            self.shifts += 1
            self.tdo = self.shift & 1

        if nxt != pre:
            self.dut._log.info("TAP %s -> %s (tms=%d tdi=%d)", pre, nxt, tms, tdi)
        self.state = nxt
        # Drive TDO as soon as the bit is known. The firmware samples it during
        # the low phase, so presenting it at the rising edge gives a full cycle
        # of setup and avoids a same-edge race with the IN instruction.
        self.drive_tdo()

    def drive_tdo(self) -> None:
        # TDO lives on ui_in[4]; the loader pins stay idle (CS_N high).
        self.dut.ui_in.value = ui_word(1, 0, 0, low=(self.tdo & 1) << 4)


async def run_jtag_tap(dut, tap: JtagTapModel, done) -> None:
    while not done[0]:
        await RisingEdge(dut.clk)
        uio = int(dut.uio_out.value)
        tck = uio & 1
        if tck and not tap.prev_tck:
            tap.on_rising((uio >> 1) & 1, (uio >> 2) & 1)
        tap.prev_tck = tck


@cocotb.test()
async def test_jtag_idcode(dut):
    """Firmware walks a TAP to Shift-DR and checks a 32-bit IDCODE."""
    await reset_dut(dut)
    image = load_source("jtag_idcode.s")
    await load_image(dut, image)

    tap = JtagTapModel(dut)
    done = [False]
    runner = cocotb.start_soon(run_jtag_tap(dut, tap, done))

    marker = None
    try:
        for _ in range(40000):
            await RisingEdge(dut.clk)
            value = int(dut.uo_out.value)
            if value in (0xC3, 0xE7):
                marker = value
                break
    finally:
        done[0] = True
        runner.cancel()

    dut._log.info(
        "JTAG marker=%s state=%s rises=%d shifts=%d ir=%d dr=%08x",
        marker, tap.state, tap.rises, tap.shifts, tap.ir, tap.dr_capture,
    )
    assert tap.state == "RTI", (
        f"scan ended in {tap.state}; Exit1-DR -> Update-DR -> RTI was expected")
    assert tap.ir == 0x01, f"IR was {tap.ir:#x}, expected IDCODE"
    assert tap.dr_capture == 0x1A5A5A5D, (
        f"TAP captured DR {tap.dr_capture:#010x}")
    assert tap.shifts == 31, (
        f"expected 31 shift clocks after the entry edge, saw {tap.shifts}")
    assert marker == 0xC3, f"firmware reported {marker and hex(marker)}"
