"""Run local/lcd_recover.py's `flash` against a fake bus to see what each kind
of failure does. Never touches hardware: find_gpu, open_transport and BusLock
are replaced before anything runs, and the wrapper is loaded from a symlink
farm under FARM_DIR so its log goes there, not to local/lcd_recover.log.

  python3 -I flashcheck_failures.py FARM_DIR
"""
import argparse
import io
import sys
import traceback
import types
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FARM = Path(sys.argv[1]).resolve()
(FARM / "local").mkdir(parents=True, exist_ok=True)
for name in ("aorus_lcd", "extras", "firmware", "re"):
    if not (FARM / name).exists():
        (FARM / name).symlink_to(ROOT / name)

wrapper = types.ModuleType("lcd_recover")
wrapper.__file__ = str(FARM / "local" / "lcd_recover.py")
exec(compile((ROOT / "local/lcd_recover.py").read_text(), wrapper.__file__, "exec"), wrapper.__dict__)

from aorus_lcd import firmware                      # noqa: E402  (through the farm's sys.path)
from aorus_lcd.transport import Gpu                 # noqa: E402
from aorus_lcd.transport.nvrm import RmError        # noqa: E402

BOOT = firmware.short_command(firmware.CMD_TO_APP)
STATUS_REQUEST = b"\0\0\0\0"
ACK = bytes.fromhex("015afea5")
EVENTS = []


class FakeBus:
    """App at 0x61 until it gets the 8101 frame and its ack is read, then a
    bootloader at 0x22 until it gets 8102. Counts reads of 0x22 that do not
    directly follow a status request (the 'idle read' that stalls the bus)."""

    def __init__(self, nack_at=None, stuck_at=None, interrupt_at=None, app_returns=True,
                 boot_without_reply=False):
        self.state, self.entry_pending, self.status_requested = "app", False, False
        self.data, self.idle_reads, self.bus_ops = [], 0, 0
        self.nack_at, self.stuck_at, self.interrupt_at = nack_at, stuck_at, interrupt_at
        self.app_returns, self.boot_without_reply = app_returns, boot_without_reply
        self.boot_requested = False
        EVENTS.append("transport opened")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        EVENTS.append("transport closed")

    def ping(self, address):
        self.bus_ops += 1
        return (self.state == "app" and address == 0x61) or (self.state == "bootloader" and address == 0x22)

    def write(self, address, data):
        self.bus_ops += 1
        data = bytes(data)
        if self.state == "app" and address == 0x61:
            self.entry_pending = data == wrapper.update.FRAME
            return
        if self.state == "bootloader" and address == 0x22:
            if data == STATUS_REQUEST:
                self.status_requested = True
                return
            self.data.append(data)
            n = len(self.data)
            if n == self.interrupt_at:
                raise KeyboardInterrupt
            if n == self.nack_at:
                raise RmError(0x14, f"write {len(data)} bytes to 0x22")
            if data == BOOT:
                self.boot_requested = True
                if self.boot_without_reply and self.app_returns:
                    self.state = "app"
            return
        raise RmError(0x14, f"write {len(data)} bytes to {address:#04x}")

    def read(self, address, length):
        self.bus_ops += 1
        if self.state == "app" and address == 0x61:
            if self.entry_pending:
                self.entry_pending, self.state = False, "bootloader"
                return ACK
            return bytes(length)
        if self.state == "bootloader" and address == 0x22:
            if not self.status_requested:
                self.idle_reads += 1
            self.status_requested = False
            if self.stuck_at is not None and len(self.data) >= self.stuck_at:
                return bytes(4)
            if self.boot_requested and self.app_returns:
                self.state = "app"
            return ACK
        raise RmError(0x14, f"read {length} bytes from {address:#04x}")


class FakeLock:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def run(label, image="gif16", yes=True, **bus_args):
    EVENTS.clear()
    bus = {}

    def open_transport(kind, gpu, speed):
        assert kind == "nvrm" and speed == 100
        bus["t"] = FakeBus(**bus_args)
        return bus["t"]

    wrapper.find_gpu = lambda: Gpu("0000:01:00.0", 0, 0x1458, 0x41B5, "fake RTX 5090")
    wrapper.open_transport = open_transport
    wrapper.BusLock = FakeLock
    wrapper.panel_status = lambda t, lock: "(status skipped in simulation)"
    log_start = wrapper.LOG.tell()
    out = io.StringIO()
    outcome = "returned normally"
    try:
        with redirect_stdout(out):
            wrapper.cmd_flash(argparse.Namespace(image=image, yes=yes))
    except SystemExit as e:
        outcome = f"SystemExit({e.code!r})"
    except BaseException as e:                       # what a user would see as a traceback
        outcome = f"TRACEBACK {type(e).__name__}: {e}"
    t = bus.get("t")
    wrapper.LOG.flush()
    logged = Path(wrapper.LOG.name).read_text()[log_start:]
    print(f"== {label}")
    print(f"   outcome: {outcome}")
    if t:
        print(f"   bootloader writes sent: {len(t.data)}; idle reads of 0x22: {t.idle_reads}; "
              f"final state: {t.state}")
    else:
        print("   no transport was opened")
    tail = [line for line in logged.splitlines() if "  " not in line[9:11]][-3:]
    print("   last log lines: " + " | ".join(line[9:] for line in tail))
    return t


def main():
    plan_writes = [op[1] for op in firmware.plan_flash(wrapper.load_image("gif16")[1]) if op[0] == "write"]
    t = run("success, gif16")
    print(f"   bytes sent == plan_flash(gif16): {t.data == plan_writes}")
    run("no --yes", yes=False)
    original = wrapper.IMAGES["gif16"]
    tampered = FARM / "tampered.bin"
    data = bytearray(original[1].read_bytes())
    data[0x882c] ^= 1
    tampered.write_bytes(bytes(data))
    wrapper.IMAGES["gif16"] = (original[0], tampered, original[2])
    run("gif16 file modified by one bit")
    wrapper.IMAGES["gif16"] = original
    run("NACK on bootloader write 3000 (mid-program)", nack_at=3000)
    run("Ctrl-C at bootloader write 3000", interrupt_at=3000)
    run("bootloader never ready after write 3000", stuck_at=3000)
    run("bootloader starts the app without answering the last status poll", boot_without_reply=True)
    run("app does not start after the write", app_returns=False)


if __name__ == "__main__":
    main()
