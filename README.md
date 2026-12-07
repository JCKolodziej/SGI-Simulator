# SGI Simulator (`sgisim`)

A sandbox world where different LLMs role-play an unsupervised superintelligence.
Humans set the goal and starting conditions before release; after that the AI acts on its own,
a rule-based engine computes the consequences, and actors (governments, labs, markets, the public)
react according to their own interests.

Run it once to read a month-by-month story, or run it hundreds of times to see the distribution of
outcomes per model: doom, utopia, "golden cage", or something in between.

> **Disclaimer:** LLMs role-play a superintelligence; results show how a model imagines and acts out
> that role, not a forecast.

## Status

Planning. First release: **v0.1 "First run"** — see
[`docs/superpowers/plans/2026-12-05-sgisim-v0.1.md`](docs/superpowers/plans/2026-12-05-sgisim-v0.1.md).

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
