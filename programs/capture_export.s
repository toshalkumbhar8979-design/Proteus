; SPDX-License-Identifier: MIT
; Hold UI[4] high for the acquisition window. The trigger seeds the
; detector, then each change of UI[3:0] is recorded. Keep other inputs
; steady. The falling edge of UI[4] is the final record.
; Sample UO on rising UIO[0]. First CAP_STATUS, then three bytes per
; event (timer low, timer high, UI). Feed these bytes to proteus_replay.py.
        CAP_CLR
        LDI A, 0x10
        QUAL_MASK 0
        QUAL_VAL 0
        CAP_EN 5
        OUT UO, 0xA5
        WAIT_PIN1 UI, 0x10
        WAIT_PIN0 UI, 0x10
        CAP_EN 0
        LDI A, 1
        OUT UIO_OE, A
        CAP_STATUS
        CALL emit
        AND A, 0x3F
        JZ done
        TFR Y, A
next:
        CAP_POP
        CAP_TS
        CALL emit
        CAP_TSH
        CALL emit
        CAP_UI
        CALL emit
        DJNZ Y, next
done:
        HALT

; Keep the output stable on both sides of the strobe.
emit:
        OUT UO, A
        SETB UIO, 1
        WAIT 8
        CLRB UIO, 1
        RET
