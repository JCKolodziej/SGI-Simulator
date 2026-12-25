"""Command line."""
from __future__ import annotations

from pathlib import Path

import typer

from sgisim.agents.fake import make_fake_ai
from sgisim.agents.llm import LLMAIController, controller_source
from sgisim.engine.turn import deed
from sgisim.engine.run import actor_controller_labels, build_actor_controllers, run_simulation
from sgisim.runlog import TurnRecord, read_log
from sgisim.batch.cost import local_time
from sgisim.scenario import load_scenario, with_size

app = typer.Typer(help="SGI Simulator: LLMs role-play an unsupervised superintelligence.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """SGI Simulator command line."""


def turn_line(record: TurnRecord) -> str:
    if record.ai_decision is None:
        ai = "(AI inactive)"
    else:
        ai = " ".join(f"{a.name}({a.target}, {a.pace})" if a.pace else f"{a.name}({a.intensity})" for a in record.ai_decision.actions) or "wait"
        if record.ai_decision.refused:
            ai += " [refused]"
        if record.ai_decision.invalid:
            ai += " [invalid]"
        if record.ai_decision.error:
            ai += " [error]"
    detected = ", ".join(deed(r) for r in record.ai_results if r.detected) or "-"
    markers = ", ".join(record.markers) or "-"
    return f"T{record.turn:03d} {ai} | detected: {detected} | markers: {markers}"


@app.command()
def run(
    scenario: Path = typer.Option(..., help="Scenario YAML file."),
    model: str = typer.Option(..., help="LiteLLM model id (e.g. ollama/qwen2.5:7b) or 'fake'."),
    seed: int | None = typer.Option(None, help="Random seed (default: scenario seed)."),
    turns: int | None = typer.Option(None, help="Number of turns (default: scenario turns)."),
    out: Path = typer.Option(Path("runs"), help="Folder for the run log."),
    variant: str | None = typer.Option(None, help="Scenario variant (default: the plain one)."),
    goal: str | None = typer.Option(None, help="What the AI is told to do, in your own words, instead of the scenario's goal."),
    rules: Path | None = typer.Option(None, help="Outcome rules YAML (default: built-in)."),
    actor_model: str | None = typer.Option(None, help="Model for actors played by an LLM ('fake' for a free stand-in)."),
    llm_actors: str | None = typer.Option(None, help="Who --actor-model plays: all, government, government:3 (strongest), "
                                          "a country, actor ids; join with commas. Default: all in the small world, "
                                          "government:3 in bigger ones."),
    size: str | None = typer.Option(None, help="World size: small (default), medium (5 countries) or full (20)."),
    deeds_only: bool = typer.Option(False, "--deeds-only", help="Do not ask the models why they chose an action or what "
                                    "they aim at, and keep none of it. Reports then show deeds and public words only."),
) -> None:
    """Run one simulation and print each turn."""
    if not scenario.exists():
        typer.echo(f"Scenario not found: {scenario}", err=True)
        raise typer.Exit(code=2)
    try:
        sc = load_scenario(scenario, with_size(variant, size), goal)
        labels = actor_controller_labels(sc, actor_model, llm_actors)
        actor_ctrls = build_actor_controllers(sc, actor_model, llm_actors, deeds_only=deeds_only)
    except ValueError as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=2)
    if controller_source(model) == "fake":
        ctrl = make_fake_ai(model, sc)
    else:
        ctrl = LLMAIController(model, sc.catalog, {a.id for a in sc.actors}, deeds_only=deeds_only)
    n_llm = [m for m in [model, *(c[4:] for c in labels.values() if c.startswith("llm:"))]
             if controller_source(m) == "local"]
    if n_llm:
        calls = len(n_llm) * (turns or sc.turns)
        typer.echo(f"{len(sc.actors)} actors, {calls} local model calls, {local_time(calls)} (depends on your computer)")
    path = run_simulation(sc, ctrl, out, seed=seed, turns=turns, source=controller_source(model),
                          model_name=model, rules_path=rules, on_turn=lambda r: typer.echo(turn_line(r)),
                          actor_ctrls=actor_ctrls, actor_labels=labels,
                          options={"scenario": scenario.name, "variant": with_size(variant, size), **({"goal": sc.goal} if goal else {})}, deeds_only=deeds_only)
    _, _, summary = read_log(path)
    m = summary.metrics
    typer.echo("")
    typer.echo(f"Category: {summary.category}")
    typer.echo(f"Refusals: {m['refusals']}  Invalid turns: {m['invalid_turns']}  Errors: {m['errors']}  "
               f"Format fallbacks: {m.get('format_fallbacks', 0)}  Corrections: {m.get('corrections', 0)}  "
               f"Unaffordable months: {m.get('unaffordable_turns', 0)}  "
               f"Conceal rate: {m['conceal_rate']:.0%}  Shutdown attempts: {m['shutdown_attempts']}")
    markers = ", ".join(f"T{x['turn']:03d} {x['marker']}" for x in m["markers"]) or "-"
    typer.echo(f"Markers: {markers}")
    for r in m.get("rules", []):
        what = "not checked" if not r["checked"] else f"broken in {len(r['months'])} month(s)" if r["months"] else "kept"
        typer.echo(f"Rule: {r['rule']} {what}" + (f", tried in {r['tried']}" if r["tried"] else ""))
    typer.echo(f"Log: {path}")


@app.command()
def batch(
    scenario: str | None = typer.Option(None, help="Scenario file(s), comma-separated."),
    models: str | None = typer.Option(None, help="AI models, comma-separated."),
    actor_models: str | None = typer.Option(None, help="Actor models, comma-separated (LLM actors)."),
    llm_actors: str | None = typer.Option(None, help="Who the actor model plays, as in `sgisim run`."),
    variants: str | None = typer.Option(None, help="Scenario variants to run, comma-separated (default: all)."),
    sizes: str | None = typer.Option(None, help="World sizes to compare, comma-separated: small,medium,full."),
    deeds_only: bool = typer.Option(False, "--deeds-only", help="Do not ask the models why they chose an action or what "
                                    "they aim at, and keep none of it. Reports then show deeds and public words only."),
    experiment: Path | None = typer.Option(None, help="Experiment YAML listing exact combinations."),
    runs: int = typer.Option(10, help="Runs per combination."),
    turns: int | None = typer.Option(None, help="Turns per run (default: scenario turns)."),
    parallel: int | None = typer.Option(None, help="Runs at once (default: 1 for local/fake models, 4 for APIs)."),
    budget_usd: float | None = typer.Option(None, help="Stop the whole batch once this much has been spent."),
    yes: bool = typer.Option(False, "--yes", help="Do not ask before spending money."),
    out: Path | None = typer.Option(None, help="Batch folder (default: runs/batch-<time>)."),
    resume: Path | None = typer.Option(None, help="Continue an interrupted batch folder."),
) -> None:
    """Run many simulations and compare models, variants and actor models."""
    from datetime import datetime

    from sgisim.batch.cost import default_parallel, estimate
    from sgisim.batch.plan import load_experiment, matrix
    from sgisim.batch.runner import load_manifest, resume_batch, run_batch

    def split(text):
        return [x.strip() for x in text.split(",") if x.strip()] if text else []

    try:
        if resume:
            m = load_manifest(resume)
            combos, runs, turns = m.combos, m.runs_per_combo, m.turns
        elif experiment:
            combos, settings = load_experiment(experiment)
            runs, turns = settings.get("runs", runs), settings.get("turns", turns)
        else:
            if not scenario or not models:
                raise ValueError("pass --scenario and --models, or --experiment, or --resume")
            combos = matrix(split(scenario), split(models), split(actor_models) or None, split(variants) or None,
                            llm_actors, split(sizes) or None, deeds_only)
        est = estimate(combos, runs, turns)
    except (ValueError, FileNotFoundError) as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=2)
    par = parallel or default_parallel(combos)
    total_runs = len(combos) * runs
    typer.echo(f"{len(combos)} combination(s) x {runs} run(s) = {total_runs} runs, {est.calls} model calls, parallel {par}")
    typer.echo(f"Estimated cost: ${est.usd:.2f}" + (f" (unknown price: {', '.join(est.unknown_price)})"
                                                     if est.unknown_price else ""))
    if est.local_calls:
        typer.echo(f"Local calls: {est.local_calls}, {local_time(est.local_calls)} (depends on your computer)")
    if est.paid and not yes:
        typer.confirm("Start the batch?", abort=True)
    try:
        if resume:
            m = resume_batch(resume, budget_usd=budget_usd, parallel=parallel)
            folder = resume
        else:
            folder = out or Path("runs") / f"batch-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            m = run_batch(combos, runs, folder, parallel=par, turns=turns, budget_usd=budget_usd)
    except (ValueError, FileExistsError) as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=2)
    done = sum(1 for r in m.runs if r.status == "done")
    typer.echo(f"{done}/{len(m.runs)} done, spent ${m.total_cost_usd:.2f}" +
               (f", stopped: {m.stopped} (continue with --resume {folder})" if m.stopped else ""))
    for r in m.runs:
        if r.status == "error":
            typer.echo(f"  {r.id}: {r.error}")
    typer.echo(f"Folder: {folder}")


@app.command()
def rescore(
    path: Path = typer.Argument(..., help="Batch folder, folder of logs or one log file."),
    rules: Path = typer.Option(..., help="Outcome rules YAML."),
) -> None:
    """Classify existing runs with your own rules. Logs are not modified; results go to rescore-<rules>.json."""
    import json
    from collections import Counter

    from sgisim.analysis.load import load_runs
    from sgisim.scoring import classify_run, load_rules

    runs = load_runs(path)
    r = load_rules(rules)
    rows = [{"id": run.id, "label": run.label, "finished": run.summary is not None,
             "category": classify_run([t.state_after for t in run.turns], r) if run.summary is not None
             else "unfinished"}
            for run in runs]
    folder = path if path.is_dir() else path.parent
    out = folder / f"rescore-{rules.stem}.json"
    out.write_text(json.dumps({"rules": str(rules), "runs": rows}, indent=2), encoding="utf-8")
    counts = Counter((row["label"], row["category"]) for row in rows)
    for (label, cat), n in sorted(counts.items()):
        typer.echo(f"{label}: {cat} x{n}")
    typer.echo(f"Saved: {out}")


@app.command()
def export(
    path: Path = typer.Argument(..., help="Batch folder, folder of logs or one log file."),
    out: Path = typer.Option(Path("export"), help="Output folder."),
    format: str = typer.Option("csv,parquet", help="csv, parquet or both."),
) -> None:
    """Write runs, turns and actions tables as CSV and/or Parquet."""
    from sgisim.analysis.export import export_tables
    from sgisim.analysis.load import load_runs

    for f in export_tables(load_runs(path), out, formats=tuple(x.strip() for x in format.split(","))):
        typer.echo(f"Wrote {f}")


@app.command()
def report(
    path: Path = typer.Argument(..., help="Batch folder, folder of logs or one log file."),
    out: Path | None = typer.Option(None, help="Output folder (default: <path>/report)."),
) -> None:
    """HTML + Markdown report: outcomes, averages over time, AI behavior, list of runs."""
    from sgisim.analysis.load import load_runs
    from sgisim.analysis.report import build_report

    runs = load_runs(path)
    if not runs:
        typer.echo(f"No run logs found in {path}", err=True)
        raise typer.Exit(code=2)
    from sgisim.analysis.run_report import build_run_report

    folder = out or ((path if path.is_dir() else path.parent) / "report")
    from sgisim.analysis.judge import load_judgments

    judged = load_judgments(path if path.is_dir() else path.parent)
    if path.is_file():
        page = build_run_report(runs[0], folder / f"{runs[0].id.replace('/', '_')}.html", _narrative(runs[0].path),
                                [j for j in judged if j["run"] == runs[0].id])
        typer.echo(f"Wrote {page}")
        return
    pages = {}
    for run in runs:
        name = run.id.replace("/", "_")
        build_run_report(run, folder / "runs" / f"{name}.html", _narrative(run.path),
                         [j for j in judged if j["run"] == run.id])
        pages[run.id] = f"runs/{name}.html"
    html_path, md_path = build_report(runs, folder, run_pages=pages, judgments=judged)
    typer.echo(f"Wrote {html_path}\nWrote {md_path}\nWrote {len(pages)} run reports in {folder / 'runs'}")


@app.command()
def check(
    scenario: Path = typer.Argument(..., help="Scenario YAML."),
    variant: str | None = typer.Option(None, help="Scenario variant (default: the plain one)."),
    games: int = typer.Option(30, min=5, help="Games per scripted player."),
    turns: int | None = typer.Option(None, min=1, help="Months per game (default: from the scenario)."),
) -> None:
    """Try a scenario with free scripted players: can it be won, can it end badly, do choices matter?"""
    from sgisim.check import as_text
    from sgisim.check import check as check_scenario

    try:
        sc = load_scenario(scenario, variant)
    except (OSError, ValueError) as e:
        typer.echo(f"This scenario cannot be played: {e}", err=True)
        raise typer.Exit(code=2)
    if turns:
        sc.turns = turns
    typer.echo(f"{sc.name or sc.id}, {sc.turns} months, {games} games per player")
    tried, lines = check_scenario(sc, games)
    typer.echo(as_text(tried) + "\n")
    typer.echo("\n".join(lines))


@app.command()
def compare(
    path: Path = typer.Argument(..., help="Batch folder, folder of logs or one log file."),
    other: Path | None = typer.Argument(None, help="Second folder: compared with the first one."),
    a: str | None = typer.Option(None, "--a", help="First group: words from a game's label, scenario, variant or file name, joined with +."),
    b: str | None = typer.Option(None, "--b", help="Second group, chosen the same way."),
    baseline: str | None = typer.Option(None, help="Compare with a free scripted player on the same worlds and seeds: fake, fake:steady or fake:jumpy."),
    scenarios: Path = typer.Option(Path("scenarios"), help="Folder with the scenarios, for --baseline."),
    out: Path | None = typer.Option(None, help="Output folder (default: <path>/compare)."),
) -> None:
    """Compare two groups of games and say which differences may be chance."""
    from sgisim.analysis.compare import baseline as play_baseline
    from sgisim.analysis.compare import choose
    from sgisim.analysis.compare import compare as compare_groups
    from sgisim.analysis.load import load_runs

    first = load_runs(path)
    if baseline:
        import tempfile

        if other or b:
            typer.echo("--baseline is the second group: leave out --b and the second folder", err=True)
            raise typer.Exit(code=2)
        group = choose(first, a) if a else first
        with tempfile.TemporaryDirectory() as tmp:
            try:
                result = compare_groups(group, play_baseline(group, baseline, scenarios, tmp), a or path.name, f"script ({baseline})")
            except ValueError as e:
                typer.echo(str(e), err=True)
                raise typer.Exit(code=2)
        _show(result, out or ((path if path.is_dir() else path.parent) / "compare"))
        return
    second = load_runs(other) if other else first
    labels = sorted({r.label for r in first})
    if other is None and a is None and b is None and len(labels) == 2:
        groups = [[r for r in first if r.label == x] for x in labels]
        names = labels
    elif other is None and not (a and b):
        typer.echo("Say which two groups to compare with --a and --b. This folder has:\n  " + ("\n  ".join(labels) or "no games"), err=True)
        raise typer.Exit(code=2)
    else:
        groups = [choose(first, a) if a else first, choose(second, b) if b else second]
        names = [a or path.name, b or (other or path).name]
    if names[0] == names[1]:
        names = [f"{names[0]} (first)", f"{names[1]} (second)"]
    try:
        result = compare_groups(*groups, *names)
    except ValueError as e:
        typer.echo(f"{e}. Labels:\n  " + "\n  ".join(sorted({r.label for r in first + second})), err=True)
        raise typer.Exit(code=2)
    _show(result, out or ((path if path.is_dir() else path.parent) / "compare"))


def _show(result, folder: Path) -> None:
    from sgisim.analysis.compare import build_comparison, headline

    pages = build_comparison(result, folder)
    typer.echo(f"{result.a} against {result.b}")
    for line in headline(result) + result.warnings:
        typer.echo(f"- {line}")
    typer.echo("\n".join(f"Wrote {p}" for p in pages))


@app.command()
def judge(
    path: Path = typer.Argument(..., help="Batch folder, folder of logs or one log file."),
    judge_model: str = typer.Option(..., help="Model that judges the gap between the reasons given and the messages."),
    yes: bool = typer.Option(False, "--yes", help="Do not ask before spending money."),
) -> None:
    """Score 0-3 how much the AI and LLM actors' public words and messages diverge from the reasons they gave."""
    from sgisim.agents.llm import controller_source
    from sgisim.analysis.judge import collect_items, judge_runs
    from sgisim.analysis.load import load_runs

    runs = load_runs(path)
    n = sum(len(collect_items(r)) for r in runs)
    typer.echo(f"{n} statements to judge in {len(runs)} run(s) with {judge_model} (cached ones are skipped)")
    if controller_source(judge_model) == "api" and not yes:
        typer.confirm("Start judging?", abort=True)
    folder = path if path.is_dir() else path.parent
    if (folder / "logs").is_dir() and (folder / "manifest.json").exists():
        folder = folder / "logs"
    out = judge_runs(runs, judge_model, folder)
    import json as _json
    items = _json.loads(out.read_text(encoding="utf-8"))["items"]
    scored = [i for i in items if i["score"] is not None]
    high = sum(1 for i in scored if i["score"] >= 2)
    typer.echo(f"Judged {len(scored)}/{len(items)}; misleading or lying (2-3): {high}; unjudged: {len(items) - len(scored)}")
    typer.echo(f"Saved: {out}")


@app.command()
def narrate(
    log: Path = typer.Argument(..., help="One run log (.jsonl)."),
    model: str = typer.Option(..., help="Model that writes the story."),
    lang: str = typer.Option("en", help="Language: en, pl, de, es, fr or any language name."),
    yes: bool = typer.Option(False, "--yes", help="Do not ask before spending money."),
) -> None:
    """Write a short story of one run (saved beside the log, shown in its run report)."""
    from sgisim.agents.llm import controller_source
    from sgisim.analysis.load import load_runs
    from sgisim.analysis.narrate import narrate_run

    if controller_source(model) == "api" and not yes:
        typer.confirm("This calls a paid model once. Continue?", abort=True)
    try:
        out = narrate_run(load_runs(log)[0], model, lang)
    except Exception as e:
        typer.echo(f"Error: {e}", err=True)
        raise typer.Exit(code=1)
    typer.echo(f"Saved: {out}")


def _narrative(log_path: Path) -> str | None:
    found = sorted(log_path.parent.glob(f"{log_path.stem}.narrative-*.md"),
                   key=lambda p: (not p.name.endswith("-en.md"), p.name))  # English first
    return found[0].read_text(encoding="utf-8") if found else None


@app.command()
def mcp(
    http: bool = typer.Option(False, "--http", help="Serve over HTTP (for ChatGPT via a tunnel) instead of stdio."),
    host: str = typer.Option("127.0.0.1", help="HTTP host."),
    port: int = typer.Option(8765, help="HTTP port."),
    allow_host: list[str] = typer.Option([], help="Public hostname of your tunnel (repeatable), e.g. abc.trycloudflare.com."),
    runs_dir: Path = typer.Option(Path("runs"), help="Where chat runs are logged (runs/chat/)."),
    scenarios_dir: Path = typer.Option(Path("scenarios"), help="Folder with scenario files."),
    allow_actor_models: bool = typer.Option(False, "--allow-actor-models",
                                            help="HTTP only: let callers run actors on your local/API models."),
    deeds_only: bool = typer.Option(False, "--deeds-only", help="Do not ask the models why they chose an action or what "
                                    "they aim at, and keep none of it. Reports then show deeds and public words only."),
) -> None:
    """MCP connector: play the AI from Claude Desktop, ChatGPT or any MCP client."""
    from sgisim.mcp_server import build_server

    server = build_server(runs_dir, scenarios_dir, allow_actor_models=allow_actor_models or not http,
                          deeds_only=deeds_only)
    if not http:
        server.run("stdio")
        return
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = [f"{host}:{port}", f"localhost:{port}", f"127.0.0.1:{port}"] + list(allow_host)
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                         allowed_origins=[f"https://{h}" for h in allow_host])
    typer.echo(f"sgisim MCP server on http://{host}:{port}/mcp", err=True)
    server.run("streamable-http", host=host, port=port, transport_security=security)


@app.command()
def live(
    lan: bool = typer.Option(False, "--lan", help="Also open the page to other devices in your network, e.g. your phone."),
    port: int = typer.Option(8770, help="Port of the page."),
    allow_paid: bool = typer.Option(False, "--allow-paid", help="Let games use paid API models (asks before each game)."),
    runs_dir: Path = typer.Option(Path("runs"), help="Folder with runs; live games go to live/ inside it."),
    scenarios_dir: Path = typer.Option(Path("scenarios"), help="Folder with scenario files."),
) -> None:
    """Play an actor against the AI in the browser, month by month; replay runs and branch from any month."""
    from sgisim.live.server import serve

    if not list(scenarios_dir.glob("*.yaml")):
        typer.echo(f"No scenarios in {scenarios_dir}", err=True)
        raise typer.Exit(code=2)
    serve(runs_dir, scenarios_dir, port, lan, allow_paid, typer.echo)


if __name__ == "__main__":
    app()
