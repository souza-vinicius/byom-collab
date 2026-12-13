"""Adaptador LangChain `BaseChatModel` com validação estrita e tool calling para `llama.cpp`."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, Literal
from uuid import uuid4

import httpx
from langchain_core.callbacks import (
    AsyncCallbackManagerForLLMRun,
    CallbackManagerForLLMRun,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import Field

from .. import local_llm
from .grammar import build_agent_step_schema, tools_to_openai_specs
from .guardrails import sanitize_tool_output, validate_tool_call

_FINAL_ONLY_SCHEMA: dict[str, Any] = build_agent_step_schema(())


def _serialize_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "\n".join(p for p in parts if p)
    return str(content)


def _langchain_to_llama_messages(messages: list[BaseMessage]) -> list[dict[str, str]]:
    converted: list[dict[str, str]] = []
    for msg in messages:
        if isinstance(msg, SystemMessage):
            converted.append({"role": "system", "content": _serialize_content(msg.content)})
        elif isinstance(msg, HumanMessage):
            converted.append({"role": "user", "content": _serialize_content(msg.content)})
        elif isinstance(msg, AIMessage):
            if msg.tool_calls:
                first = msg.tool_calls[0]
                body = json.dumps(
                    {
                        "kind": "tool_call",
                        "tool": first["name"],
                        "arguments": first.get("args") or {},
                    },
                    ensure_ascii=False,
                )
            else:
                body = json.dumps(
                    {"kind": "final", "answer": _serialize_content(msg.content)},
                    ensure_ascii=False,
                )
            converted.append({"role": "assistant", "content": body})
        elif isinstance(msg, ToolMessage):
            name = msg.name or "tool"
            text = sanitize_tool_output(name, _serialize_content(msg.content))
            converted.append({"role": "user", "content": text})
        else:
            converted.append({"role": "user", "content": _serialize_content(msg.content)})
    return converted


def _structured_to_result(
    completion: local_llm.StructuredCompletion,
    *,
    allowed_tools: dict[str, BaseTool],
    workspace: Any = None,
) -> ChatResult:
    data = completion.data
    kind = data.get("kind")
    extra: dict[str, Any] = {"timings": completion.timings}

    if kind == "tool_call":
        tool_name = str(data.get("tool") or "")
        check = validate_tool_call(
            tool_name,
            data.get("arguments"),
            allowed_tools=allowed_tools,
            workspace=workspace,
        )
        if check.valid:
            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": tool_name,
                        "args": check.normalized_args,
                        "id": f"call_{uuid4().hex[:12]}",
                        "type": "tool_call",
                    }
                ],
                additional_kwargs=extra,
            )
            return ChatResult(generations=[ChatGeneration(message=msg)])
        msg = AIMessage(
            content=(
                "Não foi possível validar os dados para executar essa ação. "
                "Pode informar exatamente o caminho ou valor desejado?"
            ),
            additional_kwargs=extra,
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])

    if kind == "final":
        msg = AIMessage(content=str(data.get("answer") or ""), additional_kwargs=extra)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    msg = AIMessage(content=completion.raw_text, additional_kwargs=extra)
    return ChatResult(generations=[ChatGeneration(message=msg)])


class LlamaCppStructuredChatModel(BaseChatModel):
    """`BaseChatModel` com allowlist, validação estrita e inferência direta para `llama-server`."""

    manager: Any
    model_id: str | None = None
    tool_protocol: Literal["openai_tools", "xml_tools"] = "openai_tools"
    temperature: float = 0.2
    top_p: float = 0.9
    max_tokens: int = 1024
    workspace: Any = None
    bound_tools: list[BaseTool] = Field(default_factory=list)
    openai_tools: list[dict[str, Any]] = Field(default_factory=list)
    step_schema: dict[str, Any] = Field(default_factory=lambda: dict(_FINAL_ONLY_SCHEMA))
    sync_transport: httpx.BaseTransport | None = None
    async_transport: httpx.AsyncBaseTransport | None = None

    @property
    def _llm_type(self) -> str:
        return "byom-llama-cpp"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, BaseMessage]:
        resolved = [t for t in tools if isinstance(t, BaseTool)]
        schema = build_agent_step_schema(resolved)
        specs = tools_to_openai_specs(resolved)
        return self.model_copy(
            update={
                "bound_tools": resolved,
                "openai_tools": specs,
                "step_schema": schema,
            }
        )

    def _allowed_tools_map(self) -> dict[str, BaseTool]:
        return {t.name: t for t in self.bound_tools}

    def _allowed_tool_names(self) -> set[str] | None:
        if not self.bound_tools:
            return None
        return {t.name for t in self.bound_tools}

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        llama_msgs = _langchain_to_llama_messages(messages)
        mgr: local_llm.LocalRuntimeManager = self.manager
        completion = mgr.complete_structured(
            llama_msgs,
            self.step_schema,
            schema_name="byom_agent_step",
            model_id=self.model_id,
            temperature=self.temperature,
            top_p=self.top_p,
            max_tokens=self.max_tokens,
            transport=self.sync_transport,
        )
        return _structured_to_result(
            completion,
            allowed_tools=self._allowed_tools_map(),
            workspace=self.workspace,
        )

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        llama_msgs = _langchain_to_llama_messages(messages)
        mgr: local_llm.LocalRuntimeManager = self.manager
        completion = await mgr.acomplete_structured(
            llama_msgs,
            self.step_schema,
            schema_name="byom_agent_step",
            model_id=self.model_id,
            temperature=self.temperature,
            top_p=self.top_p,
            max_tokens=self.max_tokens,
            transport=self.async_transport,
        )
        return _structured_to_result(
            completion,
            allowed_tools=self._allowed_tools_map(),
            workspace=self.workspace,
        )
