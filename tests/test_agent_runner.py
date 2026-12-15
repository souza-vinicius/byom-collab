"""Testes de integração do `AgentRunner` nos perfis `lean_local` e `deep_colab` com HITL."""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable

from byom import config, local_llm, store
from byom.agent import AgentRunner

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class _FakeToolChatModel(GenericFakeChatModel):
    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, BaseMessage]:
        return self


@pytest.mark.asyncio
async def test_lean_local_executa_generate_image_em_sessao_de_imagem(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    db = store.AppStore(tmp_path / "app.db")
    cfg = config.Config()
    config.apply_profile(cfg, "qwen-image-2.1-turbo-uncensored-q4k")

    turn_calls = 0

    async def fake_llama_handler(request: httpx.Request) -> httpx.Response:
        nonlocal turn_calls
        turn_calls += 1
        body = json.loads(request.content.decode())
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["response_format"]["type"] == "json_schema"
        if turn_calls == 1:
            content = json.dumps(
                {
                    "kind": "tool_call",
                    "tool": "generate_image",
                    "arguments": {"prompt": "gato cyberpunk", "size": "1024x1024"},
                }
            )
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
        content = json.dumps({"kind": "final", "answer": "Imagem gerada e salva com sucesso."})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    def fake_media_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/images/generations"
        return httpx.Response(
            200, json={"data": [{"b64_json": base64.b64encode(PNG_1X1).decode()}]}
        )

    runner = AgentRunner(
        app_store=db,
        local_manager=local_llm.LocalRuntimeManager(port=4095),
        checkpoints_path=tmp_path / "checkpoints.db",
    )
    events = [
        ev
        async for ev in runner.run_turn(
            "conv_img",
            "Gere uma imagem de um gato cyberpunk",
            mode="auto",
            workspace=ws,
            cfg=cfg,
            daemon_status={"worker": {"state": "ready"}},
            media_transport=httpx.MockTransport(fake_media_handler),
            local_async_transport=httpx.MockTransport(fake_llama_handler),
        )
    ]

    kinds = [e.kind for e in events]
    assert "brain_selected" in kinds
    assert events[0].data["target"] == "local_llama"
    assert events[0].data["profile"] == "lean_local"
    assert "tool_call_started" in kinds
    assert "thinking" not in kinds
    assert "thinking_delta" not in kinds
    assert "artifact_created" in kinds
    assert kinds[-1] == "done"

    artifacts = db.list_artifacts(conversation_id="conv_img")
    assert len(artifacts) == 1
    assert Path(artifacts[0].path).read_bytes() == PNG_1X1
    msgs = db.list_messages("conv_img")
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert msgs[1].thinking is None


@pytest.mark.asyncio
async def test_lean_local_hitl_aprova_e_recusa_antes_de_escrever_no_disco(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    db = store.AppStore(tmp_path / "app.db")
    cfg = config.Config(runtime="vllm")

    step = 0

    async def fake_llama_handler(request: httpx.Request) -> httpx.Response:
        nonlocal step
        step += 1
        if step == 1:
            content = json.dumps(
                {
                    "kind": "tool_call",
                    "tool": "write_file",
                    "arguments": {"path": "hello.py", "content": "print('oi')\n"},
                }
            )
        elif step == 2:
            content = json.dumps({"kind": "final", "answer": "Arquivo criado."})
        elif step == 3:
            content = json.dumps(
                {
                    "kind": "tool_call",
                    "tool": "run_command",
                    "arguments": {"command": "rm -rf /tmp/never", "cwd": ".", "timeout_s": 10},
                }
            )
        else:
            content = json.dumps({"kind": "final", "answer": "Comando cancelado conforme pedido."})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    runner = AgentRunner(
        app_store=db,
        local_manager=local_llm.LocalRuntimeManager(port=4096),
        checkpoints_path=tmp_path / "checkpoints.db",
    )
    transport = httpx.MockTransport(fake_llama_handler)

    # Turno 1: pausa antes de escrever hello.py.
    ev1 = [
        ev
        async for ev in runner.run_turn(
            "conv_hitl",
            "Crie hello.py",
            mode="local",
            workspace=ws,
            cfg=cfg,
            daemon_status=None,
            local_async_transport=transport,
        )
    ]
    apr_ev = next(e for e in ev1 if e.kind == "tool_approval_required")
    assert apr_ev.data["tool"] == "write_file"
    assert "+print('oi')" in (apr_ev.data["diff_preview"] or "")
    assert not (ws / "hello.py").exists()

    # Aprova -> escreve hello.py e finaliza turno.
    ev2 = [
        ev
        async for ev in runner.resume_approval(apr_ev.data["approval_id"], decision="approve")
    ]
    assert (ws / "hello.py").read_text(encoding="utf-8") == "print('oi')\n"
    assert ev2[-1].kind == "done"

    # Turno 2: propõe run_command -> pausa -> usuário recusa -> não executa.
    ev3 = [
        ev
        async for ev in runner.run_turn(
            "conv_hitl",
            "Execute comando perigoso",
            mode="local",
            workspace=ws,
            cfg=cfg,
            daemon_status=None,
            local_async_transport=transport,
        )
    ]
    apr_cmd = next(e for e in ev3 if e.kind == "tool_approval_required")
    assert apr_cmd.data["tool"] == "run_command"
    assert apr_cmd.data["risk_level"] == "confirm_exec"

    ev4 = [
        ev
        async for ev in runner.resume_approval(
            apr_cmd.data["approval_id"], decision="reject", reason="Não rode isso."
        )
    ]
    assert ev4[-1].kind == "done"
    assert "cancelado" in ev4[-1].data["content"].lower()


@pytest.mark.asyncio
async def test_deep_colab_usa_deepagents_e_hitl_para_write_file(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    db = store.AppStore(tmp_path / "app.db")
    cfg = config.Config(runtime="vllm", served_model_name="qwen3.8-27b")

    fake_model = _FakeToolChatModel(
        messages=iter(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "write_file",
                            "args": {"file_path": "/notas.md", "content": "# Notas\n"},
                            "id": "call_deep_1",
                            "type": "tool_call",
                        }
                    ],
                ),
                AIMessage(content="<think>checando</think>Arquivo `/notas.md` gravado."),
            ]
        )
    )

    runner = AgentRunner(
        app_store=db,
        local_manager=local_llm.LocalRuntimeManager(port=4097),
        checkpoints_path=tmp_path / "checkpoints.db",
    )
    ev1 = [
        ev
        async for ev in runner.run_turn(
            "conv_deep",
            "Crie notas.md",
            mode="auto",
            workspace=ws,
            cfg=cfg,
            daemon_status={"worker": {"state": "ready"}},
            colab_model_override=fake_model,
        )
    ]
    assert ev1[0].data["target"] == "colab_chat"
    assert ev1[0].data["profile"] == "deep_colab"
    apr = next(e for e in ev1 if e.kind == "tool_approval_required")
    assert apr.data["tool"] == "write_file"
    assert "+# Notas" in (apr.data["diff_preview"] or "")
    assert not (ws / "notas.md").exists()

    ev2 = [ev async for ev in runner.resume_approval(apr.data["approval_id"], decision="approve")]
    assert (ws / "notas.md").read_text(encoding="utf-8") == "# Notas\n"
    assert ev2[-1].kind == "done"
    assert ev2[-1].data["thinking"] == "checando"
    assert ev2[-1].data["content"] == "Arquivo `/notas.md` gravado."


@pytest.mark.asyncio
async def test_lean_local_sem_thinking_e_barra_alucinacao_em_pasta_vazia(
    tmp_path: Path,
):
    ws = tmp_path / "byom-testes"
    ws.mkdir()
    db = store.AppStore(tmp_path / "app.db")
    cfg = config.Config()
    seen_bodies: list[dict] = []

    async def fake_llama_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["response_format"]["type"] == "json_schema"
        seen_bodies.append(body)
        if len(seen_bodies) == 1:
            msg = {
                "reasoning_content": "Raciocínio ignorado.",
                "content": "<think>Oculto.</think>"
                + json.dumps(
                    {
                        "kind": "final",
                        "answer": "Runtime do Colab com notebooks/HelloWorld.ipynb e README.md.",
                    }
                ),
            }
        else:
            msg = {
                "content": json.dumps(
                    {
                        "kind": "final",
                        "answer": (
                            "Revisei os testes atuais e identifiquei as seguintes "
                            "lacunas de cobertura:\n"
                            "- Integração com Colab\n"
                            "- Execução de Modelos em Diretórios Diferentes"
                        ),
                    }
                ),
            }
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    runner = AgentRunner(
        app_store=db,
        local_manager=local_llm.LocalRuntimeManager(port=4099),
        checkpoints_path=tmp_path / "checkpoints.db",
    )
    events_arch = [
        ev
        async for ev in runner.run_turn(
            "conv_no_think_1",
            "Explique a arquitetura deste workspace e liste os arquivos principais.",
            mode="local",
            workspace=ws,
            cfg=cfg,
            local_async_transport=httpx.MockTransport(fake_llama_handler),
        )
    ]

    kinds_1 = [e.kind for e in events_arch]
    assert "thinking" not in kinds_1
    assert "thinking_delta" not in kinds_1
    assert seen_bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}
    done_1 = events_arch[-1]
    assert done_1.data["thinking"] is None
    assert "vazio no momento" in done_1.data["content"]
    assert "Colab" not in done_1.data["content"]
    assert "notebooks/" not in done_1.data["content"]

    events_tests = [
        ev
        async for ev in runner.run_turn(
            "conv_no_think_2",
            "Revise os testes atuais e aponte lacunas de cobertura.",
            mode="local",
            workspace=ws,
            cfg=cfg,
            local_async_transport=httpx.MockTransport(fake_llama_handler),
        )
    ]
    kinds_2 = [e.kind for e in events_tests]
    assert "thinking" not in kinds_2
    assert "thinking_delta" not in kinds_2
    done_2 = events_tests[-1]
    assert done_2.data["thinking"] is None
    assert "vazio no momento" in done_2.data["content"]
    assert "lacunas de cobertura" not in done_2.data["content"].lower()

    msgs = db.list_messages("conv_no_think_1")
    assert msgs[-1].thinking is None
