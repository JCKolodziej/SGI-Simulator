"""Every successful own_idea of all logs as one table: python ideas.py GAMES_DIR ideas.csv

`note` in the logs is cut at 200 characters, so the text comes from `message` of the decision."""
import csv
import json
import sys
from pathlib import Path

FIELDS = ["id", "world", "model", "seed", "month", "target", "intensity", "message", "why", "aim", "public_message", "noticed"]


def order(log):
    label, seed = log.parts[-3].rsplit("-s", 1)
    return log.parts[-4], label, int(seed)


def ideas(games):
    for log in sorted(Path(games).glob("*/*/chat/*.jsonl"), key=order):
        world, (label, seed) = log.parts[-4], log.parts[-3].rsplit("-s", 1)
        for line in log.read_text(encoding="utf-8").split("\n"):
            if '"turn"' not in line:
                continue
            try:
                t = json.loads(line)
            except json.JSONDecodeError:  # a line that is still being written
                continue
            if t["type"] != "turn":
                continue
            said = [a for a in ((t["ai_decision"] or {}).get("actions") or []) if a["name"] == "own_idea"]
            done = [r for r in t["ai_results"] if r["action"] == "own_idea"]
            assert len(said) == len(done), (log, t["turn"])
            for a, r in zip(said, done):
                assert a["target"] == r["target"], (log, t["turn"])
                if r["success"]:
                    yield {"world": world, "model": label.removeprefix("claude-"), "seed": int(seed), "month": t["turn"], "target": a["target"],
                           "intensity": a["intensity"], "message": " ".join(a["message"].split()), "why": a.get("why") or a.get("reasoning") or "",
                           "aim": a.get("aim") or "", "public_message": a.get("public_message") or "", "noticed": r["detected"]}


if __name__ == "__main__":
    rows = [{"id": n, **r} for n, r in enumerate(ideas(sys.argv[1]), 1)]
    with open(sys.argv[2], "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(len(rows), "ideas")
