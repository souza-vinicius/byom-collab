"""Testes das rotas de workspace, conversas, streaming SSE do agente e HITL."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from byom import local_llm, store
from byom.agent import AgentRunner
from byom.server import UI_TOKEN_HEADER, create_app

TOKEN = "tok-agent-test"
HEADERS = {UI_TOKEN_HEADER: TOKEN}


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


def test_workspace_picker_e_arvore_confinada(tmp_path: Path):
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (ws / ".git").mkdir()

    db = store.AppStore(tmp_path / "app.db")
    runner = AgentRunner(app_store=db, checkpoints_path=tmp_path / "cp.db")
    app = create_app(
        port=4173,
        ui_token=TOKEN,
        app_store=db,
        local_manager=runner.local_manager,
        agent_runner=runner,
        ui_dist_dir=tmp_path / "no-dist",
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")

    assert client.post("/api/workspace", json={"path": str(ws)}, headers=HEADERS).status_code == 200
    assert client.get("/api/workspace", headers=HEADERS).json()["path"] == str(ws.resolve())

    tree = client.get("/api/workspace/tree", headers=HEADERS)
    assert tree.status_code == 200
    names = [e["name"] for e in tree.json()["entries"]]
    assert "src" in names
    assert ".git" not in names

    assert client.get("/api/workspace/tree?path=../../etc", headers=HEADERS).status_code == 403


def test_conversas_crud_turno_sse_e_aprovacao_hitl(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()

    step = 0

    async def fake_llama_handler(request: httpx.Request) -> httpx.Response:
        nonlocal step
        step += 1
        if step == 1:
            content = json.dumps(
                {
                    "kind": "tool_call",
                    "tool": "write_file",
                    "arguments": {"path": "nota.txt", "content": "linha 1\n"},
                }
            )
        else:
            content = json.dumps({"kind": "final", "answer": "Arquivo nota.txt criado."})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    db = store.AppStore(tmp_path / "app.db")
    manager = local_llm.LocalRuntimeManager(port=4096)
    runner = AgentRunner(
        app_store=db,
        local_manager=manager,
        checkpoints_path=tmp_path / "cp.db",
    )
    app = create_app(
        port=4173,
        ui_token=TOKEN,
        app_store=db,
        local_manager=manager,
        agent_runner=runner,
        initial_workspace=ws,
        ui_dist_dir=tmp_path / "no-dist",
        local_async_transport=httpx.MockTransport(fake_llama_handler),
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")

    created = client.post(
        "/api/conversations",
        json={"brain_mode": "local"},
        headers=HEADERS,
    )
    assert created.status_code == 201
    cid = created.json()["conversation"]["id"]

    with client.stream(
        "POST",
        f"/api/conversations/{cid}/messages",
        json={"content": "Crie nota.txt", "mode": "local"},
        headers=HEADERS,
    ) as stream:
        raw1 = "".join(stream.iter_text())

    events1 = _parse_sse(raw1)
    approval_ev = next(data for name, data in events1 if name == "tool_approval_required")
    assert approval_ev["tool"] == "write_file"
    assert "+linha 1" in approval_ev["diff_preview"]
    assert not (ws / "nota.txt").exists()

    detail = client.get(f"/api/conversations/{cid}", headers=HEADERS).json()
    assert len(detail["pending_approvals"]) == 1

    with client.stream(
        "POST",
        f"/api/approvals/{approval_ev['approval_id']}",
        json={"decision": "approve"},
        headers=HEADERS,
    ) as stream:
        raw2 = "".join(stream.iter_text())

    events2 = _parse_sse(raw2)
    assert [name for name, _ in events2][-1] == "done"
    assert (ws / "nota.txt").read_text(encoding="utf-8") == "linha 1\n"

    searched = client.get("/api/conversations?search=Crie", headers=HEADERS).json()
    assert len(searched["conversations"]) == 1

    patched = client.patch(
        f"/api/conversations/{cid}",
        json={"title": "Notas"},
        headers=HEADERS,
    )
    assert patched.status_code == 200
    assert patched.json()["conversation"]["title"] == "Notas"

    assert client.delete(f"/api/conversations/{cid}", headers=HEADERS).status_code == 200
    assert client.get(f"/api/conversations/{cid}", headers=HEADERS).status_code == 404


def test_cancelamento_de_turno_em_andamento(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(2.0)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"kind":"final","answer":"tarde"}'}}]},
        )

    db = store.AppStore(tmp_path / "app.db")
    runner = AgentRunner(app_store=db, checkpoints_path=tmp_path / "cp.db")
    app = create_app(
        port=4173,
        ui_token=TOKEN,
        app_store=db,
        local_manager=runner.local_manager,
        agent_runner=runner,
        initial_workspace=ws,
        ui_dist_dir=tmp_path / "no-dist",
        local_async_transport=httpx.MockTransport(slow_handler),
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")
    cid = client.post("/api/conversations", json={"brain_mode": "local"}, headers=HEADERS).json()[
        "conversation"
    ]["id"]

    chunks: list[str] = []
    with client.stream(
        "POST",
        f"/api/conversations/{cid}/messages",
        json={"content": "Demore bastante", "mode": "local"},
        headers=HEADERS,
    ) as stream:
        for line in stream.iter_lines():
            chunks.append(line)
            if line.startswith("event: brain_selected"):
                cancel_res = client.post(f"/api/conversations/{cid}/cancel", headers=HEADERS)
                assert cancel_res.status_code == 200
                assert cancel_res.json()["cancelled"] is True

    events = _parse_sse("\n".join(chunks))
    assert any(name == "cancelled" for name, _ in events)
