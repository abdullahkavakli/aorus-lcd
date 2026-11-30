# media/: the animations, which you build yourself

How it went with the whole Bad Apple!! video, step by step and with every number:
[docs/case-study-bad-apple.md](../docs/case-study-bad-apple.md).

Only `numbered_300.gif` is in the repository: 300 frames that show their own number, made by
`local/numbered_gif.py`. It is the test that shows on the panel whether frames above 255
play. Videos, and the frames and GIFs made from them, are kept out by `.gitignore`.

`btop_preview/` holds pictures of live btop as `aorus-lcd btop` draws it
([docs/btop-on-the-side-screen.md](../docs/btop-on-the-side-screen.md)): `cpu_cropped.png`
for the default layout and `cpu.png` for `--layout whole`, each also enlarged four times
(`@4x`). `local/btop_preview.py` makes them without the panel, for example:

```
cd local
python3 -I btop_preview.py ../media/btop_preview/cpu_cropped.png --zoom 4 --demo-load
```

## The numbered test GIF

```
cd local
python3 -I numbered_gif.py ../media/numbered_300.gif        # [--frames 300] [--delay 100]
```

## A long animation from a video

This work used the 3:39 shadow-art video of Bad Apple!!, taken from
`https://archive.org/download/TouhouBadApple/Touhou%20-%20Bad%20Apple.mp4` and saved as
`media/bad_apple.mp4`. Any video works the same way.

1. Raw grey frames, 320x170, 10 per second. ffmpeg comes with `imageio-ffmpeg`
   (`tools/README.md`); a system ffmpeg does the same job.

   ```
   tools/imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v9.0.2 -i media/bad_apple.mp4 -an \
       -vf "fps=10,scale=-2:170:flags=lanczos,format=gray,pad=320:170:(ow-iw)/2:0:black" \
       -f rawvideo -pix_fmt gray media/ba_10fps_320x170.gray
   ```

   For that video this gives 2,190 frames, 119,136,000 bytes.

2. The GIF. Two grey levels (black and white) compress best on the panel:

   ```
   cd local
   python3 -I badapple.py build ../media/ba_10fps_320x170.gray ../media/badapple_full_2level.gif \
       --levels 2 --delay 100
   ```

   `badapple.py measure RAW` estimates the upload size first, and `build` takes `--start`,
   `--count`, `--step` and `--budget BYTES` for a shorter piece. For a panel on stock
   firmware keep to 256 frames or fewer, for example the 24 s loop this work used before the
   patch:

   ```
   python3 -I badapple.py build ../media/ba_10fps_320x170.gray ../media/badapple_loop.gif \
       --start 20 --levels 2 --delay 100 --budget 560000
   ```

What the panel takes: one delay for the whole GIF, at most 255 ms per frame; a payload that,
with the sectors erased for it, fits in 16 MB. The whole song is 5.24 MB on the panel:
2,137 frames, because neighbouring frames that are identical are merged in the GIF file, at
102 ms each.
