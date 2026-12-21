# SPDX-FileCopyrightText: 2026 Toshal Kumbhar
# SPDX-License-Identifier: MIT
"""Unit tests for the Proteus-1 ISA, assembler, disassembler, and ISS."""

from __future__ import annotations

import importlib.util
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import proteus_isa as isa
from proteus_asm import AsmError, assemble, to_intel_hex
from proteus_iss import ProteusISS
from proteus_replay import replay_source


def test_encode_decode_roundtrip():
    for op in range(17):
        for sub in range(8):
            word = isa.encode(op, sub, 0xA5)
            assert isa.decode(word) == (op, sub, 0xA5)
            d = isa.disassemble(word, 0x12)
            assert d.text
            assert d.text.startswith("12: ")


def test_event_isa_and_wait_deadlines():
    for sub, name in enumerate(isa.EVENT_NAMES):
        line = name if sub in (2, 5) else f"{name} 0xA5"
        word = assemble(line).program[0]
        assert word >> 8 == 0x80 + sub
        assert isa.disassemble(word).text == line
    for bad in ("PIN_LIMIT 256", "EV_STOP 1", "EV_FAULT", "TRIG_MODE -1"):
        with pytest.raises(AsmError):
            assemble(bad)
    for wait in ("WAIT_EDGE UI, 1", "WAIT_PIN1 UI, 1"):
        for success in (False, True):
            cpu = ProteusISS(assemble(f"PIN_LIMIT 2\n{wait}\nEV_STAT\nHALT").program)
            cpu.run(3)
            assert cpu.wait_active
            cpu.step(ui=int(success))
            assert not cpu.wait_active
            cpu.step()
            assert cpu.a == (0 if success else 4)


def test_event_capacity_and_non_destructive_replay():
    src = ["EV_PLAY 0", "EV_STAT", "EV_STOP"]
    for i in range(32):
        src.extend([f"LDI Y, {i}", f"EV_PUSH {i}"])
    src.extend(["EV_PUSH 99", "EV_STAT", "EV_PLAY 0", "CAP_POP", "HALT"])
    cpu = ProteusISS(assemble("\n".join(src)).program)
    cpu.run(2)
    assert cpu.a == 16
    cpu.run(65)
    assert cpu.cap_count == 32
    cpu.run(2)
    assert cpu.a == 16 and cpu.cap_count == 32
    for i in range(32):
        cpu.step()
        assert cpu.visible_uo == i
    assert cpu.halt and not cpu.playing and cpu.cap_count == 32
    # EV_STAT left 0x10 in A, the high sample byte of every EV_PUSH.
    assert cpu.cap_rd_ptr == 0 and cpu.head() == 0x1000


def test_protocol_helper_mnemonics():
    src = """
        CRC16_RST
        CRC16_ADD
        CRC16_LO
        CRC16_HI
        CRC5_RST
        CRC5_BIT 1
        CRC5_BIT 0
        CRC5
        SER_LD
        SER_NEXT
        SER_LEVEL
        SER_BUSY
        SER_ONES
        SER_SET 1
        SER_SET 0
        SER_JK
    """
    image = assemble(src)
    words = [image.program[a] for a in sorted(image.program)]
    assert len(words) == 16
    texts = [isa.disassemble(w).text for w in words]
    assert texts[0] == "CRC16_RST"
    assert texts[5] == "CRC5_BIT 1"
    assert texts[8] == "SER_LD"
    assert texts[13] == "SER_SET 1"


def test_disassembler_named_subops():
    # These two shared a dict key with a reserved placeholder, so the
    # disassembler printed ".word ; reserved" for real instructions. Keep the
    # names asserted instead of only checking that some text came back.
    assert isa.disassemble(isa.encode(isa.OP_SER, 6)).text == "SER_JK"
    assert isa.disassemble(isa.encode(isa.OP_CAP, 7)).text == "CAP_TSH"
    assert isa.disassemble(isa.encode(isa.OP_QUAL, 2)).text == "QUAL_STAT"


def test_assembler_all_mnemonics():
    src = """
        .equ K, 0x12
start:
        NOP
        LDI A, K
        LDI X, 1
        LDI Y, 2
        ADD A, 3
        ADC A, 4
        SUB A, 5
        SBC A, 6
        AND A, 0x0F
        OR A, 0xF0
        XOR A, 0xAA
        CMP A, 1
        ADD A, X
        SUB A, Y
        AND A, X
        OR A, Y
        XOR A, X
        CMP A, Y
        SHL A
        SHR A
        ROL A
        ROR A
        ASR A
        SWAP A
        INC A
        DEC A
        INC X
        DEC X
        INC Y
        DEC Y
        TFR A, X
        TFR X, A
        TFR A, Y
        TFR Y, A
        TFR X, Y
        TFR Y, X
        LD A, (X)
        ST (X), A
        LD A, (0x10)
        ST (0x10), A
        OUT UO, A
        OUT UIO, A
        OUT UIO_OE, A
        OUT UIO_OD, A
        IN UI
        IN UIO
        OUT UO, 0x5A
        OUT UIO, 0x5A
        SETB UO, 1
        CLRB UO, 1
        TGLB UO, 1
        SETB UIO, 1
        CLRB UIO, 1
        TGLB UIO, 1
        SETB UIO_OE, 1
        CLRB UIO_OE, 1
        JMP next
next:
        JZ next
        JNZ next
        JC next
        JNC next
        CALL sub
        RET
        LDI Y, 3
        DJNZ Y, next
        WAIT 1
        WAIT_PIN0 UI, 1
        WAIT_PIN1 UI, 1
        WAIT_PIN0 UIO, 1
        WAIT_PIN1 UIO, 1
        WAIT_EDGE UI, 1
        WAIT_EDGE UIO, 1
        TMR_LO
        TMR_HI
        TMR_CLR
        ID
        CAP_EN 1
        CAP_POP
        CAP_UI
        CAP_UIO
        CAP_TS
        CAP_TSH
        CAP_STATUS
        CAP_CLR
        QUAL_MASK 0
        QUAL_MASK 1
        QUAL_VAL 0
        QUAL_VAL 1
        QUAL_STAT
        HALT
sub:
        RET
    """
    image = assemble(src)
    assert image.max_program > 0
    assert image.max_program <= 256
    for word in image.program.values():
        assert isa.disassemble(word).text


def test_assembler_directives_and_data():
    src = """
        .org 0x04
        .word 0xBEEF
        .byte 0x12, 0x34
        .fill 3, 0xAA
        .align 8
        .data
        .org 0x02
        .byte 0x11, 0x22
        .word 0x3344
        .text
        .org 0
        JMP 0
    """
    image = assemble(src)
    assert image.program[4] == 0xBEEF
    assert image.program[5] == 0x12
    assert image.program[6] == 0x34
    assert image.program[7] == 0x00AA
    assert image.program[8] == 0x00AA
    assert image.program[9] == 0x00AA
    assert image.data[2] == 0x11
    assert image.data[3] == 0x22
    assert image.data[4] == 0x44
    assert image.data[5] == 0x33


def test_assembler_errors():
    with pytest.raises(AsmError):
        assemble(".align 0")
    with pytest.raises(AsmError):
        assemble("JMP missing_label")
    with pytest.raises(AsmError):
        assemble("LDI A, 256")
    with pytest.raises(AsmError):
        assemble("OUT UIO_OE, 1")
    with pytest.raises(AsmError):
        assemble(".fill 257")
    with pytest.raises(AsmError):
        assemble("ST (128), A")
    with pytest.raises(AsmError):
        assemble("bogus A, 1")


def test_hex_sparse_addresses_and_checksums():
    image = assemble("""
        .fill 9, 0xBEEF
        .org 255
        .word 0x1234
        .data
        .byte 0x11
        .org 127
        .byte 0xAA
    """)
    lines = to_intel_hex(image).splitlines()
    assert lines.pop() == ":00000001FF"
    records = []
    for line in lines:
        assert line.startswith(":")
        raw = bytes.fromhex(line[1:])
        assert sum(raw) % 256 == 0
        assert raw[0] == len(raw) - 5
        assert raw[3] == 0
        records.append((int.from_bytes(raw[1:3], "big"), raw[4:-1]))
    assert records == [
        (0, b"\xbe\xef" * 8), (16, b"\xbe\xef"), (510, b"\x12\x34"),
        (0x8000, b"\x11"), (0x807F, b"\xaa"),
    ]


def test_padding_preserves_flags_and_matches_host(monkeypatch):
    assert assemble("HALT\n.align 3\nHALT").program[2] == assemble("NOP").program[0]
    # Use the MicroPython loader itself with a recording transport.
    monkeypatch.setitem(sys.modules, "machine", SimpleNamespace(Pin=None))
    path = Path(__file__).resolve().parents[1] / "host" / "proteus_host.py"
    spec = importlib.util.spec_from_file_location("proteus_host", path)
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    image = assemble("LDI A, 5\nCMP A, 5\n.align 4\n.org 6\nHALT")
    program = {}
    data = {}
    transport = SimpleNamespace(control=lambda run: None,
                                write_program=program.__setitem__,
                                write_data=data.__setitem__,
                                read_program=program.__getitem__)
    host.ProteusHost.load_image(transport, {"program": list(image.program.items())})
    iss = ProteusISS(image.program)
    assert [program[i] for i in range(256)] == iss.prog
    assert [data[i] for i in range(128)] == iss.data
    assert iss.prog[2:6] == [assemble("NOP").program[0]] * 4
    for _ in range(7):
        iss.step()
    assert iss.halt and iss.z


def test_iss_arithmetic_and_memory():
    src = """
        LDI A, 3
        ADD A, 4
        ST (0x10), A
        LDI A, 0
        LD A, (0x10)
        OUT UO, A
        HALT
    """
    image = assemble(src)
    iss = ProteusISS(image.program, image.data)
    for _ in range(10):
        iss.step()
        if iss.halt:
            break
    assert iss.a == 7
    assert iss.uo == 7
    assert iss.data[0x10] == 7
    assert iss.halt


def test_replay_wrap_and_limits():
    trace = bytes([3, 0xFE, 0xFF, 0x91, 2, 0, 0x92, 9, 0, 0x80])
    assert replay_source(trace).splitlines() == [
        "OUT UO, 0x01", "WAIT 3", "OUT UO, 0x02", "HALT",
    ]
    for bad in (b"", trace[:-1], trace[:-1] + b"\x90",
                bytes([3, 0, 0, 0x91, 0, 0, 0x92, 9, 0, 0x80]),
                bytes([3, 0, 0, 0x91, 255, 255, 0x92, 9, 0, 0x80])):
        with pytest.raises(ValueError):
            replay_source(bad)


def test_iss_wait_is_exact():
    image = assemble("WAIT 10\nOUT UO, 0xAA\nHALT")
    iss = ProteusISS(image.program)
    pc0 = iss.pc
    iss.step()
    assert iss.pc == pc0
    for _ in range(9):
        iss.step()
    assert iss.pc == pc0 + 1
    assert iss.cycles == 10
    iss.step()
    assert iss.uo == 0xAA


def test_iss_djnz_and_stack():
    src = """
        LDI Y, 3
        LDI A, 0
loop:
        ADD A, 1
        DJNZ Y, loop
        CALL sub
        OUT UO, A
        HALT
sub:
        ADD A, 10
        RET
    """
    image = assemble(src)
    iss = ProteusISS(image.program)
    for _ in range(40):
        iss.step()
        if iss.halt:
            break
    assert iss.a == 13
    assert iss.uo == 13
    assert iss.sp == 0
