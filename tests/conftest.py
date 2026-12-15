from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKER = ROOT / "worker"


@pytest.fixture(autouse=True)
def isolated_config_dir(tmp_path, monkeypatch):
    """No test touches ~/.config/byom."""
    monkeypatch.delenv("BYOM_HOME", raising=False)
    monkeypatch.delenv("BYOM_COLAB_BIN", raising=False)
    monkeypatch.setenv("BYOM_CONFIG_DIR", str(tmp_path / "byom"))
    return tmp_path / "byom"


@pytest.fixture(scope="session")
def gateway_module():
    """Load `worker/gateway.py` as a module, since it is not a package."""
    spec = importlib.util.spec_from_file_location("byom_worker_gateway", WORKER / "gateway.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["byom_worker_gateway"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """No test touches the real ~/.deepseek, ~/.ssh or XDG_CONFIG_HOME."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    return home


@pytest.fixture(autouse=True)
def stub_ssh_key_validation(monkeypatch):
    """Tests use fake key files; the real `ssh-keygen -y` check is tested directly."""
    from byom import remote

    monkeypatch.setattr(remote, "validate_ssh_key", lambda path: None)


@pytest.fixture(autouse=True)
def stub_local_port_check(monkeypatch):
    """Isola testes unitários de portas 4000/4001 ocupadas no host."""
    from byom import session

    monkeypatch.setattr(session, "port_free", lambda port: True)


@pytest.fixture(autouse=True)
def stub_preflight(request, monkeypatch):
    """Nenhum teste de `up` depende da rede do HF.

    Os testes de `src/byom/preflight.py` ficam de fora e exercitam a função real
    com uma árvore injetada; a integração da CLI é testada lá também.
    """
    if request.node.path.name == "test_preflight.py":
        return
    from byom import preflight

    monkeypatch.setattr(preflight, "check_profile", lambda *args, **kwargs: None)
