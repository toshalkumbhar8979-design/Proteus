# SPDX-FileCopyrightText: 2026 Toshal Kumbhar
# SPDX-License-Identifier: MIT
"""Proteus-1 ISA definitions shared by the assembler and ISS.

Keep this table in lock-step with docs/isa.md and src/proteus_core.v.
"""

from __future__ import annotations

from dataclasses import dataclass

# Major opcodes.
OP_ALU = 0
OP_SHIFT = 1
OP_LOAD = 2
OP_IO = 3
OP_BRANCH = 4
OP_TIME = 5
OP_BIT = 6
OP_MISC = 7
OP_ALUX = 8
OP_ALUY = 9
OP_TIMER = 10
OP_CAP = 11
OP_CRC = 12
OP_SER = 13
OP_RX = 14
OP_QUAL = 15
OP_EVENT = 16
EVENT_NAMES = ("EV_PUSH", "EV_PLAY", "EV_STOP", "EV_MASK",
               "EV_FAULT", "EV_STAT", "TRIG_MODE", "PIN_LIMIT")

OPCODE_NAMES = {
    OP_ALU: "ALU",
    OP_SHIFT: "SHIFT",
    OP_LOAD: "LOAD",
    OP_IO: "IO",
    OP_BRANCH: "BRANCH",
    OP_TIME: "TIME",
    OP_BIT: "BIT",
    OP_MISC: "MISC",
    OP_ALUX: "ALUX",
    OP_ALUY: "ALUY",
    OP_TIMER: "TIMER",
    OP_CAP: "CAP",
    OP_CRC: "CRC",
    OP_SER: "SER",
    OP_RX: "RX",
    OP_QUAL: "QUAL",
    OP_EVENT: "EVENT",
}

ALU_NAMES = ["ADD", "ADC", "SUB", "SBC", "AND", "OR", "XOR", "CMP"]
SHIFT_NAMES = ["SHL", "SHR", "ROL", "ROR", "ASR", "SWAP", "INC A", "DEC A"]

TFR_CODES = {
    ("A", "X"): 0,
    ("X", "A"): 1,
    ("A", "Y"): 2,
    ("Y", "A"): 3,
    ("X", "Y"): 4,
    ("Y", "X"): 5,
}

TFR_NAMES = {v: k for k, v in TFR_CODES.items()}

SIGNATURE = 0xA1


def encode(op: int, sub: int, imm: int = 0) -> int:
    """Encode a 16-bit instruction. Raises on out-of-range fields."""
    if not 0 <= op <= 0x1F:
        raise ValueError(f"opcode out of range: {op}")
    if not 0 <= sub <= 0x7:
        raise ValueError(f"subop out of range: {sub}")
    if not 0 <= imm <= 0xFF:
        raise ValueError(f"immediate out of range: {imm}")
    return ((op & 0x1F) << 11) | ((sub & 0x7) << 8) | (imm & 0xFF)


@dataclass(frozen=True)
class Decoded:
    op: int
    sub: int
    imm: int
    text: str


def _hex(v: int) -> str:
    return f"0x{v:02X}"


def disassemble(word: int, pc: int | None = None) -> Decoded:
    """Decode one instruction into a human-readable line."""
    word &= 0xFFFF
    op = (word >> 11) & 0x1F
    sub = (word >> 8) & 0x7
    imm = word & 0xFF
    prefix = f"{pc:02X}: " if pc is not None else ""

    if op in (OP_ALU, OP_ALUX, OP_ALUY):
        name = ALU_NAMES[sub]
        if op == OP_ALU:
            text = f"{name} A, {_hex(imm)}"
        elif op == OP_ALUX:
            text = f"{name} A, X"
        else:
            text = f"{name} A, Y"
    elif op == OP_SHIFT:
        text = SHIFT_NAMES[sub]
    elif op == OP_LOAD:
        if sub == 0:
            text = f"LDI A, {_hex(imm)}"
        elif sub == 1:
            text = f"LDI X, {_hex(imm)}"
        elif sub == 2:
            text = f"LDI Y, {_hex(imm)}"
        elif sub == 3:
            text = "LD A, (X)"
        elif sub == 4:
            text = "ST (X), A"
        elif sub == 5:
            text = f"LD A, ({_hex(imm)})"
        elif sub == 6:
            text = f"ST ({_hex(imm)}), A"
        else:
            pair = TFR_NAMES.get(imm & 0x7)
            text = f"TFR {pair[0]}, {pair[1]}" if pair else f"TFR {imm & 0x7} ; reserved"
    elif op == OP_IO:
        io = {
            0: "OUT UO, A",
            1: "OUT UIO, A",
            2: "OUT UIO_OE, A",
            3: "OUT UIO_OD, A",
            4: "IN UI",
            5: "IN UIO",
            6: f"OUT UO, {_hex(imm)}",
            7: f"OUT UIO, {_hex(imm)}",
        }[sub]
        text = io
    elif op == OP_BRANCH:
        branch = {
            0: f"JMP {_hex(imm)}",
            1: f"JZ {_hex(imm)}",
            2: f"JNZ {_hex(imm)}",
            3: f"JC {_hex(imm)}",
            4: f"JNC {_hex(imm)}",
            5: f"CALL {_hex(imm)}",
            6: "RET",
            7: f"DJNZ Y, {_hex(imm)}",
        }[sub]
        text = branch
    elif op == OP_TIME:
        time_ops = {
            0: f"WAIT {_hex(imm)}",
            1: f"WAIT_PIN0 UI, {_hex(imm)}",
            2: f"WAIT_PIN1 UI, {_hex(imm)}",
            3: f"WAIT_PIN0 UIO, {_hex(imm)}",
            4: f"WAIT_PIN1 UIO, {_hex(imm)}",
            5: f"WAIT_EDGE UI, {_hex(imm)}",
            6: f"WAIT_EDGE UIO, {_hex(imm)}",
            7: "HALT",
        }[sub]
        text = time_ops
    elif op == OP_BIT:
        bit_ops = {
            0: f"SETB UO, {_hex(imm)}",
            1: f"CLRB UO, {_hex(imm)}",
            2: f"TGLB UO, {_hex(imm)}",
            3: f"SETB UIO, {_hex(imm)}",
            4: f"CLRB UIO, {_hex(imm)}",
            5: f"TGLB UIO, {_hex(imm)}",
            6: f"SETB UIO_OE, {_hex(imm)}",
            7: f"CLRB UIO_OE, {_hex(imm)}",
        }[sub]
        text = bit_ops
    elif op == OP_MISC:
        misc = {
            0: "NOP",
            1: "INC X",
            2: "DEC X",
            3: "INC Y",
            4: "DEC Y",
            5: "A = X",
            6: "X = A",
            7: "Y = A",
        }[sub]
        text = misc
    elif op == OP_TIMER:
        timer_ops = {
            0: "TMR_LO",
            1: "TMR_HI",
            2: "TMR_CLR",
            3: ".word ; reserved TIMER 3",
            4: ".word ; reserved TIMER 4",
            5: ".word ; reserved TIMER 5",
            6: ".word ; reserved TIMER 6",
            7: "ID",
        }[sub]
        text = timer_ops
    elif op == OP_CAP:
        cap_ops = {
            0: f"CAP_EN {_hex(imm)}",
            1: "CAP_POP",
            2: "CAP_UI",
            3: "CAP_UIO",
            4: "CAP_TS",
            5: "CAP_STATUS",
            6: "CAP_CLR",
            7: "CAP_TSH",
        }[sub]
        text = cap_ops
    elif op == OP_CRC:
        crc_ops = {
            0: "CRC16_RST",
            1: "CRC16_ADD",
            2: "CRC16_LO",
            3: "CRC16_HI",
            4: "CRC5_RST",
            5: f"CRC5_BIT {imm & 1}",
            6: "CRC5",
            7: ".word ; reserved CRC 7",
        }[sub]
        text = crc_ops
    elif op == OP_SER:
        ser_ops = {
            0: "SER_LD",
            1: "SER_NEXT",
            2: "SER_LEVEL",
            3: "SER_BUSY",
            4: "SER_ONES",
            5: f"SER_SET {imm & 1}",
            6: "SER_JK",
            7: ".word ; reserved SER 7",
        }[sub]
        text = ser_ops
    elif op == OP_RX:
        rx_ops = {
            0: "RX_RST",
            1: "RX_BIT",
            2: "RX_ONES",
            3: "RX_ERR",
            4: ".word ; reserved RX 4",
            5: ".word ; reserved RX 5",
            6: ".word ; reserved RX 6",
            7: ".word ; reserved RX 7",
        }[sub]
        text = rx_ops
    elif op == OP_QUAL:
        qual_ops = {
            0: f"QUAL_MASK {imm & 1}",
            1: f"QUAL_VAL {imm & 1}",
            2: "QUAL_STAT",
            3: ".word ; reserved QUAL 3",
            4: ".word ; reserved QUAL 4",
            5: ".word ; reserved QUAL 5",
            6: ".word ; reserved QUAL 6",
            7: ".word ; reserved QUAL 7",
        }[sub]
        text = qual_ops
    elif op == OP_EVENT:
        text = EVENT_NAMES[sub]
        if sub not in (2, 5):
            text += f" 0x{imm:02X}"
    else:
        text = f".word 0x{word:04X} ; reserved opcode"

    return Decoded(op, sub, imm, prefix + text)


def decode(word: int) -> tuple[int, int, int]:
    word &= 0xFFFF
    return ((word >> 11) & 0x1F, (word >> 8) & 0x7, word & 0xFF)
