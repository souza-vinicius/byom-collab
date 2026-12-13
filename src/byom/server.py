"""Servidor HTTP/SSE único da interface web do Byom (`127.0.0.1:4173`).

Expõe REST + SSE para orquestração do Colab, runtime local `llama.cpp`,
agente híbrido (`AgentRunner`) com aprovações HITL, Estúdio de Mídia,
workspace confinado e integrações OpenCode/`dsh`, protegidos por validação
estrita de loopback (`Host`/`Origin`) e token efêmero de sessão.
"""

from __future__ import annotations

import asyncio
import contextlib
import html as html_lib
import json
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import (
    __version__,
    catalog,
    colab,
    config,
    desktop,
    dsh,
    harness_state,
    local_llm,
    media,
    opencode,
    remote,
    session,
    store,
    tasks,
)
from .workspace import ToolSecurityError, WorkspaceGuard

if TYPE_CHECKING:
    from .agent import AgentRunner

BrainMode = Literal["auto", "local", "colab"]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4173
UI_TOKEN_HEADER = "X-BYOM-UI-Token"
UI_TOKEN_COOKIE = "byom_ui_token"
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_IGNORED_TREE_DIRS = frozenset(
    {".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"}
)


# ---------------------------------------------------------------------------
# Modelos de requisição HTTP
# ---------------------------------------------------------------------------


class UninstallRequest(BaseModel):
    confirm: bool = False


class InitEnvironmentRequest(BaseModel):
    replace_invalid_ssh_key: bool = False


class ConfigPatchRequest(BaseModel):
    updates: dict[str, Any] = Field(default_factory=dict)


class ConfigureSessionRequest(BaseModel):
    profile_id: str


class SessionUpRequest(BaseModel):
    force: bool = False
    verbose: bool = True


class LocalSelectRequest(BaseModel):
    model_id: str | None = None
    backend: str | None = None


class LocalActionRequest(BaseModel):
    model_id: str | None = None
    backend: str | None = None


class WorkspaceRequest(BaseModel):
    path: str


class ConversationCreateRequest(BaseModel):
    title: str = "Nova conversa"
    brain_mode: BrainMode = "auto"
    workspace: str | None = None


class ConversationPatchRequest(BaseModel):
    title: str | None = None
    brain_mode: BrainMode | None = None
    workspace: str | None = None
    clear_workspace: bool = False


class MessageSendRequest(BaseModel):
    content: str
    mode: BrainMode | None = None
    workspace: str | None = None
    attachments: list[str] = Field(default_factory=list)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "edit"]
    edited_args: dict[str, Any] | None = None
    reason: str = ""


class ImageGenerateRequest(BaseModel):
    prompt: str
    size: str = "1024x1024"
    steps: int | None = None
    guidance: float | None = None
    output_dir: str | None = None


class AudioSpeechRequest(BaseModel):
    text: str
    voice: str = "vivian"
    language: str = "Portuguese"
    output_dir: str | None = None


class ArtifactFolderRequest(BaseModel):
    kind: Literal["all", "image", "audio"] = "all"


# ---------------------------------------------------------------------------
# Jobs assíncronos + estado compartilhado
# ---------------------------------------------------------------------------


_JobQueue = asyncio.Queue[tuple[str, dict[str, Any]] | None]


@dataclass
class _Job:
    id: str
    kind: Literal["session_up", "local_download"]
    status: Literal["running", "done", "error"] = "running"
    history: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    subscribers: list[tuple[asyncio.AbstractEventLoop, _JobQueue]] = field(
        default_factory=list
    )
    error: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def publish(self, event_name: str, payload: dict[str, Any]) -> None:
        item = (event_name, payload)
        with self._lock:
            self.history.append(item)
            subs = list(self.subscribers)
        for sub_loop, queue in subs:
            with contextlib.suppress(RuntimeError):
                sub_loop.call_soon_threadsafe(queue.put_nowait, item)

    def finish(
        self,
        status: Literal["done", "error"],
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        item = (event_name, payload)
        with self._lock:
            self.status = status
            if status == "error":
                self.error = str(payload.get("message") or "Erro inesperado")
            self.history.append(item)
            subs = list(self.subscribers)
        for sub_loop, queue in subs:
            with contextlib.suppress(RuntimeError):
                sub_loop.call_soon_threadsafe(queue.put_nowait, item)
                sub_loop.call_soon_threadsafe(queue.put_nowait, None)


@dataclass
class ServerState:
    ui_token: str
    port: int | None
    store: store.AppStore
    local_manager: local_llm.LocalRuntimeManager
    ui_dist_dir: Path
    _runner: AgentRunner | None = None
    _runner_lock: threading.Lock = field(default_factory=threading.Lock)
    media_transport: httpx.BaseTransport | None = None
    local_sync_transport: httpx.BaseTransport | None = None
    local_async_transport: httpx.AsyncBaseTransport | None = None
    colab_model_override: Any = None
    local_model_override: Any = None
    reveal_path_fn: Callable[[Path], Path] = desktop.reveal_in_file_manager
    pick_directory_fn: Callable[[Path | None], Path | None] = desktop.pick_directory
    jobs: dict[str, _Job] = field(default_factory=dict)
    active_up_job_id: str | None = None
    active_download_job_id: str | None = None
    active_turns: dict[str, asyncio.Event] = field(default_factory=dict)

    def get_runner(self) -> AgentRunner:
        if self._runner is not None:
            return self._runner
        with self._runner_lock:
            if self._runner is None:
                from .agent import AgentRunner

                runner = AgentRunner(
                    app_store=self.store,
                    local_manager=self.local_manager,
                )
                runner.router.default_local_model_id = self.local_manager.default_model_id
                self._runner = runner
            return self._runner

    def list_pending_approvals(self, conversation_id: str) -> list[Any]:
        if self._runner is None:
            return []
        return self._runner.list_pending_approvals(conversation_id)


# ---------------------------------------------------------------------------
# Helpers de segurança, serialização e validação
# ---------------------------------------------------------------------------


def _parse_host_header(raw_host: str) -> str | None:
    host = raw_host.strip()
    if not host or host.startswith("[") or "/" in host or "@" in host:
        return None
    if ":" in host:
        hostname, _, port_part = host.partition(":")
        if not port_part.isdigit():
            return None
        port_num = int(port_part)
        if not 1 <= port_num <= 65535:
            return None
    else:
        hostname = host
    normalized = hostname.lower()
    if normalized not in _ALLOWED_LOOPBACK_HOSTS:
        return None
    return normalized


def _origin_allowed(raw_origin: str, expected_port: int | None) -> bool:
    try:
        parsed = urllib.parse.urlsplit(raw_origin.strip())
    except ValueError:
        return False
    if parsed.scheme != "http":
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return False
    hostname = (parsed.hostname or "").lower()
    if hostname not in _ALLOWED_LOOPBACK_HOSTS:
        return False
    return not (expected_port is not None and parsed.port != expected_port)


def _token_matches(candidate: str | None, expected: str) -> bool:
    if not candidate:
        return False
    return secrets.compare_digest(candidate, expected)


def _extract_cookie(raw_cookie: str, name: str) -> str | None:
    for part in raw_cookie.split(";"):
        key, sep, val = part.strip().partition("=")
        if sep and key == name:
            return val
    return None


class _LoopbackSecurityMiddleware:
    """Middleware ASGI puro para Host, Origin e token sem usar BaseHTTPMiddleware."""

    def __init__(self, app: Any, *, state: ServerState) -> None:
        self.app = app
        self.state = state

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        host_val = ""
        origin_val: str | None = None
        token_val: str | None = None
        cookie_raw = ""
        header_tok_name = UI_TOKEN_HEADER.lower().encode("latin-1")
        for k_bytes, v_bytes in scope.get("headers") or ():
            key = k_bytes.lower()
            if key == b"host":
                host_val = v_bytes.decode("latin-1")
            elif key == b"origin":
                origin_val = v_bytes.decode("latin-1")
            elif key == header_tok_name:
                token_val = v_bytes.decode("latin-1")
            elif key == b"cookie":
                cookie_raw = v_bytes.decode("latin-1")

        if _parse_host_header(host_val) is None:
            resp = JSONResponse({"detail": "Host não permitido."}, status_code=403)
            await resp(scope, receive, send)
            return

        if origin_val is not None and not _origin_allowed(origin_val, self.state.port):
            resp = JSONResponse({"detail": "Origin não permitida."}, status_code=403)
            await resp(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        method = str(scope.get("method", "GET")).upper()
        if path.startswith("/api/"):
            is_health = method == "GET" and path == "/api/health"
            is_artifact_content = (
                method == "GET"
                and path.startswith("/api/artifacts/")
                and path.endswith("/content")
            )
            if is_health:
                pass
            elif is_artifact_content:
                cookie_tok = _extract_cookie(cookie_raw, UI_TOKEN_COOKIE)
                if not (
                    _token_matches(token_val, self.state.ui_token)
                    or _token_matches(cookie_tok, self.state.ui_token)
                ):
                    resp = JSONResponse({"detail": "Token da interface inválido."}, status_code=403)
                    await resp(scope, receive, send)
                    return
            elif not _token_matches(token_val, self.state.ui_token):
                resp = JSONResponse({"detail": "Token da interface inválido."}, status_code=403)
                await resp(scope, receive, send)
                return

        await self.app(scope, receive, send)


def _sse_frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _workspace_root(state: ServerState) -> Path | None:
    raw = state.store.get_setting("workspace")
    if isinstance(raw, str) and raw.strip():
        candidate = Path(raw).expanduser().resolve()
        if candidate.is_dir():
            return candidate
    return None


def _validate_output_dir(raw: str | None, state: ServerState) -> Path | None:
    if raw is None or not raw.strip():
        return None
    candidate = Path(raw.strip()).expanduser()
    ws_root = _workspace_root(state)
    if not candidate.is_absolute():
        if ws_root is None:
            raise HTTPException(
                status_code=400,
                detail="output_dir relativo exige um workspace ativo ou caminho absoluto.",
            )
        candidate = ws_root / candidate
    resolved = candidate.resolve()
    byom_root = config.byom_home().resolve()
    allowed = _is_within(resolved, byom_root) or (
        ws_root is not None and _is_within(resolved, ws_root)
    )
    if not allowed:
        raise HTTPException(
            status_code=400,
            detail=(
                "Pasta de saída fora das raízes permitidas "
                f"(workspace ou {byom_root}): {resolved}"
            ),
        )
    return resolved


def _serialize_state_safe(state_obj: config.State | None) -> dict[str, Any] | None:
    """Serializa `config.State` omitindo `nonce` explicitamente."""
    if state_obj is None:
        return None
    return {
        "session": state_obj.session,
        "endpoint": state_obj.endpoint,
        "created_at": state_obj.created_at,
        "daemon_pid": state_obj.daemon_pid,
        "watchdog_pid": state_obj.watchdog_pid,
        "daemon_start_ticks": state_obj.daemon_start_ticks,
        "watchdog_start_ticks": state_obj.watchdog_start_ticks,
    }


def _endpoints_payload(cfg: config.Config) -> dict[str, str]:
    base = f"http://127.0.0.1:{cfg.proxy_port}"
    return {
        "base_url": f"{base}/v1",
        "chat_completions": f"{base}/v1/chat/completions",
        "images_generations": f"{base}/v1/images/generations",
        "images_edits": f"{base}/v1/images/edits",
        "audio_speech": f"{base}/v1/audio/speech",
        "audio_voices": f"{base}/v1/audio/voices",
    }


def _curl_snippets(cfg: config.Config) -> dict[str, str]:
    base = f"http://127.0.0.1:{cfg.proxy_port}/v1"
    model = cfg.served_model_name
    return {
        "chat": (
            f"curl -s {base}/chat/completions \\\n"
            f'  -H "Content-Type: application/json" \\\n'
            f'  -d \'{{"model":"{model}","messages":[{{"role":"user","content":"Olá"}}]}}\''
        ),
        "image": (
            f"curl -s {base}/images/generations \\\n"
            f'  -H "Content-Type: application/json" \\\n'
            f'  -d \'{{"prompt":"paisagem futurista","size":"1024x1024"}}\''
        ),
        "audio": (
            f"curl -s {base}/audio/speech \\\n"
            f'  -H "Content-Type: application/json" \\\n'
            f'  -d \'{{"input":"Olá do Byom","voice":"vivian","language":"Portuguese"}}\' '
            "--output fala.wav"
        ),
    }


def _opencode_manual_snippet(cfg: config.Config) -> str:
    try:
        merged = opencode._merge_config({}, cfg)
    except opencode.OpenCodeConfigError:
        merged = {
            "plugin": [opencode.PLUGIN_SPEC],
            "provider": {
                opencode.PROVIDER_ID: {
                    "npm": "@ai-sdk/openai-compatible",
                    "name": "BYOM Colab",
                    "options": {"baseURL": f"http://127.0.0.1:{cfg.proxy_port}/v1"},
                }
            },
            "model": f"{opencode.PROVIDER_ID}/{cfg.served_model_name}",
        }
    return json.dumps(merged, ensure_ascii=False, indent=2)


def _local_llm_payload(state: ServerState) -> dict[str, Any]:
    manager = state.local_manager
    status = manager.status(transport=state.local_sync_transport)
    models_payload: list[dict[str, Any]] = []
    for spec in local_llm.list_local_models():
        entry = asdict(spec)
        entry["downloaded"] = local_llm.is_model_downloaded(spec.id)
        entry["selected"] = spec.id == manager.default_model_id
        entry["download_url"] = spec.download_url
        models_payload.append(entry)
    return {
        "models": models_payload,
        "status": asdict(status),
        "recommended_backend": local_llm.recommended_backend(),
        "selected_model_id": manager.default_model_id,
        "selected_backend": manager.default_backend,
        "active_job_id": state.active_download_job_id,
    }


def _inject_token_meta(html_text: str, token: str) -> str:
    escaped = html_lib.escape(token, quote=True)
    meta = f'<meta name="byom-token" content="{escaped}">'
    lower = html_text.lower()
    idx = lower.rfind("</head>")
    if idx != -1:
        return f"{html_text[:idx]}  {meta}\n{html_text[idx:]}"
    return f"{meta}\n{html_text}"


def _fallback_html(token: str) -> str:
    raw = (
        "<!doctype html>\n"
        '<html lang="pt-BR">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        "  <title>Byom — Interface Web</title>\n"
        "</head>\n"
        "<body>\n"
        "  <main style='font-family:system-ui,sans-serif;max-width:42rem;margin:3rem auto'>\n"
        "    <h1>Byom API pronta</h1>\n"
        "    <p>O bundle da interface web ainda não foi compilado em "
        "<code>src/byom/ui_dist</code>.</p>\n"
        "  </main>\n"
        "</body>\n"
        "</html>\n"
    )
    return _inject_token_meta(raw, token)


def _artifact_payload(artifact: store.Artifact) -> dict[str, Any]:
    data = asdict(artifact)
    data["url"] = f"/api/artifacts/{artifact.id}/content"
    data["exists"] = Path(artifact.path).is_file()
    return data


def _serialize_approval(approval: Any) -> dict[str, Any]:
    return {
        "id": approval.id,
        "batch_id": approval.batch_id,
        "index": approval.index,
        "conversation_id": approval.conversation_id,
        "tool": approval.tool,
        "arguments": approval.arguments,
        "risk_level": approval.risk_level,
        "diff_preview": approval.diff_preview,
        "description": approval.description,
    }


async def _stream_job_sse(job: _Job) -> AsyncIterator[str]:
    sub_loop = asyncio.get_running_loop()
    queue: _JobQueue = asyncio.Queue()
    entry = (sub_loop, queue)
    with job._lock:
        snapshot = list(job.history)
        still_running = job.status == "running"
        if still_running:
            job.subscribers.append(entry)
    try:
        for event_name, payload in snapshot:
            yield _sse_frame(event_name, payload)
        if not still_running:
            return
        while True:
            item = await queue.get()
            if item is None:
                break
            event_name, payload = item
            yield _sse_frame(event_name, payload)
    finally:
        with job._lock, contextlib.suppress(ValueError):
            job.subscribers.remove(entry)


def _media_error_status(exc: media.MediaError) -> int:
    msg = str(exc)
    if any(
        prefix in msg
        for prefix in (
            "O prompt",
            "O texto",
            "Imagem não encontrada",
            "Não foi possível criar a pasta",
        )
    ):
        return 400
    return 502


# ---------------------------------------------------------------------------
# Aplicação FastAPI
# ---------------------------------------------------------------------------


def create_app(
    *,
    port: int | None = None,
    ui_token: str | None = None,
    app_store: store.AppStore | None = None,
    local_manager: local_llm.LocalRuntimeManager | None = None,
    agent_runner: AgentRunner | None = None,
    initial_workspace: Path | None = None,
    ui_dist_dir: Path | None = None,
    media_transport: httpx.BaseTransport | None = None,
    local_sync_transport: httpx.BaseTransport | None = None,
    local_async_transport: httpx.AsyncBaseTransport | None = None,
    colab_model_override: Any = None,
    local_model_override: Any = None,
    reveal_path_fn: Callable[[Path], Path] | None = None,
    pick_directory_fn: Callable[[Path | None], Path | None] | None = None,
    idle_check_interval_s: float = 30.0,
) -> FastAPI:
    """Cria a aplicação FastAPI unificada do Byom com segurança estrita de loopback."""
    resolved_store = app_store or store.AppStore()
    resolved_manager = local_manager or local_llm.LocalRuntimeManager()

    saved_model = resolved_store.get_setting("local_model_id")
    if isinstance(saved_model, str):
        with contextlib.suppress(local_llm.LocalLlmError):
            local_llm.model_by_id(saved_model)
            resolved_manager.default_model_id = saved_model

    saved_backend = resolved_store.get_setting("local_backend")
    if isinstance(saved_backend, str):
        with contextlib.suppress(local_llm.LocalLlmError):
            local_llm.binary_asset_for(saved_backend)
            resolved_manager.default_backend = saved_backend

    if agent_runner is not None:
        agent_runner.router.default_local_model_id = resolved_manager.default_model_id

    if initial_workspace is not None:
        try:
            guard = WorkspaceGuard(initial_workspace)
        except ToolSecurityError as exc:
            raise ValueError(str(exc)) from exc
        resolved_store.set_setting("workspace", str(guard.root))

    state = ServerState(
        ui_token=ui_token or secrets.token_urlsafe(32),
        port=port,
        store=resolved_store,
        local_manager=resolved_manager,
        ui_dist_dir=(
            Path(__file__).resolve().parent / "ui_dist"
            if ui_dist_dir is None
            else Path(ui_dist_dir)
        ),
        _runner=agent_runner,
        media_transport=media_transport,
        local_sync_transport=local_sync_transport,
        local_async_transport=local_async_transport,
        colab_model_override=colab_model_override,
        local_model_override=local_model_override,
        reveal_path_fn=reveal_path_fn or desktop.reveal_in_file_manager,
        pick_directory_fn=pick_directory_fn or desktop.pick_directory,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop_event = asyncio.Event()

        async def _idle_loop() -> None:
            while not stop_event.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop_event.wait(), timeout=idle_check_interval_s)
                if stop_event.is_set():
                    break
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(state.local_manager.stop_if_idle)

        idle_task = asyncio.create_task(_idle_loop())
        try:
            yield
        finally:
            stop_event.set()
            idle_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await idle_task
            for ev in list(state.active_turns.values()):
                ev.set()
            # Encerra apenas o llama-server local; nunca mata `byom _daemon` nem a VM Colab.
            with contextlib.suppress(Exception):
                await asyncio.to_thread(state.local_manager.stop)

    app = FastAPI(title="Byom Web GUI", version=__version__, lifespan=lifespan)
    app.state.byom = state
    app.add_middleware(_LoopbackSecurityMiddleware, state=state)

    # -- Saúde ---------------------------------------------------------------
    @app.get("/api/health")
    async def api_health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    # -- Ambiente e Config ---------------------------------------------------
    @app.get("/api/environment")
    async def api_environment(probe_colab: bool = False) -> dict[str, Any]:
        try:
            cfg = config.load_config()
            home = config.byom_home()
            cfg_path = config.config_path()
        except config.ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        marker = home / session.MARKER_FILENAME
        ssh_key = cfg.ssh_key_path
        ssh_key_exists = ssh_key.is_file()
        ssh_key_error: str | None = None
        if ssh_key_exists:
            ssh_key_error = await asyncio.to_thread(remote.validate_ssh_key, ssh_key)

        colab_cli_available = shutil.which("colab") is not None
        colab_version: str | None = None
        colab_error: str | None = None
        if probe_colab:
            try:
                colab_version = await asyncio.to_thread(colab.version)
                colab_cli_available = True
            except colab.ColabNotInstalled as exc:
                colab_cli_available = False
                colab_error = str(exc)
            except colab.ColabCliError as exc:
                colab_error = str(exc)

        return {
            "ssh_available": shutil.which("ssh") is not None,
            "colab_cli_available": colab_cli_available,
            "colab_version": colab_version,
            "colab_error": colab_error,
            "byom_home": str(home),
            "managed_marker": marker.is_file() and not marker.is_symlink(),
            "config_path": str(cfg_path),
            "config_exists": cfg_path.is_file(),
            "ssh_key_path": str(ssh_key),
            "ssh_key_exists": ssh_key_exists,
            "ssh_key_valid": bool(ssh_key_exists and ssh_key_error is None),
            "ssh_key_error": ssh_key_error,
        }

    @app.post("/api/environment/init")
    async def api_environment_init(body: InitEnvironmentRequest | None = None) -> Any:
        events: list[dict[str, Any]] = []
        replace_invalid = bool(body and body.replace_invalid_ssh_key)
        try:
            result = await asyncio.to_thread(
                lambda: session.init_environment(
                    emit=lambda ev: events.append(asdict(ev)),
                    replace_invalid_ssh_key=replace_invalid,
                )
            )
        except session.SessionError as exc:
            return JSONResponse(
                {"detail": exc.message, "cause": exc.cause, "action": exc.action},
                status_code=400,
            )
        return {
            "colab_version": result.colab_version,
            "ssh_key_path": str(result.ssh_key_path),
            "ssh_key_created": result.ssh_key_created,
            "ssh_key_backup_path": (
                str(result.ssh_key_backup_path) if result.ssh_key_backup_path else None
            ),
            "config_path": str(result.config_path),
            "events": events,
        }

    @app.get("/api/environment/uninstall-preview")
    async def api_uninstall_preview() -> dict[str, Any]:
        try:
            target = await asyncio.to_thread(session.inspect_uninstall_target)
        except session.SessionError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        return {
            "home": str(target.home),
            "marker_path": str(target.marker_path),
            "entries": [str(p) for p in target.entries],
        }

    @app.post("/api/environment/uninstall")
    async def api_uninstall(body: UninstallRequest) -> dict[str, Any]:
        if not body.confirm:
            raise HTTPException(
                status_code=400,
                detail="Confirmação explícita (confirm=true) é obrigatória para remover o BYOM.",
            )
        try:
            target = await asyncio.to_thread(session.inspect_uninstall_target)
            await asyncio.to_thread(session.execute_uninstall, target)
        except session.SessionError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        return {"removed": str(target.home)}

    @app.get("/api/config")
    async def api_get_config() -> dict[str, Any]:
        try:
            cfg = config.load_config()
            cfg_path = config.config_path()
        except config.ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "config": asdict(cfg),
            "config_path": str(cfg_path),
            "reasoning_efforts": list(catalog.REASONING_EFFORTS),
            "runtimes": list(catalog.RUNTIMES),
        }

    @app.patch("/api/config")
    async def api_patch_config(body: ConfigPatchRequest) -> dict[str, Any]:
        valid_fields = {f.name for f in fields(config.Config)}
        unknown = sorted(set(body.updates) - valid_fields)
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Chaves de configuração desconhecidas: {', '.join(unknown)}",
            )
        cfg = config.load_config()
        data = asdict(cfg)
        data.update(body.updates)
        updated = config.Config(**data)
        if hasattr(cfg, config.EXTRA_KEYS_ATTR):
            setattr(updated, config.EXTRA_KEYS_ATTR, getattr(cfg, config.EXTRA_KEYS_ATTR))
        try:
            config.validate_config(updated)
            saved_path = config.save_config(updated)
        except config.ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"config": asdict(updated), "config_path": str(saved_path)}

    # -- Catálogo ------------------------------------------------------------
    @app.get("/api/catalog/tasks")
    async def api_catalog_tasks() -> dict[str, Any]:
        return {"tasks": [asdict(t) for t in tasks.TAREFAS]}

    @app.get("/api/catalog/gpus")
    async def api_catalog_gpus(task: str | None = None) -> dict[str, Any]:
        if task:
            try:
                tasks.tarefa_por_id(task)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        drafters = config.drafter_gib_by_profile()
        kv_dtypes = config.kv_cache_dtype_by_profile()
        gpus_payload: list[dict[str, Any]] = []
        for gpu in catalog.GPUS:
            sel = catalog.compatible_variants(gpu.id, drafters=drafters, kv_dtypes=kv_dtypes)
            rows = tasks.rows_para_tarefa(task, sel.rows) if task else list(sel.rows)
            item = asdict(gpu)
            item["compatible_count"] = len(rows)
            item["dropped_for_memory"] = sel.dropped_for_memory
            gpus_payload.append(item)
        return {"gpus": gpus_payload}

    @app.get("/api/catalog/models")
    async def api_catalog_models(
        gpu: str = Query("L4"),
        task: str | None = None,
    ) -> dict[str, Any]:
        try:
            gpu_obj = catalog.gpu_by_id(gpu)
            if task:
                tasks.tarefa_por_id(task)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        drafters = config.drafter_gib_by_profile()
        kv_dtypes = config.kv_cache_dtype_by_profile()
        sel = catalog.compatible_variants(gpu_obj.id, drafters=drafters, kv_dtypes=kv_dtypes)
        rows = tasks.rows_para_tarefa(task, sel.rows) if task else list(sel.rows)
        rec_profile_id = tasks.recomendado(rows, gpu_obj.id).profile_id if rows else None

        owners = session.package_owners()
        cfg = config.load_config()
        models_payload: list[dict[str, Any]] = []
        for row in rows:
            entry = catalog.model_by_id(row.model_id)
            variant = catalog.variant_by_id(row.model_id, row.variant_id)
            supports_vision = variant.vision_gib > 0
            if row.profile_id:
                with contextlib.suppress(ValueError):
                    prof = config.load_profile(row.profile_id)
                    roles = (prof.worker or {}).get("image_roles")
                    if isinstance(roles, dict) and roles.get("vision"):
                        supports_vision = True
            models_payload.append(
                {
                    "model_id": row.model_id,
                    "model_name": entry.name,
                    "provider": entry.provider,
                    "family": tasks.familia_de(row),
                    "runtime": row.runtime,
                    "variant_id": row.variant_id,
                    "variant_label": row.variant_label,
                    "profile_id": row.profile_id,
                    "package_owner": owners.get(row.profile_id, ""),
                    "required_gib": row.required_gib,
                    "available_gib": row.available_gib,
                    "context_doc": row.context_doc,
                    "context_served": row.context_served,
                    "context_reason": variant.context_reason,
                    "vision_gib": variant.vision_gib,
                    "supports_vision": supports_vision,
                    "generation_defaults": dict(entry.generation_defaults),
                    "reasoning_effort": entry.reasoning_effort,
                    "notes": list(dict.fromkeys([*entry.notes, *variant.notes])),
                    "recommended": bool(rec_profile_id and row.profile_id == rec_profile_id),
                    "active": bool(cfg.profile and row.profile_id == cfg.profile),
                }
            )
        return {
            "gpu": asdict(gpu_obj),
            "task": task,
            "dropped_for_memory": sel.dropped_for_memory,
            "recommended_profile_id": rec_profile_id,
            "models": models_payload,
        }

    # -- Sessão Colab & Jobs SSE ---------------------------------------------
    @app.get("/api/session")
    async def api_get_session(
        probe_colab: bool = False,
        probe_usage: bool = False,
    ) -> dict[str, Any]:
        try:
            cfg = config.load_config()
            snap = await asyncio.to_thread(
                session.get_status,
                cfg,
                probe_colab=probe_colab,
                probe_usage=probe_usage,
            )
        except (config.ConfigError, session.SessionError) as exc:
            msg = exc.message if isinstance(exc, session.SessionError) else str(exc)
            raise HTTPException(status_code=400, detail=msg) from exc
        orphans = [
            {
                "name": line.name,
                "hardware": line.hardware,
                "state": line.status,
                "endpoint": line.endpoint,
                "shape": line.shape,
                "variant": line.variant,
            }
            for line in snap.orphans
        ]
        return {
            "cfg": asdict(snap.cfg),
            "state": _serialize_state_safe(snap.state),
            "state_error": snap.state_error,
            "orphans": orphans,
            "colab_state": snap.colab_state,
            "colab_hardware": snap.colab_hardware,
            "colab_error": snap.colab_error,
            "daemon": snap.daemon,
            "usage": snap.usage,
            "harness_recorded": snap.harness_recorded,
            "vision_capability": media.profile_vision_capability(snap.cfg),
            "generation_defaults": media.generation_defaults(snap.cfg),
            "active_job_id": state.active_up_job_id,
            "endpoints": _endpoints_payload(snap.cfg),
            "curl_snippets": _curl_snippets(snap.cfg),
        }

    @app.post("/api/session/configure")
    async def api_configure_session(body: ConfigureSessionRequest) -> dict[str, Any]:
        try:
            res = await asyncio.to_thread(session.configure_profile, body.profile_id)
        except (session.SessionError, ValueError) as exc:
            msg = exc.message if isinstance(exc, session.SessionError) else str(exc)
            raise HTTPException(status_code=400, detail=msg) from exc
        return {
            "profile_id": res.profile.id,
            "profile_name": res.profile.name,
            "config": asdict(res.cfg),
            "config_path": str(res.config_path),
        }

    @app.post("/api/session/up", status_code=202)
    async def api_session_up(body: SessionUpRequest) -> JSONResponse:
        if state.active_up_job_id is not None:
            existing = state.jobs.get(state.active_up_job_id)
            if existing is not None and existing.status == "running":
                return JSONResponse(
                    {
                        "detail": "Já existe uma inicialização de sessão em andamento.",
                        "job_id": existing.id,
                    },
                    status_code=409,
                )

        job = _Job(id=f"job_{secrets.token_hex(6)}", kind="session_up")
        state.jobs[job.id] = job
        state.active_up_job_id = job.id

        def _worker() -> None:
            try:
                started = session.start_session(
                    force=body.force,
                    verbose=body.verbose,
                    emit=lambda ev: job.publish(ev.kind, asdict(ev)),
                )
                job.finish(
                    "done",
                    "done",
                    {
                        "session": started.session,
                        "endpoint": started.endpoint,
                        "created_at": started.created_at,
                    },
                )
            except session.SessionError as exc:
                job.finish(
                    "error",
                    "error",
                    {"message": exc.message, "cause": exc.cause, "action": exc.action},
                )
            except Exception as exc:
                job.finish("error", "error", {"message": str(exc), "cause": "", "action": ""})
            finally:
                if state.active_up_job_id == job.id:
                    state.active_up_job_id = None

        threading.Thread(target=_worker, name=f"byom-{job.id}", daemon=True).start()
        return JSONResponse({"job_id": job.id, "status": "running"}, status_code=202)

    @app.get("/api/session/jobs/{job_id}/events")
    async def api_session_job_events(job_id: str) -> StreamingResponse:
        job = state.jobs.get(job_id)
        if job is None or job.kind != "session_up":
            raise HTTPException(status_code=404, detail=f"Job não encontrado: {job_id}")
        return StreamingResponse(
            _stream_job_sse(job),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/session/down")
    async def api_session_down() -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        try:
            confirmed = await asyncio.to_thread(
                lambda: session.stop_session(emit=lambda ev: events.append(asdict(ev)))
            )
        except session.SessionError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        return {"confirmed": bool(confirmed), "events": events}

    # -- Harnesses (OpenCode & dsh) ------------------------------------------
    @app.get("/api/harness")
    async def api_get_harness() -> dict[str, Any]:
        try:
            cfg = config.load_config()
            op_path = opencode.config_path()
        except (config.ConfigError, opencode.OpenCodeConfigError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        dsh_path = dsh.resolve_config_path()
        saved = harness_state.load()
        return {
            "opencode": {
                "path": str(op_path),
                "exists": op_path.is_file(),
                "is_jsonc": op_path.suffix.lower() == ".jsonc",
                "manual_snippet": _opencode_manual_snippet(cfg),
            },
            "dsh": {
                "path": str(dsh_path),
                "installed": dsh.is_installed(),
            },
            "harness_recorded": saved is not None,
            "proxy_url": f"http://127.0.0.1:{cfg.proxy_port}/v1",
            "active_model": cfg.served_model_name,
        }

    @app.post("/api/harness/{target}")
    async def api_sync_harness(target: str) -> Any:
        if target not in {"opencode", "dsh"}:
            raise HTTPException(status_code=404, detail=f"Harness desconhecido: {target}")
        cfg = config.load_config()

        def _sync() -> tuple[Any, str | None]:
            existing = harness_state.load()
            merged = dict(existing) if isinstance(existing, dict) else {}
            if target not in merged:
                captured = harness_state.capture()
                if target in captured:
                    merged[target] = captured[target]
                    harness_state.save(merged)
            if target == "opencode":
                return opencode.sync_config(cfg), None
            return dsh.sync_config(cfg), None

        try:
            res, _ = await asyncio.to_thread(_sync)
        except (opencode.OpenCodeConfigError, dsh.DshConfigError) as exc:
            payload: dict[str, Any] = {"detail": str(exc)}
            if target == "opencode":
                payload["manual_snippet"] = _opencode_manual_snippet(cfg)
            return JSONResponse(payload, status_code=400)
        return {
            "target": target,
            "path": str(res.path),
            "model": res.model,
            "changed": res.changed,
        }

    # -- Modelo Local (`llama.cpp`) ------------------------------------------
    @app.get("/api/local-llm")
    async def api_get_local_llm() -> dict[str, Any]:
        return _local_llm_payload(state)

    @app.post("/api/local-llm/select")
    async def api_select_local_llm(body: LocalSelectRequest) -> dict[str, Any]:
        try:
            if body.model_id is not None:
                local_llm.model_by_id(body.model_id)
                state.local_manager.default_model_id = body.model_id
                if state._runner is not None:
                    state._runner.router.default_local_model_id = body.model_id
                state.store.set_setting("local_model_id", body.model_id)
            if body.backend is not None:
                local_llm.binary_asset_for(body.backend)
                state.local_manager.default_backend = body.backend
                state.store.set_setting("local_backend", body.backend)
        except local_llm.LocalLlmError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _local_llm_payload(state)

    @app.post("/api/local-llm/download", status_code=202)
    async def api_download_local_llm(body: LocalActionRequest) -> JSONResponse:
        if state.active_download_job_id is not None:
            existing = state.jobs.get(state.active_download_job_id)
            if existing is not None and existing.status == "running":
                return JSONResponse(
                    {
                        "detail": "Já existe um download do modelo local em andamento.",
                        "job_id": existing.id,
                    },
                    status_code=409,
                )

        model_id = body.model_id or state.local_manager.default_model_id
        backend = body.backend or state.local_manager.default_backend
        try:
            local_llm.model_by_id(model_id)
            local_llm.binary_asset_for(backend)
        except local_llm.LocalLlmError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        job = _Job(id=f"dl_{secrets.token_hex(6)}", kind="local_download")
        state.jobs[job.id] = job
        state.active_download_job_id = job.id

        def _worker() -> None:
            try:
                server_bin, gguf_path = state.local_manager.ensure_installed(
                    model_id,
                    backend=backend,
                    on_progress=lambda prog: job.publish("progress", asdict(prog)),
                    transport=state.local_sync_transport,
                )
                job.finish(
                    "done",
                    "done",
                    {
                        "model_id": model_id,
                        "backend": backend,
                        "server_bin": str(server_bin),
                        "gguf_path": str(gguf_path),
                    },
                )
            except local_llm.LocalLlmError as exc:
                job.finish("error", "error", {"message": str(exc)})
            except Exception as exc:
                job.finish("error", "error", {"message": str(exc)})
            finally:
                if state.active_download_job_id == job.id:
                    state.active_download_job_id = None

        threading.Thread(target=_worker, name=f"byom-{job.id}", daemon=True).start()
        return JSONResponse({"job_id": job.id, "status": "running"}, status_code=202)

    @app.get("/api/local-llm/jobs/{job_id}/events")
    async def api_local_job_events(job_id: str) -> StreamingResponse:
        job = state.jobs.get(job_id)
        if job is None or job.kind != "local_download":
            raise HTTPException(status_code=404, detail=f"Job não encontrado: {job_id}")
        return StreamingResponse(
            _stream_job_sse(job),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/local-llm/start")
    async def api_start_local_llm(body: LocalActionRequest | None = None) -> dict[str, Any]:
        req = body or LocalActionRequest()
        try:
            status = await asyncio.to_thread(
                lambda: state.local_manager.start(
                    req.model_id,
                    backend=req.backend,
                    transport=state.local_sync_transport,
                )
            )
        except local_llm.LocalLlmError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": asdict(status)}

    @app.post("/api/local-llm/stop")
    async def api_stop_local_llm() -> dict[str, Any]:
        await asyncio.to_thread(state.local_manager.stop)
        return {"status": asdict(state.local_manager.status(transport=state.local_sync_transport))}

    # -- Workspace -----------------------------------------------------------
    @app.get("/api/workspace")
    async def api_get_workspace() -> dict[str, Any]:
        ws_root = _workspace_root(state)
        return {"path": str(ws_root) if ws_root is not None else None}

    @app.post("/api/workspace")
    async def api_set_workspace(body: WorkspaceRequest) -> dict[str, Any]:
        try:
            guard = WorkspaceGuard(Path(body.path))
        except ToolSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        state.store.set_setting("workspace", str(guard.root))
        return {"path": str(guard.root)}

    @app.post("/api/workspace/pick")
    async def api_pick_workspace() -> dict[str, Any]:
        current = _workspace_root(state)
        try:
            picked = await asyncio.to_thread(
                state.pick_directory_fn, current or Path.home()
            )
        except desktop.DesktopActionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if picked is None:
            return {
                "path": str(current) if current is not None else None,
                "cancelled": True,
            }
        try:
            guard = WorkspaceGuard(picked)
        except ToolSecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        state.store.set_setting("workspace", str(guard.root))
        return {"path": str(guard.root), "cancelled": False}

    @app.delete("/api/workspace")
    async def api_clear_workspace() -> dict[str, Any]:
        state.store.set_setting("workspace", None)
        return {"path": None}

    @app.get("/api/workspace/tree")
    async def api_workspace_tree(
        path: str = ".",
        limit: int = Query(200),
    ) -> dict[str, Any]:
        ws_root = _workspace_root(state)
        if ws_root is None:
            raise HTTPException(status_code=400, detail="Nenhum workspace ativo configurado.")
        guard = WorkspaceGuard(ws_root)
        try:
            target = guard.resolve(path)
        except ToolSecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not target.is_dir():
            raise HTTPException(status_code=400, detail=f"Não é um diretório: {path}")

        bounded = max(1, min(limit, 500))
        children = [
            child for child in target.iterdir() if child.name not in _IGNORED_TREE_DIRS
        ]
        children.sort(key=lambda item: (not item.is_dir(), item.name.casefold()))
        entries = []
        for child in children[:bounded]:
            is_dir = child.is_dir()
            size = None if is_dir else child.stat().st_size
            entries.append(
                {
                    "name": child.name,
                    "path": guard.relative(child),
                    "is_dir": is_dir,
                    "size": size,
                }
            )
        return {
            "root": str(guard.root),
            "path": guard.relative(target),
            "entries": entries,
        }

    # -- Conversas, Agente (SSE) & HITL --------------------------------------
    @app.get("/api/conversations")
    async def api_list_conversations(search: str = "") -> dict[str, Any]:
        items = state.store.list_conversations(search=search)
        return {"conversations": [asdict(c) for c in items]}

    @app.post("/api/conversations", status_code=201)
    async def api_create_conversation(body: ConversationCreateRequest) -> dict[str, Any]:
        if body.brain_mode not in ("auto", "local", "colab"):
            raise HTTPException(status_code=400, detail=f"brain_mode inválido: {body.brain_mode}")
        workspace_val: str | None
        if body.workspace is not None:
            try:
                workspace_val = str(WorkspaceGuard(Path(body.workspace)).root)
            except ToolSecurityError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            ws_root = _workspace_root(state)
            workspace_val = str(ws_root) if ws_root is not None else None
        conv = state.store.create_conversation(
            title=body.title.strip() or "Nova conversa",
            brain_mode=body.brain_mode,
            workspace=workspace_val,
        )
        return {"conversation": asdict(conv)}

    @app.get("/api/conversations/{conversation_id}")
    async def api_get_conversation(conversation_id: str) -> dict[str, Any]:
        conv = state.store.get_conversation(conversation_id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        messages = [asdict(m) for m in state.store.list_messages(conversation_id)]
        approvals = [
            _serialize_approval(a) for a in state.list_pending_approvals(conversation_id)
        ]
        artifacts = [
            _artifact_payload(a)
            for a in state.store.list_artifacts(conversation_id=conversation_id)
        ]
        return {
            "conversation": asdict(conv),
            "messages": messages,
            "pending_approvals": approvals,
            "artifacts": artifacts,
        }

    @app.patch("/api/conversations/{conversation_id}")
    async def api_patch_conversation(
        conversation_id: str,
        body: ConversationPatchRequest,
    ) -> dict[str, Any]:
        existing = state.store.get_conversation(conversation_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        if body.brain_mode is not None and body.brain_mode not in ("auto", "local", "colab"):
            raise HTTPException(status_code=400, detail=f"brain_mode inválido: {body.brain_mode}")

        kwargs: dict[str, Any] = {}
        if body.title is not None:
            kwargs["title"] = body.title.strip() or existing.title
        if body.brain_mode is not None:
            kwargs["brain_mode"] = body.brain_mode
        if body.clear_workspace:
            kwargs["workspace"] = None
        elif body.workspace is not None:
            try:
                kwargs["workspace"] = str(WorkspaceGuard(Path(body.workspace)).root)
            except ToolSecurityError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        updated = state.store.update_conversation(conversation_id, **kwargs)
        assert updated is not None
        return {"conversation": asdict(updated)}

    @app.delete("/api/conversations/{conversation_id}")
    async def api_delete_conversation(conversation_id: str) -> dict[str, Any]:
        deleted = state.store.delete_conversation(conversation_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        return {"deleted": True}

    @app.post("/api/conversations/{conversation_id}/messages")
    async def api_send_message(
        conversation_id: str,
        body: MessageSendRequest,
    ) -> StreamingResponse:
        conv = state.store.get_conversation(conversation_id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        text = body.content.strip()
        if not text:
            raise HTTPException(status_code=400, detail="A mensagem não pode ser vazia.")

        effective_mode: BrainMode = body.mode or conv.brain_mode  # type: ignore[assignment]
        if effective_mode not in ("auto", "local", "colab"):
            raise HTTPException(status_code=400, detail=f"Modo inválido: {effective_mode}")

        effective_ws: str | None = conv.workspace
        if body.workspace is not None:
            try:
                effective_ws = str(WorkspaceGuard(Path(body.workspace)).root)
            except ToolSecurityError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif effective_ws is None:
            ws_root = _workspace_root(state)
            effective_ws = str(ws_root) if ws_root is not None else None

        if conv.title == "Nova conversa":
            snippet = text[:60].replace("\n", " ").strip()
            if snippet:
                state.store.update_conversation(conversation_id, title=snippet)

        cancel_event = asyncio.Event()
        prev = state.active_turns.get(conversation_id)
        if prev is not None:
            prev.set()
        state.active_turns[conversation_id] = cancel_event

        async def _event_stream() -> AsyncIterator[str]:
            aiter = None
            try:
                runner = await asyncio.to_thread(state.get_runner)
                aiter = runner.run_turn(
                    conversation_id,
                    text,
                    mode=effective_mode,
                    workspace=effective_ws,
                    attachments=tuple(body.attachments),
                    media_transport=state.media_transport,
                    local_sync_transport=state.local_sync_transport,
                    local_async_transport=state.local_async_transport,
                    colab_model_override=state.colab_model_override,
                    local_model_override=state.local_model_override,
                ).__aiter__()
                while True:
                    if cancel_event.is_set():
                        yield _sse_frame("cancelled", {"conversation_id": conversation_id})
                        break
                    next_task = asyncio.create_task(aiter.__anext__())
                    cancel_task = asyncio.create_task(cancel_event.wait())
                    done, pending = await asyncio.wait(
                        {next_task, cancel_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await task
                    if cancel_task in done and cancel_event.is_set():
                        yield _sse_frame("cancelled", {"conversation_id": conversation_id})
                        break
                    try:
                        ev = next_task.result()
                    except StopAsyncIteration:
                        break
                    yield _sse_frame(ev.kind, ev.data)
            except (
                ToolSecurityError,
                local_llm.LocalLlmError,
                session.SessionError,
            ) as exc:
                yield _sse_frame("error", {"message": str(exc)})
            except Exception as exc:
                yield _sse_frame("error", {"message": str(exc)})
            finally:
                if aiter is not None:
                    with contextlib.suppress(Exception):
                        await aiter.aclose()
                if state.active_turns.get(conversation_id) is cancel_event:
                    state.active_turns.pop(conversation_id, None)

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/conversations/{conversation_id}/cancel")
    async def api_cancel_turn(conversation_id: str) -> dict[str, Any]:
        ev = state.active_turns.get(conversation_id)
        if ev is None:
            return {"cancelled": False}
        ev.set()
        return {"cancelled": True}

    @app.post("/api/approvals/{approval_id}")
    async def api_resolve_approval(
        approval_id: str,
        body: ApprovalDecisionRequest,
    ) -> StreamingResponse:
        runner = state._runner
        pending = None if runner is None else runner.get_pending_approval(approval_id)
        if pending is None:
            raise HTTPException(
                status_code=404,
                detail=f"Aprovação não encontrada ou já processada: {approval_id}",
            )
        if body.decision == "edit" and body.edited_args is None:
            raise HTTPException(
                status_code=400,
                detail="edited_args é obrigatório quando decision='edit'.",
            )

        async def _resume_stream() -> AsyncIterator[str]:
            assert runner is not None
            try:
                async for ev in runner.resume_approval(
                    approval_id,
                    decision=body.decision,
                    edited_args=body.edited_args,
                    reason=body.reason,
                ):
                    yield _sse_frame(ev.kind, ev.data)
            except (
                ToolSecurityError,
                local_llm.LocalLlmError,
                session.SessionError,
            ) as exc:
                yield _sse_frame("error", {"message": str(exc)})
            except Exception as exc:
                yield _sse_frame("error", {"message": str(exc)})

        return StreamingResponse(
            _resume_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # -- Estúdio de Mídia & Artefatos ----------------------------------------
    @app.post("/api/media/images/generate")
    async def api_media_image_generate(body: ImageGenerateRequest) -> dict[str, Any]:
        out_dir = _validate_output_dir(body.output_dir, state)
        cfg = config.load_config()
        defaults = media.generation_defaults(cfg)
        steps = int(defaults.get("steps", 25)) if body.steps is None else body.steps
        guidance = float(defaults.get("guidance", 1.0)) if body.guidance is None else body.guidance
        if steps <= 0:
            raise HTTPException(status_code=400, detail="steps deve ser maior que zero.")
        method = defaults.get("sample_method")
        sigmas = defaults.get("custom_sigmas")
        req = media.ImageRequest(
            prompt=body.prompt,
            size=body.size,
            steps=steps,
            guidance=guidance,
            output_dir=out_dir,
            sample_method=method if isinstance(method, str) else None,
            custom_sigmas=tuple(float(s) for s in sigmas) if isinstance(sigmas, list) else None,
        )
        try:
            res = await asyncio.to_thread(
                lambda: media.generate_or_edit_image(
                    cfg.proxy_port, req, transport=state.media_transport
                )
            )
        except media.MediaError as exc:
            raise HTTPException(status_code=_media_error_status(exc), detail=str(exc)) from exc

        art = state.store.add_artifact(
            kind="image",
            path=res.saved_path,
            mime_type=media._mime_for(res.saved_path),
            prompt=body.prompt,
            metadata={
                "size": body.size,
                "steps": steps,
                "guidance": guidance,
                "bytes": len(res.data),
            },
        )
        return {"artifact": _artifact_payload(art), "url": f"/api/artifacts/{art.id}/content"}

    @app.post("/api/media/images/edit")
    async def api_media_image_edit(
        prompt: Annotated[str, Form()],
        files: Annotated[list[UploadFile], File()],
        size: Annotated[str, Form()] = "1024x1024",
        steps: Annotated[int | None, Form()] = None,
        guidance: Annotated[float | None, Form()] = None,
        output_dir: Annotated[str | None, Form()] = None,
    ) -> dict[str, Any]:
        if not files:
            raise HTTPException(status_code=400, detail="Envie ao menos uma imagem para edição.")
        out_dir = _validate_output_dir(output_dir, state)
        cfg = config.load_config()
        defaults = media.generation_defaults(cfg)
        eff_steps = int(defaults.get("steps", 25)) if steps is None else steps
        eff_guidance = float(defaults.get("guidance", 1.0)) if guidance is None else guidance
        if eff_steps <= 0:
            raise HTTPException(status_code=400, detail="steps deve ser maior que zero.")

        with tempfile.TemporaryDirectory(prefix="byom-upload-") as tmpdir:
            temp_paths: list[Path] = []
            for idx, up_file in enumerate(files):
                name = Path(up_file.filename or f"imagem-{idx}.png").name
                suffix = Path(name).suffix.lower()
                if suffix not in media.SUPPORTED_IMAGE_SUFFIXES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Formato de imagem não suportado: {suffix or name}",
                    )
                data = await up_file.read()
                if len(data) > MAX_UPLOAD_BYTES:
                    max_mib = MAX_UPLOAD_BYTES // (1024 * 1024)
                    raise HTTPException(
                        status_code=413,
                        detail=f"Arquivo {name} excede o limite de {max_mib} MiB.",
                    )
                dest = Path(tmpdir) / f"{idx:02d}-{name}"
                dest.write_bytes(data)
                temp_paths.append(dest)

            method = defaults.get("sample_method")
            sigmas = defaults.get("custom_sigmas")
            req = media.ImageRequest(
                prompt=prompt,
                images=tuple(temp_paths),
                size=size,
                steps=eff_steps,
                guidance=eff_guidance,
                output_dir=out_dir,
                sample_method=method if isinstance(method, str) else None,
                custom_sigmas=(
                    tuple(float(s) for s in sigmas) if isinstance(sigmas, list) else None
                ),
            )
            try:
                res = await asyncio.to_thread(
                    lambda: media.generate_or_edit_image(
                        cfg.proxy_port, req, transport=state.media_transport
                    )
                )
            except media.MediaError as exc:
                raise HTTPException(
                    status_code=_media_error_status(exc), detail=str(exc)
                ) from exc

        art = state.store.add_artifact(
            kind="image",
            path=res.saved_path,
            mime_type=media._mime_for(res.saved_path),
            prompt=prompt,
            metadata={
                "edited": True,
                "input_count": len(files),
                "size": size,
                "steps": eff_steps,
                "guidance": eff_guidance,
                "bytes": len(res.data),
            },
        )
        return {"artifact": _artifact_payload(art), "url": f"/api/artifacts/{art.id}/content"}

    @app.post("/api/media/audio/speech")
    async def api_media_audio_speech(body: AudioSpeechRequest) -> dict[str, Any]:
        out_dir = _validate_output_dir(body.output_dir, state)
        cfg = config.load_config()
        req = media.AudioRequest(
            text=body.text,
            voice=body.voice,
            language=body.language,
            output_dir=out_dir,
        )
        try:
            res = await asyncio.to_thread(
                lambda: media.generate_audio(
                    cfg.proxy_port, req, transport=state.media_transport
                )
            )
        except media.MediaError as exc:
            raise HTTPException(status_code=_media_error_status(exc), detail=str(exc)) from exc

        art = state.store.add_artifact(
            kind="audio",
            path=res.saved_path,
            mime_type=res.content_type or media._mime_for(res.saved_path),
            prompt=body.text,
            metadata={"voice": body.voice, "language": body.language, "bytes": len(res.data)},
        )
        return {"artifact": _artifact_payload(art), "url": f"/api/artifacts/{art.id}/content"}

    @app.get("/api/media/audio/voices")
    async def api_media_audio_voices() -> dict[str, Any]:
        cfg = config.load_config()
        try:
            voices = await asyncio.to_thread(
                lambda: media.list_voices(cfg.proxy_port, transport=state.media_transport)
            )
            return {
                "voices": voices,
                "languages": list(media.DEFAULT_AUDIO_LANGUAGES),
                "live": True,
                "warning": None,
            }
        except media.MediaError as exc:
            return {
                "voices": list(media.DEFAULT_AUDIO_VOICES),
                "languages": list(media.DEFAULT_AUDIO_LANGUAGES),
                "live": False,
                "warning": str(exc),
            }

    @app.get("/api/artifacts")
    async def api_list_artifacts(
        kind: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        items = state.store.list_artifacts(kind=kind, conversation_id=conversation_id)
        return {"artifacts": [_artifact_payload(item) for item in items]}

    @app.post("/api/artifacts/open-folder")
    async def api_open_artifacts_folder(
        body: ArtifactFolderRequest | None = None,
    ) -> dict[str, Any]:
        kind = body.kind if body is not None else "all"
        home = config.byom_home().resolve()
        sub = {"image": home / "images", "audio": home / "audio", "all": home}[kind]
        sub.mkdir(parents=True, exist_ok=True)
        try:
            opened = await asyncio.to_thread(state.reveal_path_fn, sub)
        except desktop.DesktopActionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"opened": str(opened)}

    @app.post("/api/artifacts/{artifact_id}/reveal")
    async def api_reveal_artifact(artifact_id: str) -> dict[str, Any]:
        art = state.store.get_artifact(artifact_id)
        if art is None:
            raise HTTPException(status_code=404, detail="Artefato não encontrado.")
        path = Path(art.path).resolve()
        byom_root = config.byom_home().resolve()
        ws_root = _workspace_root(state)
        allowed = _is_within(path, byom_root) or (
            ws_root is not None and _is_within(path, ws_root)
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Caminho de artefato não autorizado.")
        target = path if path.is_file() else path.parent
        if not target.exists():
            raise HTTPException(status_code=404, detail="Arquivo do artefato não existe em disco.")
        try:
            opened = await asyncio.to_thread(state.reveal_path_fn, target)
        except desktop.DesktopActionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"opened": str(opened)}

    @app.get("/api/artifacts/{artifact_id}/content")
    async def api_get_artifact_content(artifact_id: str) -> FileResponse:
        art = state.store.get_artifact(artifact_id)
        if art is None:
            raise HTTPException(status_code=404, detail="Artefato não encontrado.")
        path = Path(art.path).resolve()
        byom_root = config.byom_home().resolve()
        ws_root = _workspace_root(state)
        allowed = _is_within(path, byom_root) or (
            ws_root is not None and _is_within(path, ws_root)
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Caminho de artefato não autorizado.")
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Arquivo do artefato não existe em disco.")
        return FileResponse(path, media_type=art.mime_type, filename=path.name)

    # -- Arquivos estáticos e entrypoint SPA -------------------------------
    @app.get("/assets/{asset_path:path}")
    async def serve_ui_asset(asset_path: str) -> FileResponse:
        assets_dir = (state.ui_dist_dir / "assets").resolve()
        if not assets_dir.is_dir():
            raise HTTPException(status_code=404, detail="Assets não encontrados.")
        target = (assets_dir / asset_path).resolve()
        if not _is_within(target, assets_dir) or not target.is_file():
            raise HTTPException(status_code=404, detail="Asset não encontrado.")
        return FileResponse(target)

    def _render_ui_index() -> HTMLResponse:
        index_path = state.ui_dist_dir / "index.html"
        if index_path.is_file():
            content = _inject_token_meta(
                index_path.read_text(encoding="utf-8"), state.ui_token
            )
        else:
            content = _fallback_html(state.ui_token)
        response = HTMLResponse(content)
        response.set_cookie(
            key=UI_TOKEN_COOKIE,
            value=state.ui_token,
            httponly=False,
            samesite="strict",
            path="/",
        )
        return response

    @app.get("/", response_class=HTMLResponse)
    async def serve_root() -> HTMLResponse:
        return _render_ui_index()

    @app.get("/{full_path:path}", response_class=HTMLResponse)
    async def serve_spa_fallback(full_path: str) -> HTMLResponse:
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="Rota da API não encontrada.")
        return _render_ui_index()

    return app


def _wait_and_open_browser(host: str, port: int, url: str) -> None:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        with contextlib.suppress(OSError), socket.create_connection((host, port), timeout=0.25):
            webbrowser.open(url)
            return
        time.sleep(0.1)


def run(
    *,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    workspace: Path | None = None,
) -> int:
    """Inicia o servidor web único do Byom em `127.0.0.1:<port>`."""
    try:
        app = create_app(port=port, initial_workspace=workspace)
    except ValueError as exc:
        print(f"Erro ao iniciar servidor: {exc}", file=sys.stderr)
        return 2

    url = f"http://{DEFAULT_HOST}:{port}"
    print(f"Byom Web GUI: {url}", flush=True)

    if open_browser:
        threading.Thread(
            target=_wait_and_open_browser,
            args=(DEFAULT_HOST, port, f"{url}/"),
            name="byom-open-browser",
            daemon=True,
        ).start()

    uv_config = uvicorn.Config(
        app,
        host=DEFAULT_HOST,
        port=port,
        log_level="warning",
        access_log=False,
    )
    with contextlib.suppress(KeyboardInterrupt):
        uvicorn.Server(uv_config).run()
    return 0
