; SPDX-License-Identifier: MIT
; Require three consecutive high samples on UI0. After the match, wait
; at most 64 additional clocks for an edge on UI1. A silent peer yields E1.
        LDI A, 1
        QUAL_MASK 0
        QUAL_VAL 0
        TRIG_MODE 3
        CAP_EN 5
        OUT UO, 0xA5
poll:
        QUAL_STAT
        AND A, 2
        JZ poll
        PIN_LIMIT 64
        OUT UO, 0x55
        WAIT_EDGE UI, 2
        EV_STAT
        AND A, 4
        JZ success
        OUT UO, 0xE1
        HALT
success:
        OUT UO, 0xC3
        HALT
