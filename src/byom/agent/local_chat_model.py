"""Adaptador LangChain `BaseChatModel` com saída estruturada para `llama.cpp`."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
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
from .grammar import build_agent_step_schema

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
            text = _serialize_content(msg.content)
            converted.append(
                {
                    "role": "user",
                    "content": f"[Resultado da tool {name}]: {text}",
                }
            )
        else:
            converted.append({"role": "user", "content": _serialize_content(msg.content)})
    return converted


def _completion_to_result(data: dict[str, Any], timings: dict[str, Any]) -> ChatResult:
    kind = data.get("kind")
    if kind == "tool_call":
        tool_name = str(data.get("tool") or "")
        args = data.get("arguments")
        if not isinstance(args, dict):
            args = {}
        msg = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": tool_name,
                    "args": args,
                    "id": f"call_{uuid4().hex[:12]}",
                    "type": "tool_call",
                }
            ],
            additional_kwargs={"timings": timings},
        )
    else:
        answer = str(data.get("answer") or "")
        msg = AIMessage(content=answer, additional_kwargs={"timings": timings})
    return ChatResult(generations=[ChatGeneration(message=msg)])


class LlamaCppStructuredChatModel(BaseChatModel):
    """`BaseChatModel` que força chamadas de tool válidas via `json_schema` no `llama-server`."""

    manager: Any
    model_id: str | None = None
    temperature: float = 0.0
    max_tokens: int = 512
    bound_tools: list[BaseTool] = Field(default_factory=list)
    step_schema: dict[str, Any] = Field(default_factory=lambda: dict(_FINAL_ONLY_SCHEMA))
    sync_transport: httpx.BaseTransport | None = None
    async_transport: httpx.AsyncBaseTransport | None = None

    @property
    def _llm_type(self) -> str:
        return "byom-llama-cpp-structured"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, BaseMessage]:
        resolved = [t for t in tools if isinstance(t, BaseTool)]
        schema = build_agent_step_schema(resolved)
        return self.model_copy(update={"bound_tools": resolved, "step_schema": schema})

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
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            transport=self.sync_transport,
        )
        return _completion_to_result(completion.data, completion.timings)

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
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            transport=self.async_transport,
        )
        return _completion_to_result(completion.data, completion.timings)
