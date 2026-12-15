"""Testes das rotas do Estúdio de Mídia (geração, edição multipart, TTS e vozes)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from byom import config, store
from byom.agent import AgentRunner
from byom.server import UI_TOKEN_HEADER, create_app

TOKEN = "tok-media-test"
HEADERS = {UI_TOKEN_HEADER: TOKEN}

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_geracao_e_edicao_de_imagem_e_artefatos(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/images/generations":
            body = json.loads(request.content.decode())
            assert body["prompt"] == "robô na chuva"
            return httpx.Response(
                200, json={"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]}
            )
        if request.url.path == "/v1/images/edits":
            assert b"imagem-base.png" in request.content
            return httpx.Response(
                200, json={"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]}
            )
        return httpx.Response(404)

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
        media_transport=httpx.MockTransport(handler),
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")

    assert (
        client.post(
            "/api/media/images/generate",
            json={"prompt": "   "},
            headers=HEADERS,
        ).status_code
        == 400
    )

    outside = tmp_path / "fora-de-escopo"
    outside.mkdir()
    assert (
        client.post(
            "/api/media/images/generate",
            json={"prompt": "ok", "output_dir": str(outside)},
            headers=HEADERS,
        ).status_code
        == 400
    )

    gen = client.post(
        "/api/media/images/generate",
        json={"prompt": "robô na chuva", "size": "1024x1024"},
        headers=HEADERS,
    )
    assert gen.status_code == 200
    art_id = gen.json()["artifact"]["id"]
    content_res = client.get(f"/api/artifacts/{art_id}/content", headers=HEADERS)
    assert content_res.status_code == 200
    assert content_res.content == PNG_1X1

    bad_ext = client.post(
        "/api/media/images/edit",
        data={"prompt": "troque o fundo"},
        files={"files": ("script.exe", b"nope", "application/octet-stream")},
        headers=HEADERS,
    )
    assert bad_ext.status_code == 400

    edit_res = client.post(
        "/api/media/images/edit",
        data={"prompt": "adicione neon", "size": "1024x1024"},
        files={"files": ("imagem-base.png", PNG_1X1, "image/png")},
        headers=HEADERS,
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["artifact"]["metadata"]["edited"] is True

    listed = client.get("/api/artifacts?kind=image", headers=HEADERS)
    assert listed.status_code == 200
    assert len(listed.json()["artifacts"]) == 2
    assert config.byom_home().is_dir()


def test_audio_speech_e_voices_com_fallback_offline(tmp_path: Path):
    def live_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/audio/speech":
            return httpx.Response(
                200,
                content=b"RIFF\x00\x00\x00\x00WAVE",
                headers={"content-type": "audio/wav"},
            )
        if request.url.path == "/v1/audio/voices":
            return httpx.Response(200, json={"voices": ["vivian", "ryan"]})
        return httpx.Response(404)

    db = store.AppStore(tmp_path / "app.db")
    runner = AgentRunner(app_store=db, checkpoints_path=tmp_path / "cp.db")
    app = create_app(
        port=4173,
        ui_token=TOKEN,
        app_store=db,
        local_manager=runner.local_manager,
        agent_runner=runner,
        ui_dist_dir=tmp_path / "no-dist",
        media_transport=httpx.MockTransport(live_handler),
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")

    voices_live = client.get("/api/media/audio/voices", headers=HEADERS)
    assert voices_live.status_code == 200
    assert voices_live.json()["live"] is True
    assert voices_live.json()["voices"] == ["vivian", "ryan"]

    speech = client.post(
        "/api/media/audio/speech",
        json={"text": "Olá mundo", "voice": "vivian", "language": "Portuguese"},
        headers=HEADERS,
    )
    assert speech.status_code == 200
    art = speech.json()["artifact"]
    assert art["kind"] == "audio"
    fetched = client.get(speech.json()["url"], headers=HEADERS)
    assert fetched.status_code == 200
    assert fetched.content.startswith(b"RIFF")

    # Agora com proxy offline: /voices deve devolver fallback sem erro 500.
    app.state.byom.media_transport = httpx.MockTransport(
        lambda req: (_ for _ in ()).throw(httpx.ConnectError("offline"))
    )
    voices_fb = client.get("/api/media/audio/voices", headers=HEADERS)
    assert voices_fb.status_code == 200
    assert voices_fb.json()["live"] is False
    assert "vivian" in voices_fb.json()["voices"]
