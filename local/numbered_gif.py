"""Write a GIF whose frames show their own number, to see on the panel which
frames play.

  python3 -I numbered_gif.py OUT.gif [--frames 300] [--delay 100]

With the long-GIF patch the panel plays frames 1 to the last and starts again
at 1; frame 0 is not part of the loop. The stock firmware counts frames in one
byte. It plays a GIF of up to 256 frames the same way, but in a longer one
frame 255 is followed by frame 0, and what it draws then is not known. So a GIF
of more than 256 frames is for patched firmware only. Touches no hardware.
"""
import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))
from aorus_lcd import render as R                                  # noqa: E402

FONT_SIZE = 96


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    parser.add_argument("--frames", type=int, default=300)
    parser.add_argument("--delay", type=int, default=100, help="milliseconds per frame")
    args = parser.parse_args()

    # Pure black and white: without the font's grey edges the panel's RLE packs a frame far smaller.
    frames = [R.text(str(number), FONT_SIZE, "#ffffff", "#000000").convert("L").point(lambda v: 255 * (v > 127))
              for number in range(args.frames)]
    frames[0].save(args.out, save_all=True, append_images=frames[1:], duration=args.delay, loop=0)
    print(f"{args.out}: {args.frames} frames numbered 0 to {args.frames - 1}, {args.delay} ms each")


if __name__ == "__main__":
    main()
