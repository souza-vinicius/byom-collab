"""Testes dos endpoints desktop (seletor de workspace e abrir galeria/artefato)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from byom import desktop, store
from byom.agent import AgentRunner
from byom.server import UI_TOKEN_HEADER, create_app

TOKEN = "tok-desktop-test"
HEADERS = {UI_TOKEN_HEADER: TOKEN}
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_desktop_reveal_caminho_inexistente_falha(tmp_path: Path):
    with pytest.raises(desktop.DesktopActionError, match="não encontrado"):
        desktop.reveal_in_file_manager(tmp_path / "inexistente.png")


def test_desktop_linux_sem_display_falha(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(desktop.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    with pytest.raises(desktop.DesktopActionError, match="DISPLAY"):
        desktop.reveal_in_file_manager(tmp_path)

    with pytest.raises(desktop.DesktopActionError, match="DISPLAY"):
        desktop.pick_directory(tmp_path)


def test_workspace_pick_e_clear_e_abertura_galeria(tmp_path: Path, monkeypatch):
    byom_home = tmp_path / "byom-home"
    byom_home.mkdir()
    monkeypatch.setenv("BYOM_HOME", str(byom_home))

    picked_dir = tmp_path / "meu-projeto"
    picked_dir.mkdir()
    pick_result: dict[str, Path | None | Exception] = {"value": picked_dir}
    revealed_targets: list[Path] = []
    reveal_error: Exception | None = None

    def fake_pick(_initial: Path | None) -> Path | None:
        val = pick_result["value"]
        if isinstance(val, Exception):
            raise val
        return val

    def fake_reveal(target: Path) -> Path:
        if reveal_error is not None:
            raise reveal_error
        revealed_targets.append(target)
        return target

    db = store.AppStore(byom_home / "app.db")
    runner = AgentRunner(app_store=db, checkpoints_path=byom_home / "cp.db")
    app = create_app(
        port=4173,
        ui_token=TOKEN,
        app_store=db,
        local_manager=runner.local_manager,
        agent_runner=runner,
        ui_dist_dir=tmp_path / "no-dist",
        pick_directory_fn=fake_pick,
        reveal_path_fn=fake_reveal,
    )
    client = TestClient(app, base_url="http://127.0.0.1:4173")

    # Inicia sem workspace
    assert client.get("/api/workspace", headers=HEADERS).json() == {"path": None}

    # Seleciona pasta via seletor nativo
    picked_res = client.post("/api/workspace/pick", headers=HEADERS)
    assert picked_res.status_code == 200
    assert picked_res.json() == {"path": str(picked_dir.resolve()), "cancelled": False}
    assert client.get("/api/workspace", headers=HEADERS).json() == {
        "path": str(picked_dir.resolve())
    }

    # Cancelamento preserva workspace atual
    pick_result["value"] = None
    cancel_res = client.post("/api/workspace/pick", headers=HEADERS)
    assert cancel_res.status_code == 200
    assert cancel_res.json() == {"path": str(picked_dir.resolve()), "cancelled": True}

    # Erro do desktop retorna 400 claro
    pick_result["value"] = desktop.DesktopActionError("Sem sessão gráfica")
    err_res = client.post("/api/workspace/pick", headers=HEADERS)
    assert err_res.status_code == 400
    assert "Sem sessão gráfica" in err_res.json()["detail"]

    # Fechar workspace volta para None
    clear_res = client.delete("/api/workspace", headers=HEADERS)
    assert clear_res.status_code == 200
    assert clear_res.json() == {"path": None}
    assert client.get("/api/workspace", headers=HEADERS).json() == {"path": None}

    # Abrir pastas da galeria (all, image, audio)
    for kind, expected_dir in [
        ("all", byom_home),
        ("image", byom_home / "images"),
        ("audio", byom_home / "audio"),
    ]:
        res = client.post("/api/artifacts/open-folder", json={"kind": kind}, headers=HEADERS)
        assert res.status_code == 200
        assert res.json()["opened"] == str(expected_dir.resolve())
        assert expected_dir.is_dir()

    # Revelar artefato dentro de BYOM_HOME
    img_path = byom_home / "images" / "demo.png"
    img_path.write_bytes(PNG_1X1)
    art = db.add_artifact(kind="image", path=img_path, mime_type="image/png", prompt="teste")
    rev_res = client.post(f"/api/artifacts/{art.id}/reveal", headers=HEADERS)
    assert rev_res.status_code == 200
    assert rev_res.json()["opened"] == str(img_path.resolve())
    assert revealed_targets[-1] == img_path.resolve()

    # Artefato inexistente -> 404
    assert client.post("/api/artifacts/nao-existe/reveal", headers=HEADERS).status_code == 404

    # Artefato fora de BYOM_HOME e fora do workspace -> 403
    outside_file = tmp_path / "fora.png"
    outside_file.write_bytes(PNG_1X1)
    outside_art = db.add_artifact(
        kind="image", path=outside_file, mime_type="image/png", prompt="fora"
    )
    outside_rev = client.post(f"/api/artifacts/{outside_art.id}/reveal", headers=HEADERS)
    assert outside_rev.status_code == 403

    # Erro desktop ao revelar -> 400
    reveal_error = desktop.DesktopActionError("xdg-open ausente")
    fail_rev = client.post(f"/api/artifacts/{art.id}/reveal", headers=HEADERS)
    assert fail_rev.status_code == 400
    assert "xdg-open" in fail_rev.json()["detail"]
