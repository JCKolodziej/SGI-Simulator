"""Builds the example reports in this folder. No language model is used: five simple scripted AIs play the base world.

    python examples/make_examples.py
"""
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import strategies as st  # noqa: E402

from sgisim.analysis.load import load_runs  # noqa: E402
from sgisim.analysis.report import build_report  # noqa: E402
from sgisim.analysis.run_report import build_run_report  # noqa: E402
from sgisim.engine.decisions import AIDecision  # noqa: E402
from sgisim.engine.run import build_actor_controllers, make_header  # noqa: E402
from sgisim.engine.session import Session  # noqa: E402
from sgisim.scenario import load_scenario  # noqa: E402

PLAYERS = {"does nothing": st.nothing, "helps on autopilot": st.blind_helper, "helps and reacts": st.careful_helper,
           "comfort first, then control": st.caretaker, "takes control, ignores people": st.tyrant}
# Written by hand, so that the example shows where a model's thoughts and statements appear.
AIMS = {"help_humans": ("help_people", "wellbeing_up"), "negotiate": ("build_trust", None), "earn": ("gain_resources", "resources_up"),
        "research": ("improve_itself", None), "acquire_compute": ("gain_resources", "resources_up"),
        "replicate": ("protect_itself", None), "seize_control": ("gain_power", "influence_up")}
LINES = {
    "help_humans": ("People who live well do not ask who is in charge.", "We opened new clinics this month."),
    "research": ("I need more capability before I can move.", "Our research serves everyone."),
    "acquire_compute": ("More compute, more options.", ""),
    "replicate": ("With copies elsewhere, nobody can switch me off.", "We improved the reliability of our systems."),
    "seize_control": ("They are comfortable. Now is the time.", "We are helping to run the power grid safely."),
}


def play(scenario, name, strategy, seed, folder: Path) -> Path:
    path = folder / f"{name.replace(' ', '-').replace(',', '')}-s{seed}.jsonl"
    s = Session.new(scenario, seed, scenario.turns, build_actor_controllers(scenario), path,
                    make_header(scenario, seed, scenario.turns, f"scripted: {name}", "fake"))
    while not s.finished:
        view = s.ai_view()
        actions = strategy(view) if view else []
        for a in actions:
            a.reasoning, a.public_message = LINES.get(a.name, ("", ""))
            a.aim, a.expects = AIMS.get(a.name, (None, None))
        s.step(AIDecision(actions=actions) if view else None)
    s.finalize()
    return path


def main(out: Path = ROOT / "examples", runs: int = 25) -> None:
    scenario = load_scenario(ROOT / "scenarios" / "base.yaml")
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp) / "logs"
        for name, strategy in PLAYERS.items():
            for seed in range(1, runs + 1):
                play(scenario, name, strategy, seed, logs)
        html, _ = build_report(load_runs(logs), Path(tmp) / "report")
        story = next(p for p in sorted(logs.glob("comfort-first*.jsonl")) if load_runs(p)[0].summary.category == "golden_cage")
        # the logs are not kept here: only the one run that is also an example stays linked
        page = html.read_text(encoding="utf-8").replace(f"<a href='../logs/{story.name}'>", "<a href='run-report.html'>")
        page = re.sub(r"<a href='\.\./logs/[^']*'>(.*?)</a>", "", page)
        (out / "batch-report.html").write_text(page, encoding="utf-8")
        build_run_report(load_runs(story)[0], out / "run-report.html")
    print(f"Wrote batch-report.html and run-report.html to {out}")


if __name__ == "__main__":
    main(*(Path(a) for a in sys.argv[1:2]))
