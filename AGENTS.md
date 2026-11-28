# AGENTS.md: technical notes for AI agents and developers

This file explains how the project works and how to work on it safely. The README is the
plain-language overview for people; this file is the technical one. Read it before you
change code or send anything to a panel.

## 1. Rules: a real panel may be attached

This code drives real hardware. Mistakes can leave the panel dark until the machine is
powered off at the supply, or leave firmware on it that Linux cannot repair.

- **Ask the card's owner before anything that sends to the panel.** That includes
  `python3 -m aorus_lcd` with any command, `local/lcd_recover.py` in any mode (`check` opens
  the bus too), and `local/upload_twopass.py` without `--dry-run`. Ask again for every
  firmware write, naming the image.
- **Never read from the bootloader (I2C 0x22/0x23) without a status request first.** An idle
  read makes it hold the bus, and only a full power-off releases it. The code never does
  this; keep it that way. Never read from 0x75 (the RGB controller) either.
- **During a firmware write or an upload, send the panel nothing else.** Any command frame
  ends an upload. A ping during a write is untested.
- **On the STEALTH ICE never use `aorus-lcd firmware boot` or `aorus-lcd firmware flash`.**
  They belong to the original project and the MASTER card. Here only `local/lcd_recover.py`
  writes firmware.
- No reboots or power-offs without the owner's say. No `sudo`; install into `tools/`.
- Gigabyte's firmware and any video stay out of git (`.gitignore`). Do not add images,
  disassembly listings or dumps of the firmware.
- Tests, `--dry-run` and the emulator scripts touch no hardware and need no permission.
- When you finish a change to the upload or flashing code, have it reviewed independently
  against the firmware binaries (see `re/review/` for how earlier reviews were done).

## 2. Repository map

| Path | What it is |
|---|---|
| `aorus_lcd/` | The tool: CLI, service, web UI, upload and flashing code |
| `tests/` | pytest suite against fake panels; no hardware |
| `local/` | Scripts for the STEALTH ICE, and the logs of every run on the real panel |
| `re/f14/`, `re/f15/` | Static analysis of LCD firmware F1.4 and F1.5 (`REPORT.md` in each) |
| `re/patch/` | The patch for GIFs of more than 256 frames, its builders and emulator test |
| `re/review/` | Independent review reports and their check scripts |
| `docs/` | Tool reference, step-by-step guide, Bad Apple!! case study; `docs/img/` holds the frame-rate comparison GIF (`local/fps_compare_gif.py`) |
| `firmware/`, `media/` | Empty but for instructions; the reader supplies Gigabyte's files and videos |
| `extras/aorus_lcd_fw_update/` | Bootloader-entry module from jfrmorales/aorus-lcd-extras (MIT) |
| `tools/` | Local installs, not in git; `tools/README.md` lists them |

Code layout inside `aorus_lcd/`:

- `transport/nvrm.py`: talks to the NVIDIA resource manager through `/dev/nvidiactl` with
  `ctypes`: root client, `NV01_DEVICE_0`, `NV20_SUBDEVICE_0`, `NV40_I2C`, then
  `NV402C_CTRL_CMD_I2C_TRANSACTION` on internal port 1 at a per-call speed (400 kHz by
  default). No root, no kernel module. Transports only talk to 0x61 (LCD firmware),
  0x22/0x23 (bootloader) and write-only to 0x75 (RGB). `--transport i2c-dev` uses
  `/dev/i2c-N` instead (needs `smbus2`; the NVIDIA kernel driver runs it at 100 kHz).
- `protocol.py`: 256-byte command frames `[opcode, CB 55 AC 38, ...]` (the firmware ignores
  shorter ones), 4-byte replies, upload framing, frame tables, the RLE encoder
  (byte-identical to Gigabyte's `Compress_RLE`), overlay commands `E1`/`EA`/`E3`, payload
  checks (`upload_problem`).
- `panel.py`: pacing, mode handling, a cross-process bus lock (an abstract Unix socket),
  and `TwoPassUpload`.
- `render.py`, `content.py`: Pillow rendering to little-endian RGB565, 320x170. A still is
  a GIF of two identical frames (a one-frame GIF leaves a garbled "Loading" screen).
- `controller.py`, `daemon.py`, `web.py`, `static/index.html`: the service and the web UI
  on 127.0.0.1:5090. `sensors.py`: NVML. `lighting.py`: RGB. `firmware.py`: bootloader
  protocol and CRC-16.

## 3. Build and test

```
pip install --target tools pytest keystone-engine unicorn capstone dnfile
PYTHONPATH=tools python3 -m pytest -q tests        # 101 passed, 18 skipped without firmware images
                                                   # 118 passed, 1 skipped with them
cd re/patch && python3 -I emu_test.py              # needs the images; ends with ALL CHECKS PASSED
```

`firmware/README.md` says how to get the images. Run Python that reads Gigabyte's files
with `-I`. The scripts in `local/` and `re/patch/` find their files relative to
themselves; many record scripts in `re/` assume the checkout is at `/home/user/aorus-lcd`.

## 4. The panel

- **Hardware.** A 320x170 display driven by its own microcontroller, a Holtek HT32F1xxxx
  (Cortex-M3), on the GPU's internal I2C port. LCD firmware at 0x61, its IAP bootloader at
  0x22. The application image is linked at 0x1000 (58,328 bytes for F1.4 and F1.5); the
  bootloader at 0x0000-0x0FFF is in no image and was never analysed.
- **Storage.** Two SPI flash chips. Chip 2 holds two GIF banks, at 0x0 and 0x1000000; each
  upload goes to the bank that is not on screen. The tool refuses a GIF that, with its
  erased sectors, does not fit in 16 MB.
- **Modes.** 0-2 Gigabyte stat screens, 3 image, 4 text, 5 GIF, 6 clock, 7 carousel. After
  a restart the panel reports its saved mode during the boot animation, then sits in a boot
  mode (`status` shows `mode 10 (?)`) until a mode is selected.
- **Replies used by the upload checks** (verified in the firmware and on the panel):
  - `D7` (flash job) sets only its first two bytes, `[D7, job]`; the last two are left over
    from the previous reply. Job 1 = erasing, 0 = idle.
  - `D8` (GIF banks) answers `[D8, bank on screen, flag of bank 1, flag of bank 2]`. The end
    of an erase sets both flags to 1 (in GIF mode); a rollback sets the new bank's flag to
    2; `F2` end sets the flag of the bank it leaves to 2. Steady state: `d8 01 01 02` or
    `d8 02 02 01`. A restart zeroes the reply buffer.
  - In upload mode the firmware answers every command frame as `D6`.

## 5. Uploads

The upload is `F2` begin, the `F1` header (payload length, frame count, delay, erase mode),
the data in 256-byte chunks, `F2` end. The panel erases 4 KB sectors after `F1`, programs
the chunks, and at `F2` end switches to the new bank.

### What goes wrong on the STEALTH ICE with LCD firmware 1.4 and 1.5

Found by static analysis (`re/f14/REPORT.md`, `re/f15/REPORT.md`) and confirmed on the panel:

- **30 s idle rollback.** After the erase, if no data arrives within 30 s of the last erase
  step, the panel silently leaves upload mode and rolls back. The stock tool waits
  0.3 s + 0.1 s per sector after `F1`, but a sector erase takes 26-32 ms, so above about
  1.7 MB the wait runs into the 30 s limit. Total upload time does not matter.
- **Leftover data runs as commands.** Out of upload mode, each remaining 256-byte chunk is
  run as a command chosen by its first byte. GIF data can then rewrite saved settings or
  switch on a hidden demo mode (opcode `0x77`: overlay reads `DF 3F 02`, the mode steps
  1, 2, 3, 7 every 4 s). Only a controller restart clears it:
  `local/lcd_recover.py restart --yes`, which erases nothing.
- **8-bit frame counter.** A GIF plays at most 256 frames; after frame 255 the stock
  firmware shows frame 0. One delay for the whole GIF, at most 255 ms.
- **No checksum.** Neither `F1` nor the chunks carry a checksum, the firmware does not read
  back what it programmed, and no command reads the flash. The tool can tell that every
  chunk arrived, not that every byte is right. Look at the panel.
- **64 KB erases** (`text --wave`) are not waited for long enough and shorten the 30 s
  timeout to a few seconds until the panel restarts. Avoid them on this firmware.
- Gigabyte's F1.5 differs from F1.4 in 8 bytes: the version byte, and three flash wait
  limits raised from 300 ms to 2000 ms. It fixes neither of the first three points.

### The two-pass upload (`TwoPassUpload` in `aorus_lcd/panel.py`)

Selected automatically for firmware 1.4 and 1.5; `--upload single|two-pass` overrides.

1. `D8` to learn the banks. `F2` begin and `F1`: the panel starts erasing.
2. `11 CB 55 AC 38 AB CD EF`: the panel leaves upload mode; the erase carries on.
3. Poll `D7` until the flash job is idle.
4. `F2` begin and the same `F1` with byte 17 = 0 (no erase), the data, then `F2` end.

The gap between erase and data is then about a second at any size. Checks along the way:

- Every `D7` reply must end in the two flag bytes the first `D8` left in the reply buffer;
  a restarted panel has zeroed them.
- An erase of more than 50 sectors must be seen running. A shorter one may be over before
  the first poll; it must still be seen if the new bank was already flagged before the
  upload.
- No chunk may take more than 20 s.
- After the last chunk and before `F2` end, `D8` is asked once and **never repeated**. A
  panel that took every chunk has left upload mode and answers; one that lost a chunk still
  waits for data and answers `D6`; one that rolled back shows the new bank as not filled.
  `F2` end switches banks in all three cases, so it is sent only in the first. A panel that
  lost one byte does not answer this query but would answer a second one.
- After `F2` end the panel must show the other bank on screen and filled.

Not covered: a wrong byte inside a chunk, and a panel that missed only the second `F1`
(it answers like a good upload, then switches to the erased bank; upload again).

Payload checks before anything is sent (`protocol.upload_problem`): no chunk may carry
`CB 55 AC 38` at bytes 1-4 (it would be taken for a command), and the data may not contain
`01 81 FE 7E` (the start of the bootloader-entry command).

Measured on the panel (`local/upload_twopass.log`):

| Firmware | GIF | Payload | Erase | Data |
|---|---|---|---|---|
| official 1.4 | 239 frames | 555 KB | 136 sectors, at most 3.9 s | 2,167 chunks, 40.7 s |
| patched 1.5 | 300 frames | 561 KB | 138 sectors, at most 3.9 s | 2,193 chunks, 41.4 s |
| patched 1.5 | 2,137 frames | 5.24 MB | 1,280 sectors, at most 32.7 s | 20,478 chunks, 385.1 s |

After a failed two-pass upload: the "Loading" screen can stay (when the panel took every
chunk but `F2` end never came; `mode 5` ends it), and the previous GIF usually has the new
GIF's frame count and delay, so it may stop after one pass. A successful upload repairs both.

## 6. The firmware patch (`re/patch/`)

`gif16.s` replaces the GIF mode handler (0x982c-0x98a7; 99 bytes change) with one that
keeps a 16-bit frame number at 0x20003c10, above all RAM the firmware uses. The shared
8-bit frame byte at 0x20000021 becomes a restart request for the GIF handler; other modes
use it as before. Built on both official images:

| Image | Name in `lcd_recover.py` | Reports | SHA-256 (start) |
|---|---|---|---|
| official F1.4 | `f14` | 1.4 | `dfdbb0bf` |
| official F1.5 | `f15` | 1.5 | `9b2f1f86` |
| F1.4 + patch | `f14-gif16` | 1.4 | `105d8d13` |
| F1.5 + patch | `f15-gif16` | 1.5 | `9434b0cb` |
| erase test | `f14-erase-test` | 1.6 | `5186c668` |

The F1.5 base is used because F1.5 waits up to 2 s for a flash erase (on F1.4 an erase
slower than 300 ms makes `main` return, after which the chip almost certainly resets, and
the whole song needs 1,280 erases), and because the version then reads 1.5, which shows the
write took. Details, evidence and limits:
`re/patch/README.md`.

## 7. Writing firmware (`local/lcd_recover.py`)

- The sequence is the one in Gigabyte's `GvLcdFwUpdate.dll`: the firmware is asked to
  reboot into its bootloader (`01 81 FE 7E ...`), then erase `0x8203` over 0x1000-0xEFFF,
  CRC header `0x8104`, program `0x8204` from 0x1000 in 8-byte blocks with CRC-16, start
  `0x8102`. 7,297 bus writes, about 25-30 s at 100 kHz.
- The script accepts only the five images above, by SHA-256, and only on card `1458:41b5`.
  After a write it compares the reported version with the image's and fails on a mismatch.
- **The erase is first needed by the patched image.** Programming only turns 1 bits into 0;
  F1.4 over itself needs none to go the other way, so it proves nothing about the erase.
  `f14-erase-test` is F1.4 with four bytes changed (0 to 1 only, same CRC) so that it
  reports 1.6: reporting 1.6 proves the erase works; 1.4 means it does not.
- **0xF000-0xF3D7 is programmed but never erased**, by this tool and by Gigabyte's. All
  five images hold the same bytes there, so a write is harmless only on a panel that
  already holds them: one that started from Gigabyte's own F1.4.
- Known bootloader replies to a status request: `01 5a fe a5` (ready), `00 00 00 00` (busy).
- Run writes detached (`setsid -w nohup ... > file`); abort only with `kill -INT`. A write
  that stops leaves the panel in its bootloader, which is never erased: `check`, then the
  same flash again. Nothing answering at 0x61, 0x22 or 0x23 means a stalled bus: power off.
- The firmware never clears its bootloader mailbox value, so a later crash may end in the
  bootloader; `restart --yes` starts the firmware again.

The full procedure for people is `docs/long-gifs-on-stealth-ice.md`.

## 8. Known problems and open questions

- After an upload that stopped between its last chunk and `F2` end, both bank flags stay 1,
  and every two-pass upload of about 26 sectors or fewer then fails with "no erase in
  progress" until a larger upload succeeds. A prototype fix is in `re/review/opus4/`
  (`opus4_fix_prototype.py`): in that state the erase-pass `F1` declares 51 sectors.
- `FakeLcd14` in `tests/test_panel_daemon.py` flags the new bank at every `F1`; the firmware
  flags both banks when an erase ends, in GIF mode only.
- `lcd_recover.py` does not refuse `f14-erase-test` on a panel that does not report 1.4, or
  `f15-gif16` on one that does not report 1.6.
- Real frame time on the panel was never measured.
- Bootloader behaviour (CRC check, erase range, commands in the middle of a write) is unknown.
- Whether the GIF flash chip is exactly 32 MB is not known; it does not limit uploads.

## 9. Records

- `local/*.log` and `local/*.out` are the record of every run on the real panel. Readers'
  runs append to the same logs.
- `re/review/*.md` are review reports as written. They cite `handoff.md`, a working note
  that is not in this repository, and files that are not shipped (`re/README.md`).
- The reverse engineering, the patch and these documents were written by AI agents
  (Claude Code) for the card's owner, who approved every firmware write.
