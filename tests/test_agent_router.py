"""Testes do roteador híbrido (`byom.agent.router`)."""

from __future__ import annotations

import pytest

from byom import config
from byom.agent import AgentError, select_brain


def _cfg(runtime: str, *, model_name: str = "qwen3.8-27b") -> config.Config:
    return config.Config(runtime=runtime, served_model_name=model_name)


def _ready() -> dict:
    return {"worker": {"state": "ready"}}


def test_auto_usa_deep_colab_quando_colab_esta_pronto_em_chat():
    for runtime in ("vllm", "llama-cpp", "strata"):
        dec = select_brain(
            "auto",
            cfg=_cfg(runtime),
            daemon_status=_ready(),
            local_model_id="qwen3.5-2b-q4km",
        )
        assert dec.target == "colab_chat"
        assert dec.profile == "deep_colab"
        assert dec.model_id == "qwen3.8-27b"
        assert dec.colab_runtime == runtime


def test_auto_cai_para_lean_local_em_runtime_image_tts_ou_offline():
    for runtime in ("image", "tts"):
        dec = select_brain(
            "auto",
            cfg=_cfg(runtime),
            daemon_status=_ready(),
            local_model_id="qwen3.5-2b-q4km",
        )
        assert dec.target == "local_llama"
        assert dec.profile == "lean_local"
        assert dec.model_id == "qwen3.5-2b-q4km"
        assert dec.colab_runtime == runtime
        assert runtime in dec.reason

    offline = select_brain(
        "auto",
        cfg=_cfg("vllm"),
        daemon_status=None,
        local_model_id="smollm3-3b-q4km",
    )
    assert offline.target == "local_llama"
    assert offline.profile == "lean_local"
    assert offline.model_id == "smollm3-3b-q4km"
    assert offline.colab_runtime is None


def test_modo_local_forca_local_mesmo_com_colab_pronto():
    dec = select_brain(
        "local",
        cfg=_cfg("vllm"),
        daemon_status=_ready(),
        local_model_id="smollm3-3b-q4km",
    )
    assert dec.target == "local_llama"
    assert dec.profile == "lean_local"
    assert dec.model_id == "smollm3-3b-q4km"
    assert dec.colab_runtime == "vllm"


def test_modo_colab_recusa_quando_offline_ou_nao_chat():
    with pytest.raises(AgentError, match="nenhuma sessão"):
        select_brain("colab", cfg=_cfg("vllm"), daemon_status=None)

    with pytest.raises(AgentError, match="image"):
        select_brain("colab", cfg=_cfg("image"), daemon_status=_ready())
