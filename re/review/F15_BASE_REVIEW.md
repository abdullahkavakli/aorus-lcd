# Review: the long-GIF patch on F1.5 (`f15-gif16`) before it is written

Date: 2026-11-22. Read-only; nothing touched the bus, and the md5 of `local/lcd_recover.log` was the same before and after my runs. Tags: **[V]** = verified (ran or disassembled), **[I]** = inferred.

## Verdicts

- **A. Image:** correct.
  - `lcd_f15_gif16.bin` is the official F1.5 with the same 99 handler bytes as `lcd_f14_gif16.bin`, and nothing else [V].
  - Compared with the F1.4 now on the panel, its plan differs in 21 of 14,600 operations.
  - **It is the first write on this card that depends on the erase.**
- **B. The 8 bytes:**
  - Two are the version (0x14 → 0x15).
  - Six raise one shared 1 ms countdown from 300 to 2000 in the three SPI-NOR waits: read setup, DMA-read completion, and the busy-poll after erase or program.
  - In normal operation nothing comes near 300 ms. The 4 KB erase gets real margin. The read and DMA waits gain a fault-only interaction with the watchdog.
  - None of the earlier conclusions about the patch depend on the F1.4 values.
- **C. README claims:**
  - (1) "`main` returns" is verified; "the chip resets" is only inferred.
  - (2) is true for the page that holds the version byte, not for the whole image. Without an erase, the panel would either not start or report 1.4.
- **D. Host side on 1.5:** every firmware behaviour the two-pass method relies on is byte-identical, except the version byte in the two D6 replies and the busy-poll limit inside each erase [V].
- **E. Big upload:** every size and counter fits, on both host and firmware. Two host-side gaps can make it **look successful when it is not** (findings 1 and 2).
- **F. Readability:** clean. Three nits.

## Findings, by severity

### 1. Medium: a panel reset during the erase pass looks like a finished erase [V host code, I firmware state]
- `wait_until_erased` (`local/upload_twopass.py:113-135`) asks for D7 through `flash_job` (98-111), which swallows up to 4 failed queries with 1.5 s pauses.
- After a reset the firmware re-initialises its RAM, so its flash job reads idle [I]. Exactly that reply means "erase finished" to the script (line 125). `saw_erasing` is already True from earlier polls, so the sanity check at 133 passes.
- The data pass then programs into a partly erased bank: the GIF is corrupt and the result line is still `RESULT: ok`. `Panel._wait_erased` (`aorus_lcd/panel.py:247-277`) has the same gap.
- On F1.5 a reset here is unlikely: the busy-poll feeds the watchdog, and a 4 KB erase would have to exceed 2 s. But this is a 1,280-erase pass, ten times longer than any so far.
- **Fix, cheap and safe:** abort the upload if *any* D7 query failed during the erase poll. Nothing has been sent to the data area yet, and the bank on screen is untouched. Optionally also abort if the erase took far less than the ~30 ms per sector measured on this panel.

### 2. Medium: `RESULT: ok` only means "no write was NACKed" [V code, I likelihood]
- `main()` (upload_twopass.py:260-270) logs the after-state and the D8 bank, but decides success only from `failed_chunk is None`.
- If the panel silently leaves upload mode during the roughly 6-minute data pass, every later chunk runs as a command and the script still prints `RESULT: ok`. The 30 s idle rollback fires after any gap of 30 s or more between chunks, for example a stalled or suspended host process.
- For this payload the dry run shows what would then run [V]: 5 chunks as F1 erase headers (erasing at arbitrary addresses, including the chip with the built-in art), 19 as 77 (demo latch), 29 as AA (config save), 4 as E8 and 4 as F9.
- **Fix:**
  - stop the data pass if the gap since the previous chunk exceeds about 20 s (the panel will have rolled back);
  - report success only if D8 shows the bank flipped. It did in every earlier successful two-pass upload: `d8 02 02 01` → `d8 01 01 02` in `local/upload_twopass.log` [V].

### 3. Medium-low: this write is the first that needs the erase, and "1.5" proves it only for one page [V]
- From the F1.4 on the panel to `f15-gif16`:
  - 187 bits in 82 bytes, plus 7 header bits, must go from 0 to 1.
  - The `flash --image f14` run proved everything except this (FLASH_SCRIPT_REVIEW finding 2).
- A version of 1.5 afterwards proves only that the page holding 0x803e (the D6 reply immediate in command mode) was erased and reprogrammed. The handler bytes (0x9828-0x989f) and the wait limits sit in other pages.
- A single erase command that cleared only some pages is implausible. If the bootloader checks the CRC, a successful start covers every byte.
- **If the erase did not happen at all**, no image written afterwards could repair the panel.

### 4. Low: the README says the chip resets; that is inferred (claim C1)
- What is verified:
  - The 4 KB erase (0xb910) returns 0 when the busy-poll at 0xba44 times out (0xb970-0xb976).
  - The upload worker, which lives inside `main`, branches on that at 0xd09e to `main`'s epilogue at 0xd15a (`pop {r4-r11, ip, pc}`).
  - `main` was entered by the `bl` at 0x170c, so it "returns" to 0x1710 and falls into the LZ decompressor at 0x1718, with r0 = 0. r1 is the countdown, which the ISR stops at 0 (0x1834). So the first store goes to address 0, which is flash.
- A bus fault, then the HardFault handler (0x7c60), then SYSRESETREQ, is likely; a watchdog reset is likely otherwise. Neither is proven [I]; `re/f14/REPORT.md:425` already lists this as undetermined.
- Either way the upload is abandoned mid-erase. Suggested wording: "makes `main` return; the chip then almost certainly resets".

### 5. Low: in a hung transfer, F1.5's longer read waits can now hit the watchdog first [V code, I timing]
- The read-setup waits (0xb760, re-armed at 0xb784/0xb7f2/0xb816) and the DMA-complete wait (0xb9c4, 30 callers in the decoders at 0x4056-0x7b8e) do not feed the watchdog.
- At 2000 ms they are as long as the watchdog period: MR0 = 0x1A7D0 gives a reload of 2000 counts, about 2 s, though the tick rate is inferred.
- So if the SPI or DMA ever hangs:
  - F1.5 may reset the chip, after which the GIF-latch rule of 0xcc9c applies;
  - F1.4 gave up after 300 ms and drew a bad frame.
- Fault-only. Neither outcome is clearly worse.

### 6. Readability nits (F)
- `build_patch.py:140-143` prints both listings from `official`/`patched` left over from the last loop iteration. It is correct only because line 139 asserts that every base has the same handler. Take the pair from `handlers` instead.
- The patched hashes are pinned twice: `build_patch.BASES` for the build and `lcd_recover.IMAGES` for the write. They match today [V]. A one-line test comparing them would stop them drifting apart.
- `emu_test.py`'s "Not covered" should say that the flash leaves (0xb54c, 0xb49c) are stubbed, so the three changed F1.5 waits never run in the emulator.

## A. Image and plans [V, `re/review/flashcheck_plan.py`-style checks]
- `lcd_f15_gif16.bin` (9434b0cb…) differs from `re/f15/lcd_f15.bin` (= `firmware/extracted_f15/AP1`, 9b2f1f86…) in 99 bytes, all at 0x982c-0x989e. Those bytes are identical to the ones in `lcd_f14_gif16.bin`.
- The original handler is identical in F1.4 and F1.5.
- `lcd_f14_gif16` and `lcd_f15_gif16` differ in exactly the 8 F1.4/F1.5 bytes.

| Plan for `f15-gif16` vs | Ops that differ (of 14,600) | Which |
|---|---|---|
| official F1.5 | 16 | header + 15 chunks 0x9828-0x989f |
| F1.4 on the panel | 21 | header + chunks 0x8038, 0x9168, 0xb780, 0xb9c8, 0xba48 + the same 15 |

- Header `a1 bb 0c 1a b0 e3 00 00` (CRC 0xbba1); bytes 0x1020-0x1027 of the image are 0xFF.
- The dry run of the upload passes `upload_problem`. F1 pass 1/2 carry 20,478 chunks (0x4ffe), 2,137 frames (0x0859), 102 ms, and erase mode 1 then 0.

## B. What the three limits are [V unless marked]
All three load the 1 ms countdown at 0x200000FE (u16, decremented by the BFTM ISR while non-zero, 0x1830-0x1838) with 0x12c (300) in F1.4 and 0x7d0 (2000) in F1.5.

| Address | Function | What it bounds | Feeds the WDT | On timeout |
|---|---|---|---|---|
| 0xb780 | 0xb760, SPI fast read 0x3B, 4-byte address, ≤16 KB, starts the DMA (sets 0x20000306) | each SPI flag wait (0xbaf8) | no | returns 0 |
| 0xb9c8 | 0xb9c4, wait for the DMA read, then release chip select | DMA-done flag | no | returns 0, chip select stays asserted |
| 0xba4a | 0xba44, RDSR (0x05) busy-poll | after page program (0xb6cc→0xb74a, result ignored), 64 KB erase (0xb4d0→0xb530, ignored), 4 KB erase (0xb910→0xb970, returned) | yes (0xba6c) | returns 0, chip select stays asserted |

- **Measured times:** reads, page programs (about 3 ms at most per datasheets [I]) and the 4 KB erases measured on this panel (29-32 ms, `local/upload_twopass.log`) are far below 300 ms. So in normal operation F1.5 behaves exactly like F1.4.
- **Better:**
  - A 4 KB erase between 300 and 2000 ms no longer ends the upload by returning from `main`.
  - A 64 KB erase (not used by the two-pass method) no longer times out with chip select asserted.
- **Fault-only change:** finding 5.
- **Earlier patch conclusions are unaffected:** the handler and every routine it calls are byte-identical. The only changed bytes on its path are the three constants inside the flash-read code, which the emulator stubs and which the patch does not touch [V bytes, I "nothing depends"].
- **Emulator:** `emu_test.py` passed for both bases (see "Emulator run").

## C. The two README claims
- **(1)** See finding 4: `main` returns [V]; the reset is [I].
- **(2)** The version is the immediate in the D6 replies: `movs r1, #0x14` at 0x803e (command mode) and 0x916c (the D6 reply in upload mode). The host reads it as `reply[1]` (`protocol.parse_firmware`, 0x15 → "1.5"). Its lowest bit must go from 0 to 1, so "1.5" proves the erase of that page (finding 3).
- **Without any erase:**
  - The panel would hold the AND of the two images.
  - The header would read `20 01 0c 1a b0 e3 00 00` against a data CRC of 0xb165.
  - If the bootloader checks the CRC, the firmware does not start and there is no version to read: `flash` ends with "the image was written but the firmware did NOT start; the bootloader answers at 0x22".
  - If it does not check, the firmware starts and **reports 1.4** (0x14 & 0x15), with a scrambled GIF handler and scrambled wait limits.

## D. Two-pass behaviours on 1.5 [V]
All of these contain none of the 8 differing bytes:
- the F1 handler, including byte 17 and the 16-bit sector count at 0x7f14-0x7f24;
- the `11 … AB CD EF` exit;
- D7;
- the upload-mode D6 path;
- the 30 s rollback gate;
- the upload worker.

The differences are only:
- the version byte in the two D6 replies, while the host checks D6 by `reply[0]` alone;
- the busy-poll limit inside each erase and program.

`TWO_PASS_FIRMWARE` and `parse_firmware` handle "1.5".

## E. Sizes for the big upload [V]
- **Payload:** 5,242,152 B → 20,478 chunks → 1,280 sectors (5,242,880 B erased, under the 16 MB bank).
- **Firmware widths:** the chunk count is u32 in the header and in the firmware. The sector count is `(chunks << 8) / 0x1000 + 1`, stored as u16 at 0x20000316 (0x7f14-0x7f24, decremented at 0xd03e). The frame count is u16. Frame-table end offsets are u32 (`protocol.frame_table`).
- **Host budgets:**
  - erase deadline max(20, 1280 × 0.5) = 640 s, against about 40 s expected;
  - `Panel._wait_erased` allows 2,133 polls;
  - the data pass takes about 6 min at the 17.7 ms per chunk of the last upload.
- **No other size or time limit** sized for small uploads was found on either side.
- **Logging:** `upload_twopass.Logger` is unguarded, so an output or disk error mid-pass would end the run. The panel then rolls back after 30 s (old GIF, new count and delay, as documented). Running it detached with output to a file, as planned, covers this.
- **Service:** stop it during the upload. It would only block on the lock, but any query in data mode kills the upload.

## Emulator run
`python3 -I emu_test.py` [V]: all five checks passed for both F1.4 and F1.5 ("ALL CHECKS PASSED", exit 0). The F1.5 results match the F1.4 ones line for line. The test also confirms that the image file in `out/` equals a fresh build. (The 2,137-frame GIF is not one of the counts tested, but 2,190 and 65,535 are.)

## Could not determine
- **Bootloader:** whether it checks the CRC (this decides between "no start" and "reports 1.4" without an erase).
- **Watchdog:** its exact tick rate.
- **Main's return:** what returning from `main` does after the first store.
- **After a reset:** whether the firmware's D7 really reads idle (likely, since the RAM is re-initialised).
- **The panel's SPI-NOR part:** its erase time limits.

## Scripts (in `re/review/`, none opens a device)
- `f15check_waits.py`: disassembles the three wait functions and lists their callers.
- `f15check_dryrun.py`: runs `upload_twopass.py --dry-run` under an audit guard and counts command-like chunks. Its log goes to the scratchpad.
- `flashcheck_round2.py guard-pytest`: 18 tests passed; the guard blocked nothing.
