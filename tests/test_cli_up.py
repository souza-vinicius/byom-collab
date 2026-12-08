from __future__ import annotations

import os
from pathlib import Path

from typer.testing import CliRunner

from byom import cli, config, dsh, harness_state, opencode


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

    def down(_cfg, *, quiet=False):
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

    monkeypatch.setattr(cli, "_down", down)
    monkeypatch.setattr(cli.colab, "unregistered_sessions", unregistered_sessions)
    monkeypatch.setattr(opencode, "sync_config", sync)
    monkeypatch.setattr(cli.colab, "new", allocate)
    monkeypatch.setattr(cli.remote, "Remote", FakeRemote)

    result = CliRunner().invoke(cli.app, ["up", "--force"])

    assert result.exit_code == 1
    # O `up` não configura harness: `sync` não pode aparecer em nenhum ponto.
    assert events == ["down", "orphans", "remote", "allocate", "remote-stop"]


def test_up_forne_jsonc_com_comentarios_nao_bloqueia_a_alocacao(tmp_path: Path, monkeypatch):
    """Regressão do bug do operador: `byom up` falhava em [2/5] com `opencode.jsonc`.

    Máquinas cujo OpenCode global é JSONC (comentários) recebiam
    "Could not configure OpenCode before allocating the GPU" e nenhuma GPU era
    alocada. O `up` não toca mais em OpenCode/dsh nem em harness_state: o
    arquivo precisa sair byte-idêntico e os módulos de sync não podem ser
    chamados.
    """
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    monkeypatch.delenv("OPENCODE_CONFIG", raising=False)
    monkeypatch.delenv("OPENCODE_CONFIG_CONTENT", raising=False)
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-256k")
    config.save_config(cfg)

    # O autouse `isolated_home` muda HOME para um diretório vazio sem
    # XDG_CONFIG_HOME: é exatamente o caminho que opencode.config_path() resolve.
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
    monkeypatch.setattr(cli, "_check_orphans", lambda: None)
    monkeypatch.setattr(cli.colab, "new", lambda name, *a, **k: None)
    monkeypatch.setattr(
        cli.colab,
        "status_line",
        lambda name: cli.colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware="A100", shape="HIGH_MEM", variant="GPU"
        ),
    )
    monkeypatch.setattr(cli, "_bootstrap_worker", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_register_daemon", lambda *a, **k: None)
    monkeypatch.setattr(
        cli, "_wait_ready", lambda *a, **k: {"worker": {"state": "ready"}}
    )
    monkeypatch.setattr(cli.remote, "Remote", _FakeRemote)

    result = CliRunner().invoke(cli.app, ["up"])

    assert result.exit_code == 0, result.output
    assert "Worker ready" in result.output
    assert "Could not configure OpenCode" not in result.output
    assert jsonc.read_bytes() == original.encode("utf-8")
    # O up também não cria o registro que o `down` restauraria.
    assert not harness_state.state_path().exists()


def test_up_force_aborts_if_shutdown_cannot_be_confirmed(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    _save_active_state()
    allocated = False

    def fail_down(_cfg, *, quiet=False):
        return False

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(cli, "_down", fail_down)
    monkeypatch.setattr(cli.colab, "new", allocate)

    result = CliRunner().invoke(cli.app, ["up", "--force"])

    assert result.exit_code == 1
    assert "no new session was created" in result.output
    assert allocated is False


def test_up_force_aborts_if_orphan_assignment_remains(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    _save_active_state()
    allocated = False

    def down(_cfg, *, quiet=False):
        config.clear_state()
        return True

    def unregistered_sessions(known=None):
        return [
            cli.colab.SessionLine(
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

    monkeypatch.setattr(cli, "_down", down)
    monkeypatch.setattr(cli.colab, "unregistered_sessions", unregistered_sessions)
    monkeypatch.setattr(cli.colab, "new", allocate)

    result = CliRunner().invoke(cli.app, ["up", "--force"])

    assert result.exit_code == 1
    assert "orphan-endpoint" in result.output
    assert allocated is False


def test_up_without_force_still_refuses_registered_session(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    _save_active_state()
    down_called = False

    def down(_cfg, *, quiet=False):
        nonlocal down_called
        down_called = True
        return True

    monkeypatch.setattr(cli, "_down", down)
    result = CliRunner().invoke(cli.app, ["up"])

    assert result.exit_code == 1
    assert "Session 'byom-old' is already registered" in result.output
    assert down_called is False


def test_up_aborta_com_estado_corrompido_sem_alocar(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    path = config.state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{invalido", encoding="utf-8")
    allocated = False

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(cli.colab, "new", allocate)

    result = CliRunner().invoke(cli.app, ["up"])
    output = result.output + (getattr(result, "stderr", "") or "")

    assert result.exit_code == 1
    assert "cannot be read or parsed" in output
    assert allocated is False


def test_up_sem_force_bloqueia_orfao_antes_de_alocar(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    orphan = cli.colab.SessionLine(
        name=None,
        endpoint="orphan-endpoint",
        hardware="L4",
        shape="",
        variant="",
    )
    monkeypatch.setattr(cli.colab, "unregistered_sessions", lambda known=None: [orphan])
    allocated = False

    def allocate(*args, **kwargs):
        nonlocal allocated
        allocated = True

    monkeypatch.setattr(cli.colab, "new", allocate)

    result = CliRunner().invoke(cli.app, ["up"])

    assert result.exit_code == 1
    assert "orphan-endpoint" in result.output
    assert allocated is False


def test_start_daemon_entrega_pid_ao_filho_antes_do_exec(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    captured = {}

    class FakeProc:
        pid = 9999

    def fake_popen(command, **kwargs):
        captured.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(cli.subprocess, "Popen", fake_popen)

    assert cli._start_daemon() == 9999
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
    """`colab status` só enriquece o endpoint; falhar nele não apaga o registro.

    Com o state.json gravado logo após `colab new`, o teardown consegue encerrar
    a VM pelo nome mesmo quando o CLI de status está quebrado.
    """
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    eventos: list[str] = []
    estado_existia_no_status: list[bool] = []
    paradas: list[str] = []

    def allocate(name, *args, **kwargs):
        eventos.append("new")

    def status_quebrado(name):
        estado_existia_no_status.append(config.state_path().exists())
        raise cli.colab.ColabCliError("timeout no `colab status`")

    def bootstrap(*args, **kwargs):
        eventos.append("bootstrap")
        raise RuntimeError("falha simulada depois da alocação")

    monkeypatch.setattr(cli, "_check_orphans", lambda: None)
    monkeypatch.setattr(cli.colab, "new", allocate)
    monkeypatch.setattr(cli.colab, "status_line", status_quebrado)
    monkeypatch.setattr(cli.colab, "stop", lambda name: paradas.append(name))
    # O Colab não confirma a liberação: o registro local precisa sobreviver.
    monkeypatch.setattr(cli.colab, "is_allocated", lambda name, endpoint="": True)
    monkeypatch.setattr(cli, "_bootstrap_worker", bootstrap)
    monkeypatch.setattr(cli.remote, "Remote", _FakeRemote)

    resultado = CliRunner().invoke(cli.app, ["up"])

    assert resultado.exit_code == 1
    assert estado_existia_no_status == [True]
    assert paradas and paradas[0].startswith("byom-")
    estado = config.load_state()
    assert estado is not None
    assert estado.session == paradas[0]
    assert estado.endpoint == ""


def test_up_encerra_pela_sessao_quando_interrompido(tmp_path, monkeypatch):
    """Ctrl+C durante o bootstrap não pode deixar a VM alocada."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    paradas: list[str] = []

    def bootstrap(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_check_orphans", lambda: None)
    monkeypatch.setattr(cli.colab, "new", lambda name, *a, **k: None)
    monkeypatch.setattr(
        cli.colab,
        "status_line",
        lambda name: cli.colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware="L4", shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(cli.colab, "stop", lambda name: paradas.append(name))
    monkeypatch.setattr(cli.colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(cli, "_bootstrap_worker", bootstrap)
    monkeypatch.setattr(cli.remote, "Remote", _FakeRemote)

    resultado = CliRunner().invoke(cli.app, ["up"])

    # O CliRunner converte Ctrl+C em saída != 0; o essencial é a VM encerrada.
    assert resultado.exit_code != 0
    assert len(paradas) == 1
    assert paradas[0].startswith("byom-")
    assert config.load_state() is None


def test_up_bloqueia_sessao_byom_sem_registro_local(tmp_path, monkeypatch):
    """Uma `byom-*` esquecida no backend bloqueia a próxima alocação."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    orfa = cli.colab.SessionLine(
        name="byom-orfa", endpoint="m-s-orfa", hardware="L4", shape="STANDARD", variant="GPU"
    )
    monkeypatch.setattr(cli.colab, "unregistered_sessions", lambda known=None: [orfa])
    alocou = False

    def allocate(*args, **kwargs):
        nonlocal alocou
        alocou = True

    monkeypatch.setattr(cli.colab, "new", allocate)

    resultado = CliRunner().invoke(cli.app, ["up"])

    assert resultado.exit_code == 1
    assert "byom-orfa" in resultado.output
    assert "m-s-orfa" in resultado.output
    assert "colab stop -s byom-orfa" in resultado.output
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

    monkeypatch.setattr(cli.colab, "unregistered_sessions", unregistered)

    cli._check_orphans()

    assert vistos == [{"byom-atual"}]


def test_up_concorrente_aborta_antes_de_alocar(tmp_path, monkeypatch):
    """Um segundo `up` não pode alocar uma segunda GPU."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    config.save_config(config.Config())
    alocou: list[tuple] = []

    def allocate(*args, **kwargs):
        alocou.append(args)

    monkeypatch.setattr(cli.colab, "new", allocate)

    with config.up_lock():
        resultado = CliRunner().invoke(cli.app, ["up"])
    assert resultado.exit_code != 0
    assert "já existe um up em andamento" in resultado.output
    assert alocou == []


# -- observabilidade do `up`: --verbose, tee last-up, eco e tail de falha ------
BOOTSTRAP_LINHAS = [f"linha-{n:02d}" for n in range(1, 26)]


class _StreamingRemote:
    """`Remote` fake que chama `on_line` como o ramo de streaming faria.

    Registra os kwargs `on_line`/`check` de cada `run` para congelar qual
    caminho foi usado: só `--verbose` liga o eco no bootstrap.sh; o modo
    padrão mantém a captura (`on_line=None`, `check=False` com a réplica de
    exceção na produção). Os demais comandos (upload, `test -f`) seguem o
    caminho de captura.
    """

    def __init__(self, session, cfg, linhas, *, falhar_com: str | None = None):
        self.session = session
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
            return cli.remote.RemoteResult(returncode=0, output="")
        for linha in self.linhas:
            if on_line is not None:
                on_line(linha)
        output = "".join(f"{linha}\n" for linha in self.linhas)
        if self.falhar_com is not None:
            if check:
                raise cli.remote.RemoteError(self.falhar_com)
            return cli.remote.RemoteResult(returncode=7, output=output)
        return cli.remote.RemoteResult(returncode=0, output=output)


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
    monkeypatch.setattr(cli, "_check_orphans", lambda: None)
    monkeypatch.setattr(cli.colab, "new", lambda name, *a, **k: None)
    monkeypatch.setattr(
        cli.colab,
        "status_line",
        lambda name: cli.colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware=cfg.gpu, shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(cli.colab, "stop", lambda name: None)
    monkeypatch.setattr(cli.colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(cli, "_register_daemon", lambda cfg_, state: None)
    criados: list[_StreamingRemote] = []

    def fabrica(session, cfg):
        remoto = _StreamingRemote(session, cfg, linhas, falhar_com=falhar_com)
        criados.append(remoto)
        return remoto

    monkeypatch.setattr(cli.remote, "Remote", fabrica)
    if stub_wait_ready:
        monkeypatch.setattr(
            cli, "_wait_ready", wait_ready or (lambda *a, **k: {"worker": {"state": "ready"}})
        )
    return criados


def test_up_verbose_ecoa_bootstrap_em_tempo_real_e_tee_registra_as_etapas(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    criados = _prepara_up_com_remote(
        monkeypatch, tmp_path, ["linha-01", "linha-02", "linha-03"]
    )

    resultado = CliRunner().invoke(cli.app, ["up", "--verbose"])

    assert resultado.exit_code == 0, resultado.output
    assert "Worker ready" in resultado.output
    # Eco do bootstrap com prefixo de 2 espaços, em tempo real.
    assert "  linha-01" in resultado.output
    assert "  linha-02" in resultado.output
    assert "  linha-03" in resultado.output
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
    criados = _prepara_up_com_remote(
        monkeypatch, tmp_path, ["linha-01", "linha-02", "linha-03"]
    )

    resultado = CliRunner().invoke(cli.app, ["up"])

    assert resultado.exit_code == 0, resultado.output
    # O eco não pode aparecer no modo padrão...
    assert "linha-01" not in resultado.output
    assert "linha-02" not in resultado.output
    # ...mas a única linha final de contexto continua sendo a mesma de hoje.
    assert "  linha-03" in resultado.output
    # O caminho de leitura do bootstrap no modo padrão é o de sempre:
    # `on_line=None` e o timeout original.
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
    """25 linhas no ar → as 18 últimas aparecem prefixadas; a linha 1 fica de fora."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    _prepara_up_com_remote(
        monkeypatch,
        tmp_path,
        BOOTSTRAP_LINHAS,
        falhar_com="Remote command failed (exit code 7): linha-25",
    )

    resultado = CliRunner().invoke(cli.app, ["up"])

    assert resultado.exit_code == 1
    tail = [ln for ln in resultado.output.splitlines() if ln.startswith("  linha-")]
    assert 10 <= len(tail) <= 18
    assert len(tail) == 18
    assert tail[0] == "  linha-08"
    assert tail[-1] == "  linha-25"
    # Nenhuma linha 1 ecoada com prefixo de etapa; ela só pode aparecer dentro
    # da mensagem "Failed:" (tail original do Remote.run, intacto desde sempre).
    assert "  linha-01" not in resultado.output
    # A linha de contexto existente ("Failed:") continua lá, inalterada.
    assert "Failed: Remote command failed (exit code 7)" in resultado.output
    assert "What to do:" in resultado.output


def test_up_modo_padrao_heartbeat_so_no_tee_e_aviso_lento_uma_vez(
    tmp_path: Path, monkeypatch
):
    """Relógio falso atravessa os 180 s: um aviso no stdout, heartbeats só no tee."""
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))

    class Relogio:
        def __init__(self) -> None:
            self.t = 1000.0

        def monotonic(self) -> float:
            return self.t

    relogio = Relogio()
    monkeypatch.setattr(cli.time, "monotonic", relogio.monotonic)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: setattr(relogio, "t", relogio.t + 100.0))

    def status(cfg_, expected_session=None):
        if relogio.t - 1000.0 >= 250.0:
            return {"worker": {"state": "ready"}}
        return {"worker": {"state": "initializing"}}

    monkeypatch.setattr(cli, "_daemon_status", status)
    _prepara_up_com_remote(monkeypatch, tmp_path, [], stub_wait_ready=False)

    resultado = CliRunner().invoke(cli.app, ["up"])

    assert resultado.exit_code == 0, resultado.output
    assert resultado.output.count("demorando mais que o esperado") == 1
    assert "Aguardando há 3 min" in resultado.output
    assert "não interrompendo" in resultado.output
    # Heartbeat não ecoa no modo padrão...
    assert "aguardando API (tentativa" not in resultado.output
    # ...mas ambos os modos registram no tee.
    tee = tmp_path / "byom" / "logs" / "last-up.log"
    conteudo = tee.read_text(encoding="utf-8")
    assert "aguardando API (tentativa" in conteudo
