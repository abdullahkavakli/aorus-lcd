# Gigabyte AORUS RTX 5090 LCD Edge View on Linux: long GIFs and Bad Apple!!

Control the small side screen (the **LCD Edge View**) of Gigabyte **AORUS GeForce RTX 50**
graphics cards from **Linux**. Show a logo, a picture, a GIF, text or live GPU stats, and
set the card's RGB lighting. You do not need Windows or Gigabyte Control Center (GCC).

This version adds **long animations** on the **AORUS RTX 5090 STEALTH ICE**. It played the
whole **Bad Apple!!** video on the card's side screen: 3 minutes 38 seconds, 2,137 frames.
The stock firmware stops at 256 frames, about 26 seconds.

## What it does

- **Shows your own content** on the side screen: logos (SVG or PNG), pictures, animated
  GIFs and text.
- **Shows live GPU stats**: temperature, load, power and clock speed, using the screen's
  own built-in widgets.
- **Sets the card's RGB lighting**, if you turn that on.
- **Keeps your choice after a reboot**, through a small background service.
- **Has a simple web page** at `http://127.0.0.1:5090` with a live preview.
- **Runs without root** once it is installed.

## What this version adds

| | Before | Now |
|---|---|---|
| Longest animation | 25.6 seconds (256 frames at 10 per second) | 3 min 38 s played on a real card; about 11 minutes fits* |
| Largest upload | about 1.7 MB | 5.24 MB done; up to 16 MB |

\* For black-and-white video like Bad Apple!!, at 10 frames per second. Below 10 frames
per second the motion is no longer smooth. Grey or detailed video takes more space per
frame, so less fits. Only 3 min 38 s has been tried.

![The same animation at 10 frames per second (smooth) and at 4 frames per second (choppy), side by side, at the size of the AORUS LCD Edge View screen](docs/img/fps-10-vs-4.gif)

*Why 10 frames per second: the same motion at 10 (left) and at 4 frames per second
(right). Fewer frames per second would fit more minutes, but the motion jumps. An
illustration drawn by `local/fps_compare_gif.py`, not a recording of the screen.*

- **Large uploads work.** On the STEALTH ICE, uploads above about 1.7 MB used to fail. The
  tool now asks the screen when it is ready instead of guessing, so any size works.
- **GIFs longer than 256 frames.** A small, tested change to the screen's firmware (99
  bytes) lets a GIF have up to 65,535 frames.
- **A full record.** How the firmware was studied, independent reviews, and the log of
  every step on a real card.

## Which cards work

| Card | Result |
|---|---|
| AORUS GeForce RTX 5090 MASTER 32G | Works. The original project was built and tested on it. |
| AORUS GeForce RTX 5090 STEALTH ICE 32G | Works, including GIFs over 256 frames after the firmware change. Tested on one card. |
| Other AORUS cards with this screen (5080, 5070 Ti, 40 series) | Untested. They use the same kind of screen and may work. |

## Read this before you start

- **Showing pictures and GIFs is safe.** It only changes what is on the side screen.
- **Long GIFs on the STEALTH ICE need a firmware change** on the small chip that runs the
  side screen. This was done on one card only. If it goes wrong, the side screen can stay
  dark, and it may not be possible to repair. The graphics card itself is not touched.
- **Only start from Gigabyte's own firmware.** Your screen must run Gigabyte's original
  version 1.4, with nothing else written to it before. If you bought the card second-hand
  and do not know its history, do not make the firmware change.
- **Gigabyte's firmware is not included.** You download it from Gigabyte yourself
  ([how](firmware/README.md)).

## Quick start

You need Linux, Python 3.11 or newer, Pillow, and the NVIDIA driver.

```bash
git clone https://github.com/abdullahkavakli/aorus-lcd
cd aorus-lcd
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/aorus-lcd status                       # find the card and the screen
.venv/bin/aorus-lcd gif my-animation.gif         # show a GIF
.venv/bin/aorus-lcd text "hello from linux"      # show text
```

All commands, the web page and the boot service: [tool reference](docs/aorus-lcd-tool.md).

## Play a long GIF or Bad Apple!!

1. Read the [step-by-step guide for the STEALTH ICE](docs/long-gifs-on-stealth-ice.md),
   warnings first.
2. Download Gigabyte's firmware and build the patched version: [firmware/README.md](firmware/README.md).
3. Turn your video into a GIF: [media/README.md](media/README.md).
4. See how it went with Bad Apple!!: [case study](docs/case-study-bad-apple.md).

## Live btop on the side screen

![btop's CPU box as aorus-lcd draws it for the 320x170 side screen of the AORUS RTX 5090 STEALTH ICE, enlarged four times](media/btop_preview/cpu_cropped@4x.png)

On the STEALTH ICE the side screen can also show [btop](https://github.com/aristocratos/btop)
live: its CPU box, with the load of every CPU thread, the CPU and GPU load and their
temperatures, redrawn about once a second. This needs one more small firmware change on
top of the long-GIF one: a command that draws straight on the screen, without writing to
its flash memory. It runs on one card: an update takes about 20 ms, and if the program
dies, the GIF comes back by itself after 10 seconds. One thing has not been tried there yet
(writing the long-GIF firmware back over it); the guide says so.

*The picture was made on a computer with the same drawing code; it is not a photo of
the screen.*

How to set it up: [btop on the side screen](docs/btop-on-the-side-screen.md).

## Frequently asked questions

**How do I change the GIF on my AORUS RTX 5090 side screen on Linux?**
Install the tool and run `aorus-lcd gif your-file.gif`. See [Quick start](#quick-start).

**Do I need Windows or Gigabyte Control Center?**
No. The tool talks to the screen through the NVIDIA driver on Linux.

**Why does my AORUS LCD GIF get stuck on "Loading" or stop partway?**
There are two known causes. Gigabyte's software asks the screen to erase its memory in
large blocks, and the screen's firmware gives up on those too early. And on the STEALTH
ICE, uploads above about 1.7 MB failed because the old upload waited too long after the
erase: the screen gives up after 30 seconds without data. This tool erases in small
blocks and asks the screen when it is ready, so uploads of any size work.

**How long can a GIF be on the AORUS LCD Edge View?**
On the stock firmware, 256 frames: about 26 seconds at 10 frames per second. With the
firmware change in this repository, the limit is space: one GIF can use up to 16 MB on
the screen. That is about 11 minutes of black-and-white video like Bad Apple!! at 10
frames per second. Fewer frames per second fit more minutes, but below 10 per second the
motion is no longer smooth. Grey or detailed video fits less. The longest tried so far
is 3 minutes 38 seconds. Each frame can last at most 255 ms.

**Can I show btop or live CPU usage on the AORUS GPU's LCD?**
On the STEALTH ICE, yes: `aorus-lcd btop` shows btop's CPU box live, about once a second.
It needs one more firmware change on top of the long-GIF one. See
[btop on the side screen](docs/btop-on-the-side-screen.md). The stock firmware can only
show its own stat screens or what is uploaded to the screen's flash memory, which is too
slow for live text.

**Is Gigabyte's firmware included?**
No. You download it from Gigabyte's support page. [firmware/README.md](firmware/README.md)
explains where and how.

**Can this damage my graphics card?**
The graphics card is not changed. The firmware change only touches the small chip that
runs the side screen. Read the [warnings](docs/long-gifs-on-stealth-ice.md#read-this-first)
before you make it.

**My side screen is black. What can I do?**
See [Black screen? Firmware recovery](docs/aorus-lcd-tool.md#black-screen-firmware-recovery)
in the tool reference, and "When something goes wrong" in the
[guide](docs/long-gifs-on-stealth-ice.md#when-something-goes-wrong).

**Who made this?**
The original tool is [c-drew/gigabyte-aorus-lcd-linux](https://github.com/c-drew/gigabyte-aorus-lcd-linux).
The STEALTH ICE work was done by AI agents (Claude Code) for the card's owner, who approved
every firmware change and checked the results on the screen.

## Documentation

| Document | What it covers |
|---|---|
| [Tool reference](docs/aorus-lcd-tool.md) | All commands, the web page, RGB lighting, the boot service, black screen recovery |
| [Long GIFs on the STEALTH ICE](docs/long-gifs-on-stealth-ice.md) | Step-by-step guide to the firmware change and long uploads |
| [Case study: Bad Apple!!](docs/case-study-bad-apple.md) | From a video file to 2,137 frames on the side screen |
| [btop on the side screen](docs/btop-on-the-side-screen.md) | Live btop on the STEALTH ICE: the second firmware change, how to run it, what was tested |
| [Getting the firmware](firmware/README.md) | Where to download Gigabyte's firmware and how to build the patched version |
| [Making a GIF from a video](media/README.md) | ffmpeg and the GIF builder |
| [AGENTS.md](AGENTS.md) | Technical details: how the screen, the uploads and the firmware change work, and rules for AI agents |
| [The firmware change in detail](re/patch/README.md) | What the patches change, how they were tested, what is not proven |

## Credits

- [c-drew/gigabyte-aorus-lcd-linux](https://github.com/c-drew/gigabyte-aorus-lcd-linux): the
  tool this version is built on.
- [albancreton/aorus-master-linux](https://github.com/albancreton/aorus-master-linux): the
  first Linux tool and protocol work for this screen.
- [CodeTorchAI/AorusLcd](https://github.com/CodeTorchAI/AorusLcd): stats overlay and
  recovery notes.
- [EKYavsil/aorus-lcd-panel-reverse-engineering](https://github.com/EKYavsil/aorus-lcd-panel-reverse-engineering):
  analysis of the screen's firmware and Gigabyte's updater.
- [jfrmorales/aorus-lcd-extras](https://github.com/jfrmorales/aorus-lcd-extras): the
  firmware update module in `extras/`.
- [PrivateGER/Gigabyte-Aorus-LCD-Driver](https://github.com/PrivateGER/Gigabyte-Aorus-LCD-Driver)
  and NVIDIA's [open-gpu-kernel-modules](https://github.com/NVIDIA/open-gpu-kernel-modules).

Not affiliated with Gigabyte or NVIDIA. AORUS and LCD Edge View are Gigabyte trademarks.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). Parts of the code come from MIT-licensed
projects (see Credits); their notices are in [NOTICE](NOTICE). `extras/` stays under its
own MIT licence.
