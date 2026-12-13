"""Fornecedor do modelo e publicador dos pesos no catálogo e em `session`.

O fornecedor é o time/empresa que DESENVOLVE o modelo (dado do catálogo, com
fonte). O publicador é derivado em tempo de render da org do repositório de
onde o byom baixa os pesos — nunca hardcoded por perfil.
"""

from __future__ import annotations

import re

from byom import catalog, session

#: Conferido em https://huggingface.co/<repo do desenvolvedor> em 2026-11-24.
PROVIDER_ESPERADO = {
    "inkling-2-mini": "Thinking Machines Lab",
    "inkling-2-mini-strata": "Thinking Machines Lab",
    "qwen3.8-27b-awq": "Qwen (Alibaba Cloud)",
    "qwen3.8-27b-gguf": "Qwen (Alibaba Cloud)",
    "qwen4-35b-a3b": "Qwen (Alibaba Cloud)",
    "gemma-4": "Google DeepMind",
    "muse-glimmer-30b": "Meta Superintelligence Lab",
    "qwen-image-2.1": "Qwen (Alibaba Cloud)",
    "qwen-image-2.1-turbo-uncensored": "Qwen (Alibaba Cloud)",
    "qwen-image-2.1-omni-uncensored": "ChatR Labs",
    "flux-3-image-klein": "Black Forest Labs",
    "minimax-m3.1-flash": "MiniMax",
    "glm-5.3-flash": "Z.ai",
    "deepseek-v4.1-flash": "DeepSeek",
    "ternary-bonsai-2.5-27b": "Prism ML",
    "qwen3-tts": "Qwen (Alibaba Cloud)",
}


def test_todo_modelo_declara_fornecedor_com_fonte():
    assert {model.id for model in catalog.MODELS} == set(PROVIDER_ESPERADO)
    for model in catalog.MODELS:
        assert model.provider.strip(), f"{model.id} sem fornecedor"
        assert model.provider == PROVIDER_ESPERADO[model.id], model.id
        fonte = catalog.PROVIDER_SOURCES[model.id]
        assert "huggingface.co" in fonte
        assert re.search(r"20\d\d-\d\d-\d\d", fonte), model.id


def test_package_owner_traduz_a_org_do_repo():
    assert catalog.package_owner("unsloth/Inkling-2-Mini-GGUF") == "Unsloth"
    assert catalog.package_owner("AtomicChat/Inkling-2-Mini-GGUF") == "AtomicChat"
    assert catalog.package_owner("Qwen/Qwen3-VL-8B-Instruct-GGUF") == "Qwen (Alibaba Cloud)"
    assert catalog.package_owner("Comfy-Org/Qwen-Image-2.1") == "Comfy-Org"
    assert catalog.package_owner("leejet/Qwen-Image-2.1-GGUF::qwen_image_2.1-Q4_K.gguf") == "leejet"
    assert catalog.package_owner("philbert440/Qwen3.8-27B-W4A16-AWQ") == "philbert440"
    assert catalog.package_owner("alguem/Modelo") == "alguem"
    assert catalog.package_owner("") == ""


def test_package_source_prefere_model_repo_e_cai_no_model():
    assert (
        catalog.package_source({"model_repo": "AtomicChat/Inkling-2-Mini-GGUF"}, "ignorado")
        == "AtomicChat/Inkling-2-Mini-GGUF"
    )
    assert (
        catalog.package_source(
            {"image_roles": {"diffusion": "leejet/Qwen-Image-2.1-GGUF", "vae": "Comfy-Org/x"}},
            "qwen-image-2.1",
        )
        == "leejet/Qwen-Image-2.1-GGUF"
    )
    assert (
        catalog.package_source({}, "philbert440/Qwen3.8-27B-W4A16-AWQ")
        == "philbert440/Qwen3.8-27B-W4A16-AWQ"
    )
    assert catalog.package_source(None, "") == ""


def test_session_package_owners_deriva_publicadores_dos_perfis():
    owners = session.package_owners()
    assert owners["inkling-2-mini-q4-gguf"] == "Unsloth"
    assert owners["inkling-2-mini-ad-q4k"] == "AtomicChat"
    assert owners["qwen3.8-27b-32k"] == "philbert440"
