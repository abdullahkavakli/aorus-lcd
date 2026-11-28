# Case study: Bad Apple!! on the AORUS RTX 5090 LCD Edge View

This is how the whole Bad Apple!! shadow-art video, 3 minutes 38 seconds and 2,137 frames,
came to play on the small side screen of a Gigabyte AORUS GeForce RTX 5090 STEALTH ICE,
from Linux. It covers the video, the conversion to a GIF the screen can play, what failed
on the way, and what it took to make it work. Every number here comes from the scripts
and the logs in this repository.

Bad Apple!! is the classic test for screens that were never meant to play video: the
video is black and white, so it compresses well, and it is long enough to find every
limit. On this screen it found three.

**To repeat it:** follow the [step-by-step guide](long-gifs-on-stealth-ice.md). Read its
warnings first; it involves writing firmware to the screen's controller.

## The result

| | |
|---|---|
| Card | Gigabyte AORUS GeForce RTX 5090 STEALTH ICE 32G (`1458:41b5`) |
| Screen | 320 x 170 pixels, LCD Edge View |
| Animation | 2,137 frames, black and white, about 10 frames per second, 3 min 38 s |
| Size on the screen's flash | 5,242,152 bytes (5.24 MB) |
| Upload time | 7 minutes 5 seconds |
| Firmware on the screen | Gigabyte's LCD firmware F1.5 with this repository's 99-byte patch |
| Outcome | It plays to the end. The card's owner watched it on 2026-11-26. |

## Step 1: get the video

This work used the video from
`https://archive.org/download/TouhouBadApple/Touhou%20-%20Bad%20Apple.mp4`, 3:39 long,
saved as `media/bad_apple.mp4`. The video is not in this repository.

Credits: Bad Apple!! is Alstroemeria Records' arrangement of a song from ZUN's Touhou
Project; the shadow-art video is a fan work by Anira. Check the rights before you share
anything you make from it.

## Step 2: turn it into frames the screen can show

The screen is 320 x 170. The video is 4:3, so each frame is scaled to 170 pixels high and
centred with black bars at the sides. Ten frames per second is smooth enough for this
video and keeps the size down.

```
tools/imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v9.0.2 -i media/bad_apple.mp4 -an \
    -vf "fps=10,scale=-2:170:flags=lanczos,format=gray,pad=320:170:(ow-iw)/2:0:black" \
    -f rawvideo -pix_fmt gray media/ba_10fps_320x170.gray
```

Result: 2,190 grey frames, 119,136,000 bytes of raw pixels. Any ffmpeg will do; this one
comes with the `imageio-ffmpeg` Python package (`tools/README.md`).

## Step 3: choose how many shades of grey

The screen stores each frame compressed with run-length encoding (RLE): a run of
same-coloured pixels costs a few bytes, however long it is. Fewer shades mean longer runs.
`local/badapple.py measure` estimates the size from a sample of 110 frames:

| Shades | Average per frame | Whole video |
|---|---|---|
| 2 (black and white) | about 2.3 KB | about 5.07 MB |
| 4 | about 4.2 KB | about 9.17 MB |

Black and white halves the size and suits the video, so the owner chose it.

```
cd local
python3 -I badapple.py measure ../media/ba_10fps_320x170.gray
python3 -I badapple.py build ../media/ba_10fps_320x170.gray ../media/badapple_full_2level.gif \
    --levels 2 --delay 100
```

`build` writes a normal GIF file, 1.65 MB, that any image viewer can play. The screen does
not take the GIF file itself: the tool decodes it and re-encodes every frame for the screen.

One detail of the GIF file: where neighbouring frames are identical, the GIF library
merges them into one longer frame. The 2,190 frames became 2,137, of which 8 are held
longer. The screen has a single delay for all frames, so the tool uses the average,
102 ms. As a result the few still moments are about 5 seconds shorter in total, and the
rest plays about 2 % slow. The total, 3:38, is close to the original 3:39.

## Step 4: what failed with the stock firmware

All of this was on Gigabyte's LCD firmware F1.4, with the original upload tool
(`local/upload.log`, 2026-11-21):

| GIF | Frames | Size on screen | Result |
|---|---|---|---|
| Test clip | 60 | 259 KB | worked |
| Test clip | 150 | 607 KB | worked |
| Whole song, 4 shades | 2,145 | 9.57 MB | failed partway (before the log was kept) |
| First 98 s | 961 | 2.36 MB | failed at data chunk 69, then at chunk 3,535 |
| 24 s loop | 239 | 555 KB | worked |
| 53 s at about 4 frames per second | 232 | 558 KB | worked, but less smooth |

After the failed uploads the screen ignored commands until its controller was restarted.
The owner kept the smooth 24-second loop. Two separate limits were behind this:

1. **Uploads larger than about 1.7 MB fail.** After the upload header the screen erases its
   flash and then waits for data. If no data comes for 30 seconds, it quietly gives up and
   treats the rest of the upload as commands. The stock tool waits about three times longer
   than the erase really takes (0.1 s per 4 KB block against about 30 ms). On a large
   upload, the time it keeps waiting after the erase has finished passes 30 seconds.
2. **A GIF can have at most 256 frames.** The firmware counts frames in a single byte.
   After frame 255 it goes back to frame 0. At 10 frames per second that is 25.6 seconds.

Both were found by reading the firmware itself (`re/f14/REPORT.md`, `re/f15/REPORT.md`).
Gigabyte's newer F1.5 fixes neither.

## Step 5: fix the uploads

The **two-pass upload** sends the header, lets the screen erase, asks the screen when the
erase is done, and only then sends the header again without the erase, followed by the
data. The gap between erase and data drops to about a second at any size. It also checks
along the way that the screen did not restart, rolled nothing back and took every chunk.
On the stock firmware it uploaded the 555 KB loop in 52 seconds. How it works:
[AGENTS.md](../AGENTS.md), section 5.

## Step 6: lift the 256-frame limit

The **firmware patch** replaces the part of the firmware that plays GIFs, 99 bytes, with a
version that counts frames in 16 bits (up to 65,535 frames). Nothing else changes.
Before it went near the screen it was tested in an emulator that runs the real firmware
code, and checked by independent reviews (`re/patch/`, `re/review/`).

Putting it on the screen took two firmware writes of about 30 seconds each
(`local/flash_erase_test.out`, `local/flash_f15_gif16.out`) and one test upload:

1. A test image that only shows whether the screen's bootloader really erases. The screen
   then reported version 1.6, so it does.
2. The patched firmware. The screen then reported version 1.5.
3. A 300-frame GIF that shows its own frame numbers (`media/numbered_300.gif`). It
   uploaded fine and the firmware kept running past frame 255; the numbers themselves
   were not read off. The song was the proof that was seen.

## Step 7: upload the song

```
cd local
python3 -I upload_twopass.py /tmp/dry.log --gif ../media/badapple_full_2level.gif --dry-run
setsid -w nohup python3 -I upload_twopass.py upload_twopass.log \
    --gif ../media/badapple_full_2level.gif > upload_song.out 2>&1 < /dev/null; echo "exit=$?"
```

From `local/upload_song.out` (2026-11-26):

| Stage | Time |
|---|---|
| Erase 1,280 blocks of 4 KB | at most 32.7 s |
| Send 20,478 data chunks of 256 bytes | 385.1 s |
| Whole upload, checks included | 7 min 5 s |
| Verdict | `RESULT: ok` |

The screen then played the whole song, past frame 256 and to the end. Nothing can read the
screen's flash back, so watching it once to the end is the final check.

## How long could it be?

Before, the stock firmware allowed 256 frames: 25.6 seconds at 10 frames per second, or
65 seconds at the slowest frame rate the screen takes. Now the limit is space, not frame
count. One GIF can use up to 16 MB of the screen's flash, and the song used 5.24 MB, about
2.45 KB per frame. At that rate:

| Frame rate | Fits in 16 MB | Motion |
|---|---|---|
| 10 per second (as the song) | about 11.6 minutes | smooth |
| 5 per second | about 23 minutes | not smooth |
| about 4 per second (255 ms, the slowest) | about 29 minutes | not smooth |

Below 10 frames per second the motion is no longer smooth. The 53-second version of
step 4, at about 4 per second, looked choppy, and the owner went back to 10 per second.
So the useful figure is about 11 minutes.

![The same animation at 10 frames per second (smooth) and at 4 frames per second (choppy), side by side](img/fps-10-vs-4.gif)

*The same motion at 10 (left) and at 4 frames per second (right), at the screen's size.
An illustration drawn by `local/fps_compare_gif.py`, not a recording of the screen.*

Each frame is compressed on its own, so the size per frame does not depend on the frame
rate; it depends on the picture. Grey or detailed video needs more space per frame, so
less fits. A full 16 MB upload would take about 23 minutes.

These are estimates. The longest animation tried is the song itself, 3 min 38 s and
5.24 MB. The 16 MB assumes the screen's GIF flash chip is 32 MB, which was inferred from
the firmware, not measured. The patched frame counter itself would allow 65,535 frames
(about 109 minutes at 10 per second), but the space runs out long before that.

## What we learned

- **Measure before you blame size.** The failures looked like "uploads longer than a minute
  fail". The real cause was a 30-second gap after the erase, found only by reading the
  firmware.
- **Ask the device instead of guessing.** The two-pass upload works at any size because it
  asks the screen when the erase is done.
- **Test the dangerous step on its own.** The erase test image proved the bootloader erases
  before the first write that depended on it.
- **Black and white is the right format for this video.** It halves the size and loses
  little.

## Open questions

- Nobody has timed a frame on the screen. The firmware moves on when a frame is drawn and
  the delay has passed, so a frame may take longer than 102 ms.
- Building the upload straight from the 2,190 raw frames, rather than from the GIF file,
  would keep the original timing exactly, for about 130 KB more.
