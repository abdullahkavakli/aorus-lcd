# Patch: GIFs longer than 256 frames on LCD firmware F1.4 and F1.5

Status: **built on both official images, tested in an emulator and independently reviewed.
The F1.5 one, `f15-gif16`, is on the panel since 2026-11-26** (see "Flashing it" below).
Nothing in this directory talks to the hardware.

## What it changes

LCD firmware F1.4 and F1.5 keep the current animation frame in one byte, so a GIF never
plays past frame 255. This patch replaces the GIF mode handler (0x982c-0x98a7, 124 bytes)
with a version that keeps its own 16-bit frame number. Nothing else in the image changes,
and the size stays 58,328 bytes.

| | F1.4 | F1.5 |
|---|---|---|
| Official image | `../f14/lcd_f14.bin` (sha256 `dfdbb0bf…6fb9c`) | `../f15/lcd_f15.bin` (sha256 `9b2f1f86…72dc2`) |
| Patched image | `out/lcd_f14_gif16.bin` (sha256 `105d8d13…e2290d`) | `out/lcd_f15_gif16.bin` (sha256 `9434b0cb…874e3`) |
| Name in `lcd_recover.py` | `f14-gif16` | `f15-gif16` |
| Changed bytes | 99, all inside 0x982c-0x989e | the same 99 |

The source is `gif16.s`, assembled by `build_patch.py`, which pins both patched hashes.

## Which base

F1.5 differs from F1.4 in 8 bytes, none of them in the GIF handler:

- the version byte, 0x14 to 0x15, at 0x803e and 0x916c;
- three wait limits raised from 300 ms to 2000 ms (0xb782, 0xb9ca, 0xba4c): the status poll
  after every flash erase and page program, and two waits of the DMA flash read.

So the two patched images differ in exactly those 8 bytes. The F1.5 one is the one to use
(chosen on 2026-11-22):

- On F1.4 a 4 KB erase that takes longer than 300 ms makes `main` return (0xd09a to
  0xd15a), after which the chip almost certainly resets (`../f14/REPORT.md`). A full-length
  GIF needs about 1,280 such erases. They were measured at about 30 ms each on this panel,
  but F1.5's 2000 ms leaves a real margin.
- The write shows on the panel. The version byte's lowest bit has to go from 0 to 1, which
  only an erase can do. A panel that reports 1.5 afterwards has had at least the flash page
  holding that byte (0x803e) erased and programmed, and one erase command covers the whole
  image. Had nothing been erased, the firmware would not start (if the bootloader checks the
  CRC) or would report 1.4 with a scrambled GIF handler. A patched F1.4 reports 1.4 like the
  official one, so its write cannot be told from no write.

One thing F1.5 makes worse, and only when the flash chip stops answering: its two read waits
can now last as long as the watchdog period without feeding the watchdog, so a hung flash
read may end in a watchdog reset where F1.4 gave up after 300 ms.

What spoke for F1.4 at the time was only that every test on the panel had run on it, and
that the upload code selected the two-pass method for 1.5 from the analysis of the image,
not from a run. Since 2026-11-26 two uploads have run on the patched F1.5.

## How it works

- The frame byte at 0x20000021 is shared by every display mode. Mode changes (E5, E6),
  F2 END, the carousel and the main loop write 1 into it to restart an animation; the demo
  stepper writes 0; the built-in screens and the demo animation count their own frames in it.
- The patched handler keeps the GIF's frame number in a 16-bit variable at 0x20003c10. That
  address is above everything the firmware uses: `.data`, `.bss`, heap and stack end at
  0x20003b10.
- For the GIF handler the shared byte becomes a restart request. Each time the handler runs,
  any value other than 0xFF is taken as "continue from this frame", copied into the 16-bit
  variable and replaced by 0xFF. Every other user of the byte keeps working unchanged. The
  start-up code sets the byte to 1, so the first call always takes a request and the
  variable's power-on content is never used.
- The rest is the original routine: the same calls in the same order, and the same latch,
  bank, chip-select, frame-timer and loop-flag behaviour.

The routines the handler calls already take a 16-bit frame number: the draw wrapper at
0x9bf6 does `uxth` on it, and the validate routine (0x1c78) and frame-table loader (0x68c4)
compute the flash address with 32-bit arithmetic. The frame count is already 16 bits
everywhere: in RAM (0x20000076), in its rollback copy, in the saved config and in the F1
upload header (bytes 14-15).

## Evidence

Run these from this directory; each prints its result.

| Command | What it shows |
|---|---|
| `python3 -I build_patch.py` | Builds the image; checks that the patch makes the same four calls in the same order and never branches out of the handler; prints the changed range, both hashes and the old and new handler listings. |
| `python3 -I emu_test.py` | Runs both handlers in a Cortex-M3 emulator, on the image file in `out/`. (1) For 0-255 frames the patched handler makes the same calls and leaves the same state as the original over 407 random scenarios; only the shared byte differs. (2) For up to 65,535 frames it plays 1..count-1 and wraps to 1. (3) The firmware's validate and loader routines read the right flash address for frames above 255. (4) The firmware's own start-up code leaves the shared byte at 1 and writes nothing above 0x20003b0f. (5) A restart request written during a call is honoured. |
| `python3 -I find_frame_users.py` | Finds the instructions that touch the shared frame byte or the loop flag, which is how the users above were found. |

Notes on the last listing:

- 0x6f0e, 0x729a and 0x7660 read the shared byte inside the built-in animation decoders
  (0x6e40, 0x71cc, 0x7560). They compute addresses of the built-in art on flash chip 1 and
  are reached from the mode 1-3 decoders (0x3d24, 0x3da8, 0x3e2c), not from the GIF path.
- 0xbb30 is a false positive: that function is the vendor library's `SPI_Init`, and its
  base register is a caller-supplied struct. The scan attributes the constants of the next
  function to it because that one starts with a `push` without `lr`.
- The six leftover lines are table data decoded as code (0x100c, 0x10f0, 0xf26e, 0xf270)
  and decoder routines whose base register is a pointer argument (0x6c8a, 0x792e).

### Independent review

A second agent reviewed the patch from the binary. Its check scripts are in `../review/`:
its own disassembly, a second scan for users of the shared byte by a different method, an
emulation of the whole GIF draw path with only the SPI flash stubbed (frames up to 65,534),
and an emulation of the upload frames through the firmware's own I2C parser. It found the
patched handler correct. For GIFs of 255 frames or fewer it found no difference from the
original apart from the ones listed under "Known differences and limits". Its findings on the
upload code and on the flashing plan below have been applied.

Later reviews, each with its report in `../review/`:

| Report | What it covers | Outcome |
|---|---|---|
| `FLASH_SCRIPT_REVIEW.md` | `local/lcd_recover.py`, three rounds | all items fixed |
| `F15_BASE_REVIEW.md` | the patch built on F1.5 | the image is right; nothing blocks the write |
| `FABLE_REVIEW.md` | all of the work and the plan | led to the shared `TwoPassUpload`, the version verdict after a write, the erase test image and the numbered GIF |
| `UPLOAD_CHECKS_REVIEW.md` | those upload checks, against the firmware | they work as claimed; the erase test image must report 1.6 |
| `FABLE_REVIEW_2.md` | all of it again, with the real upload code run against the emulated patched image | would write `f14-erase-test`, then `f15-gif16`, then run both uploads |
| `ROUND2_FIXES_REVIEW.md` | the edits made after that report | the same answer; one regression outside the plan's path, not fixed yet (`docs/long-gifs-on-stealth-ice.md`, "Known problems") |

## Known differences and limits

- While a GIF plays, the shared byte reads 0xFF instead of the current frame. Nothing reads
  it in GIF mode. If a built-in screen starts without a restart request after GIF mode (the
  0x77 demo command, or an F1 header with byte 18 = 1, lead there), it draws one out-of-range
  frame and then wraps. The original does the same with the last GIF frame number.
- A restart request that the I2C interrupt writes between the handler's read of the shared
  byte (0x985a) and its write of 0xFF (0x9864), a window of a few instructions, is lost. The
  original has the same kind of window around its own read-modify-write.
- A request that arrives while a frame is being drawn restarts at frame 1; the original
  would continue at frame 2.
- Other limits stay: the frame delay is 8 bits (at most 255 ms), and a GIF, together with
  the sectors the firmware erases for it, must fit in one 16 MB flash bank (a payload of at
  most 0xFFFEFF bytes). The host tool refuses larger payloads.

## What is not proven

- That every single frame above 255 is drawn right. The emulators execute the handler and
  the draw path, not the display or the SPI flash, and nothing reads the panel's flash
  back. What there is: on the panel the patched handler has run since 2026-11-26 with GIFs
  of 239, 300 and 2,137 frames, the firmware kept answering with its version and mode, and
  the owner watched the 2,137-frame song (3:38) and reported that it plays to its end with
  no problem. A stock firmware would have returned to frame 0 after frame 255.
- That RAM exists at 0x20003c10 was inferred beforehand: the firmware itself uses RAM up to
  0x20003b10, so the chip has at least 16 KB. That the song plays past frame 255 agrees
  with it: the frame number is kept at that address.
- Nothing is known about the bootloader, which is not in the image: how it checks the
  header, or whether it erases beyond 0xEFFF (the image runs to 0xF3D7; the flash sequence
  copies the vendor updater's fixed erase range).

## Flashing it

Done on 2026-11-26, each write with the owner's explicit go-ahead: the erase test image,
then `f15-gif16`. What follows was written as the plan beforehand and is kept as the record
of why it was done this way; "Done so far" says how it went.

- **Tooling.** `aorus-lcd firmware flash` accepts only the F1.3 image for the RTX 5090
  MASTER, so it refuses this card. `local/lcd_recover.py` flashes this card and accepts five
  images by hash: the official F1.4 and F1.5, the patched ones as `--image f14-gif16` and
  `--image f15-gif16`, and the erase test image described below. After a write it compares
  the version the panel reports with the one the image should report. An image holds no
  checksum of itself (0x1020-0x1027 are 0xFF); the tool computes the header and sends it
  separately. The flash plan of a patched image
  differs from the plan of its official base in 16 of 14,600 bus operations: the header (CRC
  0x4560 becomes 0xc560 for F1.4, 0x3ba1 becomes 0xbba1 for F1.5) and the 15 eight-byte data
  chunks that cover 0x9828-0x989f. Against the official F1.4, the plan of `f15-gif16`
  differs in 21 operations.
- **Done so far.** On 2026-11-22 the official F1.4 was written over itself with
  `lcd_recover.py flash --image f14 --yes`, the first full write on this card with these
  tools: 7,297 bus writes in 24 s, no power-off beforehand, the firmware started and reports
  1.4 (`local/lcd_recover.log`). After the write the panel was in its boot mode until
  `aorus-lcd mode 5` selected the GIF again. On 2026-11-26 the erase test image was written
  the same way (28 s; the panel then reported 1.6, so the erase works), and three minutes
  later `f15-gif16` (29 s; the panel then reported 1.5). In both writes the bootloader
  answered `01 5a fe a5` to all 7,297 status requests (`local/flash_erase_test.out`,
  `local/flash_f15_gif16.out`). Then, with `local/upload_twopass.py`, a numbered GIF of 300
  frames and the whole song of 2,137 frames were uploaded, each ending in `RESULT: ok`.
- **Order.** The official F1.4 first (`lcd_recover.py flash --image f14 --yes`), then the
  erase test image (`--image f14-erase-test`), then the patched image
  (`--image f15-gif16`); all three are done. The first write does not change the panel's
  behaviour. It proves the
  path on this card except for the erase: entering the bootloader, a bootloader session of
  many seconds, every write and status poll, the header, and the start of a freshly written
  image.
- **The erase test image** (`build_erase_test.py`, `out/lcd_f14_erase_test.bin`) is the
  official F1.4 with four bytes of the version handler changed, every changed bit from 0 to
  1, and the same CRC16. Without an erase, writing it changes nothing and the panel still
  reports 1.4; with a working erase the panel reports 1.6. Either way it runs a firmware
  that behaves like F1.4. So the erase is tested before the first write that would be
  harmed by its absence. It reports 1.6 rather than 1.5 so that the patched F1.5 written
  after it can still be told apart: without an erase that write would leave version byte
  0x16 AND 0x15, which reads 1.4. The image is for this test only: it is F1.4 code under
  another version number, and the upload code does not take 1.6 for a firmware it knows.
- **The erase is first needed by the patched image.** Programming flash only turns 1 bits
  into 0. F1.4 written over itself needs no bit to go the other way, so that write looks the
  same whether or not the erase works. Over F1.4, `f15-gif16` needs 187 bits in 82 bytes,
  and 7 header bits, to go from 0 to 1 (`f14-gif16`: 176 bits in 77 bytes, and 1 header bit).
  If the erase did nothing, the result would be a mix of both images with a wrong checksum,
  and writing F1.4 again could not repair it. After the write the version tells which
  happened: 1.5 means the erase worked. Evidence beforehand that the erase works:
  - This card's own updater sends the same command. `GvLcdFwUpdate.dll` from the STEALTH ICE
    F1.4 updater builds `0x8203`, length 12, range 0x1000-0xEFFF at file offset 0x2a03, and
    the program command `0x8204` from 0x1000 at 0x3068.
  - Gigabyte's own update from 1.4 to 1.5 needs the erase too (11 bits in 5 bytes).
  - The same tool code updated an RTX 5090 MASTER from 1.1 to 1.3 (aorus-lcd-extras).
- **Power.** Gigabyte's notes ask for a full power-off and on before an update and give no
  reason. Nothing found in the firmware or in the write sequence depends on it.
  - To enter the bootloader the running firmware resets the chip: 0xFAB2 to the mailbox at
    0x20000000, then SYSRESETREQ (0x1d60-0x1d78). That resets the core and most peripherals.
    RAM (the mailbox included), the reset flags and the backup domain keep their content.
  - The firmware's start-up treats only one kind of reset differently, a watchdog reset
    (next point). The bootloader's side cannot be checked: it is not in the image.
  - The same entry and return, without the erase, worked on this card on 2026-11-21 with no
    power-off since boot.
  - A stalled I2C bus needs a power-off to clear, whether or not there was one before the
    write. `lcd_recover.py check` right before the write confirms that the bus works.
- **After a watchdog reset** the firmware latches the custom GIF off if saved-config byte
  +0xE0 (0x20000055) is 0 (0xcc9c-0xccb6; it clears the reset flag there). How the bootloader
  starts the firmware is not known. If the GIF does not play after a write, an upload clears
  the latch (F2 END).
- **The mailbox.** Nothing in the firmware clears 0xFAB2 from the mailbox. If the bootloader
  does not clear it either (unknown), a later HardFault or watchdog reset ends in the
  bootloader, not in the firmware, until the next power-off. The panel is then dark and
  `lcd_recover.py restart --yes` starts the firmware again.
- **Why a bad handler would be recoverable.** The bootloader (0x0000-0x0fff) is never
  erased, and a HardFault resets the chip (into the firmware or, as above, into the
  bootloader). The handler only runs when GIF mode is selected. After a reset the firmware
  reports its saved mode while its boot animation runs, without running that mode's handler,
  and then stays in a boot mode (raw mode 11, or 7 if the LCD was saved as off) until
  something selects a mode: the first E3 sensor frame re-applies the saved config, an E5 can
  select GIF mode directly (the service and the CLI send one before an upload), and a
  carousel that contains the GIF runs the handler too. So if GIF mode misbehaves: stop the aorus-lcd
  service, send nothing that selects GIF mode, and flash the official image again
  (`lcd_recover.py flash --image f14 --yes` enters the bootloader itself). Alternatively send
  E5 for text mode followed by AA (save), so the saved mode is no longer GIF.
- **If a write stops half way** (a bus error, Ctrl-C, a status that never turns ready), the
  script logs how many bus writes were done and what to do next. The panel is then dark in
  its bootloader. Whether the bootloader accepts a new erase command in the middle of a
  program sequence is not known.
- **What could still go wrong** is the flashing path itself, not the patch:
  - the erase, as described above;
  - the bootloader's bus stall if it is read while idle, which only a full power-off clears
    (the script never does that; `tests/test_lcd_recover.py` counts such reads);
  - the part of the image above 0xEFFF (0xF000-0xF3D7: the end of the code and the `.data`
    initialiser), which lies outside the erase range. The F1.4 write is harmless there only
    if the panel already holds this build of F1.4, which cannot be read back. Both patched
    images have the same bytes there as F1.4 (F1.4 and F1.5 are equal above 0xEFFF, and the
    patch changes only 0x982c-0x989e). So once F1.4 has been written and has started, a
    patched image's bytes there are the ones the panel holds, provided the bootloader checks
    the CRC or the panel already held this F1.4.
