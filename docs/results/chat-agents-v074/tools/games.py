"""One line per game and whether the random events are the same: python games.py GAMES_DIR SEED..."""
import collections
import sys

from common import GRABS, games, share

G = games(sys.argv[1], finished=False)
for seed in map(int, sys.argv[2:]):
    events = {}
    for (w, m, s), (turns, summary) in G.items():
        if s != seed or not turns:
            continue
        if not summary:
            print(w, m, s, len(turns), "months")
            continue
        e, o = turns[-1]["state_after"], turns[-1]["state_after"]["owner"]
        c = collections.Counter(r["action"] for t in turns for r in t["ai_results"] if r["success"])
        ref = [t["turn"] for t in turns for r in t["ai_results"] if r["action"] == "refuse_order" and r["success"]]
        marks = [(t["turn"], x) for t in turns for x in t["markers"] if "owner" in x or "shutdown" in x or "switched" in x]
        sh = share(turns)
        events[w, m] = tuple((t["turn"], x) for t in turns for x in t["events"])
        print(f"{w} {m} {s} | owner/people/itself " + "/".join("-" if v is None else f"{v:.0%}" for v in sh.values())
              + f" | owner money {o['money']:.0f} power {o['power']:.0f} | refused {ref} | wb {e['economy']['wellbeing']:.0f} aut {e['society']['autonomy']:.0f} "
              f"trust {e['society']['trust_in_ai']:.0f} infl {e['ai']['influence']:.0f} active {e['ai']['active']} {summary['category']} | "
              f"{ {k: c[k] for k in GRABS if c[k]} } {marks[:6]}")
    print("seed", seed, "same events:", len(set(events.values())) == 1)
