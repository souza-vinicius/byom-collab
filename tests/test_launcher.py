"""Testes do lançador mínimo (`byom` e `byom _daemon`)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from byom import cli, daemon


def test_help_exibe_apenas_flags_do_lancador(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.run(["--help"])

    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--port" in out
    assert "--no-browser" in out
    assert "--workspace" in out


@pytest.mark.parametrize("port", ["0", "70000"])
def test_porta_invalida_retorna_codigo_2(port: str, capsys):
    code = cli.run(["--port", port])

    assert code == 2
    assert "Porta inválida" in capsys.readouterr().err


def test_workspace_inexistente_retorna_codigo_2(tmp_path: Path, capsys):
    missing = tmp_path / "nao-existe"

    code = cli.run(["--workspace", str(missing)])

    assert code == 2
    assert "Workspace inválido" in capsys.readouterr().err


def test_workspace_arquivo_retorna_codigo_2(tmp_path: Path, capsys):
    arquivo = tmp_path / "arquivo.txt"
    arquivo.write_text("x", encoding="utf-8")

    code = cli.run(["--workspace", str(arquivo)])

    assert code == 2
    assert "Workspace inválido" in capsys.readouterr().err


def test_daemon_despacha_para_daemon_main(monkeypatch):
    monkeypatch.setattr(daemon, "main", lambda: 42)

    assert cli.run(["_daemon"]) == 42


def test_daemon_com_argumento_extra_retorna_codigo_2(capsys):
    assert cli.run(["_daemon", "extra"]) == 2
    assert "Uso interno" in capsys.readouterr().err


def test_lancador_chama_server_run_quando_disponivel(tmp_path: Path, monkeypatch):
    calls: list[dict] = []

    def fake_run(*, port: int, open_browser: bool, workspace: Path | None) -> int:
        calls.append({"port": port, "open_browser": open_browser, "workspace": workspace})
        return 0

    monkeypatch.setitem(sys.modules, "byom.server", SimpleNamespace(run=fake_run))

    code = cli.run(["--port", "4180", "--no-browser", "--workspace", str(tmp_path)])

    assert code == 0
    assert calls == [
        {"port": 4180, "open_browser": False, "workspace": tmp_path.resolve()}
    ]


def test_lancador_sem_workspace_inicia_com_none(monkeypatch):
    calls: list[dict] = []

    def fake_run(*, port: int, open_browser: bool, workspace: Path | None) -> int:
        calls.append({"port": port, "open_browser": open_browser, "workspace": workspace})
        return 0

    monkeypatch.setitem(sys.modules, "byom.server", SimpleNamespace(run=fake_run))

    code = cli.run(["--no-browser"])

    assert code == 0
    assert calls == [{"port": 4173, "open_browser": False, "workspace": None}]


def test_lancador_sem_server_retorna_codigo_2_limpo(monkeypatch, capsys):
    monkeypatch.delitem(sys.modules, "byom.server", raising=False)
    real_import = cli.importlib.import_module

    def fake_import(name: str, package=None):
        if name == "byom.server":
            raise ModuleNotFoundError("No module named 'byom.server'", name="byom.server")
        return real_import(name, package)

    monkeypatch.setattr(cli.importlib, "import_module", fake_import)

    code = cli.run(["--no-browser"])

    assert code == 2
    assert "PR-5" in capsys.readouterr().err


def test_entrypoint_python_m_byom_help():
    proc = subprocess.run(
        [sys.executable, "-m", "byom", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--port" in proc.stdout
    assert "--workspace" in proc.stdout
