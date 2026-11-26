# Second review, round 2 (Fable 5.2): the changes made after FABLE_REVIEW.md

Date: 2026-11-23, about 00:00 to 00:20. Read-only. Nothing I ran opened the bus;
`local/lcd_recover.log` and `local/upload_twopass.log` have the same md5 as before. I formed my
view from the code and the binaries first and read `UPLOAD_CHECKS_REVIEW.md` afterwards.
Tags: **[V]** verified (disassembled, ran or emulated), **[I]** inferred.

How I checked the upload code: `fable2_emu_panel.py` is a bus transport whose far end is
`lcd_f15_gif16.bin` in an emulator (the firmware's own parser and upload worker; only the SPI
flash leaves are stubbed). The project's real code (`Panel.upload`, `TwoPassUpload`,
`upload_twopass.upload_and_report`) ran against it with both real payloads, healthy and with
faults injected on the panel's side.

## The two answers

**Would I now write `f14-erase-test` and then `f15-gif16` as planned? Yes**, as two separate
steps. The test image is right as built (1.6), and every outcome of the two writes can be told
apart. One thing to change first, in the document only: the two flash commands stand in one
block in handoff.md (finding 1).

**Would I then run the two uploads as planned? Yes.** With the real code against the planned
image, `numbered_300.gif` and the whole song both go through (every erase and page program at
the right address, data identical, `RESULT: ok`), and every fault I injected ends in
`RESULT: failed` without the panel switching to a broken GIF. Nothing has to happen first. Two small code changes are
worth making before or after (findings 2 and 4), and one extra run would make the first upload
after the firmware write less new (finding 6a).

## Verdicts

- **A. My first findings:** 1 to 6 and 8 are fixed, in the way I meant; 7 (timing) is in the plan; 9 is fixed except the slow test suite.
- **B. New code:** correct against the firmware. I found no way for the planned uploads to be called good with chunks missing, shifted or unerased, and no way for a healthy one to be stopped, except a single lost query frame at the end.
- **C. Erase test image (1.6):** correct. Without an erase it changes nothing; each outcome of it and of the write after it is distinct.
- **D. Plan:** the order is right and each step proves what the file says. One hazard in how the commands are laid out; a few small things missing.
- **E. Documents:** accurate on the firmware facts. Seven small statements are stale or too strong (finding 7).
- **F. Readability:** good. One class now holds the sequence; nits only.

## A. What became of each finding of the first report

| # | First report | Now | Checked how |
|---|---|---|---|
| 1 | Mode query cannot see a restart | **Fixed as meant.** `wait_until_erased` compares the last two bytes of each D7 reply with the D8 read before the upload (`panel.py:312, 327-329`). The mode query is gone. | Emulated: reset after 60 of 138 erases with the chip deaf for 0, 0.2, 0.4 and 5 s, and after the last erase: "the panel restarted during the erase" every time [V] |
| 2 | `RESULT: ok` did not show the data arrived | **Fixed as meant.** D8 before F2 END (`panel.py:386-400`) and bank plus flag after it (402-409). | Emulated: overwritten chunk (numbered: chunk 100 and the one before the last; song: chunk 15000), rollback, missed F2 END: all fail, F2 END not sent [V] |
| 3 | One failed erase query aborted | **Fixed as meant.** Up to 4 unanswered polls are repeated after 1.5 s (`panel.py:317-322`); the marker of finding 1 keeps that safe. | Emulated: the poll that would have answered idle is lost: upload completes; five lost in a row: fails [V] |
| 4 | Script did not judge the version | **Fixed.** `Image.version`, exit 1 on a mismatch, `CountingReplies` (`lcd_recover.py:157-174, 312-323`). The outcome table is in handoff.md section 5. | Read; tests pass [V] |
| 5 | Two new things proven with one look | **Fixed.** Looks by the owner after steps 2, 4, 5 and 6; `numbered_300.gif`; a go-ahead per step. | Read; payload checked: 561,202 B, 300 distinct frames, 100 ms [V] |
| 6 | Erase risk removable | **Fixed, and better than my sketch** (1.6 instead of 1.5; the other reviewer's catch). | Section C [V] |
| 7 | Frame time not measured | **In the plan** (stopwatch at step 5; handoff.md section 10 for exact timing). | Read |
| 8 | Documents | **Fixed**, all six. | Read |
| 9 | Readability | **Fixed**, except that the test suite still takes 29 s (`sleep=time.sleep` defaults in `firmware.py`). | 112 passed, 1 skipped [V] |

One correction to my own first report: it said the sampled frames came out "pixel for pixel".
`fable_emu_play.py` leaves 750 pixels in rows 66 to 80 out of the comparison, because the
emulator's RAM (start-up defaults, no saved config) has an overlay switched on that the firmware
draws into every frame. Outside that area the match is exact. handoff.md section 7 item 8
repeats my wording.

## Findings, by severity

### 1. Medium-low: the two flash commands are one block; pasted together, the second runs whatever the first reported [V]
`handoff.md:89-96`.

- The erase test and the `f15-gif16` write are consecutive lines of one code block. A shell runs
  the second even if the first ended with "reports version 1.4" and exit 1.
- That is the one case the test exists to prevent (table row 2: "Stop. Do not write a patched
  image"). Section 4 asks for a go-ahead per step, so a careful reader would not do it; the
  layout should not rely on that.
- **Fix:** two blocks, and above the second: only after `the panel reports version 1.6`,
  `exit=0` and the owner's yes.

### 2. Low-medium: the bank query before F2 END must never be repeated, and nothing says so [V]
`aorus_lcd/panel.py:386-400`; `fable2_lost_byte.py`.

- If the panel loses one byte of a data chunk, every later frame is shifted by one byte. The
  first byte of the D8 query then completes the last data frame, the panel counts its last chunk
  and leaves upload mode, and the rest of the query is an incomplete frame with no reply.
- The project's code fails there ("timeout"), which is right. With the same query repeated once
  after 1.5 s, the emulated panel answers `d8 01 01 01`, F2 END goes out, and the upload counts
  as good with every page after the slip shifted.
- The erase polls are repeated a few lines above, so repeating this one too would look like a
  harmless improvement. **Add a comment and a test** that an unanswered query at this point is a
  failure by design.
- A query after F2 END that goes unanswered could be repeated safely. Today it reports a
  finished upload as failed.

### 3. Low: a small upload run again after a half-finished one can be called good without an erase [V]
`aorus_lcd/panel.py:334-335, 399`; `fable2_small_rerun.py`. Not the plan's uploads (138 and 1,280 sectors).

- Needs three things: an upload of at most 50 sectors; an earlier attempt that ended between the
  end of its erase and F2 END without a rollback (both bank flags stay 1); and the panel missing
  the new attempt's erase header.
- Then the flash job reads idle at once, "must have seen the erase running" does not apply below
  51 sectors, and the flag check before F2 END passes on the old flag. Emulated: 0 erases, 22 page
  programs, no error.
- **Fix:** if the D8 before the upload already shows the new bank's flag as 1, require an erase
  that was seen running, whatever the size.

### 4. Low: `send_chunks` writes its log line after the 20 s check [V code]
`aorus_lcd/panel.py:373-379`.

- A log line that blocks (disk, pipe) delays the next chunk, and that chunk is written before
  the gap is looked at again. The script before the rewrite logged between the write and the
  check. Move the log line above `done = clock()`.

### 5. Low: what a failed upload leaves on screen is described too simply [V by emulation]
`aorus_lcd/panel.py:18-19, 192-194`; `handoff.md:157-160`.

- In four emulated failures the panel stays on its "Loading" screen with the upload neither
  rolled back nor switched: an unanswered query before F2 END, a lost byte, a missed F2 END, and
  a small upload whose erase header was missed. `aorus_lcd mode 5` ends that screen (E5 clears
  0x20000042, 0x8398-0x839a); running the upload again is the repair.
- `FAILED_TWO_PASS_NOTE` is added to every failure after F2 BEGIN as a fact. It is false when
  the panel missed the first F1 (frame count unchanged) and after a failed last query (the new
  GIF plays).

### 6. Low: the plan, things missing or worth doing first
- **a. The new upload code has not run on hardware** (handoff.md says so). Its first run is
  planned on the new firmware. One run now, on the F1.4 that is on the panel, with
  `media/badapple_loop.gif` (239 frames, on screen now) would prove the three bank queries on a
  firmware that is otherwise proven; about 50 s. Emulated on the F1.4 image: `RESULT: ok` [V].
  Not with `numbered_300.gif`: on stock firmware frame 255 is followed by frame 0 (the 8-bit
  wrap at 0x9880-0x9886 of the official image), and the start offset of frame 0 is fixed at
  start-up from the other flash chip (0x6928, called only from 0xcbac; used at 0x6a62). What the
  stock firmware draws then was not determined.
- **b. The same applies to going back.** With the song or the numbered GIF in flash, an official
  image would run into frame 0 about every 26 s. Upload a GIF of at most 256 frames first.
  `handoff.md:161` does not mention it. `local/numbered_gif.py:6-8` says the panel never shows
  frame 0 and that stock firmware plays 1 to 255 and starts again; neither holds for more than
  256 frames.
- **c. The "bootloader status replies" line** is the new evidence of each write, and handoff.md
  does not say what to expect. `01 5a fe a5` and `00 00 00 00` (busy) are the known ones; any
  other value after the erase test is a reason to stop before `f15-gif16`.
- **d. If the owner says no to `f15-gif16` after the erase test,** write `f14` back. The upload
  script refuses 1.6, but `aorus-lcd` itself falls back to the single-pass upload on an unknown
  version (`panel.py:180`), the method that failed on this panel above 1.7 MB.
- **e. A flash started within seconds of a restart** may stop with "the bootloader was not
  reached; nothing was erased" [I]. The reboot request is looked at only when the main loop runs
  (0xcd54), not during the boot animation, and when the frame watchdog fires it also clears the
  request's byte count (0xcd1a-0xcd50, the store at 0xcd4a) [V]. Harmless: run it again. From
  the boot mode itself the request is seen on every pass (the handler at 0x9598 does not
  block) [V].

### 7. Documents: stale or too strong
- **`handoff.md:3, 52`:** "last updated 00:15", "applied at 00:15". The file was last written at
  00:00:38 and the test image at 23:59:50; the clock passed 00:15 during this review. The times
  in the file are estimates.
- **`handoff.md:41`:** 111 passed; it is 112.
- **`handoff.md:203-204`:** "The chips are at least 32 MB". For the GIF chip that is not shown:
  on a 16 MB chip bank 2 would fall on bank 1, and every upload so far would have played the
  same. It does not matter for the song.
- **`handoff.md:225`, `README.md:83`:** "27 to 32 ms" per sector. The logs give upper bounds
  (29 and 32). The other reviewer said this; still open.
- **`README.md:80-83`:** "the same sequence in `aorus-lcd` itself ... has not yet been run".
  There is one implementation now, and the three runs were made with an earlier script that had
  no bank queries. handoff.md section 7 item 4 has it right.
- **`handoff.md:173-175`:** "the same frames plus three bank queries": also one mode query, and
  the first bank query now comes after the mode command.
- **`local/numbered_gif.py:6-8`:** finding 6b.

### 8. Readability
- `panel.py:295-299`: the erase time is counted from 0.8 s after F1 (after the quiet exit and
  its pause), so "ms each" comes out low for small erases (24 instead of 30 in the emulation).
  Start the clock at F1.
- `panel.py:257`: one comment for two attributes of different kinds.
- `panel.py:263`: the restart check assumes the two flag bytes of the first D8 are not zero. A
  check there would make that visible (the other reviewer's suggestion; not applied).
- `build_erase_test.py:27`: the three compensating bytes come from my review script "run for
  this version"; the search itself is not in `re/patch`. The build asserts the CRC, so nothing
  depends on it.
- `TwoPassUpload`, the wrapper, `CountingReplies`, `build_erase_test.py`: clear.

## B. The new code against the firmware [V unless marked]

Real code, emulated `lcd_f15_gif16.bin` (`fable2_run_uploads.py`):

| Case | Code's verdict | Emulated panel |
|---|---|---|
| numbered GIF, bank 1 or 2 on screen | `RESULT: ok` | 138 erases, 2,193 programs, data identical |
| whole song | `RESULT: ok` | 1,280 erases, 20,478 programs, data identical |
| main loop late once (numbered: chunk 100, 2191; song: 15000) | failed: "still expected data" | no F2 END, old bank |
| main loop 50 ms late after the last chunk | `RESULT: ok` | complete |
| panel rolls back by itself, rest runs as commands (numbered 1000, 2191; song 80, 1700, 14560) | failed | no F2 END |
| reset during the erase, deaf 0 to 5 s | failed: "restarted during the erase" | no data sent |
| reset during the data, deaf 0.4 s | failed: NACK | no F2 END |
| reset during the data, deaf 0 s (not possible on the chip) | failed at the last check | F2 END sent, bank not switched |
| panel misses the erase header | failed: "no erase in progress" | nothing erased, no data sent |
| panel misses the quiet exit | failed: "did not leave upload mode" | no data sent |
| panel misses the second F1 | failed before F2 END | all data ran as commands |
| panel misses the query before F2 END, or F2 END | failed | data complete, not switched, "Loading" |
| one byte of a chunk lost | failed: query unanswered | finding 2 |

- **Can stop a healthy upload:** a single query frame lost before F2 END (must stay a failure,
  finding 2) or after it; more than four unanswered erase polls; a last page program slower than
  0.3 s. None is expected.
- **Can still call a bad upload good:** wrong bytes inside a chunk, a page program or erase that
  failed in the chip (no check exists for these), and finding 3.
- **Not preventable from the host:** if the panel misses the second F1, the whole data pass runs
  as commands before the check sees it. In the emulation of the song after a rollback, chunks
  that begin with F1 started erases at addresses taken from the data. The pauses keep that F1
  clear of every config save; the vendor's own sequence has the same exposure.
- **Flash script:** `CountingReplies` passes `write` and `read` through and counts; `execute`
  and `poll` use nothing else. The verdict is right for 1.4, 1.5 and 1.6 and for an unreadable
  status.

## C. The erase test image as built [V]

`re/patch/out/lcd_f14_erase_test.bin`, sha256 5186c668…eabd; `fable2_erase_test_image.py`.

- **Differences from official F1.4:** 0x803e 14→16, 0x804e 03→3f, 0x805c 05→0f, 0x8062 50→52.
  All are immediates of `movs r1` in the D6 handler, all in the 512-byte page at 0x8000, every
  changed bit 0→1. CRC16 0x4560 and header `60 45 0c 1a b0 e3 00 00`, the same as F1.4.
- **What the panel does with it:** F1.4 code. D6 answers `d6 16 01 02` (emulated). Bytes 4 to 7
  of the reply buffer hold `3f 04 0f 52` instead of `03 04 05 50`; they go out only as the tail
  of an 8-byte read after EB, EC, ED or F4, which this project never does. The D6 reply in
  upload mode still says 1.4. The upload script refuses 1.6 (run: "refused").
- **Outcomes** (flash contents computed with programming as AND):

  | Write | Erase | Flash afterwards | Panel reports |
  |---|---|---|---|
  | erase test over F1.4 | works | the test image, CRC matches | 1.6 |
  | erase test over F1.4 | does nothing | official F1.4, byte for byte, CRC matches | 1.4 |
  | then `f15-gif16` | works | `f15-gif16`, CRC matches | 1.5 |
  | then `f15-gif16` | does nothing | a mix, 82 bytes off, header 0x0120 against CRC 0xb165 | does not start, or 1.4 |

- "1.6" shows that the page at 0x8000 was erased. The other pages rest on one erase command
  covering the range, as before. After `f15-gif16`, the handler's own page (0x9800) is covered
  by the CRC if the bootloader checks it, and otherwise by step 4: the owner sees the known
  loop play.

## D. The plan [V for the facts it rests on]
- **Order:** right. Each step adds one thing, and the owner looks after each.
- **Proofs:** as stated. Step 3 proves the erase for one page; step 4 the handler with a known
  GIF; step 5 the patch and the upload code together; step 6 the size.
- **Outcome table:** right in every row. Two rows could be added: "runs, version not read: run
  `check`", and the status replies line (finding 6c).
- **Missing:** findings 1 and 6.

## Where I differ from the other reviewer
- **No disagreement on substance.** I checked its points A to D by running the real code
  against the emulated image rather than by reading; they hold.
- **It reviewed the 1.5 build** (sha fbc09b08…). The 1.6 image was built after its report;
  section C is the first check of it.
- **Its "lost byte" case was inferred.** It holds in emulation, and it has a consequence the
  report does not draw: that query must not be repeated (finding 2).
- **Its list of what stays invisible** lacks finding 3.

## Could not determine
- Anything about the bootloader: CRC check, meaning of its replies, how far it erases.
- How late the real main loop can be, whether a config save loses a byte, and whether a frame is
  ever lost on the real bus. The emulation shows what the code does when these happen, not how
  often they do.
- What stock firmware draws for frame 0 of a GIF with more than 256 frames.
- The real frame time and the size of the GIF flash chip.
- My emulated panel runs the parser and the upload worker, not the whole main loop: config saves
  and resets are modelled (RAM as start-up leaves it, plus the saved fields), the flash is
  stubbed.

## Scripts (in `re/review/`, none opens a device)
`fable2_emu_panel.py` (the emulated panel as a transport), `fable2_run_uploads.py` (the table in
B; `quick` leaves out the song), `fable2_lost_byte.py` (finding 2), `fable2_small_rerun.py`
(finding 3), `fable2_erase_test_image.py` (section C), `fable2_dryrun.log` (dry runs of both
uploads).
