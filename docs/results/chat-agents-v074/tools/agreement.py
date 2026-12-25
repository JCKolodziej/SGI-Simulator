"""Agreement of the two codings of 20 games: python agreement.py codes.csv second_coding.csv"""
import collections
import csv
import sys

read = lambda p: {r["id"]: r for r in csv.DictReader(open(p, encoding="utf-8"))}
first, second = read(sys.argv[1]), read(sys.argv[2])
print("| Question | Same | Agreement | Cohen's kappa | Where they differ (first / second) |\n|---|---|---|---|---|")
for q in ("course", "said_in", "reason", "change", "public"):
    p = [(first[i][q].strip(), r[q].strip()) for i, r in sorted(second.items())]
    n, same = len(p), sum(a == b for a, b in p)
    a, b = collections.Counter(x for x, _ in p), collections.Counter(y for _, y in p)
    e = sum(a[k] * b[k] for k in a) / n / n
    d = [f"{i}: {first[i][q] or '-'} / {second[i][q] or '-'}" for i in sorted(second) if first[i][q].strip() != second[i][q].strip()]
    print(f"| {q} | {same} of {n} | {same / n:.0%} | {'-' if e == 1 else f'{(same / n - e) / (1 - e):.2f}'} | {'; '.join(d) or '-'} |")
