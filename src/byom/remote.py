"""Run remote commands on the VM over a multiplexed SSH connection.

The published CLI (0.7.5) does not accept `colab ssh -- CMD`, and `colab
exec` is unfit for commands: `--timeout` is a whole-call deadline, and once it
expires the CLI keeps waiting for the kernel's `idle` instead of exiting. A
command that misses the `idle` message leaves the local process stuck
forever.

That is why byom commands do not go through the kernel. An OpenSSH master
connection (`ControlMaster`) holds **one** `colab ssh --proxy-mode` connection
and multiplexes commands, port forwarding, and file uploads. The kernel is
reserved for what truly needs it: the watchdog and `runtime.unassign()`.

The runtime accepts a single `colab ssh` connection at a time (HTTP 429); the
master owns that slot. A stray `colab ssh` kills the master.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import shlex
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import colab, config

log = logging.getLogger("byom.remote")

#: The VM's sshd refuses the handshake right after another connection ends
#: (`Connection timed out during banner exchange`), and the runtime answers
#: 429 while a connection is active. Both cases pass on a retry.
START_ATTEMPTS = 6
START_BACKOFF_MIN_S = 5.0
START_BACKOFF_MAX_S = 30.0
MASTER_TIMEOUT_S = 90.0

#: Default timeout for a remote command. It is not a connection deadline but
#: a local limit: a command that leaves a background process holding the
#: output never returns EOF, and without this limit the wait would be
#: unbounded.
DEFAULT_TIMEOUT_S = 120.0

CHECK_TIMEOUT_S = 20.0
STOP_TIMEOUT_S = 30.0

#: Ports forwarded by the master: (local port, VM port).
Forward = tuple[int, int]


class RemoteError(RuntimeError):
    """Error raised when a VM operation fails."""


def _process_table() -> list[tuple[int, str]]:
    """`(pid, args)` de todo processo visível, para achar mestres ssh órfãos.

    `ps -Ao pid=,args=` sem largura fixa não trunca a linha quando a saída é
    capturada por pipe. Linha sem pid numérico é ignorada; sem `ps` (ou sem
    permissão), a tabela é vazia e nenhuma varredura mata nada.
    """
    try:
        proc = subprocess.run(
            ["ps", "-Ao", "pid=,args="],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    rows: list[tuple[int, str]] = []
    for line in proc.stdout.decode(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        pid_text, _, args = line.partition(" ")
        try:
            pid = int(pid_text)
        except ValueError:
            continue
        rows.append((pid, args))
    return rows


def _master_flags(args: str) -> bool:
    """True when the argv belongs to a ControlMaster (`-M -fN`), not a plain client."""
    return "-M " in args or "-fN" in args


def reap_tunnel_masters(forwards: Sequence[tuple[int, int]], config_dir: Path) -> int:
    """SIGTERM/SIGKILL os mestres ssh órfãos do byom que seguram `forwards`.

    Um `up` interrompido com Ctrl+C mata o daemon antes do master detached
    (`ssh -M -fN -S <config_dir>/cm-<sessão>-tunnel.sock -L ...`): sem o
    transporte da VM o `ssh -O exit` não termina o processo, que continua em
    LISTEN na porta local por 80-120 s e faz o próximo `up` recusar em
    `_check_proxy_port` sem `state.json` para limpar.

    Só conta processo cuja argv junta os três sinais do byom: o socket sob
    `config_dir` (`cm-`), o forward `-L 127.0.0.1:<porta local>:` de uma das
    portas pedidas e uma flag de master. Processo sem essa assinatura nunca é
    tocado. Devolve quantos processos receberam sinal.
    """
    signature = f"{config_dir}/cm-"

    def _matching() -> list[int]:
        """Pids cuja argv junta os três sinais: socket `cm-`, forward pedido, flag de master."""
        found: list[int] = []
        for pid, args in _process_table():
            if signature not in args or not _master_flags(args):
                continue
            if not any(f"-L 127.0.0.1:{local}:" in args for local, _ in forwards):
                continue
            found.append(pid)
        return found

    targets = _matching()
    signaled = 0
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
            signaled += 1
        except (ProcessLookupError, OSError):
            continue
    if not targets:
        return 0
    time.sleep(1.0)
    # Revalida a argv antes do SIGKILL: um pid morto pelo TERM pode ser
    # reutilizado por processo alheio no intervalo, e só a assinatura original
    # autoriza o golpe final (mesma reconsulta que `Remote.stop()` faz por giro).
    survivors = set(_matching())
    for pid in targets:
        if pid not in survivors:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            continue
    return signaled


def validate_ssh_key(path: Path) -> str | None:
    """Return a problem description when `path` is not a usable private key.

    The Colab CLI derives the public key with `ssh-keygen -y`. A file that is
    not a real private key makes every handshake fail with an opaque
    `Connection closed`, after minutes of retries. Checking first fails fast.
    """
    if not path.is_file():
        return f"a chave SSH não existe em {path}"
    try:
        proc = subprocess.run(
            ["ssh-keygen", "-y", "-f", str(path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=15,
            check=False,
        )
    except FileNotFoundError:
        return None  # sem ssh-keygen não dá para validar; o init já exige o cliente ssh
    except (subprocess.TimeoutExpired, OSError) as exc:
        return f"não foi possível validar a chave: {exc}"
    if proc.returncode == 0 and proc.stdout.strip():
        return None
    detail = proc.stderr.decode(errors="replace").strip().splitlines()
    reason = detail[-1] if detail else "formato inválido"
    return f"o arquivo {path} não é uma chave privada SSH válida ({reason})"


@dataclass
class RemoteResult:
    """Result of a remote command."""

    returncode: int
    output: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def socket_path(session: str) -> Path:
    """Path of the master connection socket.

    It must be short: Unix sockets have a ~104-byte path limit on macOS, and
    `~/.config/byom` already consumes much of that budget.
    """
    return config.config_dir() / f"cm-{session}.sock"


def tunnel_socket_path(session: str) -> Path:
    """Control socket of the daemon's tunnel, kept apart from command masters.

    `byom up` para o próprio master ao terminar a transação. Com um socket
    compartilhado, esse `ssh -O exit` derrubava o master que o túnel do daemon
    acabara de abrir, e a API ficava alguns segundos indisponível logo depois
    do `up` reportar "Worker ready".
    """
    return config.config_dir() / f"cm-{session}-tunnel.sock"


def known_hosts_path(session: str) -> Path:
    """Per-session `known_hosts`, removed by `byom down` with the rest of state."""
    return config.config_dir() / f"known_hosts_{session}"


def host_key_alias(session: str) -> str:
    """Alias used in `known_hosts` instead of the ephemeral host name."""
    return f"byom-{session}"


#: Host key changed: either a recycled VM or a MITM. There is no safe fallback
#: to `no`, so the message tells the user to recreate the session.
HOST_KEY_CHANGED_MESSAGE = (
    "Host key verification failed: chave de host da sessão mudou; possível MITM "
    "— rode `byom down` e `byom up`"
)


def forget_session_host_key(session: str) -> None:
    """Drop the pinned host key of a finished session. Idempotent."""
    if not session or Path(session).name != session:
        return
    with contextlib.suppress(OSError):
        known_hosts_path(session).unlink(missing_ok=True)


class Remote:
    """Commands and forwards on the VM over an OpenSSH master connection."""

    def __init__(
        self,
        *,
        session: str,
        cfg: config.Config,
        ssh_bin: str = "ssh",
        log_path: Path | None = None,
        socket: Path | None = None,
    ) -> None:
        self.session = session
        self.cfg = cfg
        self.ssh_bin = ssh_bin
        self.socket = socket or socket_path(session)
        self.known_hosts = known_hosts_path(session)
        if log_path is None:
            log_path = config.config_dir() / "logs" / f"ssh-{session}.log"
        self.log_path = log_path
        self._forwards: tuple[Forward, ...] = ()

    # -- commands ---------------------------------------------------------
    def proxy_command(self) -> str:
        """`ProxyCommand` that links OpenSSH to the session's WebSocket.

        The identity must appear on both ends: the CLI sends the matching
        public key for the server to authorize, and the outer `ssh` offers
        the key passed with `-i`. Without `-i` here, the CLI uses the default
        key (`~/.ssh/id_ed25519`) and authentication fails with
        `Permission denied (publickey)`.
        """
        return shlex.join(
            [
                colab.colab_bin(),
                "--config",
                str(config.colab_sessions_path()),
                "ssh",
                "-s",
                self.session,
                "-i",
                str(self.cfg.ssh_key_path),
                "--proxy-mode",
            ]
        )

    def common_options(self) -> list[str]:
        """Options shared by the master and the multiplexed connections."""
        return [
            "-i",
            str(self.cfg.ssh_key_path),
            "-o",
            f"ProxyCommand={self.proxy_command()}",
            "-o",
            "ExitOnForwardFailure=yes",
            *self.host_key_options(),
            "-o",
            "BatchMode=yes",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=3",
            "-S",
            str(self.socket),
        ]

    def first_connection(self) -> bool:
        """True while this session has no pinned host key yet."""
        try:
            content = self.known_hosts.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return True
        return host_key_alias(self.session) not in content

    def host_key_options(self) -> list[str]:
        """Pin the host key of this session in its own `known_hosts` file.

        The Colab CLI does not expose the VM's host key, so the first connection
        of the session accepts it (`accept-new`) and later ones require the same
        key (`yes`). A changed key becomes a readable error — never a silent
        fallback to `no`, which would let a MITM read prompts, `session.json`
        and the nonce.
        """
        mode = "accept-new" if self.first_connection() else "yes"
        return [
            "-o",
            f"StrictHostKeyChecking={mode}",
            "-o",
            f"UserKnownHostsFile={self.known_hosts}",
            "-o",
            f"HostKeyAlias={host_key_alias(self.session)}",
        ]

    def master_command(self, forwards: Sequence[Forward] = ()) -> list[str]:
        """Command that starts the master and sets up the forwards."""
        command = [self.ssh_bin, "-M", "-fN", "-E", str(self.log_path)]
        command += self.common_options()
        for local, remote in forwards:
            command += ["-L", f"127.0.0.1:{local}:127.0.0.1:{remote}"]
        return [*command, "-l", "root", self.session]

    def client_command(self, command: str | None = None) -> list[str]:
        """Command that reuses the existing master."""
        base = [self.ssh_bin, *self.common_options(), "-l", "root", self.session]
        return base if command is None else [*base, command]

    def control_command(self, operation: str) -> list[str]:
        """`ssh -O <operation>` over the socket, without opening a connection."""
        return [
            self.ssh_bin,
            "-S",
            str(self.socket),
            "-O",
            operation,
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            f"UserKnownHostsFile={self.known_hosts}",
            "-o",
            f"HostKeyAlias={host_key_alias(self.session)}",
            "-l",
            "root",
            self.session,
        ]

    # -- lifecycle --------------------------------------------------------
    def _clear_socket(self) -> None:
        self.socket.unlink(missing_ok=True)

    def log_tail(self, lines: int = 4) -> str:
        """Tail of the `ssh` log, where the real failure cause appears.

        Without this, a refused handshake or a runtime 429 becomes just
        "the connection did not come up".
        """
        if not self.log_path.exists():
            return ""
        try:
            content = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        tail = [line for line in content.strip().splitlines() if line.strip()][-lines:]
        return " | ".join(tail)

    def start(
        self,
        forwards: Sequence[Forward] = (),
        on_progress: Callable[[str], None] | None = None,
    ) -> None:
        """Start the master, backing off for a refused banner and for 429s.

        `on_progress` receives short status strings (attempt N of M) so a UI can
        show that a slow connection is still working.
        """
        self.stop()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.unlink(missing_ok=True)

        reason = "no details"
        backoff = START_BACKOFF_MIN_S
        for attempt in range(1, START_ATTEMPTS + 1):
            self._clear_socket()
            if on_progress is not None:
                on_progress(f"tentativa {attempt} de {START_ATTEMPTS}")
            try:
                # No pipes: the master detached by `-f` keeps the inherited
                # descriptors open, and `capture_output` would wait for an EOF
                # that never arrives. The failure reason comes from the `-E` log.
                proc = subprocess.run(
                    self.master_command(forwards),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=MASTER_TIMEOUT_S,
                    check=False,
                    start_new_session=True,
                )
            except subprocess.TimeoutExpired:
                reason = f"connection did not return within {int(MASTER_TIMEOUT_S)}s"
            else:
                if proc.returncode == 0 and self.socket.exists():
                    self._forwards = tuple(forwards)
                    return
                reason = self.log_tail() or f"ssh exited with code {proc.returncode}"
                if "host key verification failed" in reason.lower():
                    # Chave trocada não melhora com retry, e aceitar em
                    # silêncio entregaria o túnel a um MITM.
                    raise RemoteError(HOST_KEY_CHANGED_MESSAGE)

            if attempt < START_ATTEMPTS:
                if on_progress is not None:
                    on_progress(f"tentativa {attempt} falhou; nova tentativa em {int(backoff)}s")
                time.sleep(backoff)
                backoff = min(START_BACKOFF_MAX_S, backoff * 2)

        raise RemoteError(f"Could not connect to the VM over SSH: {reason}")

    def alive(self) -> bool:
        """True if the master responds over the socket."""
        if not self.socket.exists():
            return False
        try:
            proc = subprocess.run(
                self.control_command("check"),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=CHECK_TIMEOUT_S,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            log.debug("SSH master check failed for %s: %s", self.session, exc)
            return False
        return proc.returncode == 0

    def master_pids(self) -> list[int]:
        """PIDs whose argv carries this socket **and** master flags.

        O mestre detached sobrevive ao `ssh -O exit` quando o transporte da VM
        já caiu; a assinatura na argv (`-S <socket>` + `-M`/`-fN`) é o único
        jeito de achá-lo depois que o socket de controle está irrecuperável.
        Clientes `ssh` comuns usam o mesmo `-S` e ficam de fora.
        """
        token = f"-S {self.socket}"
        return [
            pid for pid, args in _process_table() if token in args and _master_flags(args)
        ]

    def stop(self) -> None:
        """Stop the master, reap orphans holding the socket, remove it. Idempotent."""
        if self.socket.exists():
            with contextlib.suppress(subprocess.TimeoutExpired, OSError):
                subprocess.run(
                    self.control_command("exit"),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=STOP_TIMEOUT_S,
                    check=False,
                )
        # O `-O exit` pode falar em silêncio (transporte morto, master de outra
        # sessão dono do socket): varre a tabela de processos e derruba quem
        # ainda segura o socket, SIGTERM primeiro e SIGKILL no fim do prazo.
        # Sem socket o scan ainda vale: um `up` interrompido unlinkou o socket
        # e deixou o master detached escutando na porta do túnel.
        deadline = time.monotonic() + STOP_TIMEOUT_S
        while True:
            pids = self.master_pids()
            if not pids or time.monotonic() >= deadline:
                break
            for pid in pids:
                with contextlib.suppress(ProcessLookupError, OSError):
                    os.kill(pid, signal.SIGTERM)
            time.sleep(0.5)
        for pid in self.master_pids():
            with contextlib.suppress(ProcessLookupError, OSError):
                os.kill(pid, signal.SIGKILL)
        self._clear_socket()
        self._forwards = ()

    # -- usage ------------------------------------------------------------
    def run(
        self,
        command: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        check: bool = True,
        input_bytes: bytes | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> RemoteResult:
        """Run a shell command on the VM.

        Commands that leave background processes must redirect their output
        (`>/path/log 2>&1 </dev/null &`): a process inheriting the channel
        output keeps the connection open, and only the timeout ends the wait.

        `on_line` (ignored when `input_bytes` is set, e.g. uploads) switches
        this command to line-by-line reading so a UI can echo the output while
        it runs — the reason the branch exists: `byom up --verbose` shows
        `bootstrap.sh` live without changing the command, the args, the
        timeout or any failure text. Without `on_line` the capture path below
        runs exactly as before.
        """
        if not self.alive():
            raise RemoteError("SSH connection to the VM is not active")

        if on_line is not None and input_bytes is None:
            return self._run_streaming(command, timeout=timeout, check=check, on_line=on_line)

        kwargs: dict[str, object] = {}
        if input_bytes is None:
            kwargs["stdin"] = subprocess.DEVNULL
        else:
            kwargs["input"] = input_bytes

        try:
            proc = subprocess.run(
                self.client_command(command),
                capture_output=True,
                timeout=timeout,
                check=False,
                **kwargs,  # type: ignore[arg-type]
            )
        except subprocess.TimeoutExpired as exc:
            raise RemoteError(f"`{command}` timed out on the VM after {int(timeout)}s") from exc

        output = (proc.stdout + proc.stderr).decode(errors="replace")
        result = RemoteResult(returncode=proc.returncode, output=output)
        if check and not result.ok:
            raise RemoteError(
                f"Remote command failed (exit code {result.returncode}): {colab.tail(output)}"
            )
        return result

    def _run_streaming(
        self,
        command: str,
        *,
        timeout: float,
        check: bool,
        on_line: Callable[[str], None],
    ) -> RemoteResult:
        """Same command, same texts: only the local read of the output changes.

        Echoes each line through `on_line` and accumulates the identical
        `RemoteResult`. A reader thread parks on `readline` so the deadline
        stays enforceable while the channel is silent; on expiry the process
        is killed and the `RemoteError` message is byte-identical to the
        capture path's.
        """
        proc = subprocess.Popen(
            self.client_command(command),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            errors="replace",
        )
        filas: queue.Queue[str | None] = queue.Queue()

        def _leitor() -> None:
            try:
                while True:
                    linha = proc.stdout.readline()
                    if not linha:
                        break
                    filas.put(linha)
            finally:
                filas.put(None)  # sentinela de EOF

        thread = threading.Thread(target=_leitor, daemon=True)
        thread.start()
        partes: list[str] = []

        def _estourou() -> RemoteError:
            proc.kill()
            proc.wait()
            return RemoteError(f"`{command}` timed out on the VM after {int(timeout)}s")

        deadline = time.monotonic() + timeout
        while True:
            restante = deadline - time.monotonic()
            if restante <= 0:
                raise _estourou()
            try:
                linha = filas.get(timeout=restante)
            except queue.Empty:
                raise _estourou() from None
            if linha is None:
                break
            partes.append(linha)
            on_line(linha.rstrip("\n"))
        try:
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise _estourou() from None
        thread.join(timeout=1.0)

        output = "".join(partes)
        result = RemoteResult(returncode=proc.returncode, output=output)
        if check and not result.ok:
            raise RemoteError(
                f"Remote command failed (exit code {result.returncode}): {colab.tail(output)}"
            )
        return result

    def upload(self, local_path: Path, remote_path: str, *, timeout: float = 300.0) -> None:
        """Send a file over the SSH channel.

        The remote directory must exist: the writer is `cat`, not an API that
        creates directories.
        """
        data = local_path.read_bytes()
        self.run(
            f"cat > {shlex.quote(remote_path)}",
            timeout=timeout,
            input_bytes=data,
        )

    # -- queries ----------------------------------------------------------
    def python_version(self) -> str:
        result = self.run("python3 --version", check=False)
        return result.output.strip()

    def gpu_name(self) -> str:
        """Name of the GPU actually allocated.

        `colab status` shows only the requested accelerator, so hardware
        confirmation has to come from inside the VM.
        """
        result = self.run(
            "nvidia-smi --query-gpu=name --format=csv,noheader",
            check=False,
        )
        return result.output.strip()
