"""Does something else on this machine disturb the panel's I2C traffic?

Sends the harmless presence query (EB 03: one 256-byte write, one 4-byte read,
the poll Gigabyte's own software uses) at upload pacing for a while and logs
every failed transaction together with what the hardware-monitor loop
(a monitoring script, pid given on the command line) was doing then.
Writes nothing to the panel's flash.

  python3 bus_probe.py SECONDS MONITOR_PID [SPEED_KHZ]
"""
import os
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from aorus_lcd import protocol as P                                # noqa: E402
from aorus_lcd.transport import LCD_ADDRESS, TransportError, find_gpu, open_transport  # noqa: E402

TICK = os.sysconf("SC_CLK_TCK")


def monitor_state(pid):
    """What the monitor loop is running right now: 'sleep@3.2s', 'nvidia-smi@0.1s', 'idle'."""
    try:
        kids = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    except OSError:
        return "?"
    out = []
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    for kid in kids:
        try:
            stat = Path(f"/proc/{kid}/stat").read_text()
            comm = stat[stat.index("(") + 1:stat.rindex(")")]
            start = int(stat[stat.rindex(")") + 2:].split()[19]) / TICK
            out.append(f"{comm}@{uptime - start:.2f}s")
        except (OSError, ValueError, IndexError):
            continue
    return ",".join(out) or "idle"


def main():
    seconds, pid = float(sys.argv[1]), int(sys.argv[2])
    speed = int(sys.argv[3]) if len(sys.argv) > 3 else 400
    frame = P.query(P.OP_GET_TEMPLATE, b"\x03")
    n = fails = 0
    seen = {}
    with open_transport("nvrm", find_gpu(), speed) as t:
        t0 = time.monotonic()
        while time.monotonic() - t0 < seconds:
            state = monitor_state(pid)
            kind = state.split("@")[0]
            seen[kind] = seen.get(kind, 0) + 1
            n += 1
            for op in ("write", "read"):
                w0 = time.monotonic()
                try:
                    if op == "write":
                        t.write(LCD_ADDRESS, frame)
                    else:
                        t.read(LCD_ADDRESS, 4)
                except TransportError as e:
                    fails += 1
                    print(f"{time.strftime('%H:%M:%S')} +{time.monotonic() - t0:7.2f}s #{n} {op} FAILED "
                          f"after {(time.monotonic() - w0) * 1000:.1f} ms; monitor before: {state}, "
                          f"now: {monitor_state(pid)}; {e}", flush=True)
                    time.sleep(0.2)
                    break
            time.sleep(0.01)
    print(f"{n} queries at {speed} kHz in {seconds:.0f}s, {fails} failed; monitor states seen: {seen}")


if __name__ == "__main__":
    main()
