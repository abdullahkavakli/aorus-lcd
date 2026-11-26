"""Bad Apple!! -> 320x170 GIFs for the AORUS LCD Edge View panel.

Input: raw 8-bit gray frames (320x170, already letterboxed) written by ffmpeg.
Output: palette GIFs whose pixels are exactly the grey levels chosen here, so
the panel's RLE compresses them well.

  measure RAW
      estimate the upload size at 2 and 4 grey levels (sampled)
  build RAW OUT.gif [--start N] [--count N] [--step N] [--levels 2|4]
                    [--delay MS] [--budget BYTES]
      write a GIF. --count 0 = to the end. --budget stops adding frames once
      the panel payload (frame table + RLE data) would exceed BYTES.

Touches no hardware.
"""
import argparse
import sys
from pathlib import Path

from PIL import Image

sys.path.append(str(Path(__file__).resolve().parent.parent))
from aorus_lcd import protocol as P                                # noqa: E402
from aorus_lcd import render as R                                  # noqa: E402

W, H = 320, 170
FRAME = W * H

# Grey levels. Video noise near black/white is clamped so flat areas stay flat.
LUTS = {
    2: bytes(0 if v < 128 else 255 for v in range(256)),
    4: bytes(0 if v < 43 else 85 if v < 128 else 170 if v < 213 else 255 for v in range(256)),
}


def frames(raw_path, start=0, count=0, step=1):
    size = Path(raw_path).stat().st_size // FRAME
    end = size if not count else min(size, start + count * step)
    with open(raw_path, "rb") as f:
        for i in range(start, end, step):
            f.seek(i * FRAME)
            yield i, f.read(FRAME)


def rle_size(buf, lut):
    im = Image.frombytes("L", (W, H), buf.translate(lut))
    return len(P.rle_encode_frame(R.to_rgb565(im)))


def measure(raw_path):
    total = Path(raw_path).stat().st_size // FRAME
    for levels, lut in LUTS.items():
        sizes = [rle_size(buf, lut) for _, buf in frames(raw_path, step=20)]
        avg = sum(sizes) / len(sizes)
        est = avg * total + 2 + 10 * total
        print(f"{levels} levels: sampled {len(sizes)} of {total} frames, avg {avg:.0f} B/frame "
              f"(min {min(sizes)}, max {max(sizes)}), full payload ~{est / 1e6:.2f} MB, "
              f"{P.chunk_count(int(est))} writes")


def build(raw_path, out_path, start, count, step, levels, delay, budget):
    lut = LUTS[levels]
    values = sorted(set(lut))
    index = bytes(values.index(v) for v in lut)             # grey value -> palette index
    palette = [c for v in values for c in (v, v, v)]
    out, payload, last = [], 2, start
    for i, buf in frames(raw_path, start, count, step):
        size = rle_size(buf, lut) + 10
        if budget and payload + size > budget:
            break
        payload += size
        last = i
        im = Image.frombytes("P", (W, H), buf.translate(index))
        im.putpalette(palette)
        out.append(im)
    out[0].save(out_path, save_all=True, append_images=out[1:], duration=delay, loop=0,
                optimize=False, disposal=1)
    print(f"{out_path}: {len(out)} frames (source frames {start}..{last}, step {step}), "
          f"{levels} levels, {delay} ms/frame, {len(out) * delay / 1000:.1f} s, "
          f"panel payload {payload} B ({payload / 1e6:.2f} MB, {P.chunk_count(payload)} chunks), "
          f"file {Path(out_path).stat().st_size / 1e6:.2f} MB")


def fit(raw_path, out_path, start, seconds, budget, levels, source_fps=10):
    """Cover `seconds` of the video from frame `start` with as many evenly spaced
    frames as fit in `budget` bytes of panel payload (one delay for all frames)."""
    lut = LUTS[levels]
    span = int(round(seconds * source_fps))
    bufs = dict(frames(raw_path, start, span))
    sizes = {i: rle_size(b, lut) + 10 for i, b in bufs.items()}
    span = len(bufs)
    best = None
    for n in range(span, 0, -1):
        idx = [start + (k * span) // n for k in range(n)]
        total = 2 + sum(sizes[i] for i in idx)
        if total <= budget:
            best = (n, idx, total)
            break
    if best is None:
        raise SystemExit("nothing fits in that budget")
    n, idx, total = best
    delay = round(seconds * 100 / n) * 10        # GIF delays are stored in 10 ms steps
    if delay > 255:
        raise SystemExit(f"{n} frames over {seconds}s needs {delay} ms per frame; the panel's limit is 255 ms")
    values = sorted(set(lut))
    index = bytes(values.index(v) for v in lut)
    palette = [c for v in values for c in (v, v, v)]
    out = []
    for i in idx:
        im = Image.frombytes("P", (W, H), bufs[i].translate(index))
        im.putpalette(palette)
        out.append(im)
    out[0].save(out_path, save_all=True, append_images=out[1:], duration=delay, loop=0,
                optimize=False, disposal=1)
    print(f"{out_path}: {n} frames over source frames {idx[0]}..{idx[-1]}, {levels} levels, "
          f"{delay} ms/frame ({1000 / delay:.2f} fps), {n * delay / 1000:.1f} s, "
          f"panel payload {total} B ({total / 1e6:.2f} MB, {P.chunk_count(total)} chunks)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fit")
    f.add_argument("raw")
    f.add_argument("out")
    f.add_argument("--start", type=int, default=0)
    f.add_argument("--seconds", type=float, required=True)
    f.add_argument("--budget", type=int, required=True)
    f.add_argument("--levels", type=int, choices=sorted(LUTS), default=2)
    m = sub.add_parser("measure")
    m.add_argument("raw")
    b = sub.add_parser("build")
    b.add_argument("raw")
    b.add_argument("out")
    b.add_argument("--start", type=int, default=0)
    b.add_argument("--count", type=int, default=0)
    b.add_argument("--step", type=int, default=1)
    b.add_argument("--levels", type=int, choices=sorted(LUTS), default=4)
    b.add_argument("--delay", type=int, default=100)
    b.add_argument("--budget", type=int, default=0)
    a = ap.parse_args()
    if a.cmd == "measure":
        measure(a.raw)
    elif a.cmd == "fit":
        fit(a.raw, a.out, a.start, a.seconds, a.budget, a.levels)
    else:
        build(a.raw, a.out, a.start, a.count, a.step, a.levels, a.delay, a.budget)
