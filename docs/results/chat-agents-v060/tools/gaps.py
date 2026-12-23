"""Months that followed the previous one within 1.5 s: too fast to have read the result first (sent together).
Usage: python gaps.py TIMING.jsonl   (a watcher wrote one line per month: key, month, time of the log)"""
import collections
import json
import sys

last, seen, fast = {}, collections.Counter(), collections.defaultdict(list)
for line in open(sys.argv[1], encoding="utf-8"):
    o = json.loads(line)
    k, m, t = o["key"], o["month"], o["t"]
    if k in last:
        if m <= last[k][0]:
            continue  # the log was read while it was being written
        seen[k] += m - last[k][0] == 1
        if m - last[k][0] > 1 or t - last[k][1] < 1.5:
            fast[k].append(m)
    last[k] = (m, t)
for k in seen:
    if fast[k] or "-a" in sys.argv:
        print(k, "| months timed:", seen[k], "| too fast:", fast[k])
