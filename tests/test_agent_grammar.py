"""Testes do gerador de JSON Schema discriminado (`byom.agent.grammar`)."""

from __future__ import annotations

import json
from pathlib import Path

from byom import config, local_llm, store
from byom.agent.grammar import build_agent_step_schema, build_lean_system_prompt
from byom.agent.tools import ToolContext, WorkspaceGuard, build_tools


def _has_ref(node: object) -> bool:
    if isinstance(node, dict):
        if "$ref" in node or "$defs" in node:
            return True
        return any(_has_ref(v) for v in node.values())
    if isinstance(node, list):
        return any(_has_ref(i) for i in node)
    return False


def test_build_agent_step_schema_fecha_objetos_e_remove_refs(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    ctx = ToolContext(
        cfg=config.Config(runtime="image"),
        store=store.AppStore(tmp_path / "app.db"),
        conversation_id="c1",
        workspace=WorkspaceGuard(ws),
        local_manager=local_llm.LocalRuntimeManager(),
    )
    tools = build_tools(ctx, profile="lean_local", colab_runtime="image")
    schema = build_agent_step_schema(tools)

    assert "oneOf" in schema
    assert not _has_ref(schema)
    branches = schema["oneOf"]
    assert branches[0]["properties"]["kind"] == {"const": "final"}
    assert branches[0]["additionalProperties"] is False

    tool_names = {b["properties"]["tool"]["const"] for b in branches[1:]}
    assert tool_names == {t.name for t in tools}
    for branch in branches[1:]:
        assert branch["additionalProperties"] is False
        assert branch["properties"]["arguments"]["additionalProperties"] is False
        assert set(branch["required"]) == {"kind", "tool", "arguments"}

    # Garante serialização JSON pura sem referências circulares.
    assert json.dumps(schema)


def test_build_lean_system_prompt_lista_tools_e_regras(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    ctx = ToolContext(
        cfg=config.Config(runtime="image"),
        store=store.AppStore(tmp_path / "app.db"),
        conversation_id="c1",
        workspace=WorkspaceGuard(ws),
        local_manager=local_llm.LocalRuntimeManager(),
    )
    tools = build_tools(ctx, profile="lean_local", colab_runtime="image")
    assert len(tools) <= 5
    prompt = build_lean_system_prompt(
        tools, colab_runtime="image", workspace=ws, today="2026-12-13"
    )

    assert "Você é o Agente Byom." in prompt
    assert "Hoje é 2026-12-13." in prompt
    assert "CONTEXTO" in prompt
    assert "Honestidade" in prompt
    assert "Sigilo" in prompt
    assert "AUTONOMIA" in prompt
    assert "VERIFICAÇÃO (em silêncio, antes de enviar)" in prompt
    assert "CRIAÇÃO DE IMAGENS (BYOM)" in prompt
    assert "generate_image" in prompt
    assert '"kind": "tool_call"' in prompt
    assert "edit_image" in prompt
    assert "fotos/retrato.png" not in prompt
    assert "pasta vazia" in prompt
    assert str(ws) in prompt

    # Workspace populado informa os itens reais e modo offline não menciona Colab/imagem.
    (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
    tools_offline = build_tools(ctx, profile="lean_local", colab_runtime=None)
    assert len(tools_offline) <= 5
    prompt_offline = build_lean_system_prompt(
        tools_offline,
        colab_runtime=None,
        workspace=ws,
        today="2026-12-13",
    )
    assert "main.py" in prompt_offline
    assert "generate_image" not in prompt_offline
    assert "FORMATO OBRIGATÓRIO DE SAÍDA (JSON)" in prompt_offline
    assert '"kind": "tool_call"' in prompt_offline
    assert "You are provided with function signatures" not in prompt_offline
