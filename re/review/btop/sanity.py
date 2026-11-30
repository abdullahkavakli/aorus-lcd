"""The unmutated harness build equals the shipped image; every mutant builds and differs."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutate
import build_btop
img = mutate.build()
print("unmutated build equals the shipped image:", img == build_btop.OUTPUT.read_bytes())
for n, s in mutate.MUTANTS.items():
    im = mutate.build(sites=s[1]) if isinstance(s, tuple) else mutate.build(s)
    print(f"{n:40s} differs in {sum(a != b for a, b in zip(im, img))} bytes")
