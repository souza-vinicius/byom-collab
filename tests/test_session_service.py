"""Testes unitários diretos da camada pura `byom.session` (sem Typer/CLI)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from byom import colab, config, harness_state, preflight, remote, session


class _FakeRemote:
    def __init__(self, session: str, cfg: config.Config, *, gpu: str = "NVIDIA L4") -> None:
        self.session = session
        self.cfg = cfg
        self._gpu = gpu
        self.stopped = 0

    def start(self, forwards=(), on_progress=None) -> None:
        return None

    def stop(self) -> None:
        self.stopped += 1

    def gpu_name(self) -> str:
        return self._gpu

    def upload(self, local_path: Path, remote_path: str) -> None:
        return None

    def run(self, command: str, **kwargs) -> remote.RemoteResult:
        return remote.RemoteResult(returncode=0, output="ok\n")


def _install_up_stubs(monkeypatch, *, gpu: str = "NVIDIA L4") -> list[str]:
    stopped: list[str] = []
    monkeypatch.setattr(colab, "unregistered_sessions", lambda known=None: [])
    monkeypatch.setattr(colab, "new", lambda *a, **k: None)
    monkeypatch.setattr(colab, "stop", lambda name: stopped.append(name))
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-test", hardware="L4", shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(
        remote,
        "Remote",
        lambda session, cfg: _FakeRemote(session=session, cfg=cfg, gpu=gpu),
    )
    return stopped


# ---------------------------------------------------------------------------
# init_environment
# ---------------------------------------------------------------------------
def test_init_environment_falha_sem_ssh(monkeypatch):
    monkeypatch.setattr(session.shutil, "which", lambda _name: None)

    with pytest.raises(session.SessionError, match="ssh"):
        session.init_environment()


def test_init_environment_falha_quando_colab_nao_autenticado(monkeypatch):
    monkeypatch.setattr(session.shutil, "which", lambda _name: "/usr/bin/ssh")
    monkeypatch.setattr(colab, "version", lambda: "0.7.5")
    monkeypatch.setattr(
        colab,
        "run",
        lambda args, check=False: SimpleNamespace(
            returncode=1, stdout=b"", stderr=b"Please login / auth required"
        ),
    )

    with pytest.raises(session.SessionError) as excinfo:
        session.init_environment()

    assert "colab sessions" in excinfo.value.action


def test_init_environment_cria_chave_ssh_e_marcador(tmp_path, monkeypatch):
    monkeypatch.setattr(session.shutil, "which", lambda _name: "/usr/bin/ssh")
    monkeypatch.setattr(colab, "version", lambda: "0.7.5")
    monkeypatch.setattr(
        colab,
        "run",
        lambda args, check=False: SimpleNamespace(returncode=0, stdout=b"", stderr=b""),
    )
    cfg = config.Config(ssh_key=str(tmp_path / "keys" / "byom_ed25519"))
    config.save_config(cfg)

    def fake_keygen(cmd, check=True, capture_output=True, text=True):
        key_path = Path(cmd[cmd.index("-f") + 1])
        key_path.write_text("PRIVATE", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(session.subprocess, "run", fake_keygen)
    eventos: list[session.SessionEvent] = []

    res = session.init_environment(emit=eventos.append)

    assert res.colab_version == "0.7.5"
    assert res.ssh_key_created is True
    assert res.ssh_key_path.stat().st_mode & 0o777 == 0o600
    assert (config.byom_home() / session.MARKER_FILENAME).is_file()
    assert res.config_path.is_file()
    assert eventos[-1].kind == "ready"


def test_init_environment_recusa_chave_invalida_e_regenera_com_backup_real(
    tmp_path, monkeypatch
):
    from byom import remote

    monkeypatch.setattr(session.shutil, "which", lambda _name: "/usr/bin/ssh")
    monkeypatch.setattr(colab, "version", lambda: "0.8.1")
    monkeypatch.setattr(
        colab,
        "run",
        lambda args, check=False: SimpleNamespace(returncode=0, stdout=b"", stderr=b""),
    )
    key_dir = tmp_path / "ssh"
    key_dir.mkdir()
    bad_key = key_dir / "byom_ed25519"
    bad_key.write_text("abc", encoding="utf-8")
    bad_key.chmod(0o600)
    bad_pub = key_dir / "byom_ed25519.pub"
    bad_pub.write_text("ssh-ed25519 corrompida", encoding="utf-8")

    cfg = config.Config(ssh_key=str(bad_key))
    config.save_config(cfg)

    # Restaura validação real de `ssh-keygen -y` para este teste.
    monkeypatch.setattr(
        remote,
        "validate_ssh_key",
        lambda p: (
            f"o arquivo {p} não é uma chave privada SSH válida"
            if p.read_text(encoding="utf-8", errors="replace") == "abc"
            else None
        ),
    )

    with pytest.raises(session.SessionError) as excinfo:
        session.init_environment(replace_invalid_ssh_key=False)
    assert "Chave SSH inválida" in excinfo.value.message
    assert "Fazer backup e regenerar" in excinfo.value.action
    assert bad_key.read_text(encoding="utf-8") == "abc"

    res = session.init_environment(replace_invalid_ssh_key=True)
    assert res.ssh_key_created is True
    assert res.ssh_key_backup_path is not None and res.ssh_key_backup_path.is_file()
    assert res.ssh_key_backup_path.read_text(encoding="utf-8") == "abc"
    assert bad_key.stat().st_mode & 0o777 == 0o600
    assert "OPENSSH PRIVATE KEY" in bad_key.read_text(encoding="utf-8")
    assert any(key_dir.glob("byom_ed25519.pub.invalido-*.bak"))


# ---------------------------------------------------------------------------
# configure_profile
# ---------------------------------------------------------------------------
def test_configure_profile_recusa_com_sessao_ativa():
    config.save_state(
        config.State(session="byom-ativa", endpoint="m-s-x", nonce="n" * 32, created_at="t")
    )

    with pytest.raises(session.SessionError, match="byom-ativa"):
        session.configure_profile("qwen3.8-27b-32k")


def test_configure_profile_aplica_e_persiste():
    config.save_config(config.Config())

    res = session.configure_profile("qwen3.8-27b-32k")

    assert res.profile.id == "qwen3.8-27b-32k"
    assert res.cfg.max_model_len == 32768
    assert config.load_config().profile == "qwen3.8-27b-32k"


# ---------------------------------------------------------------------------
# start_session
# ---------------------------------------------------------------------------
def test_start_session_emite_cinco_etapas_e_grava_last_up_log(monkeypatch):
    _install_up_stubs(monkeypatch, gpu="NVIDIA A100-SXM4-40GB")
    monkeypatch.setattr(session, "register_daemon", lambda cfg, state: None)
    monkeypatch.setattr(session, "wait_ready", lambda *a, **k: {"worker": {"state": "ready"}})

    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-32k")
    eventos: list[session.SessionEvent] = []

    state = session.start_session(cfg, emit=eventos.append)

    steps = [ev.step for ev in eventos if ev.kind == "step"]
    assert steps == ["1/5", "2/5", "3/5", "4/5", "5/5"]
    assert eventos[-1].kind == "ready"
    assert eventos[-1].data is not None
    assert eventos[-1].data["session"] == state.session

    log_file = config.config_dir() / "logs" / "last-up.log"
    assert log_file.is_file()
    content = log_file.read_text(encoding="utf-8")
    assert "[1/5]" in content
    assert "Worker ready" in content


def test_start_session_recusa_gpu_divergente_e_desaloca_vm(monkeypatch):
    stopped = _install_up_stubs(monkeypatch, gpu="Tesla T4")
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-32k")  # exige L4

    with pytest.raises(session.SessionError, match="Allocated hardware"):
        session.start_session(cfg)

    assert len(stopped) == 1
    assert config.load_state() is None


def test_start_session_recusa_orfaos_e_preflight(monkeypatch):
    monkeypatch.setattr(
        colab,
        "unregistered_sessions",
        lambda known=None: [
            colab.SessionLine(
                name="byom-old", endpoint="/tun/m/x", hardware="L4", shape="STANDARD", variant="GPU"
            )
        ],
    )
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-32k")

    with pytest.raises(session.SessionError, match=session.ORPHAN_MARKER):
        session.start_session(cfg)

    monkeypatch.setattr(
        preflight,
        "check_profile",
        lambda _p: (_ for _ in ()).throw(preflight.PreflightError("faltou arquivo")),
    )
    with pytest.raises(session.SessionError, match="faltou arquivo"):
        session.start_session(cfg)


def test_start_session_recusa_quando_up_lock_ocupado():
    cfg = config.Config()
    with config.up_lock(), pytest.raises(session.SessionError, match="em andamento"):
        session.start_session(cfg)


def test_start_session_limpa_daemon_e_vm_em_keyboard_interrupt(monkeypatch):
    stopped = _install_up_stubs(monkeypatch, gpu="NVIDIA A100-SXM4-40GB")
    ordem: list[str] = []
    monkeypatch.setattr(session, "register_daemon", lambda cfg, state: None)
    monkeypatch.setattr(
        session, "terminate_local", lambda state, **k: ordem.append("terminate")
    )
    monkeypatch.setattr(
        session,
        "wait_ready",
        lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-32k")

    with pytest.raises(KeyboardInterrupt):
        session.start_session(cfg)

    assert ordem == ["terminate"]
    assert len(stopped) == 1
    assert config.load_state() is None


# ---------------------------------------------------------------------------
# stop_session & get_status
# ---------------------------------------------------------------------------
def test_stop_session_mantem_state_quando_desalocacao_nao_confirmada(monkeypatch):
    cfg = config.Config()
    config.save_state(
        config.State(session="byom-s1", endpoint="m-s-1", nonce="n" * 32, created_at="t")
    )
    monkeypatch.setattr(colab, "stop", lambda name: None)
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": True)
    monkeypatch.setattr(remote.Remote, "stop", lambda self: None)

    eventos: list[session.SessionEvent] = []
    confirmed = session.stop_session(cfg, emit=eventos.append)

    assert confirmed is False
    assert config.load_state() is not None
    assert any("Local state was retained" in e.message for e in eventos)


def test_stop_session_remove_state_e_restaura_harness(tmp_path, monkeypatch):
    opencode_path = tmp_path / "opencode.json"
    opencode_path.write_text('{"model": "byom/qwen"}\n', encoding="utf-8")
    harness_state.save({"opencode": {"path": str(opencode_path), "model": "prev/model"}})

    cfg = config.Config()
    config.save_state(
        config.State(session="byom-s1", endpoint="m-s-1", nonce="n" * 32, created_at="t")
    )
    monkeypatch.setattr(colab, "stop", lambda name: None)
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(remote.Remote, "stop", lambda self: None)

    confirmed = session.stop_session(cfg)

    assert confirmed is True
    assert config.load_state() is None
    assert '"prev/model"' in opencode_path.read_text(encoding="utf-8")


def test_get_status_sem_probe_colab_nao_chama_cli(monkeypatch):
    called: list[str] = []
    monkeypatch.setattr(colab, "orphan_assignments", lambda: called.append("orphans") or [])
    monkeypatch.setattr(colab, "status_line", lambda s: called.append("status") or None)
    monkeypatch.setattr(colab, "usage", lambda: called.append("usage") or "")

    snap = session.get_status(config.Config(), probe_colab=False, probe_usage=False)

    assert snap.state is None
    assert called == []


def test_get_status_com_sessao_ativa(monkeypatch):
    config.save_state(
        config.State(session="byom-s1", endpoint="m-s-1", nonce="n" * 32, created_at="t")
    )
    monkeypatch.setattr(colab, "orphan_assignments", lambda: [])
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda s: colab.SessionLine(
            name=s, endpoint="m-s-1", hardware="L4", shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(colab, "usage", lambda: "10 compute units")
    monkeypatch.setattr(
        session,
        "daemon_status",
        lambda cfg, expected_session=None: {"worker": {"state": "ready"}, "tunnel": {}},
    )

    snap = session.get_status(config.Config())

    assert snap.colab_state == "active"
    assert snap.colab_hardware == "L4"
    assert snap.daemon == {"worker": {"state": "ready"}, "tunnel": {}}
    assert snap.usage == "10 compute units"


# ---------------------------------------------------------------------------
# Safe managed-home uninstall
# ---------------------------------------------------------------------------
def test_uninstall_recusa_sem_marcador_e_caminhos_inseguros(tmp_path, monkeypatch):
    target_dir = tmp_path / "unmanaged"
    target_dir.mkdir()
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(target_dir))

    with pytest.raises(session.SessionError, match=session.MARKER_FILENAME):
        session.inspect_uninstall_target()

    link = tmp_path / "link-home"
    link.symlink_to(target_dir)
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(link))
    with pytest.raises(session.SessionError, match="symlink"):
        session.inspect_uninstall_target()

    with pytest.raises(session.SessionError, match="raiz"):
        session.validate_safe_byom_dir(Path("/"))

    with pytest.raises(session.SessionError, match="home"):
        session.validate_safe_byom_dir(Path.home())

    with pytest.raises(session.SessionError, match="relativo"):
        session.validate_safe_byom_dir(Path("relativo"))


def test_uninstall_remove_diretorio_gerenciado():
    home = session.ensure_managed_home()
    (home / "config.toml").write_text("gpu = 'L4'\n", encoding="utf-8")

    target = session.inspect_uninstall_target()
    assert target.home == home
    session.execute_uninstall(target)

    assert not home.exists()
