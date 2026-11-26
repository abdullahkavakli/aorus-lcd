"""Upload a GIF to the panel exactly like `aorus-lcd gif FILE`, with a log.

Same frames, same order and same pacing as aorus_lcd.cli.cmd_content +
Panel.upload. Added: a timestamped log of progress, the exact write index and
elapsed time if a write fails, and the panel's status afterwards.

  python3 upload_logged.py FILE.gif LOG [--retries N] [--erase-wait-scale X]

--retries N            resend a failed 256-byte write up to N times (default 0:
                       stop at the first failure, like the original tool)
--erase-wait-scale X   multiply the wait after the F1 header (default 1.0)
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from aorus_lcd import config as C                                  # noqa: E402
from aorus_lcd import content                                      # noqa: E402
from aorus_lcd import protocol as P                                # noqa: E402
from aorus_lcd.panel import Panel                                  # noqa: E402
from aorus_lcd.transport import LCD_ADDRESS, TransportError, find_gpu, open_transport  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gif")
    ap.add_argument("log")
    ap.add_argument("--retries", type=int, default=0)
    ap.add_argument("--erase-wait-scale", type=float, default=1.0)
    args = ap.parse_args()

    log = open(args.log, "a", buffering=1)

    def say(msg):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        log.write(line + "\n")

    upload = content.build(C.ContentConfig(type="gif", source=args.gif))
    frames = upload.frames
    header_pause = upload.header_pause * args.erase_wait_scale
    say(f"--- {args.gif}: payload {len(upload.payload)} B, {upload.nframes} frames, "
        f"{upload.delay_ms} ms/frame, {len(frames)} writes ({len(frames) - 3} data chunks), "
        f"erase mode {upload.erase_mode}, header pause {header_pause:.1f}s, retries {args.retries}")

    failed = None
    with open_transport("nvrm", find_gpu()) as t:
        panel = Panel(t)
        say(f"probe: {panel.probe().hex(' ')}; before: {panel.status()}")
        with panel.lock:
            panel.carousel([])
            panel.set_mode(upload.mode)
            time.sleep(0.2)
            t0 = time.monotonic()
            slowest = 0.0
            for i, frame in enumerate(frames):
                for attempt in range(args.retries + 1):
                    w0 = time.monotonic()
                    try:
                        t.write(LCD_ADDRESS, frame)
                        slowest = max(slowest, time.monotonic() - w0)
                        break
                    except TransportError as e:
                        say(f"write #{i} of {len(frames)} FAILED at +{time.monotonic() - t0:.2f}s "
                            f"(attempt {attempt + 1}, took {time.monotonic() - w0:.3f}s): {e}")
                        if attempt == args.retries:
                            failed = i
                            break
                        time.sleep(0.5 * (attempt + 1))
                if failed is not None:
                    break
                if i < 3 or i % 500 == 0 or i == len(frames) - 1:
                    say(f"write #{i} ok at +{time.monotonic() - t0:.2f}s (slowest write so far {slowest * 1000:.1f} ms)")
                time.sleep(P.PACE_BEGIN if i == 0 else header_pause if i == 1 else P.PACE_CHUNK)
        time.sleep(2.0)
        try:
            say(f"after: {panel.status()}")
        except TransportError as e:
            say(f"status after upload failed: {e}")
    say("RESULT: " + ("ok" if failed is None else f"failed at write #{failed} (data chunk #{failed - 2})"))
    sys.exit(0 if failed is None else 1)


if __name__ == "__main__":
    main()
