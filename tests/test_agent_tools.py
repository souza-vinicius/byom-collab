"""Testes de segurança (sandbox/traversal/symlink) e comportamento das tools."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from byom import config, local_llm, store
from byom.agent.tools import (
    INTERRUPT_ON_MAP,
    TOOL_RISK_LEVELS,
    ToolContext,
    ToolSecurityError,
    WorkspaceGuard,
    make_byom_tools,
    make_media_tools,
    make_workspace_tools,
)

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_workspace_guard_bloqueia_traversal_absoluto_nul_e_symlink(tmp_path: Path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "segredo.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    (ws / "link-fora.txt").symlink_to(outside)
    (ws / "sub").mkdir()
    (ws / "sub" / "ok.txt").write_text("ola\n", encoding="utf-8")

    guard = WorkspaceGuard(ws)
    assert guard.resolve("sub/ok.txt") == (ws / "sub" / "ok.txt").resolve()

    bad_paths = (
        "../segredo.txt",
        "sub/../../segredo.txt",
        str(outside),
        "link-fora.txt",
        "",
        "a\x00b",
    )
    for bad in bad_paths:
        with pytest.raises(ToolSecurityError):
            guard.resolve(bad)

    diff = guard.diff_preview("sub/ok.txt", "oi\n")
    assert "-ola" in diff and "+oi" in diff


def test_workspace_tools_execucao_e_bloqueio_de_escape(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "fora.txt"
    outside.write_text("fora", encoding="utf-8")
    (ws / "sym.txt").symlink_to(outside)

    ctx = ToolContext(
        cfg=config.Config(),
        store=store.AppStore(tmp_path / "app.db"),
        conversation_id=None,
        workspace=WorkspaceGuard(ws),
        local_manager=local_llm.LocalRuntimeManager(),
    )
    tools = make_workspace_tools(ctx, include_fs=True)

    # Escrita, leitura, busca e edição dentro do workspace.
    w_res = json.loads(tools["write_file"].invoke({"path": "app.py", "content": "print('v1')\n"}))
    assert w_res["ok"] is True
    r_res = json.loads(tools["read_file"].invoke({"path": "app.py"}))
    assert "1: print('v1')" in r_res["content"]

    e_res = json.loads(
        tools["edit_file"].invoke({"path": "app.py", "target": "v1", "replacement": "v2"})
    )
    assert e_res["ok"] is True
    s_res = json.loads(tools["search_files"].invoke({"query": "v2"}))
    assert len(s_res["matches"]) == 1 and s_res["matches"][0]["path"] == "app.py"
    l_res = json.loads(tools["list_files"].invoke({"path": "."}))
    assert "app.py" in l_res["entries"]

    cmd_res = json.loads(tools["run_command"].invoke({"command": "python3 app.py"}))
    assert cmd_res["ok"] is True and cmd_res["stdout"].strip() == "v2"

    # Bloqueios de segurança.
    for tool_name, payload in (
        ("read_file", {"path": "../fora.txt"}),
        ("read_file", {"path": "sym.txt"}),
        ("write_file", {"path": "../evil.txt", "content": "x"}),
        ("run_command", {"command": "pwd", "cwd": ".."}),
    ):
        blocked = json.loads(tools[tool_name].invoke(payload))
        assert blocked["ok"] is False
        assert "Acesso negado" in blocked["error"]


def test_media_tools_salvam_artefatos_e_validam_vision(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    ref = ws / "base.png"
    ref.write_bytes(PNG_1X1)
    db = store.AppStore(tmp_path / "app.db")
    conv = db.create_conversation(title="Mídia")
    recorded: list[store.Artifact] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path in ("/v1/images/generations", "/v1/images/edits"):
            return httpx.Response(
                200, json={"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]}
            )
        if request.url.path == "/v1/audio/speech":
            return httpx.Response(
                200, content=b"RIFFWAVE", headers={"content-type": "audio/wav"}
            )
        if request.url.path == "/v1/audio/voices":
            return httpx.Response(200, json={"voices": ["vivian", "ryan"]})
        return httpx.Response(404)

    cfg = config.Config()
    config.apply_profile(cfg, "qwen-image-2.1-turbo-uncensored-q4k")
    ctx = ToolContext(
        cfg=cfg,
        store=db,
        conversation_id=conv.id,
        workspace=WorkspaceGuard(ws),
        local_manager=local_llm.LocalRuntimeManager(),
        media_transport=httpx.MockTransport(handler),
        on_artifact=recorded.append,
    )
    m_tools = make_media_tools(ctx)

    gen = json.loads(m_tools["generate_image"].invoke({"prompt": "gato", "size": "1024x1024"}))
    assert gen["ok"] is True
    assert Path(gen["path"]).is_file()

    edt = json.loads(
        m_tools["edit_image"].invoke({"prompt": "fundo azul", "image_paths": ["base.png"]})
    )
    assert edt["ok"] is True

    aud = json.loads(m_tools["generate_audio"].invoke({"text": "Olá", "voice": "vivian"}))
    assert aud["ok"] is True
    assert Path(aud["path"]).suffix == ".wav"

    vcs = json.loads(m_tools["list_audio_voices"].invoke({}))
    assert vcs == {"ok": True, "voices": ["vivian", "ryan"]}
    assert len(recorded) == 3
    assert len(db.list_artifacts(conversation_id=conv.id)) == 3

    # FLUX.3 sem `vision` recusa `edit_image` antes do proxy.
    cfg_flux = config.Config()
    config.apply_profile(cfg_flux, "flux-3-image-klein-q5k")
    ctx_flux = ToolContext(
        cfg=cfg_flux,
        store=db,
        conversation_id=conv.id,
        workspace=WorkspaceGuard(ws),
        local_manager=local_llm.LocalRuntimeManager(),
    )
    flux_tools = make_media_tools(ctx_flux)
    flux_edt = json.loads(
        flux_tools["edit_image"].invoke({"prompt": "x", "image_paths": ["base.png"]})
    )
    assert flux_edt["ok"] is False and "vision" in flux_edt["error"]


def test_byom_tools_e_matriz_de_risco(tmp_path: Path):
    db = store.AppStore(tmp_path / "app.db")
    ctx = ToolContext(
        cfg=config.Config(),
        store=db,
        conversation_id=None,
        workspace=None,
        local_manager=local_llm.LocalRuntimeManager(),
    )
    b_tools = make_byom_tools(ctx)
    st = json.loads(b_tools["byom_status"].invoke({}))
    assert st["gpu"] == "L4"

    models = json.loads(b_tools["byom_list_models"].invoke({"task": "imagem", "gpu": "T4"}))
    assert models["ok"] is True and len(models["models"]) >= 1

    assert TOOL_RISK_LEVELS["generate_image"] == "safe"
    assert TOOL_RISK_LEVELS["write_file"] == "confirm_write"
    assert TOOL_RISK_LEVELS["run_command"] == "confirm_exec"
    assert INTERRUPT_ON_MAP["write_file"] is True
    assert INTERRUPT_ON_MAP["run_command"] is True
    assert INTERRUPT_ON_MAP["byom_start_session"] is True
    assert "generate_image" not in INTERRUPT_ON_MAP
