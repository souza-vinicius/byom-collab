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
    prompt = build_lean_system_prompt(tools, colab_runtime="image", workspace=ws)

    assert "generate_image" in prompt
    assert "edit_image" in prompt
    assert "NUNCA invente" in prompt
    assert str(ws) in prompt
