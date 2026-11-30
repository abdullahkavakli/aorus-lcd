"""Draw what btop would look like on the 320x170 side screen. Touches no hardware.

btop runs in a pseudo-terminal with a throwaway config (your own btop settings are neither
read nor changed), and its screen is drawn with 5x8-pixel characters exactly as
`aorus-lcd btop` draws it on the panel (aorus_lcd/btop.py, cells.py).

  python3 -I btop_preview.py OUT.png [--layout cropped|whole] [--boxes "cpu"] [--seconds 12]
                                    [--set NAME=VALUE ...] [--zoom 4] [--demo-load] [--measure]

OUT.png is the screen pixel for pixel; with --zoom, OUT@4x.png is the same picture enlarged.
--layout cropped (the default) shows the CPU box without its outer frame and the labels on
it; whole shows the whole 64x21 terminal. --set writes one more line of btop.conf.
--measure counts, for every repaint after the first, the cells that changed and the B0
frames the panel would need for them.
"""
import argparse
import multiprocessing
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # this checkout's aorus_lcd

from PIL import Image                                                  # noqa: E402

from aorus_lcd.btop import LAYOUTS, Btop, parse_settings               # noqa: E402
from aorus_lcd.cells import COLUMNS, ROWS, Glyphs, picture             # noqa: E402
from aorus_lcd.drawing import changed_runs, frame_records, spare_rows  # noqa: E402

UPDATE_MS = 200                   # faster than btop's usual 2000, so the graphs fill quickly
MEASURE_UPDATE_MS = 500           # btop's update interval for --measure
DEMO_WORKERS = 12                 # of this machine's CPU threads, for --demo-load


def spin(start, stop):
    """Keep one CPU thread busy from `start` to `stop` (time.monotonic() values)."""
    time.sleep(max(0.0, start - time.monotonic()))
    while time.monotonic() < stop:
        pass


def demo_load(seconds):
    """Start a CPU load that rises and falls over `seconds`, so the graphs have a shape to show."""
    now = time.monotonic()
    for worker in range(DEMO_WORKERS):
        edge = seconds * worker / (2 * DEMO_WORKERS)          # later workers run for less time
        multiprocessing.Process(target=spin, args=(now + edge, now + seconds - edge), daemon=True).start()


def measure(btop, seconds, glyphs):
    """Changed cells and B0 frames per repaint, for every repaint after the first."""
    deadline = time.monotonic() + seconds
    shown, counts = None, []
    for cells in btop.repaints():
        if shown is None:
            frames = frame_records(changed_runs(None, cells, glyphs), spare_rows())
            print(f"full repaint: {COLUMNS * ROWS} cells in {len(frames)} frames")
        else:
            changed = sum(a != b for old, new in zip(shown, cells) for a, b in zip(old, new))
            counts.append((changed, len(frame_records(changed_runs(shown, cells, glyphs)))))
        shown = cells
        if time.monotonic() > deadline:
            break
    cells_changed, frames = [c for c, _ in counts], [f for _, f in counts]
    print(f"{len(counts)} updates: changed cells median {statistics.median(cells_changed):.0f}, most "
          f"{max(cells_changed)}; frames median {statistics.median(frames):.0f}, most {max(frames)}")
    return shown


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out")
    parser.add_argument("--layout", choices=sorted(LAYOUTS), default="cropped")
    parser.add_argument("--boxes", default="cpu", help='btop\'s shown_boxes, for example "cpu mem" (default: cpu)')
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="one more btop.conf setting; a text value needs its quotes")
    parser.add_argument("--seconds", type=float, default=12, help="how long btop runs before the picture is taken")
    parser.add_argument("--zoom", type=int, default=0, help="also write an enlarged copy, this many times larger")
    parser.add_argument("--demo-load", action="store_true",
                        help=f"keep up to {DEMO_WORKERS} CPU threads busy meanwhile, so the graphs are not flat")
    parser.add_argument("--measure", action="store_true", help="count changed cells and frames per update")
    args = parser.parse_args()

    if args.demo_load:
        demo_load(args.seconds)
    settings = {"shown_boxes": f'"{args.boxes}"', **parse_settings(args.set)}
    glyphs = Glyphs()
    with Btop(LAYOUTS[args.layout], MEASURE_UPDATE_MS if args.measure else UPDATE_MS, settings) as btop:
        cells = measure(btop, args.seconds, glyphs) if args.measure else btop.output_for(args.seconds)
    image = picture(cells, glyphs)
    image.save(args.out)
    print(f"{args.out}: {COLUMNS}x{ROWS} characters of 5x8 pixels, layout {args.layout}, boxes: {args.boxes}")
    if args.zoom:
        name, extension = os.path.splitext(args.out)
        enlarged = f"{name}@{args.zoom}x{extension}"
        image.resize((image.width * args.zoom, image.height * args.zoom), Image.NEAREST).save(enlarged)
        print(enlarged)
    if glyphs.unknown:
        print("drawn as '?':", " ".join(sorted(glyphs.unknown)))
    print("\n".join("".join(char for char, _, _ in line).rstrip() for line in cells))


if __name__ == "__main__":
    main()
