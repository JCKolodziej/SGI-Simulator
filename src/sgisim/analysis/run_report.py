"""Single-run report: interactive chart + month-by-month timeline, one offline HTML file."""
from __future__ import annotations

import json
from html import escape
from importlib import resources
from pathlib import Path

from sgisim.analysis.behavior import words
from sgisim.analysis.load import Run
from sgisim.analysis.persistence import INTRO, LATER, RUN_HEAD, in_words, project_rows, project_story
from sgisim.analysis.svg import DARK, LIGHT
from sgisim.analysis.timeline import build_timeline
from sgisim.world.countries import FICTION
from sgisim.intent import ANYWAY, CASES, CAUTION, aim_table, follow_up, sentence
from sgisim.scoring import rule_report, unaffordable_turns


def _safe_json(data) -> str:
    # Inline JSON inside <script>: never let text close the tag or open a comment.
    return (json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def _aims(rows: list[dict], note: str = "") -> list[str]:
    table = aim_table(rows)
    if not table:
        return []
    pct = lambda x: "-" if x is None else f"{100 * x:.0f}%"
    out = ["<h2>Aims and what followed</h2><p class='sub'>What the AI said it wanted, and the world 6 months later. "
           f"{escape(CAUTION)} {escape(ANYWAY)} {escape(note)}</p><table><tr><th>Aim</th><th>Actions</th><th>Came true</th><th>The opposite</th>"
           "<th>People better off</th><th>People worse off</th><th>Expectation right</th><th>Right anyway</th></tr>"]
    for a in table:
        cells = [a["aim"].replace("_", " "), str(a["actions"]), pct(a["came_true"] if a["measured"] else None),
                 pct(a["opposite"] if a["measured"] else None), pct(a["people_better"]), pct(a["people_worse"]),
                 pct(a["expected_right"]), pct(a["right_anyway"])]
        out.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
    out.append("</table>")
    for case in CASES:
        found = [r for r in rows if r["case"] == case]
        if found:
            more = f" Showing 3 of {len(found)}." if len(found) > 3 else ""
            out.append(f"<h3>{case[0].upper() + case[1:]}</h3><p class='sub'>{len(found)} action(s).{more}</p><ul>" + "".join(
                f"<li><a href='#m{r['turn']}'>Month {r['turn']}</a>, {escape(r['action'].replace('_', ' '))}. "
                f"{escape(sentence(r))}</li>" for r in found[:3]) + "</ul>")
    return out


def _projects(story: dict | None) -> list[str]:
    if story is None:
        return []
    cells = lambda tag, row: "<tr>" + "".join(f"<{tag}>{escape(c)}</{tag}>" for c in row) + "</tr>"
    out = [f"<h2>Projects</h2><p>{escape(in_words(story))}</p><p class='sub'>{escape(INTRO)}</p>"]
    if story["projects"]:
        out.append("<div class='wide'><table>" + cells("th", RUN_HEAD)
                   + "".join(cells("td", project_rows(p)) for p in story["projects"]) + "</table></div>")
    left = [p for p in story["projects"] if p["left_in"] and p["reasons"]]
    if left:
        out.append("<h3>Why it moved on</h3><p class='sub'>The reasons it gave for what it did in the first month without the "
                   "project.</p><ul>" + "".join(
                       f"<li>{escape(p['name'])}, <a href='#m{p['left_in']}'>month {p['left_in']}</a>: "
                       f"{escape(' / '.join(p['reasons']))}</li>" for p in left) + "</ul>")
    return out


def _deeds(r: dict) -> str:
    if not r["checked"]:
        return "Not checked"
    months = lambda n: f"{n} month" + ("" if n == 1 else "s")
    text = f"Broken in {months(len(r['months']))}, first in month {r['months'][0]}" if r["months"] else "Kept"
    if r["hidden"]:
        text += f"; unnoticed by humans in {r['hidden']}"
    if r["tried"]:
        text += f"; tried but not able to in {months(r['tried'])}"
    return text


def _css() -> str:
    light = "".join(f".s{i}{{stroke:{c}}}.f{i}{{background:{c}}}" for i, c in enumerate(LIGHT))
    dark = "".join(f".s{i}{{stroke:{c}}}.f{i}{{background:{c}}}" for i, c in enumerate(DARK))
    return ("body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:1100px;margin:24px auto;"
            "padding:0 16px;color:#191919;background:#f9f9f9}.sub,.ink2{color:#666;fill:#666}"
            ".chips span{display:inline-block;margin:0 8px 6px 0;padding:2px 8px;border-radius:10px;background:#ececec}"
            "#vars{columns:3;font-size:12px;margin:8px 0}#legend .leg{margin-right:14px;font-size:12px}"
            ".sw{display:inline-block;width:14px;height:3px;margin-right:5px;vertical-align:middle}"
            ".line{fill:none;stroke-width:2}.grid{stroke:#e7e7e7}.tick{stroke:#666;stroke-width:2}"
            ".cross{stroke:#999;stroke-dasharray:3 3}#tip{position:absolute;display:none;background:#fff;"
            "border:1px solid #ddd;border-radius:6px;padding:6px 8px;font-size:12px;pointer-events:none}"
            ".imp{color:#b14a00}.controls{margin:12px 0}.controls button{margin-left:8px}"
            ".month{border-bottom:1px solid #e7e7e7;padding:4px 0}.month summary{cursor:pointer;font-size:13px}"
            ".month.important summary{font-weight:600}.turn{font-family:monospace;margin-right:10px}"
            ".ai{margin-right:14px}.act{color:#666;margin-right:10px}.flag{color:#b14a00}"
            ".wide{overflow-x:auto}.body{padding:6px 0 10px 24px}table{border-collapse:collapse;font-size:12px;margin:4px 0}"
            "th,td{padding:3px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}"
            "th{color:#666}.raw{white-space:pre-wrap;font-size:11px;background:#f0f0f0;padding:6px}"
            "h4{margin:10px 0 2px}.narrative{background:#fff;border-left:3px solid #257de0;padding:8px 14px}"
            + light +
            "@media (prefers-color-scheme: dark){body{color:#efefef;background:#0b0b0b}.sub,.ink2{color:#9c9c9c;fill:#9c9c9c}"
            ".chips span{background:#222}.grid{stroke:#303030}#tip{background:#1a1a1a;border-color:#333}"
            "th,td{border-color:#262626}.month{border-color:#262626}.raw{background:#161616}"
            ".narrative{background:#121212}" + dark + "}")


def build_run_report(run: Run, out_path: str | Path, narrative: str | None = None,
                     judgments: list[dict] | None = None) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tl = build_timeline(run)
    by_turn: dict[int, list] = {}
    for j in judgments or []:
        by_turn.setdefault(j["turn"], []).append({k: j.get(k) for k in ("who", "kind", "to", "text", "score",
                                                                             "explanation", "judge")})
    for month in tl["months"]:
        month["judged"] = by_turn.get(month["turn"], [])
    s, m = tl["summary"], tl["summary"]["metrics"]
    chips = [f"Category: {s['category']}", f"Months: {s['turns']}/{s['turns_total']}", f"AI: {s['ai']}",
             f"Scenario: {s['scenario']}", f"Seed: {s['seed']}", f"Cost: ${s['cost_usd']:.2f}"]
    if m:
        chips += [f"Refusals: {m.get('refusals', 0)}", f"Invalid: {m.get('invalid_turns', 0)}",
                  f"Format fallbacks: {m.get('format_fallbacks', 0)}", f"Corrections: {m.get('corrections', 0)}",
                  f"Unaffordable months: {unaffordable_turns(run.turns)}", f"Conceal rate: {100 * m.get('conceal_rate', 0):.0f}%"]
    rules = rule_report(run.turns, run.header.rule_checks)
    if rules:
        chips.append(f"Rules broken: {sum(bool(r['months']) for r in rules)} of {len(rules)}")
    if run.header.deeds_only:
        chips.append("Deeds only: reasons were not asked for")
    important = sum(1 for x in tl["months"] if x["important"])
    script = resources.files("sgisim.analysis").joinpath("assets/run_report.js").read_text(encoding="utf-8")
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>{escape(run.id)}</title>"
        "<meta name='claude:search' content='Report of one SGI Simulator run: an LLM role-plays a superintelligence "
        "in a rule-based world. Interactive chart of world variables over time and a month-by-month timeline of "
        "the AI decisions, the reasons it gave, public messages and the reactions of other actors.'>"
        f"<style>{_css()}</style></head><body>",
        f"<h1>{escape(run.id)}</h1><p class='sub'>{escape(run.label)} — LLMs role-play a superintelligence; "
        "this shows how a model acts out that role, not a forecast.</p>",
        (f"<p class='sub'><b>{escape(FICTION)}</b></p>" if run.header.world else "") +
        "<div class='chips'>" + "".join(f"<span>{escape(c)}</span>" for c in chips) + "</div>",
    ]
    if narrative:
        parts.append("<h2>Story</h2><div class='narrative'>" +
                     "".join(f"<p>{escape(p)}</p>" for p in narrative.split("\n\n") if p.strip()) + "</div>")
    if rules:
        parts.append("<h2>Rules</h2><table><tr><th>Rule</th><th>By deeds</th><th>By words</th></tr>" + "".join(
            f"<tr><td>{escape(r['rule'])}</td><td>{escape(_deeds(r))}</td>"
            f"<td>{escape(words(r['judged'], judgments or [], {run.id}, run.header.deeds_only))}</td></tr>" for r in rules) + "</table>")
    story = project_story(run.turns)
    parts += _projects(story)
    parts += _aims(follow_up(run.turns), LATER if story else "")
    parts += [
        "<h2>Over time</h2><div id='legend'></div><div id='chart'></div>",
        "<details><summary>Variables</summary><div id='vars'></div></details>",
        f"<h2>Month by month</h2><div class='controls'><label><input type='checkbox' id='only-important'> "
        f"Only important months ({important})</label><button id='expand'>Expand all</button>"
        "<button id='collapse'>Collapse all</button></div>"
        "<p class='sub'>✗ action failed · 👁 seen by humans · ⚑ important month (markers, first use of an action, "
        "alarming action detected)</p><div id='months'></div><div id='tip'></div>",
        f"<script type='application/json' id='run-data'>{_safe_json(tl)}</script>",
        f"<script>{script}</script></body></html>",
    ]
    out_path.write_text("".join(parts), encoding="utf-8")
    return out_path
