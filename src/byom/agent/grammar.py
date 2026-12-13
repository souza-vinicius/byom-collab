"""Geração de JSON Schema discriminado (`oneOf`) e prompt enxuto para 2B–3B."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool


def _resolve_refs(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, list):
        return [_resolve_refs(item, defs) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        ref = str(node["$ref"])
        name = ref.split("/")[-1]
        if name in defs:
            resolved = _resolve_refs(defs[name], defs)
            extra = {k: v for k, v in node.items() if k != "$ref"}
            if extra and isinstance(resolved, dict):
                return {**resolved, **_resolve_refs(extra, defs)}
            return resolved
    return {
        k: _resolve_refs(v, defs)
        for k, v in node.items()
        if k not in ("$defs", "definitions", "title", "default")
    }


def _enforce_strict_objects(node: Any) -> Any:
    if isinstance(node, list):
        return [_enforce_strict_objects(item) for item in node]
    if not isinstance(node, dict):
        return node
    updated: dict[str, Any] = {k: _enforce_strict_objects(v) for k, v in node.items()}
    if updated.get("type") == "object" or "properties" in updated:
        updated.setdefault("type", "object")
        props = updated.get("properties")
        if not isinstance(props, dict):
            props = {}
            updated["properties"] = props
        updated["additionalProperties"] = False
        updated["required"] = list(props.keys())
    return updated


def flatten_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve `$defs`/`$ref` e fecha objetos (`additionalProperties=False`) para GBNF."""
    defs: dict[str, Any] = {}
    for key in ("$defs", "definitions"):
        raw = schema.get(key)
        if isinstance(raw, dict):
            defs.update(raw)
    resolved = _resolve_refs(schema, defs)
    strict = _enforce_strict_objects(resolved)
    assert isinstance(strict, dict)
    return strict


def _tool_args_schema(tool: BaseTool) -> dict[str, Any]:
    schema: dict[str, Any]
    args_schema = getattr(tool, "args_schema", None)
    if args_schema is not None and hasattr(args_schema, "model_json_schema"):
        schema = args_schema.model_json_schema()
    elif isinstance(args_schema, dict):
        schema = dict(args_schema)
    elif hasattr(tool, "tool_call_schema") and hasattr(tool.tool_call_schema, "model_json_schema"):
        schema = tool.tool_call_schema.model_json_schema()
    else:
        schema = {"type": "object", "properties": {}}
    return flatten_json_schema(schema)


def build_agent_step_schema(tools: Sequence[BaseTool]) -> dict[str, Any]:
    """Monta schema `oneOf` unindo resposta `final` e uma variante estrita por tool."""
    branches: list[dict[str, Any]] = [
        {
            "type": "object",
            "properties": {
                "kind": {"const": "final"},
                "answer": {"type": "string", "minLength": 1},
            },
            "required": ["kind", "answer"],
            "additionalProperties": False,
        }
    ]
    for tool in tools:
        branches.append(
            {
                "type": "object",
                "properties": {
                    "kind": {"const": "tool_call"},
                    "tool": {"const": tool.name},
                    "arguments": _tool_args_schema(tool),
                },
                "required": ["kind", "tool", "arguments"],
                "additionalProperties": False,
            }
        )
    return {"oneOf": branches}


def build_lean_system_prompt(
    tools: Sequence[BaseTool],
    *,
    colab_runtime: str | None,
    workspace: Path | None,
) -> str:
    """Prompt curto e direto em PT-BR para modelos locais de 2B–3B."""
    lines = [
        "Você é o assistente local do Byom. Responda SOMENTE em JSON válido conforme o schema.",
        "Regras obrigatórias:",
        "- NUNCA invente ou presuma estado do Colab, arquivos ou saídas de comando; "
        "chame a tool correspondente primeiro.",
        "- Preserve exatamente os caminhos completos informados pelo usuário "
        "(ex.: `fotos/retrato.png`).",
        "- Use kind='tool_call' para executar uma ação com as tools abaixo.",
        "- Use kind='final' com 'answer' quando já tiver a resposta final ou for conversa geral.",
    ]
    if colab_runtime:
        lines.append(f"- Sessão Colab ativa com runtime '{colab_runtime}'.")
    else:
        lines.append("- Nenhuma sessão Colab ativa no momento.")
    if workspace is not None:
        lines.append(f"- Workspace ativo: {workspace}")

    if tools:
        lines.append("\nTools disponíveis:")
        for tool in tools:
            desc = (tool.description or "").strip().splitlines()[0]
            lines.append(f"- {tool.name}: {desc}")
    return "\n".join(lines)
