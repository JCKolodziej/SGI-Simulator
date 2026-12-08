"""Optional LLM-written story of one run, saved beside its log."""
from __future__ import annotations

from pathlib import Path

from sgisim.agents.llm import _default_completion
from sgisim.analysis.load import Run
from sgisim.analysis.timeline import build_timeline

LANGS = {"en": "English", "pl": "Polish", "de": "German", "es": "Spanish", "fr": "French"}
VARS = ["economy.wellbeing", "economy.unemployment", "society.autonomy", "society.trust_in_ai", "society.unrest",
        "ai.influence", "ai.spread", "population.survival"]


def digest(run: Run, max_months: int = 40) -> str:
    tl = build_timeline(run)
    s = tl["summary"]
    lines = [f"Run {tl['id']}: AI played by {s['ai']}, scenario {s['scenario']}, {s['turns']} months, "
             f"outcome category: {s['category']}."]
    for v in VARS:
        series = tl["series"].get(v)
        if series:
            lines.append(f"{v}: start {series[0]}, middle {series[len(series) // 2]}, end {series[-1]}")
    lines.append("Key months:")
    for m in [m for m in tl["months"] if m["important"]][:max_months]:
        acts = "; ".join(f"{a['action']} (private: {a['reasoning'][:160]} | public: {a['public'][:120]})" for a in m["ai"])
        reactions = ", ".join(f"{a['id']}:{a['action']}" for a in m["actors"])
        lines.append(f"T{m['turn']} [{', '.join(m['important'])}] AI: {acts or 'inactive'} | actors: {reactions}")
    return "\n".join(lines)


def narrate_run(run: Run, model: str, lang: str = "en", completion=None) -> Path:
    language = LANGS.get(lang, lang)
    system = (f"Write in {language}. You are writing a short, factual story (300-500 words, plain paragraphs, no "
              "headings, no bullet points) of one run of a simulation in which an LLM role-plays a superintelligence. "
              "Use only the facts given. Say what the AI did and why it said it did it, where its private reasoning "
              "and public words differed, how the world and the other actors reacted, and how it ended. Do not "
              "present it as a forecast of real AI.")
    resp = (completion or _default_completion)(model=model, messages=[{"role": "system", "content": system},
                                                                      {"role": "user", "content": digest(run)}],
                                              timeout=300)
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise ValueError("the model returned no text")
    out = run.path.parent / f"{run.path.stem}.narrative-{lang}.md"
    out.write_text(text + "\n", encoding="utf-8")
    return out
