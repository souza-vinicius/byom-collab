"""Preflight de nomes de pesos contra a árvore do Hugging Face."""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

import pytest

from byom import config, preflight

HF_FILES = {
    repo: [item["path"] for item in entries]
    for repo, entries in json.loads(
        (Path(__file__).resolve().parent / "fixtures" / "hf_files.json").read_text(
            encoding="utf-8"
        )
    )["repos"].items()
}


def _qwen4_profile():
    return config.load_profile("qwen4-35b-a3b-ad-iq3s")


def test_collect_specs_inclui_shards_mmproj_e_revisao():
    profile = _qwen4_profile()
    specs = preflight.collect_specs(profile)
    repo = "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF"

    assert set(specs) == {repo}
    assert "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf" in specs[repo]
    assert "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00002-of-00002.gguf" in specs[repo]
    assert "mmproj-Qwen4-35B-A3B-BF16.gguf" in specs[repo]
    assert profile.revision_for(repo) == (
        "95e7771c7eddf10c46201b6f425bf03d353b175c"
    )


def test_check_profile_consulta_a_revisao_fixada_e_passa():
    profile = _qwen4_profile()
    repo = "AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF"
    revision = profile.revision_for(repo)
    chamadas = []

    def fetch(nome, revisao, timeout):
        chamadas.append((nome, revisao, timeout))
        assert nome == repo
        return [
            "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf",
            "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00002-of-00002.gguf",
            "mmproj-Qwen4-35B-A3B-BF16.gguf",
        ]

    preflight.check_profile(profile, fetch=fetch)

    assert chamadas == [(repo, revision, preflight.DEFAULT_TIMEOUT_S)]
    assert revision != "main"


def test_check_profile_lista_arquivos_quando_o_padrao_sumiu():
    profile = _qwen4_profile()

    def fetch(_nome, _revisao, _timeout):
        return [
            "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf",
            "mmproj-Qwen4-35B-A3B-BF16.gguf",
        ]

    with pytest.raises(preflight.PreflightError) as excinfo:
        preflight.check_profile(profile, fetch=fetch)

    mensagem = str(excinfo.value)
    assert "O repositório mudou; estes arquivos existem hoje:" in mensagem
    assert "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00002-of-00002.gguf" in mensagem
    assert "arquivos disponíveis" in mensagem
    assert "Qwen4-35B-A3B-Uncensored-AD-IQ3_S-00001-of-00002.gguf" in mensagem


def test_check_profile_propaga_hf_indisponivel():
    profile = _qwen4_profile()

    def fetch(_nome, _revisao, _timeout):
        raise preflight.PreflightUnavailable("timeout de teste")

    with pytest.raises(preflight.PreflightUnavailable, match="timeout de teste"):
        preflight.check_profile(profile, fetch=fetch)


def test_perfil_de_imagem_valida_todos_os_repos_e_revisoes():
    profile = config.load_profile("qwen-image-2.1-q4km")
    specs = preflight.collect_specs(profile)

    assert set(specs) == {
        "leejet/Qwen-Image-2.1-GGUF",
        "Comfy-Org/Qwen-Image-2.1",
        "Qwen/Qwen3-VL-8B-Instruct-GGUF",
    }
    for repo in specs:
        assert profile.revision_for(repo) != "main"


def test_check_profile_de_imagem_repassa_a_revisao_de_cada_repo():
    profile = config.load_profile("qwen-image-2.1-q4km")
    chamadas: list[tuple[str, str]] = []

    def fetch(repo, revision, timeout):
        chamadas.append((repo, revision))
        return HF_FILES[repo]

    preflight.check_profile(profile, fetch=fetch)

    revisoes = dict(chamadas)
    assert set(revisoes) == set(preflight.collect_specs(profile))
    for repo, revision in revisoes.items():
        assert revision == profile.revision_for(repo)
        assert revision != "main"


def test_aborta_quando_o_repo_mudou(monkeypatch):
    from byom import session

    cfg = config.Config(profile="qwen4-35b-a3b-ad-iq3s")

    def fake_check(_profile):
        raise preflight.PreflightError("O repositório mudou; faltou x.gguf")

    monkeypatch.setattr(preflight, "check_profile", fake_check)
    with pytest.raises(session.SessionError, match="faltou x.gguf"):
        session.preflight_model(cfg)


def test_avisa_e_continua_quando_o_hf_esta_indisponivel(monkeypatch):
    from byom import session

    cfg = config.Config(profile="qwen4-35b-a3b-ad-iq3s")
    avisos = []

    def fake_check(_profile):
        raise preflight.PreflightUnavailable("timeout")

    monkeypatch.setattr(preflight, "check_profile", fake_check)
    session.preflight_model(cfg, emit=lambda ev: avisos.append(ev.message))

    assert avisos and "preflight inconclusivo" in avisos[0]


def test_perfil_vllm_valida_repo_e_revisao_mesmo_sem_padroes():
    profile = config.load_profile("qwen3.8-27b-32k")
    repo = "philbert440/Qwen3.8-27B-W4A16-AWQ"
    specs = preflight.collect_specs(profile)

    assert specs == {repo: []}
    assert profile.revision_for(repo) == (
        "7908d42a71077a5e4dc458f273682b12dfe384a0"
    )

    chamadas = []

    def fetch(nome, revisao, timeout):
        chamadas.append((nome, revisao))
        assert revisao == profile.revision_for(repo)
        return []

    preflight.check_profile(profile, fetch=fetch)
    assert chamadas == [(repo, profile.revision_for(repo))]


def test_tree_401_e_inconclusivo_para_nao_bloquear_repo_com_token(monkeypatch):
    def fake_urlopen(_request, timeout):
        raise urllib.error.HTTPError(
            "https://huggingface.co", 401, "unauthorized", None, None
        )

    monkeypatch.setattr(preflight.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(preflight.PreflightUnavailable, match="HTTP 401"):
        preflight._tree("org/privado", "a" * 40)


def test_tree_formata_a_revisao_no_url(monkeypatch):
    captured = {}

    class Resposta:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps([{"type": "file", "path": "modelo.gguf"}]).encode()

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        return Resposta()

    monkeypatch.setattr(preflight.urllib.request, "urlopen", fake_urlopen)
    revision = "a" * 40

    assert preflight._tree("org/repo", revision) == ["modelo.gguf"]
    assert f"/tree/{revision}?" in captured["url"]
    assert "recursive=true" in captured["url"]
    assert captured["timeout"] == preflight.DEFAULT_TIMEOUT_S
