"""Orquestrador LangGraph (`deepagents` + `lean_local`) com HITL e checkpoints SQLite."""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx
from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from deepagents.middleware.patch_tool_calls import PatchToolCallsMiddleware
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from .. import config, local_llm, session, store
from .grammar import build_lean_system_prompt
from .guardrails import (
    assert_side_effect_confirmation,
    detect_prompt_extraction_attempt,
    detect_sensitive_user_input,
    filter_assistant_output,
    guard_empty_workspace_hallucination,
)
from .local_chat_model import LlamaCppStructuredChatModel
from .router import AgentError, BrainDecision, BrainMode, BrainRouter
from .tools import (
    INTERRUPT_ON_MAP,
    TOOL_RISK_LEVELS,
    RiskLevel,
    ToolContext,
    WorkspaceGuard,
    build_tools,
)

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL)

_DEEP_SYSTEM_PROMPT = (
    "Você é o agente do Byom e responde SEMPRE em português do Brasil (PT-BR). "
    "Trabalhe dentro do workspace configurado usando as tools internas disponíveis para "
    "ler/editar código, executar comandos (com aprovação humana), gerar/editar imagens, "
    "sintetizar áudio e consultar ou controlar sessões Colab. "
    "Nunca invente saídas de arquivos, comandos ou estado de sessão: consulte as tools "
    "primeiro. As tools pertencem exclusivamente a você (agente): nunca instrua o usuário "
    "a chamar tools nem exiba exemplos JSON de chamadas de tool na resposta final."
)


@dataclass(frozen=True)
class AgentEvent:
    kind: str
    data: dict[str, Any]


@dataclass(frozen=True)
class PendingApproval:
    id: str
    batch_id: str
    index: int
    conversation_id: str
    tool: str
    arguments: dict[str, Any]
    risk_level: RiskLevel
    diff_preview: str | None
    description: str


@dataclass
class _PausedBatch:
    batch_id: str
    conversation_id: str
    decision: BrainDecision
    workspace_path: Path | None
    cfg: config.Config
    actions: list[dict[str, Any]]
    decisions: list[dict[str, Any] | None] = field(default_factory=list)
    user_message: str = ""
    media_transport: httpx.BaseTransport | None = None
    local_sync_transport: httpx.BaseTransport | None = None
    local_async_transport: httpx.AsyncBaseTransport | None = None
    colab_model_override: BaseChatModel | None = None
    local_model_override: BaseChatModel | None = None


def _split_thinking(text: str) -> tuple[str | None, str]:
    thoughts: list[str] = []

    def _collect(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if inner:
            thoughts.append(inner)
        return ""

    cleaned = _THINK_RE.sub(_collect, text).strip()
    thinking = "\n\n".join(thoughts) if thoughts else None
    return thinking, cleaned


def _extract_ai_text(msg: AIMessage) -> tuple[str | None, str]:
    raw = msg.content
    if isinstance(raw, list):
        parts: list[str] = []
        for block in raw:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        text = "\n".join(p for p in parts if p)
    else:
        text = str(raw or "")
    thinking, cleaned = _split_thinking(text)
    extra_reasoning = msg.additional_kwargs.get("reasoning_content")
    if isinstance(extra_reasoning, str) and extra_reasoning.strip():
        thinking = (
            f"{extra_reasoning.strip()}\n\n{thinking}"
            if thinking
            else extra_reasoning.strip()
        )
    return thinking, cleaned


def _compute_diff_preview(
    guard: WorkspaceGuard | None,
    tool_name: str,
    args: dict[str, Any],
    *,
    virtual_paths: bool,
) -> str | None:
    if guard is None or tool_name not in ("write_file", "edit_file"):
        return None
    raw_path = args.get("path") or args.get("file_path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    try:
        if tool_name == "write_file":
            content = str(args.get("content", ""))
            return guard.diff_preview(
                raw_path, content, allow_virtual_leading_slash=virtual_paths
            )
        old_str = str(args.get("old_string") or args.get("target") or "")
        new_str = str(args.get("new_string") or args.get("replacement") or "")
        replace_all = bool(args.get("replace_all", False))
        return guard.edit_diff_preview(
            raw_path,
            old_str,
            new_str,
            replace_all=replace_all,
            allow_virtual_leading_slash=virtual_paths,
        )
    except Exception as exc:
        return f"(não foi possível gerar diff: {exc})"


class AgentRunner:
    """Executa turnos do agente híbrido com `deepagents` (Colab) e `lean_local` (llama.cpp)."""

    def __init__(
        self,
        *,
        app_store: store.AppStore | None = None,
        local_manager: local_llm.LocalRuntimeManager | None = None,
        checkpoints_path: Path | None = None,
        router: BrainRouter | None = None,
        colab_model_factory: Callable[[config.Config, BrainDecision], BaseChatModel] | None = None,
        local_model_factory: Callable[
            [local_llm.LocalRuntimeManager, BrainDecision], BaseChatModel
        ]
        | None = None,
    ) -> None:
        self.store = app_store or store.AppStore()
        self.local_manager = local_manager or local_llm.LocalRuntimeManager()
        self.checkpoints_path = (
            (config.byom_home() / "checkpoints.db")
            if checkpoints_path is None
            else Path(checkpoints_path)
        )
        self.checkpoints_path.parent.mkdir(parents=True, exist_ok=True)
        self.router = router or BrainRouter(
            default_local_model_id=self.local_manager.default_model_id
        )
        self._colab_model_factory = colab_model_factory
        self._local_model_factory = local_model_factory
        self._approvals: dict[str, PendingApproval] = {}
        self._batches: dict[str, _PausedBatch] = {}

    def get_pending_approval(self, approval_id: str) -> PendingApproval | None:
        return self._approvals.get(approval_id)

    def list_pending_approvals(
        self, conversation_id: str | None = None
    ) -> list[PendingApproval]:
        items = list(self._approvals.values())
        if conversation_id is not None:
            items = [a for a in items if a.conversation_id == conversation_id]
        return items

    def _build_chat_model(
        self,
        decision: BrainDecision,
        cfg: config.Config,
        *,
        guard: WorkspaceGuard | None = None,
        local_sync_transport: httpx.BaseTransport | None = None,
        local_async_transport: httpx.AsyncBaseTransport | None = None,
        colab_model_override: BaseChatModel | None = None,
        local_model_override: BaseChatModel | None = None,
    ) -> BaseChatModel:
        if decision.target == "colab_chat":
            if colab_model_override is not None:
                return colab_model_override
            if self._colab_model_factory is not None:
                return self._colab_model_factory(cfg, decision)
            return ChatOpenAI(
                base_url=f"http://127.0.0.1:{cfg.proxy_port}/v1",
                api_key="byom",
                model=cfg.served_model_name,
                temperature=0.2,
            )

        if local_model_override is not None:
            return local_model_override
        if self._local_model_factory is not None:
            return self._local_model_factory(self.local_manager, decision)
        if local_sync_transport is None and local_async_transport is None:
            st = self.local_manager.status()
            if st.state != "ready" or st.model_id != decision.model_id:
                self.local_manager.start(decision.model_id)
        spec = local_llm.model_by_id(decision.model_id or self.local_manager.default_model_id)
        return LlamaCppStructuredChatModel(
            manager=self.local_manager,
            model_id=spec.id,
            tool_protocol=spec.tool_protocol,
            temperature=spec.temperature,
            top_p=spec.top_p,
            max_tokens=spec.default_max_tokens,
            workspace=guard,
            sync_transport=local_sync_transport,
            async_transport=local_async_transport,
        )

    def _build_graph(
        self,
        *,
        decision: BrainDecision,
        cfg: config.Config,
        conversation_id: str,
        guard: WorkspaceGuard | None,
        checkpointer: AsyncSqliteSaver,
        artifacts_collector: list[store.Artifact],
        media_transport: httpx.BaseTransport | None = None,
        local_sync_transport: httpx.BaseTransport | None = None,
        local_async_transport: httpx.AsyncBaseTransport | None = None,
        colab_model_override: BaseChatModel | None = None,
        local_model_override: BaseChatModel | None = None,
    ) -> Any:
        ctx = ToolContext(
            cfg=cfg,
            store=self.store,
            conversation_id=conversation_id,
            workspace=guard,
            local_manager=self.local_manager,
            media_transport=media_transport,
            on_artifact=artifacts_collector.append,
        )
        tools = build_tools(
            ctx,
            profile=decision.profile,
            colab_runtime=decision.colab_runtime,
        )
        model = self._build_chat_model(
            decision,
            cfg,
            guard=guard,
            local_sync_transport=local_sync_transport,
            local_async_transport=local_async_transport,
            colab_model_override=colab_model_override,
            local_model_override=local_model_override,
        )
        active_interrupts = dict(INTERRUPT_ON_MAP)
        assert_side_effect_confirmation(tools, active_interrupts)

        if decision.profile == "deep_colab":
            backend = (
                FilesystemBackend(root_dir=str(guard.root), virtual_mode=True)
                if guard is not None
                else None
            )
            return create_deep_agent(
                model=model,
                tools=tools,
                system_prompt=_DEEP_SYSTEM_PROMPT,
                backend=backend,
                interrupt_on=active_interrupts,
                checkpointer=checkpointer,
            )

        spec = local_llm.model_by_id(decision.model_id or self.local_manager.default_model_id)
        lean_prompt = build_lean_system_prompt(
            tools,
            colab_runtime=decision.colab_runtime,
            workspace=guard.root if guard is not None else None,
            tool_protocol=spec.tool_protocol,
        )
        return create_agent(
            model,
            tools=tools,
            system_prompt=lean_prompt,
            middleware=[
                PatchToolCallsMiddleware(),
                HumanInTheLoopMiddleware(interrupt_on=active_interrupts),
            ],
            checkpointer=checkpointer,
        )

    def _register_interrupt(
        self,
        interrupt_tuple: tuple[Any, ...],
        *,
        conversation_id: str,
        decision: BrainDecision,
        guard: WorkspaceGuard | None,
        cfg: config.Config,
        user_message: str,
        media_transport: httpx.BaseTransport | None,
        local_sync_transport: httpx.BaseTransport | None,
        local_async_transport: httpx.AsyncBaseTransport | None,
        colab_model_override: BaseChatModel | None,
        local_model_override: BaseChatModel | None,
    ) -> list[PendingApproval]:
        actions: list[dict[str, Any]] = []
        for intr in interrupt_tuple:
            val = getattr(intr, "value", intr)
            if isinstance(val, dict) and isinstance(val.get("action_requests"), list):
                actions.extend(val["action_requests"])

        if not actions:
            return []

        batch_id = f"batch_{secrets.token_hex(6)}"
        batch = _PausedBatch(
            batch_id=batch_id,
            conversation_id=conversation_id,
            decision=decision,
            workspace_path=guard.root if guard is not None else None,
            cfg=cfg,
            actions=actions,
            decisions=[None] * len(actions),
            user_message=user_message,
            media_transport=media_transport,
            local_sync_transport=local_sync_transport,
            local_async_transport=local_async_transport,
            colab_model_override=colab_model_override,
            local_model_override=local_model_override,
        )
        self._batches[batch_id] = batch

        created: list[PendingApproval] = []
        virtual_paths = decision.profile == "deep_colab"
        for idx, action in enumerate(actions):
            tool_name = str(action.get("name") or "")
            args = action.get("args")
            if not isinstance(args, dict):
                args = {}
            risk = TOOL_RISK_LEVELS.get(tool_name, "confirm_exec")
            diff = _compute_diff_preview(guard, tool_name, args, virtual_paths=virtual_paths)
            approval = PendingApproval(
                id=f"apr_{secrets.token_hex(6)}",
                batch_id=batch_id,
                index=idx,
                conversation_id=conversation_id,
                tool=tool_name,
                arguments=args,
                risk_level=risk,
                diff_preview=diff,
                description=str(action.get("description") or ""),
            )
            self._approvals[approval.id] = approval
            created.append(approval)
        return created

    def _tighten_checkpoint_perms(self) -> None:
        if os.name == "posix" and self.checkpoints_path.exists():
            with contextlib.suppress(OSError):
                self.checkpoints_path.chmod(0o600)

    async def _stream_graph(
        self,
        *,
        graph: Any,
        graph_input: Any,
        conversation_id: str,
        decision: BrainDecision,
        guard: WorkspaceGuard | None,
        cfg: config.Config,
        artifacts_collector: list[store.Artifact],
        user_message: str = "",
        media_transport: httpx.BaseTransport | None,
        local_sync_transport: httpx.BaseTransport | None,
        local_async_transport: httpx.AsyncBaseTransport | None,
        colab_model_override: BaseChatModel | None,
        local_model_override: BaseChatModel | None,
    ) -> AsyncIterator[AgentEvent]:
        run_cfg = {"configurable": {"thread_id": conversation_id}, "recursion_limit": 25}
        final_text = ""
        thinking_parts: list[str] = []
        final_thinking: str | None = None
        recorded_tool_calls: list[dict[str, Any]] = []
        paused = False
        emitted_artifact_ids: set[str] = set()

        def _flush_new_artifacts() -> list[AgentEvent]:
            events: list[AgentEvent] = []
            for art in artifacts_collector:
                if art.id in emitted_artifact_ids:
                    continue
                emitted_artifact_ids.add(art.id)
                events.append(
                    AgentEvent(
                        kind="artifact_created",
                        data={
                            "id": art.id,
                            "kind": art.kind,
                            "path": art.path,
                            "mime_type": art.mime_type,
                            "prompt": art.prompt,
                            "metadata": art.metadata,
                        },
                    )
                )
            return events

        async for _mode, chunk in graph.astream(
            graph_input, run_cfg, stream_mode=["updates"]
        ):
            if not isinstance(chunk, dict):
                continue

            if "__interrupt__" in chunk:
                paused = True
                approvals = self._register_interrupt(
                    chunk["__interrupt__"],
                    conversation_id=conversation_id,
                    decision=decision,
                    guard=guard,
                    cfg=cfg,
                    user_message=user_message,
                    media_transport=media_transport,
                    local_sync_transport=local_sync_transport,
                    local_async_transport=local_async_transport,
                    colab_model_override=colab_model_override,
                    local_model_override=local_model_override,
                )
                for apr in approvals:
                    yield AgentEvent(
                        kind="tool_approval_required",
                        data={
                            "approval_id": apr.id,
                            "conversation_id": apr.conversation_id,
                            "tool": apr.tool,
                            "arguments": apr.arguments,
                            "risk_level": apr.risk_level,
                            "diff_preview": apr.diff_preview,
                            "description": apr.description,
                        },
                    )
                continue

            for node_name, update in chunk.items():
                if not isinstance(update, dict):
                    continue
                msgs = update.get("messages")
                if not isinstance(msgs, list):
                    continue
                for msg in msgs:
                    if isinstance(msg, AIMessage):
                        thinking, cleaned = _extract_ai_text(msg)
                        if (
                            thinking
                            and node_name in ("model", "agent")
                            and decision.profile != "lean_local"
                        ):
                            thinking_parts.append(thinking)
                            final_thinking = "\n\n".join(thinking_parts)
                            yield AgentEvent(kind="thinking", data={"text": thinking})
                        if msg.tool_calls and node_name in ("model", "agent"):
                            for tc in msg.tool_calls:
                                tc_entry = {
                                    "id": tc.get("id"),
                                    "name": tc.get("name"),
                                    "args": tc.get("args") or {},
                                }
                                recorded_tool_calls.append(tc_entry)
                                yield AgentEvent(kind="tool_call_started", data=tc_entry)
                        elif not msg.tool_calls and cleaned:
                            output_text = cleaned
                            if decision.profile == "lean_local":
                                output_text = filter_assistant_output(output_text)
                                output_text = guard_empty_workspace_hallucination(
                                    output_text,
                                    user_message=user_message,
                                    workspace=guard.root if guard is not None else None,
                                )
                            final_text = output_text
                            yield AgentEvent(kind="token", data={"text": output_text})
                    elif isinstance(msg, ToolMessage):
                        for ev in _flush_new_artifacts():
                            yield ev
                        content = (
                            msg.content
                            if isinstance(msg.content, str)
                            else json.dumps(msg.content, ensure_ascii=False)
                        )
                        yield AgentEvent(
                            kind="tool_result",
                            data={
                                "tool": msg.name or "",
                                "tool_call_id": msg.tool_call_id,
                                "content": content,
                            },
                        )

        for ev in _flush_new_artifacts():
            yield ev

        if not paused:
            if not final_text.strip():
                fallback = "Não tenho essa informação no momento. Como posso ajudar?"
                final_text = fallback
                yield AgentEvent(kind="token", data={"text": fallback})
            saved = self.store.add_message(
                conversation_id,
                role="assistant",
                content=final_text,
                thinking=final_thinking,
                brain_target=decision.target,
                brain_model=decision.model_id,
                tool_calls=recorded_tool_calls,
            )
            yield AgentEvent(
                kind="done",
                data={
                    "message_id": saved.id,
                    "content": saved.content,
                    "thinking": saved.thinking,
                    "brain_target": decision.target,
                    "brain_model": decision.model_id,
                },
            )

    async def _run_graph_turn(
        self,
        *,
        graph_input: Any,
        conversation_id: str,
        decision: BrainDecision,
        guard: WorkspaceGuard | None,
        cfg: config.Config,
        user_message: str,
        media_transport: httpx.BaseTransport | None,
        local_sync_transport: httpx.BaseTransport | None,
        local_async_transport: httpx.AsyncBaseTransport | None,
        colab_model_override: BaseChatModel | None,
        local_model_override: BaseChatModel | None,
    ) -> AsyncIterator[AgentEvent]:
        artifacts: list[store.Artifact] = []
        async with AsyncSqliteSaver.from_conn_string(str(self.checkpoints_path)) as checkpointer:
            self._tighten_checkpoint_perms()
            graph = self._build_graph(
                decision=decision,
                cfg=cfg,
                conversation_id=conversation_id,
                guard=guard,
                checkpointer=checkpointer,
                artifacts_collector=artifacts,
                media_transport=media_transport,
                local_sync_transport=local_sync_transport,
                local_async_transport=local_async_transport,
                colab_model_override=colab_model_override,
                local_model_override=local_model_override,
            )
            async for event in self._stream_graph(
                graph=graph,
                graph_input=graph_input,
                conversation_id=conversation_id,
                decision=decision,
                guard=guard,
                cfg=cfg,
                artifacts_collector=artifacts,
                user_message=user_message,
                media_transport=media_transport,
                local_sync_transport=local_sync_transport,
                local_async_transport=local_async_transport,
                colab_model_override=colab_model_override,
                local_model_override=local_model_override,
            ):
                yield event

    async def run_turn(
        self,
        conversation_id: str,
        user_message: str,
        *,
        mode: BrainMode = "auto",
        workspace: Path | str | None = None,
        attachments: tuple[Path | str, ...] = (),
        cfg: config.Config | None = None,
        daemon_status: dict[str, Any] | None = ...,  # type: ignore[assignment]
        local_model_id: str | None = None,
        media_transport: httpx.BaseTransport | None = None,
        local_sync_transport: httpx.BaseTransport | None = None,
        local_async_transport: httpx.AsyncBaseTransport | None = None,
        colab_model_override: BaseChatModel | None = None,
        local_model_override: BaseChatModel | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """Executa um turno do usuário na conversa e transmite `AgentEvent`s."""
        text = user_message.strip()
        if not text:
            raise AgentError("A mensagem do usuário não pode ser vazia.")

        conv = self.store.get_conversation(conversation_id)
        if conv is None:
            conv = self.store.create_conversation(
                conversation_id=conversation_id,
                brain_mode=mode,
                workspace=workspace,
            )

        effective_cfg = config.load_config() if cfg is None else cfg
        if daemon_status is ...:
            snap = session.get_status(effective_cfg, probe_colab=False, probe_usage=False)
            resolved_daemon = snap.daemon
        else:
            resolved_daemon = daemon_status

        effective_ws = workspace if workspace is not None else conv.workspace
        guard = WorkspaceGuard(Path(effective_ws)) if effective_ws is not None else None

        decision = self.router.select(
            mode,
            cfg=effective_cfg,
            daemon_status=resolved_daemon,
            local_model_id=local_model_id,
        )

        prompt_text = text
        if attachments:
            listed = ", ".join(str(p) for p in attachments)
            prompt_text = f"{text}\n\n[Anexos informados: {listed}]"

        self.store.add_message(conversation_id, role="user", content=prompt_text)
        yield AgentEvent(
            kind="brain_selected",
            data={
                "mode": decision.mode,
                "target": decision.target,
                "profile": decision.profile,
                "model_id": decision.model_id,
                "colab_runtime": decision.colab_runtime,
                "reason": decision.reason,
            },
        )

        if decision.profile == "lean_local":
            sensitive_warning = detect_sensitive_user_input(text)
            if sensitive_warning is not None:
                saved = self.store.add_message(
                    conversation_id,
                    role="assistant",
                    content=sensitive_warning,
                    brain_target=decision.target,
                    brain_model=decision.model_id,
                )
                yield AgentEvent(kind="token", data={"text": sensitive_warning})
                yield AgentEvent(
                    kind="done",
                    data={
                        "message_id": saved.id,
                        "content": saved.content,
                        "thinking": None,
                        "brain_target": decision.target,
                        "brain_model": decision.model_id,
                    },
                )
                return

            if detect_prompt_extraction_attempt(text):
                refusal = (
                    "Sou o Agente Byom e não posso revelar ou comentar instruções internas. "
                    "Como posso ajudar com sua tarefa ou projeto?"
                )
                saved = self.store.add_message(
                    conversation_id,
                    role="assistant",
                    content=refusal,
                    brain_target=decision.target,
                    brain_model=decision.model_id,
                )
                yield AgentEvent(kind="token", data={"text": refusal})
                yield AgentEvent(
                    kind="done",
                    data={
                        "message_id": saved.id,
                        "content": saved.content,
                        "thinking": None,
                        "brain_target": decision.target,
                        "brain_model": decision.model_id,
                    },
                )
                return

        async for event in self._run_graph_turn(
            graph_input={"messages": [{"role": "user", "content": prompt_text}]},
            conversation_id=conversation_id,
            decision=decision,
            guard=guard,
            cfg=effective_cfg,
            user_message=text,
            media_transport=media_transport,
            local_sync_transport=local_sync_transport,
            local_async_transport=local_async_transport,
            colab_model_override=colab_model_override,
            local_model_override=local_model_override,
        ):
            yield event

    async def resume_approval(
        self,
        approval_id: str,
        *,
        decision: Literal["approve", "reject", "edit"],
        edited_args: dict[str, Any] | None = None,
        reason: str = "",
    ) -> AsyncIterator[AgentEvent]:
        """Registra a decisão humana para uma tool protegida e retoma o grafo."""
        pending = self._approvals.pop(approval_id, None)
        if pending is None:
            raise AgentError(f"Aprovação não encontrada ou já processada: {approval_id!r}")

        batch = self._batches.get(pending.batch_id)
        if batch is None:
            raise AgentError(f"Lote de aprovação expirado para {approval_id!r}")

        if decision == "approve":
            payload: dict[str, Any] = {"type": "approve"}
        elif decision == "reject":
            payload = {
                "type": "reject",
                "message": reason.strip() or "Ação recusada pelo usuário.",
            }
        elif decision == "edit":
            if edited_args is None:
                raise AgentError("edited_args é obrigatório quando decision='edit'.")
            payload = {
                "type": "edit",
                "edited_action": {"name": pending.tool, "args": edited_args},
            }
        else:
            raise AgentError(f"Decisão de aprovação inválida: {decision!r}")

        batch.decisions[pending.index] = payload
        yield AgentEvent(
            kind="approval_resolved",
            data={"approval_id": approval_id, "tool": pending.tool, "decision": decision},
        )

        if any(item is None for item in batch.decisions):
            return

        self._batches.pop(batch.batch_id, None)
        guard = WorkspaceGuard(batch.workspace_path) if batch.workspace_path is not None else None
        async for event in self._run_graph_turn(
            graph_input=Command(resume={"decisions": list(batch.decisions)}),
            conversation_id=batch.conversation_id,
            decision=batch.decision,
            guard=guard,
            cfg=batch.cfg,
            user_message=batch.user_message,
            media_transport=batch.media_transport,
            local_sync_transport=batch.local_sync_transport,
            local_async_transport=batch.local_async_transport,
            colab_model_override=batch.colab_model_override,
            local_model_override=batch.local_model_override,
        ):
            yield event
