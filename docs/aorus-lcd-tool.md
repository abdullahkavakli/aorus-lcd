# AORUS LCD Edge View tool reference: commands, web UI, RGB lighting, boot service

Everything the `aorus-lcd` tool can do on the side screen of Gigabyte AORUS GeForce RTX 50
cards, from the original project by c-drew, with the additions for the STEALTH ICE. For
an overview start with the [README](../README.md); for how it works inside, see
[AGENTS.md](../AGENTS.md).

## Install

Requirements: Python 3.11+, Pillow, the NVIDIA driver (open or proprietary), and
`rsvg-convert` (librsvg) for SVG logos.

```bash
git clone https://github.com/abdullahkavakli/aorus-lcd
cd aorus-lcd
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/aorus-lcd status
```

On the original author's MASTER card this prints:

```
GPU:       NVIDIA GeForce RTX 5090 [1458:416e] at 0000:01:00.0
LCD:       firmware 1.3, on, mode 3 (image)
Overlay:   temp, clock, usage, power (rotating every 3s)
```

On a STEALTH ICE the first line ends in `(not a verified card)`; that is expected.

The rest of this page writes commands as `aorus-lcd`. That command exists inside the venv
(`.venv/bin/aorus-lcd`, or on `PATH` after `source .venv/bin/activate`) and, after
`install.sh`, as `/usr/local/bin/aorus-lcd`. With Pillow installed you can also run
`python3 -m aorus_lcd ...` from the repository root without installing anything.

## Commands

| Command | What it does |
|---|---|
| `status` | GPU, panel firmware, display mode, overlay; detects a stuck bootloader; marks cards other than the MASTER 32G as "not a verified card" |
| `logo FILE [--color C] [--scale S] [--anchor A] [--offset X,Y] [--pulse]` | SVG/PNG logo recoloured on black (default red, scale 0.8); `--pulse` uploads a breathing-glow GIF |
| `image FILE [--fit contain\|cover]` | a picture, fitted to 320x170 |
| `gif FILE [--fit contain\|cover] [--frame-delay MS]` | an animated GIF |
| `text "..." [--color C] [--size N] [--font F] [--wave]` | a text message; `--wave` = the panel's own animated rainbow wave (avoid it on the STEALTH ICE) |
| `overlay [--widgets ...] [--color C] [--data-pos X,Y] [--rotate SEC] [--off]` | the firmware's stats widgets (default `temp,usage,power`), chosen from `temp clock usage fan vram_clock vram fps power`. `fps` always shows 0: NVML has no frame rate |
| `stats [--interval SEC]` | feed live values to the overlay in the foreground |
| `power on\|off`, `mode N` | panel power; modes 0-2 Gigabyte stat screens, 3 image, 4 text, 5 gif, 6 chibi clock, 7 built-in carousel |
| `gui` | open the web UI (starts the service in the foreground if it is not running) |
| `apply`, `daemon` | apply a config once, or run the service (with the web UI) |
| `query HEX` | send a read command (`de`, `df`, `d6`, `eb 02` ...) and print the 4-byte reply |
| `btop [--interval MS] [--layout cropped\|whole] [--set NAME=VALUE] [--log-updates] [--pid-file PATH]` | live btop (its CPU box) on the screen; Ctrl+C puts the earlier mode back. Only on a STEALTH ICE with the patched firmware `f15-btop`, below |
| `firmware extract/boot/flash` | bootloader recovery for the MASTER card, below. Not for the STEALTH ICE |

The content commands (`logo`, `image`, `gif`, `text`) also take `--preview out.png` to render
without touching the hardware, `--background C`, `--chunk-delay SEC`, and
`--upload auto|single|two-pass` (`auto` picks the two-pass upload on LCD firmware 1.4 and
1.5; see [AGENTS.md, section 5](../AGENTS.md#5-uploads)). Global options go before the
command: `--gpu PCI` picks the card, `--transport nvrm|i2c-dev`, and `--speed KHZ` sets the
nvrm bus speed (default 400).

Layout notes: the firmware draws the stats block (a small label over a big value) from
`--data-pos` (default `146,64`) toward the right edge, and it runs off the bottom of the 170 px
panel for y much above 64. A square logo on the left makes a clean two-column layout
(`logo icon.png --anchor left --offset 20,0 --scale 0.7`); a wide wordmark fits in the top band
(`--anchor top --scale 0.62 --offset 0,8`). The overlay style is stored per display mode;
`overlay` sets image and GIF mode together.

Everything is sent through the panel's GIF mode, RLE-compressed; a still is a GIF of two
identical frames (a one-frame GIF leaves the panel on a garbled "Loading" screen).
Gigabyte's separate image/text framebuffers are unreliable on firmware 1.3 (a raw upload
can complete and draw nothing) and cannot take compressed data, so a still logo uploads in
~3 s instead of ~12 s.

## Live btop (STEALTH ICE with `f15-btop` only)

`btop` runs [btop](https://github.com/aristocratos/btop) in a hidden terminal and draws its
CPU box on the screen after every update. It needs the patched firmware `f15-btop` and
stops at once on any other; `status` shows that firmware as `firmware 1.5 with the drawing
command (f15-btop)`. How to get there, and what was tested:
[btop on the side screen](btop-on-the-side-screen.md).

```bash
aorus-lcd btop                          # Ctrl+C stops it and brings the earlier mode back
aorus-lcd btop --interval 2000 --layout whole
```

| Option | Default | What it does |
|---|---|---|
| `--interval MS` | 1000 | btop's update interval; at least 100 |
| `--layout cropped\|whole` | `cropped` | `cropped`: the CPU box without btop's outer frame and its labels; `whole`: btop's whole 64x21 terminal |
| `--set NAME=VALUE` | | one more line for btop's settings file, for example `--set color_theme='"TTY"'`; repeatable |
| `--log-updates` | off | log every update with its frames and time |
| `--pid-file PATH` | none | write the process id to PATH while it runs, for a run in the background |

btop runs with a throwaway settings file, so your own btop settings are neither read nor
changed. Only one `btop` runs at a time. While it runs, do not run the service, `apply`,
`mode` or an upload: they would fight over the screen's mode. If the program is killed, the
screen should go back to its earlier mode by itself after 10 seconds (five intervals, at
least 10 s); so far that was seen in the emulator only.

## Web UI

The service serves a small control page at **http://127.0.0.1:5090** (also "AORUS LCD" in
your app launcher after `install.sh`): drop in a logo, image or GIF, type text, pick a
colour, see an exact preview (the same renderer that uploads, animations included), send it,
and tune the stats overlay and the GPU's RGB lighting. **Presets** save a whole look (screen
+ stats + lighting) and switch in one click. Choices made there persist across reboots. If
you edit `/etc/aorus-lcd/config.toml` afterwards, the file wins and the choices made in the UI
are dropped.

Without the service, `aorus-lcd gui` starts the same thing in the foreground and opens it.

It only listens on 127.0.0.1, rejects requests from other sites (Host check + a required
header), and grants nothing a local program could not already do.

## Run it at every boot

```bash
mkdir -p my-lcd
cp examples/config.toml my-lcd/config.toml     # edit it; put your logo in my-lcd/ too
sudo scripts/install.sh my-lcd                  # /opt/aorus-lcd + /etc/aorus-lcd + systemd
journalctl -u aorus-lcd -f
sudo systemctl reload aorus-lcd                 # after editing /etc/aorus-lcd/config.toml
```

`install.sh` copies the files in `my-lcd/` (files only, no subdirectories) to
`/etc/aorus-lcd/`, and the service reads them from there; it cannot see your home directory.
So set `source` in the config to `/etc/aorus-lcd/<your file>`, as the example does. Without a
directory argument, `install.sh` keeps an existing `/etc/aorus-lcd/config.toml`, or installs
the example config if there is none.

The service runs as an unprivileged dynamic user. It uploads your content only when it
changed (the panel keeps its image across power cycles, and every upload rewrites its
flash), turns on the stats overlay, and keeps it fed. See
[`examples/config.toml`](../examples/config.toml) for every option.

Stop the service before you follow the [STEALTH ICE guide](long-gifs-on-stealth-ice.md):
nothing else may talk to the screen during a firmware write or a long upload.

## GPU RGB lighting

The card's RGB Fusion 2 controller (0x75) sits on the same I2C bus, so the tool can set it
too: static, breathing, flashing, colour cycle, wave, gradient, colour shift, tricolour,
dazzle or off, brightness 1-10, speed 1-6, saved to the card so it survives reboots. It is
**off by default** (`[lighting] enabled = false`) so it never fights OpenRGB. The controller
is write-only: the tool never reads it (a read wedges the bus) and only writes at 400 kHz.
The packets address the MASTER's six-zone layout; on other cards the zones may not match.
Protocol from OpenRGB's `GigabyteRGBFusion2BlackwellGPUController` via CodeTorchAI/AorusLcd.

## Black screen? Firmware recovery

This section is about the **RTX 5090 MASTER 32G**. On the STEALTH ICE use
`local/lcd_recover.py` and the [guide](long-gifs-on-stealth-ice.md#when-something-goes-wrong)
instead, never `aorus-lcd firmware boot` or `flash`.

Symptom: the side screen is black (or never shows anything), `aorus-lcd status` reports
**STUCK IN BOOTLOADER**, and a scan of the GPU's internal I2C port shows `0x22` (or `0x23`)
but not `0x61`. The LCD's microcontroller is sitting in its IAP bootloader because its
application firmware is missing or corrupt (an interrupted update, for example). Power cycles
do not help; asking it to start the app does nothing.

**Which cards:** `firmware flash` accepts only firmware images whose SHA-256 it knows, and
only on the card they belong to. Today that is one image, LCD firmware 1.3 from
`GV-N5090AORUSM-32GD_LCD_F1.3.exe`, for the RTX 5090 MASTER 32G (`1458:416e`). With any other
card or firmware version, `flash` refuses.

```bash
aorus-lcd firmware boot                        # try starting the installed firmware first
# Download the LCD firmware for your card from Gigabyte's support page, e.g.
# GV-N5090AORUSM-32GD_LCD_F1.3.exe, then:
pip install dnfile                             # in the venv: .venv/bin/pip install dnfile
aorus-lcd firmware extract GV-N5090AORUSM-32GD_LCD_F1.3.exe -o lcd.bin
aorus-lcd firmware flash lcd.bin --dry-run     # every bus write, nothing sent
aorus-lcd firmware flash lcd.bin --yes         # ~1-2 minutes, don't power off
```

`extract` takes the updater resource named `AP`. Some updaters, such as the STEALTH ICE 1.5
one, carry the image only as `AP1`; `extract` then reports that the file contains no LCD
application image (`local/fw_inspect.py` reads both).

The sequence (erase `0x8203`, CRC header `0x8104`, program `0x8204`, start `0x8102`) was
recovered from Gigabyte's `GvLcdFwUpdate.dll` and verified by running the DLL's own routines
in an emulator and diffing all 14,672 bus operations against this implementation. The same
byte sequence brought the original author's panel back from a stuck bootloader. Only the
application area is touched: the bootloader is told to erase `0x1000-0xEFFF` (the range the
vendor updater uses) and to program from `0x1000` to the end of the image (`0xF4F3` for the
58,612-byte 1.3 image). The bootloader itself (`0x0000-0x0FFF`) is never erased.

**Never read from the bootloader without a status request first**: an idle read makes it
hold the I2C bus, and only a full power-off (PSU switch) releases it. This tool never does
that.
