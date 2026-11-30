"""Restart or rewrite the firmware of the LCD Edge View panel of the AORUS RTX
5090 STEALTH ICE (1458:41b5), through the panel's own bootloader.

  check                  verify the images, the card and the panel, and print
                         what would be sent. Sends only pings and read queries.
  restart --yes          ask the running firmware to reboot into its bootloader,
                         then ask the bootloader to start it again. Erases nothing.
  flash --image NAME --yes
                         rewrite the panel firmware with one of the images
                         below, then start it.

Images, each accepted only by its SHA-256:
  f14, f15              Gigabyte's official F1.4 and F1.5 for this card,
                        extracted from its updaters.
  f14-gif16, f15-gif16  the same two with the GIF handler replaced, so a GIF
                        can have more than 256 frames. Built and described in
                        ../re/patch. The panel reports the version of the
                        official image they are made from.
  f14-erase-test        official F1.4 changed to report 1.6, to show whether
                        the bootloader's erase works (../re/patch/build_erase_test.py).
  f15-btop              f15-gif16 with the command that draws from the computer
                        (aorus-lcd btop; ../re/patch/build_btop.py).
                        It reports 1.5; its D6 reply ends in B0 instead of 02.

After a write the script compares the version the panel reports with the one
the image should report, and whether the panel has the drawing command with
whether the image has it, and exits with an error if either differs.

The command sequence is that of Gigabyte's updater, as reproduced by aorus-lcd
(c-drew) and aorus-lcd-extras (jfrmorales). Bus speed is 100 kHz, as in the
updater's config.db. Everything is appended to lcd_recover.log next to this file.

If a write stops half way, the panel stays dark in its bootloader, which this
procedure never erases. Run `check`, which only pings: if the bootloader
answers, run the same flash command again.
"""
import argparse
import collections
import hashlib
import sys
import time
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "extras"))   # aorus_lcd_fw_update
sys.path.insert(0, str(ROOT))              # aorus_lcd: this copy, not an installed one

from aorus_lcd import firmware                                     # noqa: E402
from aorus_lcd.panel import BusLock, Panel                         # noqa: E402
from aorus_lcd.transport import find_gpu, open_transport           # noqa: E402
from aorus_lcd_fw_update import update                             # noqa: E402

CARD = (0x1458, 0x41B5)
SPEED_KHZ = 100
LOG_PATH = HERE / "lcd_recover.log"
APP_START_TIMEOUT = 15.0       # seconds to wait for the firmware after the start command
PROGRESS_INTERVAL = 10.0       # seconds between progress lines during a write


class Image(NamedTuple):
    label: str
    version: str        # what the panel reports when this image runs
    path: Path
    sha256: str
    drawing: bool = False   # has the B0 drawing command: the D6 reply ends in B0, not 02


IMAGES = {
    "f14": Image("F1.4", "1.4", ROOT / "firmware/extracted_f14/AP",
                 "dfdbb0bfce3885c0d6438b6d9e07d06afd62b156dedf6b72fea92762f6d6fb9c"),
    "f15": Image("F1.5", "1.5", ROOT / "firmware/extracted_f15/AP1",
                 "9b2f1f86193f5e2b48628f420137d06e51de6ff22f0b7a74b11aea9833772dc2"),
    "f14-gif16": Image("F1.4 + long-GIF patch", "1.4", ROOT / "re/patch/out/lcd_f14_gif16.bin",
                       "105d8d13846daef9c98b26445441f46932f6e65406cdb541f42b720ae0e2290d"),
    "f15-gif16": Image("F1.5 + long-GIF patch", "1.5", ROOT / "re/patch/out/lcd_f15_gif16.bin",
                       "9434b0cb92c3d1377332f661c6b8765f37af809a73fedd329cb70d87d74874e3"),
    "f14-erase-test": Image("F1.4 erase test", "1.6", ROOT / "re/patch/out/lcd_f14_erase_test.bin",
                            "5186c6687bc6cb3c2006b3e935f15fe1b50490208d1ed97de816725fd3eaeabd"),
    "f15-btop": Image("F1.5 + long-GIF patch + drawing command", "1.5", ROOT / "re/patch/out/lcd_f15_btop.bin",
                      "90ddac4c9dae5d0a0f8ce09188d589d8fe6f12b36d73a169f2c6a530dd65678d", drawing=True),
}

AFTER_A_STOPPED_WRITE = (
    "Take the panel as dark, in its bootloader, which this procedure never erases. Next: run "
    "`check`. If it finds the bootloader, run the same flash command again. (If the write stopped "
    "within its first two bus writes, nothing was erased and `restart --yes` is enough.) If "
    "nothing answers, the bus is stalled and only a full power-off of the machine clears it; run "
    "the flash command again after that.")


def say(message):
    """Print one line and append it to the log. Never raises: a closed pipe or
    a full disk must not stop a firmware write half way."""
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    try:
        print(line, flush=True)
    except (OSError, ValueError):
        pass
    try:
        with open(LOG_PATH, "a") as log:
            log.write(line + "\n")
    except OSError:
        pass


def stop(message):
    """Log why the command ends here, then exit with an error."""
    say(f"stopped: {message}")
    raise SystemExit(1)


def read_image(name):
    """(bytes, None) if the file matches its pinned SHA-256, else (None, what is wrong)."""
    image = IMAGES[name]
    if not image.path.exists():
        return None, f"{image.path} is missing"
    data = image.path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != image.sha256:
        return None, f"{image.path} is not the expected {image.label} image (sha256 {digest})"
    return data, None


def the_gpu():
    gpu = find_gpu()
    if (gpu.subvendor, gpu.subdevice) != CARD:
        stop(f"this is {gpu.describe()}, not 1458:41b5")
    return gpu


def panel_state(transport):
    """'app', ('bootloader', address) or None. Sends only pings. A bus that
    gives an error instead of an answer counts as nothing answering."""
    try:
        return firmware.detect(transport)
    except OSError as error:
        say(f"the bus gave an error to a ping: {error}")
        return None
    except RuntimeError as error:                    # both bootloader addresses answer
        stop(str(error))


def describe(state):
    if state == "app":
        return "the firmware is running (0x61 answers)"
    if state is None:
        return "nothing answers at 0x61, 0x22 or 0x23"
    return f"the bootloader answers at {state[1]:#04x}"


def panel_status(transport, lock):
    try:
        return Panel(transport, lock).status()
    except OSError as error:
        return f"no status ({error})"


def hexdump(reply):
    return reply.hex(" ") if reply else "(nothing)"


class CountingReplies:
    """Passes bus traffic through and counts what the bootloader answers to
    its status requests. The updater's plan takes any non-zero reply as
    "ready", so a reply that means something else would otherwise go unseen."""

    def __init__(self, transport):
        self.transport, self.seen = transport, collections.Counter()

    def write(self, address, data):
        self.transport.write(address, data)

    def read(self, address, length):
        reply = self.transport.read(address, length)
        self.seen[bytes(reply)] += 1
        return reply

    def summary(self):
        return ", ".join(f"{reply.hex(' ')} x {count}" for reply, count in self.seen.most_common()) or "none"


def enter_bootloader(transport, state):
    """The bootloader's address. A running firmware is first asked to reboot
    into it. Nothing is erased here."""
    if state is None:
        stop(f"{describe(state)}; nothing was sent")
    if state != "app":
        say(f"already in the bootloader at {state[1]:#04x}")
        return state[1]
    say(f"asking the firmware to reboot into its bootloader: {update.FRAME.hex(' ')}")
    try:
        ack, address = update.enter_bootloader(transport)
    except (update.UpdateError, OSError, RuntimeError) as error:
        stop(f"the bootloader was not reached ({error}); nothing was erased")
    say(f"firmware acked {hexdump(ack)}; bootloader answers at {address:#04x}")
    return address


def start_firmware(transport, address):
    """Ask the bootloader to start the firmware. True once the firmware answers."""
    say("asking the bootloader to start the firmware")
    try:
        reply = firmware.execute(transport, address, firmware.plan_boot())
        say(f"bootloader replied {hexdump(reply)}")
    except OSError as error:
        # No status reply is normal if the firmware has already taken over the bus.
        say(f"the start command did not complete ({error}); looking for the firmware anyway")
    try:
        return firmware.wait_for_app(transport, timeout=APP_START_TIMEOUT)
    except OSError as error:
        say(f"the bus gave an error while waiting for the firmware: {error}")
        return False


def plan_without_start(image_data):
    """The updater's plan for this image without its last step, starting the
    firmware, which start_firmware() does and reports separately."""
    plan, start = firmware.plan_flash(image_data), firmware.plan_boot()
    if plan[-len(start):] != start:
        stop("the flash plan does not end with the start command; this script needs updating")
    return plan[:-len(start)]


def count_writes(plan):
    return sum(step[0] == "write" for step in plan)


def cmd_check(args):
    gpu = the_gpu()
    say(f"GPU: {gpu.describe()}")
    for name, image in IMAGES.items():
        data, problem = read_image(name)
        if problem:
            say(f"image {name}: NOT USABLE, {problem}")
            continue
        say(f"image {name}: {image.label}, {len(data)} bytes, sha256 ok, "
            f"CRC16 {firmware.crc16(data[0x28:]):#06x}, header {firmware.app_header(data).hex(' ')}, "
            f"flash = {count_writes(plan_without_start(data))} bus writes "
            f"(erase {firmware.APP_BASE:#06x}..{firmware.ERASE_END:#06x}, "
            f"program {firmware.APP_BASE:#06x}..{firmware.APP_BASE + len(data) - 1:#06x}), "
            "then the start command")
    lock = BusLock(timeout=2.0)
    with lock, open_transport("nvrm", gpu, SPEED_KHZ) as transport:
        state = panel_state(transport)
        say(f"panel at {SPEED_KHZ} kHz: {describe(state)}")
        if state == "app":
            say(f"panel status: {panel_status(transport, lock)}")
    say(f"restart would send: {update.FRAME.hex(' ')} to 0x61, then "
        f"{firmware.short_command(firmware.CMD_TO_APP).hex(' ')} to the bootloader")
    say("check only: nothing was written")


def cmd_restart(args):
    gpu = the_gpu()
    if not args.yes:
        stop("this reboots the panel's microcontroller through its bootloader; re-run with --yes")
    lock = BusLock(timeout=2.0)
    with lock, open_transport("nvrm", gpu, SPEED_KHZ) as transport:
        state = panel_state(transport)
        say(f"panel: {describe(state)}")
        if state == "app":
            say(f"before: {panel_status(transport, lock)}")
        address = enter_bootloader(transport, state)
        if not start_firmware(transport, address):
            stop(f"the firmware did NOT start; {describe(panel_state(transport))}. "
                 "If the bootloader answers, run `restart --yes` once more, then "
                 "`flash --image f14 --yes`")
        say("firmware is running again")
        time.sleep(2.0)
        say(f"after: {panel_status(transport, lock)}")


def cmd_flash(args):
    gpu = the_gpu()
    image = IMAGES[args.image]
    data, problem = read_image(args.image)
    if problem:
        stop(problem)
    plan = plan_without_start(data)
    total = count_writes(plan)
    say(f"GPU: {gpu.describe()}; image {image.label}, {len(data)} bytes, {total} bus writes")
    if not args.yes:
        stop("this rewrites the panel firmware; re-run with --yes")

    written = 0
    last_report = time.monotonic()

    def progress(done, _total):
        nonlocal written, last_report
        written = done
        if done == total or time.monotonic() - last_report >= PROGRESS_INTERVAL:
            last_report = time.monotonic()
            say(f"  {done}/{total}")

    lock = BusLock(timeout=2.0)
    with lock, open_transport("nvrm", gpu, SPEED_KHZ) as transport:
        state = panel_state(transport)
        say(f"panel: {describe(state)}")
        if state == "app":
            say(f"before: {panel_status(transport, lock)}")
        address = enter_bootloader(transport, state)
        say(f"writing {image.label} through the bootloader at {address:#04x}; do not power off")
        counting = CountingReplies(transport)
        try:
            firmware.execute(counting, address, plan, progress=progress)
        except (OSError, KeyboardInterrupt) as error:
            say(f"WRITE STOPPED after {written} of {total} bus writes: {error!r}")
            say(f"bootloader status replies: {counting.summary()}")
            say(AFTER_A_STOPPED_WRITE)
            stop(f"the write did not finish; now {describe(panel_state(transport))}")
        say(f"all {total} writes done; the bootloader reported ready after each")
        say(f"bootloader status replies: {counting.summary()}")
        if not start_firmware(transport, address):
            stop(f"the image was written but the firmware did NOT start; "
                 f"{describe(panel_state(transport))}. If the bootloader answers, run "
                 "`restart --yes`, and if that does not start it, the same flash command again")
        say("firmware is running")
        time.sleep(2.0)
        status = panel_status(transport, lock)
        say(f"after: {status}")
        if not isinstance(status, dict):
            stop("the firmware runs, but its version could not be read; run `check` before anything else")
        reported = f"version {status['firmware']}" + (" with the drawing command" if status["drawing"] else "")
        expected = f"version {image.version}" + (" with the drawing command" if image.drawing else "")
        if reported != expected:
            stop(f"the panel reports {reported}, but {image.label} reports {expected}: the write "
                 "did not take. Send the panel nothing more (no mode, no upload) and read "
                 "re/patch/README.md, \"Flashing it\"")
        say(f"the panel reports {reported}, as {image.label} should")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("check").set_defaults(func=cmd_check)
    restart = commands.add_parser("restart")
    restart.add_argument("--yes", action="store_true")
    restart.set_defaults(func=cmd_restart)
    flash = commands.add_parser("flash")
    flash.add_argument("--image", choices=sorted(IMAGES), required=True)
    flash.add_argument("--yes", action="store_true")
    flash.set_defaults(func=cmd_flash)
    args = parser.parse_args()
    say(f"--- {' '.join(sys.argv[1:])}")
    try:
        args.func(args)
    except KeyboardInterrupt:
        stop("interrupted")
    except Exception as error:
        say(f"stopped by an unexpected error: {error!r}")
        raise


if __name__ == "__main__":
    main()
