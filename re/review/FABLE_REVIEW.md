# Second review (Fable 5.2): the patched firmware, the write, the large upload, the plan

Date: 2026-11-22, about 22:55 to 23:30. Read-only. Nothing I ran opened the bus; `local/lcd_recover.log`
and `local/upload_twopass.log` have the same md5 and time stamps as before. I formed my view from
the binaries and the code first and read the earlier reports afterwards.
Tags: **[V]** verified (I disassembled, ran or emulated it), **[I]** inferred.

## The two answers

**Would I write `f15-gif16` as planned? Yes.** The image is the official F1.5 plus the handler and
nothing else, the handler is correct in every path, and the write sequence is the vendor's. Two
things first, both free: the owner confirms by eye that the loop GIF plays now (after the F1.4
rewrite), and `check` runs right before. The one real risk is the known one, the erase. It can be
removed with one extra 25-second write (finding 6); whether that is worth it is the owner's call.

**Would I then run the upload as planned? Not as it is.** I found nothing in it that endangers the
panel, but two of the checks added at 22:55 do not show what they claim, and one will sometimes
stop a healthy upload. Before the 7-minute run:

1. The owner looks at the panel after the firmware write: the old 239-frame loop must play as before.
2. Fix the restart check and the success criterion (findings 1 to 3; three small changes, each
   backed by an emulation of the planned image).
3. Recommended: one small upload of more than 256 frames first (finding 5), so the patch and the
   large upload are not proven by the same single observation.

If the owner prefers to run it unchanged: read `RESULT: ok` as "everything was sent and the panel
switched banks", not as "the GIF arrived", watch the whole 3:39 once, and treat an abort at the end
of the erase as a probable false alarm (run it again).

## Verdicts

1. **Firmware patch:** correct. Nothing else in the firmware limits a GIF to 256 frames.
2. **Writing the firmware:** sound. The script should judge the version itself; what "1.5" proves is narrower than handoff.md says.
3. **Large upload:** every size and counter fits, on the host and in the firmware. Of the four new checks, one does not work (mode query), one misfires on a healthy panel (single failed erase query), one is weaker than described (bank switch), one is fine (20 s gap).
4. **Plan:** the order is right. It lacks two checkpoints by eye and proves the patch and the large upload with one observation.
5. **Documents:** mostly accurate. Six statements are untrue or too strong (finding 8).
6. **Readability:** good. The two-pass sequence exists twice and the fake panel models a restart wrongly.

## Findings, by severity

### 1. Medium: the mode query cannot detect a restart during the erase [V]
`local/upload_twopass.py:164-174` (`check_no_restart`), `aorus_lcd/panel.py:261-268`, README.md:64-67.

- The check assumes a restarted panel reports its boot mode. For the first seconds it reports the
  **saved** mode: start-up copies the saved mode into the raw mode (0x38b0-0x38b6) before I2C is
  switched on (0xcc6e), and only after the blocking 121-frame boot animation does the main loop set
  raw mode 11 (0xce90-0xced6).
- The project's own log shows it: `local/lcd_recover.log` 22:24:05, two seconds after "firmware is
  running", status says `'mode': 5`.
- The saved mode is GIF at that moment, because the first F1 saves the config after `set_mode(5)`.
  The query comes less than a second after the first D7 that answers idle, so it always falls
  inside the animation and always reads mode 5.
- The tests pass because the fake panel switches to boot mode at once
  (`tests/test_panel_daemon.py:120-121`; used by `tests/test_upload_twopass.py:55-59` and
  `test_panel_daemon.py:209-213`).
- What does protect today is the other new rule, "one failed D7 query ends the wait". Before I2C is
  on, `main` runs 5,000,000 delay-loop iterations (LCD reset, 0x9a52-0x9a72 calling 0xc986) [V],
  about 0.36 s at 96 MHz [I], plus the bootloader's own time (unknown). Polls are 0.31 s apart, so
  one should fail. The margin is thin.
- **A check that works, with what is already sent.** The D7 handler writes only reply bytes 0-1
  (0x8084-0x80a4); bytes 2-3 are left over from the previous reply, which in both code paths is the
  D8 bank query, whose last two bytes are never zero. The reply buffer (0x2000033c) is the first
  word of `.bss` and is zeroed at start-up. Emulated on the planned image
  (`fable_emu_upload.py`, part D): polls read `d7 01 02 01` after a D8 of `d8 02 02 01`, and
  `d7 00 00 00` after a restart. The three runs in `local/upload_twopass.log` show the same
  (`d7 01 02 01`, `d7 01 01 02`). So: require bytes 2-3 of every erase poll to equal bytes 2-3 of
  the D8 read before the upload.

### 2. Medium: `RESULT: ok` does not show that the data arrived [V by emulation]
`local/upload_twopass.py:270-285`, `aorus_lcd/panel.py:258-259`, README.md:67-68.

- F2 END switches the GIF bank whenever the mode saved at F2 BEGIN is GIF. It does so in upload mode
  with chunks missing (0x8fd0-0x90ee) and in command mode after the panel has left upload mode by
  itself (0x8d66-0x8da0). "It did not take the upload" is the wrong reading of an unchanged bank;
  a changed bank only shows that F2 END was parsed.
- **A lost chunk is invisible.** The interrupt copies each chunk into one staging buffer and sets
  "program pending" without looking whether the previous chunk was programmed (0x913a-0x9154); the
  main loop counts page programs, not chunks (0xd13c-0xd154). If the main loop is late once, one
  chunk is overwritten, everything after it lands 256 bytes early, and F2 END still switches banks.
  Emulated (`fable_emu_upload.py`, part B): after F2 END the state equals that of a good upload
  (bank 2, flags 2/1, mode 5, idle). I have no measure of how likely this is; 20,478 chunks is ten
  times the exposure so far [I].
- **A cheap check that catches it** (`fable_emu_before_end.py`): after the last chunk wait 0.3 s and
  send D8 before F2 END.

  | Panel state | D8 before F2 END | Then |
  |---|---|---|
  | every chunk programmed | `d8 <old bank> 01 01` | send F2 END |
  | a chunk was lost (still in upload mode) | `d6 15 01 02` | do not send F2 END; the panel rolls back and keeps the old GIF |
  | the panel rolled back earlier | the same D8 as before the upload (`d8 01 01 02` or `d8 02 02 01`) | do not send F2 END |

- Also free: after F2 END a good upload reads `d8 02 02 01` or `d8 01 01 02` (as in every logged
  run); after a rollback followed by F2 END both flags are 2 (`d8 02 02 02` or `d8 01 02 02`). The
  script compares only byte 1.
- Still invisible after both: wrong bytes inside a chunk (the protocol has no checksum) and a page
  program that failed. Only the owner's eyes cover those.

### 3. Medium-low: one failed erase query now aborts a healthy upload a few percent of the time [I]
`local/upload_twopass.py:142-144`, `aorus_lcd/panel.py:290-293`.

- When the erase ends in GIF mode the firmware saves its config at once (0xd0d4-0xd0de) [V]. By the
  project's own account (`re/f14/REPORT.md` summary item 5, the `flash_job` docstring) a frame on the bus
  during a save loses a byte and gets no reply. A poll frame is on the bus about 2 % of the time and
  the save lasts 9 ms or more, so roughly 5 % of uploads would hit it. Before 22:55 the script
  retried after 1.5 s; now it aborts.
- An abort there is harmless but not free: the other bank is erased, and the old GIF runs with the
  new frame count, so it stops after one pass (finding 8). The fix is to run the upload again.
- With the marker of finding 1 the retry can come back: a reply with the marker intact proves there
  was no restart.

### 4. Medium-low: the script does not judge the version, and "1.5" proves less than stated [V]
`local/lcd_recover.py:276-282`, handoff.md:86-87.

- `flash` prints the status and exits 0 whatever the version. Give each image its expected version,
  print the verdict and exit 1 on a mismatch.
- What each outcome shows:

  | Outcome | Meaning | Next |
  |---|---|---|
  | running, 1.5 | The page holding 0x803e was erased and the image runs. Every byte is covered only if the bootloader checks the CRC16 (unknown). The handler itself is shown only by frame 256 and later playing. | `mode 5`, owner looks |
  | running, 1.4 | No erase, and the bootloader does not check the CRC. The flash holds F1.4 with 79 bytes changed: a scrambled GIF handler. | **Do not send `mode 5`.** Stop. Not repairable with this tool. |
  | did NOT start, bootloader answers | CRC mismatch: no erase, or a programming error. | `restart --yes`, then the same flash once. If it repeats, the erase does not work. |
  | WRITE STOPPED | as documented | `check`, flash again |

- `firmware.poll` (`aorus_lcd/firmware.py:130-141`) takes any non-zero reply as "ready" and
  `execute` drops all replies but the last. The F1.4 run logged only the reply to the start
  command. Logging the distinct replies with their counts costs nothing and would show a chunk the
  bootloader rejected.

### 5. Low-medium: the plan proves two new things with one look [I]
handoff.md sections 4 and 5.

- After the write, three things are new at once: the handler on hardware, uploads on 1.5, and a
  payload ten times larger. If the video stops at 26 s or shows garbage, the plan cannot say which
  one failed.
- What I would do, in this order:
  1. Now: the owner confirms the loop plays after the F1.4 rewrite (still open in handoff.md:38).
  2. Write `f15-gif16`; version 1.5; `mode 5`; the owner confirms the same loop plays. That tests
     the handler with a GIF known to be good.
  3. Upload a small GIF of about 300 frames whose frames show their own number, inside the size
     range already proven (under 600 KB). The owner reads numbers above 255. That proves the patch
     and the two-pass upload on 1.5.
  4. The large upload. The owner watches all of it once, including the return to the start.
- Ask the owner between the write and the upload, not once for both: the rule in handoff.md:9-11 is
  a go-ahead per step, and step 2 needs the owner's eyes anyway.

### 6. Low: the erase risk can be removed before the patched write [V that it exists; no image built]
- An image exists that is official F1.4 with four bytes changed, all from 0 bits to 1 bits, all
  inside the D6 handler (0x803e 14→15, and the immediates at 0x804e, 0x805c, 0x8062, which fill
  reply bytes the handler never sends), with the **same CRC16 as F1.4** (0x4560).
  `fable_canary_exists.py` finds it; it writes no file.
- Written over the F1.4 on the panel: if the erase does nothing, flash and header stay exactly as
  they are and the panel still reports 1.4. If the erase works, it reports 1.5. Either way the
  firmware runs.
- Cost: one more reviewed image and one more 25-second write. Without it the plan stands as
  handoff.md section 6 describes: low probability, and a dark panel that Linux cannot repair.

### 7. Low: timing of the video was not measured [V code, I effect]
- The handler draws the current frame on every pass and moves on only when a draw ends with the
  timer at or past the delay (0x9874-0x9894). The real frame time is the delay rounded up to a
  whole number of draws, so the video may run slower than 102 ms per frame. Timing one pass of the
  present loop (nominal 24.1 s) would tell, before 7 minutes are spent on an upload.
- The GIF file has 2,129 frames of 100 ms and 8 holds of 200 to 1,900 ms. The panel plays all at
  102 ms, so moving parts run 2 % slow and the holds are cut. handoff.md states this. Keeping the
  2,190 source frames at 100 ms would be exact, for about 130 KB more [I].

### 8. Documents: statements that are untrue or too strong
- **README.md:64-67**, `panel.py:262-264`, `upload_twopass.py:165-166` and the log line "no restart
  during the erase": untrue in the window that matters (finding 1).
- **handoff.md:90**, `re/patch/README.md:185-187`: "after any reset the panel waits in a boot mode".
  It reports the saved mode first, for as long as the boot animation runs.
- **handoff.md:86-87**: "version 1.5 means the erase and the programming both worked". It shows the
  erase of one page and a running image (finding 4). `re/patch/README.md:37-42` has it right.
- **README.md:67-68**, `upload_twopass.py:277`, `panel.py:259`: the bank switch as proof that the
  upload was taken (finding 2).
- **handoff.md:139-140, README.md:80-81, `panel.py:17`**: "the previous GIF can be left playing with
  the new frame count". With a larger count (2,137 against 239) it plays one pass, reaches a frame
  that is not there and is switched off by the latch (0x986c to 0x989a); E5 does not clear the
  latch [V; `fable_emu_play.py` shows the latch for a frame past the end].
- **`re/patch/README.md:134`**: "accepts three images by hash"; it accepts four. README.md:301-302
  lists `lcd_recover.py` without the patched images.

### 9. Readability
- **Two copies of one sequence.** `TwoPassUpload` (script) and `Panel._stream_two_pass` each have
  their own wait loop, limits and checks; a test compares only the frames sent. The script could
  drive the `Panel` code with a logging callback.
- **`upload_twopass.py`:** `job` (the upload) next to `flash_job` (a D7 reply) and "flash job" (the
  panel's state) is hard to follow; `panel_state()` takes `job` only to reach its D7 helper;
  `doubts_after_upload` unpacks nested tuples where a small NamedTuple would read better;
  `flash_job()` sleeps 1.5 s before raising on its last attempt.
- **`panel.py`:** `mode_before`, `mode_on_screen` and `mode_before_erase` name nearly the same
  thing; `len(chunks) + 6` has no comment.
- **Tests:** the suite takes 25 s for 2 s of work because `firmware.poll`, `execute` and
  `wait_for_app` bind `sleep=time.sleep` as a default, which the fixture's monkeypatch
  (`tests/test_lcd_recover.py:118`) does not reach.
- `gif16.s`, `build_patch.py`, `emu_test.py`, `lcd_recover.py`: clean.

## Checked and fine
- **Image [V].** `lcd_f15_gif16.bin` (9434b0cb…) differs from `firmware/extracted_f15/AP1` in 99
  bytes, all in 0x982c-0x989e; from the F1.4 on the panel in those plus the 8 F1.4/F1.5 bytes. The
  CRC16 0xbba1 matches an independent implementation. Bytes above 0xEFFF are the same in all four
  images.
- **Handler [V].** I read every path of the listing: bank base, latch, restart request, wrap at the
  count, loop flag, timer, stack balance, both literals. `emu_test.py` passes for both bases.
- **Other users of the frame number [V].** My own scan found the same readers and writers of
  0x20000021 as the patch notes, plus the demo routine's counters at 0x2116-0x2168, which
  `re/review/scan_out.txt` misses and the patch README covers in words. None can leave 0xFF there, so the
  private counter is always set before it is used.
- **Widths [V].** Frame table address 32-bit (0x1c78, 0x68c4); frame count 16-bit in the F1 header
  (0x7f8e-0x7f98), in RAM, in the rollback copy and in the saved config (0xbcf2, 0x38c6); carousel
  arithmetic 32-bit (0x944a-0x945a); chunk count 32-bit; sector count 16-bit (1,280 fits).
- **The whole payload through the planned image [V].** `fable_emu_upload.py` feeds the real
  5,242,152-byte payload through the firmware's parser and upload worker: 1,280 erases and 20,478
  page programs at the right addresses, data identical, for both banks. `fable_emu_play.py` plays
  frames 1, 2, 254-257, 1000, 548 (the largest), 2135 and 2136 through the patched handler and the
  firmware's decoder: pixel for pixel what the host encodes, then back to frame 1.
- **The 20 s gap check [V].** Valid. It cannot fire unless the host really stalls. A stall inside
  the driver call cannot be caught before that chunk goes out. The panel's 30 s limit is shorter
  only after an upload with 64 KB erases since its last reset (0x7fda-0x7fe8); the firmware write
  resets it.
- **Other bus users [V].** No aorus-lcd service or process is running.
- **Tests [V].** 106 passed, 1 skipped. The dry run is clean.

## Where I differ from the earlier reviews
- **F15_BASE_REVIEW finding 2** proposed the bank switch as the success test. The emulation shows the
  bank also switches after a rollback and with a chunk missing (finding 2 here).
- **Its finding 1** proposed aborting on any failed D7 query. That works, but it did not weigh the
  save at the end of the erase (finding 3 here). The mode query was added on top by the main session
  and does not work (finding 1 here).
- It left open whether D7 reads idle after a reset. It does: `d7 00 00 00` [V].
- **FLASH_SCRIPT_REVIEW:** I agree with its findings. I add the version verdict and exit code, the
  outcome table, the unread status replies, and the canary image.

## Could not determine
- Anything about the bootloader: whether it checks the CRC, what its status replies mean, how far
  it erases, whether it clears the mailbox, how long it takes to start the firmware.
- Whether a config save really makes the I2C interrupt lose a byte, and how often (finding 3 rests
  on the project's earlier analysis).
- How late the main loop can be between two chunks on the real panel (finding 2).
- The real frame period, the clock frequency, and the size and erase limits of the GIF flash chip.
  The song will use flash sectors that no successful upload has used (beyond about 0.6 MB of
  either bank).
- That RAM exists at 0x20003c10 is inferred from the stack top at 0x20003b10, as the README says.

## Scripts (all in `re/review/`, none opens a device)
`fable_dis.py`, `fable_scan_ram.py` (disassembly, users of a RAM address); `fable_emu_upload.py`
(whole upload, lost chunk, rollback, restart marker); `fable_emu_before_end.py` (D8 before F2 END);
`fable_emu_play.py` (real frames through the handler and decoder); `fable_emu_boot.py` (time until
I2C is on); `fable_canary_exists.py` (finding 6); `fable_dryrun.log` (dry run of the upload).
