; SPDX-License-Identifier: MIT
; Schedule three low-nibble symbols across a 16-bit wrap. Flip bit 2 of
; symbol 1 only. The CPU changes the high nibble and halts during playback.
        CAP_CLR
        EV_MASK 0x0F
        LDI X, 255
        LDI Y, 254
        EV_PUSH 1
        LDI Y, 255
        EV_PUSH 2
        LDI X, 0
        LDI Y, 10
        EV_PUSH 3
        LDI X, 1
        EV_FAULT 4
        OUT UO, 0x80
        EV_PLAY 0
        OUT UO, 0x40
        HALT
