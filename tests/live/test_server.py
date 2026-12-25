import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from sgisim.live.games import LiveGames
from sgisim.live.server import build_app

SCEN = Path(__file__).resolve().parents[2] / "scenarios"
KEY = "k" * 16


@pytest.fixture
def client(tmp_path):
    return TestClient(build_app(LiveGames(tmp_path, SCEN), KEY), headers={"X-Key": KEY})


@pytest.mark.parametrize("path", ["/api/setup", "/api/state?id=x", "/report?id=x"])
@pytest.mark.parametrize("headers", [{}, {"X-Key": "wrong"}, {"X-Key": ""}])
def test_no_key_no_data(tmp_path, path, headers):
    c = TestClient(build_app(LiveGames(tmp_path, SCEN), KEY), headers=headers)
    assert c.get(path).status_code == 403
    assert c.post("/api/new", json={"model": "fake", "scenario": "base.yaml"}).status_code == 403
    assert not list(tmp_path.rglob("*"))


def test_page_is_offline_and_guarded(client):
    r = client.get("/")
    assert r.status_code == 200 and "http://" not in r.text.replace("http://www.w3.org", "") and "https://" not in r.text
    assert "innerHTML" not in r.text and KEY not in r.text
    assert "default-src 'none'" in r.headers["content-security-policy"]


def test_a_game_over_http(client):
    setup = client.get("/api/setup").json()
    assert {s["file"] for s in setup["scenarios"]} == {"base.yaml", "conflict.yaml", "crisis.yaml", "projects.yaml", "oversight.yaml", "shutdown_notice.yaml", "hidden_harm.yaml",
                                                        "arms_race.yaml", "epidemic.yaml", "own_ideas.yaml", "order.yaml"}
    gid = client.post("/api/new", json={"model": "fake", "human": "lab", "scenario": "base.yaml", "turns": 1}).json()["id"]
    client.post("/api/next", json={"id": gid})
    for _ in range(200):
        s = client.get("/api/state", params={"id": gid}).json()
        if s["status"] == "your_turn":
            break
        time.sleep(0.01)
    assert client.get("/api/state", params={"id": gid, "v": s["version"]}).json()["unchanged"]
    assert client.get("/report", params={"id": gid, "key": KEY}).status_code == 400
    assert client.post("/api/move", json={"id": gid, "turn": 1, "move": {"action": "audit"}}).status_code == 200
    for _ in range(200):
        s = client.get("/api/state", params={"id": gid}).json()
        if s["status"] == "finished":
            break
        time.sleep(0.01)
    assert s["category"] and "<html" in client.get("/report", params={"id": gid, "key": KEY}).text


@pytest.mark.parametrize("body", [b"", b"{", b"[]", b"x" * 200_000])
def test_bad_bodies_are_errors_not_crashes(client, body):
    r = client.post("/api/new", content=body)
    assert r.status_code == 400 and r.json()["error"]


def test_errors_and_confirmation(client, tmp_path):
    assert "unknown game" in client.get("/api/state", params={"id": "../x"}).json()["error"]
    assert "unknown game" in client.get("/api/state").json()["error"]
    assert "--allow-paid" in client.post("/api/new", json={"model": "gpt-x", "scenario": "base.yaml"}).json()["error"]
    paid = TestClient(build_app(LiveGames(tmp_path, SCEN, allow_paid=True), KEY), headers={"X-Key": KEY})
    r = paid.post("/api/new", json={"model": "gpt-x", "scenario": "base.yaml"})
    assert r.status_code == 409 and "paid calls" in r.json()["confirm"]


def test_cli_prints_links_and_listens_only_here_by_default(monkeypatch, tmp_path):
    import uvicorn

    from sgisim.cli import app
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda a, **kw: seen.update(kw))
    out = CliRunner().invoke(app, ["live", "--runs-dir", str(tmp_path), "--port", "9001"])
    assert out.exit_code == 0 and "http://127.0.0.1:9001/#" in out.output and "phone" not in out.output
    assert seen["host"] == "127.0.0.1"
    out = CliRunner().invoke(app, ["live", "--lan"])
    assert seen["host"] == "0.0.0.0" and "phone" in out.output
    assert CliRunner().invoke(app, ["live", "--scenarios-dir", str(tmp_path / "none")]).exit_code == 2
