> Saved here by the main session on 2026-11-26. The harness refused the reviewer's own writes
> inside the project, so it handed the report over as a file under `/tmp`; the text below this
> note is that file, unchanged. Where it says `/tmp/opus4_review/`: the scratch
> scripts and their logs were copied from there to `re/review/opus4/` after being read. Not
> copied: `old_code/` (the package before the edits, which `opus4_stale_flag.py old` needs) and
> `mutants/` (which `opus4_mutants.py` builds again).

# Review of the round-2 edits (Opus 4): the fixes made after FABLE_REVIEW_2.md

Date: 2026-11-25/26. Read-only on the project; nothing I ran opened the bus or anything
under `/dev`, nor ran `aorus_lcd`, `lcd_recover.py` or `upload_twopass.py` (not even the dry
run: it builds payloads and headers only and exercises none of the edited code). The
harness refused writes inside the project for this session, so my scratch scripts are in
`/tmp/opus4_review/` (listed at the end) and this report could not be written to
`re/review/`. Files my own commands had created in the project before the refusal
(`re/review/opus4_old_code/`, `re/review/opus4_stale_flag_current.log`,
`./opus4_stale_flag_old.log`) were removed again; nothing of mine remains in the tree. The
reviewed code files are unchanged since 2026-11-23 00:27 (the git repository the parent
created at 23:43 shows a clean tree).

Tags: **[V]** seen myself (address, emulation run or test run given), **[I]** inferred.
Addresses are in `re/patch/out/lcd_f15_gif16.bin` (linked at 0x1000) unless stated.

## Answer to question 5

**Yes: I would write `f14-erase-test`, then `f15-gif16`, then upload `numbered_300.gif` and the
song, with the code as it stands.** None of the edits touches the flash path. The real upload
code, run against the emulated `f15-gif16` image, uploads both planned GIFs with `RESULT: ok`
and identical data, and turns every injected fault into `RESULT: failed` with no bank switch.
One edit (the fix for FABLE finding 3) brings in a regression, a lasting refusal of small
uploads after an unfinished one (finding 1 below). It cannot touch the planned uploads (138 and
1,280 sectors) but should be fixed before the service is used for stills, text or logos.

## FABLE_REVIEW_2's findings

| # | Finding | Addressed? | Fix correct against the firmware? | Evidence |
|---|---|---|---|---|
| 1 | The two flash commands share one block | Yes | Yes | `handoff.md` §5: two blocks, and above the second: only after `the panel reports version 1.6` and `exit=0` and the owner's yes; "Never paste the two together" [V read]. The upload block still pairs a dry run with the real upload (finding 5). |
| 2 | The query before F2 END must never be repeated | Yes: docstring `panel.py:414-418`, README, handoff §8, test | Yes | `fable2_lost_byte.py` rerun on the current code: byte 100 of chunk 2133 lost → the query is unanswered → failed, no F2 END; with a repeat the upload counts as good with the data shifted [V]. The new test fails if a retry is added (mutant M4) [V]. |
| 3 | A small rerun after a half-finished upload is called good without an erase | Yes: `erase_must_be_seen`, `panel.py:352-361` | For its own scenario yes; **but it creates a regression** | `fable2_small_rerun.py` rerun: both sizes now fail "no erase in progress" [V]. Then a healthy small upload is refused, repeatedly: finding 1. |
| 4 | Log line after the 20 s check | Yes, `panel.py:392-399` | Yes | Read. The new test fails with the old order (mutant M3: "data chunk 1 took more than 20 s", two chunks sent) [V]. |
| 5 | What a failed upload leaves is described too simply | Yes: `FAILED_TWO_PASS_NOTE` reworded and hedged ("may"), comment `panel.py:15-20`, README, handoff §6 | Mostly | Frame count and delay: F1 saves 0x76→0x7a and 0x28→0x78 and sets the new ones (0x7f72-0x7f9e) [V]. Rollback restores them (0x8f38-0x8f44, 0xd006-0xd012) [V]. A missing frame stops the GIF: validate (0x1c78) wants w=320, h=170 in the table entry, and a failure sets the latch (0x9868 → 0x989a) [V]. One wording too strong about "Loading": finding 4. |
| 6 | Plan items a-e | Yes, all five | n/a | handoff step 3 (optional F1.4 run), §6 "Back to the official firmware", §5 status replies, step 4 "write `f14` back", §5 "wait a minute after a restart" [V read]. `numbered_gif.py` docstring matches the stock wrap at 0x9880-0x988e of `lcd_f15.bin` (`uxtb`, 255 → 0) [V]. |
| 7 | Documents stale or too strong | Yes, all seven | One new inaccuracy | Test count 117, GIF chip size, "about 30 ms (upper bounds 29 and 32)", handoff §7.4 [V read]. The replacement README sentence is wrong in a new way (finding 3). The handoff header time is still an estimate (finding 7). |
| 8 | Readability | Yes, all | Yes | Clock started at F1 (`panel.py:302`), "in at most" is right since the time includes the pause, the quiet exit and the polls. Attributes split (263-264). Flags of the first D8 checked (270-273). `build_erase_test.py` docstring: `build()` still passes in memory, equals the file on disk, and changes only 0x803e/0x804e/0x805c/0x8062 [V]. |

## Firmware facts the edits rest on (all [V] unless marked)

- **D7** (0x807c-0x80a4) writes reply bytes 0 and 1 only (`D7`, `[0x20000307]`). **D8** (0x80a8-0x80e0)
  writes all four: `D8`, bank `[0x20000029]`, flags `[0x2000002a]`, `[0x2000002b]`. The reply
  buffer is 0x2000033c (`sl`, 0x7dbe). The hardware log shows the same on F1.4: after
  `D8 d8 01 01 02`, polls during the erase read `d7 01 01 02` (`local/upload_twopass.log`, 16:26:55).
- **A restart zeroes the reply bytes.** The real scatter-load, emulated from RAM poisoned with
  0xAA, leaves 0x2000033c-f = `00 00 00 00` (`opus4_boot_reply.py`). `0x1ac4`, called on it in
  `main`, only initialises the queue header.
- **When the flags change.** Every writer I found:
  - end of an erase, **both** flags := 1, only if the raw mode is 6 (GIF) (0xd0d4-0xd0dc);
  - main-loop rollback, the new bank's flag := 2 (0xd02a-0xd038);
  - parser abort, the new bank's flag := 2 (0x8f58-0x8f6a);
  - F2 END, the flag of the bank it leaves := 2, in command mode (0x8d98-0x8dba) and in upload mode (0x90e6-0x9104);
  - config load (0x39b8-0x39ce);
  - blank-config boot: bank 1, flags 1 and 2 (0xcc46-0xcc64);
  - defaults: config bank 1, flags 1 and 2 (0xbc02-0xbc06).

  So the flags are always 1 or 2 on a panel whose config this firmware wrote. The other stores
  whose offsets could reach 0x2a/0x2b resolve to other addresses (0x228c-0x22c0 is
  0x20000038-3b; 0x4cac and 0x599a are 0x2000017a/b; 0x9912 is 0x200000b8). 0x6a30 and 0xe4d2
  are unresolved [I: not flag writers].
- **Frame watchdog:** `[0x20000108] ≥ [0x20000114]` resets I2C1 (0xcd1a-0xcd50). 0x20000114 comes
  from config +0xe8 (0x39b0-0x39b6), default 1000 (0xbbf6-0xbbfe). The 1.5 s pause is enough [I].
- **F2 END** in both modes leaves upload mode, clears Loading (0x8fda / 0x8d6a) and restores the
  mode saved at F2 BEGIN. If that mode was GIF (raw 6), it clears the latch, sets frame := 1,
  toggles the bank and sets the old bank's flag to 2 (0x8fde-0x8fee → 0x90dc-0x9104; 0x8d6e-0x8dba).
- **Leaving upload mode by itself:** chunks left reaching 0 clears data mode (0xd14a-0xd154).

## My findings, most severe first

### 1. Medium (not on the plan's path): after one unfinished upload, every small healthy upload is refused, again and again
`aorus_lcd/panel.py:352-361` (`erase_must_be_seen`), raised at `panel.py:343-344`.

- **What goes wrong.**
  - An upload can stop after the panel took every chunk and before F2 END. Examples: the
    unanswered query before F2 END (including the lost-byte case of FABLE finding 2), a missed
    F2 END, a restart after the erase-end config save.
  - Then no rollback runs (data mode is already 0), and both flags stay 1 (0xd0d4-0xd0dc).
  - The next upload finds its new bank flagged, so the rule demands the erase be seen running.
  - The first poll comes about 0.8 s after F1 (`PACE_EXIT` + `PACE_QUERY`). At about 30 ms per
    sector, an erase of up to about 26 sectors (about 100 KB) is over by then. On the panel a
    2-sector erase was already idle at the first poll (`upload_twopass.log` 16:26:08,
    "saw 'erasing': False") [V].
  - So the upload fails with "the panel reports no erase in progress", though the panel did erase.
  - That attempt's own erase sets both flags to 1 again, so every retry fails the same way.
  - The way out is an upload whose erase is seen running (more than about 30 sectors) or
    `--upload single`. Nothing tells the user so.
- **Concrete scenario** (`opus4_stale_flag.py`, emulated firmware) [V]. Attempt A loses the bank
  query before F2 END (the panel is left with flags (1, 1)). Attempts B and C are then healthy.

  | Sectors | Current code, B and C | Pre-edit code, B and C |
  |---|---|---|
  | 2, 20, 26 | **FAILED: no erase in progress** (the erase ran; 0 programs) | ok |
  | 30, 50 | ok | (not run) |

  A healthy 70-sector upload then clears the state, and the small one works again.
- **Who meets it.** The service uploads stills, text and logos as 2-frame GIFs
  (`content.py:13-20`); "TEST 1" was 6,884 B, 2 sectors [V]. Each refused attempt also gives
  the GIF on screen the new one's frame count and delay. For a 2-frame still the old GIF then
  shows frame 1 only [I, from 0x9882-0x9892]. The service drops its state and tries again next
  time, with the same result.
- **Smallest fix I would make.** When the new bank is already flagged and the upload erases 50
  sectors or fewer, let the erase-pass F1 declare a payload of
  `ERASE_SURELY_SEEN_ABOVE * 4096` bytes (51 sector erases, about 1.5 s). Apply the poll budget
  and the "must be seen" rule to that count, and leave the data-pass F1 unchanged. In every other
  case both headers stay the ones tested on hardware.
  - Prototype, `opus4_fix_prototype.py`, emulated [V]:
    - after the stale state, 2-, 20- and 50-sector healthy uploads succeed (51 erases, every chunk programmed);
    - finding 3's missed first F1 still fails with "no erase in progress";
    - in the normal state the two F1 differ only in byte 17.
  - Add a test with `FakeLcd14` and `filled = {1: True, 2: True}` that checks the first header's
    chunk count.
  - Alternative without a header change: go back to the size-only rule and document FABLE
    finding 3. That case needs two faults; this one needs one.

### 2. Low, pre-existing (not from the edits): a panel that misses only the second F1 can end in `RESULT: ok` with nothing programmed
`panel.py:246-250` (class docstring), `README.md:76-84` (the new list).

- **What goes wrong.** The query before F2 END shows that the erase ended without a rollback
  and that the panel is not in upload mode. A panel that never entered upload mode for the data
  (it missed the second F1) answers the same, `d8 01 01 01`.
- **Scenario** [V, `opus4_missed_second_f1.py`]: a command-free payload of 2 or 70 sectors, second
  F1 lost. The code says ok; 0 chunks are programmed, and the panel switches to the erased bank.
- **The numbered GIF.** FABLE_REVIEW_2's table shows this fault caught for `numbered_300.gif`. In
  that run the panel ended at "bank 0, flags (0, 0), count 0" [V rerun]:
  - chunk 323 starts with `E3` [V];
  - `E3` re-applies the config from the RAM copy at 0x2000260c (0x8384 → 0x38ac → 0x39b8) [V];
  - the emulator never loads that copy from flash: `boot_ram` stops at `main`, before 0xcbb0-0xcbb6 [V];
  - on the panel the copy holds the saved config, so that detection is not expected there [I].
- **Mitigation.** The owner's look catches it: the bank is erased, validate fails and the GIF stops.
- **Fix.** Documentation only. The check after the last chunk cannot tell "took every chunk" from
  "never entered upload mode for the data"; only the look at the panel shows the latter. I know
  of no host-side check.

### 3. Low (document): the README's account of the hardware runs is wrong about the bank queries
`README.md:87-88`: "with an earlier script that sent the same upload frames without the bank queries".

- That script sent D8 before and after each upload (`upload_twopass.log`: "pre-check: D7 d7 00 4e 01;
  D8 d8 02 02 01", "after: … D8 d8 01 01 02") [V].
- What it lacked was the query between the last chunk and F2 END, and the check of the D7 tail.
- Those logs are also hardware evidence for the D7-tail check (the poll replies end in the D8 flags).
- **Fix:** "without the bank query before F2 END".

### 4. Low (documents): when "Loading" stays, and what switches the GIF back on
**Loading.** `panel.py:16-17` says "it stays if the upload stops during the data pass"; `README.md:98-99`
says "if the upload stopped during the data".

- If the panel still expects data, its rollback clears the Loading flag (0x20000042 := 0 at 0xd01e) [V].
- In the rerun fault table, Loading is 0 after: chunk 100 overwritten, a rollback after chunk 1000,
  and a reset after chunk 1000 [V].
- It stays only when the panel already took every chunk (or ran them as commands) and F2 END never
  ran: an unanswered query before F2 END, a lost byte, a missed F2 END [V table].
- `handoff.md` §6 says this correctly; copy its wording.

**The latch.** `README.md:104` says "only an upload switches it on again".

- A restart also does: the latch 0x20000057 is 0 after start-up [V emulated].
- The exception is a watchdog reset with the GIF-valid flag clear (0xcca8-0xccb6).
- E5 does not clear the latch. Its only writers are 0x8d92, 0x8ea8, 0x90e0, 0x989a and 0xccb6 [V].

### 5. Low (plan layout): the upload block still pairs the dry run with the real upload
`handoff.md:170-173`.

- Pasted as one block, the real upload runs without anyone reading the dry run.
- This is the same hazard as FABLE finding 1, with smaller stakes.
- **Fix:** two blocks.

### 6. Nit (tests): the fake panel flags banks at the wrong moment
`tests/test_panel_daemon.py`, `FakeLcd14.take_header`.

- The fake flags the new bank at every F1, including the no-erase one.
- The firmware flags both banks at the end of an erase, and only in GIF mode (0xd0d4-0xd0dc).
- So for a small upload whose first F1 is missed, the fake reports ok where the firmware fails
  before F2 END. No current test depends on this, but a future one would mislead.
- **Fix:** set both flags in `flash_job()` when the erase ends.

### 7. Nit (handoff)
- §4 step 1 says "six new tests". The diff adds five (112 → 117 passed) [V].
- The header says "last updated 2026-11-25 23:55", but the file was written at 23:43 [V mtime].

## Question 2: did the edits break anything?

- **A healthy panel stopped wrongly:** yes, finding 1.
  - The D8 flag check cannot stop a healthy panel: the flags are never 0 (writers above). After a
    firmware write the config at 0xF800 lies outside the erased 0x1000-0xEFFF (`firmware.py:36`),
    and the defaults are non-zero anyway.
  - `any()` is the right test: one non-zero flag is enough for the D7 comparison.
  - Counting the log line in the 20 s check can only stop an upload the panel was about to drop.
- **A failed or partial upload reported as ok:** no new path.
  - The retry after F2 END tells the truth: a lost padding byte lets F2 END run on the query's
    first byte, and the retry sees the switch (ok, all chunks programmed). A lost magic or END
    byte means no switch, and the retry reports failure (`opus4_end_lost_byte.py`) [V].
  - The pre-existing gap is finding 2.

## Question 3: do the new tests test their fixes?

There are five new tests, not six. In `opus4_mutants.py` each fix is removed in a scratch copy
and the test file is run against it [V]:

| Mutant | Which new test fails |
|---|---|
| M1: the "must be seen" rule keeps only its size test | wants_to_see_even_a_short_erase… |
| M2: no flag check on the first D8 | refuses_a_bank_reply… |
| M3: log line back after the 20 s check | counts_a_slow_log_line… |
| M4: query before F2 END repeated once | never_repeats_the_bank_query… |
| M5: no retry after F2 END | asks_again_after_f2_end… |
| M6: the whole pre-edit `panel.py` | four of the five |

In every run, no other test failed except `test_example_config_is_valid`, which fails only in the
scratch copy because it reads project files. The never-repeat test passes on the pre-edit code by
design: it guards against adding a retry.

## Also checked and found right

- `pytest`: 117 passed, 1 skipped [V]. `emu_test.py`: ALL CHECKS PASSED [V].
- The full `fable2_run_uploads.py` table rerun on the current code gives the same verdicts as
  FABLE_REVIEW_2's table [V]:
  - `numbered_300.gif`, banks 1 and 2: `RESULT: ok`, 138 erases and 2,193 programs, data identical;
  - the song: `RESULT: ok`, 1,280 erases and 20,478 programs, data identical;
  - every fault: failed, no switch.
- **README "No checksum on uploads"** [V]:
  - the F1 tail has no checksum field; byte 18 selects a mode (0x7fa2-0x7fac);
  - a data chunk is copied with no check (0x913a-0x9146);
  - pages are programmed with no read-back (0xd11c-0xd158);
  - the parser calls only 0x9330 and 0x38ac, so no command returns flash contents;
  - `firmware.py` appends a CRC-16 to each block (lines 106, 112).
- `frame_limit_warning` and the 1.4/1.5 comment match stock F1.5 at 0x9880-0x988e [V]. It is a
  warning only (`cli.py:108`, `controller.py:180`).
- All four images are identical in 0xf000-0xf3d7, which is programmed but not erased [V].

## Could not determine

- The exact size limit of finding 1 on the panel. It depends on the real erase speed on F1.5 and
  the first-poll time: about 25-27 sectors from the F1.4 logs.
- Whether, on the panel, an `E3` chunk run as a command re-applies the config. That depends on
  whether an `E3` has been received since boot (finding 2).
- Any bootloader behaviour, as before.
- The prototype fix. I traced the F1 handler from 0x7f60 only. The emulation shows that the
  data-pass F1 sets the chunk count and that every chunk is programmed; that is all.

## Scratch scripts (`/tmp/opus4_review/`, none touches hardware)

| Script | What it does | Output |
|---|---|---|
| `opus4_stale_flag.py current\|old` | finding 1 | `stale_current.log`, `stale_old.log` |
| `opus4_fix_prototype.py` | proposed fix | `fix_prototype.log` |
| `opus4_mutants.py` | question 3 | `mutants.log` |
| `opus4_end_lost_byte.py` | retry after F2 END | `end_lost_byte.log` |
| `opus4_missed_second_f1.py` | finding 2 | `missed_second_f1.log` |
| `opus4_boot_reply.py` | reply buffer after start-up | none |
| `opus4_flag_stores.py` | stores that could hit the flags | none |

Also in that directory:
- `old_code/`: the pre-edit package;
- `run_uploads_now.log` and `fable2_lost_byte_now.log`: the reruns of the previous reviewer's scripts.
