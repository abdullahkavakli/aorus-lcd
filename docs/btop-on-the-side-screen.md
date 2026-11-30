# Live btop on the AORUS RTX 5090 STEALTH ICE side screen

The CPU box of [btop](https://github.com/aristocratos/btop), live on the side screen (the
LCD Edge View) of an AORUS GeForce RTX 5090 STEALTH ICE, redrawn about once a second.
It shows the load of every CPU thread, the total CPU load and temperature, the GPU load,
VRAM and GPU temperature, and a CPU graph above a GPU graph.

![btop's CPU box as aorus-lcd draws it for the 320x170 side screen, enlarged four times](../media/btop_preview/cpu_cropped@4x.png)

*What `aorus-lcd btop` draws, enlarged four times. Made offline by `local/btop_preview.py`
with the same code that draws on the panel; not a photo of the screen.*

The stock firmware cannot draw what the computer sends live. It shows its own stat
screens, or a picture, text or GIF stored in the panel's flash. Uploading a new picture every second would take seconds each time and wear out the
flash. So this needs one more small firmware change, `f15-btop`: a command that draws
straight on the screen and never touches the flash. The computer runs btop in a hidden
terminal and sends the characters that changed.

## Read this first

- **This was done on one card**, the same STEALTH ICE as the long GIFs, with btop 1.3.0
  on Ubuntu 24.04.
- **It needs another firmware write.** `f15-btop` is `f15-gif16` (the long-GIF firmware)
  plus the drawing command. Everything in the
  [long-GIF guide's warnings](long-gifs-on-stealth-ice.md#read-this-first) applies here too.
- **Start only from a panel that runs `f15-gif16`,** written as the
  [long-GIF guide](long-gifs-on-stealth-ice.md) describes, from Gigabyte's own F1.4. If your
  panel still runs Gigabyte's firmware, do that guide first, up to and including step 5.
- **Long GIFs keep working.** `f15-btop` changes nothing in the GIF player. It reports
  version 1.5, like `f15-gif16`; `status` then adds "with the drawing command".
- **The hidden demo mode is gone.** The new code takes the place of a hidden demo mode
  (command `0x77`). On `f15-btop` that command does nothing.

## What was tested on a real panel, and what was not

On 2026-11-29, on the card of this work:

- `f15-btop` was written over `f15-gif16`: 7,297 of 7,297 bus writes, the bootloader
  answered `01 5a fe a5` (ready) every time, and the panel then reported version 1.5 with
  the drawing command (`exit=0`). `mode 5` brought the GIF back, as before.
- The card's owner ran `python3 -m aorus_lcd btop --log-updates` and confirmed by eye that
  it works. Nothing was noted about colours or flicker.
- Left running in the background, it drew btop for 14 hours without one failure in its
  log, and `kill -TERM` then stopped it cleanly: "stopped; the earlier mode is back", and
  `status` showed mode 5 (the GIF).

On 2026-11-30, on the same card:

- **The speed.** A 30-second run with `--log-updates` at the default 1000 ms logged 59
  updates. The first full repaint took 38 frames of 256 bytes in 0.38 s. An update took
  1 frame (median) to 4 frames (most), 22 ms (median) to 49 ms (most). One frame takes
  about 10 ms on the bus, the closing empty frame included. So at 1000 ms the bus is busy
  for about 2 to 5 % of the time, and the interval could go a good deal lower.
- **The fallback.** btop was started, killed after 10 s with `kill -9` (no clean stop),
  and `status` was asked about once a second. It showed mode 8 ("drawing from the
  computer") until 8.7 s after the kill, and mode 5 (the GIF) at 9.8 s: the panel went
  back by itself, as the 10 s keep-alive says. No btop process was left behind.

**Not tried on a real panel yet:**

- **The way back to `f15-gif16`.** The write itself is the same one that put `f15-gif16`
  on this panel the first time, and every byte that `f15-btop` changes lies in the area the
  bootloader erases. But writing `f15-gif16` over `f15-btop` has not been done.

## What you need

- A STEALTH ICE whose side screen runs `f15-gif16` (see above).
- btop (`sudo apt install btop` on Ubuntu; version 1.3.0 was used).
- The X11 5x8 font, `/usr/share/fonts/X11/misc/5x8-ISO8859-1.pcf.gz`. On Ubuntu it comes
  with the package `xfonts-base`.
- This repository, set up as in step 0 of the long-GIF guide, with the firmware images
  built as `firmware/README.md` describes.

Your own btop settings are not read or changed: `aorus-lcd btop` runs btop with a
throwaway settings file of its own.

Every block of commands below starts in the repository root and returns to it.

## 1. Build `f15-btop` and check it

Follow [firmware/README.md](../firmware/README.md), step 3. It builds `f15-btop` with the
other images and runs the emulator checks. Then:

```
sha256sum re/patch/out/lcd_f15_btop.bin
```

must print `90ddac4c9dae5d0a0f8ce09188d589d8fe6f12b36d73a169f2c6a530dd65678d`. The builder
stops on any other result, so this is a second look, not a new check.

```
cd local && python3 -I lcd_recover.py check; cd ..
```

prints `sha256 ok` for six images, `f15-btop` among them, `the firmware is running
(0x61 answers)` and the panel's status, with `'firmware': '1.5'` and `'drawing': False`
until `f15-btop` is written. `check` sends pings and read queries only.

## 2. Write `f15-btop`

Stop the `aorus-lcd` service if you use it, and close anything else that talks to the
panel. Run the write detached, as in the long-GIF guide (its step 3 explains why, and what
not to do while a write runs). It takes about half a minute.

```
cd local
setsid -w nohup python3 -I lcd_recover.py flash --image f15-btop --yes \
    > my_flash_f15_btop.out 2>&1 < /dev/null; echo "exit=$?"; cat my_flash_f15_btop.out
cd ..
```

It must end with `the panel reports version 1.5 with the drawing command, as F1.5 +
long-GIF patch + drawing command should` and `exit=0`. If it ends in any other way, the
script says what to do next, and "When something goes wrong" in the
[long-GIF guide](long-gifs-on-stealth-ice.md#when-something-goes-wrong) explains the cases.
Send the panel nothing else until you have read them.

After the write the panel plays its boot animation and then waits in a boot mode. A
firmware write does not touch the GIF in flash, so it comes back with:

```
python3 -m aorus_lcd mode 5 && python3 -m aorus_lcd status
```

`status` should show `firmware 1.5 with the drawing command (f15-btop)` and `mode 5 (gif)`.

## 3. Run btop on the side screen

```
python3 -m aorus_lcd btop
```

The screen should flash once and then show btop's CPU box. Ctrl+C stops it, and the mode
that was on screen before (usually the GIF) should come back within a second or two.

| Option | What it does |
|---|---|
| `--interval MS` | how often btop updates, in milliseconds; default 1000, at least 100 |
| `--layout cropped` | the CPU box without btop's outer frame and its labels (the default) |
| `--layout whole` | btop's whole 64x21 terminal, frame and labels included |
| `--set NAME=VALUE` | one more line for btop's settings file, for example `--set color_theme='"TTY"'`; can be given more than once |
| `--log-updates` | log every update: frames sent and time taken |
| `--pid-file PATH` | write the process id to PATH while it runs |

The interval is a guess until someone measures it on a panel (see above). With
`--log-updates`, each line says how many frames an update took and how long, which is
the measurement that is still missing.

**While btop runs, nothing else may change the panel's mode or settings.** Do not run
the `aorus-lcd` service, `apply`, `daemon`, `mode` or any upload at the same time. They
would fight over the mode, and a saved setting can leave the panel in the drawing mode
after a restart (see "Known problems" below). A second `aorus-lcd btop` refuses to start
with `aorus-lcd btop is already running`.

## 4. Leave it running in the background

```
mkdir -p local/btop-run
setsid nohup python3 -m aorus_lcd btop --pid-file local/btop-run/btop.pid \
    > local/btop-run/btop.log 2>&1 < /dev/null &
```

To stop it, and bring the earlier mode back:

```
kill -TERM "$(cat local/btop-run/btop.pid)"
```

The log and the pid file stay in `local/btop-run/`, which git ignores. If the panel stops
answering, for example while it restarts, the command keeps trying, and gives up after
30 seconds in which no update worked.

## If the computer stops sending

Every frame carries a keep-alive time: five update intervals, but at least 10 seconds
(10 s with the default interval). If the panel accepts no frame for that long, because
the program was killed, crashed or the computer hangs, it goes back to the mode it showed
before by itself. So a lost program leaves the GIF, not a frozen btop picture. On the
real panel, after `kill -9`, the GIF was back 9.8 s later.

## What to check by eye

No query can show these; only a look at the screen can.

| Look at | Right | Wrong, and what it would mean |
|---|---|---|
| the start | one short flash, then btop's CPU box | repeated flashes: the command keeps selecting the drawing mode again; its log says why |
| letters and lines | sharp 5x8 letters, frame lines that join, braille graphs | scrambled stripes in every character: the screen fills small areas in another order than expected. Nothing is harmed; stop it and report it |
| colours | as in the picture above: green to red graphs, grey lines, black background | red and blue swapped, or everything inverted: report it |
| position | the picture fills the screen, with a 1-pixel black line above and below | shifted up or down: stop it and report it |
| updates | numbers change every second, graphs move | characters that stay behind: frames were lost; with `--log-updates` the log shows repaints |
| Ctrl+C | the GIF again within a second or two | a still btop picture: run `python3 -m aorus_lcd mode 5`; the panel also falls back by itself after 10 seconds |

## Going back to `f15-gif16`

Stop btop first (the GIF comes back). Then write `f15-gif16` the same way as in step 2:

```
cd local
setsid -w nohup python3 -I lcd_recover.py flash --image f15-gif16 --yes \
    > my_flash_f15_gif16.out 2>&1 < /dev/null; echo "exit=$?"; cat my_flash_f15_gif16.out
cd ..
```

It must end with `the panel reports version 1.5, as F1.5 + long-GIF patch should` and
`exit=0`. A panel that still reports the drawing command means the write did not take; the
script then stops with an error. Afterwards `python3 -m aorus_lcd mode 5` brings the GIF
back. This way back has not been tried on a real panel yet.

## Known problems and limits

- **A saved drawing mode.** `aorus-lcd btop` never saves the drawing mode. But if another
  program makes the panel save its settings while btop runs (an upload does), the drawing
  mode is saved with them. After the next restart the panel then stays on a still screen,
  with no keep-alive, until `python3 -m aorus_lcd mode 5`.
- **Only the CPU box.** 64x21 characters of 5x8 pixels is all that fits on 320x170 pixels.
  btop's other boxes do not fit next to it.
- **The interval** is not measured on the panel (see above).
- **Gigabyte's Windows tools** may read the byte that now marks the drawing command in the
  version reply. Whether they do is not known. Recovery with `local/lcd_recover.py` uses
  the bootloader and does not depend on it.

## How it works

The technical side is in [AGENTS.md](../AGENTS.md), section 8: the drawing command `B0`,
the quiet mode, the keep-alive, and how the computer sends the changed characters. The
firmware change itself, its addresses, its tests in the emulator and its independent
review are in [re/patch/README.md](../re/patch/README.md), section "f15-btop: drawing from
the computer".
