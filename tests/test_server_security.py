"""Testes de segurança de loopback, Host, Origin, token efêmero e anti-vazamento."""

from __future__ import annotations

import base64
import re
from pathlib import Path

from fastapi.testclient import TestClient

from byom import config, local_llm, store
from byom.agent import AgentRunner
from byom.server import UI_TOKEN_COOKIE, UI_TOKEN_HEADER, create_app

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _make_client(tmp_path: Path, *, port: int = 4173, token: str = "tok-secreto-123") -> TestClient:
    db = store.AppStore(tmp_path / "app.db")
    runner = AgentRunner(
        app_store=db,
        local_manager=local_llm.LocalRuntimeManager(port=4098),
        checkpoints_path=tmp_path / "checkpoints.db",
    )
    app = create_app(
        port=port,
        ui_token=token,
        app_store=db,
        local_manager=runner.local_manager,
        agent_runner=runner,
        ui_dist_dir=tmp_path / "missing-dist",
    )
    return TestClient(app, base_url=f"http://127.0.0.1:{port}")


def test_rejeita_hosts_externos_e_ipv6_inclusive_no_health(tmp_path: Path):
    client = _make_client(tmp_path)
    for bad_host in ("evil.com", "192.168.0.5:4173", "[::1]:4173", "testserver", ""):
        res_health = client.get("/api/health", headers={"Host": bad_host})
        assert res_health.status_code == 403
        res_root = client.get("/", headers={"Host": bad_host})
        assert res_root.status_code == 403


def test_health_publico_em_loopback_e_demais_rotas_exigem_token(tmp_path: Path):
    client = _make_client(tmp_path)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health").json()["ok"] is True

    for method, path in (
        ("GET", "/api/catalog/tasks"),
        ("GET", "/api/session"),
        ("POST", "/api/session/down"),
        ("GET", "/api/conversations"),
    ):
        r_missing = client.request(method, path)
        assert r_missing.status_code == 403
        r_wrong = client.request(method, path, headers={UI_TOKEN_HEADER: "errado"})
        assert r_wrong.status_code == 403

    ok = client.get("/api/catalog/tasks", headers={UI_TOKEN_HEADER: "tok-secreto-123"})
    assert ok.status_code == 200
    assert len(ok.json()["tasks"]) >= 4


def test_validacao_de_origin_bloqueia_origem_externa_ou_porta_errada(tmp_path: Path):
    client = _make_client(tmp_path, port=4173)
    headers = {UI_TOKEN_HEADER: "tok-secreto-123"}

    for bad_origin in (
        "https://127.0.0.1:4173",
        "http://evil.com",
        "http://127.0.0.1:9999",
        "http://localhost:8080",
    ):
        res = client.get("/api/catalog/tasks", headers={**headers, "Origin": bad_origin})
        assert res.status_code == 403

    for good_origin in ("http://127.0.0.1:4173", "http://localhost:4173"):
        res = client.get("/api/catalog/tasks", headers={**headers, "Origin": good_origin})
        assert res.status_code == 200


def test_index_injeta_meta_token_e_cookie_e_protege_artefatos(tmp_path: Path):
    dist = tmp_path / "ui_dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<html><head><title>Byom</title></head><body>ok</body></html>")
    (assets / "app.js").write_text("console.log('ok');", encoding="utf-8")

    db = store.AppStore(tmp_path / "app.db")
    runner = AgentRunner(app_store=db, checkpoints_path=tmp_path / "cp.db")
    app = create_app(
        port=4173,
        ui_token="meta-tok-abc",
        app_store=db,
        local_manager=runner.local_manager,
        agent_runner=runner,
        ui_dist_dir=dist,
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")

    page = client.get("/")
    assert page.status_code == 200
    match = re.search(r'<meta name="byom-token" content="([^"]+)">', page.text)
    assert match is not None and match.group(1) == "meta-tok-abc"
    assert page.cookies.get(UI_TOKEN_COOKIE) == "meta-tok-abc"
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/assets/%2e%2e/index.html").status_code == 404

    img_dir = config.byom_home() / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    safe_img = img_dir / "ok.png"
    safe_img.write_bytes(PNG_1X1)
    art_ok = db.add_artifact(kind="image", path=safe_img, mime_type="image/png")

    outside = tmp_path / "fora.png"
    outside.write_bytes(PNG_1X1)
    art_out = db.add_artifact(kind="image", path=outside, mime_type="image/png")

    # Sem token nem cookie: negado.
    raw_client = TestClient(app, base_url="http://127.0.0.1:4173")
    assert raw_client.get(f"/api/artifacts/{art_ok.id}/content").status_code == 403
    # Via cookie (usado por <img> e <audio>): permitido dentro de BYOM_HOME.
    res_ok = client.get(f"/api/artifacts/{art_ok.id}/content")
    assert res_ok.status_code == 200
    assert res_ok.content == PNG_1X1
    # Caminho fora de BYOM_HOME/workspace: bloqueado mesmo se registrado no SQLite.
    assert client.get(f"/api/artifacts/{art_out.id}/content").status_code == 403


def test_api_session_nunca_expoe_nonce_do_estado(tmp_path: Path):
    client = _make_client(tmp_path)
    config.save_state(
        config.State(
            session="sess-segura",
            endpoint="ep-1",
            nonce="segredo-absoluto-nunca-vazar",
            created_at="2026-12-13T12:00:00Z",
        )
    )
    res = client.get("/api/session", headers={UI_TOKEN_HEADER: "tok-secreto-123"})
    assert res.status_code == 200
    body = res.json()
    assert body["state"]["session"] == "sess-segura"
    assert "nonce" not in body["state"]
    assert "segredo-absoluto-nunca-vazar" not in res.text
