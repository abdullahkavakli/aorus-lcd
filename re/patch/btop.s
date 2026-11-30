@ Host drawing for LCD firmware F1.5 + long-GIF patch (f15-gif16): command B0 draws
@ two-colour bitmaps sent by the computer, in raw mode 9, where the firmware itself
@ draws nothing. Design and the firmware facts it rests on: README.md, "f15-btop: drawing from the computer".
@
@ This code replaces the demo routine at 0x2034-0x2377, which only the 0x77 demo latch
@ could reach. build_btop.py places it there and patches five sites (its SITES), two of
@ which call it through the branches at the start of this file:
@   0x8296  the 0x77 handler, now "bl receive_frame" (the opcode test at 0x81b2 becomes B0)
@   0xcee2  the watchdog feed before the mode dispatch, now "bl host_drawing_tick"
@
@ A B0 frame (256 bytes):
@   0      B0
@   1-4    CB 55 AC 38
@   5      sequence number, echoed in the reply
@   6      fallback mode: the raw mode to select when the frames stop (1-7 or 10)
@   7      keep-alive in seconds; 0 = never fall back
@   8      number of records
@   9-253  records, back to back
@   254    checksum: the sum of bytes 0-253, low 16 bits, little-endian
@ A record: x (u16), y (u8), width (u8), height (u8), ink (u16), paper (u16), then
@ width x height bits, row by row, the first pixel in the top bit; 1 = ink, 0 = paper.
@ Records lie at any address, so their fields are read with unaligned ldrh; the Cortex-M3
@ allows that, and the firmware's own GIF path does it too (0x69c8 reads a word at
@ 0x200004AE on every frame).
@
@ The interrupt only checks and copies a frame; the main loop draws it, so the LCD bus
@ keeps a single user, as in the stock firmware.

@ ---- firmware routines ----------------------------------------------------------------
        .equ    FEED_WATCHDOG,      0xc370
        .equ    LCD_LANDSCAPE,      0x9b90      @ MADCTL 0x60, as the GIF handler sets it
        .equ    LCD_WINDOW,         0x9cf8      @ r0 = x, r1 = y, r2 = width, r3 = height
        .equ    LCD_START_WRITE,    0xa0f8      @ RAMWR
        .equ    I2C_INTERRUPTS,     0x9330      @ r0 = I2C base, r1 = interrupt bits, r2 = on

@ ---- firmware RAM and registers ---------------------------------------------------------
        .equ    DISPLAY_STATE,      0x20000010  @ the firmware's display state block
        .equ    RAW_MODE,           0x0f        @ DISPLAY_STATE + 0x0f = 0x2000001F
        .equ    ANIMATION_FRAME,    0x11        @ 0x20000021: animations restart at 1
        .equ    TEXT_EFFECT_STATE,  0x28        @ 0x20000038-3D, reset by E5
        .equ    LOADING_SCREEN,     0x32        @ 0x20000042
        .equ    FIRST_DRAW,         0x33        @ 0x20000043
        .equ    REDRAW,             0x3d        @ 0x2000004D
        .equ    IMAGE_REDRAW,       0x3e        @ 0x2000004E: mode 4 repaints its picture
        .equ    TEXT_REDRAW,        0xec        @ 0x200000FC: mode 5 repaints its text
        .equ    RX_FRAME,           0x2000250c  @ the 256-byte frame the I2C interrupt assembles
        .equ    REPLY_BUFFER,       0x2000033c
        .equ    REPLY_FLAG,         0x20000326  @ every query handler clears it first (D6: 0x8034);
                                                @ nothing in the firmware reads it
        .equ    TX_RING,            0x20000460  @ {read index, write index, buffer, size}
        .equ    I2C1,               0x40049000
        .equ    TX_EMPTY_INTERRUPT, 0x20000
        .equ    LCD,                0x60000000  @ command port; the data port is LCD + 2

@ ---- this patch's RAM. Start-up never writes above the stack top, 0x20003B10, and the
@ ---- stack grows down from it. f15-gif16 keeps its frame number at 0x20003C10, which
@ ---- shows RAM there; everything here lies below 0x20003C20. See host_drawing_tick for
@ ---- why its power-on content does not matter.
        .equ    SLOT,               0x20003b10  @ 256 bytes, up to 0x20003C0F
        .equ    PATCH_STATE,        0x20003c14  @ 12 bytes, up to 0x20003C1F
        .equ    PENDING,            0           @ 1: the slot holds a frame not drawn yet
        .equ    HEARD,              1           @ 1: a frame was accepted since the last tick
        .equ    FALLBACK_MODE,      2
        .equ    KEEPALIVE_SECONDS,  3
        .equ    REJECTED,           4           @ frames rejected since start-up, mod 256
        .equ    SILENT_TICKS,       8           @ u32: ticks since the last accepted frame

@ ---- the command ------------------------------------------------------------------------
        .equ    OP_DRAW,            0xb0
        .equ    MAGIC,              0x38ac55cb  @ CB 55 AC 38 read as a little-endian word
        .equ    HOST_DRAWING_MODE,  9           @ the raw mode with no handler of its own
        .equ    STATUS_ACCEPTED,    0
        .equ    STATUS_BUSY,        1           @ the previous frame is not drawn yet
        .equ    STATUS_NOT_DRAWING, 2           @ the raw mode is not 9
        .equ    STATUS_MALFORMED,   3
        .equ    SEQUENCE,           5           @ offsets in a frame
        .equ    FALLBACK,           6
        .equ    KEEPALIVE,          7
        .equ    RECORD_COUNT,       8
        .equ    FIRST_RECORD,       9
        .equ    CHECKSUM,           254
        .equ    RECORD_HEADER,      9           @ x 2, y 1, width 1, height 1, ink 2, paper 2
        .equ    SCREEN_WIDTH,       320
        .equ    SCREEN_HEIGHT,      170
        .equ    VISIBLE_TOP,        35          @ LCD row of screen row 0 (0x9a14, 0x6aa0)
        .equ    TICKS_PER_SECOND,   1000        @ the main loop dispatches once per 1 ms tick

@ ---- entry points at fixed addresses, called by the patched sites ------------------------
        b.w     host_drawing_tick           @ 0x2034
        b.w     receive_frame               @ 0x2038


@ Called by the command parser, inside the I2C interrupt, for a frame that starts with B0.
@ Checks it, copies it into the slot for the main loop, and queues the 4-byte reply
@ [B0, status, sequence, rejected]. Keeps every register except r0: the parser's chain of
@ opcode tests goes on after it and needs r1 = RX_FRAME.
receive_frame:
        push    {r1, r2, r3, r4, r5, r6, r7, lr}
        ldr     r4, =RX_FRAME
        ldr     r5, =PATCH_STATE
        mov     r0, r4
        bl      check_frame
        movs    r6, r0                      @ r6 = this frame's status
        bne     count_rejection
        movs    r6, #STATUS_NOT_DRAWING
        ldr     r0, =DISPLAY_STATE
        ldrb    r0, [r0, #RAW_MODE]
        cmp     r0, #HOST_DRAWING_MODE
        bne     count_rejection
        ldrb    r0, [r4, #RECORD_COUNT]
        cbz     r0, accept                  @ an empty frame is only a keep-alive
        movs    r6, #STATUS_BUSY
        ldrb    r0, [r5, #PENDING]
        cbnz    r0, count_rejection
        ldr     r0, =SLOT
        mov     r1, r4
        bl      copy_frame
        movs    r0, #1
        strb    r0, [r5, #PENDING]
accept:
        movs    r6, #STATUS_ACCEPTED
        ldrb    r0, [r4, #FALLBACK]
        strb    r0, [r5, #FALLBACK_MODE]
        ldrb    r0, [r4, #KEEPALIVE]
        strb    r0, [r5, #KEEPALIVE_SECONDS]
        movs    r0, #1
        strb    r0, [r5, #HEARD]
        b       answer
count_rejection:
        ldrb    r0, [r5, #REJECTED]
        adds    r0, #1
        strb    r0, [r5, #REJECTED]
answer:
        mov     r0, r6
        ldrb    r1, [r4, #SEQUENCE]
        ldrb    r2, [r5, #REJECTED]
        bl      queue_reply
        pop     {r1, r2, r3, r4, r5, r6, r7, pc}


@ Called by the main loop once per 1 ms tick, right before the mode dispatch, in place of
@ the watchdog feed the loop makes there. In raw mode 9 it draws the frame in the slot
@ and selects the fallback mode once the frames have stopped for the keep-alive time.
@ In any other mode it forgets the last drawing session, and the firmware usually
@ passes through another mode after start-up (the boot mode, 11), which clears what
@ the RAM above the stack held before. Not always: with mode 9 saved and an E3 during
@ the boot animation, the first call comes in mode 9 with that old content. So nothing
@ here trusts it: the slot is checked again before it is drawn, and the fallback mode
@ before it is selected.
host_drawing_tick:
        push    {r4, lr}
        bl      FEED_WATCHDOG
        ldr     r4, =PATCH_STATE
        ldr     r0, =DISPLAY_STATE
        ldrb    r0, [r0, #RAW_MODE]
        cmp     r0, #HOST_DRAWING_MODE
        beq     draw_pending_frame
        movs    r0, #0
        strb    r0, [r4, #PENDING]
        strb    r0, [r4, #HEARD]
        strb    r0, [r4, #KEEPALIVE_SECONDS]
        str     r0, [r4, #SILENT_TICKS]
        pop     {r4, pc}
draw_pending_frame:
        ldrb    r0, [r4, #PENDING]
        cbz     r0, keep_alive
        ldr     r0, =SLOT
        bl      check_frame                 @ again: the slot may hold power-on RAM
        cbnz    r0, slot_done
        ldr     r0, =SLOT
        bl      draw_frame
slot_done:
        movs    r0, #0
        strb    r0, [r4, #PENDING]
keep_alive:
        ldrb    r0, [r4, #HEARD]
        cbz     r0, count_silence
        movs    r0, #0
        strb    r0, [r4, #HEARD]
        str     r0, [r4, #SILENT_TICKS]
        pop     {r4, pc}
count_silence:
        ldr     r0, [r4, #SILENT_TICKS]
        adds    r0, #1
        str     r0, [r4, #SILENT_TICKS]
        ldrb    r1, [r4, #KEEPALIVE_SECONDS]
        cbz     r1, tick_done
        mov.w   r2, #TICKS_PER_SECOND
        muls    r1, r2, r1
        cmp     r0, r1
        blo     tick_done
        ldrb    r0, [r4, #FALLBACK_MODE]
        bl      is_selectable_mode
        cbz     r0, tick_done
        ldrb    r0, [r4, #FALLBACK_MODE]
        bl      select_mode
tick_done:
        pop     {r4, pc}


@ r0 = a frame. Returns STATUS_ACCEPTED if its magic, checksum, fallback mode and every
@ record are in order: each record inside the screen and inside the frame. Else
@ STATUS_MALFORMED. Reads nothing beyond the frame's 256 bytes.
check_frame:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        ldr     r0, [r4, #1]                @ unaligned: bytes 1-4
        ldr     r1, =MAGIC
        cmp     r0, r1
        bne     malformed
        movs    r0, #0                      @ checksum of bytes 0-253
        movs    r1, #0
sum_byte:
        ldrb    r2, [r4, r1]
        add     r0, r2
        adds    r1, #1
        cmp     r1, #CHECKSUM
        blo     sum_byte
        uxth    r0, r0
        ldrh    r1, [r4, #CHECKSUM]
        cmp     r0, r1
        bne     malformed
        ldrb    r0, [r4, #FALLBACK]
        bl      is_selectable_mode
        cbz     r0, malformed
        ldrb    r5, [r4, #RECORD_COUNT]     @ r5 = records left to check
        add.w   r6, r4, #FIRST_RECORD       @ r6 = the next record
        add.w   r4, r4, #CHECKSUM           @ r4 = the end of the record area
check_record:
        cbz     r5, well_formed
        add.w   r0, r6, #RECORD_HEADER
        cmp     r0, r4
        bhi     malformed
        ldrb    r1, [r6, #3]                @ width
        ldrb    r2, [r6, #4]                @ height
        cbz     r1, malformed
        cbz     r2, malformed
        ldrh    r0, [r6]                    @ x
        add     r0, r1
        cmp     r0, #SCREEN_WIDTH
        bhi     malformed
        ldrb    r0, [r6, #2]                @ y
        add     r0, r2
        cmp     r0, #SCREEN_HEIGHT
        bhi     malformed
        muls    r1, r2, r1                  @ pixels
        adds    r1, #7
        lsrs    r1, r1, #3                  @ bitmap bytes
        add     r6, r1
        adds    r6, #RECORD_HEADER
        cmp     r6, r4
        bhi     malformed
        subs    r5, #1
        b       check_record
well_formed:
        movs    r0, #STATUS_ACCEPTED
        pop     {r4, r5, r6, pc}
malformed:
        movs    r0, #STATUS_MALFORMED
        pop     {r4, r5, r6, pc}


@ r0 = a frame that check_frame accepted. Draws its records, then leaves the LCD as the
@ firmware's full-frame path does (whole screen selected, RAMWR sent), because its
@ redraw (0x6b58) fills whatever window is selected.
draw_frame:
        push    {r4, r5, r6, lr}
        mov     r4, r0
        bl      LCD_LANDSCAPE
        ldrb    r5, [r4, #RECORD_COUNT]     @ r5 = records left to draw
        add.w   r6, r4, #FIRST_RECORD       @ r6 = the next record
draw_record:
        cbz     r5, records_drawn
        ldrh    r0, [r6]                    @ x
        ldrb    r1, [r6, #2]                @ y
        adds    r1, #VISIBLE_TOP
        ldrb    r2, [r6, #3]                @ width
        ldrb    r3, [r6, #4]                @ height
        bl      LCD_WINDOW
        bl      LCD_START_WRITE
        ldrb    r0, [r6, #3]
        ldrb    r1, [r6, #4]
        muls    r0, r1, r0                  @ pixels
        add.w   r1, r6, #RECORD_HEADER      @ bitmap
        ldrh    r2, [r6, #5]                @ ink
        ldrh    r3, [r6, #7]                @ paper
        bl      send_pixels
        mov     r6, r0                      @ the byte after the bitmap: the next record
        subs    r5, #1
        b       draw_record
records_drawn:
        movs    r0, #0
        movs    r1, #VISIBLE_TOP
        mov.w   r2, #SCREEN_WIDTH
        movs    r3, #SCREEN_HEIGHT
        bl      LCD_WINDOW
        bl      LCD_START_WRITE
        pop     {r4, r5, r6, pc}


@ Sends r0 pixels of the bitmap at r1 to the LCD: ink r2 for a 1 bit, paper r3 for a 0
@ bit, each pixel as two bytes, high byte first, as the GIF path sends them. Returns the
@ address after the last bitmap byte used. r0 must be at least 1 (check_frame makes sure):
@ 0 would wrap round and send 2^32 pixels.
send_pixels:
        push    {r4, r5, r6, r7}
        mov.w   r4, #LCD
        movs    r5, #0                      @ the bitmap byte being sent
        movs    r6, #0                      @ the bit of it for this pixel; 0 = take the next byte
next_pixel:
        lsrs    r6, r6, #1
        bne     choose_colour
        ldrb    r5, [r1], #1
        movs    r6, #0x80
choose_colour:
        mov     r7, r3                      @ paper
        tst     r5, r6
        it      ne
        movne   r7, r2                      @ ink
        lsr.w   ip, r7, #8
        strh    ip, [r4, #2]                @ high byte
        uxtb    r7, r7
        strh    r7, [r4, #2]                @ low byte
        subs    r0, #1
        bne     next_pixel
        mov     r0, r1
        pop     {r4, r5, r6, r7}
        bx      lr


@ r0 = a raw mode. Returns 1 if E5 may select it as a mode to show: 1-7 or 10 (the
@ carousel), the same set aorus_lcd.panel.Panel.mode_to_return_to accepts.
is_selectable_mode:
        subs    r1, r0, #1
        cmp     r1, #7
        blo     selectable
        cmp     r0, #10
        beq     selectable
        movs    r0, #0
        bx      lr
selectable:
        movs    r0, #1
        bx      lr


@ Selects raw mode r0 with the same stores E5 makes (0x8398-0x83ea). E5's last part,
@ leaving the FA test mode, is left out: that mode keeps the loop from ever reaching
@ the mode dispatch, and so this code (0xcd7a-0xcd8e).
select_mode:
        ldr     r1, =DISPLAY_STATE
        movs    r2, #0
        movs    r3, #1
        strb    r2, [r1, #LOADING_SCREEN]
        strb    r3, [r1, #ANIMATION_FRAME]
        strb    r3, [r1, #FIRST_DRAW]
        strb    r0, [r1, #RAW_MODE]
        cmp     r0, #4
        it      eq
        strbeq  r3, [r1, #IMAGE_REDRAW]
        cmp     r0, #5
        it      eq
        strbeq  r3, [r1, #TEXT_REDRAW]
        strb    r3, [r1, #REDRAW]
        add.w   r1, r1, #TEXT_EFFECT_STATE
        strb    r3, [r1]
        strb    r2, [r1, #1]
        strb    r2, [r1, #2]
        strb    r2, [r1, #3]
        strb    r2, [r1, #4]
        strb    r2, [r1, #5]
        bx      lr


@ Copies the 256 bytes at r1 to r0; both word-aligned.
copy_frame:
        movs    r2, #64
copy_word:
        ldr     r3, [r1], #4
        str     r3, [r0], #4
        subs    r2, #1
        bne     copy_word
        bx      lr


@ Queues the reply [B0, r0, r1, r2] the way the firmware's own queries do (D6 at
@ 0x8034-0x8074): clear REPLY_FLAG, fill the reply buffer, switch on the I2C transmit
@ interrupt, then point the transmit ring at bytes 0-3.
queue_reply:
        push    {r4, lr}
        ldr     r3, =REPLY_FLAG
        movs    r4, #0
        strh    r4, [r3]
        ldr     r3, =REPLY_BUFFER
        movs    r4, #OP_DRAW
        strb    r4, [r3]
        strb    r0, [r3, #1]
        strb    r1, [r3, #2]
        strb    r2, [r3, #3]
        ldr     r0, =I2C1
        mov.w   r1, #TX_EMPTY_INTERRUPT
        movs    r2, #1
        bl      I2C_INTERRUPTS
        ldr     r0, =TX_RING
        movs    r1, #0
        movs    r2, #4
        strd    r1, r2, [r0]                @ read index 0, write index 4
        pop     {r4, pc}

        .align  2
        .ltorg
