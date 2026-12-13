"""Roteador de cérebro (Colab vs. modelo local `llama.cpp`) e seleção de perfil."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .. import config, local_llm

BrainMode = Literal["auto", "local", "colab"]
BrainTarget = Literal["colab_chat", "local_llama"]
AgentProfile = Literal["deep_colab", "lean_local"]

CHAT_RUNTIMES = frozenset({"vllm", "llama-cpp", "strata"})


class AgentError(RuntimeError):
    """Erro acionável na execução do agente híbrido."""


@dataclass(frozen=True)
class BrainDecision:
    mode: BrainMode
    target: BrainTarget
    profile: AgentProfile
    model_id: str
    colab_runtime: str | None
    reason: str


def select_brain(
    mode: BrainMode,
    *,
    cfg: config.Config,
    daemon_status: dict[str, Any] | None,
    local_model_id: str = local_llm.DEFAULT_LOCAL_MODEL_ID,
) -> BrainDecision:
    """Seleciona qual cérebro e qual perfil de agente atendem o turno atual."""
    if mode not in ("auto", "local", "colab"):
        raise AgentError(f"Modo de cérebro inválido: {mode!r}; use auto, local ou colab.")

    worker = (daemon_status or {}).get("worker") or {}
    colab_ready = bool(daemon_status and worker.get("state") == "ready")
    colab_is_chat = cfg.runtime in CHAT_RUNTIMES
    active_colab_runtime = cfg.runtime if colab_ready else None

    if mode == "local":
        return BrainDecision(
            mode=mode,
            target="local_llama",
            profile="lean_local",
            model_id=local_model_id,
            colab_runtime=active_colab_runtime,
            reason="Modo local selecionado manualmente pelo usuário.",
        )

    if mode == "colab":
        if not colab_ready:
            raise AgentError(
                "Modo Colab selecionado, mas nenhuma sessão do Colab está pronta no proxy local."
            )
        if not colab_is_chat:
            raise AgentError(
                f"O runtime ativo no Colab ({cfg.runtime}) não gera texto/chat; "
                "use o modo 'auto' ou 'local' para conversar com o modelo local e acionar "
                f"tools de {cfg.runtime}."
            )
        return BrainDecision(
            mode=mode,
            target="colab_chat",
            profile="deep_colab",
            model_id=cfg.served_model_name,
            colab_runtime=cfg.runtime,
            reason=f"Colab pronto com runtime de chat ({cfg.runtime}).",
        )

    # mode == "auto"
    if colab_ready and colab_is_chat:
        return BrainDecision(
            mode=mode,
            target="colab_chat",
            profile="deep_colab",
            model_id=cfg.served_model_name,
            colab_runtime=cfg.runtime,
            reason=f"Colab pronto com runtime de chat ({cfg.runtime}).",
        )

    if colab_ready and not colab_is_chat:
        reason = (
            f"Colab está servindo runtime '{cfg.runtime}' (sem chat de texto); "
            "usando modelo local para conversar e orquestrar tools."
        )
    else:
        reason = "Colab indisponível/offline; usando modelo local llama.cpp."
    return BrainDecision(
        mode=mode,
        target="local_llama",
        profile="lean_local",
        model_id=local_model_id,
        colab_runtime=active_colab_runtime,
        reason=reason,
    )


class BrainRouter:
    """Roteador configurável mantendo o ID padrão de modelo local."""

    def __init__(self, *, default_local_model_id: str = local_llm.DEFAULT_LOCAL_MODEL_ID) -> None:
        self.default_local_model_id = default_local_model_id

    def select(
        self,
        mode: BrainMode,
        *,
        cfg: config.Config,
        daemon_status: dict[str, Any] | None,
        local_model_id: str | None = None,
    ) -> BrainDecision:
        return select_brain(
            mode,
            cfg=cfg,
            daemon_status=daemon_status,
            local_model_id=local_model_id or self.default_local_model_id,
        )
