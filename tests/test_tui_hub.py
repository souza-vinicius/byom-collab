"""Hub pós-sessão, tarefas e aviso de saída da nova TUI."""

from __future__ import annotations

from typing import Any

from byom import cli, config, tui


class _Pergunta:
    def __init__(self, valor: Any) -> None:
        self.valor = valor

    def ask(self) -> Any:
        return self.valor


def _roteirizar(monkeypatch, respostas: list[Any]) -> list[list[Any]]:
    import questionary

    fila = iter(respostas)
    capturadas: list[list[Any]] = []

    def fake_select(*args, **kwargs):
        escolhas = list(kwargs.get("choices") or [])
        capturadas.append(escolhas)
        return _Pergunta(next(fila))

    monkeypatch.setattr(questionary, "select", fake_select)
    return capturadas


def _sessao(profile_id: str, gpu: str = "L4") -> None:
    cfg = config.Config()
    config.apply_profile(cfg, profile_id)
    cfg.gpu = gpu
    cfg.ssh_key_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.ssh_key_path.write_text("PRIVATE", encoding="utf-8")
    config.save_config(cfg)
    config.save_state(
        config.State(
            session="byom-abc12345",
            endpoint="m-s-abc",
            nonce="n" * 32,
            created_at="2026-12-08T19:42:00",
        )
    )


def test_hub_de_texto_mostra_inicio_endpoints_e_curl(monkeypatch, isolated_home):
    _sessao("qwen3.8-27b-32k", "A100")
    monkeypatch.setattr(tui, "_aguardar_enter", lambda con: None)
    _roteirizar(monkeypatch, ["endpoints", "menu"])
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_hub(rec, cli, tui.ler_estado_local()) == "menu"

    saida = rec.export_text(clear=False)
    assert "Sessão: byom-abc12345" in saida
    assert "Início: 08/12/2026 às 19:42" in saida
    assert "/v1/chat/completions" in saida
    assert "curl http://127.0.0.1:4000/v1/chat/completions" in saida
    assert "uv run byom down" in saida


def test_hub_de_imagem_oferece_gerar_imagem(monkeypatch, isolated_home):
    _sessao("flux-3-image-klein-bf16", "L4")
    capturadas = _roteirizar(monkeypatch, ["imagem", "menu"])
    chamadas = []
    monkeypatch.setattr(
        tui, "_executar_imagem", lambda con, cli, estado: chamadas.append(True) or "menu"
    )
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_hub(rec, cli, tui.ler_estado_local()) == "menu"

    titulos = [getattr(choice, "title", "") for choice in capturadas[0]]
    assert any("Gerar imagem" in titulo for titulo in titulos)
    assert chamadas == [True]


def test_hub_de_imagem_mostra_endpoint_de_imagem(monkeypatch, isolated_home):
    _sessao("qwen-image-2.1-q4km", "L4")
    monkeypatch.setattr(tui, "_aguardar_enter", lambda con: None)
    _roteirizar(monkeypatch, ["endpoints", "menu"])
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_hub(rec, cli, tui.ler_estado_local()) == "menu"

    saida = rec.export_text(clear=False)
    assert "/v1/images/generations" in saida
    assert "curl http://127.0.0.1:4000/v1/images/generations" in saida
    assert "Conversar com o modelo" not in saida


def test_video_aparece_desabilitado_na_escolha_de_tarefa(monkeypatch, isolated_home):
    cfg = config.Config()
    cfg.ssh_key_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.ssh_key_path.write_text("PRIVATE", encoding="utf-8")
    config.save_config(cfg)
    monkeypatch.setattr(tui, "_troca_bloqueada_por_sessao", lambda con: None)
    capturadas = _roteirizar(monkeypatch, ["__menu__"])
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_selecionar_tarefa(rec, tui.ler_estado_local()) == "menu"

    video = next(
        choice for choice in capturadas[0] if getattr(choice, "value", None) == "video"
    )
    assert video.disabled


def test_item_3_vira_hub_quando_a_sessao_esta_ativa(monkeypatch, isolated_home):
    _sessao("flux-3-image-klein-bf16", "L4")
    rec = tui.criar_console(width=100, height=40, record=True)
    tui.renderizar_menu_estatico(rec, tui.ler_estado_local())

    texto = rec.export_text(clear=False)
    assert "3. O que fazer agora?" in texto
    assert "Abre as ações da sessão" in texto

    chamadas = []
    monkeypatch.setattr(
        tui, "_executar_hub", lambda con, cli, estado: chamadas.append(True) or "hub-marcador"
    )
    assert tui._despachar_acao(rec, cli, "up") == "hub-marcador"
    assert chamadas == [True]


def test_menu_nao_sai_silenciosamente_com_sessao_ativa(monkeypatch, isolated_home):
    _sessao("qwen3.8-27b-32k", "A100")
    _roteirizar(monkeypatch, ["__sair__", "sair"])
    rec = tui.criar_console(width=100, height=40, record=True)
    monkeypatch.setattr(tui, "console", rec)

    tui.mostrar_menu(cli)

    saida = rec.export_text(clear=False)
    assert "A sessão continua ativa" in saida
    assert "byom-abc12345" in saida
    assert "uv run byom down" in saida


def test_ctrl_c_no_menu_confirma_saida_com_sessao_ativa(monkeypatch, isolated_home):
    _sessao("qwen3.8-27b-32k", "A100")
    _roteirizar(monkeypatch, [None, "sair"])
    rec = tui.criar_console(width=100, height=40, record=True)
    monkeypatch.setattr(tui, "console", rec)

    tui.mostrar_menu(cli)

    saida = rec.export_text(clear=False)
    assert "A sessão continua ativa" in saida
    assert "byom-abc12345" in saida


def test_item_3_abre_hub_sem_perfil_quando_a_sessao_esta_ativa():
    estado = tui.EstadoLocal(
        config_existe=True,
        chave_ssh_existe=True,
        ambiente_configurado=True,
        perfil_id="",
        perfil_nome="",
        gpu_id="",
        gpu_rotulo="",
        sessao_ativa=True,
        sessao_nome="byom-abc12345",
        sessao_criada_em="",
    )
    rec = tui.criar_console(width=100, height=40, record=True)

    escolhas, _ = tui._construir_escolhas_menu(estado, tui.obter_simbolos(rec))
    item = next(choice for choice in escolhas if getattr(choice, "value", None) == "up")

    assert item.disabled is None
    assert "[requer selecionar tarefa]" not in item.title


def test_hub_volta_ao_menu_quando_a_sessao_termina_em_uma_subacao(
    monkeypatch, isolated_home
):
    _sessao("qwen3.8-27b-32k", "A100")
    esperas: list[bool] = []
    monkeypatch.setattr(tui, "_aguardar_enter", lambda con: esperas.append(True))
    _roteirizar(monkeypatch, ["status"])

    def despacha_e_encerra(_con, _cli, _acao):
        config.clear_state()
        return "acao:hub"

    monkeypatch.setattr(tui, "_despachar_acao", despacha_e_encerra)
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_hub(rec, cli, tui.ler_estado_local()) == "menu"
    assert "Sessão encerrada" in rec.export_text(clear=False)
    assert esperas == [True]


def test_selecionar_tarefa_sem_ambiente_aguarda_antes_de_voltar(
    monkeypatch, isolated_home
):
    esperas: list[bool] = []
    monkeypatch.setattr(tui, "_aguardar_enter", lambda con: esperas.append(True))
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_selecionar_tarefa(rec, tui.ler_estado_local()) == "menu"
    assert esperas == [True]


def test_tela_up_sem_perfil_aguarda_antes_de_voltar(monkeypatch, isolated_home):
    cfg = config.Config()
    cfg.ssh_key_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.ssh_key_path.write_text("PRIVATE", encoding="utf-8")
    config.save_config(cfg)
    esperas: list[bool] = []
    monkeypatch.setattr(tui, "_aguardar_enter", lambda con: esperas.append(True))
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._executar_up(rec, cli, tui.ler_estado_local()) == "menu"
    assert esperas == [True]


def test_aviso_de_saida_sem_nome_mostra_estado_ilegivel(monkeypatch):
    _roteirizar(monkeypatch, ["sair"])
    estado = tui.EstadoLocal(
        config_existe=True,
        chave_ssh_existe=False,
        ambiente_configurado=False,
        perfil_id="",
        perfil_nome="",
        gpu_id="",
        gpu_rotulo="",
        sessao_ativa=False,
        sessao_nome="",
        sessao_criada_em="",
        erro_estado="state.json inválido",
    )
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._confirmar_saida_com_sessao(rec, estado) == "sair"
    assert "(estado local ilegível)" in rec.export_text(clear=False)


def test_aviso_de_saida_cita_sessao_e_byom_down(monkeypatch):
    _sessao("qwen3.8-27b-32k", "A100")
    _roteirizar(monkeypatch, ["sair"])
    rec = tui.criar_console(width=100, height=40, record=True)

    assert tui._confirmar_saida_com_sessao(rec, tui.ler_estado_local()) == "sair"

    saida = rec.export_text(clear=False)
    assert "byom-abc12345" in saida
    assert "NÃO encerra a VM" in saida
    assert "uv run byom down" in saida
