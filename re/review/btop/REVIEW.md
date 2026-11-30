# Independent review: f15-btop and `aorus-lcd btop` (branch `btop`, 024bde7)

Reviewed on 2026-11-29 from the files and the images. Nothing touched the hardware. Every
scratch script, listing and log named below is in `re/review/btop/`.

## What I ran

| What | Result |
|---|---|
| `build_btop.build()` without writing the file (`run_build.py`) | same bytes as `out/lcd_f15_btop.bin`, sha256 `90ddac4c…5678d`, 633 bytes changed (628 bytes of new code and the 5 sites) |
| `emu_test_btop.py` | ALL CHECKS PASSED in 58 s; the numbers match btop.md (interrupt 1,879 and 2,454 instructions, drawing 23,638 instructions and 3,800 LCD writes, stack 144 + 56 bytes) |
| `emu_test.py` | ALL CHECKS PASSED in 4 min 45 s, on f14-gif16, f15-gif16 and f15-btop |
| `scan_btop_facts.py` | ALL SCANS AS EXPECTED |
| pytest | 156 passed, 1 skipped (test_protocol: `$AORUS_ANIM_BIN` not set), 42 s |
| firmware mutation run (`mutate.py`, `mutants.log`) | 36 mutants of btop.s and the sites; 24 killed, 12 survived (below) |
| host mutation run (`host_mutants.py` on a copy in `hostcopy/`) | 8 mutants; 7 killed; the one that survived is equivalent unless a frame's record area is completely full |

Other scratch scripts: `lst.py` (full listings `gif16.lst` and `btop.lst`, with the literals
resolved), `disasm_range.py`, `liveness.py`, `literal_into_demo.py`, `b0_continuation.py`,
`ram_reach.py`, `boot_into_mode9.py`, `reach_check.py`, `bootloader_pattern.py`,
`start_failure.py`.

## What I checked in the image and found right

- **The 0x8296 call site.** For a B0 frame, the parser reads only r1 before writing it after
  `receive_frame` returns. A dynamic trace (`b0_continuation.py`) runs 68 instructions up to
  the parser's return. The static liveness scan from 0x82c8 (`liveness.py`, 1,046
  instructions) finds no read-before-write of r2, r3, r12 or lr. `receive_frame` saves
  r1-r7, and the routines it calls follow AAPCS: `0x9330` touches only r0-r2. The flags are
  set again by `cmp` at 0x82ca.
- **The 0xcee2 site.** It replaces a `bl 0xc370`, so nothing in r0-r3 or r12 can be live
  afterwards, and the scan confirms this. On the non-9 path the hook leaves r1-r3 and ip as
  the stock feed left them.
- **The other sites.** 0xcd92, 0x81b2 and 0x8048 keep the same size, and their flags match
  (`movs #2` and `movs #0xb0` both give N=0, Z=0). No branch from anywhere else lands in
  0x8298-0x82c7, in 0xcd94-0xcdd1 or in the middle of a patched instruction (any-offset sweep).
- **The demo span 0x2034-0x2377.** Its only caller is the `bl` at 0xcdcc. No pointer word and
  no pc-relative load from outside points into it (`literal_into_demo.py`). No code stores to
  the latch through a base register (S+0xd).
- **Raw mode 9 has no handler.** Entry 9 of the tbb table at 0xcef0 is 0x25, which goes to
  0xcf3a (entry 0 does the same). Only the E5 or E6 nibble, F2 END's restore of a mode the
  host gave, and the config restore can set 9.
- **Config save requests.** AA 0x8028, F1 0x7f60, F2 END 0x8ddc, 0x8f54, 0x9122, main init
  0xcbfa-0xcc66, and the end of the erase at 0xd026. E5 makes none.
- **`select_mode`.** It makes exactly the stores E5 makes at 0x8398-0x83ea. It leaves out the
  FA exit (0x83ec-0x8402), and that is right: FA mode loops at 0xcd7a-0xcd8e and never reaches
  the dispatch.
- **The keep-alive time base.** The BFTM interrupt sets bit 0 of 0x200000D4 (0x1826). The loop
  dispatches only while that bit is set (0xce0c) and clears it (0xcfcc), so the hook runs at
  most once per ms.
- **The reply.** It is queued the same way as D6, D7, D8, DE and DF: clear 0x20000326, fill
  0x2000033C, call `0x9330(I2C1, 0x20000, 1)`, then `strd {0, 4}` to 0x20000460. Nine handlers
  write 0x20000326, and nothing reads it.
- **The D6 reply.** Byte 3 at 0x8048 now holds B0. The reply is still 4 bytes long (write index 4).
- **Window and byte order.** `0x9cf8` sends RASET y..y+h-1, then CASET x..x+w-1. `0x9b90`
  sets MADCTL 0x60 and `0xa0f8` sends RAMWR. The GIF path uses `0x9cf8(0, 35, 320, 170)`.
- **Unaligned loads.** They are allowed. The stock GIF path loads a word from 0x200004AE at
  0x69c8 (seen in the emulator), and the image never writes CCR.
- **RAM.** In my flows (`ram_reach.py`), only f15-gif16's counter touched 0x20003B10 and up,
  apart from the new code and the stack, and nothing touched 0x20004000 or above. The slot
  and the state lie in the same 1 KB as the proven counter at 0x20003C10.
- **Bounds.** `check_frame` holds, both read by hand and under mutation. Every bound mutant
  was killed except the header-room check (finding 3). The sum of 254 bytes cannot overflow
  16 bits, and the loop ends after at most 24 records. `draw_frame` runs only on a slot that
  `check_frame` accepted, with PENDING=1, so the interrupt cannot touch it.
  `send_pixels` reads exactly ceil(w·h/8) bytes, all of them checked. The windows stay within
  columns 0-319 and rows 35-204.
- **Races.** The interrupt writes the slot only while PENDING is 0, and the loop clears
  PENDING only after drawing. The worst interleavings I could build cost one dropped frame or
  one early fallback. Both are harmless, and the host repairs both.
- **Bootloader entry.** `0x1cf0` still runs at 0xcd54 on every pass, before the hook, and reads
  its own 9-byte ring. The hook adds at most about 1.2 ms to a pass. I found no input that
  makes the new code hang or fault.

## Findings

### Blocking

None.

### Should fix

1. **Host: B0 frames are not screened for the bootloader-entry bytes `01 81 FE 7E`.** Every
   received byte also goes into the ring that `0x1cf0` checks (0x7cf8). For uploads the project
   already refuses these bytes (`protocol.upload_problem`, `BOOTLOADER_ENTRY`), but
   `P.draw_frame` does not. A record with ink 0x8101 followed by paper 0x7EFE carries them in
   its header. `bootloader_pattern.py` shows that ink rgb(130,33,10) on paper rgb(122,221,242)
   puts the pattern at byte 14, and `draw_frame` accepts the frame. They can also come from
   bitmap bytes. 20 s of real btop (543 frames) had none, so the risk is rare but real.
   - On a match, `0x1cf0` queues a reply and waits in the main loop for a read. btop's next
     read gives it one, so the panel resets into its bootloader: a dark screen until
     `lcd_recover.py boot` or a power cycle.
   - Fix: apply the same rule to B0 frames. If a frame contains the pattern, change the low
     bit of the colour involved (or split the record) and build the frame again. Add a test.
2. **Host: if `start()` fails after E5 09, the panel stays in mode 9 with no keep-alive.**
   `show_on_panel` calls `drawing.start()` before its `try/finally`. A bus error on the first
   B0 frame therefore leaves raw mode 9. The hook has already cleared KEEPALIVE in the
   earlier mode, so the panel never falls back.
   - Evidence (`start_failure.py`): "show_on_panel raised: NACK / panel raw mode afterwards: 9;
     keep-alive the panel got: None".
   - Fix: start the `try` before `drawing.start()`. `stop()` does nothing while `mode_before`
     is None, and `mode_before` is set before E5 is sent.
3. **The tests miss regressions that matter on the panel.** These mutants survived every
   emu_test_btop check and the three end-to-end tests:
   - *r1 not preserved* by `receive_frame`. The chain would then read the byte at address 0 as
     the opcode. The emulator holds zeros there, but the chip holds the bootloader. *r5* and
     *r6* also survive; they are unused on the B0 path today. A direct test: hook 0x8296 and
     0x829a and compare r1-r12 and sp.
   - *TX interrupt not enabled* and *disabled instead*. `EmulatedPanel.read()` calls the
     interrupt for every byte, whatever I2C1+0x04 holds. On the panel the reply would stop
     after its first byte. Fix in the harness: for TRANSMIT_EMPTY, raise BusTimeout unless
     bit 17 of 0x40049004 is set.
   - *Slot not re-checked before drawing* and *fallback mode not re-checked*. No test reaches
     the hook in mode 9 with stale state. That does happen (`boot_into_mode9.py`): with mode 9
     saved and the first E3 arriving before the boot step ends, the hook's first call is in
     raw mode 9.
     - With the real image, a stale valid frame is drawn and a stale keep-alive falls back at
       once. Both are harmless.
     - Without the slot re-check, a stale width-0 record runs `send_pixels` for 2^32 pixels.
       Unicorn stops on an unmapped read; on the chip that would be a fault and a reset, and
       PENDING survives the reset in RAM.
     - Make this scenario a check.
   - *No header-room check*. Without it, the reads go at most 8 bytes past the frame, which
     is harmless, but the "reads nothing beyond the frame" promise is untested.
   - These survivors are equivalent and need no test: reply flag not cleared (nothing reads
     it), no watchdog feed in the hook (0xcd06 feeds on every pass), fallback forgets
     LOADING_SCREEN (it is always 0 when the hook runs), and 0x8296 skipping the r0 reload
     (status 0-3 matches no opcode).
4. **`build_btop.check_control_flow` does not see 46 of the new code's instructions.**
   `reachable_instructions` takes a target only when op_str starts with "#", so it never
   follows a cbz or cbnz (`reach_check.py`). It does not check `count_silence` (the fallback,
   with its calls to `is_selectable_mode` and `select_mode`), `select_mode` itself,
   `well_formed`'s return, or `draw_frame`'s closing `0x9cf8`/`0xa0f8` calls.
   - That code is correct today, but README's "calls only …, never branches out of itself"
     does not hold for it.
   - Fix: take the target from `insn.operands[-1].imm`, as `scan_btop_facts.branch_target` does.
5. **One comment and one list of limits overstate.**
   - btop.s (`host_drawing_tick`) says the firmware always passes through another mode after
     start-up, which clears the patch's RAM. As shown above, that is not true when mode 9 was
     saved and an E3 comes during the boot animation. The safety comes from the two
     re-checks; say that in btop.s and in btop.md §11 ("RAM above the stack top").
   - re/patch/README's "What the emulator does not show" should also list:
     - interrupts run only between main-loop passes, never inside a draw or a fallback;
     - the interrupt-enable bits and the watchdog are not modelled;
     - 0x0-0xFFF reads as zeros;
     - 64 KB of RAM are mapped, not 16 KB;
     - the 9 ms stall of a config save and the byte it drops are not modelled.

### Minor

6. **Framing after a dropped byte.** A config save stalls the CPU about 9 ms, and the
   interrupt then discards a byte (0x7d66, re/f14/REPORT.md), so the framing shifts. Command
   mode dispatches on byte 0 alone.
   - A shift of 1 to 4 bytes starts each frame with CB, 55, AC or 38. None is an opcode, the
     host's read fails, it pauses 1.5 s, and the framing is right again.
   - A shift of 5 makes the sequence number the opcode, and it takes every value: 01, 02, 40,
     AA, E5, E6, F1-F3.
   - Only a config save by another program while btop runs causes such drops. Cheap hardening:
     draw sequence numbers from a range with no opcodes, for example 0x03-0x10 and 0x12-0x3F.
7. **Mode 9 can be saved by another program.** AA, F1, F2 END or an upload abort while btop
   runs stores raw mode 9. After a restart, the first E3 then selects mode 9 with no
   keep-alive: a white screen until `mode N`. btop.md says this. Also say that the service's
   content control (`apply_all`: `set_mode` or an upload) must not run during btop, or the
   two fight.
8. **D6 byte 3.** Whether Gigabyte's Windows tools read it is unknown. Recovery through
   `lcd_recover.py` uses the bootloader and does not depend on it. A sentence in the notes
   would do.
9. **Narrow landscape windows.** Nothing in the modes the emulator runs draws a narrow window
   in landscape: all landscape windows there are 320 wide, and the chibi clock's narrow ones
   are portrait. The x-first fill of a narrow window at MADCTL 0x60 is therefore the ST7789
   convention, not something shown on this panel. If it is wrong, only the picture suffers.
10. **Host robustness.**
    - Terminal colours are not clamped: `38;5;300` gives grey 2688, `bitmap_record` raises
      OverflowError, and the session ends.
    - `Btop.__exit__` waits for btop with no timeout.
    - `--set` without `=` gives a cryptic dict error.
    - Packing checked by reading: no record over 244 bytes, no frame over 245 record bytes or
      24 records, x+w ≤ 320, y+h ≤ 169.
    - The one host mutant that survived (checksum over bytes 0-252) shows that no host test
      builds a frame with a completely full record area.

### Readability

- **btop.s** is clear, with named constants, the addresses they come from, and short routines.
  - `S` (the firmware's state block) and `STATE` (the patch's own) are easy to confuse.
    `DISPLAY_STATE` and `PATCH_STATE` would say what each is.
  - The name `REPLY_FLAG` suggests something reads it; say that only the query handlers clear
    it.
  - `send_pixels` could say what a pixel count of 0 would do: loop 2^32 times.
- **build_btop.py.** `Site`'s docstring promises "or the new raw bytes", but `patch()` always
  assembles `site.new`. The reachability walk parses op_str text (finding 4).
- **emulated_panel.py.** `INSTRUCTIONS_PER_PASS` says a GIF frame is about 1.3 million
  instructions; check 11 measures 2.26 million. The docstring lacks the limits listed in
  finding 5.
- **emu_test_btop.py.**
  - Check 4's `2 + 11 * len(records) + 2 * pixels + 11` needs one line on where the numbers
    come from (MADCTL; RASET+CASET+RAMWR per record; the closing window).
  - Check 12 says "with the interrupt on top of a draw", but it adds two depths measured
    separately.
  - Check 3 uses the raw addresses 0x20000021 and 0x20003C10.
- **scan_btop_facts.py.** The demo-latch scan sees only literal loads of the exact address;
  say so. I checked base-plus-offset stores separately and found none in the code.
- **Host code.** `drawing.py`, `btop.py`, `cells.py` and `terminal.py` are clean: small
  functions, and comments that say why. `HostDrawing`'s default `keepalive_seconds=10`
  repeats `btop.MIN_KEEPALIVE_SECONDS`.
- **Notes** are plain and match the image, apart from finding 5.

## Verdict

I would write `f15-btop` to the panel as it is built now (sha256 `90ddac4c…5678d`).

- **Why the image is safe to write.** I found nothing that can hang or fault the main loop or
  the I2C interrupt. Boot behaves exactly as in f15-gif16, and the bootloader-entry check runs
  on every pass. Every bounds check and re-check holds, both in the image and under mutation.
  The sites keep every register that is live. The RAM it uses lies next to f15-gif16's counter,
  which works on the panel.
- **Before the first `aorus-lcd btop` run:** fix host findings 1 and 2. They do not change the
  image.
- **Before btop.s is changed again:** fix findings 3-5 (tests, the build guard and the notes).
  Fixing the comment does not change the image bytes.
