"""Preflight local dos arquivos de modelo contra a árvore do Hugging Face.

Roda antes de `colab.new`: se o repo mudou de nome/estrutura ou a revisão
fixada não contém um padrão, o `up` falha em segundos, sem alocar GPU. É uma
checagem de nomes, não um download: nenhum peso é baixado aqui.
"""

from __future__ import annotations

import fnmatch
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import PurePosixPath

from . import config

HF_API = (
    "https://huggingface.co/api/models/{repo}/tree/{revision}"
    "?recursive=true&expand=false"
)
DEFAULT_TIMEOUT_S = 8.0
MAX_EXAMPLES = 12


class PreflightError(ValueError):
    """O repo respondeu, mas um padrão do perfil não existe na revisão."""


class PreflightUnavailable(ValueError):
    """Não foi possível consultar o HF (rede, timeout, 5xx)."""


def match_file(paths: list[str], pattern: str) -> str | None:
    """Primeiro caminho que casa com `pattern`, ou None."""
    for path in sorted(paths):
        if fnmatch.fnmatch(path, pattern):
            return path
    return None


def collect_specs(profile: config.Profile) -> dict[str, list[str]]:
    """Padrões de arquivo por repo que o worker realmente baixa.

    vLLM/TTS deixam o download para o próprio `vllm serve`, então não têm
    padrões para validar aqui. `strata` valida o pack e o `SHA256SUMS.txt`;
    tokenizer é opcional no manifesto e fica de fora.
    """
    worker = profile.worker or {}
    specs: dict[str, list[str]] = {}

    def add(repo: str | None, pattern: object) -> None:
        if isinstance(repo, str) and repo and isinstance(pattern, str) and pattern:
            specs.setdefault(repo, []).append(pattern)

    if profile.runtime in ("vllm", "tts"):
        model = profile.settings.get("model")
        if isinstance(model, str) and "/" in model:
            specs.setdefault(model, [])
        return specs

    if profile.runtime == "image":
        for spec in (worker.get("image_roles") or {}).values():
            if isinstance(spec, str) and "::" in spec:
                repo, pattern = spec.split("::", 1)
                add(repo, pattern)
        return specs

    if profile.runtime in ("llama-cpp", "strata"):
        repo = worker.get("model_repo")
        if profile.runtime == "llama-cpp":
            add(repo, worker.get("main_pattern"))
            add(repo, worker.get("mmproj_pattern"))
            drafter = worker.get("drafter_pattern")
            spec = worker.get("spec")
            if not drafter and isinstance(spec, dict):
                drafter = spec.get("drafter_pattern")
            add(repo, drafter)
            for pattern in worker.get("model_patterns") or []:
                add(repo, pattern)
        else:
            add(repo, worker.get("pack_pattern"))
            add(repo, worker.get("sums_pattern") or "SHA256SUMS.txt")
    return specs


def _tree(
    repo: str,
    revision: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_S,
    fetch: Callable[[str, str, float], list[str]] | None = None,
) -> list[str]:
    if fetch is not None:
        return fetch(repo, revision, timeout)
    url = HF_API.format(repo=repo, revision=revision)
    request = urllib.request.Request(
        url, headers={"User-Agent": "byom-preflight/0.1"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise PreflightError(
                f"HF não encontrou {repo} na revisão {revision} (HTTP 404)."
            ) from exc
        # 401/403 podem ser repo privado/gated com token no worker: o preflight
        # não tem credencial e não deve bloquear uma sessão que o worker consegue.
        raise PreflightUnavailable(
            f"HF respondeu HTTP {exc.code} para {repo}."
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise PreflightUnavailable(
            f"não foi possível consultar {repo} no HF: {exc}"
        ) from exc
    if not isinstance(payload, list):
        raise PreflightUnavailable(f"resposta inesperada do HF para {repo}.")
    return [
        str(item["path"])
        for item in payload
        if isinstance(item, dict) and item.get("type") == "file" and item.get("path")
    ]


def _examples(paths: list[str], pattern: str) -> list[str]:
    suffix = PurePosixPath(pattern).suffix.lower()
    same_ext = [path for path in paths if PurePosixPath(path).suffix.lower() == suffix]
    selected = same_ext or paths
    return sorted(selected)[:MAX_EXAMPLES]


def _format_error(
    problems: list[tuple[str, str, str, list[str]]],
) -> str:
    lines = ["O repositório mudou; estes arquivos existem hoje:"]
    for repo, revision, pattern, paths in problems:
        lines.append("")
        lines.append(f"{repo} @ {revision}")
        lines.append(f"  padrão sem correspondência: {pattern}")
        candidates = _examples(paths, pattern)
        if candidates:
            lines.append("  arquivos disponíveis:")
            lines.extend(f"    - {candidate}" for candidate in candidates)
            if len(paths) > len(candidates):
                lines.append(f"    ... ({len(paths)} arquivos no total)")
        else:
            lines.append("  o repositório não publica nenhum arquivo.")
    lines.append("")
    lines.append(
        "Atualize o perfil (model_patterns/main_pattern) ou fixe outra revisão "
        "em model_revision."
    )
    return "\n".join(lines)


def check_profile(
    profile: config.Profile,
    *,
    timeout: float = DEFAULT_TIMEOUT_S,
    fetch: Callable[[str, str, float], list[str]] | None = None,
) -> None:
    """Valide todos os padrões do perfil; levanta se algum não existir.

    `fetch` é injetável nos testes: recebe (repo, revision, timeout) e devolve a
    lista de caminhos. Erros de rede são `PreflightUnavailable`, não
    `PreflightError`.
    """
    specs = collect_specs(profile)
    trees: dict[tuple[str, str], list[str]] = {}
    problems: list[tuple[str, str, str, list[str]]] = []
    for repo, patterns in specs.items():
        revision = profile.revision_for(repo)
        key = (repo, revision)
        if key not in trees:
            trees[key] = _tree(repo, revision, timeout=timeout, fetch=fetch)
        paths = trees[key]
        for pattern in dict.fromkeys(patterns):
            if match_file(paths, pattern) is None:
                problems.append((repo, revision, pattern, paths))
    if problems:
        raise PreflightError(_format_error(problems))
