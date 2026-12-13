"""Transporte HTTP e persistência de artefatos de mídia (imagem e áudio TTS).

Camada pura sem dependências de terminal, Tkinter ou frameworks web.
"""

from __future__ import annotations

import base64
import contextlib
import json
import mimetypes
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from . import catalog, config

#: Tempo de leitura generoso: uma imagem de 30 passos na T4 pode levar minutos.
DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=600.0, write=30.0, pool=5.0)
VOICES_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0)
SUPPORTED_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
SD_EXTRA_TAG = "sd_cpp_extra_args"
FALLBACK_IMAGE_DEFAULTS: dict[str, int | float] = {"steps": 25, "guidance": 1.0}

DEFAULT_AUDIO_VOICES: tuple[str, ...] = (
    "vivian",
    "serena",
    "uncle_fu",
    "dylan",
    "eric",
    "ryan",
    "aiden",
    "ono_anna",
    "sohee",
)

DEFAULT_AUDIO_LANGUAGES: tuple[str, ...] = (
    "Portuguese",
    "English",
    "Chinese",
    "Japanese",
    "Korean",
    "German",
    "French",
    "Russian",
    "Spanish",
    "Italian",
)


class MediaError(RuntimeError):
    """Erro acionável em operações de geração/edição de imagem ou síntese de áudio."""


@dataclass(frozen=True)
class ImageRequest:
    prompt: str
    images: tuple[Path, ...] = ()
    size: str = "1024x1024"
    steps: int = 25
    guidance: float = 1.0
    output_dir: Path | None = None
    sample_method: str | None = None
    custom_sigmas: tuple[float, ...] | None = None


@dataclass(frozen=True)
class ImageResult:
    data: bytes
    saved_path: Path


@dataclass(frozen=True)
class AudioRequest:
    text: str
    voice: str = "vivian"
    language: str = "Portuguese"
    output_dir: Path | None = None


@dataclass(frozen=True)
class AudioResult:
    data: bytes
    saved_path: Path
    content_type: str


def default_images_dir() -> Path:
    """Pasta padrão de saída para imagens em `byom_home()`."""
    return config.byom_home() / "images"


def default_audio_dir() -> Path:
    """Pasta padrão de saída para áudios em `byom_home()`."""
    return config.byom_home() / "audio"


def generation_defaults(cfg: config.Config) -> dict[str, int | float | str | list[float]]:
    """Schedule documentado pelo modelo ativo, com fallback se o perfil sumiu."""
    try:
        model_id, _variant_id = config.active_catalog_ref(cfg)
        return dict(catalog.model_by_id(model_id).generation_defaults)
    except ValueError:
        return dict(FALLBACK_IMAGE_DEFAULTS)


def profile_vision_capability(cfg: config.Config) -> bool | None:
    """`True`/`False` quando o perfil declara papéis de imagem; `None` se não dá para saber."""
    if not cfg.profile:
        return None
    try:
        profile = config.load_profile(cfg.profile)
    except ValueError:
        return None
    roles = (profile.worker or {}).get("image_roles")
    if not isinstance(roles, dict):
        return None
    return bool(roles.get("vision"))


def _error_message(response: httpx.Response) -> str:
    """Mensagem curta do erro do servidor, sem despejar o corpo inteiro."""
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return text[:500] or f"HTTP {response.status_code}"
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if payload.get("message"):
            return str(payload["message"])
    return str(payload)[:500]


def prompt_with_schedule(request: ImageRequest) -> str:
    """Anexa o bloco nativo que o sd-server lê em `/v1/images/edits`.

    Um prompt que já traz `<sd_cpp_extra_args>` é preservado: o gateway faz a
    mesma checagem e duas tags conflitantes fariam o sd-server ignorar uma delas.
    """
    if f"<{SD_EXTRA_TAG}>" in request.prompt:
        return request.prompt
    params: dict[str, Any] = {
        "sample_steps": request.steps,
        "guidance": {"txt_cfg": request.guidance},
    }
    if request.sample_method is not None:
        params["sample_method"] = request.sample_method
    if request.custom_sigmas is not None:
        params["custom_sigmas"] = list(request.custom_sigmas)
    block = json.dumps({"sample_params": params}, separators=(",", ":"))
    return f"{request.prompt} <{SD_EXTRA_TAG}>{block}</{SD_EXTRA_TAG}>"


def _mime_for(path: Path) -> str:
    guessed, _encoding = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _decode_image(response: httpx.Response) -> bytes:
    try:
        payload = response.json()
        encoded = payload["data"][0]["b64_json"]
        return base64.b64decode(encoded)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise MediaError(
            "A resposta não trouxe `data[0].b64_json`; o servidor pode ter mudado o formato."
        ) from exc


def _post_generations(client: httpx.Client, request: ImageRequest) -> httpx.Response:
    return client.post(
        "/v1/images/generations",
        json={
            "prompt": request.prompt,
            "size": request.size,
            "steps": request.steps,
            "guidance": request.guidance,
            "response_format": "b64_json",
        },
    )


def _post_edits(client: httpx.Client, request: ImageRequest) -> httpx.Response:
    data = {
        "prompt": prompt_with_schedule(request),
        "size": request.size,
        "n": "1",
    }
    with contextlib.ExitStack() as stack:
        files = []
        for path in request.images:
            handle = stack.enter_context(path.open("rb"))
            files.append(("image[]", (path.name, handle, _mime_for(path))))
        return client.post("/v1/images/edits", data=data, files=files)


def send_image_request(
    proxy_port: int,
    request: ImageRequest,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> bytes:
    """Envia geração (sem imagens) ou edição (com uma ou mais imagens)."""
    if not request.prompt.strip():
        raise MediaError("O prompt não pode ser vazio.")
    if request.images:
        for path in request.images:
            if not path.is_file():
                raise MediaError(f"Imagem não encontrada: {path}")
    with httpx.Client(
        base_url=f"http://127.0.0.1:{proxy_port}",
        transport=transport,
        timeout=timeout,
    ) as client:
        try:
            response = (
                _post_edits(client, request)
                if request.images
                else _post_generations(client, request)
            )
        except (httpx.HTTPError, OSError) as exc:
            raise MediaError(f"Não foi possível falar com o proxy local: {exc}") from exc
    if response.status_code != 200:
        raise MediaError(
            f"A requisição falhou (HTTP {response.status_code}): {_error_message(response)}"
        )
    return _decode_image(response)


def _image_suffix_for(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return ".png"


def _save_bytes(data: bytes, directory: Path, prefix: str, suffix: str, kind_label: str) -> Path:
    target = Path(directory).expanduser()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MediaError(f"Não foi possível criar a pasta de saída {target}: {exc}") from exc
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    path = target / f"{prefix}-{stamp}{suffix}"
    try:
        path.write_bytes(data)
    except OSError as exc:
        raise MediaError(f"Não foi possível salvar {kind_label} em {path}: {exc}") from exc
    return path


def save_image(data: bytes, directory: Path | None = None) -> Path:
    """Salva a imagem na pasta escolhida (ou padrão), com nome único por timestamp."""
    target = default_images_dir() if directory is None else directory
    return _save_bytes(data, target, "imagem", _image_suffix_for(data), "a imagem")


def generate_or_edit_image(
    proxy_port: int,
    request: ImageRequest,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> ImageResult:
    """Gera ou edita uma imagem via proxy local e salva o arquivo em disco."""
    data = send_image_request(proxy_port, request, transport=transport, timeout=timeout)
    saved = save_image(data, request.output_dir)
    return ImageResult(data=data, saved_path=saved)


def send_audio_request(
    proxy_port: int,
    request: AudioRequest,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> tuple[bytes, str]:
    """Envia requisição TTS ao `/v1/audio/speech` do proxy local."""
    texto = request.text.strip()
    if not texto:
        raise MediaError("O texto para síntese de fala não pode ser vazio.")
    body = {"input": texto, "voice": request.voice, "language": request.language}
    with httpx.Client(
        base_url=f"http://127.0.0.1:{proxy_port}",
        transport=transport,
        timeout=timeout,
    ) as client:
        try:
            response = client.post("/v1/audio/speech", json=body)
        except (httpx.HTTPError, OSError) as exc:
            raise MediaError(f"Não foi possível falar com o proxy local: {exc}") from exc
    content_type = response.headers.get("content-type", "")
    if response.status_code != 200 or "application/json" in content_type:
        raise MediaError(
            f"A geração de áudio falhou (HTTP {response.status_code}): {_error_message(response)}"
        )
    if not response.content:
        raise MediaError("A resposta veio vazia: o endpoint /v1/audio/speech não devolveu áudio.")
    return response.content, content_type


def _audio_suffix_for(content_type: str) -> str:
    lowered = content_type.lower()
    if "wav" in lowered:
        return ".wav"
    if "mpeg" in lowered or "mp3" in lowered:
        return ".mp3"
    return ".bin"


def save_audio(data: bytes, content_type: str, directory: Path | None = None) -> Path:
    """Salva o áudio gerado na pasta escolhida (ou padrão)."""
    target = default_audio_dir() if directory is None else directory
    return _save_bytes(data, target, "audio", _audio_suffix_for(content_type), "o áudio")


def generate_audio(
    proxy_port: int,
    request: AudioRequest,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> AudioResult:
    """Sintetiza áudio via proxy local e salva em disco."""
    data, content_type = send_audio_request(
        proxy_port, request, transport=transport, timeout=timeout
    )
    saved = save_audio(data, content_type, request.output_dir)
    return AudioResult(data=data, saved_path=saved, content_type=content_type)


def list_voices(
    proxy_port: int,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = VOICES_TIMEOUT,
) -> list[str]:
    """Lista as vozes publicadas pelo endpoint `/v1/audio/voices`."""
    with httpx.Client(
        base_url=f"http://127.0.0.1:{proxy_port}",
        transport=transport,
        timeout=timeout,
    ) as client:
        try:
            response = client.get("/v1/audio/voices")
        except (httpx.HTTPError, OSError) as exc:
            raise MediaError(f"Não foi possível consultar /v1/audio/voices: {exc}") from exc
    if response.status_code != 200:
        raise MediaError(
            f"Falha ao listar vozes (HTTP {response.status_code}): {_error_message(response)}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise MediaError("Resposta inválida de /v1/audio/voices (JSON esperado).") from exc
    if isinstance(payload, dict) and isinstance(payload.get("voices"), list):
        return [str(v) for v in payload["voices"]]
    if isinstance(payload, list):
        return [str(v) for v in payload]
    raise MediaError("Formato inesperado em /v1/audio/voices.")
