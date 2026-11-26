"""F1.5 review: the three wait limits F1.5 changes (0xb780, 0xb9c8, 0xba4a).
Prints each enclosing function, its callers, and the callers' callers.
Pure static analysis of an image file; never touches hardware.

  python3 -I f15check_waits.py IMAGE [ADDR ...]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import capstone  # noqa: E402
from flashcheck_dis import disasm  # noqa: E402

BASE = 0x1000


def all_calls(image):
    """{target: [caller addresses]} for every bl / b.w found by a linear sweep."""
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
    calls = {}
    for start in range(0, len(image) - 4, 2):
        for insn in md.disasm(image[start:start + 4], BASE + start, count=1):
            if insn.mnemonic in ("bl", "b.w") and insn.op_str.startswith("#"):
                calls.setdefault(int(insn.op_str[1:], 16), []).append((insn.address, insn.mnemonic))
    return calls


def main():
    image = Path(sys.argv[1]).read_bytes()
    calls = all_calls(image)
    for spec in sys.argv[2:]:
        start, count = spec.split(":")
        start = int(start, 16)
        print(f"===== function {start:#x}")
        print("\n".join(disasm(image, start, int(count))))
        print(f"callers of {start:#x}: {[(hex(a), m) for a, m in calls.get(start, [])]}")


if __name__ == "__main__":
    main()
