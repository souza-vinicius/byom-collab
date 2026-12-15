"""Testes das rotas de sessão Colab, catálogo, config, harnesses e runtime local."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from byom import catalog, config, dsh, harness_state, local_llm, opencode, session, store
from byom.agent import AgentRunner
from byom.server import UI_TOKEN_HEADER, create_app

TOKEN = "tok-session-test"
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


def _make_client(
    tmp_path: Path,
    *,
    local_sync_transport: httpx.BaseTransport | None = None,
) -> tuple[TestClient, local_llm.LocalRuntimeManager, store.AppStore]:
    db = store.AppStore(tmp_path / "app.db")
    manager = local_llm.LocalRuntimeManager(port=4097)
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
        ui_dist_dir=tmp_path / "no-dist",
        local_sync_transport=local_sync_transport,
    )
    return TestClient(app, base_url="http://127.0.0.1:4173"), manager, db


def test_environment_config_e_uninstall_seguro(tmp_path: Path, monkeypatch):
    client, _mgr, _db = _make_client(tmp_path)

    monkeypatch.setattr(
        session,
        "init_environment",
        lambda emit=None, replace_invalid_ssh_key=False: (
            emit(session.SessionEvent(kind="log", message="Chave SSH pronta")) if emit else None,
            session.InitResult(
                colab_version="1.2.3",
                ssh_key_path=tmp_path / "byom_ed25519",
                ssh_key_created=True,
                config_path=config.config_path(),
            ),
        )[1],
    )
    res_env = client.get("/api/environment", headers=HEADERS)
    assert res_env.status_code == 200
    assert "byom_home" in res_env.json()

    res_init = client.post("/api/environment/init", headers=HEADERS)
    assert res_init.status_code == 200
    assert res_init.json()["colab_version"] == "1.2.3"
    assert res_init.json()["events"][0]["message"] == "Chave SSH pronta"

    res_cfg = client.patch(
        "/api/config",
        json={"updates": {"proxy_port": 4050, "gpu": "A100"}},
        headers=HEADERS,
    )
    assert res_cfg.status_code == 200
    assert res_cfg.json()["config"]["proxy_port"] == 4050
    assert config.load_config().gpu == "A100"

    assert (
        client.patch("/api/config", json={"updates": {"desconhecida": 1}}, headers=HEADERS)
        .status_code
        == 400
    )
    assert (
        client.patch("/api/config", json={"updates": {"proxy_port": 99999}}, headers=HEADERS)
        .status_code
        == 400
    )

    session.ensure_managed_home()
    assert client.get("/api/environment/uninstall-preview", headers=HEADERS).status_code == 200
    assert (
        client.post("/api/environment/uninstall", json={"confirm": False}, headers=HEADERS)
        .status_code
        == 400
    )
    removed = client.post(
        "/api/environment/uninstall", json={"confirm": True}, headers=HEADERS
    )
    assert removed.status_code == 200
    assert not config.byom_home().exists()

    # Mesmo após uninstall em disco, rotas de store e ambiente continuam respondendo sem 500.
    assert client.get("/api/workspace", headers=HEADERS).status_code == 200
    assert client.get("/api/environment", headers=HEADERS).status_code == 200


def test_environment_diagnostica_chave_invalida_e_regenera_pela_api(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    from byom import colab, remote

    client, _mgr, _db = _make_client(tmp_path)
    bad_key = tmp_path / "byom_ed25519"
    bad_key.write_text("abc", encoding="utf-8")
    bad_key.chmod(0o600)
    config.save_config(config.Config(ssh_key=str(bad_key)))

    monkeypatch.setattr(session.shutil, "which", lambda _name: "/usr/bin/ssh")
    monkeypatch.setattr(colab, "version", lambda: "0.8.1")
    monkeypatch.setattr(
        colab,
        "run",
        lambda args, check=False: SimpleNamespace(returncode=0, stdout=b"", stderr=b""),
    )
    monkeypatch.setattr(
        remote,
        "validate_ssh_key",
        lambda p: "erro libcrypto" if p.read_text(errors="replace") == "abc" else None,
    )

    diag = client.get("/api/environment", headers=HEADERS).json()
    assert diag["ssh_key_exists"] is True
    assert diag["ssh_key_valid"] is False
    assert diag["ssh_key_error"] == "erro libcrypto"

    refused = client.post("/api/environment/init", json={}, headers=HEADERS)
    assert refused.status_code == 400
    assert "Chave SSH inválida" in refused.json()["detail"]

    ok = client.post(
        "/api/environment/init",
        json={"replace_invalid_ssh_key": True},
        headers=HEADERS,
    )
    assert ok.status_code == 200
    assert ok.json()["ssh_key_created"] is True
    assert ok.json()["ssh_key_backup_path"] is not None
    assert client.get("/api/environment", headers=HEADERS).json()["ssh_key_valid"] is True


def test_catalogo_e_fluxo_configure_up_sse_e_down(tmp_path: Path, monkeypatch):
    client, _mgr, _db = _make_client(tmp_path)

    tasks_res = client.get("/api/catalog/tasks", headers=HEADERS)
    assert tasks_res.status_code == 200
    assert any(t["id"] == "imagem" for t in tasks_res.json()["tasks"])

    gpus_res = client.get("/api/catalog/gpus?task=texto", headers=HEADERS)
    assert gpus_res.status_code == 200
    assert any(g["id"] == "L4" and g["compatible_count"] > 0 for g in gpus_res.json()["gpus"])

    models_res = client.get("/api/catalog/models?gpu=L4&task=imagem", headers=HEADERS)
    assert models_res.status_code == 200
    models = models_res.json()["models"]
    assert models and all(m["runtime"] == "image" for m in models)
    assert any(m["recommended"] for m in models)

    target_profile = models[0]["profile_id"]
    cfg_res = client.post(
        "/api/session/configure", json={"profile_id": target_profile}, headers=HEADERS
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["profile_id"] == target_profile

    def fake_start_session(*, force: bool = False, verbose: bool = False, emit=None, **kwargs):
        if emit:
            emit(session.SessionEvent(kind="step", message="Alocando VM", step="allocating"))
            emit(session.SessionEvent(kind="ready", message="Worker pronto", step="ready"))
        return config.State(
            session="sess-up-1",
            endpoint="ep-up",
            nonce="nao-pode-sair-no-sse",
            created_at="2026-12-13T12:00:00Z",
        )

    monkeypatch.setattr(session, "start_session", fake_start_session)
    up_res = client.post("/api/session/up", json={"force": False}, headers=HEADERS)
    assert up_res.status_code == 202
    job_id = up_res.json()["job_id"]

    with client.stream("GET", f"/api/session/jobs/{job_id}/events", headers=HEADERS) as stream:
        raw = "".join(stream.iter_text())
    events = _parse_sse(raw)
    assert [name for name, _ in events] == ["step", "ready", "done"]
    assert "nonce" not in events[-1][1]
    assert "nao-pode-sair-no-sse" not in raw

    monkeypatch.setattr(
        session,
        "stop_session",
        lambda emit=None, **kwargs: (
            emit(session.SessionEvent(kind="stopped", message="Stopped")) if emit else None,
            True,
        )[1],
    )
    down_res = client.post("/api/session/down", headers=HEADERS)
    assert down_res.status_code == 200
    assert down_res.json()["confirmed"] is True


def test_harness_opencode_json_jsonc_e_dsh(tmp_path: Path, monkeypatch):
    client, _mgr, _db = _make_client(tmp_path)

    op_file = tmp_path / "opencode.json"
    op_file.write_text(json.dumps({"model": "anthropic/claude-sonnet"}), encoding="utf-8")
    monkeypatch.setenv("OPENCODE_CONFIG", str(op_file))

    dsh_file = tmp_path / "cordis.patch.yml"
    dsh_file.write_text(
        "- id: llm-pi-ai\n"
        "  name: \"@deepseek-ai/dsh-llm-pi-ai\"\n"
        "  config:\n"
        "    providers:\n"
        "      openai: {}\n"
        "- id: agent-default-model\n"
        "  name: \"@deepseek-ai/dsh-agent-default-model\"\n"
        "  config:\n"
        "    provider: openai\n"
        "    model: gpt-5\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(dsh, "default_config_path", lambda: dsh_file)

    info = client.get("/api/harness", headers=HEADERS)
    assert info.status_code == 200
    assert info.json()["opencode"]["is_jsonc"] is False
    assert info.json()["dsh"]["installed"] is True

    sync_op = client.post("/api/harness/opencode", headers=HEADERS)
    assert sync_op.status_code == 200
    assert harness_state.load()["opencode"]["model"] == "anthropic/claude-sonnet"

    sync_dsh = client.post("/api/harness/dsh", headers=HEADERS)
    assert sync_dsh.status_code == 200
    assert harness_state.load()["dsh"]["provider"] == "openai"

    # JSONC deve retornar 400 + manual_snippet sem modificar o arquivo.
    jsonc = tmp_path / "opencode.jsonc"
    jsonc.write_text("// comentario preservado\n{}\n", encoding="utf-8")
    monkeypatch.setenv("OPENCODE_CONFIG", str(jsonc))
    err_res = client.post("/api/harness/opencode", headers=HEADERS)
    assert err_res.status_code == 400
    assert "manual_snippet" in err_res.json()
    assert "// comentario preservado" in jsonc.read_text(encoding="utf-8")


def test_local_llm_select_download_sse_start_e_lifespan_stop(tmp_path: Path, monkeypatch):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        payload = b"#!/bin/sh\necho ok\n"
        ti = tarfile.TarInfo("llama-server")
        ti.size = len(payload)
        ti.mode = 0o755
        tf.addfile(ti, io.BytesIO(payload))
    tar_bytes = buf.getvalue()
    gguf_bytes = b"GGUF-FAKE-MODEL-BYTES"

    tar_asset = local_llm.BinaryAsset(
        os_key="linux",
        arch_key="x86_64",
        backend="cpu",
        filename="llama-test-cpu.tar.gz",
        size_bytes=len(tar_bytes),
        sha256=hashlib.sha256(tar_bytes).hexdigest(),
    )
    fake_spec = local_llm.LocalModelSpec(
        id="qwen3.5-2b-q4km",
        name="Qwen3.5-2B Teste",
        provider="Qwen",
        params_b=2.0,
        quantization="Q4_K_M",
        hf_repo="test/qwen",
        hf_revision="a" * 40,
        filename="Qwen3.5-2B-Q4_K_M.gguf",
        size_bytes=len(gguf_bytes),
        sha256=hashlib.sha256(gguf_bytes).hexdigest(),
        ram_estimate_gib=2.1,
    )
    monkeypatch.setitem(local_llm.BINARY_ASSETS, ("linux", "x86_64", "cpu"), tar_asset)
    monkeypatch.setattr(local_llm, "LOCAL_MODELS", (fake_spec,))
    monkeypatch.setattr(local_llm, "_MODELS_BY_ID", {fake_spec.id: fake_spec})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".tar.gz"):
            return httpx.Response(200, content=tar_bytes)
        if request.url.path.endswith(".gguf"):
            return httpx.Response(200, content=gguf_bytes)
        return httpx.Response(404)

    client, manager, _db = _make_client(tmp_path, local_sync_transport=httpx.MockTransport(handler))
    sel = client.post(
        "/api/local-llm/select",
        json={"model_id": "qwen3.5-2b-q4km", "backend": "cpu"},
        headers=HEADERS,
    )
    assert sel.status_code == 200
    assert sel.json()["selected_backend"] == "cpu"

    dl = client.post("/api/local-llm/download", json={}, headers=HEADERS)
    assert dl.status_code == 202
    dl_job = dl.json()["job_id"]
    with client.stream("GET", f"/api/local-llm/jobs/{dl_job}/events", headers=HEADERS) as stream:
        raw = "".join(stream.iter_text())
    events = _parse_sse(raw)
    assert events[-1][0] == "done"
    assert local_llm.is_model_downloaded("qwen3.5-2b-q4km")

    stop_calls = 0
    monkeypatch.setattr(
        manager,
        "start",
        lambda *args, **kwargs: local_llm.LocalRuntimeStatus(
            state="ready",
            model_id="qwen3.5-2b-q4km",
            backend="cpu",
            port=4097,
            pid=9999,
            rss_mib=512.0,
            error=None,
            binary_installed=True,
            downloaded_models=("qwen3.5-2b-q4km",),
            available_backends=("cpu",),
            idle_s=0.0,
        ),
    )

    def _count_stop() -> None:
        nonlocal stop_calls
        stop_calls += 1

    monkeypatch.setattr(manager, "stop", _count_stop)
    with client:
        st = client.post("/api/local-llm/start", json={}, headers=HEADERS)
        assert st.status_code == 200
        assert st.json()["status"]["state"] == "ready"
        st_stop = client.post("/api/local-llm/stop", headers=HEADERS)
        assert st_stop.status_code == 200

    # No encerramento do lifespan, local_manager.stop() deve ter sido chamado sem parar o Colab.
    assert stop_calls >= 2
    assert catalog.has_kv_cache("vllm")
    assert opencode.PROVIDER_ID == "byom"
