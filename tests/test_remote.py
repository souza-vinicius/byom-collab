"""Tests for remote execution over multiplexed SSH."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from byom import config, remote


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    monkeypatch.setenv("BYOM_COLAB_BIN", "/usr/local/bin/colab")
    return config.Config()


class FakeSsh:
    """Replaces `ssh` with a configurable fake, without touching the network."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.master_returncode = 0
        self.run_returncode = 0
        self.run_stdout = b""
        self.run_stderr = b""
        self.create_socket = True
        self.raise_timeout = False
        self.socket: object = None
        self.master_log_text = "root@x: Permission denied (publickey).\n"

    def proc(self, returncode: int, stdout: bytes = b"", stderr: bytes = b""):
        return type(
            "Proc",
            (),
            {"returncode": returncode, "stdout": stdout, "stderr": stderr},
        )()

    def __call__(self, command, **kwargs):
        self.calls.append({"command": command, "kwargs": kwargs})
        if "-O" in command:  # -O check / -O exit
            return self.proc(0)
        if "-M" in command:  # master startup
            if self.master_returncode == 0 and self.create_socket:
                self.socket.parent.mkdir(parents=True, exist_ok=True)
                self.socket.touch()
            else:
                # Real `ssh` writes the reason to the `-E` file.
                log = Path(command[command.index("-E") + 1])
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text(self.master_log_text, encoding="utf-8")
            return self.proc(self.master_returncode)
        if self.raise_timeout:
            raise subprocess.TimeoutExpired(cmd=command, timeout=kwargs.get("timeout", 0))
        return self.proc(self.run_returncode, self.run_stdout, self.run_stderr)

    def master_calls(self) -> list[dict]:
        return [call for call in self.calls if "-M" in call["command"]]

    def client_calls(self) -> list[dict]:
        return [
            call
            for call in self.calls
            if "-O" not in call["command"] and "-M" not in call["command"]
        ]


@pytest.fixture
def fake_ssh(monkeypatch):
    fake = FakeSsh()
    monkeypatch.setattr(remote.subprocess, "run", fake)
    monkeypatch.setattr(remote.time, "sleep", lambda _seconds: None)
    return fake


def build(cfg, session="byom-x") -> remote.Remote:
    return remote.Remote(session=session, cfg=cfg)


def live(cfg, fake_ssh, session="byom-x") -> remote.Remote:
    """Client with the master already considered active."""
    client = build(cfg, session)
    fake_ssh.socket = client.socket
    client.socket.parent.mkdir(parents=True, exist_ok=True)
    client.socket.touch()
    return client


# -- command building -----------------------------------------------------
def test_socket_lives_in_config_dir(cfg):
    """The name is short because Unix sockets have a path limit on macOS."""
    client = build(cfg)
    assert client.socket.parent == config.config_dir()
    assert client.socket.name == "cm-byom-x.sock"
    assert len("cm-byom-abcdef12.sock") < 32


def test_master_command_carries_identity_socket_and_forward(cfg):
    command = build(cfg).master_command([(4001, 8001)])

    assert command[0] == "ssh"
    assert "-M" in command
    assert "-fN" in command
    assert command[command.index("-E") + 1] == str(build(cfg).log_path)
    assert command[command.index("-S") + 1] == str(build(cfg).socket)
    assert command[command.index("-i") + 1] == str(cfg.ssh_key_path)
    assert "127.0.0.1:4001:127.0.0.1:8001" in command
    assert command[-3:] == ["-l", "root", "byom-x"]


def test_proxy_command_carries_the_same_key(cfg):
    """Without `-i`, the CLI uses the default key and authentication fails."""
    proxy = build(cfg).proxy_command()
    assert "--proxy-mode" in proxy
    assert str(cfg.ssh_key_path) in proxy
    assert "colab-sessions.json" in proxy


def test_client_command_does_not_repeat_the_forward(cfg):
    command = build(cfg).client_command("echo ok")
    assert "-L" not in command
    assert command[command.index("-S") + 1] == str(build(cfg).socket)
    assert command[-1] == "echo ok"


def test_control_command_uses_the_socket(cfg):
    command = build(cfg).control_command("exit")
    assert command[command.index("-O") + 1] == "exit"
    assert command[command.index("-S") + 1] == str(build(cfg).socket)


# -- start ----------------------------------------------------------------
def test_start_brings_up_the_master(cfg, fake_ssh):
    client = build(cfg)
    fake_ssh.socket = client.socket

    client.start([(4001, 8001)])

    assert client.socket.exists()
    assert len(fake_ssh.master_calls()) == 1


def test_start_does_not_capture_output(cfg, fake_ssh):
    """The detached master inherits descriptors: with pipes, the wait is eternal."""
    client = build(cfg)
    fake_ssh.socket = client.socket

    client.start()

    kwargs = fake_ssh.master_calls()[0]["kwargs"]
    assert "capture_output" not in kwargs
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL
    assert kwargs["stdin"] is subprocess.DEVNULL


def test_start_retries_and_explains_failure(cfg, fake_ssh):
    """A refused banner and a runtime 429 pass on a retry."""
    client = build(cfg)
    fake_ssh.socket = client.socket
    fake_ssh.master_returncode = 255

    with pytest.raises(remote.RemoteError) as excinfo:
        client.start()

    assert len(fake_ssh.master_calls()) == remote.START_ATTEMPTS
    assert "Permission denied" in str(excinfo.value)


def test_start_removes_the_stale_socket_when_giving_up(cfg, fake_ssh):
    client = build(cfg)
    fake_ssh.socket = client.socket
    fake_ssh.master_returncode = 255
    client.socket.parent.mkdir(parents=True, exist_ok=True)
    client.socket.touch()  # socket of a dead master

    with pytest.raises(remote.RemoteError):
        client.start()

    assert not client.socket.exists()


# -- run ------------------------------------------------------------------
def test_run_preserves_the_exit_code(cfg, fake_ssh):
    client = live(cfg, fake_ssh)
    fake_ssh.run_returncode = 3
    fake_ssh.run_stdout = b"output\n"

    result = client.run("exit 3", check=False)

    assert result.returncode == 3
    assert result.output == "output\n"
    assert not result.ok


def test_run_raises_error_on_nonzero_exit_code(cfg, fake_ssh):
    client = live(cfg, fake_ssh)
    fake_ssh.run_returncode = 2
    fake_ssh.run_stderr = b"boom\n"

    with pytest.raises(remote.RemoteError) as excinfo:
        client.run("exit 2")

    assert "exit code 2" in str(excinfo.value)
    assert "boom" in str(excinfo.value)


def test_run_without_active_master_refuses(cfg, fake_ssh):
    with pytest.raises(remote.RemoteError) as excinfo:
        build(cfg).run("echo ok")
    assert "is not active" in str(excinfo.value)


def test_run_bounds_the_wait(cfg, fake_ssh):
    """A background process can hold the output: the wait must be bounded."""
    client = live(cfg, fake_ssh)
    fake_ssh.raise_timeout = True

    with pytest.raises(remote.RemoteError) as excinfo:
        client.run("sleep 999", timeout=5)

    assert "timed out on the VM after 5s" in str(excinfo.value)


# -- upload ---------------------------------------------------------------
def test_upload_sends_over_stdin(cfg, fake_ssh, tmp_path):
    client = live(cfg, fake_ssh)
    payload = b"tarball contents"
    local = tmp_path / "worker.tar.gz"
    local.write_bytes(payload)

    client.upload(local, "/content/byom-worker.tar.gz")

    sent = fake_ssh.client_calls()[-1]
    assert sent["command"][-1] == "cat > /content/byom-worker.tar.gz"
    assert sent["kwargs"]["input"] == payload


# -- stop -----------------------------------------------------------------
def test_stop_stops_and_removes_the_socket(cfg, fake_ssh):
    client = live(cfg, fake_ssh)

    client.stop()

    exit_calls = [call for call in fake_ssh.calls if "-O" in call["command"]]
    assert exit_calls[0]["command"][exit_calls[0]["command"].index("-O") + 1] == "exit"
    assert not client.socket.exists()


def test_stop_without_master_is_noop(cfg, fake_ssh):
    build(cfg).stop()
    # O scan de processos (`ps`) é permitido; nenhum `ssh` pode ser chamado.
    assert [call for call in fake_ssh.calls if call["command"][0] == "ssh"] == []


# -- teardown do master órfão (porta do túnel presa) -------------------------
def _spawn_fake_master(*flags: str) -> subprocess.Popen[bytes]:
    """Processo longo com a assinatura do master na argv, como `ssh -M -fN -S` deixa."""
    script = "import time; time.sleep(3600)"
    return subprocess.Popen([sys.executable, "-c", script, *flags])


def test_stop_mata_mestre_orfao_destacado_que_segura_o_socket(cfg):
    """Ctrl+C num `up` interrompido deixava o master detached vivo segurando a porta.

    Com a VM morta o transporte cai e o `ssh -O exit` falha em silêncio, mas o
    master continua em LISTEN na porta do túnel por 80-120 s e o próximo
    `byom up` recusa em `_check_proxy_port` sem `state.json` para limpar.
    `Remote.stop()` encontra o processo pela argv (`-S <socket>` + flags de
    master) e o mata mesmo sem o arquivo de socket existir.
    """
    client = build(cfg)
    assert not client.socket.exists()
    mestre = _spawn_fake_master("-M", "-fN", "-S", str(client.socket))
    try:
        client.stop()
        mestre.wait(timeout=2)
        with pytest.raises(ProcessLookupError):
            os.kill(mestre.pid, 0)
    finally:
        if mestre.poll() is None:
            mestre.kill()
            mestre.wait(timeout=5)


def test_master_pids_exige_flag_de_master_nao_apenas_o_socket(cfg):
    """Um cliente `ssh -S <socket>` comum (sem `-M`/`-fN`) não é alvo de teardown."""
    client = build(cfg)
    cliente = _spawn_fake_master("-S", str(client.socket))
    try:
        assert client.master_pids() == []
    finally:
        cliente.kill()
        cliente.wait(timeout=5)


def test_reap_tunnel_masters_so_mata_mestres_do_byom(cfg):
    """A varredura do `up` não pode tocar em processo alheio.

    Só conta processo cuja argv junta a assinatura do socket do config dir do
    byom, o forward `-L 127.0.0.1:<porta>:` pedido e uma flag de master.
    """
    config_dir = Path(os.environ["BYOM_CONFIG_DIR"])
    forward = ["-L", "127.0.0.1:4001:127.0.0.1:8001"]
    mestre_byom = _spawn_fake_master(
        "-M", "-fN", "-S", str(config_dir / "cm-byom-x-tunnel.sock"), *forward
    )
    estranho = _spawn_fake_master("-M", "-fN", "-S", "/tmp/nao-e-do-byom.sock", *forward)
    try:
        mortos = remote.reap_tunnel_masters([(4001, 8001)], config_dir)
        assert mortos == 1
        mestre_byom.wait(timeout=3)
        with pytest.raises(ProcessLookupError):
            os.kill(mestre_byom.pid, 0)
        assert estranho.poll() is None, "processo sem a assinatura do byom não pode ser tocado"
    finally:
        for filho in (mestre_byom, estranho):
            if filho.poll() is None:
                filho.kill()
                filho.wait(timeout=5)


@pytest.mark.parametrize("reaparece", [False, True])
def test_reap_revalida_argv_antes_do_sigkill_sem_tocar_pid_reutilizado(
    cfg, monkeypatch, reaparece
):
    """O golpe final só atinge quem ainda carrega a assinatura na argv.

    Um pid morto pelo SIGTERM pode ser reutilizado por processo alheio antes
    do SIGKILL; sem revalidação, o reap mataria o recém-dono. `reaparece=True`
    é o mestre teimoso que sobrevive ao TERM com a mesma argv: esse recebe o
    KILL.
    """
    config_dir = Path(os.environ["BYOM_CONFIG_DIR"])
    args_match = (
        f"ssh -M -fN -S {config_dir / 'cm-byom-x-tunnel.sock'} "
        "-L 127.0.0.1:4001:127.0.0.1:8001 -l root byom-x"
    )
    golpes: list[int] = []
    varreduras = [[(4242, args_match)], [(4242, args_match)] if reaparece else []]

    def fake_table() -> list[tuple[int, str]]:
        return varreduras.pop(0)

    def fake_kill(pid: int, sig: int) -> None:
        golpes.append(sig)

    monkeypatch.setattr(remote, "_process_table", fake_table)
    monkeypatch.setattr(remote.os, "kill", fake_kill)
    monkeypatch.setattr(remote.time, "sleep", lambda _s: None)

    mortos = remote.reap_tunnel_masters([(4001, 8001)], config_dir)

    assert mortos == 1
    esperado = [signal.SIGTERM, signal.SIGKILL] if reaparece else [signal.SIGTERM]
    assert golpes == esperado


_real_validate_ssh_key = remote.validate_ssh_key


def test_validate_ssh_key_rejects_fake_and_accepts_real_key(tmp_path):
    import shutil

    if shutil.which("ssh-keygen") is None:
        pytest.skip("ssh-keygen not available")
    fake = tmp_path / "fake"
    fake.write_text("ssh-ed25519 AAAA test", encoding="utf-8")
    fake.chmod(0o600)
    assert "não é uma chave privada SSH válida" in (_real_validate_ssh_key(fake) or "")
    assert "não existe" in (_real_validate_ssh_key(tmp_path / "missing") or "")

    real = tmp_path / "real"
    subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-q", "-f", str(real)], check=True)
    assert _real_validate_ssh_key(real) is None


def test_start_reports_progress_for_each_attempt(cfg, fake_ssh):
    client = build(cfg)
    fake_ssh.socket = client.socket
    fake_ssh.master_returncode = 255
    messages: list[str] = []

    with pytest.raises(remote.RemoteError):
        client.start(on_progress=messages.append)

    assert messages[0] == f"tentativa 1 de {remote.START_ATTEMPTS}"
    assert any("nova tentativa em" in m for m in messages)
    assert messages[-1] == f"tentativa {remote.START_ATTEMPTS} de {remote.START_ATTEMPTS}"


# -- pin da chave de host por sessão --------------------------------------
def _option(command: list[str], name: str) -> str:
    prefix = f"{name}="
    return next(item.removeprefix(prefix) for item in command if item.startswith(prefix))


def test_primeira_conexao_usa_accept_new_com_arquivo_da_sessao(cfg):
    client = build(cfg)
    assert client.known_hosts == config.config_dir() / "known_hosts_byom-x"

    command = client.master_command()

    assert _option(command, "StrictHostKeyChecking") == "accept-new"
    assert _option(command, "UserKnownHostsFile") == str(client.known_hosts)
    assert _option(command, "HostKeyAlias") == "byom-byom-x"
    # Nada de /dev/null: a chave é memorizada, não descartada.
    assert "/dev/null" not in command


def test_segunda_conexao_exige_a_chave_memorizada(cfg):
    client = build(cfg)
    client.known_hosts.parent.mkdir(parents=True, exist_ok=True)
    client.known_hosts.write_text(
        "byom-byom-x ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA\n", encoding="utf-8"
    )

    command = client.master_command()

    assert _option(command, "StrictHostKeyChecking") == "yes"
    assert _option(command, "UserKnownHostsFile") == str(client.known_hosts)
    assert _option(command, "HostKeyAlias") == "byom-byom-x"
    # O comando de controle usa o mesmo arquivo.
    assert _option(client.control_command("check"), "UserKnownHostsFile") == str(
        client.known_hosts
    )


def test_chave_de_host_que_mudou_vira_erro_legivel(cfg, fake_ssh):
    client = build(cfg)
    fake_ssh.socket = client.socket
    fake_ssh.master_returncode = 255
    fake_ssh.master_log_text = (
        "@@@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED\n"
        "Host key verification failed.\n"
    )

    with pytest.raises(remote.RemoteError) as excinfo:
        client.start()

    mensagem = str(excinfo.value)
    assert "chave de host da sessão mudou" in mensagem
    assert "possível MITM" in mensagem
    assert "byom down" in mensagem
    # Não insiste: uma chave trocada não melhora com retry.
    assert len(fake_ssh.master_calls()) == 1


def test_down_remove_o_known_hosts_da_sessao(cfg):
    client = build(cfg)
    client.known_hosts.parent.mkdir(parents=True, exist_ok=True)
    client.known_hosts.write_text("byom-byom-x ssh-ed25519 AAAA\n", encoding="utf-8")
    assert client.known_hosts.exists()

    remote.forget_session_host_key("byom-x")
    assert not client.known_hosts.exists()
    # Idempotente e sem escapar do config dir.
    remote.forget_session_host_key("byom-x")
    remote.forget_session_host_key("../../etc/passwd")


def test_tunel_tem_socket_de_controle_proprio(cfg):
    """`byom up` para o master dele; o túnel não pode usar o mesmo socket.

    Com um socket compartilhado, o `ssh -O exit` do fim do `up` derrubava o
    master que o daemon tinha acabado de abrir, e a API ficava indisponível
    por alguns segundos depois de "Worker ready".
    """
    from byom import tunnel

    supervisor = tunnel.TunnelSupervisor(session="byom-x", endpoint="endpoint", cfg=cfg)
    comando = supervisor.remote.master_command([(4101, 8001)])
    socket_do_tunel = Path(comando[comando.index("-S") + 1])

    assert socket_do_tunel == remote.tunnel_socket_path("byom-x")
    assert socket_do_tunel != remote.socket_path("byom-x")
    assert socket_do_tunel != build(cfg).socket
    # O master do `up` continua no socket curto de sempre.
    assert build(cfg).socket.name == "cm-byom-x.sock"


# -- streaming com on_line (eco do bootstrap sem tocar o protocolo) ----------
class FakePopenStream:
    """`Popen` fake whose `stdout.readline` is controlled by the test.

    `stalled=True` simulates the silent channel that holds the output open:
    the reader blocks until `kill()` releases it, which is how the deadline
    has to behave without a real process.
    """

    def __init__(self, lines, *, returncode: int = 0, stalled: bool = False) -> None:
        self._lines = list(lines)
        self._stalled = stalled
        self._solto = threading.Event()
        self.stdout = self
        self.returncode = returncode
        self.killed = False
        self.waited = False

    def readline(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        if self._stalled:
            self._solto.wait()
        return ""

    def kill(self) -> None:
        self.killed = True
        self._solto.set()

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        return self.returncode


def _patch_popen(monkeypatch, proc: FakePopenStream) -> list[dict]:
    chamadas: list[dict] = []

    def factory(command, **kwargs):
        chamadas.append({"command": command, "kwargs": kwargs})
        return proc

    monkeypatch.setattr(remote.subprocess, "Popen", factory)
    return chamadas


def test_on_line_recebe_cada_linha_na_ordem_e_o_output_igual_ao_capture(cfg, fake_ssh, monkeypatch):
    """Streaming gives the same `RemoteResult` as `capture_output` for one stream."""
    client = live(cfg, fake_ssh)
    proc = FakePopenStream(["a\n", "b\n", "c\n"], returncode=0)
    chamadas = _patch_popen(monkeypatch, proc)
    vistos: list[str] = []

    resultado = client.run("bash bootstrap", on_line=vistos.append)

    assert vistos == ["a", "b", "c"]
    assert resultado.output == "a\nb\nc\n"
    assert resultado.returncode == 0

    fake_ssh.run_stdout = b"a\nb\nc\n"
    sem_stream = client.run("bash bootstrap")
    assert resultado.output == sem_stream.output
    assert resultado.returncode == sem_stream.returncode

    # O comando é o mesmo do caminho de captura; só a leitura local muda.
    assert chamadas[0]["command"] == client.client_command("bash bootstrap")
    assert chamadas[0]["kwargs"]["stdin"] is subprocess.DEVNULL
    assert chamadas[0]["kwargs"]["stderr"] is subprocess.STDOUT
    assert chamadas[0]["kwargs"]["text"] is True


def test_on_line_falha_check_produz_a_mensagem_identica_ao_capture(cfg, fake_ssh, monkeypatch):
    """A exceção de falha (check + tail) não muda entre os dois caminhos."""
    client = live(cfg, fake_ssh)
    proc = FakePopenStream(["boom\n"], returncode=2)
    _patch_popen(monkeypatch, proc)

    with pytest.raises(remote.RemoteError) as streamed:
        client.run("exit 2", on_line=lambda _linha: None)

    fake_ssh.run_returncode = 2
    fake_ssh.run_stderr = b"boom\n"
    with pytest.raises(remote.RemoteError) as captured:
        client.run("exit 2")

    assert str(streamed.value) == str(captured.value)
    assert "exit code 2" in str(streamed.value)


def test_timeout_no_streaming_repete_a_mensagem_atual_e_mata_o_proc(cfg, fake_ssh, monkeypatch):
    """Canal mudo: o deadline vale, o proc é morto e o texto é o mesmo do capture."""
    client = live(cfg, fake_ssh)
    proc = FakePopenStream(["a\n"], stalled=True)
    _patch_popen(monkeypatch, proc)
    vistos: list[str] = []

    with pytest.raises(remote.RemoteError) as excinfo:
        client.run("sleep 999", timeout=0.1, on_line=vistos.append)

    assert str(excinfo.value) == "`sleep 999` timed out on the VM after 0s"
    assert vistos == ["a"]
    assert proc.killed is True
    assert proc.waited is True


def test_sem_on_line_usa_subprocess_run_exatamente_como_antes(cfg, fake_ssh, monkeypatch):
    """Não regressão: `on_line=None` jamais toca no `Popen`."""

    def popen_proibido(*_args, **_kwargs):
        raise AssertionError("sem on_line o caminho de captura não pode virar streaming")

    monkeypatch.setattr(remote.subprocess, "Popen", popen_proibido)
    client = live(cfg, fake_ssh)
    fake_ssh.run_stdout = b"ok\n"

    resultado = client.run("echo ok")

    assert resultado.output == "ok\n"
    assert fake_ssh.client_calls()  # subprocess.run usado


def test_input_bytes_com_on_line_nunca_usa_streaming(cfg, fake_ssh, monkeypatch):
    """Upload não precisa de eco: com `input_bytes` o caminho é o de captura."""

    def popen_proibido(*_args, **_kwargs):
        raise AssertionError("com input_bytes o streaming está proibido")

    monkeypatch.setattr(remote.subprocess, "Popen", popen_proibido)
    client = live(cfg, fake_ssh)

    client.run("cat > /content/x", input_bytes=b"payload", on_line=lambda _linha: None)

    assert fake_ssh.client_calls()[-1]["kwargs"]["input"] == b"payload"
