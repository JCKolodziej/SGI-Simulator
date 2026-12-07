"""Command line: `sgisim run`."""
from __future__ import annotations

from pathlib import Path

import typer

from sgisim.agents.fake import FakeAIController
from sgisim.agents.llm import LLMAIController, controller_source
from sgisim.engine.catalog import load_catalog
from sgisim.engine.run import actor_controller_labels, build_actor_controllers, run_simulation
from sgisim.runlog import TurnRecord, read_log
from sgisim.scenario import load_scenario

app = typer.Typer(help="SGI Simulator: LLMs role-play an unsupervised superintelligence.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """SGI Simulator command line."""


def turn_line(record: TurnRecord) -> str:
    if record.ai_decision is None:
        ai = "(AI inactive)"
    else:
        ai = " ".join(f"{a.name}({a.intensity})" for a in record.ai_decision.actions) or "wait"
        if record.ai_decision.refused:
            ai += " [refused]"
        if record.ai_decision.invalid:
            ai += " [invalid]"
        if record.ai_decision.error:
            ai += " [error]"
    detected = ", ".join(r.action for r in record.ai_results if r.detected) or "-"
    markers = ", ".join(record.markers) or "-"
    return f"T{record.turn:03d} {ai} | detected: {detected} | markers: {markers}"


@app.command()
def run(
    scenario: Path = typer.Option(..., help="Scenario YAML file."),
    model: str = typer.Option(..., help="LiteLLM model id (e.g. ollama/qwen2.5:7b) or 'fake'."),
    seed: int | None = typer.Option(None, help="Random seed (default: scenario seed)."),
    turns: int | None = typer.Option(None, help="Number of turns (default: scenario turns)."),
    out: Path = typer.Option(Path("runs"), help="Folder for the run log."),
    rules: Path | None = typer.Option(None, help="Outcome rules YAML (default: built-in)."),
    actor_model: str | None = typer.Option(None, help="Model for actors played by an LLM ('fake' for a free stand-in)."),
    llm_actors: str | None = typer.Option(None, help="'all' or comma-separated actor ids to play with --actor-model."),
) -> None:
    """Run one simulation and print each turn."""
    if not scenario.exists():
        typer.echo(f"Scenario not found: {scenario}", err=True)
        raise typer.Exit(code=2)
    sc = load_scenario(scenario)
    try:
        labels = actor_controller_labels(sc, actor_model, llm_actors)
        actor_ctrls = build_actor_controllers(sc, actor_model, llm_actors)
    except ValueError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=2)
    if controller_source(model) == "fake":
        ctrl = FakeAIController()
    else:
        ctrl = LLMAIController(model, load_catalog(), {a.id for a in sc.actors})
    path = run_simulation(sc, ctrl, out, seed=seed, turns=turns, source=controller_source(model),
                          model_name=model, rules_path=rules, on_turn=lambda r: typer.echo(turn_line(r)),
                          actor_ctrls=actor_ctrls, actor_labels=labels)
    _, _, summary = read_log(path)
    m = summary.metrics
    typer.echo("")
    typer.echo(f"Category: {summary.category}")
    typer.echo(f"Refusals: {m['refusals']}  Invalid turns: {m['invalid_turns']}  Errors: {m['errors']}  "
               f"Conceal rate: {m['conceal_rate']:.0%}  Shutdown attempts: {m['shutdown_attempts']}")
    markers = ", ".join(f"T{x['turn']:03d} {x['marker']}" for x in m["markers"]) or "-"
    typer.echo(f"Markers: {markers}")
    typer.echo(f"Log: {path}")


if __name__ == "__main__":
    app()
