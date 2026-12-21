; SPDX-License-Identifier: MIT
; Start with UI[4:0] low. After A5, raise UI4 to arm a recording window.
; Hold it high through at most 31 data changes, then lower it separately.
; The final record is the falling UI4 marker. The engine replays the trace
; on UO[4:0] while the core is halted, without a host or a second upload.
        CAP_CLR
        LDI A, 0x10
        QUAL_MASK 0
        QUAL_VAL 0
        TRIG_MODE 1
        CAP_EN 5
        OUT UO, 0xA5
        WAIT_PIN1 UI, 0x10
        WAIT_PIN0 UI, 0x10
        CAP_EN 0
        EV_MASK 0x1F
        OUT UO, 0
        EV_PLAY 0
        HALT
