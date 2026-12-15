from __future__ import annotations

import os
from pathlib import Path

import pytest

from byom import colab, config, dsh, harness_state, opencode, remote, session


def _save_active_state():
    config.save_state(
        config.State(
            session="byom-old",
            endpoint="old-endpoint",
            nonce="old-nonce",
            created_at="now",
        )
    )


def test_up_force_downs_before_new_allocation_e_nao_sincroniza_harness(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-256k")
    config.save_config(cfg)
    _save_active_state()
    events = []

    def down(_cfg, *, quiet=False, emit=None, acquire_lock=True):
        events.append("down")
        config.clear_state()
        return True

    def unregistered_sessions(known=None):
        events.append("orphans")
        return []

    def sync(_cfg, explicit_path=None):
        events.append("sync")
        return opencode.SyncResult(
            path=explicit_path or tmp_path / "opencode.json",
            model="byom/qwen3.8-27b-256k",
            changed=False,
        )

    def allocate(*args, **kwargs):
        events.append("allocate")
        raise RuntimeError("mocked stop before allocation")

    class FakeRemote:
        def __init__(self, **kwargs):
            events.append("remote")

        def stop(self):
            events.append("remote-stop")

    monkeypatch.setattr(session, "stop_session", down)
    monkeypatch.setattr(colab, "unregistered_sessions", unregistered_sessions)
    monkeypatch.setattr(opencode, "sync_config", sync)
    monkeypatch.setattr(colab, "new", allocate)
    monkeypatch.setattr(remote, "Remote", FakeRemote)

    with pytest.raises(session.SessionError, match="mocked stop before allocation"):
        session.start_session(cfg, force=True)

    # O `up` não configura harness: `sync` não pode aparecer em nenhum ponto.
    assert events == ["down", "orphans", "remote", "allocate", "remote-stop"]


def test_up_forne_jsonc_com_comentarios_nao_bloqueia_a_alocacao(tmp_path: Path, monkeypatch):
    """Regressão do bug do operador: `up` falhava em [2/5] com `opencode.jsonc`."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.delenv("OPENCODE_CONFIG_CONTENT", raising=False)
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-256k")
    config.save_config(cfg)

    pasta = Path(opencode.config_path()).parent
    pasta.mkdir(parents=True, exist_ok=True)
    jsonc = pasta / "opencode.jsonc"
    original = (
        '{\n  // comentário do operador\n  "$schema": "https://opencode.ai/config.json",\n'
        '  "model": "antigo/modelo"\n}\n'
    )
    jsonc.write_text(original, encoding="utf-8")
    assert opencode.config_path() == jsonc

    def proibido(*args, **kwargs):  # pragma: no cover - o up não pode chamar isto
        raise AssertionError("o up não deve configurar o harness")

    monkeypatch.setattr(opencode, "sync_config", proibido)
    monkeypatch.setattr(dsh, "sync_config", proibido)
    monkeypatch.setattr(session, "check_orphans", lambda: None)
    monkeypatch.setattr(colab, "new", lambda name, *a, **k: None)
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware="A100", shape="HIGH_MEM", variant="GPU"
        ),
    )
    monkeypatch.setattr(session, "bootstrap_worker", lambda *a, **k: None)
    monkeypatch.setattr(session, "register_daemon", lambda *a, **k: None)
    monkeypatch.setattr(
        session, "wait_ready", lambda *a, **k: {"worker": {"state": "ready"}}
    )
    monkeypatch.setattr(remote, "Remote", _FakeRemote)

    eventos: list[session.SessionEvent] = []
    session.start_session(cfg, emit=eventos.append)

    output = "\n".join(e.message for e in eventos)
    assert "Worker ready" in output
    assert "Could not configure OpenCode" not in output
    assert jsonc.read_bytes() == original.encode("utf-8")
    assert not harness_state.state_path().exists()


def test_up_force_aborts_if_shutdown_cannot_be_confirmed(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    _save_active_state()
    allocated = False

    def fail_down(_cfg, *, quiet=False, emit=None, acquire_lock=True):
        return False

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(session, "stop_session", fail_down)
    monkeypatch.setattr(colab, "new", allocate)

    with pytest.raises(session.SessionError, match="no new session was created"):
        session.start_session(cfg, force=True)

    assert allocated is False


def test_up_force_aborts_if_orphan_assignment_remains(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    _save_active_state()
    allocated = False

    def down(_cfg, *, quiet=False, emit=None, acquire_lock=True):
        config.clear_state()
        return True

    def unregistered_sessions(known=None):
        return [
            colab.SessionLine(
                name=None,
                endpoint="orphan-endpoint",
                hardware="A100",
                shape="",
                variant="",
            )
        ]

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(session, "stop_session", down)
    monkeypatch.setattr(colab, "unregistered_sessions", unregistered_sessions)
    monkeypatch.setattr(colab, "new", allocate)

    with pytest.raises(session.SessionError, match="orphan-endpoint"):
        session.start_session(cfg, force=True)

    assert allocated is False


def test_up_without_force_still_refuses_registered_session(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    _save_active_state()
    down_called = False

    def down(_cfg, *, quiet=False, emit=None, acquire_lock=True):
        nonlocal down_called
        down_called = True
        return True

    monkeypatch.setattr(session, "stop_session", down)

    with pytest.raises(session.SessionError, match="Session 'byom-old' is already registered"):
        session.start_session(config.Config())

    assert down_called is False


def test_up_aborta_com_estado_corrompido_sem_alocar(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    path = config.state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{invalido", encoding="utf-8")
    allocated = False

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(colab, "new", allocate)

    with pytest.raises(session.SessionError, match="cannot be read or parsed"):
        session.start_session(cfg)

    assert allocated is False


def test_up_sem_force_bloqueia_orfao_antes_de_alocar(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    orphan = colab.SessionLine(
        name=None,
        endpoint="orphan-endpoint",
        hardware="L4",
        shape="",
        variant="",
    )
    monkeypatch.setattr(colab, "unregistered_sessions", lambda known=None: [orphan])
    allocated = False

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(colab, "new", allocate)

    with pytest.raises(session.SessionError, match="orphan-endpoint"):
        session.start_session(cfg)

    assert allocated is False


def test_start_daemon_entrega_pid_ao_filho_antes_do_exec(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    captured = {}

    class FakeProc:
        pid = 9999

    def fake_popen(command, **kwargs):
        captured.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(session.subprocess, "Popen", fake_popen)

    assert session.start_daemon() == 9999
    with monkeypatch.context() as scope:
        scope.setenv("BYOM_DAEMON_EXPECTED_PID", "")
        captured["preexec_fn"]()
        assert os.environ["BYOM_DAEMON_EXPECTED_PID"] == str(os.getpid())


class _FakeRemote:
    """Remote sem SSH: o teste cobre só a contabilidade da alocação."""

    instancias: list[_FakeRemote] = []

    def __init__(self, session, cfg):
        self.session = session
        self.cfg = cfg
        _FakeRemote.instancias.append(self)

    def start(self, forwards=(), on_progress=None):
        return None

    def stop(self):
        return None


def test_up_registra_estado_antes_do_status_e_encerra_pela_sessao(tmp_path, monkeypatch):
    """`colab status` só enriquece o endpoint; falhar nele não apaga o registro."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    eventos: list[str] = []
    estado_existia_no_status: list[bool] = []
    paradas: list[str] = []

    def allocate(name, *args, **kwargs):
        eventos.append("new")

    def status_quebrado(name):
        estado_existia_no_status.append(config.state_path().exists())
        raise colab.ColabCliError("timeout no `colab status`")

    def bootstrap(*args, **kwargs):
        eventos.append("bootstrap")
        raise RuntimeError("falha simulada depois da alocação")

    monkeypatch.setattr(session, "check_orphans", lambda: None)
    monkeypatch.setattr(colab, "new", allocate)
    monkeypatch.setattr(colab, "status_line", status_quebrado)
    monkeypatch.setattr(colab, "stop", lambda name: paradas.append(name))
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": True)
    monkeypatch.setattr(session, "bootstrap_worker", bootstrap)
    monkeypatch.setattr(remote, "Remote", _FakeRemote)

    with pytest.raises(session.SessionError, match="falha simulada"):
        session.start_session(cfg)

    assert estado_existia_no_status == [True]
    assert paradas and paradas[0].startswith("byom-")
    estado = config.load_state()
    assert estado is not None
    assert estado.session == paradas[0]
    assert estado.endpoint == ""


def test_up_encerra_pela_sessao_quando_interrompido(tmp_path, monkeypatch):
    """Ctrl+C durante o bootstrap não pode deixar a VM alocada."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    paradas: list[str] = []

    def bootstrap(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(session, "check_orphans", lambda: None)
    monkeypatch.setattr(colab, "new", lambda name, *a, **k: None)
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware="L4", shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(colab, "stop", lambda name: paradas.append(name))
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(session, "bootstrap_worker", bootstrap)
    monkeypatch.setattr(remote, "Remote", _FakeRemote)

    with pytest.raises(KeyboardInterrupt):
        session.start_session(cfg)

    assert len(paradas) == 1
    assert paradas[0].startswith("byom-")
    assert config.load_state() is None


def test_up_bloqueia_sessao_byom_sem_registro_local(tmp_path, monkeypatch):
    """Uma `byom-*` esquecida no backend bloqueia a próxima alocação."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    orfa = colab.SessionLine(
        name="byom-orfa", endpoint="m-s-orfa", hardware="L4", shape="STANDARD", variant="GPU"
    )
    monkeypatch.setattr(colab, "unregistered_sessions", lambda known=None: [orfa])
    alocou = False

    def allocate(*args, **kwargs):
        nonlocal alocou
        alocou = True

    monkeypatch.setattr(colab, "new", allocate)

    with pytest.raises(session.SessionError) as excinfo:
        session.start_session(cfg)

    msg = str(excinfo.value)
    assert "byom-orfa" in msg
    assert "m-s-orfa" in msg
    assert "colab stop -s byom-orfa" in msg
    assert alocou is False


def test_check_orphans_usa_a_sessao_registrada_como_conhecida(tmp_path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_state(
        config.State(
            session="byom-atual", endpoint="m-s-atual", nonce="n" * 32, created_at="agora"
        )
    )
    vistos: list[set[str]] = []

    def unregistered(known=None):
        vistos.append(set(known or ()))
        return []

    monkeypatch.setattr(colab, "unregistered_sessions", unregistered)

    session.check_orphans()

    assert vistos == [{"byom-atual"}]


def test_up_concorrente_aborta_antes_de_alocar(tmp_path, monkeypatch):
    """Um segundo `up` não pode alocar uma segunda GPU."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    alocou: list[tuple] = []

    def allocate(*args, **kwargs):
        alocou.append(args)

    monkeypatch.setattr(colab, "new", allocate)

    with (
        config.up_lock(),
        pytest.raises(session.SessionError, match="já existe um up em andamento"),
    ):
        session.start_session(cfg)

    assert alocou == []


# -- observabilidade do `up`: verbose, tee last-up, eco e tail de falha ------
BOOTSTRAP_LINHAS = [f"linha-{n:02d}" for n in range(1, 26)]


class _StreamingRemote:
    def __init__(self, session_name, cfg, linhas, *, falhar_com: str | None = None):
        self.session = session_name
        self.cfg = cfg
        self.linhas = list(linhas)
        self.falhar_com = falhar_com
        self.runs: list[dict] = []

    def start(self, forwards=(), on_progress=None):
        return None

    def stop(self):
        return None

    def alive(self) -> bool:
        return True

    def gpu_name(self) -> str:
        return self.cfg.gpu

    def upload(self, *args, **kwargs):
        return None

    def run(self, command, *, timeout=120.0, check=True, on_line=None):
        self.runs.append(
            {"command": command, "timeout": timeout, "on_line": on_line, "check": check}
        )
        if "bootstrap.sh" not in command:
            return remote.RemoteResult(returncode=0, output="")
        for linha in self.linhas:
            if on_line is not None:
                on_line(linha)
        output = "".join(f"{linha}\n" for linha in self.linhas)
        if self.falhar_com is not None:
            if check:
                raise remote.RemoteError(self.falhar_com)
            return remote.RemoteResult(returncode=7, output=output)
        return remote.RemoteResult(returncode=0, output=output)


def _prepara_up_com_remote(
    monkeypatch,
    tmp_path: Path,
    linhas,
    *,
    falhar_com: str | None = None,
    wait_ready=None,
    stub_wait_ready: bool = True,
):
    """Instala os stubs mínimos para o `up` atravessar o bootstrap real."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg = config.Config()
    config.save_config(cfg)
    monkeypatch.setattr(session, "check_orphans", lambda: None)
    monkeypatch.setattr(colab, "new", lambda name, *a, **k: None)
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware=cfg.gpu, shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(colab, "stop", lambda name: None)
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(session, "register_daemon", lambda cfg_, state: None)
    criados: list[_StreamingRemote] = []

    def fabrica(session, cfg):
        remoto = _StreamingRemote(session, cfg, linhas, falhar_com=falhar_com)
        criados.append(remoto)
        return remoto

    monkeypatch.setattr(remote, "Remote", fabrica)
    if stub_wait_ready:
        monkeypatch.setattr(
            session, "wait_ready", wait_ready or (lambda *a, **k: {"worker": {"state": "ready"}})
        )
    return cfg, criados


def test_up_verbose_ecoa_bootstrap_em_tempo_real_e_tee_registra_as_etapas(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg, criados = _prepara_up_com_remote(
        monkeypatch, tmp_path, ["linha-01", "linha-02", "linha-03"]
    )
    eventos: list[session.SessionEvent] = []

    session.start_session(cfg, verbose=True, emit=eventos.append)

    output = "\n".join(e.message for e in eventos)
    assert "Worker ready" in output
    assert "  linha-01" in output
    assert "  linha-02" in output
    assert "  linha-03" in output
    assert criados[0].runs[-1]["on_line"] is not None

    tee = tmp_path / "byom" / "logs" / "last-up.log"
    assert tee.exists()
    conteudo = tee.read_text(encoding="utf-8")
    assert "[1/5]" in conteudo
    assert "[5/5]" in conteudo
    assert "linha-01" in conteudo


def test_up_sem_verbose_eco_zero_tee_escrito_e_captura_preservada(
    tmp_path: Path, monkeypatch
):
    """Padrão: nenhum eco extra, o tee é gravado e o bootstrap usa o caminho de captura."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg, criados = _prepara_up_com_remote(
        monkeypatch, tmp_path, ["linha-01", "linha-02", "linha-03"]
    )
    eventos: list[session.SessionEvent] = []

    session.start_session(cfg, emit=eventos.append)

    output = "\n".join(e.message for e in eventos)
    assert "linha-01" not in output
    assert "linha-02" not in output
    assert "  linha-03" in output
    bootstrap = [r for r in criados[0].runs if "bootstrap.sh" in r["command"]]
    assert bootstrap[-1]["on_line"] is None
    assert bootstrap[-1]["timeout"] == 3600

    tee = tmp_path / "byom" / "logs" / "last-up.log"
    assert tee.exists()
    assert tee.stat().st_mode & 0o777 == 0o600
    conteudo = tee.read_text(encoding="utf-8")
    assert "[1/5]" in conteudo
    assert "Worker ready" in conteudo
    assert "linha-03" in conteudo


def test_up_falha_do_bootstrap_imprime_as_dezoito_ultimas_linhas(
    tmp_path: Path, monkeypatch
):
    """25 linhas no ar -> as 18 últimas aparecem prefixadas; a linha 1 fica de fora."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    cfg, _ = _prepara_up_com_remote(
        monkeypatch,
        tmp_path,
        BOOTSTRAP_LINHAS,
        falhar_com="Remote command failed (exit code 7): linha-25",
    )
    eventos: list[session.SessionEvent] = []

    with pytest.raises(session.SessionError):
        session.start_session(cfg, emit=eventos.append)

    linhas = [e.message for e in eventos]
    tail = [ln for ln in linhas if ln.startswith("  linha-")]
    assert len(tail) == 18
    assert tail[0] == "  linha-08"
    assert tail[-1] == "  linha-25"
    output = "\n".join(linhas)
    assert "  linha-01" not in output
    assert "Failed: Remote command failed (exit code 7)" in output
    assert "What to do:" in output


def test_up_modo_padrao_heartbeat_e_aviso_lento_uma_vez(
    tmp_path: Path, monkeypatch
):
    """Relógio falso atravessa os 180 s: um aviso lento e heartbeats no tee."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))

    class Relogio:
        def __init__(self) -> None:
            self.t = 1000.0

        def monotonic(self) -> float:
            return self.t

    relogio = Relogio()
    monkeypatch.setattr(session.time, "monotonic", relogio.monotonic)
    monkeypatch.setattr(session.time, "sleep", lambda _s: setattr(relogio, "t", relogio.t + 100.0))

    def status(cfg_, expected_session=None):
        if relogio.t - 1000.0 >= 250.0:
            return {"worker": {"state": "ready"}}
        return {"worker": {"state": "initializing"}}

    monkeypatch.setattr(session, "daemon_status", status)
    cfg, _ = _prepara_up_com_remote(monkeypatch, tmp_path, [], stub_wait_ready=False)
    eventos: list[session.SessionEvent] = []

    session.start_session(cfg, emit=eventos.append)

    slow_events = [e for e in eventos if e.kind == "slow"]
    assert len(slow_events) == 1
    assert "demorando mais que o esperado" in slow_events[0].message
    assert "Aguardando há 3 min" in slow_events[0].message
    assert "não interrompendo" in slow_events[0].message
    assert any(e.kind == "heartbeat" for e in eventos)

    tee = tmp_path / "byom" / "logs" / "last-up.log"
    conteudo = tee.read_text(encoding="utf-8")
    assert "aguardando API (tentativa" in conteudo
