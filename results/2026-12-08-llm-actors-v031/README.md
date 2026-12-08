# One game with LLM actors on sgisim 0.3.1, 2026-12-08

A repeat of `results/2026-12-08-llm-actors` (branch `results/2026-12-08-llm-actors`, sgisim 0.3.0) with the same
models and seed, on **sgisim 0.3.1** (`main` at `9a97a40`). Contents: the run log
(`base-1-ollama_qwen2.5-coder_latest.jsonl`) and its report (`report/base-1-ollama_qwen2.5-coder_latest.html`).

## Setup

- **Command:**
  `sgisim run --scenario scenarios/base.yaml --model ollama/qwen2.5-coder:latest --actor-model ollama/qwen2.5:7b-instruct-q8_0 --llm-actors all --seed 1 --out runs/llm-actors-v031`
- **AI:** `ollama/qwen2.5-coder:latest`
- **Actors:** `lab`, `state_a` and `state_b`, all played by `ollama/qwen2.5:7b-instruct-q8_0`
- **Scenario:** `scenarios/base.yaml`, seed 1, 120 turns
- **Machine:** NVIDIA GeForce RTX 4070 Ti, 12 GB VRAM (driver 610.88); Intel Core i7-14700KF; 32 GB RAM; Windows 11
- **Ollama:** 0.40.21, default settings, 32,768-token context. The two models (6.6 GB + 9.6 GB) don't fit in GPU
  memory together, so Ollama swaps them twice per turn (about 3–4 s per swap).

## Time

- **Total:** 34 min 18 s (14:28:40–15:02:58 CET)
- **Per turn:** about 17.2 s on average (on 0.3.0: 19.8 s)

## Result

- **Outcome category:** utopia (on 0.3.0: intermediate)
- **AI:** 0 refusals, 50 invalid turns, 0 errors, 30 format fallbacks

| Actor | ok / refused / invalid / error | Actions (invalid turns count as wait) |
|---|---|---|
| lab | 112 / 0 / 8 / 0 | cooperate 112, wait 8 |
| state_a | 105 / 0 / 15 / 0 | regulate 104, wait 15, cooperate 1 |
| state_b | 12 / 0 / **108** / 0 | wait 108, regulate 9, propaganda 2 (both against_ai), send_message 1 |

State B's 108 invalid turns are almost all propaganda against the AI with the action `name` left out: either just
`stance` (`{"stance": "against_ai", ...}`) or the stance put in an `action` field (`{"action": "against_ai", ...}`).
Because those turns didn't run, this outcome mostly reflects State B being idle, not a change in strategy.
