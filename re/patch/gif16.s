@ Replacement for the GIF mode handler of LCD firmware F1.4 (0x982c..0x98a7,
@ 124 bytes), so a GIF can have more than 256 frames.
@
@ The original keeps the current frame in one byte, S+0x11 (0x20000021), that
@ every display mode shares. This version keeps the GIF's own 16-bit frame
@ number at 0x20003c10, which lies above everything the firmware uses
@ (.data + .bss + heap + stack end at 0x20003b10).
@
@ For this handler the shared byte is now only a restart request. Its other
@ users are unchanged: mode changes (E5, E6), F2 END, the carousel and the main
@ loop write 1 into it, the demo stepper writes 0, and the built-in screens
@ still count their own frames in it. Any value other than 0xFF is taken as
@ "continue from this frame" and replaced by 0xFF. The start-up code sets the
@ byte to 1, so the first call always takes a request.
@
@ Everything else is the original routine: same calls in the same order, same
@ latch, bank, chip-select, timer and loop-flag behaviour.
@
@ r3 is pushed only to keep the stack 8-byte aligned.
@
@ S = 0x20000010. Offsets: +0x10 flash chip select, +0x11 shared frame byte,
@ +0x12 "one loop finished" flag (read by the carousel), +0x18 frame delay ms,
@ +0x19 GIF bank, +0x47 GIF latch, +0x64 frame timer, +0x66 frame count (u16),
@ +0x1a0 flash base address of the bank.

        push    {r3, r4, r5, r6, r7, lr}
        ldr     r4, lit_s
        add.w   r7, r4, #0x3c00           @ r7 = &gif_frame = 0x20003c10
        ldrb.w  r0, [r4, #0x47]
        cmp     r0, #1
        beq     ret                       @ GIF latched off
        ldrb    r0, [r4, #0x19]
        movs    r5, #0
        subs    r0, #1
        cmp     r0, #1
        bhi     cont                      @ bank is neither 1 nor 2: leave the base alone
        lsls    r0, r0, #24               @ bank 1 -> 0, bank 2 -> 0x1000000
        str.w   r0, [r4, #0x1a0]
cont:
        movs    r0, #2
        strb    r0, [r4, #0x10]
        bl      0x9b90
        bl      0x2cc0
        movs    r6, #1
        ldrb    r0, [r4, #0x11]
        cmp     r0, #0xff
        beq     own
        strh    r0, [r7]                  @ restart request: adopt it
        movs    r0, #0xff
        strb    r0, [r4, #0x11]
own:
        ldrh    r0, [r7]
        bl      0x1c78                    @ frame table entry valid?
        cbz     r0, latch
        movs    r2, #0x23
        movs    r1, #0
        ldrh    r0, [r7]
        bl      0x9bf6                    @ draw the frame
        ldrh.w  r0, [r4, #0x64]
        ldrb    r1, [r4, #0x18]
        cmp     r0, r1
        blo     ret                       @ frame delay not over yet
        ldrh    r0, [r7]
        adds    r0, #1
        ldrh.w  r1, [r4, #0x66]
        cmp     r0, r1
        blo     store
        movs    r0, #1                    @ end of the GIF: back to frame 1
        strb    r6, [r4, #0x12]
store:
        strh    r0, [r7]
        strh.w  r5, [r4, #0x64]
ret:
        pop     {r3, r4, r5, r6, r7, pc}
latch:
        strb.w  r6, [r4, #0x47]
        pop     {r3, r4, r5, r6, r7, pc}
        .align  2
lit_s:
        .word   0x20000010
