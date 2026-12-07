; Proteus-1 SPI target (receive-only), mode 1, MSB first.
;
;   ui[0] = CS_N
;   ui[1] = MOSI
;   ui[2] = SCK
;   uo[0..7] = received byte
;
; CPOL=0 keeps SCK low between bits; CPHA=1 means the controller changes MOSI
; on the first (rising) edge and the receiver samples on the second (falling)
; edge of each bit. This image therefore waits for the rising edge, then the
; falling edge, and samples there. The shift path is identical to spi_target.s.

.equ CS,  0x01
.equ MOSI, 0x02
.equ SCK,  0x04

        .org 0x00
start:
        OUT UO, 0x00
wait_cs:
        WAIT_PIN0 UI, CS
        LDI Y, 8
        LDI A, 0
        ST (0x00), A
spi_bit:
        WAIT_PIN1 UI, SCK        ; first edge: rising
        WAIT_PIN0 UI, SCK        ; second edge: falling, sample here
        IN UI
        AND A, MOSI
        SHR A                    ; 0x02 -> 0x01
        ADD A, 0xFF              ; C = the MOSI bit
        LD A, (0x00)
        ROL A
        ST (0x00), A
        DEC Y
        JNZ spi_bit
        LD A, (0x00)
        OUT UO, A
        WAIT_PIN1 UI, CS
        HALT
