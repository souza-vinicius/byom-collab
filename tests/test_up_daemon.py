"""Falha do `up` não pode deixar daemon local vivo nem esperar 30 min."""

from __future__ import annotations

import socket
import subprocess
import sys
import time

import pytest
import typer
from typer.testing import CliRunner

from byom import cli, colab, config, remote

runner = CliRunner()
_real_port_free = cli._port_free


class _FakeRemote:
    def __init__(self, session, cfg):
        self.session = session
        self.cfg = cfg

    def start(self, forwards=(), on_progress=None):
        return None

    def stop(self):
        return None

    def gpu_name(self):
        return "Tesla T4"

    def upload(self, *args, **kwargs):
        return None

    def run(self, *args, **kwargs):
        return remote.RemoteResult(returncode=0, output="")


def _install(monkeypatch, config_obj: config.Config | None = None) -> config.Config:
    cfg = config_obj or config.Config()
    monkeypatch.setattr(config, "load_config", lambda: cfg)
    config.save_config(cfg)
    monkeypatch.setattr(cli, "_check_orphans", lambda: None)
    monkeypatch.setattr(cli, "_bootstrap_worker", lambda *a, **k: None)
    monkeypatch.setattr(cli.remote, "Remote", _FakeRemote)
    monkeypatch.setattr(colab, "new", lambda *a, **k: None)
    monkeypatch.setattr(colab, "stop", lambda name: None)
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware="T4", shape="STANDARD", variant="GPU"
        ),
    )
    return cfg


def _children_on_port(port: int) -> subprocess.Popen[bytes]:
    """Processo local que segura a porta do proxy, como um daemon órfão."""
    script = (
        "import socket, time\n"
        "sock = socket.socket()\n"
        "sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
        f"sock.bind(('127.0.0.1', {port}))\n"
        "sock.listen(1)\n"
        "time.sleep(60)\n"
    )
    return subprocess.Popen([sys.executable, "-c", script])


def _wait_port_taken(port: int, timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not cli._port_free(port):
            return
        time.sleep(0.02)
    raise AssertionError(f"porta {port} não foi ocupada a tempo")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_porta_do_proxy_ocupada_aborta_antes_de_alocar():
    porta = _free_port()
    porta_tunel = _free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", porta))
        sock.listen(1)
        alocou: list[str] = []

        def allocate(*args, **kwargs):
            alocou.append("sim")

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(cli, "_port_free", _real_port_free)
            patch.setattr(colab, "new", allocate)
            patch.setattr(
                config,
                "load_config",
                lambda: config.Config(proxy_port=porta, tunnel_port=porta_tunel),
            )
            resultado = runner.invoke(cli.app, ["up"])

    assert resultado.exit_code == 1
    assert f"a porta {porta} do proxy já está em uso" in resultado.output
    assert alocou == []


def test_falha_em_wait_ready_encerra_o_daemon_e_libera_a_porta(monkeypatch):
    porta = _free_port()
    filho = _children_on_port(porta)
    try:
        monkeypatch.setattr(cli, "_port_free", _real_port_free)
        _wait_port_taken(porta)
        _install(monkeypatch, config.Config(proxy_port=porta))
        monkeypatch.setattr(cli, "TERMINATE_GRACE_S", 0.5)
        # O objetivo aqui é o teardown: o filho já ocupa a porta (como um daemon
        # órfão), então a checagem prévia não se aplica a este cenário.
        monkeypatch.setattr(cli, "_check_proxy_port", lambda cfg: None)
        monkeypatch.setattr(cli, "_start_daemon", lambda: filho.pid)
        monkeypatch.setattr(cli, "_pid_is_byom", lambda *a, **k: filho.poll() is None)
        monkeypatch.setattr(
            cli, "_wait_ready", lambda *a, **k: (_ for _ in ()).throw(
                TimeoutError("worker indisponível: túnel falhou")
            )
        )

        resultado = runner.invoke(cli.app, ["up"])

        assert resultado.exit_code == 1
        assert "Failed" in resultado.output
        filho.wait(timeout=10)
        assert filho.poll() is not None, "o daemon local tem de ser encerrado"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not cli._port_free(porta):
            time.sleep(0.05)
        assert cli._port_free(porta), "a porta do proxy tem de ficar livre"
    finally:
        if filho.poll() is None:
            filho.kill()
            filho.wait(timeout=5)


def test_daemon_que_morre_no_popen_aborta_citando_a_porta(monkeypatch):
    cfg = _install(
        monkeypatch, config.Config(proxy_port=_free_port(), tunnel_port=_free_port())
    )
    monkeypatch.setattr(cli, "DAEMON_CONFIRM_TICKS", 3)
    monkeypatch.setattr(cli, "DAEMON_CONFIRM_INTERVAL_S", 0.01)
    # PID que não existe: o filho "morreu logo após iniciar".
    monkeypatch.setattr(cli, "_start_daemon", lambda: 4_194_303)
    monkeypatch.setattr(cli, "_pid_is_byom", lambda *a, **k: False)

    resultado = runner.invoke(cli.app, ["up"])

    assert resultado.exit_code == 1
    assert "morreu logo após iniciar" in resultado.output
    assert str(cfg.proxy_port) in resultado.output


def test_worker_unavailable_com_gave_up_falha_rapido(monkeypatch):
    cfg = config.Config()
    monkeypatch.setattr(cli, "READY_POLL_S", 0.01)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "session": expected_session,
            "worker": {"state": "unavailable", "error": "No watchdog heartbeat for 90s"},
            "tunnel": {"state": "connected"},
            "watchdog": {"state": "gave_up", "last_error": "watchdog desistiu após 5 reinícios"},
        },
    )

    inicio = time.monotonic()
    with pytest.raises(TimeoutError) as excinfo:
        cli._wait_ready(cfg, 30, expected_session="byom-x")
    decorrido = time.monotonic() - inicio

    assert decorrido < 10
    assert "worker indisponível" in str(excinfo.value)
    assert "watchdog" in str(excinfo.value)


def test_tunel_failed_tambem_falha_rapido(monkeypatch):
    cfg = config.Config()
    monkeypatch.setattr(cli, "READY_POLL_S", 0.01)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "session": expected_session,
            "worker": {"state": "unavailable", "error": "Gateway is inaccessible"},
            "tunnel": {"state": "failed", "last_error": "Tunnel failed to connect: 429"},
        },
    )

    inicio = time.monotonic()
    with pytest.raises(TimeoutError) as excinfo:
        cli._wait_ready(cfg, 30, expected_session="byom-x")

    assert time.monotonic() - inicio < 10
    assert "429" in str(excinfo.value)


def test_status_mudo_por_tres_ciclos_falha_rapido(monkeypatch):
    cfg = config.Config()
    monkeypatch.setattr(cli, "READY_POLL_S", 0.01)
    monkeypatch.setattr(cli, "_daemon_status", lambda cfg, expected_session=None: None)

    inicio = time.monotonic()
    with pytest.raises(TimeoutError) as excinfo:
        cli._wait_ready(cfg, 30, expected_session="byom-x")

    assert time.monotonic() - inicio < 10
    assert "parou de responder" in str(excinfo.value)


def test_daemon_morto_durante_a_espera_falha_rapido(monkeypatch):
    cfg = config.Config()
    monkeypatch.setattr(cli, "READY_POLL_S", 0.01)
    monkeypatch.setattr(cli, "_pid_is_byom", lambda *a, **k: False)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "session": expected_session,
            "worker": {"state": "initializing"},
            "tunnel": {},
        },
    )
    state = config.State(
        session="byom-x", endpoint="", nonce="n" * 32, created_at="t", daemon_pid=4_242
    )

    with pytest.raises(TimeoutError) as excinfo:
        cli._wait_ready(cfg, 30, expected_session="byom-x", state=state)

    assert "não existe mais" in str(excinfo.value)


def test_port_free_detecta_porta_em_uso(monkeypatch):
    monkeypatch.setattr(cli, "_port_free", _real_port_free)
    porta = _free_port()
    assert cli._port_free(porta) is True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", porta))
        sock.listen(1)
        assert cli._port_free(porta) is False


# -- self-heal da porta do túnel --------------------------------------------
def test_check_proxy_port_reap_mestre_orfao_e_prosegue(monkeypatch):
    """Porta presa por mestre órfão do byom: varre, dá folga e deixa o `up` continuar.

    O mestre detached de um `up` interrompido segura a 4001 mesmo depois de o
    socket sumir; `_check_proxy_port` tem de chamá-lo pelo nome (config dir +
    forward da porta do túnel) antes de recusar.
    """
    cfg = config.Config(proxy_port=49310, tunnel_port=49311)
    chamadas: list[tuple[list, object]] = []

    def fake_reap(forwards, config_dir):
        chamadas.append((list(forwards), config_dir))
        return 1

    vistos: list[int] = []

    def port_free(port: int) -> bool:
        if port == cfg.tunnel_port and not vistos:
            vistos.append(port)
            return False
        return True

    monkeypatch.setattr(cli.remote, "reap_tunnel_masters", fake_reap)
    monkeypatch.setattr(cli, "_port_free", port_free)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: None)

    cli._check_proxy_port(cfg)  # não pode _die

    assert chamadas == [([(cfg.tunnel_port, cfg.gateway_port)], config.config_dir())]


def test_check_proxy_port_recusa_mesmo_depois_do_reap_e_diz_quantos_morreram(monkeypatch, capsys):
    """Porta ocupada por processo alheio ao byom: mensagem original + contagem."""
    cfg = config.Config(proxy_port=49320, tunnel_port=49321)
    monkeypatch.setattr(cli.remote, "reap_tunnel_masters", lambda forwards, config_dir: 2)
    monkeypatch.setattr(cli, "_port_free", lambda port: port != cfg.tunnel_port)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: None)

    with pytest.raises(typer.Exit):
        cli._check_proxy_port(cfg)

    saida = capsys.readouterr().err
    assert f"a porta {cfg.tunnel_port} do túnel já está em uso por outro processo" in saida
    assert "2 mestre(s) de túnel órfão(s) do byom foram encerrados" in saida


# -- ordem do teardown: túnel morre com a VM viva ----------------------------
@pytest.mark.parametrize("tipo", ["interrupt", "failure"])
def test_teardown_do_up_para_o_daemon_antes_de_matar_a_vm(monkeypatch, tipo):
    """`_terminate_local` antes de `_stop_allocation`: sem VM viva o `-O exit` falha.

    Matar a VM primeiro deixa o master `ssh -M -fN` do daemon órfão, mudo ao
    `-O exit`, LISTEN na porta do túnel por 80-120 s — o próximo `up` recusava
    em `_check_proxy_port` sem `state.json` para limpar.
    """
    falha: BaseException = KeyboardInterrupt() if tipo == "interrupt" else RuntimeError("boom")
    _install(monkeypatch, config.Config(proxy_port=_free_port(), tunnel_port=_free_port()))
    monkeypatch.setattr(cli, "_register_daemon", lambda cfg, state: None)
    ordem: list[str] = []
    monkeypatch.setattr(cli, "_terminate_local", lambda state: ordem.append("terminate_local"))
    monkeypatch.setattr(
        cli,
        "_stop_allocation",
        lambda name, endpoint="": ordem.append("stop_allocation") or True,
    )
    monkeypatch.setattr(
        cli, "_wait_ready", lambda *a, **k: (_ for _ in ()).throw(falha)
    )

    resultado = runner.invoke(cli.app, ["up"])

    # `KeyboardInterrupt` sai com 130 pelo CliRunner; a falha comum com 1.
    assert resultado.exit_code in (1, 130)
    assert ordem == ["terminate_local", "stop_allocation"]


# -- observabilidade: heartbeat, aviso lento e resumo do Ctrl+C -----------------
class _Relogio:
    """Relógio falso: só o `time.sleep` do laço move o tempo."""

    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t


def test_wait_ready_heartbeat_recebe_elapsed_tentativa_e_status(monkeypatch):
    """Cada iteração com payload entrega (elapsed, tentativa, status) ao callback.

    `READY_POLL_S=0` (sem dormir) e relógio controlado: os valores literais
    congelam o contrato do heartbeat sem depender do tempo real.
    """
    relogio = _Relogio()
    monkeypatch.setattr(cli.time, "monotonic", relogio.monotonic)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: setattr(relogio, "t", relogio.t + 3.0))
    monkeypatch.setattr(cli, "READY_POLL_S", 0)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg_, expected_session=None: {"worker": {"state": "initializing"}},
    )
    chamadas: list[tuple] = []

    with pytest.raises(TimeoutError):
        cli._wait_ready(
            config.Config(),
            9.0,
            expected_session="byom-x",
            on_heartbeat=lambda *args: chamadas.append(args),
        )

    assert chamadas == [
        (0.0, 1, "initializing: waiting"),
        (3.0, 2, "initializing: waiting"),
        (6.0, 3, "initializing: waiting"),
    ]


def test_wait_ready_on_slow_cruza_180s_uma_vez_e_repete_a_cada_300(monkeypatch):
    """O aviso lento dispara ao cruzar 180 s e só volta a marcar em 480 s."""
    relogio = _Relogio()
    monkeypatch.setattr(cli.time, "monotonic", relogio.monotonic)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: setattr(relogio, "t", relogio.t + 100.0))
    monkeypatch.setattr(cli, "READY_POLL_S", 0)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg_, expected_session=None: {"worker": {"state": "initializing"}},
    )
    lentos: list[tuple] = []

    with pytest.raises(TimeoutError):
        cli._wait_ready(
            config.Config(),
            350.0,
            expected_session="byom-x",
            on_slow=lambda *args: lentos.append(args),
        )

    assert lentos == [(200.0, "initializing: waiting")]


def test_up_interrompido_no_wait_ready_informa_etapa_tempo_e_tail_do_tee(monkeypatch):
    """Ctrl+C em `[5/5]`: etapa + tempo + cauda do tee, cleanup na ordem atual."""
    _install(monkeypatch, config.Config(proxy_port=_free_port(), tunnel_port=_free_port()))
    monkeypatch.setattr(cli, "_register_daemon", lambda cfg_, state: None)
    ordem: list[str] = []
    monkeypatch.setattr(cli, "_terminate_local", lambda state: ordem.append("terminate_local"))
    monkeypatch.setattr(
        cli,
        "_stop_allocation",
        lambda name, endpoint="": ordem.append("stop_allocation") or True,
    )
    monkeypatch.setattr(
        cli, "_wait_ready", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
    )

    resultado = runner.invoke(cli.app, ["up"])

    assert resultado.exit_code in (1, 130)
    # A ordem de teardown existente não mudou: o acréscimo é texto depois do
    # "Interrupted..." e antes de qualquer cleanup.
    assert ordem == ["terminate_local", "stop_allocation"]
    saida = resultado.output
    assert "Etapa atual: 5/5" in saida
    assert "tempo decorrido" in saida
    # Cauda do tee: a linha original de [4/5] + a repetição lida do arquivo.
    assert saida.count("[4/5]") >= 2
    tee = config.config_dir() / "logs" / "last-up.log"
    assert tee.exists()
    assert "[5/5]" in tee.read_text(encoding="utf-8")
