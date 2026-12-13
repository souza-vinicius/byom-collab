"""Camada pura de serviço para ambiente, catálogo, sessão Colab e ciclo de vida.

Não importa `typer`, `rich`, `questionary`, `tkinter`, `mensagens`, `webui` nem
`llm_chat`. Toda saída vai via callbacks `SessionEvent` e falhas acionáveis
sobem como `SessionError`.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from . import catalog, colab, config, harness_state, preflight, remote

REMOTE_TARBALL = "/content/byom-worker.tar.gz"
WORKER_DIR = Path(__file__).resolve().parent.parent.parent / "worker"
WORKER_FILES = (
    "bootstrap.sh",
    "build_vllm_command.py",
    "prepare_runtime.py",
    "run_vllm.sh",
    "run_runtime.sh",
    "run_gateway.sh",
    "requirements.txt",
    "requirements.lock",
    "gateway.py",
    "watchdog.py",
)

ORPHAN_MARKER = "no record in this byom"
MARKER_FILENAME = ".byom-managed"

READY_POLL_S = 3.0
SLOW_FIRST_S = 180.0
SLOW_REPEAT_S = 300.0
BOOTSTRAP_TAIL_LINES = 18
UP_INTERRUPT_TAIL_LINES = 12
DAEMON_CONFIRM_TICKS = 20
DAEMON_CONFIRM_INTERVAL_S = 0.05
TERMINATE_GRACE_S = 5.0
PORT_REAP_GRACE_POLLS = 15
PORT_REAP_POLL_S = 0.2

UP_FAILURE_TYPES = (
    colab.ColabCliError,
    remote.RemoteError,
    OSError,
    RuntimeError,
    TimeoutError,
    ValueError,
    tarfile.TarError,
)


class SessionError(RuntimeError):
    """Erro acionável na orquestração do Byom, pronto para CLI, API ou GUI."""

    def __init__(
        self,
        message: str,
        *,
        cause: str = "",
        action: str = "",
        exit_code: int = 1,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.cause = cause
        self.action = action
        self.exit_code = exit_code


EventKind = Literal[
    "step",
    "log",
    "heartbeat",
    "slow",
    "ready",
    "warning",
    "error",
    "stopped",
]


@dataclass(frozen=True)
class SessionEvent:
    kind: EventKind
    message: str
    step: str | None = None
    elapsed_s: float | None = None
    attempt: int | None = None
    status: str | None = None
    data: dict[str, Any] | None = None


EventCallback = Callable[[SessionEvent], None]


@dataclass(frozen=True)
class InitResult:
    colab_version: str
    ssh_key_path: Path
    ssh_key_created: bool
    config_path: Path
    ssh_key_backup_path: Path | None = None


@dataclass(frozen=True)
class ConfigureResult:
    profile: config.Profile
    cfg: config.Config
    config_path: Path


@dataclass(frozen=True)
class StatusSnapshot:
    cfg: config.Config
    state: config.State | None
    state_error: str | None
    orphans: tuple[colab.SessionLine, ...]
    colab_state: str | None
    colab_hardware: str | None
    colab_error: str | None
    daemon: dict[str, Any] | None
    usage: str | None
    harness_recorded: bool


@dataclass(frozen=True)
class UninstallTarget:
    home: Path
    marker_path: Path
    entries: tuple[Path, ...]


def _emit(
    emit: EventCallback | None,
    kind: EventKind,
    message: str,
    *,
    step: str | None = None,
    elapsed_s: float | None = None,
    attempt: int | None = None,
    status: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    if emit is not None:
        emit(
            SessionEvent(
                kind=kind,
                message=message,
                step=step,
                elapsed_s=elapsed_s,
                attempt=attempt,
                status=status,
                data=data,
            )
        )


def worker_dir() -> Path:
    override = os.environ.get("BYOM_WORKER_DIR")
    return Path(override) if override else WORKER_DIR


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_session_name() -> str:
    return f"byom-{secrets.token_hex(4)}"


def hardware_matches(requested: str, hardware: str) -> bool:
    aliases = {"G4": ("G4", "RTX PRO 6000")}
    normalized = requested.strip().upper()
    if not normalized:
        return False
    expected = aliases.get(normalized, (normalized,))
    actual = hardware.upper()
    return any(name in actual for name in expected)


def package_owners() -> dict[str, str]:
    """profile_id -> publicador dos pesos, derivado do repositório de cada perfil."""
    return {
        profile.id: catalog.package_owner(
            catalog.package_source(profile.worker, str(profile.settings.get("model", "")))
        )
        for profile in config.available_profiles()
    }


def _load_config_or_raise() -> config.Config:
    try:
        return config.load_config()
    except config.ConfigError as exc:
        raise SessionError(f"Invalid configuration: {exc}") from exc


def validate_safe_byom_dir(path: Path) -> Path:
    """Reject empty, relative `.`/`..`, symlink, filesystem root, and user home paths."""
    raw = str(path).strip()
    if not raw or raw in {".", ".."}:
        raise SessionError(f"Caminho inválido para o diretório do byom: {str(path)!r}")
    if not path.is_absolute():
        raise SessionError(
            f"Recusando operar sobre caminho relativo: {raw!r}; use um caminho absoluto"
        )
    if path.is_symlink():
        raise SessionError(f"Recusando operar sobre symlink no diretório do byom: {path}")
    resolved = path.resolve()
    home_resolved = Path.home().resolve()
    if resolved == Path(resolved.anchor) or resolved.parent == resolved:
        raise SessionError(f"Recusando operar sobre a raiz do sistema: {resolved}")
    if resolved == home_resolved:
        raise SessionError(f"Recusando operar sobre o diretório home do usuário: {resolved}")
    if path.exists() and not path.is_dir():
        raise SessionError(f"Caminho do byom existe e não é um diretório: {path}")
    return path


def _resolve_safe_home() -> Path:
    try:
        home = config.byom_home()
    except config.ConfigError as exc:
        raise SessionError(str(exc)) from exc
    return validate_safe_byom_dir(home)


def ensure_marker(home: Path) -> Path:
    """Write the `.byom-managed` marker that gates safe uninstall."""
    marker_path = home / MARKER_FILENAME
    payload = json.dumps({"managed_by": "byom", "version": 1}, indent=2) + "\n"
    config.atomic_write_text(marker_path, payload, mode=0o600)
    return marker_path


def ensure_managed_home() -> Path:
    """Create `byom_home()`, tighten permissions and ensure the `.byom-managed` marker."""
    home = _resolve_safe_home()
    home.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            home.chmod(0o700)
    ensure_marker(home)
    return home


def inspect_uninstall_target() -> UninstallTarget:
    """Validate safety preconditions and list everything inside `byom_home()`."""
    home = _resolve_safe_home()
    if not home.exists():
        raise SessionError(f"Diretório do byom não encontrado: {home}")
    if not home.is_dir():
        raise SessionError(f"Caminho não é um diretório: {home}")

    marker_path = home / MARKER_FILENAME
    if marker_path.is_symlink() or not marker_path.is_file():
        raise SessionError(
            f"Recusando remover {home}: arquivo-marcador {MARKER_FILENAME!r} não encontrado."
        )

    entries = tuple(sorted(home.iterdir(), key=lambda entry: entry.name))
    return UninstallTarget(home=home, marker_path=marker_path, entries=entries)


def execute_uninstall(target: UninstallTarget) -> None:
    """Re-check safety preconditions and remove only `target.home`."""
    validate_safe_byom_dir(target.home)
    if (
        target.marker_path.is_symlink()
        or not target.marker_path.is_file()
        or target.marker_path.parent.resolve() != target.home.resolve()
    ):
        raise SessionError(
            f"Recusando remover {target.home}: marcador inválido ({target.marker_path})."
        )
    shutil.rmtree(target.home)


def _generate_ssh_key(key_path: Path) -> None:
    key_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [
                "ssh-keygen",
                "-t",
                "ed25519",
                "-N",
                "",
                "-C",
                "byom",
                "-f",
                str(key_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        raise SessionError(
            f"Falha ao gerar chave SSH em {key_path}: {detail or exc}",
            cause=detail or str(exc),
            action="Verifique se `ssh-keygen` está instalado e tente novamente.",
        ) from exc
    if os.name == "posix":
        with contextlib.suppress(OSError):
            key_path.chmod(0o600)


def _backup_invalid_ssh_key(key_path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    suffix_idx = 0
    while True:
        tag = f"invalido-{stamp}" if suffix_idx == 0 else f"invalido-{stamp}-{suffix_idx}"
        candidate = key_path.with_name(f"{key_path.name}.{tag}.bak")
        if not candidate.exists():
            break
        suffix_idx += 1

    key_path.rename(candidate)
    pub_path = key_path.with_name(f"{key_path.name}.pub")
    if pub_path.exists():
        pub_backup = pub_path.with_name(f"{pub_path.name}.{tag}.bak")
        if not pub_backup.exists():
            pub_path.rename(pub_backup)
    return candidate


def init_environment(
    *,
    emit: EventCallback | None = None,
    replace_invalid_ssh_key: bool = False,
) -> InitResult:
    """Check local dependencies, create the SSH key if needed, and save config.toml."""
    if shutil.which("ssh") is None:
        raise SessionError("`ssh` client not found in PATH")
    try:
        version = colab.version()
    except colab.ColabNotInstalled as exc:
        raise SessionError(str(exc)) from exc
    except colab.ColabCliError as exc:
        raise SessionError(f"Colab CLI returned an error: {exc}") from exc

    _emit(emit, "log", f"Colab CLI: {version or 'unknown version'}")

    try:
        proc = colab.run(["sessions"], check=False)
    except colab.ColabCliError as exc:
        raise SessionError(
            f"Colab CLI returned an error: {exc}",
            cause=str(exc),
            action="Execute `colab sessions` no terminal e tente novamente.",
        ) from exc
    if proc.returncode != 0:
        saida = proc.stderr or proc.stdout or b""
        if isinstance(saida, bytes):
            saida = saida.decode(errors="replace")
        detalhe = colab.tail(str(saida).strip())
        if "auth" in detalhe.lower() or "login" in detalhe.lower():
            acao = "Run `colab sessions` and complete the login flow before using byom."
        else:
            acao = (
                "Run `colab sessions` in a terminal to read the CLI error, fix it, "
                "then tente preparar o ambiente novamente."
            )
        raise SessionError(
            "Colab CLI could not list sessions.\n"
            f"  Last CLI output: {detalhe or 'none'}\n"
            f"  What to do: {acao}",
            cause=detalhe or "none",
            action=acao,
        )

    cfg = _load_config_or_raise()
    ssh_created = False
    backup_path: Path | None = None
    if not cfg.ssh_key_path.exists():
        _generate_ssh_key(cfg.ssh_key_path)
        ssh_created = True
        _emit(emit, "log", f"Created SSH key at {cfg.ssh_key_path}")
    else:
        problem = remote.validate_ssh_key(cfg.ssh_key_path)
        if problem:
            if not replace_invalid_ssh_key:
                raise SessionError(
                    f"Chave SSH inválida: {problem}",
                    cause=problem,
                    action=(
                        "Use 'Fazer backup e regenerar chave SSH' "
                        "na aba Ambiente & Integrações."
                    ),
                )
            backup_path = _backup_invalid_ssh_key(cfg.ssh_key_path)
            _emit(emit, "warning", f"Backup da chave SSH inválida salvo em {backup_path}")
            _generate_ssh_key(cfg.ssh_key_path)
            ssh_created = True
            _emit(emit, "log", f"Nova chave SSH gerada em {cfg.ssh_key_path}")
        else:
            _emit(emit, "log", f"SSH key already exists at {cfg.ssh_key_path}")

    ensure_managed_home()
    path = config.save_config(cfg)
    _emit(emit, "log", f"Configuration saved to {path}")
    _emit(emit, "ready", "Ready")
    return InitResult(
        colab_version=version or "",
        ssh_key_path=cfg.ssh_key_path,
        ssh_key_created=ssh_created,
        config_path=path,
        ssh_key_backup_path=backup_path,
    )


def configure_profile(profile_id: str) -> ConfigureResult:
    """Apply a profile without changing local ports or options."""
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        raise SessionError(str(exc)) from exc
    if state is not None:
        raise SessionError(
            f"Stop session '{state.session}' with `byom down` before switching profiles"
        )
    cfg = _load_config_or_raise()
    try:
        profile = config.apply_profile(cfg, profile_id)
    except ValueError as exc:
        raise SessionError(str(exc)) from exc
    path = config.save_config(cfg)
    return ConfigureResult(profile=profile, cfg=cfg, config_path=path)


def build_worker_tar(cfg: config.Config, state: config.State, dest: Path) -> None:
    """Build the bundle with worker files and `session.json`."""
    worker = worker_dir()
    missing = [name for name in WORKER_FILES if not (worker / name).is_file()]
    if missing:
        raise SessionError(f"Worker files missing from {worker}: {', '.join(missing)}")

    model_id, variant_id = config.active_catalog_ref(cfg)
    model_entry = catalog.model_by_id(model_id)
    worker_settings = dict((config.load_profile(cfg.profile).worker or {}) if cfg.profile else {})
    worker_settings.setdefault("sampling", dict(model_entry.sampling))
    payload = json.dumps(
        {
            "nonce": state.nonce,
            "model": cfg.model,
            "gpu": cfg.gpu,
            "gpu_high_mem": cfg.gpu_high_mem,
            "runtime": cfg.runtime,
            "catalog_model": model_id,
            "catalog_variant": variant_id,
            "worker": worker_settings,
            "served_model_name": cfg.served_model_name,
            "vllm_port": cfg.vllm_port,
            "gateway_port": cfg.gateway_port,
            "reasoning_effort": cfg.reasoning_effort,
            "thinking_policy": asdict(model_entry.thinking) if model_entry.thinking else None,
            "generation_defaults": dict(model_entry.generation_defaults) or None,
            "image_roles": dict(worker_settings.get("image_roles") or {}) or None,
            "idle_timeout_min": cfg.idle_timeout_min,
            "max_job_min": cfg.max_job_min,
            "watchdog_timeout_s": cfg.watchdog_timeout_s,
            "max_model_len": cfg.max_model_len,
            "gpu_memory_utilization": cfg.gpu_memory_utilization,
            "kv_cache_dtype": cfg.kv_cache_dtype,
            "enable_auto_tool_choice": cfg.enable_auto_tool_choice,
            "tool_call_parser": cfg.tool_call_parser,
            "reasoning_parser": cfg.reasoning_parser,
            "vllm_spec": cfg.vllm_spec,
            "vllm_enforce_eager": cfg.vllm_enforce_eager,
            "vllm_language_model_only": cfg.vllm_language_model_only,
        },
        indent=2,
    ).encode()

    with tarfile.open(dest, "w:gz") as tar:
        for name in WORKER_FILES:
            tar.add(worker / name, arcname=name)
        info = tarfile.TarInfo("session.json")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))


def _declare_daemon_pid() -> None:
    """Run between fork and exec: publish this child's PID to the daemon."""
    os.environ["BYOM_DAEMON_EXPECTED_PID"] = str(os.getpid())


def start_daemon() -> int:
    """Start the local daemon (proxy + tunnel) and return its PID."""
    log_path = config.config_dir() / "logs" / "daemon.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(log_path, "ab")  # noqa: SIM115
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "byom", "_daemon"],
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            start_new_session=True,
            preexec_fn=_declare_daemon_pid,
        )
    finally:
        handle.close()
    return proc.pid


def daemon_status(
    cfg: config.Config, *, expected_session: str | None = None
) -> dict[str, Any] | None:
    try:
        response = httpx.get(f"http://127.0.0.1:{cfg.proxy_port}/__byom/status", timeout=3.0)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if expected_session is not None and payload.get("session") != expected_session:
        worker = payload.setdefault("worker", {})
        worker["state"] = "unavailable"
        worker["error"] = "local daemon is serving a different session"
    return payload


def wait_ready(
    cfg: config.Config,
    timeout_s: float,
    *,
    expected_session: str | None = None,
    state: config.State | None = None,
    on_heartbeat: Callable[[float, int, str], None] | None = None,
    on_slow: Callable[[float, str], None] | None = None,
    emit: EventCallback | None = None,
) -> dict[str, Any]:
    """Wait for the gateway to validate the nonce and load the model."""
    inicio = time.monotonic()
    deadline = time.monotonic() + timeout_s
    last = ""
    silences = 0
    iteracoes = 0
    proxima_lentidao = SLOW_FIRST_S
    while time.monotonic() < deadline:
        iteracoes += 1
        if (
            state is not None
            and state.daemon_pid
            and pid_is_byom(
                state.daemon_pid, state.daemon_start_ticks, expected_session or ""
            )
            is False
        ):
            raise TimeoutError(
                f"o daemon local (pid {state.daemon_pid}) não existe mais; "
                f"a porta {cfg.proxy_port} pode estar ocupada — veja "
                f"{config.config_dir() / 'logs' / 'daemon.log'}"
            )
        payload = daemon_status(cfg, expected_session=expected_session)
        if payload is not None:
            silences = 0
            worker = payload.get("worker", {})
            if worker.get("state") == "ready":
                return payload
            tunnel = payload.get("tunnel") or {}
            watchdog = payload.get("watchdog") or {}
            motivos = [
                str(valor)
                for valor in (
                    worker.get("error"),
                    tunnel.get("last_error"),
                    watchdog.get("last_error"),
                )
                if valor
            ]
            motivo = " | ".join(motivos) or "sem motivo informado"
            if worker.get("state") == "unavailable" and (
                worker.get("vllm_down")
                or tunnel.get("state") == "failed"
                or watchdog.get("state") == "gave_up"
            ):
                raise TimeoutError(f"worker indisponível: {motivo}")
            current = f"{worker.get('state')}: {worker.get('error') or 'waiting'}"
            if worker.get("warming_up"):
                current = (
                    "compilando kernels CUDA do prompt "
                    "(primeira carga na T4 pode levar minutos)"
                )
            elif worker.get("warmup_error"):
                current = f"initializing: warmup do runtime falhou ({worker['warmup_error']})"
            if current != last:
                _emit(emit, "log", f"  Worker {current}")
                last = current
            decorrido = time.monotonic() - inicio
            if on_heartbeat is not None:
                tentativa = round(decorrido / READY_POLL_S) if READY_POLL_S > 0 else iteracoes
                on_heartbeat(decorrido, max(1, tentativa), current)
            if on_slow is not None and decorrido >= proxima_lentidao:
                proxima_lentidao += SLOW_REPEAT_S
                on_slow(decorrido, current)
        else:
            silences += 1
            if silences >= 3:
                raise TimeoutError(
                    f"o daemon local parou de responder em {silences} ciclos "
                    f"(porta {cfg.proxy_port} ocupada ou processo encerrado); "
                    f"veja {config.config_dir() / 'logs' / 'daemon.log'}"
                )
            if last != "daemon":
                _emit(emit, "log", "  Waiting for the local daemon to respond")
                last = "daemon"
            decorrido = time.monotonic() - inicio
            if on_slow is not None and decorrido >= proxima_lentidao:
                proxima_lentidao += SLOW_REPEAT_S
                on_slow(decorrido, "sem resposta do daemon")
        time.sleep(READY_POLL_S)
    raise TimeoutError(
        f"Worker did not become ready within {int(timeout_s)}s "
        f"(last state: {last or 'no status from the daemon'})"
    )


def orphan_line(line: colab.SessionLine) -> str:
    """Describe an orphan and how to stop it, with name and endpoint."""
    endpoint = line.endpoint or "endpoint desconhecido"
    if line.name:
        return f"  - {line.name} ({endpoint}) — `colab stop -s {line.name}`"
    return f"  - [?] ({endpoint}) — only the Colab panel can stop this one"


def check_orphans() -> None:
    """Block allocation while backend sessions have no local record."""
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        raise SessionError(f"Cannot check the registered session: {exc}") from exc
    known = {state.session} if state is not None else set()
    try:
        orphans = colab.unregistered_sessions(known)
    except colab.ColabCliError as exc:
        raise SessionError(f"Could not check for orphaned Colab sessions: {exc}") from exc
    if not orphans:
        return
    lines = "\n".join(orphan_line(line) for line in orphans)
    raise SessionError(
        f"Sessions still allocated with {ORPHAN_MARKER}:\n"
        f"{lines}\n"
        "Stop them as shown above (or with `byom down`) before allocating again."
    )


def port_free(port: int) -> bool:
    """True quando ninguém está escutando em `127.0.0.1:<port>`."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def check_proxy_port(cfg: config.Config) -> None:
    """Recusa alocar GPU quando a porta local do proxy ou do túnel já está ocupada."""
    for label, port in (("proxy", cfg.proxy_port), ("túnel", cfg.tunnel_port)):
        if port_free(port):
            continue
        reaped = remote.reap_tunnel_masters(
            [(cfg.tunnel_port, cfg.gateway_port)], config.config_dir()
        )
        for _ in range(PORT_REAP_GRACE_POLLS):
            if not reaped or port_free(port):
                break
            time.sleep(PORT_REAP_POLL_S)
        if port_free(port):
            continue
        detalhe = ""
        if reaped:
            detalhe = (
                f"\n{reaped} mestre(s) de túnel órfão(s) do byom foram encerrados, "
                f"mas a porta {port} continua em uso."
            )
        raise SessionError(
            f"a porta {port} do {label} já está em uso por outro processo.{detalhe} "
            "Encerre o processo que a ocupa (ou rode `byom down`) antes de alocar a GPU."
        )


def prepare_session(
    cfg: config.Config,
    existing: config.State | None,
    force: bool,
    *,
    emit: EventCallback | None = None,
) -> None:
    """Resolve prior state before the GPU is allocated. `up` never touches agent configs."""
    if existing is not None and not force:
        raise SessionError(
            f"Session '{existing.session}' is already registered. Use `byom status` or `byom down`."
        )
    if force and not stop_session(cfg, emit=emit, acquire_lock=False):
        raise SessionError("Could not confirm shutdown; no new session was created")
    check_proxy_port(cfg)
    check_orphans()


def create_colab_session(
    cfg: config.Config, name: str, *, emit: EventCallback | None = None
) -> None:
    """Allocate the backend VM."""
    _emit(emit, "log", f"Creating session '{name}' with GPU {cfg.gpu}")
    if cfg.gpu_high_mem:
        colab.new(name, cfg.gpu, high_mem=True)
    else:
        colab.new(name, cfg.gpu)


def record_allocation(name: str, *, emit: EventCallback | None = None) -> config.State:
    """Persist the session identity as soon as the VM exists."""
    state = config.State(
        session=name, endpoint="", nonce=secrets.token_hex(16), created_at=now_iso()
    )
    config.save_state(state)
    enrich_endpoint(state, emit=emit)
    return state


def enrich_endpoint(state: config.State, *, emit: EventCallback | None = None) -> None:
    """Fill `state.endpoint` from the CLI; failure keeps the record as it is."""
    try:
        line = colab.status_line(state.session)
    except colab.ColabCliError as exc:
        _emit(emit, "log", f"  Endpoint not resolved yet ({exc}); the tunnel retries it later")
        return
    if line is None or not line.endpoint:
        return
    state.endpoint = line.endpoint
    try:
        config.update_state(endpoint=line.endpoint, expected_session=state.session)
    except config.StateFileError:  # pragma: no cover - a corrida exigiria escrita externa
        return


def stop_allocation(
    name: str, endpoint: str = "", *, emit: EventCallback | None = None
) -> bool:
    """Stop an allocated session by name and try to confirm the deallocation."""
    _emit(emit, "log", f"Stopping session '{name}'")
    if not endpoint:
        try:
            loaded = config.load_state()
        except config.StateFileError:
            loaded = None
        if loaded is not None and loaded.session == name:
            endpoint = loaded.endpoint

    interrupted: KeyboardInterrupt | None = None
    try:
        colab.stop(name)
    except KeyboardInterrupt as exc:
        interrupted = exc
        _emit(emit, "warning", f"Interrupted while stopping '{name}'; confirming session state...")
    except colab.ColabCliError as exc:
        _emit(emit, "warning", f"Warning: `colab stop -s {name}` failed ({exc})")

    confirmed = False
    try:
        confirmed = not colab.is_allocated(name, endpoint)
    except KeyboardInterrupt as exc:
        interrupted = exc
        confirmed = False
    except colab.ColabCliError as exc:
        _emit(emit, "warning", f"Warning: could not confirm shutdown ({exc})")
        confirmed = False

    if not confirmed:
        _emit(emit, "warning", "Unknown: could not confirm deallocation")
        _emit(emit, "warning", "  The VM may still be consuming compute units; run `byom down`")
        if interrupted is not None:
            raise interrupted
        return False
    try:
        config.clear_state(expected_session=name)
    except config.StateFileError as exc:
        _emit(emit, "warning", f"Warning: {exc}")
        if interrupted is not None:
            raise interrupted from exc
        return False
    remote.forget_session_host_key(name)
    restore_harness(emit=emit)
    _emit(emit, "stopped", "Session stopped (confirmed by Colab)")
    if interrupted is not None:
        raise interrupted
    return True


def is_transient_ssh_drop(exc: remote.RemoteError, client: remote.Remote) -> bool:
    """True when bootstrap failed due to a dropped SSH master/WebSocket tunnel."""
    alive_fn = getattr(client, "alive", None)
    if callable(alive_fn) and not alive_fn():
        return True
    msg = str(exc)
    return any(
        marker in msg
        for marker in (
            "Broken pipe",
            "Connection closed",
            "Connection reset",
            "exit code 255",
            "is not active",
        )
    )


def bootstrap_worker(
    cfg: config.Config,
    state: config.State,
    client: remote.Remote,
    *,
    on_line: Callable[[str], None] | None = None,
    emit: EventCallback | None = None,
) -> None:
    """Verify hardware, upload the worker bundle and start it on the VM."""
    hardware = client.gpu_name()
    if not hardware_matches(cfg.gpu, hardware):
        raise RuntimeError(
            f"Allocated hardware is '{hardware or 'unknown'}'; expected {cfg.gpu}"
        )
    _emit(emit, "log", f"Confirmed hardware: {hardware}")

    with tempfile.TemporaryDirectory() as tmp:
        tarball = Path(tmp) / "worker.tar.gz"
        build_worker_tar(cfg, state, tarball)
        _emit(emit, "log", "Uploading worker")
        client.upload(tarball, REMOTE_TARBALL)

        _emit(
            emit,
            "log",
            f"Running bootstrap (installing dependencies and starting {cfg.runtime})",
        )
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            saida_tentativa = ""
            try:
                result = client.run(
                    f"mkdir -p /content/byom && tar xzf {REMOTE_TARBALL} -C /content/byom "
                    "&& bash /content/byom/bootstrap.sh",
                    timeout=3600,
                    check=False,
                    on_line=on_line,
                )
                saida_tentativa = result.output
                if not result.ok:
                    raise remote.RemoteError(
                        f"Remote command failed (exit code {result.returncode}): "
                        f"{colab.tail(result.output)}"
                    )
                break
            except remote.RemoteError as exc:
                if not is_transient_ssh_drop(exc, client) or attempt >= max_attempts:
                    origem = saida_tentativa or str(exc)
                    for linha in [ln for ln in origem.splitlines() if ln.strip()][
                        -BOOTSTRAP_TAIL_LINES:
                    ]:
                        _emit(emit, "log", f"  {linha}")
                    raise
                _emit(
                    emit,
                    "warning",
                    f"Warning: SSH connection dropped during bootstrap "
                    f"(attempt {attempt}/{max_attempts}); reconnecting and resuming...",
                )
                client.stop()
                client.start()
                if not client.run(f"test -f {REMOTE_TARBALL}", check=False).ok:
                    client.upload(tarball, REMOTE_TARBALL)
        lines = [line for line in result.output.splitlines() if line.strip()]
        if lines:
            _emit(emit, "log", f"  {lines[-1]}")


def register_daemon(cfg: config.Config, state: config.State) -> None:
    """Start the daemon, confirm it survived, and merge its PID into the state."""
    pid = start_daemon()
    ticks = config.process_start_ticks(pid)
    for _ in range(DAEMON_CONFIRM_TICKS):
        if pid_is_byom(pid, ticks) is True:
            break
        time.sleep(DAEMON_CONFIRM_INTERVAL_S)
    else:
        raise RuntimeError(
            f"o daemon local (pid {pid}) morreu logo após iniciar; a porta "
            f"{cfg.proxy_port} do proxy provavelmente já está em uso — encerre o "
            f"processo que a ocupa (veja {config.config_dir() / 'logs' / 'daemon.log'})"
        )
    state.daemon_pid = pid
    state.daemon_start_ticks = ticks
    config.update_state(
        expected_session=state.session,
        daemon_pid=state.daemon_pid,
        daemon_start_ticks=state.daemon_start_ticks,
    )


def up_failure_action(exc: Exception) -> str:
    """Return an actionable recovery hint for `byom up` failures."""
    if isinstance(exc, colab.ColabBackendUnavailable):
        return (
            "Temporary Colab allocation service unavailability (HTTP 5xx), not a "
            "compute-unit balance issue. Wait a few minutes and retry, or select another GPU."
        )
    if isinstance(exc, colab.ColabAllocationRefused):
        return (
            "Colab refused the allocation due to active session or usage limits (HTTP 412). "
            "Stop other Colab sessions or wait a few minutes and retry."
        )
    if isinstance(exc, colab.ColabAcceleratorRejected):
        return (
            "Your account lacks quota or entitlement for the requested GPU (HTTP 400). "
            "Choose another GPU in config.toml or check your Colab plan."
        )
    if isinstance(exc, TimeoutError):
        return (
            "Run `byom status` to inspect the worker and tunnel state, "
            "or run `byom down` and retry `byom up`."
        )
    if isinstance(exc, remote.RemoteError):
        return "Check your network connection and SSH key (`byom init`), then retry `byom up`."
    return (
        "Run `byom status` to inspect the session state, fix the cause above, and retry `byom up`."
    )


def preflight_model(cfg: config.Config, *, emit: EventCallback | None = None) -> None:
    """Valide os nomes dos pesos no HF antes de qualquer alocação."""
    if not cfg.profile:
        return
    profile = config.load_profile(cfg.profile)
    try:
        preflight.check_profile(profile)
    except preflight.PreflightUnavailable as exc:
        _emit(
            emit,
            "warning",
            f"Warning: preflight inconclusivo ({exc}); "
            "continuando sem validar os arquivos do modelo no HF.",
        )
    except preflight.PreflightError as exc:
        raise SessionError(str(exc)) from exc


def _mmss(segundos: float) -> str:
    total = int(max(0.0, segundos))
    return f"{total // 60:02d}:{total % 60:02d}"


def _tail_do_arquivo(path: Path | None, linhas: int) -> list[str]:
    if path is None:
        return []
    try:
        conteudo = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return conteudo.splitlines()[-linhas:]


@contextlib.contextmanager
def _open_up_tee() -> Iterator[tuple[Path | None, Callable[[str], None]]]:
    path = config.config_dir() / "logs" / "last-up.log"
    handle: io.TextIOBase | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = os.fdopen(
            os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600),
            "w",
            encoding="utf-8",
        )
    except OSError:
        handle = None

    def write_line(linha: str) -> None:
        if handle is None:
            return
        try:
            handle.write(f"{linha}\n")
            handle.flush()
        except OSError:
            pass

    try:
        yield (path if handle is not None else None), write_line
    finally:
        if handle is not None:
            with contextlib.suppress(OSError):
                handle.close()


def _run_up_transaction(
    cfg: config.Config,
    *,
    force: bool,
    verbose: bool,
    emit: EventCallback | None,
) -> config.State:
    with _open_up_tee() as (tee_path, tee_write):

        def forward_event(event: SessionEvent) -> None:
            if event.kind != "heartbeat" or verbose:
                tee_write(event.message)
            else:
                tee_write(event.message)
            if emit is not None:
                emit(event)

        def log_line(msg: str, kind: EventKind = "log", step: str | None = None) -> None:
            forward_event(SessionEvent(kind=kind, message=msg, step=step))

        inicio = time.monotonic()
        etapa = "1/5"
        log_line(
            "[1/5] Checking local configuration, GPU/model compatibility "
            "and model files on the Hub",
            kind="step",
            step="1/5",
        )
        try:
            existing = config.load_state()
        except config.StateFileError as exc:
            raise SessionError(f"Cannot start: {exc}") from exc

        try:
            fit = config.check_compatibility(cfg)
        except ValueError as exc:
            raise SessionError(f"Cannot start: {exc}") from exc
        if not fit.fits:
            alternatives = ", ".join(fit.alternatives) or "none in this catalog"
            raise SessionError(
                f"GPU/model incompatibility: {fit.reason} "
                f"Alternatives that fit {fit.gpu_id}: {alternatives}. "
                "Change the profile or the GPU in config.toml; "
                "byom will not allocate a different GPU."
            )

        key_problem = remote.validate_ssh_key(cfg.ssh_key_path)
        if key_problem:
            raise SessionError(
                f"Chave SSH inválida: {key_problem}",
                cause=key_problem,
                action=(
                    "Abra a aba 'Ambiente & Integrações' e clique em "
                    "'Fazer backup e regenerar chave SSH'."
                ),
            )

        preflight_model(cfg, emit=forward_event)

        etapa = "2/5"
        log_line("[2/5] Preparing the session", kind="step", step="2/5")
        prepare_session(cfg, existing, force, emit=forward_event)

        etapa = "3/5"
        log_line("[3/5] Allocating a Colab runtime", kind="step", step="3/5")
        name = new_session_name()
        client = remote.Remote(session=name, cfg=cfg)
        allocated = False
        state: config.State | None = None
        try:
            create_colab_session(cfg, name, emit=forward_event)
            allocated = True
            state = record_allocation(name, emit=forward_event)

            etapa = "4/5"
            log_line("[4/5] Uploading the worker and starting the model", kind="step", step="4/5")
            client.start()

            def _eco_bootstrap(linha: str) -> None:
                log_line(f"  {linha}")

            bootstrap_worker(
                cfg,
                state,
                client,
                on_line=_eco_bootstrap if verbose else None,
                emit=forward_event,
            )

            client.stop()
            register_daemon(cfg, state)

            etapa = "5/5"
            log_line("[5/5] Waiting for the model to become ready", kind="step", step="5/5")

            def _on_heartbeat(elapsed_s: float, tentativa: int, status: str) -> None:
                linha = (
                    f"  [{_mmss(elapsed_s)}] aguardando API (tentativa {tentativa}); "
                    f"último status: {status}"
                )
                forward_event(
                    SessionEvent(
                        kind="heartbeat",
                        message=linha,
                        step="5/5",
                        elapsed_s=elapsed_s,
                        attempt=tentativa,
                        status=status,
                    )
                )

            def _on_slow(elapsed_s: float, status: str) -> None:
                msg = (
                    f"  Aguardando há {int(elapsed_s // 60)} min — a etapa está demorando "
                    f"mais que o esperado; último status: {status} "
                    f"(não interrompendo; limite: {cfg.bootstrap_timeout_min} min)"
                )
                forward_event(
                    SessionEvent(
                        kind="slow",
                        message=msg,
                        step="5/5",
                        elapsed_s=elapsed_s,
                        status=status,
                    )
                )

            wait_ready(
                cfg,
                cfg.bootstrap_timeout_min * 60,
                expected_session=state.session,
                state=state,
                on_heartbeat=_on_heartbeat,
                on_slow=_on_slow,
                emit=forward_event,
            )
        except (KeyboardInterrupt, SystemExit, BaseException) as exc:
            if isinstance(exc, KeyboardInterrupt):
                log_line(
                    "Interrupted (Ctrl+C): stopping session and cleaning up local processes..."
                )
                log_line(
                    f"  Etapa atual: {etapa}; tempo decorrido: {int(time.monotonic() - inicio)}s"
                )
                for linha in _tail_do_arquivo(tee_path, UP_INTERRUPT_TAIL_LINES):
                    log_line(f"  | {linha}")
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                if allocated:
                    if state is not None:
                        terminate_local(state, emit=forward_event)
                    stop_allocation(
                        name,
                        endpoint=state.endpoint if state is not None else "",
                        emit=forward_event,
                    )
                else:
                    config.clear_state()
                raise
            if isinstance(exc, UP_FAILURE_TYPES):
                action = up_failure_action(exc)
                log_line(f"Failed: {exc}", kind="error")
                log_line(f"  What to do: {action}", kind="error")
                if allocated:
                    if state is not None:
                        terminate_local(state, emit=forward_event)
                    stop_allocation(
                        name,
                        endpoint=state.endpoint if state is not None else "",
                        emit=forward_event,
                    )
                else:
                    config.clear_state()
                raise SessionError(str(exc), action=action) from exc
            raise
        finally:
            client.stop()

        forward_event(
            SessionEvent(
                kind="ready",
                message="Worker ready",
                data={
                    "session": name,
                    "endpoint": f"http://127.0.0.1:{cfg.proxy_port}/v1",
                    "model": cfg.served_model_name,
                    "runtime": cfg.runtime,
                },
            )
        )
        return state


def start_session(
    cfg: config.Config | None = None,
    *,
    force: bool = False,
    verbose: bool = False,
    emit: EventCallback | None = None,
    acquire_lock: bool = True,
) -> config.State:
    """Run the `up` transaction under the exclusive allocation lock."""
    effective_cfg = _load_config_or_raise() if cfg is None else cfg
    if not acquire_lock:
        return _run_up_transaction(effective_cfg, force=force, verbose=verbose, emit=emit)
    try:
        with config.up_lock():
            return _run_up_transaction(effective_cfg, force=force, verbose=verbose, emit=emit)
    except config.ConfigError as exc:
        raise SessionError(str(exc)) from exc


def get_status(
    cfg: config.Config | None = None,
    *,
    probe_colab: bool = True,
    probe_usage: bool = True,
) -> StatusSnapshot:
    """Collect a structured snapshot of local config, state, Colab, and daemon."""
    effective_cfg = _load_config_or_raise() if cfg is None else cfg
    state_error: str | None = None
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        state = None
        state_error = str(exc)

    orphans: tuple[colab.SessionLine, ...] = ()
    if probe_colab:
        try:
            orphans = tuple(colab.orphan_assignments())
        except colab.ColabCliError:
            orphans = ()

    harness_recorded = harness_state.load() is not None
    if state is None:
        return StatusSnapshot(
            cfg=effective_cfg,
            state=None,
            state_error=state_error,
            orphans=orphans,
            colab_state=None,
            colab_hardware=None,
            colab_error=None,
            daemon=None,
            usage=None,
            harness_recorded=harness_recorded,
        )

    colab_state: str | None = None
    colab_hardware: str | None = None
    colab_error: str | None = None
    if probe_colab:
        try:
            line = colab.status_line(state.session)
            if line is not None:
                colab_state = "active"
                colab_hardware = line.hardware
            else:
                allocated = colab.is_allocated(state.session, state.endpoint)
                colab_state = "active" if allocated else "stopped"
        except colab.ColabCliError as exc:
            colab_state = "unknown"
            colab_error = str(exc)

    daemon = daemon_status(effective_cfg, expected_session=state.session)
    usage: str | None = None
    if probe_usage:
        usage = colab.usage()

    return StatusSnapshot(
        cfg=effective_cfg,
        state=state,
        state_error=state_error,
        orphans=orphans,
        colab_state=colab_state,
        colab_hardware=colab_hardware,
        colab_error=colab_error,
        daemon=daemon,
        usage=usage,
        harness_recorded=harness_recorded,
    )


def has_proc() -> bool:
    """True quando a plataforma expõe `/proc/self/stat` (Linux)."""
    return Path("/proc/self/stat").exists()


def process_argv(pid: int) -> list[str]:
    """argv do processo: `/proc` quando existe, `ps -p <pid> -o command=` fora dele."""
    if has_proc():
        return config.process_cmdline(pid).split()
    try:
        proc = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return proc.stdout.decode(errors="replace").split()


def has_sequence(argv: list[str], sequence: tuple[str, ...]) -> bool:
    want = list(sequence)
    size = len(want)
    return any(argv[i : i + size] == want for i in range(len(argv) - size + 1))


def structural_kind(argv: list[str], session: str = "") -> str | None:
    """Classifica o argv como processo do byom: 'daemon', 'watchdog' ou None."""
    if not argv:
        return None
    if has_sequence(argv, ("-m", "byom", "_daemon")) or (
        len(argv) >= 2 and Path(argv[0]).name == "byom" and argv[1] == "_daemon"
    ):
        return "daemon"
    if any(token.endswith("watchdog.py") for token in argv) and (
        not session or session in argv
    ):
        return "watchdog"
    return None


def pid_is_byom(pid: int, start_ticks: int | None, session: str = "") -> bool | None:
    """True/False/None: é o processo registrado, não é, ou não dá para saber."""
    if pid <= 0:
        return False
    current = config.process_start_ticks(pid)
    if current is not None:
        if start_ticks is not None:
            return current == start_ticks
        return structural_kind(process_argv(pid), session) is not None
    if has_proc():
        return False
    kind = structural_kind(process_argv(pid), session)
    return None if kind is None else True


def wait_for_exit(
    pid: int, start_ticks: int | None, timeout_s: float, session: str = ""
) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if pid_is_byom(pid, start_ticks, session) is not True:
            return True
        time.sleep(0.1)
    return pid_is_byom(pid, start_ticks, session) is not True


def clear_pid_fields(values: dict[str, int | None], expected_session: str) -> None:
    """Limpa campos de PID só no state da própria sessão."""
    try:
        config.update_state(expected_session=expected_session, **values)
    except (config.StateFileError, OSError):
        return


def terminate_local(state: config.State, *, emit: EventCallback | None = None) -> None:
    """Stop the local daemon and watchdog, verifying identity first."""
    targets = (
        ("daemon", state.daemon_pid, state.daemon_start_ticks),
        ("watchdog", state.watchdog_pid, state.watchdog_start_ticks),
    )
    for label, pid, start_ticks in targets:
        if not pid:
            continue
        veredito = pid_is_byom(pid, start_ticks, state.session)
        if veredito is None:
            _emit(
                emit,
                "warning",
                f"  {label} pid {pid}: identidade não confirmada; nenhum sinal enviado. "
                f"Confira com `ps -p {pid} -o pid,command`.",
            )
            clear_pid_fields(
                {f"{label}_pid": None, f"{label}_start_ticks": None}, state.session
            )
            continue
        if veredito is False:
            _emit(
                emit,
                "warning",
                f"  {label} pid {pid} is not the byom process registered in state.json "
                f"(stale state after a reboot?); no signal sent. "
                f"Check with `ps -p {pid} -o pid,command`.",
            )
            clear_pid_fields(
                {f"{label}_pid": None, f"{label}_start_ticks": None}, state.session
            )
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        except OSError as exc:  # pragma: no cover - system-dependent
            _emit(emit, "warning", f"Warning: could not stop process {pid}: {exc}")
            continue
        if wait_for_exit(pid, start_ticks, TERMINATE_GRACE_S, state.session):
            continue
        _emit(
            emit,
            "warning",
            f"  {label} pid {pid} ignored SIGTERM for {int(TERMINATE_GRACE_S)}s; sending SIGKILL",
        )
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError as exc:  # pragma: no cover - system-dependent
            _emit(emit, "warning", f"Warning: could not kill process {pid}: {exc}")


def restore_harness(*, emit: EventCallback | None = None) -> tuple[list[str], str | None]:
    """Devolve ao OpenCode/dsh o modelo padrão anterior ou avisa que não há registro."""
    restaurados, falha = harness_state.restore()
    if restaurados:
        _emit(emit, "log", f"Harness config restored: {', '.join(restaurados)}")
    if falha:
        _emit(emit, "warning", f"Warning: could not restore harness config ({falha})")
    if not restaurados and not falha:
        _emit(
            emit,
            "warning",
            "Warning: nothing recorded to restore; the harness default may still point "
            "to this byom endpoint (apply the harness from the TUI Harness screen, which "
            "records the previous defaults, or fix it by hand)",
        )
    return restaurados, falha


def _stop_session_unlocked(
    cfg: config.Config,
    *,
    quiet: bool = False,
    emit: EventCallback | None = None,
) -> bool:
    def log_msg(kind: EventKind, msg: str) -> None:
        if not quiet:
            _emit(emit, kind, msg)

    try:
        state = config.load_state()
    except config.StateFileError as exc:
        log_msg("error", f"Cannot stop: {exc}")
        return False
    if state is None:
        log_msg("log", "No active session.")
        return True

    try:
        log_msg("log", f"Stopping session '{state.session}'")
        colab.stop(state.session)
    except colab.ColabCliError as exc:
        log_msg("warning", f"Warning: `colab stop` failed ({exc})")

    confirmed = False
    try:
        confirmed = not colab.is_allocated(state.session, state.endpoint)
    except colab.ColabCliError as exc:
        log_msg("warning", f"Warning: could not confirm shutdown ({exc})")

    terminate_local(state, emit=None if quiet else emit)
    remote.Remote(session=state.session, cfg=cfg).stop()

    if confirmed:
        try:
            config.clear_state(expected_session=state.session)
        except config.StateFileError as exc:
            log_msg("warning", f"Warning: {exc}")
            return False
        remote.forget_session_host_key(state.session)
        restore_harness(emit=None if quiet else emit)
        log_msg("stopped", "Stopped (confirmed by Colab)")
    else:
        restore_harness(emit=None if quiet else emit)
        log_msg("warning", "Unknown: could not confirm deallocation")
        log_msg(
            "warning",
            "  The VM may still be consuming compute units; check Colab and stop it manually",
        )
        log_msg("warning", "  Local state was retained so you can check again")
    return confirmed


def stop_session(
    cfg: config.Config | None = None,
    *,
    quiet: bool = False,
    emit: EventCallback | None = None,
    acquire_lock: bool = True,
) -> bool:
    """Stop the session and confirm it was deallocated. Return True if confirmed."""
    effective_cfg = _load_config_or_raise() if cfg is None else cfg
    if not acquire_lock:
        return _stop_session_unlocked(effective_cfg, quiet=quiet, emit=emit)
    try:
        with config.up_lock(holder="down"):
            return _stop_session_unlocked(effective_cfg, quiet=quiet, emit=emit)
    except config.ConfigError as exc:
        raise SessionError(str(exc)) from exc
