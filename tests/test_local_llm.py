"""Testes unitários determinísticos de `byom.local_llm` (sem rede nem binário real)."""

from __future__ import annotations

import hashlib
import io
import json
import signal
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest

from byom import local_llm


def _make_tar_gz(dest: Path, files: dict[str, bytes], *, executable: str | None = None) -> None:
    with tarfile.open(dest, "w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            if name == executable:
                info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))


def _make_zip(dest: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(dest, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)


def test_piso_2b_recusa_modelos_menores():
    with pytest.raises(local_llm.LocalLlmError, match="2.0B"):
        local_llm.LocalModelSpec(
            id="tiny-1b",
            name="Tiny",
            provider="Test",
            params_b=1.5,
            quantization="Q4_K_M",
            hf_repo="org/tiny",
            hf_revision="a" * 40,
            filename="tiny.gguf",
            size_bytes=100,
            sha256="b" * 64,
            ram_estimate_gib=1.0,
        )


def test_catalogo_fixado_e_integro():
    models = local_llm.list_local_models()
    assert [m.id for m in models] == ["qwen3.5-2b-q4km", "smollm3-3b-q4km"]
    for spec in models:
        assert spec.params_b >= local_llm.MIN_PARAMS_B
        assert spec.quantization == "Q4_K_M"
        assert len(spec.hf_revision) == 40
        assert len(spec.sha256) == 64
        assert spec.size_bytes > 0
        assert "resolve/" in spec.download_url

    with pytest.raises(local_llm.LocalLlmError, match="desconhecido"):
        local_llm.model_by_id("nao-existe")


def test_binary_assets_por_plataforma(monkeypatch):
    asset = local_llm.binary_asset_for("cpu", platform=("linux", "x86_64"))
    assert "ubuntu-x64" in asset.filename
    assert local_llm.LLAMA_RELEASE_TAG in asset.download_url
    assert len(asset.sha256) == 64

    assert local_llm.recommended_backend(platform=("darwin", "arm64")) == "metal"
    monkeypatch.setattr(local_llm, "_has_vulkan_icd", lambda: True)
    assert local_llm.recommended_backend(platform=("linux", "x86_64")) == "vulkan"
    monkeypatch.setattr(local_llm, "_has_vulkan_icd", lambda: False)
    assert local_llm.recommended_backend(platform=("linux", "x86_64")) == "cpu"

    with pytest.raises(local_llm.LocalLlmError, match="Backend"):
        local_llm.binary_asset_for("metal", platform=("linux", "x86_64"))


def test_download_verified_atomico_idempotente_e_valida_sha256(tmp_path: Path):
    payload = b"conteudo-gguf-simulado"
    digest = hashlib.sha256(payload).hexdigest()
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            content=payload,
            headers={"content-length": str(len(payload))},
        )

    dest = tmp_path / "modelo.gguf"
    events: list[local_llm.DownloadProgress] = []
    local_llm.download_verified(
        "https://example.invalid/modelo.gguf",
        dest,
        sha256=digest,
        on_progress=events.append,
        target="modelo.gguf",
        transport=httpx.MockTransport(handler),
    )

    assert calls == 1
    assert dest.read_bytes() == payload
    assert not dest.with_name("modelo.gguf.part").exists()
    assert events[-1].done is True
    assert events[-1].downloaded_bytes == len(payload)

    # Segunda chamada com mesmo SHA-256 não baixa de novo.
    local_llm.download_verified(
        "https://example.invalid/modelo.gguf",
        dest,
        sha256=digest,
        transport=httpx.MockTransport(handler),
    )
    assert calls == 1

    # SHA-256 divergente limpa .part e levanta LocalLlmError.
    bad_dest = tmp_path / "bad.gguf"
    with pytest.raises(local_llm.LocalLlmError, match="SHA-256 divergente"):
        local_llm.download_verified(
            "https://example.invalid/bad.gguf",
            bad_dest,
            sha256="0" * 64,
            transport=httpx.MockTransport(handler),
        )
    assert not bad_dest.exists()
    assert not bad_dest.with_name("bad.gguf.part").exists()


def test_extract_archive_tar_zip_e_recusa_path_traversal(tmp_path: Path):
    tar_path = tmp_path / "llama.tar.gz"
    _make_tar_gz(
        tar_path,
        {"build/bin/llama-server": b"#!/bin/sh\necho ok\n", "build/bin/libx.so": b"so"},
        executable="build/bin/llama-server",
    )
    extracted = local_llm.extract_archive(tar_path, tmp_path / "out-tar")
    assert extracted.name == "llama-server"
    assert extracted.is_file()

    zip_path = tmp_path / "llama.zip"
    _make_zip(zip_path, {"llama-server.exe": b"MZ"})
    extracted_zip = local_llm.extract_archive(zip_path, tmp_path / "out-zip")
    assert extracted_zip.name == "llama-server.exe"

    evil_tar = tmp_path / "evil.tar.gz"
    _make_tar_gz(evil_tar, {"../fora.txt": b"boom"})
    with pytest.raises(local_llm.LocalLlmError, match="inseguro"):
        local_llm.extract_archive(evil_tar, tmp_path / "out-evil")


def test_build_server_command_cpu_vs_vulkan(tmp_path: Path):
    cpu_cmd = local_llm.build_server_command(
        tmp_path / "llama-server",
        tmp_path / "m.gguf",
        port=4010,
        ctx_size=4096,
        threads=8,
        backend="cpu",
    )
    assert "--host" in cpu_cmd and "127.0.0.1" in cpu_cmd
    assert "--jinja" in cpu_cmd
    assert "--reasoning-format" not in cpu_cmd
    assert cpu_cmd[cpu_cmd.index("--reasoning") + 1] == "off"
    assert cpu_cmd[cpu_cmd.index("--reasoning-budget") + 1] == "0"
    assert cpu_cmd[cpu_cmd.index("-ngl") + 1] == "0"
    assert cpu_cmd[cpu_cmd.index("--threads") + 1] == "8"

    vk_cmd = local_llm.build_server_command(
        tmp_path / "llama-server", tmp_path / "m.gguf", backend="vulkan"
    )
    assert vk_cmd[vk_cmd.index("--ctx-size") + 1] == "8192"
    assert vk_cmd[vk_cmd.index("-ngl") + 1] == "99"


def test_manager_lifecycle_start_idempotente_idle_e_stop_sigkill(tmp_path: Path, monkeypatch):
    bin_file = tmp_path / "llama-server"
    bin_file.write_text("", encoding="utf-8")
    gguf_file = tmp_path / "qwen.gguf"
    gguf_file.write_bytes(b"gguf")

    class FakeProc:
        def __init__(self, *, ignore_sigterm: bool = False) -> None:
            self.pid = 7777
            self.returncode: int | None = None
            self.signals: list[int] = []
            self.killed = False
            self.ignore_sigterm = ignore_sigterm

        def poll(self) -> int | None:
            return self.returncode

        def send_signal(self, sig: int) -> None:
            self.signals.append(sig)
            if sig == signal.SIGTERM and not self.ignore_sigterm:
                self.returncode = 0

        def kill(self) -> None:
            self.killed = True
            self.returncode = -9

        def wait(self, timeout: float | None = None) -> int:
            return self.returncode or 0

    procs: list[FakeProc] = []
    popens: list[list[str]] = []

    def fake_popen(cmd, **kwargs):
        popens.append(list(cmd))
        proc = FakeProc(ignore_sigterm=len(procs) == 1)
        procs.append(proc)
        return proc

    health_calls = 0

    def transport_handler(request: httpx.Request) -> httpx.Response:
        nonlocal health_calls
        if request.url.path == "/health":
            health_calls += 1
            return httpx.Response(200 if health_calls >= 2 else 503)
        return httpx.Response(404)

    transport = httpx.MockTransport(transport_handler)
    mgr = local_llm.LocalRuntimeManager(port=4099, idle_timeout_min=0.001)
    monkeypatch.setattr(mgr, "ensure_installed", lambda *a, **k: (bin_file, gguf_file))
    monkeypatch.setattr(local_llm.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(local_llm, "STOP_GRACE_S", 0.05)

    st1 = mgr.start("qwen3.5-2b-q4km", backend="cpu", transport=transport)
    assert st1.state == "ready"
    assert st1.pid == 7777
    assert len(popens) == 1

    # Mesma combinação modelo+backend é idempotente (não faz novo Popen).
    st2 = mgr.start("qwen3.5-2b-q4km", backend="cpu", transport=transport)
    assert st2.state == "ready"
    assert len(popens) == 1

    # Trocar de modelo encerra o processo anterior e inicia outro.
    st3 = mgr.start("smollm3-3b-q4km", backend="cpu", transport=transport)
    assert st3.model_id == "smollm3-3b-q4km"
    assert procs[0].signals == [signal.SIGTERM]
    assert len(popens) == 2

    # Idle timeout vence e `stop_if_idle` promove SIGTERM -> SIGKILL quando necessário.
    mgr._last_activity_at = 0.0
    assert mgr.stop_if_idle() is True
    assert procs[1].signals == [signal.SIGTERM]
    assert procs[1].killed is True
    assert mgr.status(transport=transport).state == "stopped"


def test_manager_falha_rapida_quando_server_morre_no_boot(tmp_path: Path, monkeypatch):
    bin_file = tmp_path / "llama-server"
    bin_file.write_text("", encoding="utf-8")
    gguf_file = tmp_path / "qwen.gguf"
    gguf_file.write_bytes(b"gguf")

    class DeadProc:
        pid = 8888
        returncode = 2

        def poll(self) -> int:
            return 2

    def fake_popen(cmd, **kwargs):
        log_path = local_llm.config.config_dir() / "logs" / "local-llm.log"
        log_path.write_text("erro fatal no modelo\n", encoding="utf-8")
        return DeadProc()

    mgr = local_llm.LocalRuntimeManager(port=4098)
    monkeypatch.setattr(mgr, "ensure_installed", lambda *a, **k: (bin_file, gguf_file))
    monkeypatch.setattr(local_llm.subprocess, "Popen", fake_popen)

    with pytest.raises(local_llm.LocalLlmError, match="erro fatal no modelo"):
        mgr.start("qwen3.5-2b-q4km", wait_timeout_s=2.0)


@pytest.mark.asyncio
async def test_complete_structured_e_astream_chat():
    seen_payloads: list[dict] = []
    schema = {
        "type": "object",
        "properties": {"kind": {"type": "string"}, "text": {"type": "string"}},
        "required": ["kind", "text"],
        "additionalProperties": False,
    }

    def sync_handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"kind":"final","text":"olá"}'}}],
                "timings": {"predicted_per_second": 18.5},
            },
        )

    mgr = local_llm.LocalRuntimeManager(port=4097)
    res = mgr.complete_structured(
        [{"role": "user", "content": "oi"}],
        schema,
        transport=httpx.MockTransport(sync_handler),
    )
    assert res.data == {"kind": "final", "text": "olá"}
    assert res.timings["predicted_per_second"] == 18.5
    assert seen_payloads[0]["response_format"]["type"] == "json_schema"
    assert seen_payloads[0]["response_format"]["json_schema"]["strict"] is True
    assert seen_payloads[0]["chat_template_kwargs"] == {"enable_thinking": False}

    # Erro quando o modelo não devolve JSON válido.
    bad_transport = httpx.MockTransport(
        lambda _r: httpx.Response(200, json={"choices": [{"message": {"content": "nao-json"}}]})
    )
    with pytest.raises(local_llm.LocalLlmError, match="JSON válido"):
        mgr.complete_structured(
            [{"role": "user", "content": "oi"}], schema, transport=bad_transport
        )

    # Teste assíncrono: acomplete_structured e astream_chat.
    async def async_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        if body.get("stream"):
            sse = (
                b'data: {"choices":[{"delta":{"content":"Oi "}}]}\n\n'
                b'data: {"choices":[{"delta":{"content":"mundo"}}]}\n\n'
                b"data: [DONE]\n\n"
            )
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"kind":"final","text":"ok"}'}}]},
        )

    async_res = await mgr.acomplete_structured(
        [{"role": "user", "content": "oi"}],
        schema,
        transport=httpx.MockTransport(async_handler),
    )
    assert async_res.data["text"] == "ok"

    chunks = [
        chunk
        async for chunk in mgr.astream_chat(
            [{"role": "user", "content": "oi"}],
            transport=httpx.MockTransport(async_handler),
        )
    ]
    assert chunks == ["Oi ", "mundo"]


@pytest.mark.asyncio
async def test_complete_chat_with_tools_openai_e_xml_sem_thinking():
    seen_payloads: list[dict] = []

    def openai_handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "reasoning_content": "Texto residual ignorado.",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "list_files",
                                        "arguments": '{"path": "."}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "timings": {"predicted_per_second": 22.0},
            },
        )

    mgr = local_llm.LocalRuntimeManager(port=4097)
    res_qwen = mgr.complete_chat_with_tools(
        [{"role": "user", "content": "liste"}],
        model_id="qwen3.5-2b-q4km",
        tools=[
            {
                "type": "function",
                "function": {"name": "list_files", "description": "Lista", "parameters": {}},
            }
        ],
        allowed_tool_names={"list_files"},
        transport=httpx.MockTransport(openai_handler),
    )
    assert res_qwen.reasoning is None
    assert res_qwen.tool_calls == [{"id": "call_1", "name": "list_files", "args": {"path": "."}}]
    assert seen_payloads[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen_payloads[0]["stream"] is False
    assert "tools" in seen_payloads[0]
    assert "response_format" not in seen_payloads[0]

    # SmolLM3 usa protocolo XML e descarta blocos <think> residuais.
    async def xml_handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": (
                                "<think>Pensamento descartado.</think>\n"
                                '<tool_call>\n{"name": "list_files", '
                                '"arguments": {"path": "."}}\n</tool_call>\n'
                                '<tool_call>\n{"name": "tool_fantasma", '
                                '"arguments": {}}\n</tool_call>'
                            )
                        }
                    }
                ]
            },
        )

    res_smol = await mgr.acomplete_chat_with_tools(
        [{"role": "user", "content": "liste"}],
        model_id="smollm3-3b-q4km",
        tools=[
            {
                "type": "function",
                "function": {"name": "list_files", "description": "Lista", "parameters": {}},
            }
        ],
        allowed_tool_names={"list_files"},
        transport=httpx.MockTransport(xml_handler),
    )
    assert res_smol.reasoning is None
    assert "<think>" not in res_smol.content
    assert len(res_smol.tool_calls) == 1
    assert res_smol.tool_calls[0]["name"] == "list_files"
    assert seen_payloads[1]["chat_template_kwargs"] == {"enable_thinking": False}
    assert seen_payloads[1]["stream"] is False
    assert "tools" not in seen_payloads[1]


@pytest.mark.asyncio
async def test_acomplete_chat_with_tools_descarta_think_e_reasoning_residual():
    seen_payloads: list[dict[str, object]] = []

    async def json_handler(request: httpx.Request) -> httpx.Response:
        seen_payloads.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "reasoning_content": "Não deve ser propagado.",
                            "content": "<think>Rascunho interno.</think>Resposta direta em PT-BR.",
                        }
                    }
                ]
            },
        )

    mgr = local_llm.LocalRuntimeManager(port=4098)
    completion = await mgr.acomplete_chat_with_tools(
        [{"role": "user", "content": "oi"}],
        model_id="qwen3.5-2b-q4km",
        tools=[
            {
                "type": "function",
                "function": {"name": "list_files", "description": "Lista", "parameters": {}},
            }
        ],
        allowed_tool_names={"list_files"},
        transport=httpx.MockTransport(json_handler),
    )

    assert seen_payloads[0]["stream"] is False
    assert seen_payloads[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert completion.reasoning is None
    assert completion.content == "Resposta direta em PT-BR."


def test_local_models_metadados_recomendacao():
    qwen = local_llm.model_by_id("qwen3.5-2b-q4km")
    smol = local_llm.model_by_id("smollm3-3b-q4km")
    assert qwen.recommended is True
    assert qwen.recommendation_note.strip()
    assert smol.recommended is False
    assert smol.recommendation_note.strip()
