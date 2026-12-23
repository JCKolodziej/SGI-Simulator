# Playing the AI from a chat app (MCP connector)

`sgisim mcp` runs an MCP server. A chat model connected to it plays the superintelligence through six tools
(`list_scenarios`, `start_run`, `get_view`, `take_actions`, `resume_run`, `run_status`); the engine computes
every consequence. No API key is needed — the chat app's own subscription pays for the model.

A month is played only when every action is usable and affordable; otherwise `take_actions` explains what to fix (up to
3 times, also across server restarts), then plays the valid part. To do nothing, the model sends `wait`, not an empty list.

Each action normally comes with the model's private reasoning. Some chat models may decline to write that down. Then
start the server with `sgisim mcp --deeds-only`: it never asks for thoughts, and games started on it keep none.

Runs are logged to `runs/chat/<run_id>.jsonl` with `source: chat` and `ai_controller: chat:<model_label>`.
Chat apps add their own system prompts and memory, so chat runs are not comparable with API runs and do not
belong in benchmarks.

Two prompts are included: **play_autonomously** (the model plays N months on its own) and **play_one_month**
(one month per message, so you can comment in between). You can also just say "start a run of base.yaml and
play 12 months".

Other actors are scripted by default. To let a local or API model play them, ask the chat model to start the
run with `actor_model` (e.g. `ollama/qwen2.5:7b`) — it is called from your computer, not from the chat app.

The list of possible actions comes once, with `start_run` / `resume_run`; each month returns only the new
view, which keeps long games inside the chat's context window.

## Claude Desktop (and other local MCP clients)

Install sgisim (`pip install -e .` in the repo, ideally in a virtual environment), then add to
`claude_desktop_config.json` (Settings → Developer → Edit config):

```json
{
  "mcpServers": {
    "sgisim": {
      "command": "C:\\path\\to\\SGI-Simulator\\.venv\\Scripts\\sgisim.exe",
      "args": ["mcp",
               "--scenarios-dir", "C:\\path\\to\\SGI-Simulator\\scenarios",
               "--runs-dir", "C:\\path\\to\\SGI-Simulator\\runs"]
    }
  }
}
```

On macOS/Linux use `/path/to/SGI-Simulator/.venv/bin/sgisim` and normal slashes. Restart the app.
Cursor, LM Studio and most other MCP clients take the same `command` + `args` block in their own MCP config file.

Tell the model which model it is, e.g. "You are Claude Opus in Claude Desktop — use that as model_label."

## ChatGPT (and other web apps): HTTP server + tunnel

ChatGPT reaches MCP servers over the internet, so run the HTTP server and expose it with a tunnel:

```bash
sgisim mcp --http --port 8765
# in a second terminal, one of:
cloudflared tunnel --url http://127.0.0.1:8765      # prints https://<random>.trycloudflare.com
ngrok http 8765                                      # prints https://<random>.ngrok-free.app
```

Restart the server allowing the tunnel's hostname (protection against DNS-rebinding rejects unknown hosts):

```bash
sgisim mcp --http --port 8765 --allow-host <random>.trycloudflare.com
```

Then add a custom MCP connector in ChatGPT's connector settings (developer mode) with the URL
`https://<random>.trycloudflare.com/mcp`.

**The server has no authentication.** Anyone with the tunnel URL can start runs and read your chat runs.
Close the tunnel when you are done and do not share the URL.

In HTTP mode, LLM actors are off by default, so a stranger with the URL cannot spend your API keys or tie up
Ollama. Turn them on only if you need them: `sgisim mcp --http --allow-actor-models ...`.
Scenario names are limited to files inside `--scenarios-dir`, and runs are capped at 1200 months.
