"""Motor local `llama.cpp` (`llama-server`) com modelos GGUF Q4_K_M e saída estruturada.

Gerencia download verificado por SHA-256, extração segura, ciclo de vida do
processo em loopback (`127.0.0.1:4002`), auto-stop por ociosidade e inferência
restrita por JSON Schema / gramática para tool calling confiável em 2B–3B.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import platform as std_platform
import re
import signal
import subprocess
import tarfile
import time
import zipfile
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

from . import config

MIN_PARAMS_B = 2.0
DEFAULT_LOCAL_PORT = 4002
DEFAULT_LOCAL_MODEL_ID = "qwen3.5-2b-q4km"
DEFAULT_IDLE_TIMEOUT_MIN = 10.0
LLAMA_RELEASE_TAG = "b12977"

DOWNLOAD_TIMEOUT = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
HEALTH_TIMEOUT = httpx.Timeout(connect=1.0, read=2.0, write=2.0, pool=1.0)
STOP_GRACE_S = 5.0


class LocalLlmError(RuntimeError):
    """Erro acionável do runtime local `llama.cpp`."""


@dataclass(frozen=True)
class LocalModelSpec:
    id: str
    name: str
    provider: str
    params_b: float
    quantization: str
    hf_repo: str
    hf_revision: str
    filename: str
    size_bytes: int
    sha256: str
    ram_estimate_gib: float
    context_default: int = 8192
    supports_thinking: bool = False
    tool_protocol: Literal["openai_tools", "xml_tools"] = "openai_tools"
    temperature: float = 0.2
    top_p: float = 0.9
    default_max_tokens: int = 1024
    recommended: bool = False
    recommendation_note: str = ""

    def __post_init__(self) -> None:
        if self.params_b < MIN_PARAMS_B:
            raise LocalLlmError(
                f"Modelo local {self.id!r} tem {self.params_b}B parâmetros; "
                f"o piso mínimo exigido para tool calling confiável é {MIN_PARAMS_B}B."
            )
        if not self.quantization.strip():
            raise LocalLlmError(f"Quantização obrigatória para {self.id!r}.")
        if len(self.hf_revision) != 40:
            raise LocalLlmError(f"Revisão HF deve ser commit de 40 chars em {self.id!r}.")
        if len(self.sha256) != 64:
            raise LocalLlmError(f"SHA-256 inválido em {self.id!r}.")
        if self.size_bytes <= 0:
            raise LocalLlmError(f"size_bytes deve ser positivo em {self.id!r}.")

    @property
    def download_url(self) -> str:
        return (
            f"https://huggingface.co/{self.hf_repo}/resolve/{self.hf_revision}/{self.filename}"
        )


@dataclass(frozen=True)
class BinaryAsset:
    os_key: str
    arch_key: str
    backend: str
    filename: str
    size_bytes: int
    sha256: str

    @property
    def download_url(self) -> str:
        return (
            f"https://github.com/ggml-org/llama.cpp/releases/download/"
            f"{LLAMA_RELEASE_TAG}/{self.filename}"
        )


LOCAL_MODELS: tuple[LocalModelSpec, ...] = (
    LocalModelSpec(
        id="qwen3.5-2b-q4km",
        name="Qwen3.5-2B (Q4_K_M)",
        provider="Qwen (Alibaba Cloud)",
        params_b=2.0,
        quantization="Q4_K_M",
        hf_repo="unsloth/Qwen3.5-2B-GGUF",
        hf_revision="f6d5376be1edb4d416d56da11e5397a961aca8ae",
        filename="Qwen3.5-2B-Q4_K_M.gguf",
        size_bytes=1280835840,
        sha256="aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",
        ram_estimate_gib=2.1,
        context_default=8192,
        supports_thinking=False,
        tool_protocol="openai_tools",
        recommended=True,
        recommendation_note=(
            "Recomendado: maior precisão nas respostas e uso confiável das ferramentas do BYOM."
        ),
    ),
    LocalModelSpec(
        id="smollm3-3b-q4km",
        name="SmolLM3-3B (Q4_K_M)",
        provider="HuggingFaceTB",
        params_b=3.0,
        quantization="Q4_K_M",
        hf_repo="ggml-org/SmolLM3-3B-GGUF",
        hf_revision="4965cb60b150737b68a0408c36aeefb65078f894",
        filename="SmolLM3-Q4_K_M.gguf",
        size_bytes=1915305312,
        sha256="8334b850b7bd46238c16b0c550df2138f0889bf433809008cc17a8b05761863e",
        ram_estimate_gib=2.8,
        context_default=8192,
        supports_thinking=False,
        tool_protocol="xml_tools",
        recommended=False,
        recommendation_note=(
            "Uso experimental: menor confiabilidade ao acionar ferramentas como geração de imagens."
        ),
    ),
)

_MODELS_BY_ID: dict[str, LocalModelSpec] = {spec.id: spec for spec in LOCAL_MODELS}

BINARY_ASSETS: dict[tuple[str, str, str], BinaryAsset] = {
    ("linux", "x86_64", "cpu"): BinaryAsset(
        os_key="linux",
        arch_key="x86_64",
        backend="cpu",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-x64.tar.gz",
        size_bytes=23770604,
        sha256="59087e9af2e630a53bc41949c297b69a34d8c2b5aa6b60e1aa1fe11804d0a76b",
    ),
    ("linux", "x86_64", "vulkan"): BinaryAsset(
        os_key="linux",
        arch_key="x86_64",
        backend="vulkan",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-vulkan-x64.tar.gz",
        size_bytes=36505403,
        sha256="0c594d3959fc30b3bec61f7a6a488552bc78d97f3793ebd9e96400a4c168381a",
    ),
    ("linux", "arm64", "cpu"): BinaryAsset(
        os_key="linux",
        arch_key="arm64",
        backend="cpu",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-arm64.tar.gz",
        size_bytes=19314037,
        sha256="529eec8ca95e3efda5bfe0adc5d9b14ea034dfeb43d6916028f75e74aa071b8d",
    ),
    ("linux", "arm64", "vulkan"): BinaryAsset(
        os_key="linux",
        arch_key="arm64",
        backend="vulkan",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-ubuntu-vulkan-arm64.tar.gz",
        size_bytes=29302450,
        sha256="de471cf4f19b56cf41e08ea224ab821977a5d04073e493719e1b37fea0148611",
    ),
    ("darwin", "arm64", "metal"): BinaryAsset(
        os_key="darwin",
        arch_key="arm64",
        backend="metal",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-macos-arm64.tar.gz",
        size_bytes=17066377,
        sha256="3eca6041c3a4e1a42c56136c34b88c55f5dc52028b8947f3e688548de1d7b1c9",
    ),
    ("win32", "x86_64", "cpu"): BinaryAsset(
        os_key="win32",
        arch_key="x86_64",
        backend="cpu",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-win-cpu-x64.zip",
        size_bytes=25598865,
        sha256="1c61e1b217253870cd32b1f8b066c8d9873776b30a3f26720f33468361dd78f8",
    ),
    ("win32", "x86_64", "vulkan"): BinaryAsset(
        os_key="win32",
        arch_key="x86_64",
        backend="vulkan",
        filename=f"llama-{LLAMA_RELEASE_TAG}-bin-win-vulkan-x64.zip",
        size_bytes=38599391,
        sha256="7eb25d19b6279242eadcd6bca45a1ffb2660b7de7fe074014ae6e2dc739c511f",
    ),
}


@dataclass(frozen=True)
class DownloadProgress:
    target: str
    downloaded_bytes: int
    total_bytes: int | None
    done: bool = False


ProgressCallback = Callable[[DownloadProgress], None]


@dataclass(frozen=True)
class LocalRuntimeStatus:
    state: str
    model_id: str | None
    backend: str
    port: int
    pid: int | None
    rss_mib: float | None
    error: str | None
    binary_installed: bool
    downloaded_models: tuple[str, ...]
    available_backends: tuple[str, ...]
    idle_s: float | None


@dataclass(frozen=True)
class StructuredCompletion:
    data: dict[str, Any]
    raw_text: str
    timings: dict[str, Any]


@dataclass(frozen=True)
class ChatToolCompletion:
    content: str
    reasoning: str | None
    tool_calls: list[dict[str, Any]]
    timings: dict[str, Any]


_THINK_BLOCK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL)
_XML_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def list_local_models() -> tuple[LocalModelSpec, ...]:
    """Lista os modelos GGUF locais suportados pelo catálogo."""
    return LOCAL_MODELS


def model_by_id(model_id: str) -> LocalModelSpec:
    """Retorna a especificação de um modelo local pelo ID."""
    spec = _MODELS_BY_ID.get(model_id)
    if spec is None:
        valid = ", ".join(_MODELS_BY_ID)
        raise LocalLlmError(f"Modelo local desconhecido: {model_id!r}. Opções: {valid}")
    return spec


def current_platform() -> tuple[str, str]:
    """Normaliza `(os_key, arch_key)` para seleção do binário do `llama.cpp`."""
    raw_sys = std_platform.system().lower()
    if raw_sys.startswith("linux"):
        os_key = "linux"
    elif raw_sys == "darwin":
        os_key = "darwin"
    elif raw_sys.startswith("win"):
        os_key = "win32"
    else:
        os_key = raw_sys

    raw_arch = std_platform.machine().lower()
    if raw_arch in ("x86_64", "amd64"):
        arch_key = "x86_64"
    elif raw_arch in ("arm64", "aarch64"):
        arch_key = "arm64"
    else:
        arch_key = raw_arch
    return os_key, arch_key


def _has_vulkan_icd() -> bool:
    icd_dir = Path("/usr/share/vulkan/icd.d")
    if not icd_dir.is_dir():
        return False
    return any(
        p.name != "lvp_icd.json" and p.suffix == ".json" for p in icd_dir.iterdir()
    )


def detect_available_backends(*, platform: tuple[str, str] | None = None) -> tuple[str, ...]:
    """Retorna os backends disponíveis nesta plataforma em ordem de estabilidade."""
    os_key, arch_key = current_platform() if platform is None else platform
    backends: list[str] = []
    if (os_key, arch_key, "cpu") in BINARY_ASSETS:
        backends.append("cpu")
    if (os_key, arch_key, "metal") in BINARY_ASSETS:
        backends.append("metal")
    if (os_key, arch_key, "vulkan") in BINARY_ASSETS and (
        os_key != "linux" or _has_vulkan_icd()
    ):
        backends.append("vulkan")
    return tuple(backends)


def recommended_backend(*, platform: tuple[str, str] | None = None) -> str:
    """Seleciona o backend padrão mais rápido disponível (`metal` > `vulkan` > `cpu`)."""
    available = detect_available_backends(platform=platform)
    for candidate in ("metal", "vulkan", "cpu"):
        if candidate in available:
            return candidate
    return "cpu"


def binary_asset_for(
    backend: str, *, platform: tuple[str, str] | None = None
) -> BinaryAsset:
    """Resolve o asset oficial fixado do `llama.cpp` para plataforma e backend."""
    os_key, arch_key = current_platform() if platform is None else platform
    asset = BINARY_ASSETS.get((os_key, arch_key, backend))
    if asset is None:
        raise LocalLlmError(
            f"Backend {backend!r} não possui binário fixado para {os_key}/{arch_key}."
        )
    return asset


def local_llm_dir() -> Path:
    return config.byom_home() / "local-llm"


def models_dir() -> Path:
    return local_llm_dir() / "models"


def bin_dir(backend: str) -> Path:
    return local_llm_dir() / "bin" / LLAMA_RELEASE_TAG / backend


def model_path(model_id: str) -> Path:
    spec = model_by_id(model_id)
    return models_dir() / spec.filename


def _server_binary_names() -> tuple[str, ...]:
    return ("llama-server.exe", "llama-server")


def find_server_binary(backend: str) -> Path | None:
    root = bin_dir(backend)
    if not root.is_dir():
        return None
    for name in _server_binary_names():
        for match in sorted(root.rglob(name)):
            if match.is_file():
                return match
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def is_model_downloaded(model_id: str, *, verify: bool = False) -> bool:
    spec = model_by_id(model_id)
    path = model_path(model_id)
    if not path.is_file():
        return False
    if path.stat().st_size != spec.size_bytes:
        return False
    if verify:
        return sha256_file(path).lower() == spec.sha256.lower()
    return True


def download_verified(
    url: str,
    dest: Path,
    *,
    sha256: str,
    expected_bytes: int | None = None,
    on_progress: ProgressCallback | None = None,
    target: str = "",
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = DOWNLOAD_TIMEOUT,
) -> Path:
    """Baixa `url` para `dest` via arquivo `.part` e valida SHA-256 antes do replace."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    expected = sha256.lower()
    if dest.is_file():
        if sha256_file(dest).lower() == expected:
            size = dest.stat().st_size
            if on_progress is not None:
                on_progress(DownloadProgress(target or dest.name, size, size, done=True))
            return dest
        dest.unlink(missing_ok=True)

    tmp = dest.with_name(dest.name + ".part")
    tmp.unlink(missing_ok=True)
    digest = hashlib.sha256()
    downloaded = 0

    try:
        with (
            httpx.Client(follow_redirects=True, transport=transport, timeout=timeout) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code != 200:
                raise LocalLlmError(
                    f"Falha ao baixar {target or url} (HTTP {response.status_code})."
                )
            header_len = response.headers.get("content-length")
            total = (
                int(header_len)
                if header_len and header_len.isdigit()
                else expected_bytes
            )
            with tmp.open("wb") as handle:
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    digest.update(chunk)
                    downloaded += len(chunk)
                    if on_progress is not None:
                        on_progress(
                            DownloadProgress(target or dest.name, downloaded, total, done=False)
                        )
    except LocalLlmError:
        tmp.unlink(missing_ok=True)
        raise
    except (httpx.HTTPError, OSError) as exc:
        tmp.unlink(missing_ok=True)
        raise LocalLlmError(f"Erro de rede/disco ao baixar {target or dest.name}: {exc}") from exc

    actual = digest.hexdigest().lower()
    if actual != expected:
        tmp.unlink(missing_ok=True)
        raise LocalLlmError(
            f"SHA-256 divergente para {target or dest.name}: {actual} != {expected}"
        )

    os.replace(tmp, dest)
    if on_progress is not None:
        on_progress(
            DownloadProgress(target or dest.name, downloaded, downloaded, done=True)
        )
    return dest


def _safe_join(root: Path, relative: str) -> Path:
    resolved_root = root.resolve()
    target = (resolved_root / relative).resolve()
    if target != resolved_root and resolved_root not in target.parents:
        raise LocalLlmError(f"Caminho inseguro no arquivo compactado: {relative!r}")
    return target


def extract_archive(archive: Path, dest: Path) -> Path:
    """Extrai `.tar.gz` ou `.zip` para `dest` validando caminhos e retorna `llama-server`."""
    dest.mkdir(parents=True, exist_ok=True)
    resolved_root = dest.resolve()
    name_lower = archive.name.lower()

    if name_lower.endswith(".tar.gz") or name_lower.endswith(".tgz"):
        with tarfile.open(archive, "r:gz") as tf:
            for member in tf.getmembers():
                target = _safe_join(resolved_root, member.name)
                if member.issym() or member.islnk():
                    link_base = target.parent if member.issym() else resolved_root
                    link_target = (link_base / member.linkname).resolve()
                    if (
                        link_target != resolved_root
                        and resolved_root not in link_target.parents
                    ):
                        raise LocalLlmError(
                            f"Symlink inseguro no arquivo compactado: {member.name!r}"
                        )
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.issym():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.unlink(missing_ok=True)
                    os.symlink(member.linkname, target)
                elif member.islnk():
                    link_target = _safe_join(resolved_root, member.linkname)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.unlink(missing_ok=True)
                    os.link(link_target, target)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    with src, target.open("wb") as out:
                        while True:
                            buf = src.read(1024 * 1024)
                            if not buf:
                                break
                            out.write(buf)
                    if os.name == "posix" and (member.mode & 0o111):
                        target.chmod(0o755)
    elif name_lower.endswith(".zip"):
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                target = _safe_join(resolved_root, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as out:
                    while True:
                        buf = src.read(1024 * 1024)
                        if not buf:
                            break
                        out.write(buf)
                if os.name == "posix" and ((info.external_attr >> 16) & 0o111):
                    target.chmod(0o755)
    else:
        raise LocalLlmError(f"Formato de arquivo não suportado: {archive.name}")

    for name in _server_binary_names():
        for found in sorted(resolved_root.rglob(name)):
            if found.is_file():
                if os.name == "posix":
                    found.chmod(found.stat().st_mode | 0o755)
                return found
    raise LocalLlmError(f"Binário `llama-server` não encontrado após extrair {archive.name}.")


def default_threads() -> int:
    count = os.cpu_count() or 4
    return max(1, min(count, 14))


def build_server_command(
    server_bin: Path,
    model_file: Path,
    *,
    port: int = DEFAULT_LOCAL_PORT,
    ctx_size: int = 8192,
    threads: int | None = None,
    backend: str = "cpu",
) -> list[str]:
    """Monta a linha de comando do `llama-server` em loopback com raciocínio desativado."""
    effective_threads = default_threads() if threads is None else max(1, int(threads))
    ngl = "99" if backend in ("vulkan", "metal") else "0"
    return [
        str(server_bin),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-m",
        str(model_file),
        "--ctx-size",
        str(ctx_size),
        "--threads",
        str(effective_threads),
        "-ngl",
        ngl,
        "--jinja",
        "--reasoning",
        "off",
        "--reasoning-budget",
        "0",
    ]


def _read_rss_mib(pid: int) -> float | None:
    status_path = Path(f"/proc/{pid}/status")
    if not status_path.is_file():
        return None
    try:
        for line in status_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return round(int(parts[1]) / 1024.0, 1)
    except OSError:
        return None
    return None


def _tail_lines(path: Path, count: int = 20) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-count:])


class LocalRuntimeManager:
    """Gerencia instalação, ciclo de vida e inferência do `llama-server` local."""

    def __init__(
        self,
        *,
        port: int = DEFAULT_LOCAL_PORT,
        idle_timeout_min: float = DEFAULT_IDLE_TIMEOUT_MIN,
        default_model_id: str = DEFAULT_LOCAL_MODEL_ID,
        default_backend: str | None = None,
    ) -> None:
        if not 1 <= port <= 65535:
            raise LocalLlmError(f"Porta inválida para o runtime local: {port}")
        if idle_timeout_min <= 0:
            raise LocalLlmError("idle_timeout_min deve ser maior que zero.")
        model_by_id(default_model_id)
        resolved_backend = default_backend or recommended_backend()
        self.port = port
        self.idle_timeout_min = idle_timeout_min
        self.default_model_id = default_model_id
        self.default_backend = resolved_backend

        self._proc: subprocess.Popen[bytes] | None = None
        self._active_model_id: str | None = None
        self._active_backend: str = resolved_backend
        self._last_activity_at: float | None = None
        self._last_error: str | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def ensure_installed(
        self,
        model_id: str | None = None,
        *,
        backend: str | None = None,
        on_progress: ProgressCallback | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> tuple[Path, Path]:
        """Garante binário do `llama-server` e peso GGUF verificados por SHA-256."""
        effective_model = model_id or self.default_model_id
        effective_backend = backend or self.default_backend
        spec = model_by_id(effective_model)

        server_bin = find_server_binary(effective_backend)
        if server_bin is None:
            asset = binary_asset_for(effective_backend)
            archive_path = bin_dir(effective_backend) / asset.filename
            download_verified(
                asset.download_url,
                archive_path,
                sha256=asset.sha256,
                expected_bytes=asset.size_bytes,
                on_progress=on_progress,
                target=asset.filename,
                transport=transport,
            )
            server_bin = extract_archive(archive_path, bin_dir(effective_backend))

        gguf_path = model_path(spec.id)
        download_verified(
            spec.download_url,
            gguf_path,
            sha256=spec.sha256,
            expected_bytes=spec.size_bytes,
            on_progress=on_progress,
            target=spec.filename,
            transport=transport,
        )
        return server_bin, gguf_path

    def _is_proc_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _probe_health(self, *, transport: httpx.BaseTransport | None = None) -> bool:
        try:
            with httpx.Client(
                base_url=self.base_url, transport=transport, timeout=HEALTH_TIMEOUT
            ) as client:
                response = client.get("/health")
            return response.status_code == 200
        except (httpx.HTTPError, OSError):
            return False

    def touch(self) -> None:
        self._last_activity_at = time.monotonic()

    def idle_seconds(self) -> float | None:
        if not self._is_proc_alive() or self._last_activity_at is None:
            return None
        return max(0.0, time.monotonic() - self._last_activity_at)

    def stop_if_idle(self) -> bool:
        idle = self.idle_seconds()
        if idle is None or idle < self.idle_timeout_min * 60.0:
            return False
        self.stop()
        return True

    def start(
        self,
        model_id: str | None = None,
        *,
        backend: str | None = None,
        ctx_size: int | None = None,
        threads: int | None = None,
        wait_timeout_s: float = 60.0,
        on_progress: ProgressCallback | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> LocalRuntimeStatus:
        """Inicia o `llama-server` localmente e aguarda `/health` HTTP 200."""
        effective_model = model_id or self.default_model_id
        effective_backend = backend or self.default_backend
        spec = model_by_id(effective_model)

        if (
            self._is_proc_alive()
            and self._active_model_id == spec.id
            and self._active_backend == effective_backend
            and self._probe_health(transport=transport)
        ):
            self.touch()
            return self.status(transport=transport)

        if self._is_proc_alive():
            self.stop()

        server_bin, gguf_path = self.ensure_installed(
            spec.id,
            backend=effective_backend,
            on_progress=on_progress,
            transport=transport,
        )
        cmd = build_server_command(
            server_bin,
            gguf_path,
            port=self.port,
            ctx_size=ctx_size or spec.context_default,
            threads=threads,
            backend=effective_backend,
        )

        env = dict(os.environ)
        if os.name == "posix":
            lib_dir = str(server_bin.parent)
            prev_ld = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = f"{lib_dir}:{prev_ld}" if prev_ld else lib_dir

        log_path = config.config_dir() / "logs" / "local-llm.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._last_error = None
        handle = open(log_path, "ab")  # noqa: SIM115
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=handle,
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            self._proc = None
            self._last_error = str(exc)
            raise LocalLlmError(f"Não foi possível iniciar {server_bin}: {exc}") from exc
        finally:
            handle.close()

        self._active_model_id = spec.id
        self._active_backend = effective_backend
        deadline = time.monotonic() + wait_timeout_s
        while time.monotonic() < deadline:
            if not self._is_proc_alive():
                rc = self._proc.returncode if self._proc is not None else None
                tail = _tail_lines(log_path)
                self._proc = None
                msg = f"llama-server encerrou antes de ficar pronto (código {rc})."
                if tail:
                    msg = f"{msg}\n{tail}"
                self._last_error = msg
                raise LocalLlmError(msg)
            if self._probe_health(transport=transport):
                self.touch()
                return self.status(transport=transport)
            time.sleep(0.1)

        self.stop()
        msg = f"llama-server não respondeu /health em {wait_timeout_s:.0f}s."
        self._last_error = msg
        raise LocalLlmError(msg)

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        self._last_activity_at = None
        if proc is None or proc.poll() is not None:
            return
        with contextlib.suppress(OSError):
            proc.send_signal(signal.SIGTERM)
        deadline = time.monotonic() + STOP_GRACE_S
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(subprocess.SubprocessError):
            proc.wait(timeout=2.0)

    def status(self, *, transport: httpx.BaseTransport | None = None) -> LocalRuntimeStatus:
        alive = self._is_proc_alive()
        healthy = alive and self._probe_health(transport=transport)
        if healthy:
            state = "ready"
        elif alive:
            state = "starting"
        elif self._last_error:
            state = "error"
        else:
            state = "stopped"

        pid = self._proc.pid if alive and self._proc is not None else None
        rss_mib = _read_rss_mib(pid) if pid is not None else None
        downloaded = tuple(spec.id for spec in LOCAL_MODELS if is_model_downloaded(spec.id))
        return LocalRuntimeStatus(
            state=state,
            model_id=self._active_model_id or self.default_model_id,
            backend=self._active_backend,
            port=self.port,
            pid=pid,
            rss_mib=rss_mib,
            error=self._last_error,
            binary_installed=find_server_binary(self._active_backend) is not None,
            downloaded_models=downloaded,
            available_backends=detect_available_backends(),
            idle_s=round(self.idle_seconds(), 1) if self.idle_seconds() is not None else None,
        )

    def _structured_payload(
        self,
        messages: Iterable[dict[str, Any]],
        json_schema: dict[str, Any],
        *,
        schema_name: str,
        model_id: str | None = None,
        temperature: float,
        top_p: float | None = None,
        max_tokens: int,
        extra_body: dict[str, Any] | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model_id or self._active_model_id or self.default_model_id,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": json_schema,
                },
            },
        }
        if top_p is not None:
            payload["top_p"] = top_p
        payload["chat_template_kwargs"] = {"enable_thinking": False}
        if extra_body:
            payload.update(extra_body)
        return payload

    def _parse_structured_response(self, response: httpx.Response) -> StructuredCompletion:
        if response.status_code != 200:
            raise LocalLlmError(
                f"llama-server retornou HTTP {response.status_code}: {response.text[:300]}"
            )
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LocalLlmError(
                "Resposta inesperada do llama-server em /v1/chat/completions."
            ) from exc
        if not isinstance(content, str) or not content.strip():
            raise LocalLlmError("llama-server retornou conteúdo vazio para saída estruturada.")
        cleaned = _THINK_BLOCK_RE.sub("", content).strip()
        if not cleaned:
            raise LocalLlmError(
                "llama-server retornou conteúdo vazio após remover blocos internos."
            )
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise LocalLlmError(
                f"Saída do modelo local não é JSON válido: {exc} (trecho: {cleaned[:200]!r})"
            ) from exc
        if not isinstance(parsed, dict):
            raise LocalLlmError("Saída estruturada deve ser um objeto JSON.")
        timings = body.get("timings") if isinstance(body.get("timings"), dict) else {}
        self.touch()
        return StructuredCompletion(data=parsed, raw_text=cleaned, timings=timings)

    def complete_structured(
        self,
        messages: Iterable[dict[str, Any]],
        json_schema: dict[str, Any],
        *,
        schema_name: str = "agent_step",
        model_id: str | None = None,
        temperature: float = 0.0,
        top_p: float | None = None,
        max_tokens: int = 512,
        extra_body: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 120.0,
    ) -> StructuredCompletion:
        """Executa inferência síncrona forçada por `json_schema` no `llama-server`."""
        payload = self._structured_payload(
            messages,
            json_schema,
            schema_name=schema_name,
            model_id=model_id,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        try:
            with httpx.Client(
                base_url=self.base_url, transport=transport, timeout=timeout
            ) as client:
                response = client.post("/v1/chat/completions", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise LocalLlmError(f"Erro ao consultar llama-server local: {exc}") from exc
        return self._parse_structured_response(response)

    async def acomplete_structured(
        self,
        messages: Iterable[dict[str, Any]],
        json_schema: dict[str, Any],
        *,
        schema_name: str = "agent_step",
        model_id: str | None = None,
        temperature: float = 0.0,
        top_p: float | None = None,
        max_tokens: int = 512,
        extra_body: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 120.0,
    ) -> StructuredCompletion:
        """Executa inferência assíncrona forçada por `json_schema` no `llama-server`."""
        payload = self._structured_payload(
            messages,
            json_schema,
            schema_name=schema_name,
            model_id=model_id,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, transport=transport, timeout=timeout
            ) as client:
                response = await client.post("/v1/chat/completions", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise LocalLlmError(f"Erro ao consultar llama-server local: {exc}") from exc
        return self._parse_structured_response(response)

    def _chat_with_tools_payload(
        self,
        messages: Iterable[dict[str, Any]],
        *,
        model_id: str | None,
        tools: Sequence[dict[str, Any]] | None,
        temperature: float | None,
        top_p: float | None,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        spec = model_by_id(model_id or self._active_model_id or self.default_model_id)
        payload: dict[str, Any] = {
            "model": spec.id,
            "messages": list(messages),
            "temperature": spec.temperature if temperature is None else temperature,
            "top_p": spec.top_p if top_p is None else top_p,
            "max_tokens": spec.default_max_tokens if max_tokens is None else max_tokens,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if tools and spec.tool_protocol == "openai_tools":
            payload["tools"] = list(tools)
        return payload

    def _parse_chat_tool_message(
        self,
        message: dict[str, Any],
        *,
        timings: dict[str, Any] | None = None,
        allowed_tool_names: set[str] | None = None,
    ) -> ChatToolCompletion:
        raw_content = message.get("content")
        text = raw_content if isinstance(raw_content, str) else ""
        cleaned = _THINK_BLOCK_RE.sub("", text).strip()

        parsed_calls: list[dict[str, Any]] = []
        native_calls = message.get("tool_calls")
        if isinstance(native_calls, list) and native_calls:
            for item in native_calls:
                if not isinstance(item, dict):
                    continue
                fn = item.get("function")
                if not isinstance(fn, dict):
                    continue
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                if allowed_tool_names is not None and name not in allowed_tool_names:
                    continue
                raw_args = fn.get("arguments", {})
                if isinstance(raw_args, str):
                    try:
                        args_obj = json.loads(raw_args) if raw_args.strip() else {}
                    except json.JSONDecodeError:
                        args_obj = {}
                elif isinstance(raw_args, dict):
                    args_obj = raw_args
                else:
                    args_obj = {}
                if not isinstance(args_obj, dict):
                    args_obj = {}
                parsed_calls.append(
                    {
                        "id": str(item.get("id") or f"call_{len(parsed_calls) + 1}"),
                        "name": name,
                        "args": args_obj,
                    }
                )
        else:
            def _collect_xml_call(match: re.Match[str]) -> str:
                raw_json = match.group(1)
                try:
                    obj = json.loads(raw_json)
                except json.JSONDecodeError:
                    return match.group(0)
                if not isinstance(obj, dict):
                    return ""
                name = str(obj.get("name") or obj.get("tool") or "").strip()
                if not name:
                    return ""
                if allowed_tool_names is not None and name not in allowed_tool_names:
                    return ""
                args_obj = obj.get("arguments")
                if not isinstance(args_obj, dict):
                    args_obj = {}
                parsed_calls.append(
                    {
                        "id": f"call_xml_{len(parsed_calls) + 1}",
                        "name": name,
                        "args": args_obj,
                    }
                )
                return ""

            cleaned = _XML_TOOL_CALL_RE.sub(_collect_xml_call, cleaned).strip()

            # Compatibilidade caso o modelo ou mock devolva JSON estruturado legado.
            if not parsed_calls and cleaned.startswith("{") and cleaned.endswith("}"):
                with contextlib.suppress(json.JSONDecodeError):
                    legacy = json.loads(cleaned)
                    if isinstance(legacy, dict):
                        kind = legacy.get("kind")
                        if kind == "tool_call":
                            name = str(legacy.get("tool") or "").strip()
                            args_obj = legacy.get("arguments")
                            if (
                                name
                                and (allowed_tool_names is None or name in allowed_tool_names)
                            ):
                                parsed_calls.append(
                                    {
                                        "id": "call_legacy_1",
                                        "name": name,
                                        "args": args_obj if isinstance(args_obj, dict) else {},
                                    }
                                )
                                cleaned = ""
                        elif kind == "final" and isinstance(legacy.get("answer"), str):
                            cleaned = legacy["answer"]

        self.touch()
        return ChatToolCompletion(
            content=cleaned,
            reasoning=None,
            tool_calls=parsed_calls,
            timings=timings if isinstance(timings, dict) else {},
        )

    def _parse_chat_tool_response_body(
        self,
        body: Any,
        *,
        allowed_tool_names: set[str] | None = None,
    ) -> ChatToolCompletion:
        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LocalLlmError(
                "Resposta inesperada do llama-server em /v1/chat/completions."
            ) from exc
        timings = body.get("timings") if isinstance(body.get("timings"), dict) else {}
        return self._parse_chat_tool_message(
            message,
            timings=timings,
            allowed_tool_names=allowed_tool_names,
        )

    def _parse_chat_tool_response(
        self,
        response: httpx.Response,
        *,
        allowed_tool_names: set[str] | None = None,
    ) -> ChatToolCompletion:
        if response.status_code != 200:
            raise LocalLlmError(
                f"llama-server retornou HTTP {response.status_code}: {response.text[:300]}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise LocalLlmError(
                "Resposta inesperada do llama-server em /v1/chat/completions."
            ) from exc
        return self._parse_chat_tool_response_body(
            body, allowed_tool_names=allowed_tool_names
        )

    def complete_chat_with_tools(
        self,
        messages: Iterable[dict[str, Any]],
        *,
        model_id: str | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        allowed_tool_names: set[str] | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        max_tokens: int | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 120.0,
    ) -> ChatToolCompletion:
        """Executa inferência direta (sem thinking) com tool calling OpenAI/XML."""
        payload = self._chat_with_tools_payload(
            messages,
            model_id=model_id,
            tools=tools,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
        )
        try:
            with httpx.Client(
                base_url=self.base_url, transport=transport, timeout=timeout
            ) as client:
                response = client.post("/v1/chat/completions", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise LocalLlmError(f"Erro ao consultar llama-server local: {exc}") from exc
        return self._parse_chat_tool_response(
            response, allowed_tool_names=allowed_tool_names
        )

    async def acomplete_chat_with_tools(
        self,
        messages: Iterable[dict[str, Any]],
        *,
        model_id: str | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        allowed_tool_names: set[str] | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        max_tokens: int | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 120.0,
    ) -> ChatToolCompletion:
        """Executa inferência assíncrona direta (sem thinking) com tool calling OpenAI/XML."""
        payload = self._chat_with_tools_payload(
            messages,
            model_id=model_id,
            tools=tools,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
        )
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, transport=transport, timeout=timeout
            ) as client:
                response = await client.post("/v1/chat/completions", json=payload)
        except (httpx.HTTPError, OSError) as exc:
            raise LocalLlmError(f"Erro ao consultar llama-server local: {exc}") from exc
        return self._parse_chat_tool_response(
            response, allowed_tool_names=allowed_tool_names
        )

    async def astream_chat(
        self,
        messages: Iterable[dict[str, Any]],
        *,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 120.0,
    ) -> AsyncIterator[str]:
        """Transmite tokens SSE do `llama-server` para respostas livres."""
        payload = {
            "model": self._active_model_id or self.default_model_id,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        try:
            async with (
                httpx.AsyncClient(
                    base_url=self.base_url, transport=transport, timeout=timeout
                ) as client,
                client.stream("POST", "/v1/chat/completions", json=payload) as response,
            ):
                if response.status_code != 200:
                    body = await response.aread()
                    raise LocalLlmError(
                        f"llama-server retornou HTTP {response.status_code}: "
                        f"{body.decode(errors='replace')[:300]}"
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                        delta = chunk["choices"][0]["delta"]
                        text = delta.get("content")
                    except (ValueError, KeyError, IndexError, TypeError):
                        continue
                    if isinstance(text, str) and text:
                        self.touch()
                        yield text
        except LocalLlmError:
            raise
        except (httpx.HTTPError, OSError) as exc:
            raise LocalLlmError(f"Erro no streaming do llama-server local: {exc}") from exc
        finally:
            await asyncio.sleep(0)
