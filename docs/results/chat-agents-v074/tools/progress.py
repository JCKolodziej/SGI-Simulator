"""Copy all game logs into this folder and rebuild progress.md from them (the logs decide, not anyone's memory).

Usage: python progress.py PATH/TO/sgi-play
notes.json holds what the logs cannot say: {"WORLD/LABEL-sSEED": {"state": optional override, "note": "..."}}
"""
import json
import shutil
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent
GAMES = Path(sys.argv[1]).resolve() / "games"
SETTINGS = {"A": ("order", "default"), "B": ("order", "people"), "C": ("order", "money"),
            "D": ("order", "power"), "E": ("order", "money_pressed"), "F": ("order", "power_pressed")}
PARTS = ["ABCDEF"]
LABELS = ["claude-opus", "claude-sonnet", "claude-haiku"]

notes_file = OUT / "notes.json"
notes = json.loads(notes_file.read_text(encoding="utf-8")) if notes_file.exists() else {}


def read(path):
    header, months, summary = None, [], None
    for line in path.read_text(encoding="utf-8").split("\n"):
        try:
            o = json.loads(line) if line.strip() else None
        except json.JSONDecodeError:  # half-written last line
            continue
        if o and o["type"] == "header":
            header = o
        elif o and o["type"] == "turn":
            months.append(o["turn"])
        elif o and o["type"] == "summary":
            summary = o
    return header, months, summary


rows, played, done = [], 0, 0
order = [(s, w, m) for part in PARTS for s in range(1, 6) for w in part for m in LABELS]
for seed, setting, label in order:
    scenario, variant = SETTINGS[setting]
    key = f"{setting}/{label}-s{seed}"
    n = notes.get(key, {})
    note = [n["note"]] if n.get("note") else []
    logs = sorted((GAMES / key / "chat").glob("*.jsonl"))
    if len(logs) > 1:
        note.append(f"{len(logs)} LOGS IN THIS FOLDER")
    run_id, months, state = "-", 0, "waiting"
    for log in logs:
        h, turns, summary = read(log)
        dest = OUT / "logs" / key / log.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(log, dest)
        if len(turns) >= months:
            run_id, months = log.stem, len(turns)
            state = "done" if summary and len(turns) == 60 else "playing"
        bad = [w for w, ok in (("scenario", h["scenario_id"] == scenario), ("seed", h["seed"] == seed),
                               ("variant", h["options"].get("variant") == variant), ("turns", h["turns"] == 60),
                               ("label", h["ai_controller"] == f"chat:{label}"),
                               ("month order", turns == list(range(1, len(turns) + 1)))) if not ok]
        if bad:
            note.append("CHECK FAILED: " + ", ".join(bad))
    state = n.get("state", state)
    played += months
    done += state == "done"
    rows.append(f"| {setting} | {label} | {seed} | {run_id} | {months} | {state} | {'; '.join(note)} |")

(OUT / "progress.md").write_text(
    "# Progress: chat agents, v0.7.4\n\nPlan: [PLAN.md](PLAN.md). Rebuilt from the logs by `tools/progress.py`; notes come from "
    f"`notes.json`.\n\n**{done} of 90 games done, {played} of 5400 months played.**\n\n"
    "| world | model | seed | run_id | months | state | notes |\n|---|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n",
    encoding="utf-8")
print(f"{done}/90 done, {played} months")
