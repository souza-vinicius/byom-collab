"""Commands for the `byom` CLI."""

from __future__ import annotations

import contextlib
import io
import json
import logging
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
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, NoReturn

import httpx
import typer

from . import (
    catalog,
    colab,
    config,
    harness_state,
    llm_chat,
    mensagens,
    preflight,
    remote,
    webui,
)

PANEL_CATALOG = "Configuração e Catálogo"
PANEL_SESSION = "Sessão Colab e Ciclo de Vida"
PANEL_CLIENTS = "Chat e Frontend Web"

app = typer.Typer(
    add_completion=False,
    rich_markup_mode="rich",
    help=(
        "[bold]byom[/] roda um modelo numa GPU do Colab e expõe "
        "[cyan]http://127.0.0.1:4000/v1[/].\n\n"
        "Fluxo: [bold]init → configure → up → status → chat → down[/]. "
        "Clientes: [bold]byom chat[/], [bold]byom web[/] e [bold]byom images[/]. "
        "Ex.: `byom up && byom images`."
    ),
    pretty_exceptions_show_locals=False,
    pretty_exceptions_short=True,
)


@app.callback(invoke_without_command=True)
def _entrada_interativa(
    ctx: typer.Context,
    ativar_tui: Annotated[
        bool,
        typer.Option("--tui", help="Abre o menu interativo mesmo sem subcomando."),
    ] = False,
    no_tui: Annotated[
        bool,
        typer.Option(
            "--no-tui", help="Força o modo CLI e mostra a ajuda quando não há subcomando."
        ),
    ] = False,
) -> None:
    """Menu interativo quando não há subcomando e há um terminal real."""
    if ctx.invoked_subcommand is not None:
        return
    from . import mensagens as M
    from . import tui

    if no_tui or not ativar_tui and not tui.is_interactive():
        typer.echo(ctx.get_help(), err=True)
        raise typer.Exit(2)
    if not tui.is_interactive():
        msg, causa, acao = M.ERROS_COMUNS["tty"]
        typer.echo(M.ERRO.format(falha=msg, causa=causa, acao=acao), err=True)
        raise typer.Exit(2)
    tui.mostrar_menu(sys.modules[__name__])
    raise typer.Exit(0)

#: Path to the worker bundle on the VM. It lives in `/content`, which always
#: exists: the CLI content API does not create intermediate directories.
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


def _worker_dir() -> Path:
    override = os.environ.get("BYOM_WORKER_DIR")
    return Path(override) if override else WORKER_DIR


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _new_session_name() -> str:
    return f"byom-{secrets.token_hex(4)}"


def _hardware_matches(requested: str, hardware: str) -> bool:
    aliases = {"G4": ("G4", "RTX PRO 6000")}
    normalized = requested.strip().upper()
    if not normalized:
        return False
    expected = aliases.get(normalized, (normalized,))
    actual = hardware.upper()
    return any(name in actual for name in expected)


#: Hook opcional de tee do `_say`: a transação do `byom up` o aponta para o
#: gravador de `logs/last-up.log` enquanto roda e restaura no `finally`. Fora
#: do `up` é sempre None, então todo `_say` comporta-se como hoje.
_SAY_TEE: Callable[[str], None] | None = None


def _say(message: str) -> None:
    typer.echo(message)
    if _SAY_TEE is not None:
        _SAY_TEE(message)


@contextlib.contextmanager
def _tee_do_up() -> Iterator[Path | None]:
    """Transcreve todo `_say` da transação para `logs/last-up.log`.

    O tee vive só dentro do `up`: truncate por execução, arquivo `0600` (o
    log pode carregar recado de sessão) e hook restaurado no `finally`. Se a
    abertura falhar, o `up` segue sem tee — observabilidade não pode virar a
    fonte de uma falha nova.
    """
    global _SAY_TEE
    anterior = _SAY_TEE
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

    def _escreve(linha: str) -> None:
        if handle is None:
            return
        try:
            handle.write(f"{linha}\n")
            handle.flush()
        except OSError:
            pass

    _SAY_TEE = _escreve if handle is not None else None
    try:
        yield path if handle is not None else None
    finally:
        _SAY_TEE = anterior
        if handle is not None:
            with contextlib.suppress(OSError):
                handle.close()


def _mmss(segundos: float) -> str:
    """Tempo decorrido em `mm:ss` para o heartbeat do readiness."""
    total = int(max(0.0, segundos))
    return f"{total // 60:02d}:{total % 60:02d}"


def _tail_do_arquivo(path: Path | None, linhas: int) -> list[str]:
    """Últimas linhas do arquivo do tee; vazio quando não há tee ou leitura."""
    if path is None:
        return []
    try:
        conteudo = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return conteudo.splitlines()[-linhas:]


def _die(message: str, code: int = 1) -> NoReturn:
    typer.echo(f"Error: {message}", file=sys.stderr)
    raise typer.Exit(code)


def _load_config_or_die() -> config.Config:
    try:
        return config.load_config()
    except config.ConfigError as exc:
        _die(str(exc))


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------
@app.command(rich_help_panel=PANEL_CATALOG)
def init() -> None:
    """Check local dependencies, create the SSH key, and save config.toml. Ex.: `byom init`."""
    if shutil.which("ssh") is None:
        _die("`ssh` client not found in PATH")
    try:
        version = colab.version()
    except colab.ColabNotInstalled as exc:
        _die(str(exc))
    except colab.ColabCliError as exc:
        _die(f"Colab CLI returned an error: {exc}")

    _say(f"Colab CLI: {version or 'unknown version'}")

    proc = colab.run(["sessions"], check=False)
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
                "then run `byom init` again."
            )
        _die(
            "Colab CLI could not list sessions.\n"
            f"  Last CLI output: {detalhe or 'none'}\n"
            f"  What to do: {acao}"
        )

    cfg = _load_config_or_die()
    if not cfg.ssh_key_path.exists():
        cfg.ssh_key_path.parent.mkdir(parents=True, exist_ok=True)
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
                str(cfg.ssh_key_path),
            ],
            check=True,
        )
        # ssh-keygen's default mode is safe, but make it explicit: the private
        # key grants access to the ephemeral tunnel without a passphrase.
        cfg.ssh_key_path.chmod(0o600)
        _say(f"Created SSH key at {cfg.ssh_key_path}")
    else:
        problem = remote.validate_ssh_key(cfg.ssh_key_path)
        if problem:
            _die(
                f"Invalid SSH key: {problem}. Move or delete it and run `byom init` again."
            )
        _say(f"SSH key already exists at {cfg.ssh_key_path}")

    path = config.save_config(cfg)
    _say(f"Configuration saved to {path}")
    _say("Ready")


# ---------------------------------------------------------------------------
# profiles
# ---------------------------------------------------------------------------
def _package_owners() -> dict[str, str]:
    """profile_id -> publicador dos pesos, derivado do repositório de cada perfil.

    O publicador NÃO é campo do perfil: sai da org do repo de onde o worker baixa
    (`model_repo`, papel `diffusion` ou o `model` do vLLM), então trocar o repo de
    um perfil muda o rótulo sem editar dado novo.
    """
    return {
        profile.id: catalog.package_owner(
            catalog.package_source(profile.worker, str(profile.settings.get("model", "")))
        )
        for profile in config.available_profiles()
    }


@app.command(
    rich_help_panel=PANEL_CATALOG,
    help=(
        "List available model profiles with inherited reasoning and both contexts. "
        "Ex.: `byom profiles`."
    ),
)
def profiles() -> None:
    """List available model profiles with inherited reasoning and both contexts."""
    pacotes = _package_owners()
    for profile in config.available_profiles():
        context = profile.setting("max_model_len")
        reasoning = profile.settings.get("reasoning_effort") or (
            catalog.model_by_id(profile.catalog_model).reasoning_effort
            if profile.catalog_model
            else None
        )
        shown = reasoning if reasoning is not None else "not documented"
        _say(f"{profile.id} — {profile.name} ({context:,} tokens servidos; reasoning {shown})")
        if profile.catalog_model:
            fornecedor = catalog.model_by_id(profile.catalog_model).provider
            _say(f"  {mensagens.ROTULO_FORNECEDOR}: {fornecedor}")
            pacote = pacotes.get(profile.id, "")
            if mensagens.publicador_diverge(fornecedor, pacote):
                _say(f"  {mensagens.COLUNA_PACOTE}: {pacote}")
            ref = catalog.profile_context(profile.id)
            _say(
                f"  {profile.catalog_model}:{profile.catalog_variant} — "
                f"contexto doc {ref.context_doc:,} / servido {ref.context_served:,}"
            )
            _say(f"  {ref.reason}")
        if profile.description:
            _say(f"  {profile.description}")


@app.command(rich_help_panel=PANEL_CATALOG)
def gpus() -> None:
    """List Colab GPUs, VRAM, bf16, and which catalog profiles fit each one. Ex.: `byom gpus`."""
    refs = tuple(
        (
            profile.id,
            profile.catalog_model,
            profile.catalog_variant,
            profile.setting("max_model_len"),
        )
        for profile in config.available_profiles()
        if profile.catalog_model
    )
    _say(catalog.format_gpus(refs))


@app.command(
    rich_help_panel=PANEL_CATALOG,
    help=(
        "List compatible models, optionally filtered by a catalog GPU ID. "
        "Ex.: `byom models --gpu L4`."
    ),
)
def models(
    gpu: Annotated[
        str | None,
        typer.Option(
            "--gpu",
            help=(
                "ID da GPU do catálogo; filtra a lista sem mudar config. "
                "Ex.: `byom models --gpu L4`."
            ),
        ),
    ] = None,
) -> None:
    """List compatible models, optionally filtered by a catalog GPU ID."""
    if gpu is None:
        _say(catalog.format_gpus(numbered=True))
        _say("")
        _say("Enter the number or ID of the GPU to filter models (no config is changed).")
        try:
            gpu = input("GPU: ")
        except (EOFError, KeyboardInterrupt):
            _die("No GPU selected; pass --gpu <ID> to skip the prompt")
    try:
        selected = catalog.parse_gpu_choice(gpu)
    except ValueError as exc:
        _die(str(exc))
    _say(
        catalog.format_compatible_models(
            selected.id,
            _package_owners(),
            config.drafter_gib_by_profile(),
            config.kv_cache_dtype_by_profile(),
        )
    )


@app.command(
    rich_help_panel=PANEL_CATALOG,
    help=(
        "Apply a profile without changing local ports or options. "
        "Ex.: `byom configure --profile qwen3.8-27b-32k`."
    ),
)
def configure(
    profile_id: str = typer.Option(
        ..., "--profile", help="ID do perfil. Ex.: `byom configure --profile qwen3.8-27b-32k`."
    ),
) -> None:
    """Apply a profile without changing local ports or options."""
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        _die(str(exc))
    if state is not None:
        _die(f"Stop session '{state.session}' with `byom down` before switching profiles")
    cfg = _load_config_or_die()
    try:
        profile = config.apply_profile(cfg, profile_id)
    except ValueError as exc:
        _die(str(exc))
    path = config.save_config(cfg)
    _say(f"Applied profile: {profile.id} — {profile.name} (runtime {profile.runtime})")
    memory = "high memory" if cfg.gpu_high_mem else "standard memory"
    if cfg.runtime in catalog.NON_CHAT_RUNTIMES:
        contexto = mensagens.formatar_contexto_detalhe(cfg.max_model_len, cfg.runtime)
        _say(f"Contexto: {contexto}; GPU: {cfg.gpu} ({memory})")
    else:
        _say(f"Contexto servido: {cfg.max_model_len:,} tokens; GPU: {cfg.gpu} ({memory})")
    if profile.catalog_model:
        ref = catalog.profile_context(profile.id)
        if cfg.runtime in catalog.NON_CHAT_RUNTIMES:
            _say(f"Contexto documentado: n/a (runtime {cfg.runtime}); {ref.reason}")
        else:
            _say(
                f"Contexto documentado: {ref.context_doc:,} tokens "
                f"(modelo {profile.catalog_model}:{profile.catalog_variant}); {ref.reason}"
            )
    _say(f"Reasoning padrão do modelo: {cfg.reasoning_effort or 'not documented'}")
    _say(f"Configuration saved to {path}")
    if profile.opencode_model and profile.runtime not in catalog.NON_CHAT_RUNTIMES:
        _say(f"In OpenCode, select `{profile.opencode_model}` to use the matching context limit")


# ---------------------------------------------------------------------------
# up
# ---------------------------------------------------------------------------
def _build_worker_tar(cfg: config.Config, state: config.State, dest: Path) -> None:
    """Build the bundle with worker files and `session.json`."""
    worker = _worker_dir()
    missing = [name for name in WORKER_FILES if not (worker / name).is_file()]
    if missing:
        _die(f"Worker files missing from {worker}: {', '.join(missing)}")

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
    # `Popen` passes the parent environment when `env=None`, so changing the
    # child's environment here is visible to `execve`. The daemon then knows
    # its PID before it starts, with no polling window.
    os.environ["BYOM_DAEMON_EXPECTED_PID"] = str(os.getpid())


def _start_daemon() -> int:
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


def _daemon_status(cfg: config.Config, *, expected_session: str | None = None) -> dict | None:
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


def _wait_ready(
    cfg: config.Config,
    timeout_s: float,
    *,
    expected_session: str | None = None,
    state: config.State | None = None,
    on_heartbeat: Callable[[float, int, str], None] | None = None,
    on_slow: Callable[[float, str], None] | None = None,
) -> dict:
    """Wait for the gateway to validate the nonce and load the model.

    Falha rápido (em segundos, não no teto de `bootstrap_timeout_min`) quando não
    há mais o que esperar: o daemon registrado morreu, o status parou de
    responder ou o worker já se declarou indisponível por um motivo terminal
    (túnel com falha permanente, watchdog desistente).

    `on_heartbeat(elapsed, tentativa, status)` e `on_slow(elapsed, status)` são
    leitura pura: não alteram condição de saída, intervalo nem os aborts. O
    heartbeat marca cada iteração com payload; o aviso lento dispara ao cruzar
    `SLOW_FIRST_S` e repete a cada `SLOW_REPEAT_S`.
    """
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
            and _pid_is_byom(
                state.daemon_pid, state.daemon_start_ticks, expected_session or ""
            )
            is False
        ):
            raise TimeoutError(
                f"o daemon local (pid {state.daemon_pid}) não existe mais; "
                f"a porta {cfg.proxy_port} pode estar ocupada — veja "
                f"{config.config_dir() / 'logs' / 'daemon.log'}"
            )
        payload = _daemon_status(cfg, expected_session=expected_session)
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
                # O gateway está aquecendo os kernels de prompt multi-token
                # (JIT PTX): `[5/5]` pode ficar vários minutos sem outra
                # mudança visível; dizer o que está acontecendo evita o Ctrl+C
                # que deixa o túnel e a VM órfãos.
                current = (
                    "compilando kernels CUDA do prompt "
                    "(primeira carga na T4 pode levar minutos)"
                )
            elif worker.get("warmup_error"):
                current = f"initializing: warmup do runtime falhou ({worker['warmup_error']})"
            if current != last:
                _say(f"  Worker {current}")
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
                _say("  Waiting for the local daemon to respond")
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



def _orphan_line(line: colab.SessionLine) -> str:
    """Describe an orphan and how to stop it, with name and endpoint."""
    endpoint = line.endpoint or "endpoint desconhecido"
    if line.name:
        return f"  - {line.name} ({endpoint}) — `colab stop -s {line.name}`"
    return f"  - [?] ({endpoint}) — only the Colab panel can stop this one"


def _check_orphans() -> None:
    """Block allocation while backend sessions have no local record."""
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        _die(f"Cannot check the registered session: {exc}")
    known = {state.session} if state is not None else set()
    try:
        orphans = colab.unregistered_sessions(known)
    except colab.ColabCliError as exc:
        _die(f"Could not check for orphaned Colab sessions: {exc}")
    if not orphans:
        return
    lines = "\n".join(_orphan_line(line) for line in orphans)
    _die(
        f"Sessions still allocated with {mensagens.MARCADOR_SEM_REGISTRO}:\n"
        f"{lines}\n"
        "Stop them as shown above (or with `byom down`) before allocating again."
    )


def _port_free(port: int) -> bool:
    """True quando ninguém está escutando em `127.0.0.1:<port>`."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


#: Tolerância para a porta liberar depois de varrer mestres órfãos (0,2 s por
#: tentativa; em testes o `time.sleep` é substituído, o laço fica determinístico).
PORT_REAP_GRACE_POLLS = 15
PORT_REAP_POLL_S = 0.2


def _check_proxy_port(cfg: config.Config) -> None:
    """Recusa alocar GPU quando a porta local do proxy ou do túnel já está ocupada.

    Sem esta checagem o daemon morria no `uvicorn` (porta em uso) e o `up`
    esperava o modelo por até `bootstrap_timeout_min` com o daemon morto.
    Antes de morrer, varre mestres de túnel órfãos do byom: um `up` interrompido
    com Ctrl+C deixava o master `ssh -M -fN` detached vivo, sem transporte e
    surdo ao `ssh -O exit`, em LISTEN na porta do túnel por 80-120 s — o próximo
    `up` recusava aqui sem `state.json` para limpar. A porta do proxy não é
    forward ssh: quem a segura é o uvicorn do daemon, coberto por
    `_terminate_local`.
    """
    for label, port in (("proxy", cfg.proxy_port), ("túnel", cfg.tunnel_port)):
        if _port_free(port):
            continue
        reaped = remote.reap_tunnel_masters(
            [(cfg.tunnel_port, cfg.gateway_port)], config.config_dir()
        )
        for _ in range(PORT_REAP_GRACE_POLLS):
            if not reaped or _port_free(port):
                break
            time.sleep(PORT_REAP_POLL_S)
        if _port_free(port):
            continue
        detalhe = ""
        if reaped:
            detalhe = (
                f"\n{reaped} mestre(s) de túnel órfão(s) do byom foram encerrados, "
                f"mas a porta {port} continua em uso."
            )
        _die(
            f"a porta {port} do {label} já está em uso por outro processo.{detalhe} "
            "Encerre o processo que a ocupa (ou rode `byom down`) antes de alocar a GPU."
        )


def _prepare_session(
    cfg: config.Config, existing: config.State | None, force: bool
) -> None:
    """Resolve prior state before the GPU is allocated. `up` never touches agent configs."""
    if existing is not None and not force:
        _die(
            f"Session '{existing.session}' is already registered. Use `byom status` or `byom down`."
        )
    if force and not _down(cfg):
        _die("Could not confirm shutdown; no new session was created")
    _check_proxy_port(cfg)
    # Checked on both paths: a corrupted state file may leave a VM allocated
    # with no local record, and that VM keeps consuming compute units.
    _check_orphans()


def _create_colab_session(cfg: config.Config, name: str) -> None:
    """Allocate the backend VM."""
    _say(f"Creating session '{name}' with GPU {cfg.gpu}")
    if cfg.gpu_high_mem:
        colab.new(name, cfg.gpu, high_mem=True)
    else:
        colab.new(name, cfg.gpu)


def _record_allocation(name: str) -> config.State:
    """Persist the session identity as soon as the VM exists.

    `colab status` only enriches the endpoint: it runs *after* the write, so a
    slow or failing CLI can never leave an allocated VM without a local record.
    """
    state = config.State(
        session=name, endpoint="", nonce=secrets.token_hex(16), created_at=_now()
    )
    config.save_state(state)
    _enrich_endpoint(state)
    return state


def _enrich_endpoint(state: config.State) -> None:
    """Fill `state.endpoint` from the CLI; failure keeps the record as it is."""
    try:
        line = colab.status_line(state.session)
    except colab.ColabCliError as exc:
        _say(f"  Endpoint not resolved yet ({exc}); the tunnel retries it later")
        return
    if line is None or not line.endpoint:
        return
    state.endpoint = line.endpoint
    try:
        config.update_state(endpoint=line.endpoint, expected_session=state.session)
    except config.StateFileError:  # pragma: no cover - a corrida exigiria escrita externa
        return


def _stop_allocation(name: str, endpoint: str = "") -> bool:
    """Stop an allocated session by name and try to confirm the deallocation.

    `colab stop -s <name>` treats an unknown session as a no-op, so calling it
    is idempotent and does not depend on `state.json`. Even if `colab stop`
    fails (e.g., HTTP 404 after server-side unassign or request timeout), we
    still confirm via `colab.is_allocated(name, endpoint)` so `state.json` is
    never left pointing to an already-terminated session.
    """
    _say(f"Stopping session '{name}'")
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
        _say(f"Interrupted while stopping '{name}'; confirming session state...")
    except colab.ColabCliError as exc:
        _say(f"Warning: `colab stop -s {name}` failed ({exc})")

    confirmed = False
    try:
        confirmed = not colab.is_allocated(name, endpoint)
    except KeyboardInterrupt as exc:
        interrupted = exc
        confirmed = False
    except colab.ColabCliError as exc:
        _say(f"Warning: could not confirm shutdown ({exc})")
        confirmed = False

    if not confirmed:
        _say("Unknown: could not confirm deallocation")
        _say("  The VM may still be consuming compute units; run `byom down`")
        if interrupted is not None:
            raise interrupted
        return False
    try:
        config.clear_state(expected_session=name)
    except config.StateFileError as exc:
        # Alguém registrou outra sessão no meio do caminho: o state alheio fica.
        _say(f"Warning: {exc}")
        if interrupted is not None:
            raise interrupted from exc
        return False
    # O pin da chave de host vale por sessão: a próxima sessão é outra VM.
    remote.forget_session_host_key(name)
    _restore_harness(_say)
    _say("Session stopped (confirmed by Colab)")
    if interrupted is not None:
        raise interrupted
    return True


def _is_transient_ssh_drop(exc: remote.RemoteError, client: remote.Remote) -> bool:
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


def _bootstrap_worker(
    cfg: config.Config,
    state: config.State,
    client: remote.Remote,
    on_line: Callable[[str], None] | None = None,
) -> None:
    """Verify hardware, upload the worker bundle and start it on the VM.

    Em `--verbose` o `bootstrap.sh` roda com eco linha a linha (`on_line`);
    sem ele o comando segue exatamente o caminho de captura de sempre. A
    falha imprime as últimas `BOOTSTRAP_TAIL_LINES` linhas do output em ambos
    os modos — o tail vem do próprio `RemoteResult`, não do streaming. O
    upload (`input_bytes`) nunca ecoa e segue o caminho de captura.
    """
    hardware = client.gpu_name()
    if not _hardware_matches(cfg.gpu, hardware):
        raise RuntimeError(
            f"Allocated hardware is '{hardware or 'unknown'}'; expected {cfg.gpu}"
        )
    _say(f"Confirmed hardware: {hardware}")

    with tempfile.TemporaryDirectory() as tmp:
        tarball = Path(tmp) / "worker.tar.gz"
        _build_worker_tar(cfg, state, tarball)
        _say("Uploading worker")
        client.upload(tarball, REMOTE_TARBALL)

        _say(f"Running bootstrap (installing dependencies and starting {cfg.runtime})")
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
                    # Réplica byte a byte da exceção que `check=True` levanta:
                    # o tail de falha abaixo e o `Failed:` da transação veem o
                    # mesmo texto de hoje.
                    raise remote.RemoteError(
                        f"Remote command failed (exit code {result.returncode}): "
                        f"{colab.tail(result.output)}"
                    )
                break
            except remote.RemoteError as exc:
                if not _is_transient_ssh_drop(exc, client) or attempt >= max_attempts:
                    origem = saida_tentativa or str(exc)
                    for linha in [ln for ln in origem.splitlines() if ln.strip()][
                        -BOOTSTRAP_TAIL_LINES:
                    ]:
                        _say(f"  {linha}")
                    raise
                _say(
                    f"Warning: SSH connection dropped during bootstrap "
                    f"(attempt {attempt}/{max_attempts}); reconnecting and resuming..."
                )
                client.stop()
                client.start()
                if not client.run(f"test -f {REMOTE_TARBALL}", check=False).ok:
                    client.upload(tarball, REMOTE_TARBALL)
        lines = [line for line in result.output.splitlines() if line.strip()]
        if lines:
            _say(f"  {lines[-1]}")


def _register_daemon(cfg: config.Config, state: config.State) -> None:
    """Start the daemon, confirm it survived, and merge its PID into the state.

    The start time is read right after `Popen`: `execve` does not change it, so
    it still identifies the daemon even before it announces itself. Se o filho
    morrer (porta do proxy ocupada, por exemplo), o `up` aborta aqui em vez de
    esperar o modelo por `bootstrap_timeout_min`.
    """
    pid = _start_daemon()
    ticks = config.process_start_ticks(pid)
    for _ in range(DAEMON_CONFIRM_TICKS):
        if _pid_is_byom(pid, ticks) is True:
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



#: Expected failures that must tear down an allocated session. Programming
#: errors are intentionally not swallowed.
UP_FAILURE_TYPES = (
    colab.ColabCliError,
    remote.RemoteError,
    OSError,
    RuntimeError,
    TimeoutError,
    ValueError,
    tarfile.TarError,
)


def _up_failure_action(exc: Exception) -> str:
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


def _run_up(cfg: config.Config, force: bool, verbose: bool = False) -> None:
    """Run the `up` transaction under the exclusive allocation lock."""
    try:
        with config.up_lock():
            _run_up_transaction(cfg, force, verbose)
    except config.ConfigError as exc:
        # O lock é adquirido antes de qualquer efeito colateral: a recusa não
        # aloca GPU e não toca no state.json da outra execução.
        _die(str(exc))


def _preflight_model(cfg: config.Config) -> None:
    """Valide os nomes dos pesos no HF antes de qualquer alocação.

    Rede indisponível não bloqueia o `up` (o worker ainda pode baixar); um repo
    que respondeu e não contém o padrão bloqueia, porque o bootstrap falharia
    depois de gastar a GPU.
    """
    if not cfg.profile:
        return
    profile = config.load_profile(cfg.profile)
    try:
        preflight.check_profile(profile)
    except preflight.PreflightUnavailable as exc:
        _say(
            f"Warning: preflight inconclusivo ({exc}); "
            "continuando sem validar os arquivos do modelo no HF."
        )
    except preflight.PreflightError as exc:
        _die(str(exc))


def _run_up_transaction(cfg: config.Config, force: bool, verbose: bool = False) -> None:
    # O tee transcriptiona o `_say` para `logs/last-up.log` só dentro desta
    # transação; o hook é restaurado no `finally` do context manager. Nada do
    # protocolo de conexão muda: o `with` é apenas exibição local.
    with _tee_do_up() as tee_path:
        inicio = time.monotonic()
        etapa = "1/5"
        _say(
            "[1/5] Checking local configuration, GPU/model compatibility "
            "and model files on the Hub"
        )
        try:
            existing = config.load_state()
        except config.StateFileError as exc:
            _die(f"Cannot start: {exc}")

        try:
            fit = config.check_compatibility(cfg)
        except ValueError as exc:
            _die(f"Cannot start: {exc}")
        if not fit.fits:
            alternatives = ", ".join(fit.alternatives) or "none in this catalog"
            _die(
                f"GPU/model incompatibility: {fit.reason} "
                f"Alternatives that fit {fit.gpu_id}: {alternatives}. "
                "Change the profile or the GPU in config.toml; "
                "byom will not allocate a different GPU."
            )

        key_problem = remote.validate_ssh_key(cfg.ssh_key_path)
        if key_problem:
            _die(
                f"Cannot start: {key_problem}. "
                "Move or delete it and run `byom init` to create a new one."
            )

        _preflight_model(cfg)

        etapa = "2/5"
        _say("[2/5] Preparing the session")
        _prepare_session(cfg, existing, force)

        etapa = "3/5"
        _say("[3/5] Allocating a Colab runtime")
        name = _new_session_name()
        # The master connection is stopped at the end; the daemon keeps its own
        # connection alive to avoid competing for Colab's single `colab ssh` slot.
        client = remote.Remote(session=name, cfg=cfg)
        allocated = False
        state: config.State | None = None
        try:
            _create_colab_session(cfg, name)
            allocated = True
            state = _record_allocation(name)

            etapa = "4/5"
            _say("[4/5] Uploading the worker and starting the model")
            client.start()

            def _eco_bootstrap(linha: str) -> None:
                _say(f"  {linha}")

            _bootstrap_worker(
                cfg, state, client, on_line=_eco_bootstrap if verbose else None
            )

            client.stop()
            _register_daemon(cfg, state)

            etapa = "5/5"
            _say("[5/5] Waiting for the model to become ready")

            def _on_heartbeat(elapsed_s: float, tentativa: int, status: str) -> None:
                # Em `--verbose` o heartbeat ecoa; no modo padrão ele só é
                # transcrito para o tee (stdout byte a byte como hoje).
                linha = (
                    f"  [{_mmss(elapsed_s)}] aguardando API (tentativa {tentativa}); "
                    f"último status: {status}"
                )
                if verbose:
                    _say(linha)
                elif _SAY_TEE is not None:
                    _SAY_TEE(linha)

            def _on_slow(elapsed_s: float, status: str) -> None:
                _say(
                    f"  Aguardando há {int(elapsed_s // 60)} min — a etapa está demorando "
                    f"mais que o esperado; último status: {status} "
                    f"(não interrompendo; limite: {cfg.bootstrap_timeout_min} min)"
                )

            _wait_ready(
                cfg,
                cfg.bootstrap_timeout_min * 60,
                expected_session=state.session,
                state=state,
                on_heartbeat=_on_heartbeat,
                on_slow=_on_slow,
            )
        except (KeyboardInterrupt, SystemExit) as exc:
            # Ctrl+C (or a nested command aborting) after the VM exists still has
            # to release it; the interruption is propagated after the cleanup.
            if isinstance(exc, KeyboardInterrupt):
                _say("Interrupted (Ctrl+C): stopping session and cleaning up local processes...")
                # Só texto, depois da linha existente e antes de qualquer cleanup:
                # onde o `up` estava, há quanto tempo, e o fim do tee.
                _say(
                    f"  Etapa atual: {etapa}; tempo decorrido: {int(time.monotonic() - inicio)}s"
                )
                for linha in _tail_do_arquivo(tee_path, UP_INTERRUPT_TAIL_LINES):
                    _say(f"  | {linha}")
            if allocated:
                # O túnel precisa morrer com a VM ainda viva: o `ssh -O exit` só
                # termina enquanto existe transporte. Matar a VM antes deixa o
                # master detached órfão, mudo ao `-O exit`, segurando a porta do
                # túnel por ~80-120 s e fazendo o próximo `up` recusar em
                # `_check_proxy_port` sem `state.json` para limpar.
                # O daemon local pode ter subido antes da falha: sem isto ele fica
                # segurando a porta do proxy e o próximo `up` espera em vão.
                if state is not None:
                    _terminate_local(state)
                _stop_allocation(name, endpoint=state.endpoint if state is not None else "")
            else:
                config.clear_state()
            raise
        except UP_FAILURE_TYPES as exc:
            _say(f"Failed: {exc}")
            _say(f"  What to do: {_up_failure_action(exc)}")
            if allocated:
                # Mesma ordem do bloco acima: o túnel morre com a VM viva para o
                # `ssh -O exit` funcionar; matar a VM antes deixa o master órfão
                # na porta do túnel.
                # The session name is the only reliable handle here: `state.json`
                # may be unreadable by the time the failure unwinds.
                if state is not None:
                    _terminate_local(state)
                _stop_allocation(name, endpoint=state.endpoint if state is not None else "")
            else:
                config.clear_state()
            raise typer.Exit(1) from exc
        finally:
            client.stop()

        _say("")
        _say("Worker ready")
        _say(f"  Endpoint: http://127.0.0.1:{cfg.proxy_port}/v1")
        _say(f"  Model:    {cfg.served_model_name}")
        _say(f"  Runtime:  {cfg.runtime}")
        if cfg.runtime == "image":
            _say(f"  Image API: http://127.0.0.1:{cfg.proxy_port}/v1/images/generations")
        elif cfg.runtime == "tts":
            _say(f"  Speech API: http://127.0.0.1:{cfg.proxy_port}/v1/audio/speech")
        else:
            _say(f"  WebUI:    http://127.0.0.1:{webui.DEFAULT_PORT} (`byom web`)")
        _say(f"  Session:  {name}")


@app.command(
    rich_help_panel=PANEL_SESSION,
    help=(
        "Create the session, start the worker, and publish the local endpoint. "
        "Ex.: `byom up` or `byom up --force`."
    ),
)
def up(
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help=(
                "Encerra a sessão atual e cria outra se a confirmação passar. "
                "Ex.: `byom up --force`."
            ),
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose",
            "-v",
            help="Eco em tempo real da saída remota do bootstrap e heartbeat do readiness.",
        ),
    ] = False,
) -> None:
    """Create the session, start the worker, and publish the local endpoint."""
    cfg = _load_config_or_die()
    _run_up(cfg, force, verbose)


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------
def _warn_orphans(orphans: list[colab.SessionLine]) -> None:
    """Warn about allocated sessions that `colab stop` cannot stop."""
    if not orphans:
        return
    _say(f"Warning: {len(orphans)} allocated session(s) have no local record:")
    for line in orphans:
        _say(f"  {line.endpoint} ({line.hardware})")
    _say("  `colab stop` cannot stop these sessions; stop them from Colab")


@app.command(rich_help_panel=PANEL_SESSION)
def status() -> None:
    """Show session, worker, tunnel, endpoints, and account usage status. Ex.: `byom status`."""
    cfg = _load_config_or_die()
    state_error: config.StateFileError | None = None
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        state = None
        state_error = exc

    # Sessions allocated without local metadata cannot be stopped with
    # `colab stop` and continue consuming compute units. Show this warning even
    # when no session is registered, since creation may have failed midway.
    try:
        orphans = colab.orphan_assignments()
    except colab.ColabCliError:
        orphans = []
    _warn_orphans(orphans)

    if state is None:
        if state_error is not None:
            _say(f"Warning: {state_error}")
        else:
            _say("No active session.")
        if harness_state.load() is None and cfg.profile:
            _say(
                "Warning: no harness record to restore; OpenCode/dsh may still point to "
                "this byom endpoint (127.0.0.1)."
            )
        raise typer.Exit(0)

    _say(f"Session: {state.session}  (created at {state.created_at})")
    if state.endpoint:
        _say(f"Backend endpoint: {state.endpoint}")
    # Mapa do fluxo inteiro, do Colab ao encerramento. Texto simples: o mesmo
    # conteúdo continua legível com NO_COLOR e em pipe.
    _say("Fluxo: Colab → GPU → Byom → Chat/Open WebUI → encerramento")
    _say(f"  Modelo:   {cfg.served_model_name}")
    _say(f"  Byom API: http://127.0.0.1:{cfg.proxy_port}/v1")
    _say(
        f"  WebUI:    http://127.0.0.1:{webui.DEFAULT_PORT} "
        "(padrão de `byom web`; `--port` pode mudar)"
    )
    _say("  Fim:      `byom down` encerra sessão, túnel e processos locais")

    # Only `colab status`/`sessions` can confirm that a session has stopped;
    # an HTTP failure does not prove that the VM was deallocated.
    try:
        line = colab.status_line(state.session)
        if line is not None:
            _say(f"  Colab session: active (requested hardware: {line.hardware})")
        else:
            allocated = colab.is_allocated(state.session, state.endpoint)
            _say(f"  Colab session: {'active' if allocated else 'stopped'}")
    except colab.ColabCliError as exc:
        _say(f"  Colab session: unknown ({exc})")

    payload = _daemon_status(cfg, expected_session=state.session)
    if payload is None:
        _say("  Worker: unavailable (local daemon is not responding)")
    else:
        worker = payload.get("worker", {})
        tunnel = payload.get("tunnel", {})
        worker_state = worker.get("state")
        _say(f"  Worker: {worker_state}")
        if worker.get("error"):
            _say(f"    Reason: {worker['error']}")
        if worker.get("watchdog_silence_s") is not None:
            _say(f"    Watchdog: last heartbeat {worker['watchdog_silence_s']:.0f}s ago")
        if worker.get("idle_s") is not None and worker.get("idle_timeout_min"):
            remaining = worker["idle_timeout_min"] * 60 - worker["idle_s"]
            _say(f"    Idle time: {worker['idle_s']:.0f}s (shutdown in {max(0, remaining):.0f}s)")
        _say(
            f"  Tunnel: {tunnel.get('state')} "
            f"(reconnects: {tunnel.get('reconnects', 0)}, "
            f"latency: {tunnel.get('latency_ms') or '?'} ms)"
        )
        if tunnel.get("last_error"):
            _say(f"    Reason: {tunnel['last_error']}")
        watchdog_state = payload.get("watchdog") or {}
        if watchdog_state:
            _say(
                f"  Watchdog: {watchdog_state.get('state')} "
                f"(falhas consecutivas: {watchdog_state.get('failures', 0)})"
            )
            if watchdog_state.get("last_error"):
                _say(f"    Reason: {watchdog_state['last_error']}")

    usage = colab.usage()
    if usage:
        _say("Account usage (estimate from `colab usage`):")
        for line in usage.splitlines():
            _say(f"  {line}")


# ---------------------------------------------------------------------------
# down
# ---------------------------------------------------------------------------
#: Intervalo entre checagens de `_wait_ready`. Falhas rápidas (daemon morto,
#: status silencioso, worker indisponível) acontecem em segundos, não no teto de
#: `bootstrap_timeout_min`; os testes encurtam este valor.
READY_POLL_S = 3.0

#: Aviso de etapa lenta (texto aditivo): dispara ao cruzar 180 s e repete a cada
#: 300 s. Nenhuma condição de saída do laço muda com ele.
SLOW_FIRST_S = 180.0
SLOW_REPEAT_S = 300.0

#: Linhas do fim da saída que o bootstrap imprime ao falhar, e linhas do tee
#: que o `Ctrl+C` do `up` reproduz. Só texto: fluxo de exceção e cleanup intactos.
BOOTSTRAP_TAIL_LINES = 18
UP_INTERRUPT_TAIL_LINES = 12

#: Confirmação de que o filho do daemon sobreviveu ao `Popen`: 20 x 0,05 s = 1 s.
DAEMON_CONFIRM_TICKS = 20
DAEMON_CONFIRM_INTERVAL_S = 0.05

#: Espera entre SIGTERM e SIGKILL. O daemon fecha o túnel e o `AsyncClient`
#: antes de sair; 5 s cobrem o caminho normal sem segurar o `down`.
TERMINATE_GRACE_S = 5.0


def _has_proc() -> bool:
    """True quando a plataforma expõe `/proc/self/stat` (Linux)."""
    return Path("/proc/self/stat").exists()


def _process_argv(pid: int) -> list[str]:
    """argv do processo: `/proc` quando existe, `ps -p <pid> -o command=` fora dele.

    O macOS não publica `start_ticks`, então a identidade lá tem de vir do argv.
    """
    if _has_proc():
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


def _has_sequence(argv: list[str], sequence: tuple[str, ...]) -> bool:
    want = list(sequence)
    size = len(want)
    return any(argv[i : i + size] == want for i in range(len(argv) - size + 1))


def _structural_kind(argv: list[str], session: str = "") -> str | None:
    """Classifica o argv como processo do byom: "daemon", "watchdog" ou None.

    Identidade ESTRUTURAL, não a palavra "byom" em qualquer posição: um processo
    do usuário com "byom" no argv não pode ser confundido com o daemon.
    """
    if not argv:
        return None
    if _has_sequence(argv, ("-m", "byom", "_daemon")) or (
        len(argv) >= 2 and Path(argv[0]).name == "byom" and argv[1] == "_daemon"
    ):
        return "daemon"
    # `colab exec -s <sessão> -f .../watchdog.py`: a sessão está no argv.
    if any(token.endswith("watchdog.py") for token in argv) and (
        not session or session in argv
    ):
        return "watchdog"
    return None


def _pid_is_byom(pid: int, start_ticks: int | None, session: str = "") -> bool | None:
    """True/False/None: é o processo registrado, não é, ou não dá para saber.

    - Com `/proc`, o instante de início (`campo 22`) é a prova: depois de um
      reboot o mesmo número pode pertencer a outro processo do usuário.
    - State antigo sem start time: só aceita com identidade estrutural no argv.
    - Sem `/proc` (macOS): a decisão vem do argv estrutural via `ps`. Quando
      nem isso confirma, devolve None — o chamador NÃO sinaliza, limpa o campo
      e pede que o usuário confira com `ps -p <pid> -o pid,command`.
    """
    if pid <= 0:
        return False
    current = config.process_start_ticks(pid)
    if current is not None:
        if start_ticks is not None:
            return current == start_ticks
        return _structural_kind(_process_argv(pid), session) is not None
    if _has_proc():
        return False  # /proc existe e não leu o stat: o processo morreu
    kind = _structural_kind(_process_argv(pid), session)
    return None if kind is None else True


def _wait_for_exit(
    pid: int, start_ticks: int | None, timeout_s: float, session: str = ""
) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _pid_is_byom(pid, start_ticks, session) is not True:
            return True
        time.sleep(0.1)
    return _pid_is_byom(pid, start_ticks, session) is not True



def _clear_pid_fields(values: dict[str, int | None], expected_session: str) -> None:
    """Limpa campos de PID só no state da própria sessão.

    `StateFileError` aqui significa que o `state.json` atual é de outra sessão
    (ou desapareceu): não é meu registro para editar.
    """
    try:
        config.update_state(expected_session=expected_session, **values)
    except (config.StateFileError, OSError):
        return


def _terminate_local(state: config.State) -> None:
    """Stop the local daemon and watchdog, verifying identity first."""
    targets = (
        ("daemon", state.daemon_pid, state.daemon_start_ticks),
        ("watchdog", state.watchdog_pid, state.watchdog_start_ticks),
    )
    for label, pid, start_ticks in targets:
        if not pid:
            continue
        veredito = _pid_is_byom(pid, start_ticks, state.session)
        if veredito is None:
            # Sem start_ticks e sem estrutura reconhecível: não dá para provar
            # que é o processo do byom, então nada é sinalizado.
            _say(
                f"  {label} pid {pid}: identidade não confirmada; nenhum sinal enviado. "
                f"Confira com `ps -p {pid} -o pid,command`."
            )
            _clear_pid_fields(
                {f"{label}_pid": None, f"{label}_start_ticks": None}, state.session
            )
            continue
        if veredito is False:
            _say(
                f"  {label} pid {pid} is not the byom process registered in state.json "
                f"(stale state after a reboot?); no signal sent. "
                f"Check with `ps -p {pid} -o pid,command`."
            )
            _clear_pid_fields(
                {f"{label}_pid": None, f"{label}_start_ticks": None}, state.session
            )
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        except OSError as exc:  # pragma: no cover - system-dependent
            _say(f"Warning: could not stop process {pid}: {exc}")
            continue
        if _wait_for_exit(pid, start_ticks, TERMINATE_GRACE_S, state.session):
            continue
        _say(f"  {label} pid {pid} ignored SIGTERM for {int(TERMINATE_GRACE_S)}s; sending SIGKILL")
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError as exc:  # pragma: no cover - system-dependent
            _say(f"Warning: could not kill process {pid}: {exc}")


def _restore_harness(say: Callable[[str], None]) -> None:
    """Devolve ao OpenCode/dsh o modelo padrão anterior ou avisa que não há registro."""
    restaurados, falha = harness_state.restore()
    if restaurados:
        say(f"Harness config restored: {', '.join(restaurados)}")
    if falha:
        say(f"Warning: could not restore harness config ({falha})")
    if not restaurados and not falha:
        say(
            "Warning: nothing recorded to restore; the harness default may still point "
            "to this byom endpoint (apply the harness from the TUI Harness screen, which "
            "records the previous defaults, or fix it by hand)"
        )


def _down(cfg: config.Config, *, quiet: bool = False) -> bool:
    """Stop the session and confirm it was deallocated. Return True if confirmed."""

    def say(message: str) -> None:
        if not quiet:
            _say(message)

    try:
        state = config.load_state()
    except config.StateFileError as exc:
        say(f"Cannot stop: {exc}")
        return False
    if state is None:
        if not quiet:
            _say("No active session.")
        return True

    try:
        say(f"Stopping session '{state.session}'")
        colab.stop(state.session)
    except colab.ColabCliError as exc:
        say(f"Warning: `colab stop` failed ({exc})")

    confirmed = False
    try:
        confirmed = not colab.is_allocated(state.session, state.endpoint)
    except colab.ColabCliError as exc:
        say(f"Warning: could not confirm shutdown ({exc})")

    _terminate_local(state)
    # The daemon closes the master connection when it exits; this also handles
    # the case where it has already exited and left the socket behind.
    remote.Remote(session=state.session, cfg=cfg).stop()

    if confirmed:
        try:
            config.clear_state(expected_session=state.session)
        except config.StateFileError as exc:
            say(f"Warning: {exc}")
            return False
        remote.forget_session_host_key(state.session)
        _restore_harness(say)
        say("Stopped (confirmed by Colab)")
    else:
        # A VM pode ter sumido sem confirmação: devolver o harness evita deixar
        # OpenCode/dsh apontando para um endpoint que não responde mais.
        _restore_harness(say)
        say("Unknown: could not confirm deallocation")
        say("  The VM may still be consuming compute units; check Colab and stop it manually")
        say("  Local state was retained so you can check again")
    return confirmed


@app.command(rich_help_panel=PANEL_SESSION)
def down() -> None:
    """Stop the session, local processes, and verify deallocation with Colab. Ex.: `byom down`."""
    cfg = _load_config_or_die()
    # Mesmo lock do `up`: um `down` lento não pode apagar o state de uma sessão
    # que outro processo acabou de criar.
    try:
        with config.up_lock(holder="down"):
            confirmed = _down(cfg)
    except config.ConfigError as exc:
        _die(str(exc))
    if not confirmed:
        raise typer.Exit(1)


@app.command(
    rich_help_panel=PANEL_CLIENTS,
    help=(
        "Create or update the isolated byom directory and llm chat preferences. "
        "Ex.: `byom setup --model-id meu-modelo`."
    ),
)
def setup(
    url: Annotated[
        str | None,
        typer.Option(
            "--url",
            help="URL base da API compatível com OpenAI no Colab/túnel (ex.: http://127.0.0.1:4000/v1).",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            help=(
                "Nome do modelo servido no endpoint remoto "
                "(padrão: served_model_name do config.toml)."
            ),
        ),
    ] = None,
    model_id: Annotated[
        str | None,
        typer.Option(
            "--model-id",
            help=(
                "ID local do modelo no llm (padrão: byom). "
                "Ex.: `byom setup --model-id meu-modelo`."
            ),
        ),
    ] = None,
    api_key: Annotated[
        str | None,
        typer.Option(
            "--api-key",
            help="Chave de API opcional para o endpoint remoto.",
        ),
    ] = None,
) -> None:
    """Create or update the isolated byom directory and llm chat preferences."""
    try:
        result = llm_chat.run_setup(
            url=url,
            model_name=model,
            model_id=model_id,
            api_key=api_key,
        )
    except (llm_chat.LlmChatError, config.ConfigError) as exc:
        _die(str(exc))

    _say(f"Diretório byom: {result.home}")
    _say(f"URL da API:     {result.api_base}")
    _say(f"Modelo remoto:  {result.model_name} (ID local no llm: {result.model_id})")
    _say(f"Configuração:   {result.extra_models_path}")
    _say("Setup concluído. Execute `byom chat` para conversar com o modelo.")


@app.command(rich_help_panel=PANEL_CLIENTS)
def chat(
    system: Annotated[
        str | None,
        typer.Option(
            "--system",
            "-s",
            help="System prompt enviado ao modelo no início da conversa.",
        ),
    ] = None,
    no_history: Annotated[
        bool,
        typer.Option(
            "--no-history",
            "--no-log",
            "-n",
            help="Desliga a gravação do histórico em logs.db nesta sessão.",
        ),
    ] = False,
    continue_last: Annotated[
        bool,
        typer.Option(
            "--continue",
            "-c",
            help="Continua a conversa anterior registrada em logs.db.",
        ),
    ] = False,
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            "-m",
            help="ID do modelo no llm (padrão: salvo no setup). Ex.: `byom chat -m meu-modelo`.",
        ),
    ] = None,
) -> None:
    """Start an isolated `llm chat` session. Ctrl+D ends; Ctrl+C cancels. Ex.: `byom chat`."""
    try:
        result = llm_chat.run_chat(
            system=system,
            no_history=no_history,
            continue_last=continue_last,
            model_id=model,
        )
    except llm_chat.LlmChatError as exc:
        _die(str(exc))
    if result.returncode != 0 and not result.aborted:
        if result.stderr:
            typer.echo(result.stderr, err=True)
        raise typer.Exit(result.returncode)


@app.command(rich_help_panel=PANEL_CLIENTS)
def images() -> None:
    """Abre a GUI Tkinter para gerar ou editar imagens. Ex.: `byom images`."""
    from . import images_gui

    cfg = _load_config_or_die()
    if cfg.runtime != "image":
        _die(
            f"O runtime atual é {cfg.runtime!r}; `byom images` exige um perfil de imagem. "
            "Use `byom configure --profile <perfil-de-imagem>`."
        )
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        _die(str(exc))
    if state is None:
        _die(
            "Nenhuma sessão ativa. Rode `byom up` antes de abrir a GUI de imagens; "
            "a requisição é enviada ao proxy local."
        )
    try:
        images_gui.launch(cfg)
    except images_gui.ImageGuiError as exc:
        _die(str(exc))


@app.command(
    rich_help_panel=PANEL_CLIENTS,
    help=(
        "Start the local Open WebUI frontend auto-connected to the byom proxy. "
        "Ex.: `byom web --port 8080`."
    ),
)
def web(
    port: Annotated[
        int,
        typer.Option(
            "--port", "-p", help="Porta local do Open WebUI. Ex.: `byom web --port 8099`."
        ),
    ] = webui.DEFAULT_PORT,
    no_browser: Annotated[
        bool,
        typer.Option("--no-browser", help="Não abre o navegador automaticamente."),
    ] = False,
) -> None:
    """Start the local Open WebUI frontend auto-connected to the byom proxy."""
    cfg = _load_config_or_die()
    try:
        plan = webui.plan(port=port, proxy_port=cfg.proxy_port)
    except (webui.WebUIError, config.ConfigError) as exc:
        _die(str(exc))

    _say(f"Frontend: {plan.url}")
    _say(f"Modelo:   {plan.proxy_url}")
    _say("Vínculo:  conectado automaticamente à API local do byom")
    modelo_padrao = plan.env.get("DEFAULT_MODELS")
    if modelo_padrao:
        _say(f"Padrão:   {modelo_padrao}")
    if plan.overrides:
        _say("Ambiente: " + ", ".join(plan.overrides) + " (valores preservados)")
    _say(f"Dados:    {plan.data_dir}")
    _say(
        f"Open WebUI {webui.OPEN_WEBUI_VERSION} via uv; a primeira execução baixa o pacote "
        "e o Python 3.12."
    )
    _say("Suba a sessão com `byom up` e mantenha este processo aberto. Ctrl+C encerra.")
    _say(
        "Para usar outro provedor, defina OPENAI_API_BASE_URLS e OPENAI_API_KEYS "
        "antes de `byom web`."
    )
    try:
        code = webui.run(plan, open_browser=not no_browser)
    except webui.WebUIError as exc:
        _die(str(exc))
    if code == 130:
        _say("Open WebUI encerrado (Ctrl+C).")
        raise typer.Exit(130)
    if code != 0:
        _die(
            f"Open WebUI encerrou com código {code}. "
            f"Verifique se `uv` e Python {webui.OPEN_WEBUI_PYTHON} estão disponíveis "
            "ou use `byom web --port <porta>`.",
            code=code,
        )


@app.command(rich_help_panel=PANEL_CLIENTS)
def uninstall(
    yes: Annotated[
        bool,
        typer.Option(
            "--yes",
            "-y",
            help="Pula a confirmação interativa antes de remover o diretório do byom.",
        ),
    ] = False,
) -> None:
    """Remove only the isolated byom directory after safety checks. Ex.: `byom uninstall --yes`."""
    try:
        target = llm_chat.inspect_uninstall_target()
    except llm_chat.LlmChatError as exc:
        _die(str(exc))

    _say(f"Diretório a remover: {target.home}")
    if target.entries:
        _say("Itens encontrados:")
        for entry in target.entries:
            suffix = "/" if entry.is_dir() else ""
            _say(f"  - {entry.name}{suffix}")
    else:
        _say("  (diretório vazio)")

    if not yes:
        confirmed = typer.confirm("Confirmar remoção do diretório do byom?", default=False)
        if not confirmed:
            _say("Operação cancelada.")
            raise typer.Exit(0)

    try:
        llm_chat.execute_uninstall(target)
    except llm_chat.LlmChatError as exc:
        _die(str(exc))

    _say(f"Diretório removido: {target.home}")
    _say("Para desinstalar o pacote Python, execute: pip uninstall byom")


# ---------------------------------------------------------------------------
# daemon (hidden)
# ---------------------------------------------------------------------------
@app.command("_daemon", hidden=True)
def daemon_command() -> None:
    """Run the proxy and tunnel supervisor (internal use by `byom up`)."""
    from . import daemon as daemon_module

    raise typer.Exit(daemon_module.main())


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    app()


if __name__ == "__main__":
    main()
