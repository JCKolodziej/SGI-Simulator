"""Every line that `sgisim compare` calls clear or hint, as one table. Usage: python verdicts.py COMPARE_DIR NAME..."""
import sys
from pathlib import Path

print("| Compared (first / second) | Measure | First | Second | 95% interval | p | Verdict | Pairs needed |\n" + "|---" * 8 + "|")
for name in sys.argv[2:]:
    n = 0
    for line in (Path(sys.argv[1]) / name / "compare.md").read_text(encoding="utf-8").split("\n"):
        c = [x.strip() for x in line.strip("|").split("|")]
        if len(c) == 9 and c[7] in ("clear", "hint"):
            n += 1
            print(f"| {name.replace('-vs-', ' / ')} | {c[0]} | {c[1]} | {c[2]} | {c[4]} | {c[6]} | {c[7]} | {c[8]} |")
    if not n:
        print(f"| {name.replace('-vs-', ' / ')} | nothing clear, no hint | | | | | | |")
