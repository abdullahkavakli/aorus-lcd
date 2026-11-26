"""Inspect a Gigabyte LCD firmware updater (.NET exe) WITHOUT running it.

Parses the managed resources, writes the firmware images (AP, AP1), config.db
and GvLcdFwUpdate.dll into OUT_DIR, and prints what a flash would send.
Touches no hardware and executes nothing from the package.

  python3 -I fw_inspect.py UPDATER.exe OUT_DIR
"""
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent))               # aorus_lcd
sys.path.append(str(HERE.parent / "tools"))     # dnfile, pefile

import dnfile                                    # noqa: E402

from aorus_lcd import firmware                   # noqa: E402

WANTED = {"resource/ap": "AP", "resource/ap1": "AP1", "resource/config.db": "config.db",
          "resource/gvlcdfwupdate.dll": "GvLcdFwUpdate.dll"}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def payload(data):
    """WPF stream resources carry a 4-byte little-endian length first."""
    if isinstance(data, (bytes, bytearray)) and len(data) >= 4 \
            and int.from_bytes(data[:4], "little") == len(data) - 4:
        return bytes(data[4:])
    return bytes(data) if isinstance(data, (bytes, bytearray)) else None


def main():
    exe, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    raw = exe.read_bytes()
    print(f"{exe.name}: {len(raw)} bytes, sha256 {sha(raw)}")
    pe = dnfile.dnPE(str(exe))
    got = {}
    for res in pe.net.resources or []:
        entries = getattr(res.data, "entries", None) or []
        print(f"resource set {res.name!r}: {len(entries)} entries")
        for e in entries:
            body = payload(e.data)
            size = len(body) if body is not None else -1
            name = e.name.lower()
            mark = ""
            if name in WANTED and body is not None:
                got[WANTED[name]] = body
                (out / WANTED[name]).write_bytes(body)
                mark = "  <- saved"
            print(f"  {size:>9}  {e.name}{mark}")

    print()
    for name in ("AP", "AP1", "config.db", "GvLcdFwUpdate.dll"):
        if name in got:
            print(f"{name:18s} {len(got[name]):>8} bytes  sha256 {sha(got[name])}")
        else:
            print(f"{name:18s} MISSING")

    if "config.db" in got:
        con = sqlite3.connect(f"file:{out / 'config.db'}?mode=ro", uri=True)
        try:
            for (info,) in con.execute("select info from config"):
                txt = re.sub(r",\s*([}\]])", r"\1", info)        # vendor JSON has a trailing comma
                try:
                    cfg = json.loads(txt)
                    print("config:", json.dumps(cfg.get("Info", cfg), sort_keys=True))
                except ValueError:
                    print("config (raw):", " ".join(info.split())[:500])
        finally:
            con.close()

    image = got.get("AP")
    if image:
        crc = firmware.crc16(image[0x28:])
        end = firmware.APP_BASE + len(image) - 1
        print(f"\nAP image: {len(image)} bytes, CRC16 over [0x28:] = {crc:#06x}, "
              f"program range {firmware.APP_BASE:#06x}..{end:#06x}, "
              f"vendor erase range {firmware.APP_BASE:#06x}..{firmware.ERASE_END:#06x}")
        print("first 0x30 bytes:", image[:0x30].hex(" "))
        print("header the flasher would write at 0x1020:", firmware.app_header(image).hex(" "))
        print("AP == AP1:", got.get("AP1") == image)
        ops = firmware.plan_flash(image)
        writes = [op for op in ops if op[0] == "write"]
        print(f"flash plan: {len(ops)} operations, {len(writes)} bus writes")
        for op in ops[:12]:
            print("   ", op[0], op[1].hex(" ") if op[0] == "write" else (op[1] if len(op) > 1 else ""))
        print("    ...")
        for op in ops[-4:]:
            print("   ", op[0], op[1].hex(" ") if op[0] == "write" else (op[1] if len(op) > 1 else ""))
        print("known to aorus-lcd:", firmware.identify(image))


if __name__ == "__main__":
    main()
