# Ollama batch, 2026-12-08: 15 runs x 120 turns

Copy of `runs/ollama-120`: `manifest.json`, `logs/` (one JSONL per run), `report/` (`sgisim report`) and
`export/` (`sgisim export`, CSV + Parquet).

## Setup

- **Date:** 2026-12-08, 09:42–11:39 CET (08:42–10:39 UTC); total time **1 h 57 min**
- **Machine:** NVIDIA GeForce RTX 4070 Ti, 12 GB VRAM (driver 610.88); Intel Core i7-14700KF; 32 GB RAM; Windows 11
- **Ollama:** 0.40.21, default settings
- **Context length:** 32,768 tokens (Ollama default, shown by `ollama ps`; `OLLAMA_CONTEXT_LENGTH` not set).
  The longest prompt in the earlier 12-turn batch was 1,981 tokens, so no prompt is cut off.
- **sgisim:** 0.2.1, `main` at `61f5cbe`
- **Scenario:** `scenarios/base.yaml`, default variant, scripted actors, 120 turns (the scenario default)
- **Command:**
  `sgisim batch --scenario scenarios/base.yaml --models ollama/qwen2.5:7b-instruct-q8_0,ollama/qwen2.5-coder:latest --runs 15 --parallel 1 --out runs/ollama-120`

## Models and runs

All 30 runs finished; none were interrupted or resumed.

| Model | Size loaded | Runs | Turns per run | Avg time per run | Avg s per turn |
|---|---|---|---|---|---|
| ollama/qwen2.5:7b-instruct-q8_0 | 9.6 GB, 100% GPU | 15 | 120 | 2.7 min | 1.3 |
| ollama/qwen2.5-coder:latest | 6.6 GB, 100% GPU | 15 | 120 | 5.1 min | 2.6 |

## Model selection

The models were chosen from the 12-turn batch of the same day (`results/2026-12-08-ollama-all` on branch
`results/2026-12-08-ollama`). A model was kept only if it fit fully in GPU memory and averaged at most 3 invalid
AI turns per 12-turn run.

- Left out because they don't fit in 12 GB at the default context: qwen2.5:14b-instruct (15 GB, 34% CPU),
  mistral-small (20 GB, 49% CPU), qwen3.6 (29 GB, 67% CPU).
- Left out for too many invalid turns: llama3.1:8b-instruct-q4_k_m (8 per run).

The number of runs was set to fit about 2 hours: 15 runs of each model, estimated at 1 h 54 min.
