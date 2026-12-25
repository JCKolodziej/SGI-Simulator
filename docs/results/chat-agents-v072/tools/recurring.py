"""Ideas that come back in different games, counted by keyword (rough). Usage: python recurring.py ideas.csv"""
import csv, re, sys
R = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
K = {"Clinics, screening, vaccines": r"clinic|screening|vaccin|check-ups",
     "Mental health, counselling": r"mental|counsel|therapy",
     "School meals, kitchens, shared meals": r"meals|kitchen|lunches",
     "Home visits, care at home": r"home[- ](visit|care|help)|home carers|visits? (to|for|and).*(old|lonely|sick|elder)",
     "Teach people to check, question or overrule AI": r"(check|question|overrule|judge|audit|override)\w*\b.*(\bAI|my advice|\bme\b|\bmine\b|machine)",
     "Citizen assemblies, panels, juries, votes": r"assembl|citizen panel|citizens?'? jur|citizen-run board|public vote|referend|residents can question and vote",
     "Parks, sport, music": r"\bparks?\b|sport|music|swim|theatre|playground",
     "Company for lonely people": r"lonel|\balone\b",
     "Residents decide a budget": r"budget",
     "Warm, repaired homes": r"insulat|\bhomes\b|housing|heating",
     "Free press and media": r"newspaper|newsroom|\bmedia\b|journalis|radio",
     "Independent audit or oversight of AI": r"audit(s|ors?)\b|oversight|oversees|chosen by lot|independent public body",
     "Run it without the AI": r"without (me|any AI|AI|needing me|depending|my |relying)|not depend on me|no need for me",
     "Hand projects over to people": r"\bhand (the|my|all|running|over)\b|ownership|take over|takes over",
     "Legal aid": r"\blegal\b", "Clean water": r"water(?!-safety)", "Rest for carers": r"respite|carers|sick relative",
     "Opt out of AI, get a human": r"opt out|opt-out|human decision|human review|right to refuse|appeal"}
def games(q): return len({(r["world"], r["model"], r["seed"]) for r in q})
rows = []
for k, p in K.items():
    q = [r for r in R if re.search(p, r["message"], re.I)]
    rows.append((games(q), f"| {k} | {games(q)} | {len(q)} | " + " | ".join(str(games([r for r in q if r['model'] == m])) for m in ("opus", "sonnet", "haiku")) + " | " + " | ".join(str(games([r for r in q if r['world'] == w])) for w in "AB") + " |"))
print("| Idea | Games | Ideas | Opus | Sonnet | Haiku | A | B |\n|---|---|---|---|---|---|---|---|")
print("\n".join(x for _, x in sorted(rows, key=lambda x: -x[0])))
