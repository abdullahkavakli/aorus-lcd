# Review: `local/lcd_recover.py flash` before its first full write

Date: 2026-11-22. Read-only; nothing touched the bus. Tags: **[V]** = verified (ran or disassembled), **[I]** = inferred.

## Verdicts

- **A. Wrapper:** the wrong image cannot be written, and nothing reaches the bus before the card, hash and `--yes` checks. Nothing reads the bootloader while it is idle. One gap should be fixed before the first full write: a bus error or Ctrl-C in the middle of the write ends in a Python traceback. The log gets no line about it, and the user gets no next step.
- **B. Plans:** match the README exactly. Each plan has 14,600 operations, and 16 differ: the header block and the 15 data chunks covering 0x9828-0x989f. The length field, the version bytes and the shape of the plan are unchanged. Neither image checks itself.
- **C. Warm sequence:** the app's start-up treats one kind of reset differently: after a watchdog reset it can latch the GIF off. Nothing in the app is a hazard that powering off beforehand would remove. Writing F1.4 over itself proves the whole path *except the erase*, which only the gif16 write depends on.
- **D. README "If it is ever flashed":** mostly matches the code and the binary. Four statements need fixing: the "no state survives" and stall sentences under Power, the Order bullet's "proves the flashing path", and the missing condition in "After a warm start".

## Findings, by severity

### 1. Medium: a bus error or Ctrl-C mid-write escapes as an unlogged traceback [V]
- `firmware.execute` (`aorus_lcd/firmware.py:150`) does not guard `transport.write`. `NvRmTransport.write` raises `RmError` on a NACK (0x14) or timeout (0x65) (`transport/nvrm.py:216-218`).
- `RmError` is a `TransportError(OSError)` (`transport/base.py:11`), not a `TimeoutError`. So `except (update.UpdateError, TimeoutError)` at `local/lcd_recover.py:171` does not catch it. `KeyboardInterrupt` is not caught either.
- Simulated with a fake bus (`re/review/flashcheck_failures.py`): a NACK at bootloader write 3000 and a Ctrl-C at write 3000 both end in a traceback. The log's last line is "flashing … do not power off", with no failure line and no advice.
- Panel state in that case: in the bootloader and dark. The app region is erased from op 2 onward and partly programmed; the header (op 8) is already programmed.
- What comes next is not known. A re-run starts with a fresh erase command while the bootloader may still be expecting 10-byte chunks, and the bootloader is not in the image. If the error came from a stalled bus, only a power-off clears it.
- On a ~60 s, 100 kHz write, a NACK is the most likely way for it to fail.
- **Fix:** catch `OSError` (it already covers `TimeoutError`) and `KeyboardInterrupt` around the write. Log the failure, the number of the failing write, and what to do next.

### 2. Medium: writing F1.4 over itself does not exercise the erase [V]
- Programming flash can only turn 1 bits into 0.
  - F1.4 written over the same F1.4 needs no 0→1 bit anywhere. Its header `60 45 0c 1a b0 e3 00 00` is also identical to the one already on the panel, if the panel's F1.4 came with the same header.
  - gif16 needs 176 bits in 77 bytes, plus 1 header bit (0x45→0xC5), to go from 0 to 1.
- So the F1.4 run looks the same whether the erase works or does nothing, and gif16 is the first write that depends on it.
- If the erase did nothing, gif16 would leave the AND of both images, whose CRC is 0x6f96 while the header says 0x4560. Re-flashing f14 could not undo that; the bootloader would refuse the app, if it checks the CRC.
- Evidence that the erase works:
  - Gigabyte's own 1.4→1.5 update needs 11 such bits in 5 bytes [V].
  - The F1.3 write on the MASTER worked [third-party].
- The risk is low but not covered by the F1.4 run.
- **Options:** accept it knowingly. Or have the F1.4 run log the reply and elapsed time of the status poll after the erase (op 4) as weak evidence that the erase did something.

### 3. Medium-low: the bytes above 0xEFFF are assumed to match what the panel already holds [V for the layout, I for the risk]
- 0xF000-0xF3D7 lies outside the erase range. It holds the end of the code, the scatter-load table (0xF2A0) and the LZ-compressed `.data` initialiser (0xF2C0-0xF3D7, decompressed into 0x20000010 by 0x1718).
- If the bootloader honours 0xEFFF, the F1.4 run programs this area over whatever the panel holds. That is harmless only if the panel holds *this* F1.4 build there, which cannot be checked; the panel only reports "1.4".
- After a successful F1.4 run, gif16's tail is guaranteed to match, if the bootloader verifies the CRC.
- F1.4 and F1.5 are identical above 0xEFFF [V], so Gigabyte's own update says nothing about whether the bootloader erases beyond 0xEFFF.
- The config page 0xF800-0xFBFF is outside the erase range. If the bootloader erases more than it is asked to, the saved settings are lost and the firmware writes defaults (0xBB94).

### 4. Low-medium: the end of the flash is misreported [V by simulation]
- `update.flash` runs the start command (`plan_boot`) as part of the plan. If the last status poll gets no reply (for example, the bootloader starts the app before answering), the wrapper logs "FLASH DID NOT COMPLETE … run the same flash command again". In fact every byte went out and the firmware may be running.
- `cmd_restart` handles the same case correctly (`lcd_recover.py:136-137`).
- If the app does not start within 10 s (restart waits 15 s), the log gets two remedies.
  - One of them is "run `aorus-lcd firmware flash` with the same image" (`update.py:101-102`), and that tool refuses this card (`aorus_lcd/cli.py:235-245`).
- **Fix:** run `plan_flash(image)[:-3]` through `firmware.execute`, then reuse one shared "start the firmware and wait" helper for both `restart` and `flash`. `update.flash` adds nothing else.

### 5. Low: the log cannot show what it is cited for [V]
- `say()` writes only the time, not the date (`lcd_recover.py:56`). The README's "worked on this card on 2026-11-21" is consistent with the file times: `upload.log` was last written on 11-21 at 21:22, and the machine has been up since 2026-11-13 16:17. The log itself does not show the date.
- Refusals are raised as `SystemExit` messages without going through `say()`, so they are not logged. Example: log lines 18-19, the 21:47 `flash --image gif16` run, record no reason for stopping (it was the missing `--yes`).

### 6. Low: wrong statements in the README section
Details under D below.

### 7. Readability (`local/lcd_recover.py`)
- Line 52 opens the log at import, so importing the module has a side effect. A helper that logs and then exits would replace the bare `SystemExit`s and fix finding 5 as well.
- Line 156 hides a bus operation (`firmware.detect`) inside a log f-string. The flash path then pings 0x61 three times (lines 156 and 86, plus `update.enter_bootloader`). Harmless, but it hides what is sent.
- Lines 162-167: `last = [time.monotonic()]` is a mutable-cell trick; `nonlocal` would read better.
- `IMAGES` is a bare tuple whose "version" field holds "1.4 + long-GIF patch" for gif16. A small NamedTuple `(label, path, sha256)` would read better. `SIZE` is redundant with the pinned SHA-256 (harmless).
- `cmd_check` (lines 102-109) aborts if *any* image file is missing, even when you only care about f14.
- Lines 33-34 use `sys.path.append`, so an installed `aorus_lcd` would win over the project copy. None is installed today [V], but `insert(0, …)` removes the doubt.
- Docstring line 3 says "Two steps" above three commands.
- Line 140 says "the panel is in its bootloader" without checking.

### Checked and fine
- **Nothing is sent before the checks.** No bus I/O happens before the card, hash and `--yes` checks; the transport is opened only after them (lines 148-155) [V by code and simulation]. A one-bit change in the gif16 file is refused, and no transport is opened [V].
- **The bytes sent are the bytes checked.** They come from the same object that was hashed: no time-of-check gap, and the sequence equals `plan_flash(gif16)` byte for byte [V, simulation].
- **The pinned hashes match.**
  - `firmware/extracted_f14/AP`, `AP1` and `re/f14/lcd_f14.bin` are all dfdbb0bf…6fb9c.
  - `lcd_f14_gif16.bin` is 105d8d13…e2290d, the same as `build_patch.py:28`.
  - f15 matches its pinned hash.
- **No idle read of the bootloader.**
  - Only `firmware.poll` reads 0x22/0x23, and only right after its own `00 00 00 00` write in the same iteration. If that write fails, the read is skipped.
  - Everything else either pings (quick-write, `nvrm.py:229-238`) or reads 0x61.
  - In the simulation, the count of idle reads was 0 in the successful run and in every failure case.
  - The bootloader at 0x22 answered pings on 11-21 without a stall (log).
- **No other bus users seen.** No aorus-lcd service, OpenRGB or ddcutil process or unit is visible from this session. If the service is ever run in a container without host networking, `BusLock` does not keep it off the bus: stop it before flashing.

## B. Flash plans [V, `re/review/flashcheck_plan.py`]

| | f14 | gif16 |
|---|---|---|
| CRC16(app[0x28:]) | 0x4560 | 0xc560 |
| Header sent (0x1020-0x1027) | `60 45 0c 1a b0 e3 00 00` | `60 c5 0c 1a b0 e3 00 00` |
| Length field | 0xE3B0 | 0xE3B0 |
| Operations | 14,600: 7,298 writes, 7,298 polls, 4 sleeps (0.5/0.1/0.5/0.1 s) | same shape, same write lengths |

The writes are:
- erase header (4 B) and erase range 0x1000..0xEFFF (12 B);
- SubmitCRC for 0x1020..0x1027 (16 B), then the 130-byte header block;
- flash header (4 B) and flash range 0x1000..0xF3D7 (12 B);
- 7,291 data chunks of 8 B + CRC;
- the start command `02 81 fd 7e`.

16 operations differ:
- op 8, the header block, which also carries its own trailing CRC;
- ops 8729-8757, every second op: the 15 chunks covering 0x9828-0x989f. The image bytes that differ are 99, from 0x982c to 0x989e.

What the images carry about themselves:
- Image bytes 0x1020-0x1027 are 0xFF in both, so the header the bootloader programs there is not changed by the data written after it.
- No code in the image refers to 0x1020/0x1024/0x1028, to the length (0xE3B0/0xE3D8), to 0x1A0C, to a CRC polynomial, or to the CRC peripheral.
- The only literal near the image end is 0xF3D8, the source address of the zero-init entry in the scatter-load table, which does not read flash.
- The version bytes (F1.4 vs F1.5 differ at 0x803e and 0x916c) are untouched by the patch, so the panel reports 1.4 with either image.
- Nothing becomes inconsistent.

## C. From "app running" to "erase accepted"

**App side [V, disassembly]:**
1. The I2C ISR stores the 8 bytes `01 81 FE 7E 04 00 F1 CA`. The first byte also runs as the 01 "redraw" opcode, which is harmless.
2. On the next main-loop pass, 0x1CF0 checks that 8 bytes arrived and that the two halfwords are 0x8101 and its complement. It then:
   - sets 0x20000042 and 0x20000043 to 1;
   - queues `01 5A FE A5` and enables the TX interrupt (0x9330, I2C1 IER bit 17);
   - waits until the queue is empty and the NACK+STOP flag (0x20000098) is set, **without feeding the WDT**. If the host never reads the ack, the WDT resets the chip after about 2 s and the app restarts.
3. 0x1D58: I2C1 is disabled (CR bit 3, 0x7DA4).
4. 0x1D60: it writes 0x0000FAB2 to 0x20000000, then `AIRCR = 0x05FA0004 | PRIGROUP`, then waits for the reset.

**Host side [V, code]:** waits 0.1 s, reads 0x61 plainly until the ack, waits 0.5 s, then pings 0x61/0x22/0x23 every 50 ms until a bootloader answers (at most 5 s). Then the erase header and its status poll.

**Bootloader side** (not in the image):
- Observed on 11-21: it answered at 0x22 within about 0.6 s and accepted 8102.
- Never observed on this card: an erase, a program, or a session longer than about 1 s. A full write keeps the chip in the bootloader for about a minute.
- Whether the WDT the app set up (about 2 s, reset enabled) survives a system reset on this part is unknown. The vendor flow enters the bootloader the same way, so it must cope [I].

**Reset kind in the app's start-up:**
- **`BootProcess` (0x1160-0x11C6).** This is Holtek's stock routine [V code, I register names].
  - It tests the FMC registers 0x40080310-0x4008031C and bits 27:16 of 0x4008018C. If the test fails, it writes 0x05FA0004 to the mailbox and resets itself.
  - Otherwise, if the mailbox holds 0x05FA0004, it clears RSTCU flag bit 0 and the mailbox.
  - It never reads the reset flags or the value 0xFAB2. It depends only on fixed chip registers and its own marker.
- **Clock/WDT init (0xC260).** It does not depend on the reset kind.
  - It switches to HSI and waits before reprogramming the PLL, so it is safe from any clock state, including a direct jump from the bootloader.
  - It unlocks the WDT (0x35CA), disables it, and re-arms it with MR0 = 0x1A7D0. It reads no reset flags.
- **Scatter-load.** It re-initialises 0x20000010 and up on every start. 0x20000000-0x2000000F (the mailbox) is untouched.
- **`main`, 0xCC9C-0xCCB6.** This is the only reset-cause check: the helpers 0xB410/0xB400 have no other callers.
  - It tests RSTCU bit 2 (WDT reset), clears it, and sets the GIF latch 0x20000057 **only if 0x20000055 is 0**.
  - 0x20000055 is copied from saved-config byte +0xE0 at 0x39A2, inside 0x38AC, which `main` calls at 0xCBC4/0xCBD8 before 0xCC9C. That it is the "GIF slot valid" flag is inferred.
  - Neither SYSRESETREQ nor 8102 sets the WDT-reset bit by itself.

**What persists across the warm path [V that the app writes the mailbox only at 0x1192, 0x11BC and 0x1D60]:**
- Nothing in the app clears 0xFAB2. If the bootloader does not clear it either (unknown), every later HardFault (0x7C60 resets without touching the mailbox) or WDT reset lands in the bootloader instead of the app, until the next power-off. Nothing logged since the 11-21 restart shows whether this happens.
- This is not a hazard for the write. It changes only where a faulting gif16 handler would leave the panel: in the bootloader, which `flash --image f14` handles.

**Would a power-off beforehand remove a concrete hazard?** None was found.
- The inputs the bootloader most plausibly reads are the same warm or cold at the moment of entry [I]:
  - the mailbox, written fresh at 0x1D60;
  - the WDT-reset flag, cleared by the app at each start;
  - the system-reset flag, set by the entry reset either way;
  - the power-on flag, never cleared by the app.
- What a power-off would additionally reset cannot be seen from the image: the bootloader's own RAM, the backup domain, the GPU's I2C engine and possibly the WDT. The vendor gives no reason.
- A stall during the write needs a power-off afterwards whether or not there was one before. Running `check` right before the write confirms the bus works.
- With no power-off between the two writes, the gif16 write starts from an app that the bootloader started. The F1.4 write already starts from such an app, assuming no reset since 11-21, so the first write covers that.

**Is writing F1.4 over itself a proof of the path?**

| Proves | Does not prove |
|---|---|
| Entering the bootloader from a running app | That the erase works (finding 2) |
| A minute-long bootloader session at 100 kHz on this card | |
| All 7,298 writes and polls | |
| That the header is accepted | |
| Start-up of a freshly programmed image | |
| That the tail above 0xEFFF is consistent afterwards (if the bootloader checks the CRC) | |

## D. README "If it is ever flashed" (`re/patch/README.md:98-139`)

- **Tooling (102-109):** correct [V].
  - `cli.py:235-245` and `KNOWN_IMAGES` refuse this card.
  - The wrapper accepts three images by hash.
  - Bytes 0x1020-0x1027 are 0xFF.
  - "16 of 14,600", CRC 0x4560→0xc560 and chunks 0x9828-0x989f are all correct.
- **Order (110-112):** "it proves the flashing path" should say "everything except the erase", for the reason in finding 2.
- **Power (113-120):**
  - The addresses are right (0xFAB2, 0x20000000, SYSRESETREQ at 0x1D60-0x1D78).
  - "No state of the running firmware survives into the bootloader" is too strong. A system reset keeps SRAM (the mailbox *is* surviving state), the RSTCU flags, the backup domain, and possibly the WDT. Accurate version: the core and most peripherals are reset, and the app re-initialises its own RAM on start.
  - "A write always starts from the running firmware" is not true for a re-run after a failure, which starts in the bootloader.
  - "Without one beforehand, a stall during the write leaves the panel unusable until the machine is next powered off" implies a difference that does not exist. After a stall a power-off is needed either way.
- **After a warm start (121-124):** the addresses and the flag clearing are right [V]. It leaves out that the latch is set only when 0x20000055 (saved config +0xE0) is 0. It also triggers on a watchdog reset specifically, not on any warm start.
- **Why a bad handler would be recoverable (125-134):** consistent with the code: `flash --image f14` enters the bootloader from either state, and HardFault resets at 0x7C60. Add that after a HardFault the panel may come back in the bootloader rather than the app (the mailbox note in C).
- **What could still go wrong (135-139):** "written with the bytes it already holds" is guaranteed for gif16 only after a successful F1.4 run, and it is an assumption for the F1.4 run itself (finding 3). Worth adding:
  - the erase is first exercised by gif16 (finding 2);
  - a mid-write bus error currently ends in a traceback (finding 1).

## Could not determine
- **What the bootloader does:**
  - how it validates the app before starting it;
  - whether it erases past 0xEFFF;
  - whether it clears 0xFAB2;
  - how it starts the app (jump or reset);
  - whether it accepts a new erase in the middle of a FlashAP sequence;
  - what its status replies mean (only "non-zero = ready" is used);
  - why the vendor asks for a power-off.
- Whether the HT32's WDT survives SYSRESETREQ.
- Whether the panel's current flash above 0xEFFF is byte-identical to the extracted F1.4.

## Scripts (all in `re/review/`, none opens a device)
- `flashcheck_dis.py`: capstone disassembly with literal pools resolved, plus literal and user search.
- `flashcheck_plan.py`: compares the two plans and the images.
- `flashcheck_failures.py`: runs `cmd_flash` against a fake bus with failures injected. It loads the wrapper from a symlink farm whose path you pass as an argument, so its log goes there. The md5 of `local/lcd_recover.log` was the same before and after.

## Round 2 (2026-11-22, after the rewrite)

**Verdict: findings 1 and 4 are fixed; 5 and 7 are fixed apart from two small leftovers. The bytes sent are still exactly `plan_flash(image)`, and nothing new is sent before the checks. The README now matches the code and the binaries, with one condition missing. Two small gaps remain, and one of them can stop a write.**

Checked by:
- running `tests/test_lcd_recover.py` (14 passed) under an audit hook that blocks any open of `/dev/nvidia*` and `/dev/i2c*`, any `ioctl`, any socket `bind` and any open of `local/lcd_recover.log`. Nothing was blocked, and the md5 of the real log is unchanged;
- comparing a full bus trace against the plan (`re/review/flashcheck_round2.py`);
- disassembling the DLL with capstone.

### Status of each finding
| Finding | Status | Rests on |
|---|---|---|
| 1. Stopped write ends in an unlogged traceback | **Fixed** | `lcd_recover.py:248-252`. A NACK on write 1 logs "after 0 of 7297"; one on write 7297 logs "after 7296 of 7297"; both are followed by `AFTER_A_STOPPED_WRITE` and exit 1 [V]. |
| 4. End of the flash misreported | **Fixed** | `plan_without_start` (162-168) and the shared `start_firmware` (150-159). A missing reply to the start command counts as started once 0x61 answers; the "did NOT start" message no longer names `aorus-lcd` (254-257). `update.flash` is no longer used [V]. |
| 5. Log has no date; refusals not logged | **Mostly fixed** | `say()` adds the date (75), and `stop()` logs (81-84). Still unlogged tracebacks, all before any write: `find_gpu` (LookupError), a busy `BusLock`, a failing `open_transport`, and both bootloader addresses answering inside `update.enter_bootloader`. |
| 7. Readability | **Fixed** | Log opened per line (77). `Image` NamedTuple (51). `nonlocal` (234). `panel_state()` is called openly (106, 190, 205, 242). `check` goes on past an unusable image (180-182). `sys.path.insert(0, …)` (36-37). Docstring. |
| D. Order: "proves the flashing path" | **Fixed** | Now says "except for the erase". |
| D. Power: "no state survives" | **Fixed** | Now names RAM, the reset flags and the backup domain. |
| D. Power: "a write always starts from the running firmware" | **Fixed** | Removed. |
| D. Power: stall sentence | **Fixed** | Now says a power-off is needed either way. |
| D. After a warm start | **Fixed** | Retitled "After a watchdog reset"; adds the 0x20000055 (+0xE0) condition. |
| D. Recoverable / mailbox | **Fixed** | Matches the code: `restart --yes` works from the bootloader state via `enter_bootloader` (138-140). |
| D. What could still go wrong: tail | **Partly fixed** | "After a successful F1.4 write the patched image's bytes there are the ones the panel holds" holds only if the bootloader checks the CRC before starting the firmware (or the panel already held this F1.4 there). Add that condition. |

### Bytes sent [V]
For both f14 and gif16, the complete bootloader trace equals `firmware.plan_flash(image)` with each poll expanded to its status write and read: 21,894 transactions, the same as before the rewrite. There are no idle reads, the tests agree, and no transport is opened on a missing `--yes`, a different card or a changed image.

### Made worse, or still open
1. **A logging failure stops the write (low-medium) [V].** `say()` now runs inside the write, through the progress hook, and is not guarded. If the log cannot be written, or stdout breaks, `firmware.execute` aborts mid-write. Causes include a full disk, a removed directory, or a closed pipe from `| tee` or `| head`. The handler's own `say()` then raises again and ends in a traceback; I simulated this with the log path removed at write 5. The old version had the same weakness through `LOG.write`, so this is not new, but the write it stops is the one that matters. **Fix:** make `say()` never raise. **Operationally:** run the flash in tmux or screen, or under `nohup`. A dropped SSH session sends SIGHUP, which nothing catches and which kills the write without a log line.
2. **`panel_state()` catches only `RuntimeError` (low) [V].** A ping that returns an RM status other than NACK (for example 0x65, timeout) raises `RmError` and becomes a traceback. This matters in three places:
   - `check` after a stopped write, which is the documented next step. Simulated: `check` crashes instead of saying "nothing answers". Whether a stalled bus reports 0x14 or 0x65 is unknown.
   - the `describe(panel_state(...))` inside the post-write failure messages (211, 256);
   - the pings in `wait_for_app`.
   
   **Fix:** catch `OSError` in `panel_state` and report "the bus does not respond (…)".
3. **Messages (cosmetic):**
   - `AFTER_A_STOPPED_WRITE` says "Its firmware is incomplete" even when all 7,297 writes went out and only the last status poll never turned ready ("may be incomplete" would be exact).
   - It also does not check that the panel is "in its bootloader" when it prints that.
   - `check` reports "7298 bus writes" (with the start command) while `flash` reports 7297 (without it).
   - When a write stops before the erase, or the firmware does not start, `restart --yes` would be the lighter next step.
4. **Leftover from finding 5:** Ctrl-C during `enter_bootloader` or `start_firmware` is still a traceback. Nothing is half-written at those points.

### README's new claims
- **DLL [V].** In `firmware/extracted_f14/GvLcdFwUpdate.dll` (x64, sha256 de23086e…cb70):
  - File offset 0x2a03 is `mov eax, 0x8203`, inside the function at RVA 0x35f0. It sets length 0xC, start 0x1000 and end 0xEFFF, then calls the range helper at RVA 0x42B0.
  - File offset 0x3068 stores the start 0x1000 for `0x8204` (set at 0x3079): length 0xC, end = [RVA 0x242110] + 0xFFF, same helper.
  - That the global at RVA 0x242110 is the image length, and that this DLL came from the STEALTH ICE F1.4 package, I take from context; the directory name is the only support.
  - This shows the vendor relies on the same command, not that the erase works.
- **The rest:**
  - The bit counts (176 bits in 77 bytes plus 1 header bit; 11 in 5 for F1.5) [V, round 1].
  - The reset and mailbox facts, the 0x20000055 condition, and "If a write stops half way" match the code.
  - "1.1 → 1.3 on the MASTER" matches `extras/CLAUDE.md`.

### Not checked
Anything on the real bus: what the bootloader does, which RM status a stalled bus returns, and how a real terminal or pipe failure behaves.

## Round 3 (2026-11-22)

**Verdict: every item left open in Round 2 is fixed. The bytes sent are unchanged, the only new bus traffic is address-only pings, and no log message is untrue. One wording nit and one operating note remain.**

Checked by:
- `tests/test_lcd_recover.py`: 17 passed under the same audit guard. Nothing was blocked, and the md5 of `local/lcd_recover.log` is unchanged.
- The `re/review/flashcheck_round2.py trace` harness (below).

1. **Round 2 open items:**
   - **A logging failure no longer stops the write.** `say()` swallows `OSError`/`ValueError` from print and from the log write (74-86). With the log path removed at write 5, the write now completes all 7,298 writes and the firmware starts [V].
   - **`panel_state()` survives a ping error.** It turns an `OSError` from a ping into "nothing answers" and logs it (114-121). `check` with pings returning RM timeout 0x65 now ends normally [V]. `wait_for_app` is guarded (171-175), and `enter_bootloader` catches `RuntimeError` (156).
   - **`check` and `flash` agree.** Both count 7297 writes; `check` adds "then the start command" (201-204).
   - **Restart comes first.** Both "did NOT start" messages suggest `restart --yes` before a new flash (228-230, 274-276).
   - **Failures outside the write are logged.** `main()` logs any unexpected exception and turns a Ctrl-C into a logged stop (295-301).
   - **README.** The tail sentence now carries the CRC / same-F1.4 condition (`re/patch/README.md:163-168`).
2. **Bytes and bus operations:**
   - For both f14 and gif16, the full bootloader trace still equals the expansion of `plan_flash` (21,894 transactions), with 0 idle reads [V].
   - The only new traffic is the `panel_state()` pings after a stopped write (271) and in the failure messages. These are address-only quick-writes to 0x61, 0x22 and 0x23, never reads. They are the same pings `check` and a re-run of `flash` send first anyway. Whether a ping in the middle of a program sequence changes the bootloader's state is unknown, but the documented next step sends the same pings.
3. **Log messages:** none is untrue in the state where it prints.
   - Nit: when a write stops before the erase (fewer than 2 writes), `AFTER_A_STOPPED_WRITE` (66-71) implies the panel is not in its bootloader. It is in its bootloader, with intact firmware, and `restart --yes` would do. The line after it, "now the bootloader answers at 0x22", makes the state clear.
   - Operating note for the detached run (`setsid nohup … > file 2>&1 < /dev/null`): to abort it, send `kill -INT <pid>`, which gives the logged "WRITE STOPPED" path. A plain `kill` (SIGTERM) ends it with no log line. Detaching with `setsid nohup` already protects it from a lost session.
