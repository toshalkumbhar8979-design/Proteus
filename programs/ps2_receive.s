; Proteus-1 PS/2 device receiver.
;
; The complement of ps2_device.s: this image takes the device role and accepts
; a host-to-device frame. The host owns the clock and the device samples DATA
; on the falling edge. Pins are the dedicated inputs so a second connector can
; coexist with the I2C bus:
;   ui[0] = CLK
;   ui[1] = DATA
;
; Frame: start 0, eight data bits LSB first, odd parity, stop 1. The image
; waits for the start edge, shifts the eight data bits, and publishes the byte
; on uo[0..7].

.equ CLK,  0x01
.equ DATA, 0x02

        .org 0x00
start:
        OUT UO, 0x00
        LDI A, 0
        ST (0x00), A
wait_idle:
        WAIT_PIN1 UI, CLK        ; bus idle before the host starts
wait_start:
        WAIT_PIN0 UI, CLK        ; start bit: falling edge
        LDI Y, 8
bit_loop:
        WAIT_PIN1 UI, CLK        ; data is stable while CLK is high
        WAIT_PIN0 UI, CLK        ; sample on the falling edge
        IN UI
        AND A, DATA
        SHR A                    ; 0x02 -> 0x01
        ADD A, 0xFF              ; C = the data bit
        LD A, (0x00)
        ROR A                    ; first bit arrives in bit 0 after eight
        ST (0x00), A
        DEC Y
        JNZ bit_loop
        LD A, (0x00)
        OUT UO, A
        HALT
