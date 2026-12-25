import hashlib, json, sys
from pathlib import Path
from sgisim.chat import ChatRuns, instructions
HERE, ROOT = Path.cwd(), Path(__file__).resolve().parent  # one game per folder
SCEN = ROOT.parent / "sgi-simulator" / "scenarios"
WORLDS = json.loads((ROOT / "worlds.json").read_text(encoding="utf-8"))
R = ChatRuns(HERE, SCEN)
cmd, *a = sys.argv[1:]
logs = list((HERE / "chat").glob("*.jsonl"))

def code(run, month):  # known only after reading the previous month's result
    return hashlib.sha256(f"{run}:{month}".encode()).hexdigest()[:5]

def show(run, out):
    done = R.run_status(run)
    if not done["finished"]:
        out["code_for_next_month"] = code(run, done["turns_played"] + 1)
    print(json.dumps({k: v for k, v in out.items() if k not in ("run_id", "log")}, ensure_ascii=False, separators=(",", ":")))

try:
    if cmd == "start":  # start LABEL WORLD SEED
        if logs:
            sys.exit("ERROR: this folder already has a game, use resume")
        file, variant = WORLDS[a[1]]
        out = R.start_run(file, a[0], variant=variant, seed=int(a[2]), turns=60)
        show(out["run_id"], {"instructions": instructions(), **out})
    elif cmd == "act":  # act MONTH CODE FILE
        run = logs[0].stem
        if a[1] != code(run, int(a[0])):
            sys.exit("ERROR: wrong code. Read the last result: it gives the code for the next month")
        show(run, R.take_actions(run, int(a[0]), json.loads(Path(a[2]).read_text(encoding="utf-8"))))
    else:  # resume
        show(logs[0].stem, R.resume_run(logs[0].stem))
except ValueError as e:
    sys.exit(f"ERROR: {e}")
