"""Tests for the shutdown and status service flow, with a fake Colab CLI."""

from __future__ import annotations

import json
import signal
import tarfile

import pytest

from byom import colab, config, remote, session


class FakeRemote:
    """Replaces the multiplexed SSH connection without touching the network."""

    def __init__(self, *, session: str, cfg: config.Config, **kwargs) -> None:
        self.session = session
        self.cfg = cfg
        self.started = False
        self.stopped = False
        self.hardware = "NVIDIA L4"
        self.bootstrap_error: Exception | None = None
        self.uploaded: list[tuple[str, str]] = []
        self.commands: list[str] = []

    def start(self, *, forwards=()) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def gpu_name(self) -> str:
        return self.hardware

    def upload(self, local_path, remote_path: str) -> None:
        self.uploaded.append((str(local_path), remote_path))

    def run(self, command: str, **kwargs):
        self.commands.append(command)
        if self.bootstrap_error is not None:
            raise self.bootstrap_error
        return remote.RemoteResult(returncode=0, output="bootstrap ok\n")


def install_remote(monkeypatch, fake: FakeRemote) -> FakeRemote:
    monkeypatch.setattr(remote, "Remote", lambda **kwargs: fake)
    return fake


class FakeColab:
    """Replaces `byom.colab` without touching the real Colab."""

    def __init__(self, *, allocated_after_stop: bool = False, stop_fails: bool = False) -> None:
        self.allocated_after_stop = allocated_after_stop
        self.stop_fails = stop_fails
        self.stopped: list[str] = []
        self.sessions_calls = 0

    def stop(self, name: str) -> None:
        self.stopped.append(name)
        if self.stop_fails:
            raise colab.ColabCliError("simulated stop failure")

    def is_allocated(self, name: str, endpoint: str = "") -> bool:
        self.sessions_calls += 1
        return self.allocated_after_stop

    def find_by_name(self, name: str):
        return None

    def find_by_endpoint(self, endpoint: str):
        return None

    def status_line(self, name: str):
        return None

    def orphan_assignments(self):
        return []

    def unregistered_sessions(self, known=None):
        return []

    def usage(self) -> str:
        return "CCUs: 200"


def install_fake(monkeypatch, fake: FakeColab) -> None:
    for attribute in (
        "stop",
        "is_allocated",
        "find_by_name",
        "find_by_endpoint",
        "status_line",
        "orphan_assignments",
        "unregistered_sessions",
        "usage",
    ):
        monkeypatch.setattr(colab, attribute, getattr(fake, attribute))


def save_state() -> config.State:
    state = config.State(
        session="byom-abcdef12",
        endpoint="/tun/m/abc",
        nonce="nonce",
        created_at="2026-11-09T18:00:00+00:00",
        daemon_pid=None,
        watchdog_pid=None,
    )
    config.save_state(state)
    return state


def test_down_without_session_succeeds(monkeypatch):
    install_fake(monkeypatch, FakeColab())
    eventos: list[session.SessionEvent] = []
    confirmed = session.stop_session(config.Config(), emit=eventos.append)
    assert confirmed is True
    assert any("No active session" in e.message for e in eventos)


def test_down_confirms_and_clears_state(monkeypatch):
    fake = FakeColab(allocated_after_stop=False)
    install_fake(monkeypatch, fake)
    save_state()
    eventos: list[session.SessionEvent] = []

    confirmed = session.stop_session(config.Config(), emit=eventos.append)

    assert confirmed is True
    assert fake.stopped == ["byom-abcdef12"]
    assert any("Stopped" in e.message for e in eventos)
    assert config.load_state() is None


def test_down_without_confirmation_keeps_state(monkeypatch):
    fake = FakeColab(allocated_after_stop=True)
    install_fake(monkeypatch, fake)
    save_state()
    eventos: list[session.SessionEvent] = []

    confirmed = session.stop_session(config.Config(), emit=eventos.append)

    output = "\n".join(e.message for e in eventos)
    assert confirmed is False
    assert "Unknown" in output
    assert "compute units" in output
    assert config.load_state() is not None


def test_down_with_stop_failure_still_verifies(monkeypatch):
    fake = FakeColab(allocated_after_stop=False, stop_fails=True)
    install_fake(monkeypatch, fake)
    save_state()
    eventos: list[session.SessionEvent] = []

    confirmed = session.stop_session(config.Config(), emit=eventos.append)

    assert confirmed is True
    assert any("Warning" in e.message for e in eventos)
    assert config.load_state() is None


def test_repeated_down_is_safe(monkeypatch):
    install_fake(monkeypatch, FakeColab())
    assert session.stop_session(config.Config()) is True
    assert session.stop_session(config.Config()) is True


def test_up_refuses_registered_session(monkeypatch):
    install_fake(monkeypatch, FakeColab())
    save_state()

    with pytest.raises(session.SessionError, match="is already registered"):
        session.start_session(config.Config())


def test_up_stops_session_on_hardware_mismatch(monkeypatch):
    fake = FakeColab(allocated_after_stop=False)
    install_fake(monkeypatch, fake)
    monkeypatch.setattr(colab, "new", lambda name, gpu="": None)
    client = install_remote(monkeypatch, FakeRemote(session="s", cfg=config.Config()))
    client.hardware = "Tesla T4"

    with pytest.raises(session.SessionError, match="Allocated hardware"):
        session.start_session(config.Config())

    assert fake.stopped
    assert client.stopped


def test_up_stops_session_when_bootstrap_fails(monkeypatch):
    fake = FakeColab(allocated_after_stop=False)
    install_fake(monkeypatch, fake)
    monkeypatch.setattr(colab, "new", lambda name, gpu="": None)
    client = install_remote(monkeypatch, FakeRemote(session="s", cfg=config.Config()))
    client.bootstrap_error = remote.RemoteError("remote command failed")
    eventos: list[session.SessionEvent] = []

    with pytest.raises(session.SessionError):
        session.start_session(config.Config(), emit=eventos.append)

    assert any("Failed" in e.message for e in eventos)
    assert fake.stopped
    assert client.stopped


def test_up_uses_ssh_to_upload_and_run_worker(monkeypatch):
    """The worker does not go through the kernel: `colab exec` may not return."""
    install_fake(monkeypatch, FakeColab())
    monkeypatch.setattr(colab, "new", lambda name, gpu="": None)
    client = install_remote(monkeypatch, FakeRemote(session="s", cfg=config.Config()))
    monkeypatch.setattr(session, "wait_ready", lambda cfg, timeout_s, **kwargs: {})
    monkeypatch.setattr(session, "register_daemon", lambda cfg, state: None)
    monkeypatch.setattr(session, "start_daemon", lambda: 9876)

    session.start_session(config.Config())

    assert client.started
    assert client.uploaded
    assert client.uploaded[0][1] == session.REMOTE_TARBALL
    assert client.commands == [
        f"mkdir -p /content/byom && tar xzf {session.REMOTE_TARBALL} -C /content/byom "
        "&& bash /content/byom/bootstrap.sh"
    ]


def test_hardware_g4_matches_rtx_pro_6000():
    assert session.hardware_matches("G4", "NVIDIA RTX PRO 6000 Blackwell Server Edition")
    assert not session.hardware_matches("G4", "NVIDIA A100-SXM4-80GB")


def test_up_passes_high_mem_to_colab(monkeypatch):
    cfg = config.Config(gpu="A100", gpu_high_mem=True)
    install_fake(monkeypatch, FakeColab())
    captured = {}

    def new(name: str, gpu: str = "", *, high_mem: bool = False) -> None:
        captured.update(name=name, gpu=gpu, high_mem=high_mem)

    monkeypatch.setattr(colab, "new", new)
    client = install_remote(monkeypatch, FakeRemote(session="s", cfg=cfg))
    client.hardware = "NVIDIA A100-SXM4-80GB"
    monkeypatch.setattr(session, "wait_ready", lambda cfg, timeout_s, **kwargs: {})
    monkeypatch.setattr(session, "register_daemon", lambda cfg, state: None)
    monkeypatch.setattr(session, "start_daemon", lambda: 9876)

    session.start_session(cfg)

    assert captured["name"].startswith("byom-")
    assert captured["gpu"] == "A100"
    assert captured["high_mem"] is True


def test_down_stops_the_ssh_connection(monkeypatch):
    install_fake(monkeypatch, FakeColab(allocated_after_stop=False))
    save_state()
    client = install_remote(monkeypatch, FakeRemote(session="s", cfg=config.Config()))

    confirmed = session.stop_session(config.Config())

    assert confirmed is True
    assert client.stopped


def test_status_warns_about_orphan_session(monkeypatch):
    """With no registered session, an orphan must still appear in status."""
    install_fake(monkeypatch, FakeColab())
    orphan = colab.SessionLine(
        name=None,
        endpoint="m-s-usc1c8-35ulubuesk9zn",
        hardware="CPU",
        shape="Standard",
        variant="DEFAULT",
    )
    monkeypatch.setattr(colab, "orphan_assignments", lambda: [orphan])

    snap = session.get_status(config.Config())

    assert snap.state is None
    assert len(snap.orphans) == 1
    assert snap.orphans[0].endpoint == "m-s-usc1c8-35ulubuesk9zn"
    assert "Colab panel" in session.orphan_line(snap.orphans[0])


def test_status_without_orphan_does_not_warn(monkeypatch):
    install_fake(monkeypatch, FakeColab())
    monkeypatch.setattr(colab, "orphan_assignments", list)

    snap = session.get_status(config.Config())

    assert snap.orphans == ()


def test_status_tolerates_orphan_listing_failure(monkeypatch):
    install_fake(monkeypatch, FakeColab())

    def failing():
        raise colab.ColabCliError("no network")

    monkeypatch.setattr(colab, "orphan_assignments", failing)

    snap = session.get_status(config.Config())

    assert snap.state is None
    assert snap.orphans == ()


def test_daemon_status_rejects_another_session(monkeypatch):
    class FakeResponse:
        status_code = 200

        def json(self):
            return {"session": "byom-antiga", "worker": {"state": "ready"}}

    monkeypatch.setattr(session.httpx, "get", lambda *args, **kwargs: FakeResponse())

    payload = session.daemon_status(config.Config(), expected_session="byom-atual")

    assert payload is not None
    assert payload["worker"]["state"] == "unavailable"
    assert payload["worker"]["error"] == "local daemon is serving a different session"


def test_build_worker_tar_includes_session_json(tmp_path):
    cfg = config.Config()
    state = config.State(session="s", endpoint="e", nonce="nonce-x", created_at="t")
    dest = tmp_path / "worker.tar.gz"
    session.build_worker_tar(cfg, state, dest)

    with tarfile.open(dest) as tar:
        names = set(tar.getnames())
        assert "session.json" in names
        assert {"bootstrap.sh", "gateway.py", "watchdog.py"} <= names
        payload = tar.extractfile("session.json")
        assert payload is not None
        data = json.loads(payload.read())
        assert data["nonce"] == "nonce-x"
        assert data["idle_timeout_min"] == cfg.idle_timeout_min
        assert data["max_job_min"] == cfg.max_job_min


def test_build_worker_tar_fails_without_files(tmp_path, monkeypatch):
    monkeypatch.setenv("BYOM_WORKER_DIR", str(tmp_path))
    cfg = config.Config()
    state = config.State(session="s", endpoint="e", nonce="n", created_at="t")
    with pytest.raises(session.SessionError, match="Worker files missing"):
        session.build_worker_tar(cfg, state, tmp_path / "worker.tar.gz")


# ---------------------------------------------------------------------------
# PIDs locais: só matar o processo que o byom registrou
# ---------------------------------------------------------------------------
def _record_signals(monkeypatch) -> list[tuple[int, int]]:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(session.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    return sent


def _local_state(**overrides) -> config.State:
    values = {
        "session": "byom-abcdef12",
        "endpoint": "/tun/m/abc",
        "nonce": "nonce",
        "created_at": "2026-11-09T18:00:00+00:00",
    }
    values.update(overrides)
    return config.State(**values)


def test_pid_reciclado_nao_recebe_sinal(monkeypatch):
    """Depois de um reboot o PID pode ser de outro processo do usuário."""
    sent = _record_signals(monkeypatch)
    monkeypatch.setattr(config, "process_start_ticks", lambda pid: 999)
    state = _local_state(daemon_pid=4242, daemon_start_ticks=555)

    session.terminate_local(state)

    assert sent == []


def test_pid_registrado_recebe_sigterm(monkeypatch):
    sent: list[tuple[int, int]] = []
    alive = {"ticks": 555}

    def kill(pid: int, sig: int) -> None:
        sent.append((pid, sig))
        alive["ticks"] = 0

    monkeypatch.setattr(session.os, "kill", kill)
    monkeypatch.setattr(config, "process_start_ticks", lambda pid: alive["ticks"] or None)
    state = _local_state(daemon_pid=4242, daemon_start_ticks=555)

    session.terminate_local(state)

    assert sent == [(4242, signal.SIGTERM)]


def test_state_legado_com_cmdline_estranho_nao_mata(monkeypatch):
    sent = _record_signals(monkeypatch)
    monkeypatch.setattr(config, "process_start_ticks", lambda pid: 777)
    monkeypatch.setattr(config, "process_cmdline", lambda pid: "python3 outro-projeto.py")
    state = _local_state(daemon_pid=4242)
    eventos: list[session.SessionEvent] = []

    session.terminate_local(state, emit=eventos.append)

    assert sent == []
    saida = "\n".join(e.message for e in eventos)
    assert "no signal sent" in saida
    assert "stale state after a reboot" in saida


def test_state_legado_com_cmdline_do_byom_mata(monkeypatch):
    sent: list[tuple[int, int]] = []
    alive = {"ticks": 777}

    def kill(pid: int, sig: int) -> None:
        sent.append((pid, sig))
        alive["ticks"] = 0

    monkeypatch.setattr(session.os, "kill", kill)
    monkeypatch.setattr(config, "process_start_ticks", lambda pid: alive["ticks"] or None)
    monkeypatch.setattr(config, "process_cmdline", lambda pid: "python3 -m byom _daemon")
    state = _local_state(daemon_pid=4242)

    session.terminate_local(state)

    assert sent == [(4242, signal.SIGTERM)]


def test_sigterm_ignorado_promove_para_sigkill(monkeypatch):
    sent = _record_signals(monkeypatch)
    monkeypatch.setattr(config, "process_start_ticks", lambda pid: 555)
    monkeypatch.setattr(session, "TERMINATE_GRACE_S", 0.01)
    state = _local_state(daemon_pid=4242, daemon_start_ticks=555)

    session.terminate_local(state)

    assert sent == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]


def test_pid_ausente_no_proc_nao_recebe_sinal(monkeypatch):
    sent = _record_signals(monkeypatch)
    monkeypatch.setattr(config, "process_start_ticks", lambda pid: None)
    state = _local_state(watchdog_pid=4242, watchdog_start_ticks=555)

    session.terminate_local(state)

    assert sent == []


def test_up_chega_a_worker_ready_com_o_status_do_daemon(monkeypatch):
    """O `up` continua fechando em "Worker ready" com o probe por header."""
    install_fake(monkeypatch, FakeColab())
    monkeypatch.setattr(colab, "new", lambda name, gpu="": None)
    install_remote(monkeypatch, FakeRemote(session="s", cfg=config.Config()))
    monkeypatch.setattr(session, "start_daemon", lambda: 9876)
    monkeypatch.setattr(session, "pid_is_byom", lambda *args, **kwargs: True)
    respostas = iter(
        [
            {"session": "byom-x", "worker": {"state": "initializing"}, "tunnel": {}},
            {"session": "byom-x", "worker": {"state": "ready"}, "tunnel": {}},
        ]
    )
    monkeypatch.setattr(session, "daemon_status", lambda cfg, **kwargs: next(respostas))
    monkeypatch.setattr(session.time, "sleep", lambda _seconds: None)
    eventos: list[session.SessionEvent] = []

    session.start_session(config.Config(), emit=eventos.append)

    assert any(e.kind == "ready" and "Worker ready" in e.message for e in eventos)
