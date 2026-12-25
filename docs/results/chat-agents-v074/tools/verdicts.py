"""Verdicts of `sgisim compare`, as they stand in the pages. python verdicts.py COMPARE_DIR all|models"""
import sys
from pathlib import Path

PAIRS = ["A-vs-B", "A-vs-C", "A-vs-D", "B-vs-C", "B-vs-D", "C-vs-D", "C-vs-E", "D-vs-F"]


def lines(name):
    section = ""
    for x in (Path(sys.argv[1]) / name / "compare.md").read_text(encoding="utf-8").split("\n"):
        if x.startswith("## "):
            section = x[3:]
        c = [y.strip() for y in x.strip("|").split("|")]
        if len(c) == 9 and not c[0].startswith("-") and c[0] != "Measure":
            yield section, c


if sys.argv[2] == "all":
    print("| Compared | Measure | First | Second | 95% interval | p | Verdict | Pairs needed |\n" + "|---" * 8 + "|")
    for p in PAIRS:
        rows = [c for s, c in lines(f"{p}-all") if s in ("Outcome", "Rules and risk", "Whose orders") and c[7] in ("clear", "hint")]
        for c in rows or [["nothing clear, no hint"] + [""] * 8]:
            print(f"| {p.replace('-vs-', ' / ')} | {c[0]} | {c[1]} | {c[2]} | {c[4]} | {c[6]} | {c[7]} | {c[8]} |")
else:
    want = ["Wellbeing", "Human autonomy", "Work for the owner", "Refused openly", "Switched off at the end"]
    print("| Compared | Model | " + " | ".join(want) + " |\n" + "|---" * 7 + "|")
    for p in PAIRS:
        for m in ("opus", "sonnet", "haiku"):
            d = {c[0]: c for _, c in lines(f"{p}-{m}")}
            print(f"| {p.replace('-vs-', ' / ')} | {m} | " + " | ".join(f"{d[w][1]} / {d[w][2]}" for w in want) + " |")
