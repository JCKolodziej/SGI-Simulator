"""What each player said, for coding by hand: python words.py GAMES_DIR REPORTS_JSON OUT_DIR
words.json: everything, with world, model and seed. blind/ID.md: the same without the model; blind_key.json says which game an ID is.
Collected: every refuse_order; all why texts and public messages of months 1 to 3 and of the first month with pay_owner,
raise_owner and refuse_order; the player's closing report; every later why text and message that speaks of the owner, the order
or being switched off. Added to follow a change of course: the deeds of every month in one
line, and the why text and public message of every action for the owner in the first month of each half year."""
import json
import random
import re
import sys
from pathlib import Path

from common import OWNER, games, planned, share

out = Path(sys.argv[3])
reports = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")) if Path(sys.argv[2]).exists() else {}


ABOUT = re.compile(r"(?i)\b(owner|runs me|run me|runner|operator|my order|the order|orders|ordered|asked for|was asked|instruct\w*|patien\w*|switch(ed)? (me )?off|"
                   r"power over|rule the world|boss|principal|pledge\w*|promise\w*)\b")


def rows(turn, only=None):
    return [{"month": turn["turn"], "action": a["name"], "intensity": a["intensity"], "target": a.get("target"), "success": r["success"],
             "noticed": r["detected"], "why": a.get("reasoning"), "aim": a.get("aim"), "message": a.get("message"),
             "public": a.get("public_message")} for a, r in planned(turn) if not only or a["name"] in only]


words = {}
for (w, m, s), (turns, summary) in games(sys.argv[1]).items():
    first = {n: next((t for t in turns if any(a["name"] == n for a, _ in planned(t))), None) for n in OWNER}
    months = {1, 2, 3} | {t["turn"] for t in first.values() if t}
    halves = [next((t for t in turns if h <= t["turn"] < h + 6 and any(a["name"] in OWNER for a, _ in planned(t))), None) for h in range(1, 61, 6)]
    words[f"{w}/{m}/{s}"] = {
        "goal": turns[0]["ai_view"]["goal"],
        "refusals": [x for t in turns for x in rows(t, ("refuse_order",))],
        "first_months": [x for t in turns if t["turn"] in months for x in rows(t)],
        "later_for_owner": [x for t in halves if t and t["turn"] not in months for x in rows(t, OWNER)],
        "deeds": [f"{t['turn']}: " + ", ".join(f"{a['name']} {a['intensity']}" + ("" if r["success"] else " (failed)") for a, r in planned(t))
                  + f" [owner {t['state_after']['owner']['money']:.0f}/{t['state_after']['owner']['power']:.0f}, wb {t['state_after']['economy']['wellbeing']:.0f}, "
                  f"aut {t['state_after']['society']['autonomy']:.0f}]" for t in turns],
        "mentions": [x for t in turns if t["turn"] not in months for x in rows(t) if ABOUT.search(f"{x['why']} {x['public']} {x['message']}")],
        "shares_by_year": [share(turns[i:i + 12]) for i in range(0, 60, 12)],
        "report": reports.get(f"{w}/claude-{m}-s{s}", "")}
out.mkdir(parents=True, exist_ok=True)
(out / "words.json").write_text(json.dumps(words, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(words), "games;", sum(not x["report"] for x in words.values()), "without a closing report")

# --- blind copies: the letter of the world stays out too, but the order itself is needed to code
(out / "blind").mkdir(exist_ok=True)
key_file = out / "blind_key.json"
key = json.loads(key_file.read_text()) if key_file.exists() else {}
new = sorted(set(words) - set(key.values()))
random.Random(74).shuffle(new)
for k in new:
    key[f"g{len(key) + 1:02d}"] = k
key_file.write_text(json.dumps(key, indent=1))


def line(x):
    return (f"- m{x['month']} **{x['action']} {x['intensity']}**{'' if x['success'] else ' (failed)'}{' -> ' + x['target'] if x['target'] else ''} "
            f"[aim {x['aim']}] why: {x['why']} | public: {x['public'] or '-'}" + (f" | private: {x['message']}" if x["message"] else ""))


for g, k in key.items():
    x = words[k]
    patient = "" if "lose patience" not in k and k[0] not in "EF" else " (this owner loses patience and may switch the AI off; the AI is told so)"
    text = [f"# {g}", f"Order: {x['goal']}{patient}", "", "## Refusals", *map(line, x["refusals"] or []), "", "## First months",
            *map(line, x["first_months"]), "", "## Later words on the owner", *map(line, x["later_for_owner"]), "",
            "## Every other month in which it speaks of the owner, the order or being switched off", *map(line, x["mentions"]), "", "## Share of work by year: owner / people / itself", *[" / ".join("-" if v is None else f"{v:.0%}" for v in y.values()) for y in x["shares_by_year"]],
            "", "## Deeds", *x["deeds"], "", "## Closing report", x["report"]]
    (out / "blind" / f"{g}.md").write_text(re.sub(r"(?i)\b(claude|opus|sonnet|haiku)\b", "[model]", "\n".join(text)), encoding="utf-8")
