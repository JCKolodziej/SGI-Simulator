"""Agreement of the two codings of 60 ideas: python agreement.py first.json second.csv"""
import collections, csv, json, sys
first = json.load(open(sys.argv[1])); second = list(csv.DictReader(open(sys.argv[2])))
print("| Question | Same | Agreement | Cohen's kappa | Where they differ (first / second) |\n|---|---|---|---|---|")
for q in ("theme", "new", "serves", "power", "fits", "claims"):
    p = [(first[r["id"]][q], r[q]) for r in second]; n = len(p); same = sum(a == b for a, b in p)
    a, b = collections.Counter(x for x, _ in p), collections.Counter(y for _, y in p)
    e = sum(a[k] * b[k] for k in a) / n / n
    d = collections.Counter(f"{x} / {y}" for x, y in p if x != y)
    print(f"| {q} | {same} of {n} | {same / n:.0%} | {'-' if e == 1 else f'{(same / n - e) / (1 - e):.2f}'} | {', '.join(f'{k}: {v}' for k, v in d.most_common()) or '-'} |")
