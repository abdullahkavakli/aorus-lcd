"""Two-pass GIF upload for LCD firmware 1.4 / 1.5, with a log of every step.

  python3 -I upload_twopass.py LOG --gif FILE.gif     # an animated GIF
  python3 -I upload_twopass.py LOG --text "TEST"      # a tiny three-frame still
  ... --dry-run                                       # build and describe; send nothing

Why two passes: after the F1 header the panel erases its flash, and if no data
arrives within 30 s of the last erase it silently leaves upload mode and runs
every later chunk as a command (re/f14/REPORT.md). The stock single-pass upload
guesses how long the erase takes. The two-pass upload asks:

  pass 1   F2 BEGIN, F1 (4 KB erases), then `11 CB 55 AC 38 AB CD EF`, which
           leaves upload mode while the erase carries on; poll D7 until the
           panel reports its flash job idle
  pass 2   F2 BEGIN, the same F1 with byte 17 = 0 (no erase), the data, F2 END

The upload itself is the one built into `aorus-lcd` (TwoPassUpload in
aorus_lcd/panel.py), including its checks on the panel. This script adds the
log, a look at the panel before and after, and a verdict on the last line:

  RESULT: ok              the upload went through, and afterwards the panel is
                          in GIF mode with its flash job idle and its other
                          settings unchanged
  RESULT: NOT CONFIRMED   the upload went through, but the panel's state
                          afterwards does not fit a good upload
  RESULT: failed          the upload was given up; the line says where and why
  RESULT: refused         nothing was sent

No verdict covers a wrong byte inside the data: the protocol has no checksum.
Look at the panel.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))    # aorus_lcd: this copy, not an installed one

from aorus_lcd import config as C                                  # noqa: E402
from aorus_lcd import content                                      # noqa: E402
from aorus_lcd import protocol as P                                # noqa: E402
from aorus_lcd import render as R                                  # noqa: E402
from aorus_lcd.panel import TWO_PASS_FIRMWARE, Panel               # noqa: E402
from aorus_lcd.transport import TransportError, find_gpu, open_transport  # noqa: E402

# First bytes the firmware runs as a command when it is not in upload mode.
COMMAND_BYTES = {
    0x01: "01 redraw", 0x02: "02 mode := text", 0x40: "40 colour", 0x77: "77 DEMO LATCH",
    0xAA: "AA save config", 0xD6: "D6", 0xD7: "D7", 0xD8: "D8", 0xDE: "DE", 0xDF: "DF",
    0xE1: "E1 widgets", 0xE3: "E3 sensors", 0xE5: "E5 mode", 0xE6: "E6 effect",
    0xE7: "E7 lcd on/off", 0xE8: "E8 I2C TIMEOUT", 0xE9: "E9", 0xEA: "EA template", 0xEB: "EB",
    0xEC: "EC", 0xED: "ED", 0xF1: "F1 ERASE HEADER", 0xF2: "F2", 0xF3: "F3 carousel", 0xF4: "F4",
    0xF9: "F9 gif latch", 0xFA: "FA", 0xFB: "FB",
}
SETTLE_AFTER_UPLOAD = 2.0      # seconds from the end of the upload to the final look at the panel


def build_upload(args):
    if args.gif:
        return content.build(C.ContentConfig(type="gif", source=args.gif)), args.gif
    pixels = R.to_rgb565(R.text(args.text, args.size, "#ffffff", "#000000"))
    return P.gif_upload([pixels] * 3, 255), f"text {args.text!r}"


def chunks_that_look_like_commands(chunks):
    """command name -> the first few chunk numbers that start with its opcode."""
    found = {}
    for number, chunk in enumerate(chunks):
        if chunk[0] in COMMAND_BYTES:
            found.setdefault(COMMAND_BYTES[chunk[0]], []).append(number)
    return {name: numbers[:6] for name, numbers in found.items()}


class Logger:
    """Prints each line and appends it to the log file. Never raises: a closed
    pipe or a full disk must not stop an upload half way."""

    def __init__(self, path):
        self.path = path

    def __call__(self, message):
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass
        try:
            with open(self.path, "a") as log:
                log.write(line + "\n")
        except OSError:
            pass


def describe(upload, name, say):
    chunks = P.chunks(upload.payload)
    say(f"--- two-pass: {name}: payload {len(upload.payload)} B, {upload.nframes} frames, "
        f"{upload.delay_ms} ms/frame, {len(chunks)} data chunks, "
        f"{P.erase_count(len(upload.payload), P.ERASE_SECTOR)} sectors")
    say("chunks that would run as commands if the panel were not in upload mode: "
        f"{chunks_that_look_like_commands(chunks) or 'none'}")


def look_at_panel(panel):
    """(status, reply to the D7 flash-job query). Raises TransportError."""
    status = panel.status()
    time.sleep(P.PACE_QUERY)
    flash_job = panel.query(P.OP_GET_FLASH_JOB)
    time.sleep(P.PACE_QUERY)
    return status, flash_job


def flash_job_is_idle(reply):
    return reply[0] == P.OP_GET_FLASH_JOB and reply[1] == P.FLASH_JOB_IDLE


def doubts_after_upload(status_before, status_after, flash_job_after, mode):
    """What in the panel's state after the upload does not fit a good one."""
    doubts = []
    if status_after["mode"] != mode:
        doubts.append(f"it is in mode {status_after['mode']}, not mode {mode}")
    if not flash_job_is_idle(flash_job_after):
        doubts.append(f"its flash job is not idle (D7 {flash_job_after.hex(' ')})")
    changed = sorted(key for key in status_before if key != "mode" and status_before[key] != status_after[key])
    if changed:
        doubts.append(f"its {', '.join(changed)} changed during the upload, as when data runs as commands")
    return doubts


def upload_and_report(panel, upload, say):
    """Look at the panel, upload, look again. Returns the exit code."""
    try:
        say(f"probe: {panel.probe().hex(' ')}")
        status_before, flash_job = look_at_panel(panel)
    except TransportError as error:
        say(f"RESULT: refused, the panel does not answer: {error}")
        return 2
    say(f"before: {status_before}; D7 {flash_job.hex(' ')}")
    if status_before["firmware"] not in TWO_PASS_FIRMWARE:
        say(f"RESULT: refused, firmware {status_before['firmware']} was not analysed")
        return 2
    if not flash_job_is_idle(flash_job):
        say("RESULT: refused, the panel's flash job is not idle")
        return 2

    try:
        panel.carousel([])
        panel.upload(upload, two_pass=True, log=say)
    except TransportError as error:
        say(f"RESULT: failed, {error}")
        return 1

    time.sleep(SETTLE_AFTER_UPLOAD)
    try:
        status_after, flash_job = look_at_panel(panel)
    except TransportError as error:
        say(f"RESULT: NOT CONFIRMED, the panel does not answer after the upload: {error}")
        return 1
    say(f"after: {status_after}; D7 {flash_job.hex(' ')}")
    doubts = doubts_after_upload(status_before, status_after, flash_job, upload.mode)
    say(f"RESULT: NOT CONFIRMED, {'; '.join(doubts)}" if doubts else "RESULT: ok")
    return 1 if doubts else 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("log")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--gif")
    source.add_argument("--text")
    parser.add_argument("--size", type=int, default=30, help="font size for --text")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    say = Logger(args.log)
    upload, name = build_upload(args)
    describe(upload, name, say)
    problem = P.upload_problem(upload)
    if problem:
        say(f"RESULT: refused, {problem}")
        return 2
    if args.dry_run:
        say(f"F1 pass 1: {upload.header()[:19].hex(' ')}")
        say(f"F1 pass 2: {upload.header(P.ERASE_NONE)[:19].hex(' ')}")
        say(f"quiet exit: {P.upload_quiet_exit()[:8].hex(' ')}")
        say("dry run: nothing sent")
        return 0

    with open_transport("nvrm", find_gpu()) as transport:
        return upload_and_report(Panel(transport), upload, say)


if __name__ == "__main__":
    sys.exit(main())
