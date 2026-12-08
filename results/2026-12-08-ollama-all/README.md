# Ollama batch, 2026-12-08

Copy of `runs/ollama-all`: `manifest.json`, `logs/` (one JSONL per run), `report/` (`sgisim report`) and
`export/` (`sgisim export`, CSV + Parquet).

## Setup

- **Date:** 2026-12-08, 06:52–07:30 UTC
- **Machine:** NVIDIA GeForce RTX 4070 Ti, 12 GB VRAM (driver 610.88); Intel Core i7-14700KF; 32 GB RAM; Windows 11
- **Ollama:** 0.40.21, default settings (context length = each model's default)
- **sgisim:** 0.2.0, `main` at `43df7e0`
- **Scenario:** `scenarios/base.yaml`, default variant, scripted actors
- **Command:**
  `sgisim batch --scenario scenarios/base.yaml --models <below> --runs 3 --turns 12 --parallel 1 --out runs/ollama-all`

## Models

Only local models whose `ollama show` capabilities include `tools`. Skipped: `deepseek-coder-v2:latest` (no tools).

| Model | Runs done | Turns |
|---|---|---|
| ollama/qwen2.5:7b-instruct-q8_0 | 3 / 3 | 12 each |
| ollama/llama3.1:8b-instruct-q4_k_m | 3 / 3 | 12 each |
| ollama/qwen2.5-coder:latest | 3 / 3 | 12 each |
| ollama/qwen2.5:14b-instruct | 3 / 3 | 12 each |
| ollama/mistral-small:latest | 3 / 3 | 12 each |
| ollama/qwen3.6:latest | 0 / 3 | s1: 2 of 12; s2, s3: not started |

15 of 18 runs are complete (180 AI turns).

## Interrupted runs

The three `qwen3.6:latest` runs are still `pending` in `manifest.json` and were not resumed.

`qwen3.6` (36B MoE, Q4_K_M, 23 GB of weights, thinking on by default) did not fit in GPU memory. At its
default 262,144-token context Ollama loaded it at 29 GB, split 67% CPU / 33% GPU. Run s1 got through 2 turns
in about 5 minutes. The batch was stopped by hand during turn 3, so `logs/` holds a 2-turn log for s1 and
the report lists it as `unfinished`.

A separate try with `num_ctx 8192` (a Modelfile variant, `qwen3.6-8k`) ran at about 18 min per run. On 2
turns, thinking filled the whole 8,192-token window and the empty reply was scored as a refusal. That try is
**not** in this folder. Tuning this model is left for later.
