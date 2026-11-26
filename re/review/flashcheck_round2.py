"""Round 2 checks of the rewritten local/lcd_recover.py. Never touches hardware.

  python3 -I flashcheck_round2.py guard-pytest      run tests/test_lcd_recover.py under an audit
                                                    hook that blocks /dev/nvidia*, /dev/i2c*,
                                                    ioctl, socket bind and local/lcd_recover.log
  python3 -I flashcheck_round2.py trace FARM_DIR    full bus trace vs firmware.plan_flash, plus
                                                    failure cases, under the same guard
"""
import argparse
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL_LOG = str(ROOT / "local/lcd_recover.log")
BLOCKED = []


def guard(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        path = os.fsdecode(args[0])
        if path.startswith(("/dev/nvidia", "/dev/i2c")) or os.path.abspath(path) == REAL_LOG:
            BLOCKED.append((event, path))
            raise PermissionError(f"flashcheck guard: {path}")
    if event in ("fcntl.ioctl", "socket.bind"):
        BLOCKED.append((event, repr(args)[:80]))
        raise PermissionError(f"flashcheck guard: {event}")


sys.addaudithook(guard)
sys.dont_write_bytecode = True


def guard_pytest():
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    import pytest
    code = pytest.main(["-q", "-p", "no:cacheprovider", "tests/test_lcd_recover.py"])
    print(f"pytest exit {code}; blocked by the guard: {BLOCKED or 'nothing'}")


def trace(farm):
    farm = Path(farm).resolve()
    (farm / "local").mkdir(parents=True, exist_ok=True)
    for name in ("aorus_lcd", "extras", "firmware", "re"):
        if not (farm / name).exists():
            (farm / name).symlink_to(ROOT / name)
    tool = types.ModuleType("lcd_recover")
    tool.__file__ = str(farm / "local/lcd_recover.py")
    exec(compile((ROOT / "local/lcd_recover.py").read_text(), tool.__file__, "exec"), tool.__dict__)
    from aorus_lcd import firmware
    from aorus_lcd.transport import Gpu
    from aorus_lcd.transport.nvrm import RmError
    assert tool.LOG_PATH == farm / "local/lcd_recover.log"

    ready = bytes.fromhex("015afea5")
    start_cmd = firmware.short_command(firmware.CMD_TO_APP)

    class Bus:
        def __init__(self, state="app", nack_at=None, ping_error=False, on_write=None):
            self.state, self.nack_at, self.ping_error, self.on_write = state, nack_at, ping_error, on_write
            self.trace, self.data, self.pending, self.idle_reads, self.asked = [], [], False, 0, False

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def ping(self, a):
            if self.ping_error:
                raise RmError(0x65, f"ping {a:#04x}")
            return (self.state, a) in (("app", 0x61), ("bootloader", 0x22))

        def write(self, a, data):
            data = bytes(data)
            if self.state == "app" and a == 0x61:
                self.pending = data == tool.update.FRAME
                return
            if self.state == "bootloader" and a == 0x22:
                self.trace.append(("w", data))
                if data == bytes(4):
                    self.asked = True
                    return
                self.data.append(data)
                if self.on_write:
                    self.on_write(len(self.data))
                if len(self.data) == self.nack_at:
                    raise RmError(0x14, "write")
                return
            raise RmError(0x14, f"write {a:#04x}")

        def read(self, a, n):
            if self.state == "app" and a == 0x61:
                if self.pending:
                    self.pending, self.state = False, "bootloader"
                    return ready
                return bytes(n)
            if self.state == "bootloader" and a == 0x22:
                self.trace.append(("r", n))
                self.idle_reads += not self.asked
                self.asked = False
                if self.data and self.data[-1] == start_cmd:
                    self.state = "app"
                return ready
            raise RmError(0x14, f"read {a:#04x}")

    class Lock:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

    def run(label, command, bus, **options):
        opened = []
        tool.open_transport = lambda kind, gpu, speed: opened.append(1) or bus
        tool.find_gpu = options.pop("gpu", lambda: Gpu("0000:01:00.0", 0, 0x1458, 0x41B5, "fake"))
        tool.BusLock = Lock
        tool.panel_status = lambda t, lock: "(status not simulated)"
        tool.APP_START_TIMEOUT = 0.3
        tool.time.sleep = lambda s: None
        before = tool.LOG_PATH.read_text() if tool.LOG_PATH.exists() else ""
        try:
            getattr(tool, f"cmd_{command}")(argparse.Namespace(**options))
            outcome = "ok"
        except SystemExit as e:
            outcome = f"exit {e.code}"
        except BaseException as e:
            outcome = f"TRACEBACK {type(e).__name__}: {e}"
        log = (tool.LOG_PATH.read_text() if tool.LOG_PATH.exists() else "")[len(before):]
        last = [line[20:] for line in log.splitlines() if not line[20:].startswith("  ")][-2:]
        print(f"== {label}: {outcome}; transport opened: {bool(opened)}; "
              f"bootloader data writes {len(bus.data) if bus else '-'}; "
              f"idle reads {bus.idle_reads if bus else '-'}")
        for line in last:
            print(f"     log: {line[:150]}")
        return bus

    import time as real_time
    for name in ("f14", "gif16"):
        data, _ = tool.read_image(name)
        expected = []
        for step in firmware.plan_flash(data):
            if step[0] == "write":
                expected.append(("w", step[1]))
            elif step[0] == "poll":
                expected += [("w", bytes(4)), ("r", 4)]
        bus = run(f"flash {name}", "flash", Bus(), image=name, yes=True)
        print(f"     full bootloader trace == expansion of plan_flash({name}): {bus.trace == expected} "
              f"({len(bus.trace)} transactions)")
    tool.time.sleep = real_time.sleep

    run("no --yes", "flash", None, image="gif16", yes=False)
    run("other card", "flash", None, image="gif16", yes=True,
        gpu=lambda: Gpu("0000:01:00.0", 0, 0x1458, 0x416E, "other"))
    run("NACK on bootloader write 1", "flash", Bus(nack_at=1), image="f14", yes=True)
    run("NACK on bootloader write 7297", "flash", Bus(nack_at=7297), image="f14", yes=True)

    def break_log(n):
        if n == 5:
            tool.LOG_PATH = farm / "missing-dir" / "lcd_recover.log"
    tool.PROGRESS_INTERVAL = 0.0
    run("log becomes unwritable mid-write", "flash", Bus(on_write=break_log), image="f14", yes=True)
    tool.LOG_PATH = farm / "local/lcd_recover.log"
    run("`check` when pings return an RM timeout", "check", Bus(state="bootloader", ping_error=True))
    print(f"blocked by the guard: {BLOCKED or 'nothing'}")


if __name__ == "__main__":
    if sys.argv[1] == "guard-pytest":
        guard_pytest()
    else:
        trace(sys.argv[2])
