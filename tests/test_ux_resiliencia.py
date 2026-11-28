"""Regressões de resiliência e clareza dos fluxos `init`, `up` e `down`."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import typer
from typer.testing import CliRunner

from byom import cli, colab, config, opencode, remote, tui

runner = CliRunner()


@pytest.mark.parametrize(
    ("requested", "hardware", "esperado"),
    [
        ("l4", "L4", True),
        ("T4", "NVIDIA T4", True),
        ("g4", "RTX PRO 6000", True),
        ("T4", "A100 40GB", False),
        ("", "L4", False),
    ],
)
def test_hardware_matches_ignora_caixa(requested, hardware, esperado):
    assert cli._hardware_matches(requested, hardware) is esperado


def test_porta_do_tunel_ocupada_aborta_antes_de_alocar(monkeypatch, capsys):
    cfg = config.Config(proxy_port=49100, tunnel_port=49101)
    monkeypatch.setattr(cli, "_port_free", lambda port: port != cfg.tunnel_port)

    with pytest.raises(typer.Exit):
        cli._check_proxy_port(cfg)

    saida = capsys.readouterr().err
    assert str(cfg.tunnel_port) in saida
    assert "túnel" in saida


def test_timeout_do_worker_inclui_o_ultimo_motivo(monkeypatch):
    monkeypatch.setattr(cli, "READY_POLL_S", 0)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "worker": {"state": "initializing", "error": "downloading weights"}
        },
    )

    with pytest.raises(TimeoutError, match="downloading weights"):
        cli._wait_ready(config.Config(), 0.01)


def test_wait_ready_mostra_compilacao_de_kernels_durante_o_warmup(monkeypatch, capsys):
    """`warming_up: true` no payload → linha específica, não o `initializing` genérico."""
    monkeypatch.setattr(cli, "READY_POLL_S", 0)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "worker": {"state": "initializing", "warming_up": True, "warmup_error": None}
        },
    )

    with pytest.raises(TimeoutError):
        cli._wait_ready(config.Config(), 0.01)

    saida = capsys.readouterr().out
    assert "compilando kernels CUDA do prompt" in saida
    assert "initializing: waiting" not in saida


def test_wait_ready_mostra_falha_do_warmup_sem_travar(monkeypatch, capsys):
    """`warmup_error` com `warming_up` falso diz que o runtime falhou no aquecimento."""
    monkeypatch.setattr(cli, "READY_POLL_S", 0)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "worker": {"state": "initializing", "warming_up": False, "warmup_error": "HTTP 500"}
        },
    )

    with pytest.raises(TimeoutError):
        cli._wait_ready(config.Config(), 0.01)

    assert "warmup do runtime falhou (HTTP 500)" in capsys.readouterr().out


def test_up_sem_alocacao_devolve_o_harness_configurado(tmp_path, monkeypatch):
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-256k")
    config.save_config(cfg)
    monkeypatch.setattr(cli.colab, "unregistered_sessions", lambda known=None: [])
    monkeypatch.setattr(
        cli.opencode,
        "sync_config",
        lambda cfg, explicit_path=None: opencode.SyncResult(
            path=tmp_path / "opencode.json", model="byom/qwen", changed=True
        ),
    )
    monkeypatch.setattr(
        cli.colab,
        "new",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("GPU quota exceeded")),
    )
    restaurados: list[str] = []
    monkeypatch.setattr(
        cli.harness_state,
        "restore",
        lambda: (restaurados.append("OpenCode") or ["OpenCode"], None),
    )

    result = runner.invoke(cli.app, ["up"])

    assert result.exit_code == 1
    assert "GPU quota exceeded" in result.output
    assert "[1/5]" in result.output
    assert "[3/5]" in result.output
    assert restaurados == ["OpenCode"]


def test_down_sem_confirmacao_devolve_o_harness(monkeypatch):
    config.save_state(
        config.State(
            session="byom-x",
            endpoint="old-endpoint",
            nonce="n" * 32,
            created_at="now",
        )
    )
    monkeypatch.setattr(cli.colab, "stop", lambda name: None)
    monkeypatch.setattr(cli.colab, "is_allocated", lambda name, endpoint="": True)
    monkeypatch.setattr(cli, "_terminate_local", lambda state: None)

    class FakeRemote:
        def __init__(self, **kwargs):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(cli.remote, "Remote", FakeRemote)
    monkeypatch.setattr(cli.harness_state, "restore", lambda: (["dsh"], None))

    result = runner.invoke(cli.app, ["down"])

    assert result.exit_code == 1
    assert "Harness config restored: dsh" in result.output
    assert "Unknown: could not confirm deallocation" in result.output
    assert config.load_state() is not None


def test_init_com_erro_de_colo_diz_o_que_aconteceu_e_como_corrop_dir(monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/ssh")
    monkeypatch.setattr(cli.colab, "version", lambda: "Version: 0.7.5")
    monkeypatch.setattr(
        cli.colab,
        "run",
        lambda args, check=False: SimpleNamespace(
            returncode=1, stdout=b"", stderr=b"Error: GPU quota exceeded"
        ),
    )

    result = runner.invoke(cli.app, ["init"])

    assert result.exit_code == 1
    assert "GPU quota exceeded" in result.output
    assert "What to do:" in result.output


@pytest.mark.parametrize(
    ("exc_cls", "msg", "esperado_acao"),
    [
        (
            colab.ColabBackendUnavailable,
            "Service Unavailable",
            "not a compute-unit balance issue",
        ),
        (
            colab.ColabAllocationRefused,
            "Allocation refused",
            "active session or usage limits",
        ),
        (
            colab.ColabAcceleratorRejected,
            "Backend rejected accelerator",
            "lacks quota or entitlement",
        ),
    ],
)
def test_up_cli_exibe_orientacao_acionavel_em_falhas_do_colab(
    tmp_path, monkeypatch, exc_cls, msg, esperado_acao
):
    cfg = config.Config()
    config.apply_profile(cfg, "qwen3.8-27b-256k")
    config.save_config(cfg)
    monkeypatch.setattr(cli.colab, "unregistered_sessions", lambda known=None: [])
    monkeypatch.setattr(
        cli.opencode,
        "sync_config",
        lambda cfg, explicit_path=None: opencode.SyncResult(
            path=tmp_path / "opencode.json", model="byom/qwen", changed=True
        ),
    )
    monkeypatch.setattr(
        cli.colab,
        "new",
        lambda *args, **kwargs: (_ for _ in ()).throw(exc_cls(msg)),
    )
    restaurados: list[str] = []
    monkeypatch.setattr(
        cli.harness_state,
        "restore",
        lambda: (restaurados.append("OpenCode") or ["OpenCode"], None),
    )

    result = runner.invoke(cli.app, ["up"])

    assert result.exit_code == 1
    assert "Failed:" in result.output
    assert "What to do:" in result.output
    assert esperado_acao in result.output
    assert restaurados == ["OpenCode"]


def test_up_cli_interrompido_informa_limpeza_e_resumo_inclui_webui(monkeypatch):
    cfg = config.Config()
    config.save_config(cfg)

    class FakeRemote:
        def __init__(self, session, cfg):
            self.session = session

        def start(self, forwards=(), on_progress=None):
            return None

        def stop(self):
            return None

        def gpu_name(self):
            return "NVIDIA L4"

        def upload(self, *args, **kwargs):
            return None

        def run(self, *args, **kwargs):
            return remote.RemoteResult(returncode=0, output="ok")

    monkeypatch.setattr(cli, "_sync_external_configs", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_check_orphans", lambda: None)
    monkeypatch.setattr(cli.remote, "Remote", FakeRemote)
    monkeypatch.setattr(colab, "new", lambda *a, **k: None)
    monkeypatch.setattr(
        colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-abc", hardware="L4", shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(cli, "_bootstrap_worker", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_register_daemon", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_wait_ready", lambda *a, **k: {"worker": {"state": "ready"}})

    ok_res = runner.invoke(cli.app, ["up"])
    assert ok_res.exit_code == 0
    assert "Worker ready" in ok_res.output
    assert "WebUI:    http://127.0.0.1:8080 (`byom web`)" in ok_res.output

    config.clear_state()
    paradas: list[str] = []
    monkeypatch.setattr(colab, "stop", lambda name: paradas.append(name))
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": False)
    monkeypatch.setattr(
        cli,
        "_bootstrap_worker",
        lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    int_res = runner.invoke(cli.app, ["up"])
    assert int_res.exit_code != 0
    assert "Interrupted (Ctrl+C): stopping session and cleaning up local processes..." in (
        int_res.output
    )
    assert len(paradas) == 1


def test_cli_help_organiza_paineis_e_exemplos_sem_vazar_markup():
    root_res = runner.invoke(cli.app, ["--help"])
    assert root_res.exit_code == 0
    for painel in (
        "Configuração e Catálogo",
        "Sessão Colab e Ciclo de Vida",
        "Chat e Frontend Web",
    ):
        assert painel in root_res.output
    assert "[bold]" not in root_res.output
    assert "[cyan]" not in root_res.output

    for cmd in (
        "init",
        "profiles",
        "gpus",
        "models",
        "configure",
        "up",
        "status",
        "down",
        "setup",
        "chat",
        "web",
        "uninstall",
    ):
        cmd_res = runner.invoke(cli.app, [cmd, "--help"])
        assert cmd_res.exit_code == 0
        assert "Ex.:" in cmd_res.output
        assert "[bold]" not in cmd_res.output


def test_status_tui_exibe_modelo_api_byom_e_open_webui(monkeypatch):
    cfg = config.Config()
    config.save_config(cfg)
    config.save_state(
        config.State(
            session="byom-tui1",
            endpoint="m-s-tui",
            nonce="n" * 32,
            created_at="2026-11-28T10:00:00+00:00",
        )
    )
    monkeypatch.setattr(cli.colab, "orphan_assignments", lambda: [])
    monkeypatch.setattr(
        cli.colab,
        "status_line",
        lambda name: colab.SessionLine(
            name=name, endpoint="m-s-tui", hardware="L4", shape="STANDARD", variant="GPU"
        ),
    )
    monkeypatch.setattr(cli.colab, "usage", lambda: "")
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda c, expected_session=None: {
            "session": expected_session,
            "worker": {"state": "ready"},
            "tunnel": {"state": "connected", "reconnects": 0, "latency_ms": 15},
        },
    )
    monkeypatch.setattr(tui, "_perguntar_proximo_passo", lambda *a, **k: "menu")

    monkeypatch.setenv("NO_COLOR", "1")
    rec_estreito = tui.criar_console(width=60, height=24, record=True)
    assert rec_estreito.no_color is True
    assert tui._executar_status(rec_estreito, cli, tui.ler_estado_local()) == "menu"

    saida = rec_estreito.export_text(clear=False)
    assert "Modelo ativo" in saida
    assert "API Byom" in saida
    assert "http://127.0.0.1:4000/v1" in saida
    assert "Open WebUI" in saida
    assert "http://127.0.0.1:8080" in saida


def test_stop_allocation_limpa_state_quando_colab_stop_falha_mas_sessao_sumiu(monkeypatch):
    config.save_state(
        config.State(
            session="byom-48aaecf1",
            endpoint="gpu-l4-s-dead",
            nonce="n" * 32,
            created_at="2026-11-28T16:30:00+00:00",
        )
    )
    forgotten: list[str] = []
    restored: list[str] = []
    seen_endpoints: list[str] = []

    monkeypatch.setattr(
        colab,
        "stop",
        lambda name: (_ for _ in ()).throw(colab.ColabCliError("404 Not Found")),
    )

    def _is_allocated(name: str, endpoint: str = "") -> bool:
        seen_endpoints.append(endpoint)
        return False

    monkeypatch.setattr(colab, "is_allocated", _is_allocated)
    monkeypatch.setattr(remote, "forget_session_host_key", lambda name: forgotten.append(name))
    monkeypatch.setattr(
        cli.harness_state,
        "restore",
        lambda: (restored.append("OpenCode") or ["OpenCode"], None),
    )

    ok = cli._stop_allocation("byom-48aaecf1")

    assert ok is True
    assert seen_endpoints == ["gpu-l4-s-dead"]
    assert config.load_state() is None
    assert forgotten == ["byom-48aaecf1"]
    assert restored == ["OpenCode"]


def test_stop_allocation_mantem_state_quando_colab_stop_falha_e_sessao_segue_viva(monkeypatch):
    config.save_state(
        config.State(
            session="byom-viva",
            endpoint="gpu-l4-s-live",
            nonce="n" * 32,
            created_at="2026-11-28T16:30:00+00:00",
        )
    )
    monkeypatch.setattr(
        colab,
        "stop",
        lambda name: (_ for _ in ()).throw(colab.ColabCliError("timed out")),
    )
    monkeypatch.setattr(colab, "is_allocated", lambda name, endpoint="": True)

    ok = cli._stop_allocation("byom-viva", endpoint="gpu-l4-s-live")

    assert ok is False
    assert config.load_state() is not None


def test_colab_is_allocated_consulta_sessions_uma_unica_vez(monkeypatch):
    calls = 0

    def fake_sessions():
        nonlocal calls
        calls += 1
        return [
            colab.SessionLine(
                name="byom-1",
                endpoint="gpu-l4-s-1",
                hardware="L4",
                shape="STANDARD",
                variant="GPU",
            )
        ]

    monkeypatch.setattr(colab, "sessions", fake_sessions)

    assert colab.is_allocated("byom-9", endpoint="gpu-l4-s-9") is False
    assert calls == 1
    assert colab.is_allocated("byom-1", endpoint="gpu-l4-s-other") is True
    assert calls == 2


def test_wait_ready_aborta_rapido_quando_worker_reporta_vllm_down(monkeypatch):
    monkeypatch.setattr(cli, "READY_POLL_S", 0)
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "tunnel": {"state": "connected", "last_error": None},
            "watchdog": {"state": "healthy", "last_error": None},
            "worker": {
                "state": "unavailable",
                "vllm_down": True,
                "error": "vLLM unavailable: Runtime llama-cpp exited during startup: OOM",
            },
        },
    )

    with pytest.raises(TimeoutError, match="OOM"):
        cli._wait_ready(config.Config(), timeout_s=1800)


def test_bootstrap_worker_reconecta_apos_queda_ssh_transitoria(monkeypatch):
    cfg = config.Config()
    state = config.State(
        session="byom-retry",
        endpoint="m-s-retry",
        nonce="n" * 32,
        created_at="2026-11-28T16:30:00+00:00",
    )
    events: list[str] = []
    run_calls = 0

    class RetryingRemote:
        def gpu_name(self) -> str:
            return "NVIDIA L4"

        def upload(self, local_path, remote_path: str) -> None:
            events.append(f"upload:{remote_path}")

        def alive(self) -> bool:
            return False

        def stop(self) -> None:
            events.append("stop")

        def start(self) -> None:
            events.append("start")

        def run(self, command: str, *, timeout: float = 120.0, check: bool = True):
            nonlocal run_calls
            if command.startswith("test -f"):
                events.append("check-tarball")
                return remote.RemoteResult(returncode=0, output="")
            run_calls += 1
            if run_calls == 1:
                raise remote.RemoteError("Remote command failed (exit code 255): Broken pipe")
            events.append("bootstrap-ok")
            return remote.RemoteResult(returncode=0, output="ready")

    cli._bootstrap_worker(cfg, state, RetryingRemote())  # type: ignore[arg-type]

    assert run_calls == 2
    assert events == [
        "upload:/content/byom-worker.tar.gz",
        "stop",
        "start",
        "check-tarball",
        "bootstrap-ok",
    ]


@pytest.mark.parametrize(
    ("worker_payload", "trecho_esperado"),
    [
        (
            {"state": "initializing"},
            "Model is not ready yet",
        ),
        (
            {"state": "unavailable", "error": "vLLM unavailable: OOM"},
            "vLLM unavailable: OOM",
        ),
    ],
)
def test_chat_tui_recusa_abrir_quando_worker_ainda_inicializando_ou_indisponivel(
    monkeypatch, tmp_path, worker_payload, trecho_esperado
):
    monkeypatch.setenv("BYOM_HOME", str(tmp_path / "byom-chat-guard"))
    config.save_config(config.Config())
    config.save_state(
        config.State(
            session="byom-48777b53",
            endpoint="e",
            nonce="n" * 32,
            created_at="2026-11-28T17:00:00+00:00",
        )
    )
    monkeypatch.setattr(
        cli,
        "_daemon_status",
        lambda cfg, expected_session=None: {
            "worker": worker_payload,
            "tunnel": {"state": "connected", "last_error": None},
        },
    )
    monkeypatch.setattr(
        tui.llm_chat,
        "run_chat",
        lambda **kw: (_ for _ in ()).throw(AssertionError("should not launch llm chat")),
    )
    monkeypatch.setattr(tui, "_perguntar_proximo_passo", lambda *a, **k: "menu")
    con = tui.Console(width=100, record=True, force_terminal=False)

    destino = tui._executar_chat(con, cli, tui.ler_estado_local())

    assert destino == "menu"
    assert trecho_esperado in " ".join(con.export_text().replace("│", " ").split())
