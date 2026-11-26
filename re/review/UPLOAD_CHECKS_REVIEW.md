# Review: the new upload checks, the version verdict and the erase test image

Date: 2026-11-22, about 23:50 to 00:30. Read-only.
- Nothing I ran opened the bus.
- The md5 of every log in `local/` was the same before and after my runs.
- All binary statements are about `re/patch/out/lcd_f15_gif16.bin`, the image that will run during the uploads. Its parser and upload worker are identical to F1.4's apart from the version immediates.

Tags: **[V]** = verified (disassembled or ran), **[I]** = inferred.

## Verdicts

- **A. Restart detection (D7 bytes 2-3): sound [V].**
  - D7 writes only reply bytes 0-1. D8 writes all four.
  - The buffer is the start of `.bss`, zeroed at start-up.
  - Nothing the upload sends after D8, and nothing the firmware does on its own, writes bytes 2-3.
  - I found no way for it to misfire on a healthy panel.
- **B. D8 before F2 END: sound [V code, I timing].**
  - In a healthy upload, data mode ends when the main loop programs the last page. That is the same deadline every chunk already met, about 18 ms apart, and the query comes 0.31 s later.
  - The three readings are right. The D6 reading also *causes* a rollback.
- **C. F2 END in command mode: equivalent for a complete upload [V].** Which path the logged runs took cannot be determined; most likely command mode [I].
- **D. Check after F2 END: right [V].**
  - Together the checks catch a restart, a lost chunk, a lost byte, a rollback and a missing switch.
  - Still invisible: wrong bytes inside a chunk, and flash cells that silently failed to erase or program.
- **E. Erase test image: correct as built [V].**
  - Four bytes change, every bit 0→1, with the same CRC16 and header. Without an erase nothing changes, including the header block.
  - "Never sent" is not strictly true (finding 3).
  - It also changes what "1.5" means for the next write (finding 1).
- **F. `lcd_recover.py`: the bytes sent are still exactly `plan_flash` for `f15-gif16` and `f14-erase-test` [V].** `CountingReplies` is passive. One failure message is wrong (finding 2).
- **G. Plan:** the order is right. One gap: after the erase test, "reports 1.5" no longer proves the `f15-gif16` write. That is finding 1, and three documents state the opposite.
- **H. Readability:** clean. A few nits.

## Findings, by severity

### 1. Medium-low: after the erase test, "1.5" no longer shows that `f15-gif16` was written [V]
`handoff.md` step 4, section 5 table row 1 and section 7 ("the version read-back shows that the write took"); `re/patch/README.md` ("After the write the version tells which happened: 1.5 means the erase worked").

- The erase test leaves the panel reporting 1.5 (0x15 at 0x803e).
- `f15-gif16` also has 0x15 there, so its write no longer needs any bit of the version byte to go from 0 to 1.
- If that second write's erase silently did nothing:
  - the flash would hold the AND of the test image and `f15-gif16`, which reports **1.5**, so the version verdict passes;
  - the header would read `20 01 0c 1a …` against a different data CRC, so the panel does not start if the bootloader checks the CRC (caught as "did NOT start");
  - if the bootloader does not check, the panel runs a scrambled GIF handler, and the plan's next step, `mode 5`, runs it. Re-flashing cannot repair a panel whose erase does not work.
- This needs the erase to work in the test and fail a minute later, so the probability is low. But the documents claim a proof that the order of the plan removes.
- **Fix (cheap):** build the test image to report a version whose lowest bit is 0, for example 1.6 (0x16):
  - from F1.4 (0x14) that needs bit 1 to go 0→1, so it still tests the erase;
  - `f15-gif16` (0x15) then needs bit 0 to go 0→1 again, and without an erase it would read 0x16 & 0x15 = 0x14, that is "1.4";
  - the CRC compensation must be searched again (`fable_canary_exists.py` does that), and `IMAGES` gets "1.6".
- Otherwise reword the documents: after the erase test, the second write is confirmed only by a successful start (if the bootloader checks the CRC) and by the owner seeing the known loop play.

### 2. Low-medium: a failed status read after a write is reported as "the write did not take" [V]
`local/lcd_recover.py:314-320`.

- `panel_status` returns a string when a query fails, so `reported` becomes None.
- The script then logs "the panel reports version None, but … the write did not take. Send the panel nothing more …", which is not known in that state.
- **Fix:** if `status` is not a dict, say that the version could not be read, and exit 1 with "run `check`".

### 3. Low: the erase test's "never sent" bytes can be sent, as stale bytes [V]
`re/patch/build_erase_test.py:19-21, 43-45`, `re/patch/README.md`.

- The D6 handler sends 4 bytes (0x8054, 0x8074), so bytes 4, 6 and 7 do not go out in the D6 reply.
- But EB, EC, ED and F4 send 8 bytes (`mov.w r8, #8` at 0x8b12; `strd r6, r8` at 0x8c5c, 0x8cd0, 0x8d42, 0x8e9c). EB writes only bytes 0-3 (0x8b34-0x8c4c).
- An 8-byte EB read after a D6 therefore returns D6's bytes 4-7: `9f 04 75 56` with the test image instead of `03 04 05 50`.
- This project reads 4 bytes everywhere; Gigabyte's Windows software may read 8 [I]. It is harmless, but "never sent" should say "never sent by the D6 reply".
- Also worth one line in the docs:
  - the test image's upload-mode D6 reply (0x916c) still says 0x14;
  - the test image runs F1.4 code with its 300 ms flash waits while reporting 1.5. `TWO_PASS_FIRMWARE` accepts it, so do not upload on it.

### 4. Low: what the bank flags mean is described a little wrongly [V]
`aorus_lcd/protocol.py:30-31` ("1 once an upload into it has begun"), `handoff.md` section 8.

- F1 does not touch the flags. When an erase ends with the raw mode at 6 (GIF), the worker sets **both** flags to 1 (0xd0d4-0xd0de; the raw mode is 0x2000001f).
- F2 END marks the bank it leaves as 2 (0x8db0-0x8dba and 0x90fa-0x9104).
- A rollback marks the target bank as 2 (gate 0xd02a-0xd038, abort 0x8f58-0x8f6a). Nothing else writes 0x2000002a/b during an upload.
- So `d8 <old> 01 01` before F2 END means "the erase ended in GIF mode and nothing rolled back since". The checks are unaffected.
- **Optional guard:** `wait_until_erased` relies on bytes 2-3 of the earlier D8 reply being non-zero. Every value the firmware writes there is 1 or 2, but asserting it once makes the premise visible.

### 5. Low: the pre-END query can still end a good upload, under one out-of-spec condition [I]
- If the main loop takes more than about 0.31 s to program the last page, the D8 frame arrives in data mode and is answered D6. That forces a rollback (idle counters set to 60000 at 0x915c-0x9162) of an upload that was complete.
- In a healthy upload every earlier chunk was programmed within about 18 ms, or one would have been overwritten in the single staging buffer (0x913a).
- Only a page program near F1.5's 2 s busy-poll limit (0xba44) could take that long. Acceptable as is.

### 6. Readability (H)
- `TwoPassUpload.write` reaches into `self.panel.t`. `Panel.send` would read better; the lock is re-entrant.
- `upload_twopass.py:37` and `numbered_gif.py:14` use `sys.path.append`, while `lcd_recover.py` uses `insert(0, …)`.
- The fake panel in `tests/test_panel_daemon.py` sets the target's flag at F1 and does not roll back after its D6 answer; the firmware does both differently (finding 4, B). No test verdict depends on that. A comment would stop the fake from being read as the spec.
- Everything else (`TwoPassUpload`, the verdict lines, `CountingReplies`, `build_erase_test.py`, `numbered_gif.py`) is clear.

## A. Restart detection, item by item [V]
- **D7** (0x8084-0x80a4): `buf[0] = D7`, `buf[1] = [0x20000307]`, then the TX descriptor at 0x20000460 is set to send 4 bytes. Bytes 2-3 are whatever the buffer holds.
- **D8** (0x80b0-0x80e0): `buf[0..3] = D8, [0x20000029], [0x2000002a], [0x2000002b]`.
- **Buffer:** `sl` = 0x2000033c (0x7dbe), the first word of the zero-init region in the scatter table (0xf2b0: 0x2000033c, 0x37d4 bytes, zeroed by 0xc96c).
- **Every store through `sl` in the parser** (0x7db8-0x9200, swept with data skipping):
  - bytes 2-3 are written only by D6 (0x8044/0x804a), D8, DE (byte 2), DF (byte 2, 0x8194), EB, EC, ED, F4, and the upload-mode D6 reply (0x9172/0x9178).
  - None of these runs for F2 BEGIN (0x8d48-0x8de0), F1 (0x7eb6-), the quiet exit in upload mode (0x8f72-0x8fa6, which only clears the data-mode flag 0x20000321), or D7.
- **Outside the parser:**
  - the TX queue setup (0x1ac4) writes only the descriptor;
  - the only enqueue caller (0x1af8) is the bootloader entry (0x1d36);
  - a literal-tracking sweep of the whole image found no other store into 0x2000033e-f (`opus3_scan_reply.py`).
- **Logs agree:** all three logged runs show D7 polls ending in the D8 bytes from first poll to idle.
- **Misfires considered:**
  - A D7 frame that loses a byte during the config save at the erase end (0xd0de) gets no reply and is retried after 1.5 s. Shifted frames start with CB/55/AC/38/00, none of them a reply opcode.
  - A D6 answer (quiet exit not taken) is caught before the byte comparison.
  - The only real risk is a second sender that queries the panel during the erase: the aorus-lcd service outside the bus lock, for example in a container without host networking. Stop it.

## B. The D8 query before F2 END [V code]
- **Data chunk path:** the parser copies a data chunk into staging (0x913a-0x9154) and sets the flash job to 2.
- **Main loop:** the upload worker programs the page (0xd138 → 0xb6cc), decrements the remaining-chunk count at 0x20000318, and clears the data-mode flag 0x20000321 when it reaches 0 (0xd14a-0xd154). No config save is requested on this path.
- **A frame with the magic in data mode:** the parser sends D6 `d6 15 01 02` and sets both idle counters to 60000 (0x915c-0x9162), which makes the main loop roll back. So reading 1 is right, and the query itself ends that upload.
- **Readings 2 and 3:** see finding 4 for the flags.
- **What decides the timing:** the main-loop pass time during the upload plus one page program (a few ms; F1.5 caps the busy-poll at 2 s). See finding 5.

## C. F2 END: command mode vs upload mode [V]
- Command mode (0x8d66-0x8dde) and upload mode (0x8fd0-0x9126) do the same things:
  - restore the raw mode saved at F2 BEGIN and switch off the loading screen;
  - for GIF: clear the latch 0x20000057, set the frame byte 0x20000021 to 1, switch the bank, mark the old bank 2, and zero 0x200000ac;
  - set the slot-valid flag (0x20000055 for a GIF);
  - request the config save (0x2000004f).
- Upload mode additionally clears the data-mode flag and the flash job. That would discard a page still pending; it is a no-op once the worker has finished.
- **The logged runs** sent F2 END 10 ms after the last chunk.
  - Had the last page still been pending, the upload-mode path would have dropped it.
  - Had the data-mode flag flipped while F2 END was arriving, F2 END could have been lost; the banks did switch in every run.
  - Most likely the page was done and F2 END went through command mode [I]; the logs cannot tell. The new order removes the race.

## D. After F2 END [V]
- **Good result:** a good upload reads the new bank, its flag 1 and the old bank's flag 2, which the check requires. The config save requested by F2 END is over long before the query 0.5 s later.
- **Caught:**
  - a restart in the erase pass (marker) or the data pass (NACK);
  - a lost chunk (D6 before F2 END);
  - a lost byte: the frame shifts, the D8 frame completes the last data frame, and the D8 is not answered, so the query fails and F2 END is not sent [I from the parser structure];
  - a rollback (flag 2);
  - a missing switch.
- **Not caught:**
  - bit errors inside chunks, since the protocol has no checksum;
  - a page program that failed (its busy-poll result is ignored at 0xb74a);
  - a sector that reports erased but is not.

  Only the owner's eyes cover these.

## E. Erase test image [V]
- **The four bytes:** sha256 fbc09b08…78b91. It differs from F1.4 only at:
  - 0x803e 14→15;
  - 0x804e 03→9f;
  - 0x805c 05→75;
  - 0x8062 50→56.

  All four are `movs r1, #imm` in the command-mode D6 handler.
- **Bits:** every changed bit goes 0→1, and AND(F1.4, test) = F1.4.
- **CRC and header:** CRC16 0x4560 and header `60 45 0c 1a b0 e3 00 00`, both the same as F1.4.
- **Plan:** it differs from F1.4's in 4 of 14,600 operations, all data chunks and not the header.
- **Without an erase:** the header block writes the same 8 bytes; its 120 0xFF bytes and the unchanged chunks clear no bit; the 4 changed chunks can only AND back to F1.4. So the panel keeps the official F1.4 and reports 1.4.
- **With an erase:** it reports 1.5.
- **Partial erase:** the changed bytes all lie in one page, so the result is always one of the two valid images.

## F. `lcd_recover.py` [V]
- **Bytes sent:** with a fake bus, the complete bootloader traffic for `f15-gif16` and for `f14-erase-test` equals the expansion of `plan_flash`: 21,894 transactions each, no idle reads.
- **Logs:** my guard blocked nothing, and no `local/` log changed (`opus3_trace.py`).
- **`CountingReplies`:** it only passes `write` and `read` through and counts replies; `execute` and `poll` use nothing else.
- **Version verdict:** correct for every outcome except an unreadable status (finding 2).

## G. Plan and documents
- **Order (`handoff.md` section 4):** right: owner's look, erase test, patched write, `mode 5` with the known loop, the numbered GIF (300 frames, 2,193 chunks, 138 erases; dry run clean), then the song.
- **Table rows:**
  - "erase test reports 1.4" is right: the panel holds F1.4.
  - "`f15-gif16` reports 1.4" is right, but the three wait limits are also changed (to 1168 ms).
  - "did NOT start" and "WRITE STOPPED" match the script.
- **Untrue or too strong:**
  - finding 1, in all three places;
  - finding 4's flag description (`protocol.py`, `handoff.md` §8);
  - "never sent" (finding 3);
  - `README.md:83` and `handoff.md:215`: "Measured erase time: 27-32 ms": the logs give upper bounds from polling ("<= 29", "<= 32 ms/sector"), and I found no 27.
- **Everything else I checked holds:**
  - the D6/D7/D8 facts in `handoff.md` §8;
  - "F2 END switches banks in every one of these cases";
  - the restart and boot-mode wording;
  - the failure note, including the latch;
  - "during an upload send nothing else";
  - the README two-pass section.

## Where I differ from the second reviewer
- **Its outcome table** ("running, 1.5 → the page holding 0x803e was erased") is right for a write over F1.4, but its own canary, written first, removes that meaning for the patched write (finding 1).
- **"Fill reply bytes the handler never sends":** true for D6, but EB, EC, ED and F4 send them as a stale tail (finding 3).
- **Its D8 table** is right. The `01 01` before F2 END comes from the end of the erase setting both flags, not from the upload "having begun" (finding 4).
- **Agreed:** I agree with its findings 1-3 and with the facts its proposals rest on, which I verified statically rather than by its emulations.

## Could not determine
- Whether the bootloader checks the CRC (decides between "no start" and "scrambled handler, reports 1.5" in finding 1).
- The real main-loop pass time during an upload, and how often, if ever, the I2C interrupt loses a byte in data mode.
- Whether any software ever reads 8 bytes after EB.
- The 4 web tests that bind 127.0.0.1 were refused by my guard. The other 107 passed and 1 skipped, which is consistent with the stated 111.

## Scripts (in `re/review/`, none opens a device)
- `opus3_scan_reply.py`: every store that can reach a RAM range.
- `opus3_trace.py`: the bus trace of a `lcd_recover.py` write against the plan.
- `opus3_guarded.py`: the test suite and `upload_twopass.py --dry-run` under an audit guard. The dry-run log is `re/review/opus3_dryrun_numbered.log`.
