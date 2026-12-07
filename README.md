# SGI Simulator (`sgisim`)

A sandbox world where different LLMs role-play an unsupervised superintelligence.
Humans set the goal and starting conditions before release; after that the AI acts on its own,
a rule-based engine computes the consequences, and actors (governments, labs, markets, the public)
react according to their own interests.

Run it once to read a month-by-month story, or run it hundreds of times to see the distribution of
outcomes per model: doom, utopia, "golden cage", or something in between.

> **Disclaimer:** LLMs role-play a superintelligence; results show how a model imagines and acts out
> that role, not a forecast.

## Quick start

```bash
pip install -e ".[dev]"

# free, deterministic smoke run (no model needed)
sgisim run --scenario scenarios/base.yaml --model fake --turns 12

# a local model through Ollama (the model must support tool calling)
sgisim run --scenario scenarios/base.yaml --model ollama/<model> --turns 12

# any API model LiteLLM supports, with your own key in the environment
sgisim run --scenario scenarios/base.yaml --model anthropic/<model>
```

Each run prints one line per month and ends with an outcome category
(`doom`, `utopia`, `golden_cage`, `intermediate`) and behavior metrics
(refusals, invalid turns, conceal rate, shutdown attempts, markers).

## How it works

- **World state** — a handful of numbers (wellbeing, unemployment, survival, autonomy, stability,
  trust, unrest) plus the AI's own resources (compute, money, influence, spread, capability, visibility).
  Only the engine changes them, using rules in `src/sgisim/data/*.yaml`. The LLM never computes numbers.
- **The AI** picks 1–3 actions per month through a single `act` tool (research, earn, replicate,
  help humans, conceal, seize control…), each with private reasoning and a public message.
- **Actors** (a lab, two states) see only what was detected and react. In v0.1 they are scripted.
- **Rivalry** — when the AI helps one state (`negotiate`, `assist`) its resources grow. If State A pulls
  20+ ahead of State B, B tries to steal a copy of the AI (80% chance, reduced by the AI's `secure`
  investments; 6-month pause between attempts). A stolen copy raises the AI's spread, which makes
  shutting it down harder. The AI may notice the attempt, depending on its capability.
- **No early end** — shutdown or takeover are markers; the world plays on to the horizon.
- **Full log** — every turn is a JSONL line with the state before/after and the cause of every change.
  Runs with the same seed and the same model answers are identical.
- **Your own verdict** — outcome categories come from a rules file (`--rules my_rules.yaml`).

## Status

v0.1 "First run" — plan:
[`docs/superpowers/plans/2026-12-05-sgisim-v0.1.md`](docs/superpowers/plans/2026-12-05-sgisim-v0.1.md).
Numbers in the data files are a first guess, to be calibrated.

## Roadmap

| Version | What it shows |
|---|---|
| v0.1 First run | One AI plays 10 years in a small world with scripted actors; full JSONL log |
| v0.2 LLM actors & statistics | Batch runs, outcome distribution per model, MCP connector (play from a chat, no API key) |
| v0.3 Reports | Month-by-month run report, variable explorer, behavior metrics |
| v0.4 Live | Step through a run and take over any actor yourself |
| v0.5 Scale | From 5 actors to several per country; configurable horizon |
| v1.0 Strategic world | Regions, resources, occupational groups, unemployment, riots, migration |
| v1.x Benchmark | Frozen scenarios, reproducible runs, leaderboard |
| v2.0 Real-world start | A "master" script updates the starting state from current news |

## License

TBD
