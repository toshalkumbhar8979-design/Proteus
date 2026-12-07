; Proteus-1 SPI target (receive-only), mode 3, MSB first.
;
;   ui[0] = CS_N
;   ui[1] = MOSI
;   ui[2] = SCK
;   uo[0..7] = received byte
;
; CPOL=1 keeps SCK high between bits; CPHA=1 means the controller changes MOSI
; on the first (falling) edge and the receiver samples on the second (rising)
; edge. This image waits for the falling edge, then the rising edge, and
; samples there.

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
        WAIT_PIN0 UI, SCK        ; first edge: falling
        WAIT_PIN1 UI, SCK        ; second edge: rising, sample here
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
