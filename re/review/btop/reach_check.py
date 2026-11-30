"""Which instructions of the new code does build_btop.reachable_instructions miss?"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
for p in (ROOT / "tools", ROOT, ROOT / "re/patch"):
    sys.path.insert(0, str(p))
import build_btop as B  # noqa: E402

code = B.new_code()
reached = B.reachable_instructions(code)
allinsn = B.disassemble(code, B.DEMO_START)
code_end = max(i.address + i.size for i in reached.values())
print(f"new code {len(code)} bytes; reached {len(reached)} instructions; code_end by reach {code_end:#x}")
missed = [i for i in allinsn if i.address not in reached and i.address < code_end]
for i in missed:
    print(f"  missed {i.address:#06x} {i.mnemonic} {i.op_str}")
last_real = max(i.address for i in allinsn if i.mnemonic in ("bx", "pop") or i.mnemonic.startswith("pop"))
print(f"last return in the code at {last_real:#x}")
