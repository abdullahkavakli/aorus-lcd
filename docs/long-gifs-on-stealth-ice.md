# How to play long GIFs on the AORUS RTX 5090 STEALTH ICE LCD (step by step)

How a 3 min 38 s animation (2,137 frames) came to play on the side screen of one
AORUS GeForce RTX 5090 STEALTH ICE 32G, and how to repeat it. The story with all the
numbers is in the [Bad Apple!! case study](case-study-bad-apple.md); the technical
details are in [AGENTS.md](../AGENTS.md).

## Read this first

- **This was done on one card.** PCI subsystem `1458:41b5`, a panel that held Gigabyte's
  official LCD firmware F1.4 at the start. Nothing here has run on any other card or on a
  panel that starts from another firmware.
- **You would be writing firmware to the panel's microcontroller with a tool Gigabyte does
  not know about.** If it goes wrong in a way this procedure does not catch, what is left is
  Gigabyte's own updater on Windows. Nobody has tried it from such a state, and it sends the
  same erase command over the same range, so it may not repair what a failed erase left.
  The graphics card itself and its video output are not touched; what is written is the
  small chip that drives the side screen.
- **Start only from a panel that holds Gigabyte's own F1.4 for this card,** as the factory
  or Gigabyte's updater left it, with nothing else written to it since. `status` printing
  `firmware 1.4` is necessary and not enough: this repository's `f14-gif16` reports 1.4 too,
  and no command reads the firmware back. Two things rest on it:
  - The erase test of step 4 is built from that F1.4 and proves something only on top of it.
  - Every write, Gigabyte's included, erases 0x1000-0xEFFF and programs up to 0xF3D7. The
    984 bytes above 0xEFFF are programmed over whatever is there. That is harmless only
    where the panel already holds the same bytes, which all images here share.

  If you do not know the panel's history, a second-hand card for example, do not start.
- **A stalled bus needs a full power-off.** If the panel's bootloader is read at the wrong
  moment it holds the GPU's internal I2C bus until the machine is powered off at the supply.
  The scripts never make that read, and it did not happen in this work.
- `local/lcd_recover.py` refuses any card but `1458:41b5` and any image whose SHA-256 it
  does not know. `local/upload_twopass.py` checks the firmware version, not the card.

## What was done on the panel

Every step is in the logs under `local/`; the last column names the file.

| When | Step | Outcome | Log |
|---|---|---|---|
| 2026-11-22 | Official F1.4 written over itself, as a rehearsal of the flashing path | 7,297 bus writes in 24 s; reports 1.4 | `flash_f14.out` |
| 2026-11-22 | Two-pass uploads of 6.9 KB, 259 KB and 555 KB on F1.4 | each `RESULT: ok` | `upload_twopass.log` |
| 2026-11-26 | The present upload code on F1.4: a 239-frame loop, 555 KB | `RESULT: ok` in 52 s | `upload_loop_f14.out` |
| 2026-11-26 | Erase test image written | 28 s; reports 1.6, so the bootloader's erase works | `flash_erase_test.out` |
| 2026-11-26 | Patched F1.5 (`f15-gif16`) written | 29 s; reports 1.5 | `flash_f15_gif16.out` |
| 2026-11-26 | 300 numbered frames uploaded, 561 KB | `RESULT: ok` in 52 s | `upload_numbered.out` |
| 2026-11-26 | The whole song uploaded: 2,137 frames, 5.24 MB | `RESULT: ok` in 7 min | `upload_song.out` |

After each write the card's owner looked at the panel before going on, and watched the song
at the end: it plays to its end with no problem. A stock firmware would have gone back to
frame 0 after frame 255, about 26 s in.

Why any of this was needed, in two sentences. The stock upload waits much longer after its
header than the panel's flash erase takes, and the panel drops an upload that sends no data
for 30 s, so anything above about 1.7 MB failed; the two-pass upload asks the panel when the
erase is done instead ([AGENTS.md, section 5](../AGENTS.md#5-uploads)). And the stock firmware counts GIF frames
in one byte; the patch replaces that one handler, 99 bytes, with one that counts in 16 bits
(`re/patch/README.md`).

## 0. Set up

Every block of commands below starts in the repository root and returns to it.

```
git clone https://github.com/abdullahkavakli/aorus-lcd && cd aorus-lcd
pip install --target tools pytest keystone-engine unicorn capstone dnfile
pip install --no-deps --target tools imageio-ffmpeg
PYTHONPATH=tools python3 -m pytest -q tests
```

Python 3.11 or newer with Pillow, and the NVIDIA driver. The tests talk to a fake panel
only. Before the firmware images are in place: 101 passed, 18 skipped. Run everything from
this checkout; do not install another copy of `aorus-lcd` beside it.

## 1. Look at the panel

```
python3 -m aorus_lcd status
```

On this card it prints `[1458:41b5] ... (not a verified card)` and
`LCD: firmware 1.4, on, mode ...`.

- If you have installed the `aorus-lcd` service, stop it now and leave it stopped until the
  last step is done. Close anything else that talks to the panel (OpenRGB, a second
  terminal). During a write or an upload nothing else may send to the panel.
- On this card never use `aorus-lcd firmware boot` or `aorus-lcd firmware flash`. They are
  the original project's commands for another card. Here only `local/lcd_recover.py` writes
  firmware.

## 2. Get the firmware and build the patched images

Follow `firmware/README.md`. Afterwards the tests give 118 passed, 1 skipped, and

```
cd local && python3 -I lcd_recover.py check; cd ..
```

prints `sha256 ok` for five images, `the firmware is running (0x61 answers)` and the
panel's status. `check` sends pings and read queries only.

## 3. Rehearsal: the official F1.4 over itself

On a panel that holds that F1.4 this changes nothing, and it proves the whole flashing path
except the erase: entering the bootloader, every write and status poll, the header, the
start of a freshly written image.

**How to run a write, here and in steps 4 and 5.** Detached and with its output in a file,
so that a closed terminal cannot stop it half way. Each write takes about half a minute.

- Ctrl-C does not stop a detached write; it only ends the waiting. Until
  `pgrep -f lcd_recover.py` prints nothing, the write is running: send the panel nothing.
- To abort, and only if you must: `pkill -INT -f 'lcd_recover.py flash'`. Then see "When
  something goes wrong".
- Do not run `status` while a write runs. It would find the bootloader, call the panel
  stuck and suggest `aorus-lcd firmware boot`. Do not follow that suggestion.
- Wait a minute between one write and the next. Started within seconds of a restart, a
  flash may stop with "the bootloader was not reached; nothing was erased"; that is
  harmless, run it again.
- Your runs append to `local/lcd_recover.log`, after the lines of this work.

```
cd local
setsid -w nohup python3 -I lcd_recover.py flash --image f14 --yes \
    > my_flash_f14.out 2>&1 < /dev/null; echo "exit=$?"; cat my_flash_f14.out
cd ..
```

It must end with `the panel reports version 1.4, as F1.4 should` and `exit=0`.

**After every write.** For a few seconds the panel still reports the mode it had saved,
which is what the script's `after:` line shows. When its boot animation ends it switches to
a boot mode, `status` shows `mode 10 (?)`, and it stays there until a mode is selected:

```
python3 -m aorus_lcd status && python3 -m aorus_lcd mode 5 && python3 -m aorus_lcd status
```

Then look at the panel: the GIF that was on it must play as before. Go on only if it does.

## 4. The erase test

Programming flash can only turn 1 bits into 0. F1.4 over itself needs no bit to go the
other way, so step 3 looks the same whether or not the bootloader's erase works. The
patched image is the first write that needs the erase, and without it the panel would be
left with a mix of two images. The erase test image settles the question first: it is the
official F1.4 with four bytes changed so that it reports 1.6, every changed bit from 0 to
1, and the same CRC. On a panel that holds that F1.4, writing it without an erase changes
nothing at all.

```
cd local
setsid -w nohup python3 -I lcd_recover.py flash --image f14-erase-test --yes \
    > my_flash_erase_test.out 2>&1 < /dev/null; echo "exit=$?"; cat my_flash_erase_test.out
cd ..
```

| Outcome | Meaning | Next |
|---|---|---|
| reports 1.6, `exit=0` | The erase works. | select mode 5, look at the panel, go on |
| reports 1.4 | The erase does nothing with this tool. A panel that held the official F1.4 still holds it. | **Stop. Do not write a patched image.** |
| did not start, the bootloader answers | a CRC mismatch or a programming error | `lcd_recover.py restart --yes`, then the same flash once more |
| `WRITE STOPPED` | the script prints the next step | `check`, then the same flash again |

The line `bootloader status replies:` should list `01 5a fe a5` only. `00 00 00 00` (busy)
is known too. Anything else is a reason to stop before step 5.

**Do not upload anything while the test image is on the panel**, and keep the service
stopped: the tool does not know version 1.6 and would fall back to the old single-pass
upload. If you decide against the patch, write `f14` back as in step 3.

## 5. The patched firmware

Only after step 4 ended with 1.6 and `exit=0`. Do not paste this together with the command
of step 4.

```
cd local
setsid -w nohup python3 -I lcd_recover.py flash --image f15-gif16 --yes \
    > my_flash_f15_gif16.out 2>&1 < /dev/null; echo "exit=$?"; cat my_flash_f15_gif16.out
cd ..
```

| Outcome | Meaning | Next |
|---|---|---|
| runs, reports 1.5 | The page holding the version byte was erased and programmed, and the image runs. | select mode 5, look at the panel, go on |
| runs, version could not be read | not known yet | `check`, and judge by the version it shows |
| runs, reports 1.6 | Nothing took; the test image still runs. Why is not known. | Stop, as the script says, and do not upload. `check` is safe to run. |
| runs, reports 1.4 | No erase happened and the bootloader does not check the CRC: a mix of two images. | **Do not select GIF mode.** Stop; this tool cannot repair it. |
| did not start, the bootloader answers | a CRC mismatch: no erase, or a programming error | `lcd_recover.py restart --yes`, then the same flash once more |
| `WRITE STOPPED` | the script prints the next step | `check`, then the same flash again |

The patch is based on F1.5 rather than F1.4 for two reasons: F1.5 waits up to 2 s for a
flash erase where F1.4 gives up after 0.3 s, and the version reads 1.5 afterwards, which
shows that the write took. The stock F1.5 reports 1.5 too, so the number alone does not
show that the patch is there. The next step does.

## 6. The numbered GIF

```
cd local && python3 -I upload_twopass.py /tmp/dry.log --gif ../media/numbered_300.gif --dry-run; cd ..
```

Read what the dry run prints (561,202 bytes, 300 frames, 2,193 chunks, 138 sectors), then:

```
cd local
setsid -w nohup python3 -I upload_twopass.py upload_twopass.log \
    --gif ../media/numbered_300.gif > my_upload_numbered.out 2>&1 < /dev/null; echo "exit=$?"
tail -n 3 upload_twopass.log
cd ..
```

The last log line is the verdict, and only `RESULT: ok` is good. Your runs append to
`local/upload_twopass.log`, after the lines of this work. Then look at the panel: the
numbers must go past 255, up to 299, and start again at 1. (In this work the upload ended
well and the firmware kept running, but nobody reported the numbers; the song of step 7 was
the proof that was seen.)

## 7. Your animation

Build it as `media/README.md` describes, then upload it the same way, dry run first. The
song took 7 minutes: 1,280 sector erases in 33 s, then 20,478 chunks in 385 s. Start a long
upload so that no timeout of your shell or tool can kill it, and send the panel nothing
else until it has finished.

No verdict covers a wrong byte inside the data: the panel has no checksum, no read-back and
no command that reads its flash. So watch the animation once to its end.

`python3 -m aorus_lcd gif FILE` picks the two-pass upload by itself on firmware 1.4 and
1.5 and runs the same code, without the log. Only the logged script was used on the panel.

## Going back to the official firmware

First upload a GIF of at most 256 frames, then `flash --image f14 --yes` (or `f15`). With a
longer GIF in its flash, the stock firmware shows frame 0 after frame 255, and what it
draws then is not known.

## When something goes wrong

- **A write stopped half way.** The script logs `WRITE STOPPED after N of M bus writes` and
  what to do. The panel is dark, in its bootloader, which is never erased. Run `check`; if
  the bootloader answers, run the same flash command again.
- **Nothing answers at 0x61, 0x22 or 0x23.** The bus is stalled. Power the machine off at
  the supply for half a minute. Then run `check` and go by what it reports: the firmware
  runs, or the bootloader answers and the same flash command is run again.
- **The panel ignores commands and steps through its built-in screens** (`status` shows
  widgets and an interval of 2). That is a hidden demo mode, switched on when upload data
  was taken for commands. Only a reset clears it: `lcd_recover.py restart --yes`, which
  erases nothing.
- **A failed upload left the "Loading" screen.** `python3 -m aorus_lcd mode 5` ends it. The
  GIF that was on screen may now stop after one pass; the next successful upload repairs
  that.
- **`RESULT: ok`, but no GIF plays.** The panel missed the second upload header. No query
  can tell this from a good upload. Upload the same GIF again.
- **After a failed upload, small uploads keep failing with "no erase in progress".** A
  known problem, see below. Upload any GIF above about 200 KB once.

## Known problems and open questions

- After an upload that stopped between its last chunk and its end marker, two-pass uploads
  of about 100 KB or less (stills, text, logos) are refused until a larger one has
  succeeded (`re/review/ROUND2_FIXES_REVIEW.md`, finding 1, with a prototype of the fix in
  `re/review/opus4/`). It is not fixed.
- Nobody has timed a frame. The delay is 102 ms for the song; the firmware moves on when a
  draw ends at or past the delay, so a frame may take longer.
- That the song starts again after its last frame was not reported in so many words, only
  that it plays to its end. In the emulator the patched handler wraps to frame 1.
- Avoid `text --wave` on this firmware: it uploads with 64 KB erases and shortens the 30 s
  timeout to a few seconds until the panel restarts.
- The bootloader is not in any image and was never analysed. Whether it checks the CRC it
  is given, whether it erases beyond 0xEFFF, and what it does with a new erase command or a
  ping in the middle of a write, is unknown.
- The flashing script does not itself refuse the erase test on a panel that does not report
  1.4, or the patched image on one that does not report 1.6. Keeping to the order is up to
  you.

## How this was made

The reverse engineering, the patch, the scripts and these documents were written by AI
agents (Claude Code) working for the card's owner, who approved every firmware write and
judged the results by eye. Other agents reviewed the patch, the flashing script, the upload
code and this guide against the firmware binaries and the logs; the reports on the code are
in `re/review/`. No person has checked the disassembly work line by line. What speaks for it
is that each step on the real panel ended the way the analysis said it would.
