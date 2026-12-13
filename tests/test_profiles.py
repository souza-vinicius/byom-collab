from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from byom import catalog, config, opencode, session

PROFILE_IDS = {
    "qwen3.8-27b-32k",
    "qwen3.8-27b-256k",
    "inkling-2-mini-iq2-gguf",
    "inkling-2-mini-q4-gguf",
    "inkling-2-mini-q8-gguf",
    "inkling-2-mini-ad-q6k",
    "inkling-2-mini-ad-q6k-dspark",
    "inkling-2-mini-ad-q4k",
    "inkling-2-mini-ad-iq2xxs",
    "qwen3.8-27b-q3-gguf",
    "qwen3.8-27b-q4-gguf",
    "gemma-4-e4b-q4-gguf",
    "gemma-4-12b-q4-gguf",
    "gemma-4-26b-a4b-q4-gguf",
    "gemma-4-31b-q4-gguf",
    "muse-glimmer-30b-q2-gguf",
    "muse-glimmer-30b-q4-gguf",
    "qwen-image-2.1-q4km",
    "qwen-image-2.1-fp8",
    "qwen-image-2.1-turbo-uncensored-q4k",
    "qwen-image-2.1-turbo-uncensored-q8",
    "ternary-bonsai-25-27b-q2",
    "ternary-bonsai-25-27b-ptq1",
    "ternary-bonsai-25-27b-ptq1-mtp",
    "inkling-2-mini-strata-sq10",
    "inkling-2-mini-strata-sq15",
    "inkling-2-mini-strata-sq20",
    "qwen3-tts-0.6b-customvoice",
    "qwen3-tts-1.7b-customvoice",
    "qwen4-35b-a3b-iq4xs",
    "qwen4-35b-a3b-q3",
    "qwen4-35b-a3b-q4",
    "qwen4-35b-a3b-q6",
    "qwen4-35b-a3b-ad-iq2xxs",
    "qwen4-35b-a3b-ad-iq3s",
    "qwen4-35b-a3b-ad-iq4xs",
    "qwen4-35b-a3b-ad-q4km",
    "qwen4-35b-a3b-ad-q6k",
    "qwen4-35b-a3b-sc117-q3",
    "qwen4-35b-a3b-sc117-q4",
    "qwen4-35b-a3b-sc117-q6",
    "qwen-image-2.1-omni-uncensored-q4km",
    "qwen-image-2.1-omni-uncensored-q8",
    "flux-3-image-klein-q5k",
    "flux-3-image-klein-bf16",
}

#: Perfis que não entram nos aliases do OpenCode: imagem e TTS não conversam.
NON_CHAT_PROFILE_IDS = {
    "qwen-image-2.1-q4km",
    "qwen-image-2.1-fp8",
    "qwen-image-2.1-turbo-uncensored-q4k",
    "qwen-image-2.1-turbo-uncensored-q8",
    "qwen-image-2.1-omni-uncensored-q4km",
    "qwen-image-2.1-omni-uncensored-q8",
    "flux-3-image-klein-q5k",
    "flux-3-image-klein-bf16",
    "qwen3-tts-0.6b-customvoice",
    "qwen3-tts-1.7b-customvoice",
}


def test_templates_definem_os_dois_contextos_e_aliases_opencode():
    profiles = {profile.id: profile for profile in config.available_profiles()}
    assert set(profiles) == PROFILE_IDS
    assert profiles["qwen3.8-27b-32k"].settings["max_model_len"] == 32768
    assert profiles["qwen3.8-27b-256k"].settings["max_model_len"] == 262144
    assert all(
        profiles[p].settings["gpu"] == "A100" for p in ("qwen3.8-27b-32k", "qwen3.8-27b-256k")
    )
    assert profiles["qwen3.8-27b-32k"].settings["gpu_high_mem"] is False
    assert profiles["qwen3.8-27b-256k"].settings["gpu_high_mem"] is True

    aliases = opencode.profile_aliases_from_config()
    assert set(aliases) == PROFILE_IDS - NON_CHAT_PROFILE_IDS
    assert aliases["qwen3.8-27b-32k"]["id"] == "qwen3.8-27b"
    assert aliases["qwen3.8-27b-32k"]["limit"]["context"] == 32768
    assert aliases["qwen3.8-27b-256k"]["limit"]["context"] == 262144
    assert all(alias["limit"]["output"] == 8192 for alias in aliases.values())


def test_apply_profile_preserves_local_connection_settings():
    cfg = config.Config(proxy_port=4550, tunnel_port=4551, ssh_key="~/custom_key")

    profile = config.apply_profile(cfg, "qwen3.8-27b-256k")

    assert profile.opencode_model == "byom/qwen3.8-27b-256k"
    assert cfg.profile == profile.id
    assert cfg.max_model_len == 262144
    assert cfg.proxy_port == 4550
    assert cfg.tunnel_port == 4551
    assert cfg.ssh_key == "~/custom_key"


def test_load_profile_rejects_path_input():
    try:
        config.load_profile("../qwen3.8-27b-32k")
    except ValueError as exc:
        assert "Invalid profile ID" in str(exc)
    else:
        raise AssertionError("path-like profile ID should be rejected")


def test_configure_saves_selected_profile():
    result = session.configure_profile("qwen3.8-27b-32k")

    assert result.profile.opencode_model == "byom/qwen3.8-27b-32k"
    assert result.cfg.gpu_high_mem is False
    saved = config.load_config()
    assert saved.profile == "qwen3.8-27b-32k"
    assert saved.max_model_len == 32768


def test_worker_payload_and_command_use_profile_values(tmp_path: Path):
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-32k")
    tar_path = tmp_path / "worker.tar.gz"
    state = config.State(session="s", endpoint="", nonce="test", created_at="now")

    session.build_worker_tar(cfg, state, tar_path)

    with tarfile.open(tar_path, "r:gz") as archive:
        payload = json.load(archive.extractfile("session.json"))
    assert payload["served_model_name"] == "qwen3.8-27b"
    assert payload["max_model_len"] == 32768
    assert payload["gpu_memory_utilization"] == 0.92
    assert payload["kv_cache_dtype"] == "fp8"

    session_file = tmp_path / "session.json"
    session_file.write_text(json.dumps(payload), encoding="utf-8")
    command_script = Path(session.worker_dir()) / "build_vllm_command.py"
    result = subprocess.run(
        [sys.executable, str(command_script), str(session_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    args = shlex.split(result.stdout.removeprefix("exec ").strip())
    assert "--max-model-len" in args
    assert args[args.index("--max-model-len") + 1] == "32768"
    assert args[args.index("--served-model-name") + 1] == "qwen3.8-27b"
    assert args[args.index("--revision") + 1] == (
        "7908d42a71077a5e4dc458f273682b12dfe384a0"
    )
    assert "--tool-call-parser" in args


def test_perfis_llama_cpp_so_declaram_kv_cache_dtype_suportado():
    """llama-cpp usa f16 por padrão ou q8_0 explícito (`-ctk/-ctv`)."""
    for profile in config.available_profiles():
        if profile.runtime == "llama-cpp":
            if "kv_cache_dtype" in profile.settings:
                assert profile.settings["kv_cache_dtype"] in config.LLAMA_KV_DTYPES, profile.id
        elif profile.runtime == "vllm":
            assert profile.settings.get("kv_cache_dtype") == "fp8", profile.id
        ctx_entry = catalog.profile_context(profile.id)
        assert catalog.effective_kv_dtype(
            profile.runtime, ctx_entry.kv_cache_dtype
        ) == catalog.effective_kv_dtype(
            profile.runtime, profile.settings.get("kv_cache_dtype")
        ), profile.id


@pytest.mark.parametrize(
    ("worker", "trecho"),
    [
        ({"lazy_mode": "on"}, "lazy_mode"),
        ({"load_mode": "rapido"}, "load_mode"),
        ({"load_mode": ["mmap"]}, "load_mode"),
        ({"lazy_mode": "ligado", "load_mode": "mmap"}, "lazy_mode"),
        ({"override_tensor": ["sem-igual"]}, "override_tensor"),
        ({"override_tensor": []}, "override_tensor"),
    ],
)
def test_flags_do_engram_invalidas_falham_antes_do_download(worker, trecho):
    with pytest.raises(ValueError, match=trecho):
        config._validate_llama_load_flags("teste.toml", worker)


def test_perfil_qwen4_leva_engram_mtp_e_visao_para_o_payload(tmp_path: Path):
    cfg = config.Config()
    config.apply_profile(cfg, "qwen4-35b-a3b-q4")
    tar_path = tmp_path / "worker.tar.gz"
    state = config.State(session="s", endpoint="", nonce="test", created_at="now")

    session.build_worker_tar(cfg, state, tar_path)

    with tarfile.open(tar_path, "r:gz") as archive:
        payload = json.load(archive.extractfile("session.json"))
    assert payload["max_model_len"] == 524_288
    assert payload["kv_cache_dtype"] == "q8_0"
    assert payload["worker"]["load_mode"] == "mmap"
    assert payload["worker"]["lazy_mode"] == "off"
    assert payload["worker"]["override_tensor"] == ["per_layer_token_embd=CPU"]
    assert payload["worker"]["spec"] == {
        "type": "draft-mtp",
        "n_max": 3,
        "sampling": "probabilistic",
    }
    assert payload["worker"]["mmproj_pattern"] == "mmproj-BF16.gguf"

    session_file = tmp_path / "session.json"
    session_file.write_text(json.dumps(payload), encoding="utf-8")
    command_script = Path(session.worker_dir()) / "build_vllm_command.py"
    result = subprocess.run(
        [sys.executable, str(command_script), str(session_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    args = shlex.split(result.stdout.removeprefix("exec ").strip())
    assert args[args.index("--load-mode") + 1] == "mmap"
    assert args[args.index("--lazy-mode") + 1] == "off"
    assert args[args.index("-ot") + 1] == "per_layer_token_embd=CPU"
    assert args[args.index("-fa") + 1] == "on"
    assert args[args.index("--parallel") + 1] == "1"
    assert args[args.index("-b") + 1] == "4096"
    assert args[args.index("-ub") + 1] == "1024"
    assert args[args.index("--cache-ram") + 1] == "0"
    assert args[args.index("-ctk") + 1] == "q8_0"
    assert args[args.index("-ctv") + 1] == "q8_0"
    assert args[args.index("--spec-type") + 1] == "draft-mtp"
    assert args[args.index("--spec-draft-n-max") + 1] == "3"
    assert args[args.index("--spec-draft-sampling") + 1] == "probabilistic"
    assert "--model-draft" not in args
    assert args[args.index("--mmproj") + 1].endswith("mmproj-BF16.gguf")


@pytest.mark.parametrize(
    "profile_id",
    [
        "qwen4-35b-a3b-ad-iq2xxs",
        "qwen4-35b-a3b-ad-iq3s",
        "qwen4-35b-a3b-ad-iq4xs",
        "qwen4-35b-a3b-ad-q4km",
        "qwen4-35b-a3b-ad-q6k",
        "qwen4-35b-a3b-sc117-q3",
        "qwen4-35b-a3b-sc117-q4",
        "qwen4-35b-a3b-sc117-q6",
    ],
)
def test_perfis_qwen4_uncensored_aplicam_flags_tunadas_e_mtp_probabilistico(
    tmp_path: Path, profile_id: str
):
    cfg = config.Config()
    config.apply_profile(cfg, profile_id)
    tar_path = tmp_path / "worker.tar.gz"
    state = config.State(session="s", endpoint="", nonce="test", created_at="now")
    session.build_worker_tar(cfg, state, tar_path)

    with tarfile.open(tar_path, "r:gz") as archive:
        payload = json.load(archive.extractfile("session.json"))
    session_file = tmp_path / "session.json"
    session_file.write_text(json.dumps(payload), encoding="utf-8")
    command_script = session.worker_dir() / "build_vllm_command.py"
    result = subprocess.run(
        [sys.executable, str(command_script), str(session_file)],
        check=True,
        capture_output=True,
        text=True,
    )
    args = shlex.split(result.stdout.removeprefix("exec ").strip())
    assert args[args.index("-fa") + 1] == "on"
    assert args[args.index("--parallel") + 1] == "1"
    assert args[args.index("-b") + 1] == "4096"
    assert args[args.index("-ub") + 1] == "1024"
    assert args[args.index("--cache-ram") + 1] == "0"
    assert args[args.index("-ctk") + 1] == "q8_0"
    assert args[args.index("-ctv") + 1] == "q8_0"
    assert args[args.index("--spec-type") + 1] == "draft-mtp"
    expected_n_max = "3" if "sc117" in profile_id else "2"
    assert args[args.index("--spec-draft-n-max") + 1] == expected_n_max
    assert args[args.index("--spec-draft-sampling") + 1] == "probabilistic"
    if profile_id == "qwen4-35b-a3b-ad-iq2xxs":
        assert args[args.index("--lazy-mode") + 1] == "on"
        assert "--mmproj" not in args
    else:
        assert args[args.index("--lazy-mode") + 1] == "off"
        assert "--mmproj" in args
    # Todos os perfis Qwen4 (AtomicChat e SC117) agora usam layout de 2 shards.
    assert len(payload["worker"]["model_patterns"]) == 2
    assert payload["worker"]["main_pattern"].endswith("-00001-of-00002.gguf")


def test_perfis_nao_repetem_reasoning_nem_steps():
    for profile in config.available_profiles():
        assert "reasoning_effort" not in profile.settings, profile.id
        assert "steps" not in (profile.worker or {}), profile.id
        assert catalog.profile_context(profile.id).context_served == (
            profile.settings["max_model_len"]
        ) or profile.catalog_model in {"qwen3.8-27b-awq"}


@pytest.mark.parametrize(
    ("profile_id", "effort", "has_thinking", "has_generation"),
    [
        ("inkling-2-mini-q4-gguf", "high", False, False),
        ("qwen3.8-27b-32k", "xhigh", False, False),
        ("gemma-4-12b-q4-gguf", None, True, False),
        ("muse-glimmer-30b-q4-gguf", "high", False, False),
        ("qwen-image-2.1-q4km", None, False, True),
        ("qwen-image-2.1-turbo-uncensored-q4k", None, False, True),
    ],
)
def test_payload_da_sessao_propagas_propriedades_do_modelo(
    tmp_path: Path, profile_id: str, effort, has_thinking: bool, has_generation: bool
):
    cfg = config.Config()
    config.apply_profile(cfg, profile_id)
    tar_path = tmp_path / "worker.tar.gz"
    state = config.State(session="s", endpoint="", nonce="test", created_at="now")

    session.build_worker_tar(cfg, state, tar_path)

    with tarfile.open(tar_path, "r:gz") as archive:
        payload = json.load(archive.extractfile("session.json"))
    assert payload["reasoning_effort"] == effort
    assert (payload["thinking_policy"] is not None) is has_thinking
    assert (payload["generation_defaults"] is not None) is has_generation
    if has_thinking:
        assert payload["thinking_policy"]["system_token"] == "<|think|>"
        assert payload["thinking_policy"]["strip_history_thought"] is True
    if has_generation:
        model_id, _variant_id = config.active_catalog_ref(cfg)
        assert payload["generation_defaults"] == catalog.model_by_id(model_id).generation_defaults
        assert "steps" not in (payload["worker"] or {})


def test_todos_os_perfis_de_peso_pinam_revisao_sha_completa():
    """Repo mutável não pode ser a única âncora de um perfil do catálogo."""
    for profile in config.available_profiles():
        repos = profile.model_repositories()
        if not repos:
            continue
        for repo, revision in repos.items():
            assert re.fullmatch(r"[0-9a-f]{40}", revision), (profile.id, repo, revision)
        mapping = (profile.worker or {}).get("model_revisions") or {}
        assert set(mapping) <= set(repos), profile.id


def test_revision_for_usa_atalho_no_repo_principal_e_mapa_nos_auxiliares():
    profile = config.load_profile("qwen-image-2.1-q4km")
    worker = profile.worker or {}
    primary = profile.primary_model_repo()

    assert primary == "leejet/Qwen-Image-2.1-GGUF"
    assert profile.revision_for(primary) == worker["model_revision"]
    assert profile.revision_for("Comfy-Org/Qwen-Image-2.1") == (
        worker["model_revisions"]["Comfy-Org/Qwen-Image-2.1"]
    )
    assert profile.revision_for("org/nao-usado") == "main"


def test_perfil_recusa_revisao_que_nao_e_sha_completo(tmp_path: Path):
    pasta = tmp_path / "profiles"
    pasta.mkdir()
    texto = _STRATA_TOML.format(kv="fp8", extra='model_revision = "main"')
    (pasta / "revisao-invalida.toml").write_text(texto, encoding="utf-8")

    with pytest.raises(ValueError, match="model_revision"):
        config.available_profiles(pasta)


def test_perfil_recusa_mapa_de_revisoes_invalido(tmp_path: Path):
    pasta = tmp_path / "profiles"
    pasta.mkdir()
    extra = '[worker.model_revisions]\n"org/repo" = "abc"'
    texto = _STRATA_TOML.format(kv="fp8", extra=extra)
    (pasta / "mapa-invalido.toml").write_text(texto, encoding="utf-8")

    with pytest.raises(ValueError, match="revision"):
        config.available_profiles(pasta)


def test_perfil_flux3_leva_tres_papeis_e_dezesseis_passos(tmp_path: Path):
    """FLUX.3 não tem `vision`: o encoder Qwen3-VL vai em `--llm`, não em `--llm_vision`."""
    cfg = config.Config()
    config.apply_profile(cfg, "flux-3-image-klein-q5k")
    tar_path = tmp_path / "worker.tar.gz"
    state = config.State(session="s", endpoint="", nonce="test", created_at="now")

    session.build_worker_tar(cfg, state, tar_path)

    with tarfile.open(tar_path, "r:gz") as archive:
        payload = json.load(archive.extractfile("session.json"))
    assert payload["runtime"] == "image"
    assert payload["generation_defaults"] == {
        "steps": 16,
        "guidance": 1.0,
        "sample_method": "euler",
    }
    assert payload["image_roles"] == {
        "diffusion": (
            "AtomicChat/FLUX-3-Image-Klein-GGUF::FLUX-3-Image-Klein-AD-Q5_K.gguf"
        ),
        "vae": "AtomicChat/FLUX-3-Image-Klein-GGUF::vae/ae.safetensors",
        "text_encoder": (
            "AtomicChat/FLUX-3-Image-Klein-TE-Uncensored-GGUF::"
            "Qwen3-VL-4B-Instruct-Uncensored-Q8_0.gguf"
        ),
    }
    assert "vision" not in payload["image_roles"]
    assert payload["worker"]["binary_dir"] == "sdcpp"
    assert payload["worker"]["binary_sha256"] == (
        "5129f05af93cac94f6e6182007ff9b18284fbea71f930f4b93360bc5a35d50a1"
    )


# ---------------------------------------------------------------------------
# Perfis AD da AtomicChat para o Inkling 2 Mini
# ---------------------------------------------------------------------------


def test_perfis_atomicchat_reaproveitam_build_e_baixam_do_repo_certo():
    perfis = {profile.id: profile for profile in config.available_profiles()}
    irmao = perfis["inkling-2-mini-iq2-gguf"].worker
    assert irmao is not None
    esperado = {
        "inkling-2-mini-ad-q6k": ("Inkling-2-Mini-AD-Q6_K.gguf", "A100", False, 131_072),
        "inkling-2-mini-ad-q4k": ("Inkling-2-Mini-AD-Q4_K.gguf", "L4", False, 32_768),
        "inkling-2-mini-ad-iq2xxs": ("Inkling-2-Mini-AD-IQ2_XXS.gguf", "T4", False, 32_768),
    }
    for profile_id, (arquivo, gpu, high_mem, contexto) in esperado.items():
        profile = perfis[profile_id]
        assert profile.catalog_model == "inkling-2-mini"
        assert profile.settings["gpu"] == gpu
        assert bool(profile.settings["gpu_high_mem"]) is high_mem
        assert profile.settings["max_model_len"] == contexto
        worker = profile.worker or {}
        assert worker["model_repo"] == "AtomicChat/Inkling-2-Mini-GGUF"
        assert worker["main_pattern"] == arquivo  # nome exato, sem subpasta
        assert worker["mmproj_pattern"] == "mmproj-Inkling-2-Mini-F16.gguf"
        assert worker["binary_dir"] == "llama.cpp"
        assert worker["binary_url"] == irmao["binary_url"]
        assert worker["binary_sha256"] == irmao["binary_sha256"]
        assert worker["llama_jinja"] is True
        # O layout antigo (PR #32695) não carrega em b12611: proibido no perfil.
        assert "Q4_K_M" not in arquivo and "Q5_K_M" not in arquivo
        # reasoning_effort herda do catálogo (o gateway injeta em
        # chat_template_kwargs), como nos perfis irmãos da Unsloth.
        assert "reasoning_effort" not in profile.settings
        cfg = config.Config()
        config.apply_profile(cfg, profile_id)
        fit = config.check_compatibility(cfg)
        assert fit.fits, (profile_id, fit.reason)
        assert fit.available_gib - fit.required_gib >= fit.headroom_gib


def test_perfis_atomicchat_nao_alteram_os_perfis_unsloth():
    perfis = {profile.id: profile for profile in config.available_profiles()}
    unsloth = perfis["inkling-2-mini-iq2-gguf"]
    assert unsloth.worker is not None
    assert unsloth.worker["model_repo"] == "unsloth/Inkling-2-Mini-GGUF"
    assert unsloth.worker["main_pattern"] == "Mainline_Support/Inkling-2-Mini-UD-IQ2_XXS.gguf_file"
    assert unsloth.settings["gpu"] == "T4"


# ---------------------------------------------------------------------------
# Runtime `strata`: perfis, campos proibidos e dtype do KV
# ---------------------------------------------------------------------------

_STRATA_TOML = """
name = "Inkling 2 Mini (Strata teste)"
runtime = "strata"
catalog_model = "inkling-2-mini-strata"
catalog_variant = "sq10"

[config]
model = "inkling-2-mini-strata"
served_model_name = "inkling-2-mini-strata"
max_model_len = 32768
gpu = "T4"
gpu_high_mem = false
vllm_spec = "vllm"
vllm_enforce_eager = false
vllm_language_model_only = true
gpu_memory_utilization = 0.92
kv_cache_dtype = "{kv}"
enable_auto_tool_choice = true
tool_call_parser = "qwen3_coder"
reasoning_parser = "qwen3"

[worker]
control_url = "https://example.invalid/control.tar.gz"
control_sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
control_dir = "strata-control"
engine_url = "https://example.invalid/engine.tar.gz"
engine_sha256 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
engine_dir = "strata-engine"
model_repo = "strata-engine/Inkling-2-Mini-Strata"
pack_pattern = "Inkling-2-Mini-SQ-10.strata"
sums_pattern = "SHA256SUMS.txt"
{extra}
"""


def _perfil_strata(tmp_path: Path, extra: str = "", kv: str = "fp8"):
    pasta = tmp_path / "profiles"
    pasta.mkdir()
    (pasta / "strata-teste.toml").write_text(
        _STRATA_TOML.format(kv=kv, extra=extra), encoding="utf-8"
    )
    return config.available_profiles(pasta)


def test_perfis_strata_pinam_engine_control_e_pack(tmp_path: Path):
    perfis = {p.id: p for p in config.available_profiles()}
    esperado = {
        "inkling-2-mini-strata-sq10": ("Inkling-2-Mini-SQ-10.strata", "T4"),
        "inkling-2-mini-strata-sq15": ("Inkling-2-Mini-SQ-15.strata", "L4"),
        "inkling-2-mini-strata-sq20": ("Inkling-2-Mini-SQv2-20.strata", "L4"),
    }
    for profile_id, (pack, gpu) in esperado.items():
        profile = perfis[profile_id]
        assert profile.runtime == "strata"
        assert profile.catalog_model == "inkling-2-mini-strata"
        assert profile.settings["kv_cache_dtype"] == "fp8"
        assert profile.settings["served_model_name"] == "inkling-2-mini-strata"
        assert profile.settings["gpu"] == gpu
        assert profile.settings["max_model_len"] == 32_768
        worker = profile.worker or {}
        assert worker["engine_url"].endswith(
            "v0.2.23/strata-inkling-0.1.70-linux-x86_64-cuda-cuda12.tar.gz"
        )
        assert worker["control_url"].endswith(
            "v0.2.23/strata-control-0.1.70-linux-x86_64.tar.gz"
        )
        assert worker["engine_sha256"] == (
            "cc078a9cf15e5e738a0396973748cbab352aed5f9cdf3a892802dfd407c6e526"
        )
        assert worker["control_sha256"] == (
            "f38d85bd5bd19393808e2bd0c7867e34c4fed968065371d77f37c11c451eeb6a"
        )
        assert worker["engine_dir"] == "strata-engine"
        assert worker["control_dir"] == "strata-control"
        assert worker["model_repo"] == "strata-engine/Inkling-2-Mini-Strata"
        assert worker["pack_pattern"] == pack
        assert worker["sums_pattern"] == "SHA256SUMS.txt"
        # A descrição precisa avisar do driver mínimo e da ausência de visão.
        assert "575.51" in profile.description
        assert "sem visão" in profile.description
        cfg = config.Config()
        config.apply_profile(cfg, profile_id)
        assert cfg.runtime == "strata"
        fit = config.check_compatibility(cfg)
        assert fit.fits, (profile_id, fit.reason)
        assert fit.available_gib - fit.required_gib >= fit.headroom_gib


def test_perfil_strata_valido_carrega(tmp_path: Path):
    (perfil,) = _perfil_strata(tmp_path, extra='run_config_extra = ["--vram-reserve-mib", "512"]')

    assert perfil.runtime == "strata"
    assert perfil.settings["kv_cache_dtype"] == "fp8"
    assert perfil.worker["run_config_extra"] == ["--vram-reserve-mib", "512"]


@pytest.mark.parametrize(
    ("extra", "esperado"),
    [
        ('drafter_pattern = "dspark.gguf"', "drafter_pattern"),
        ("dspark = true", "dspark"),
        ('main_pattern = "modelo.gguf"', "main_pattern"),
        ('mmproj_pattern = "mmproj.gguf"', "mmproj_pattern"),
    ],
)
def test_perfil_strata_recusa_campos_do_llama_cpp(tmp_path: Path, extra: str, esperado: str):
    with pytest.raises(ValueError) as excinfo:
        _perfil_strata(tmp_path, extra=extra)

    assert "not valid for runtime 'strata'" in str(excinfo.value)
    assert esperado in str(excinfo.value)


def test_perfil_strata_recusa_image_roles(tmp_path: Path):
    extra = '\n[worker.image_roles]\ndiffusion = "a/b::c.gguf"'
    with pytest.raises(ValueError) as excinfo:
        _perfil_strata(tmp_path, extra=extra)

    assert "image_roles" in str(excinfo.value)


def test_perfil_strata_recusa_worker_spec(tmp_path: Path):
    extra = '\n[worker.spec]\ntype = "draft-dspark"\nn_max = 3'
    with pytest.raises(ValueError) as excinfo:
        _perfil_strata(tmp_path, extra=extra)

    assert "[worker.spec]" in str(excinfo.value)
    assert "llama-cpp" in str(excinfo.value)


def test_perfil_strata_exige_os_componentes_fixados(tmp_path: Path):
    pasta = tmp_path / "profiles"
    pasta.mkdir()
    texto = _STRATA_TOML.format(kv="fp8", extra="").replace(
        'engine_sha256 = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"\n', ""
    )
    (pasta / "strata-teste.toml").write_text(texto, encoding="utf-8")

    with pytest.raises(ValueError) as excinfo:
        config.available_profiles(pasta)

    assert "engine_sha256" in str(excinfo.value)


@pytest.mark.parametrize("kv", ["fp8", "fp16"])
def test_perfil_strata_aceita_os_dtypes_do_engine(tmp_path: Path, kv: str):
    (perfil,) = _perfil_strata(tmp_path, kv=kv)
    assert perfil.settings["kv_cache_dtype"] == kv


@pytest.mark.parametrize("kv", ["int8", "k8v8", "k8v4", "q4_0"])
def test_perfil_strata_recusa_dtypes_que_o_engine_nao_aceita(tmp_path: Path, kv: str):
    """`int8` é do launcher; `k8v8`/`k8v4`/`q4_0` não têm fator no catálogo."""
    with pytest.raises(ValueError) as excinfo:
        _perfil_strata(tmp_path, kv=kv)

    assert "runtime 'strata'" in str(excinfo.value)
    assert kv in str(excinfo.value)


def test_perfis_de_imagem_e_llama_cpp_continuam_proibidos_de_declarar_kv(tmp_path: Path):
    pasta = tmp_path / "profiles"
    pasta.mkdir()
    texto = (
        _STRATA_TOML.format(kv="fp8", extra="")
        .replace('runtime = "strata"', 'runtime = "llama-cpp"')
        .replace('catalog_model = "inkling-2-mini-strata"', 'catalog_model = "qwen3.8-27b-gguf"')
        .replace('catalog_variant = "sq10"', 'catalog_variant = "q4"')
    )
    (pasta / "llama.toml").write_text(texto, encoding="utf-8")

    with pytest.raises(ValueError) as excinfo:
        config.available_profiles(pasta)

    assert "kv_cache_dtype" in str(excinfo.value)
    assert "f16" in str(excinfo.value)


def test_apply_profile_reseta_kv_cache_dtype_ao_trocar_de_perfil():
    cfg = config.Config()
    cfg.kv_cache_dtype = "q8_0"
    config.apply_profile(cfg, "gemma-4-12b-q4-gguf")
    assert cfg.kv_cache_dtype == "f16"


# ---------------------------------------------------------------------------
# Perfil sem `max_model_len`: erro de validação, nunca KeyError
# ---------------------------------------------------------------------------
#: Perfil válido em tudo menos em declarar `max_model_len` em `[config]` (o
#: `Config` tem default, então omitir é legítimo). Com `catalog_model`, o
#: confronto de contexto acontecia com um acesso direto ao dict cru.
_TOML_SEM_MAX_MODEL_LEN = """
name = "Perfil sem max_model_len"
runtime = "vllm"
catalog_model = "qwen3.8-27b-awq"
catalog_variant = "q4-awq"

[config]
model = "philbert440/Qwen3.8-27B-W4A16-AWQ"
served_model_name = "qwen3.8-27b"
gpu = "L4"
"""


def test_perfil_sem_max_model_len_nao_estoura_keyerror(tmp_path: Path):
    """A omissão de `max_model_len` não pode virar `KeyError` fora do ValueError.

    Todo chamador (`load_profile`, `cli.configure`, `up`) captura `ValueError`;
    um `KeyError` escaparia como traceback em vez de erro de configuração.
    """
    pasta = tmp_path / "profiles"
    pasta.mkdir()
    (pasta / "sem-contexto.toml").write_text(_TOML_SEM_MAX_MODEL_LEN, encoding="utf-8")

    perfis = config.available_profiles(pasta)

    assert len(perfis) == 1
    assert perfis[0].setting("max_model_len") == config.DEFAULTS["max_model_len"]
