"""The live page and its JSON routes. Every request except the empty page needs the key from the start link."""
from __future__ import annotations

import json
import secrets
import socket
from importlib import resources
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.routing import Route

from sgisim.live.games import LiveGames, NeedsConfirmation

MAX_BODY = 100_000
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                               "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
NEW_FIELDS = ("model", "human", "scenario", "variant", "seed", "turns", "actor_model", "parent", "month", "confirm_paid",
              "size", "llm_actors", "deeds_only", "goal")
PLAN_FIELDS = ("human", "scenario", "variant", "size", "parent", "llm_actors")


def new_key() -> str:
    return secrets.token_urlsafe(12)


def lan_address() -> str:
    """This computer's address in the local network (no data is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def build_app(games: LiveGames, key: str) -> Starlette:
    page = resources.files("sgisim.live").joinpath("page.html").read_text(encoding="utf-8")

    def allowed(given: str | None) -> bool:
        return secrets.compare_digest((given or "").encode(), key.encode())

    def api(fn):
        async def endpoint(request: Request):
            if not allowed(request.headers.get("x-key")):
                return JSONResponse({"error": "Open the link printed by `sgisim live`: this one has no valid key."}, 403,
                                    HEADERS)
            try:
                body = {}
                if request.method == "POST":
                    raw = b""
                    async for chunk in request.stream():
                        raw += chunk
                        if len(raw) > MAX_BODY:
                            raise ValueError("the request is too long")
                    body = json.loads(raw)
                    if not isinstance(body, dict):
                        raise ValueError("the request must be a JSON object")
                return JSONResponse(await run_in_threadpool(fn, request.query_params, body), headers=HEADERS)
            except NeedsConfirmation as e:
                return JSONResponse({"confirm": str(e)}, 409, HEADERS)
            except (ValueError, TypeError) as e:
                return JSONResponse({"error": str(e)}, 400, HEADERS)
        return endpoint

    def state(q, _):
        v = q.get("v", "")
        return games.state(q.get("id"), int(v) if v.isdecimal() else None)

    async def report(request: Request):
        if not allowed(request.query_params.get("key")):
            return PlainTextResponse("This link has no valid key.", 403, HEADERS)
        try:
            path = await run_in_threadpool(games.report, request.query_params.get("id"))
        except ValueError as e:
            return PlainTextResponse(str(e), 400, HEADERS)
        return HTMLResponse(path.read_text(encoding="utf-8"), headers=HEADERS)

    async def index(_):
        return HTMLResponse(page, headers=HEADERS)

    return Starlette(routes=[
        Route("/", index),
        Route("/report", report),
        Route("/api/setup", api(lambda q, b: games.setup())),
        Route("/api/state", api(state)),
        Route("/api/new", api(lambda q, b: games.new(**{k: b.get(k) for k in NEW_FIELDS})), methods=["POST"]),
        Route("/api/plan", api(lambda q, b: games.plan(**{k: b.get(k) for k in PLAN_FIELDS})), methods=["POST"]),
        Route("/api/next", api(lambda q, b: games.next(b.get("id"))), methods=["POST"]),
        Route("/api/move", api(lambda q, b: games.move(b.get("id"), b.get("turn"), b.get("move"))), methods=["POST"]),
    ])


def serve(runs_dir: Path, scenarios_dir: Path, port: int, lan: bool, allow_paid: bool, echo) -> None:
    import uvicorn

    key = new_key()
    app = build_app(LiveGames(runs_dir, scenarios_dir, allow_paid=allow_paid), key)
    echo(f"On this computer:  http://127.0.0.1:{port}/#{key}")
    if lan:
        echo(f"On your phone:     http://{lan_address()}:{port}/#{key}   (same Wi-Fi)")
        echo("Anyone in this network who has the link can play. Stop the server with Ctrl+C when you are done.")
    uvicorn.run(app, host="0.0.0.0" if lan else "127.0.0.1", port=port, log_level="warning", access_log=False)
