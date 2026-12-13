"""Interface interativa (TUI) do byom, construída sobre Typer, Rich e questionary.

Esta camada renderiza dados estruturados com componentes Rich em português simples,
sem reescrever a CLI tradicional nem alterar o catálogo.
"""

from __future__ import annotations

import base64
import contextlib
import io
import os
import re
import sys
import time
import traceback
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import typer
from rich import box
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text

from . import (
    catalog,
    colab,
    config,
    dsh,
    harness_state,
    llm_chat,
    opencode,
    preflight,
    tasks,
    webui,
)
from . import mensagens as M

# ---------------------------------------------------------------------------
# Console, símbolos e largura/altura responsiva (D10, D11)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Simbolos:
    ok: str
    erro: str
    aviso: str
    pendente: str
    ativo: str
    seta: str
    estrela: str
    barra: str
    bullet: str


UNICODE_SIMBOLOS = Simbolos(
    ok="✔",
    erro="✘",
    aviso="⚠",
    pendente="○",
    ativo="●",
    seta="→",
    estrela="★",
    barra="│",
    bullet="•",
)

ASCII_SIMBOLOS = Simbolos(
    ok="[OK]",
    erro="[ERRO]",
    aviso="[AVISO]",
    pendente="[ ]",
    ativo="[*]",
    seta="->",
    estrela="*",
    barra="|",
    bullet="-",
)


def _suporta_unicode(con: Console | None = None) -> bool:
    encoding = (
        getattr(con, "encoding", None) or getattr(sys.stdout, "encoding", None) or ""
    ).lower()
    if not encoding:
        return False
    return "utf" in encoding


def obter_simbolos(con: Console | None = None) -> Simbolos:
    return UNICODE_SIMBOLOS if _suporta_unicode(con) else ASCII_SIMBOLOS


def criar_console(
    *,
    width: int | None = None,
    height: int | None = None,
    record: bool = False,
) -> Console:
    no_color = bool(os.environ.get("NO_COLOR"))
    return Console(
        highlight=False,
        no_color=no_color,
        width=width,
        height=height,
        record=record,
    )


console: Console = criar_console()


def is_interactive() -> bool:
    """Verdadeiro apenas quando entrada e saída são um terminal real."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def limpar_tela(con: Console) -> None:
    """Limpa a tela apenas quando a saída é um terminal interativo real."""
    if con.is_terminal:
        con.clear()


def _largura_terminal(con: Console) -> int:
    return int(con.size.width or 100)


def _altura_terminal(con: Console) -> int:
    return int(con.size.height or 30)


def _modo_layout(con: Console) -> str:
    """Retorna 'completo' (>=100), 'compacto' (80..99) ou 'cartoes' (<80)."""
    largura = _largura_terminal(con)
    if largura >= 100:
        return "completo"
    if largura >= 80:
        return "compacto"
    return "cartoes"


def _fornecedor_em_tabela(
    fornecedor: str, pacote: str, largura: int, *, coluna_propria: bool
) -> str:
    """Texto do fornecedor que entra na tabela, conforme a largura disponível.

    Contrato de layout (verificado em `tests/test_provider.py` em 60/80/100/120
    colunas, sem truncamento): em coluna própria ou a partir de 120 colunas o
    texto traz "· pesos <publicador>"; abaixo disso fica o nome curto do
    fornecedor. A tabela de perfis já ocupava 100 colunas inteiras antes deste
    campo — empurrar o pacote para ela truncaria as colunas vizinhas. O pacote
    completo continua no detalhe do perfil e na lista de seleção.
    """
    if coluna_propria or largura >= 120:
        return M.fornecedor_resumo(fornecedor, pacote)
    return M.fornecedor_curto(fornecedor) or (pacote or "").strip()


# ---------------------------------------------------------------------------
# Estado local barato e barra de estado (D2, D3)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EstadoLocal:
    config_existe: bool
    chave_ssh_existe: bool
    ambiente_configurado: bool
    perfil_id: str
    perfil_nome: str
    gpu_id: str
    gpu_rotulo: str
    sessao_ativa: bool
    sessao_nome: str
    sessao_criada_em: str
    erro_estado: str = ""
    erro_config: str = ""
    runtime: str = ""


def ler_estado_local() -> EstadoLocal:
    """Lê apenas arquivos locais (sem rede ou subprocessos) para a barra de estado."""
    cfg_path = config.config_path()
    config_existe = cfg_path.exists()
    erro_config = ""
    try:
        cfg = config.load_config()
    except config.ConfigError as exc:
        cfg = config.Config()
        erro_config = str(exc)

    chave_ssh_existe = cfg.ssh_key_path.exists()
    ambiente_configurado = config_existe and chave_ssh_existe

    perfil_id = cfg.profile
    perfil_nome = perfil_id
    if perfil_id:
        try:
            profile = config.load_profile(perfil_id)
        except ValueError:
            pass
        else:
            model_id, variant_id = config.active_catalog_ref(cfg)
            try:
                variant = catalog.variant_by_id(model_id, variant_id)
            except ValueError:
                perfil_nome = profile.name
            else:
                perfil_nome = (
                    f"{M.nome_familia(model_id, profile.name)} — "
                    f"{M.rotulo_variante(model_id, variant_id, variant.label)}"
                )

    try:
        gpu = catalog.resolve_gpu(cfg.gpu, cfg.gpu_high_mem)
        gpu_id = gpu.id
        gpu_rotulo = gpu.label
    except ValueError:
        gpu_id = cfg.gpu
        gpu_rotulo = cfg.gpu

    erro_estado = ""
    sessao_ativa = False
    sessao_nome = ""
    sessao_criada_em = ""
    try:
        state = config.load_state()
        if state is not None:
            sessao_ativa = True
            sessao_nome = state.session
            sessao_criada_em = state.created_at
    except config.StateFileError as exc:
        erro_estado = str(exc)

    return EstadoLocal(
        config_existe=config_existe,
        chave_ssh_existe=chave_ssh_existe,
        ambiente_configurado=ambiente_configurado,
        perfil_id=perfil_id,
        perfil_nome=perfil_nome,
        gpu_id=gpu_id,
        gpu_rotulo=gpu_rotulo,
        sessao_ativa=sessao_ativa,
        sessao_nome=sessao_nome,
        sessao_criada_em=sessao_criada_em,
        erro_estado=erro_estado,
        erro_config=erro_config,
        runtime=cfg.runtime,
    )


def proximo_passo_recomendado(estado: EstadoLocal) -> str:
    """Determina o próximo passo recomendado dado o estado local."""
    if not estado.ambiente_configurado:
        return "init"
    if estado.sessao_ativa:
        return "status"
    if not estado.perfil_id:
        return "selecionar_tarefa"
    return "up"


def _texto_barra_estado(estado: EstadoLocal, sim: Simbolos, compacto: bool) -> Text:
    texto = Text()
    texto.append("Ambiente: ", style="dim")
    if estado.erro_config:
        texto.append(f"{sim.erro} erro na config", style="red")
    elif estado.ambiente_configurado:
        texto.append(f"{sim.ok} configurado", style="green")
    else:
        texto.append(f"{sim.aviso} pendente", style="yellow")

    sep = "\n" if compacto else f"  {sim.barra}  "
    texto.append(sep, style="dim")

    texto.append("Modelo: ", style="dim")
    if estado.perfil_id:
        texto.append(f"{estado.perfil_nome}", style="cyan")
        texto.append(f" ({estado.gpu_id})", style="dim")
    else:
        texto.append(f"pendente (GPU {estado.gpu_id})", style="yellow")

    texto.append(sep, style="dim")

    texto.append("Sessão: ", style="dim")
    if estado.erro_estado:
        texto.append(f"{sim.aviso} desconhecida", style="yellow")
    elif estado.sessao_ativa:
        texto.append(f"{sim.ativo} ativa ({estado.sessao_nome})", style="green")
    else:
        texto.append(f"{sim.pendente} inativa", style="dim")
    return texto


def renderizar_cabecalho(con: Console, estado: EstadoLocal, subtela: str = "") -> None:
    """Limpa a tela (em TTY) e desenha cabeçalho compacto com barra de estado."""
    limpar_tela(con)
    sim = obter_simbolos(con)
    compacto = _modo_layout(con) == "cartoes"

    cabecalho = Text()
    cabecalho.append(M.TITULO, style="bold cyan")
    if subtela:
        cabecalho.append(f"  {sim.seta}  ", style="dim")
        cabecalho.append(subtela, style="bold")
    else:
        cabecalho.append(f" — {M.SUBTITULO}", style="dim")

    con.print(cabecalho)
    con.print(_texto_barra_estado(estado, sim, compacto=compacto))
    con.rule(style="dim")


# ---------------------------------------------------------------------------
# Helpers de UI: mensagens, erros, glossário, confirmações e etapas (D4, D5, D6, D9)
# ---------------------------------------------------------------------------


def _painel(
    con: Console,
    titulo: str,
    conteudo: Any,
    estilo: str = "cyan",
    *,
    expand: bool = False,
) -> None:
    con.print(Panel(conteudo, title=titulo, border_style=estilo, expand=expand))


def _erro(chave: str, **kwargs: str) -> str:
    falha, causa, acao = M.ERROS_COMUNS[chave]
    return M.ERRO.format(
        falha=falha.format(**kwargs), causa=causa.format(**kwargs), acao=acao.format(**kwargs)
    )


def _partes_erro_inesperado(caminho: Path) -> dict[str, str]:
    falha, causa, acao = M.ERROS_COMUNS["inesperado"]
    return {
        "falha": falha,
        "causa": causa,
        "acao": acao.format(log=M.encurtar_caminho(caminho)),
    }


def _log_erro(exc: Exception) -> Path:
    diretorio = config.config_dir() / "logs"
    diretorio.mkdir(parents=True, exist_ok=True)
    caminho = diretorio / "tui-erros.log"
    with caminho.open("a", encoding="utf-8") as handle:
        handle.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        handle.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    return caminho


def _renderizar_erro(
    con: Console,
    falha: str,
    causa: str,
    acao: str,
    *,
    detalhes_tecnicos: str = "",
) -> None:
    sim = obter_simbolos(con)
    corpo = M.ERRO.format(falha=falha, causa=causa, acao=acao)
    _painel(con, f"{sim.erro} {M.ERRO_TITULO}", corpo, estilo="red")
    if detalhes_tecnicos.strip():
        _painel(
            con,
            M.DETALHES_TECNICOS_TITULO,
            Text(detalhes_tecnicos.strip(), style="dim"),
            estilo="dim",
        )


def _carregar_config(con: Console) -> config.Config:
    """Lê config.toml; arquivo inválido vira painel de erro, nunca exceção genérica.

    É a única forma de o usuário consertar o arquivo pela interface: o painel
    diz o caminho e a ação, e o menu volta a ser desenhado.
    """
    try:
        cfg = config.load_config()
    except config.ConfigError as exc:
        raise _ErroEtapa(
            "O arquivo config.toml não pôde ser lido.",
            str(exc),
            f"Corrija ou mova {M.encurtar_caminho(config.config_path())} e volte ao menu. "
            "Nada foi alocado nem gravado nesta tentativa.",
            detalhes_tecnicos=str(exc),
        ) from exc
    aviso = config.describe_extra_keys(cfg)
    if aviso:
        # Chave desconhecida não some em silêncio: é preservada, mas o usuário vê.
        con.print(f"[yellow]{aviso}[/yellow]")
    return cfg


def _ler_estado_ou_erro() -> tuple[config.State | None, str]:
    """Lê state.json devolvendo o erro em vez de levantar `StateFileError`."""
    try:
        return config.load_state(), ""
    except config.StateFileError as exc:
        return None, str(exc)


def _partes_erro_estado(erro: str) -> tuple[str, str, str]:
    """Texto padrão do painel de state.json ilegível (falha, causa, ação)."""
    return (
        "O arquivo de estado local (state.json) está ilegível.",
        erro,
        "Confira o painel do Google Colab: pode haver uma GPU alocada sem registro. "
        "Depois rode `byom status` e corrija ou remova o state.json.",
    )


def _renderizar_erro_estado(con: Console, erro: str) -> None:
    """Painel padrão de state.json ilegível: pode haver GPU alocada sem registro."""
    _renderizar_erro(con, *_partes_erro_estado(erro), detalhes_tecnicos=erro)


def _renderizar_glossario(con: Console, termos: Sequence[str]) -> None:
    itens = M.glossario_para_tela(termos)
    if not itens:
        return
    sim = obter_simbolos(con)
    con.print()
    con.print("Legenda:", style="bold cyan")
    for termo, definicao in itens:
        linha = Text("  ")
        linha.append(f"{sim.bullet} {termo}: ", style="bold")
        linha.append(definicao, style="dim")
        con.print(linha)


def _comando_equivalente(acao_id: str, kwargs: dict[str, Any] | None = None) -> str:
    parts = [M.COMANDO_BASE, acao_id]
    if not isinstance(kwargs, dict):
        kwargs = {}
    aliases = {
        "profile_id": "profile",
        "gpu": "gpu",
    }
    for chave in ("gpu", "profile_id"):
        if kwargs.get(chave) is not None:
            parts += ["--" + aliases[chave], str(kwargs[chave])]
    if kwargs.get("force"):
        parts.append("--force")
    return " ".join(parts)


def _estilo_select() -> Any:
    """Evita fundo invertido (`reverse`) e respeita NO_COLOR no questionary."""
    import questionary

    if os.environ.get("NO_COLOR"):
        return questionary.Style([])
    return questionary.Style([("selected", "noreverse")])


def _confirmar(chave: str, *, pergunta: str | None = None, default: bool | None = None) -> bool:
    import questionary

    padrao = default if default is not None else chave in ("init", "configure")
    texto = pergunta or M.CONFIRMACOES[chave]
    sim_choice = questionary.Choice(title="Sim, continuar", value=True, shortcut_key="s")
    nao_choice = questionary.Choice(title="Não, voltar ao menu", value=False, shortcut_key="n")
    opcoes = [sim_choice, nao_choice] if padrao else [nao_choice, sim_choice]
    escolha = questionary.select(
        texto,
        choices=opcoes,
        use_shortcuts=True,
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_CONFIRMACAO,
    ).ask()
    return bool(escolha)


def _opcoes_down() -> dict[str, Any]:
    if not _confirmar("down", default=False):
        raise KeyboardInterrupt
    return {}


@contextlib.contextmanager
def _guarda_transacao(holder: str) -> Iterator[None]:
    """Segura o lock exclusivo de `up`/`down` e traduz a recusa em painel.

    Dois `up` simultâneos alocariam duas GPUs; um `down` lento apagaria o state
    de uma sessão nova. O lock da CLI é o mesmo arquivo, então a TUI não abre
    uma janela própria de alocação concorrente.
    """
    try:
        with config.up_lock(holder):
            yield
    except config.ConfigError as exc:
        motivo = (
            "Já existe um `byom up` em andamento."
            if holder == "up"
            else "Um `up`/`down` está em andamento."
        )
        raise _ErroEtapa(
            motivo,
            str(exc),
            "Aguarde a outra execução terminar; esta tentativa não alterou nada.",
        ) from exc


@contextlib.contextmanager
def _guarda_up() -> Iterator[None]:
    """Compatibilidade: `up` usa `_guarda_transacao("up")`."""
    with _guarda_transacao("up"):
        yield



def _opcoes_up() -> dict[str, Any]:
    try:
        state = config.load_state()
    except config.StateFileError as exc:
        # `state.json` ilegível pode significar GPU alocada sem registro:
        # o painel de estado ilegível diz o que fazer, o de caminho não.
        raise _ErroEtapa(*_partes_erro_estado(str(exc)), detalhes_tecnicos=str(exc)) from exc
    chave = "up_force" if state is not None else "up"
    # `up` mostra "Sim, continuar" primeiro; `up_force` mantém "Não" primeiro,
    # porque encerrar a sessão existente não pode ser o padrão do Enter.
    if not _confirmar(chave, default=chave == "up"):
        raise KeyboardInterrupt
    return {"force": chave == "up_force"}


def _mostrar_pre_acao(con: Console, acao_id: str) -> None:
    sim = obter_simbolos(con)
    if acao_id == "status":
        con.print(M.SOMENTE_LEITURA, style="dim")
        con.print()
        return
    itens = M.O_QUE_VAI_ACONTECER.get(acao_id, ())
    if not itens:
        return
    texto = "\n".join(f"{sim.bullet} {item}" for item in itens)
    titulo = M.ACOES[acao_id][0]
    estilo = "yellow" if acao_id in ("up", "down") else "cyan"
    _painel(con, f"O que vai acontecer — {titulo}", texto, estilo=estilo)


def _aguardar_enter(con: Console) -> None:
    if not is_interactive():
        return
    con.print()
    try:
        con.input(f"[dim]{M.ENTER_VOLTAR}[/dim]")
    except (EOFError, KeyboardInterrupt):
        raise KeyboardInterrupt from None


def _perguntar_proximo_passo(
    acao_id: str,
    estado: EstadoLocal,
    *,
    extras: Sequence[tuple[str, str]] = (),
) -> str:
    """Pergunta ao usuário qual o próximo passo após concluir uma tela/ação."""
    import questionary

    escolhas: list[Any] = []
    for valor, rotulo in extras:
        escolhas.append(questionary.Choice(title=rotulo, value=valor))

    prox_id, prox_rotulo = M.PROXIMO_ACAO[acao_id]
    # Ajusta sugestão se o estado indicar passo mais coerente
    if acao_id == "configure" and not estado.ambiente_configurado:
        prox_id, prox_rotulo = "init", M.ACOES["init"][0]
    elif acao_id == "status" and not estado.sessao_ativa:
        prox_id, prox_rotulo = (
            ("up", M.ACOES["up"][0])
            if estado.ambiente_configurado
            else ("init", M.ACOES["init"][0])
        )
    elif acao_id in ("harness", "chat", "imagem", "audio") and not estado.sessao_ativa:
        prox_id, prox_rotulo = "up", M.ACOES["up"][0]
    escolhas.append(
        questionary.Choice(
            title=f"{prox_rotulo} (próximo passo recomendado)",
            value=f"acao:{prox_id}",
        )
    )
    escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="menu"))

    escolha = questionary.select(
        M.SELECAO_PROXIMO,
        choices=escolhas,
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_LISTA,
    ).ask()
    return str(escolha or "menu")


@dataclass
class EtapaExecucao:
    titulo: str
    estado: str = "pendente"  # pendente | andamento | ok | aviso | erro
    detalhe: str = ""
    inicio: float = 0.0
    duracao: float = 0.0
    dica: str = ""


class ExecutorEtapas:
    """Checklist ao vivo de etapas com tempo decorrido e captura de logs (D5, P11)."""

    def __init__(self, con: Console, titulos: Sequence[str]) -> None:
        self.con = con
        self.sim = obter_simbolos(con)
        self.etapas = [EtapaExecucao(titulo=t) for t in titulos]
        self.detalhes_tecnicos: list[str] = []
        self._inicio_total = time.monotonic()
        self._live: Live | None = None
        unicode_ok = "utf" in (getattr(self.con, "encoding", "") or "").lower()
        self._spinner_nome = "dots" if unicode_ok else "line"
        self._spinners: dict[int, Spinner] = {}

    def __enter__(self) -> ExecutorEtapas:
        # `Live.refresh` só desenha quando `Console.is_terminal` é verdadeiro, e
        # esse teste segue `sys.stdout` enquanto `Console.file` não estiver
        # fixado. As etapas redirecionam stdout para capturar a saída bruta;
        # congelar o terminal aqui evita que a animação pare no redirect.
        terminal = self.con.file
        self._arquivo_original = self.con._file
        self.con.file = terminal
        if self.con.is_terminal:
            # `get_renderable` refaz o desenho a cada atualização: o spinner anima
            # e o tempo decorrido avança mesmo sem nenhuma chamada nova.
            self._live = Live(
                console=self.con,
                get_renderable=self._render,
                refresh_per_second=8,
                transient=False,
            )
            self._live.__enter__()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if self._live is not None:
                self._live.update(self._render(), refresh=True)
                self._live.__exit__(exc_type, exc, tb)
                self._live = None
            else:
                self.con.print(self._render())
        finally:
            self.con._file = self._arquivo_original

    def registrar_log(self, texto: str | bytes) -> None:
        # `colab.run` devolve `CompletedProcess[bytes]`; logs de stdout/stderr
        # crus quebravam o `"\n".join` dos detalhes técnicos no primeiro erro.
        if isinstance(texto, bytes):
            texto = texto.decode(errors="replace")
        limpo = texto.strip()
        if limpo:
            self.detalhes_tecnicos.append(limpo)

    def iniciar(self, indice: int, detalhe: str = "", *, dica: str = "") -> None:
        etapa = self.etapas[indice]
        etapa.estado = "andamento"
        etapa.detalhe = detalhe
        etapa.dica = dica
        etapa.inicio = time.monotonic()
        self._atualizar()

    def concluir(self, indice: int, detalhe: str = "", *, aviso: bool = False) -> None:
        etapa = self.etapas[indice]
        etapa.estado = "aviso" if aviso else "ok"
        if detalhe:
            etapa.detalhe = detalhe
        if etapa.inicio:
            etapa.duracao = time.monotonic() - etapa.inicio
        self._atualizar()

    def falhar(self, indice: int, detalhe: str = "") -> None:
        etapa = self.etapas[indice]
        etapa.estado = "erro"
        if detalhe:
            etapa.detalhe = detalhe
        if etapa.inicio:
            etapa.duracao = time.monotonic() - etapa.inicio
        self._atualizar()

    def atualizar_detalhe(self, indice: int, detalhe: str) -> None:
        self.etapas[indice].detalhe = detalhe
        self._atualizar()

    def duracao_total(self) -> float:
        return time.monotonic() - self._inicio_total

    def _atualizar(self) -> None:
        if self._live is not None:
            self._live.update(self._render(), refresh=True)

    def _render(self) -> Table:
        tabela = Table.grid(padding=(0, 1))
        tabela.add_column(no_wrap=True)
        tabela.add_column()
        for indice, etapa in enumerate(self.etapas):
            icone: Text | Spinner
            if etapa.estado == "ok":
                icone = Text(self.sim.ok, style="green")
            elif etapa.estado == "aviso":
                icone = Text(self.sim.aviso, style="yellow")
            elif etapa.estado == "erro":
                icone = Text(self.sim.erro, style="red")
            elif etapa.estado == "andamento":
                icone = self._spinners.setdefault(indice, Spinner(self._spinner_nome, style="cyan"))
            else:
                icone = Text(self.sim.pendente, style="dim")

            linha = Text(etapa.titulo)
            if etapa.detalhe:
                estilo_det = "red" if etapa.estado == "erro" else "dim"
                linha.append(f" {self.sim.barra} {etapa.detalhe}", style=estilo_det)
            if etapa.estado == "andamento" and etapa.inicio:
                decorrido = time.monotonic() - etapa.inicio
                if decorrido >= 1.0:
                    linha.append(f" ({decorrido:.0f}s)", style="dim")
                if etapa.dica:
                    linha.append(f"\n  {etapa.dica}", style="dim italic")
            elif etapa.duracao >= 2.0:
                linha.append(f" ({etapa.duracao:.1f}s)", style="dim")
            tabela.add_row(icone, linha)

        decorrido_total = time.monotonic() - self._inicio_total
        rodape = Text(M.AVISO_CANCELAR, style="dim")
        if decorrido_total >= 2.0:
            rodape.append(f"  {self.sim.barra}  tempo: {decorrido_total:.1f}s", style="dim")
        tabela.add_row("", rodape)
        return tabela


def _extrair_versao_colab(texto: str) -> str:
    limpo = texto.strip()
    if not limpo:
        return "versão não informada"
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", limpo)
    if match:
        return f"versão {match.group(1)}"
    return limpo


# ---------------------------------------------------------------------------
# Dados estruturados de Perfis e GPUs (D7, D8, D9)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PerfilView:
    indice: int
    profile: config.Profile
    familia: str
    variante_curta: str
    tipo: str
    runtime_nome: str
    gpu_minima: str
    contexto_servido: int
    contexto_doc: int
    contexto_curto: str
    raciocinio: str
    pesos_gib: float
    visao_gib: float
    runtime_gib: float
    #: VRAM do drafter DSpark quando `[worker] dspark = true`; 0,0 sem ele.
    drafter_gib: float
    #: Reserva extra do pipeline (TTS); 0,0 nos runtimes de chat/imagem.
    overhead_gib: float
    kv_gib: float
    kv_dtype: str
    #: De onde veio o KV: arquitetura datada do `config.json` ou heurístico.
    kv_fonte: str
    total_gib: float
    cabe_gpu_atual: bool
    motivo_contexto: str
    descricao: str
    #: Quem desenvolve o modelo (ModelEntry.provider) e quem publica os pesos
    #: (org do repositório de onde o byom baixa — derivada, não fixa no perfil).
    fornecedor: str
    pacote: str
    notas: tuple[str, ...]
    endpoint_aviso: str


def _tipo_modelo(model_id: str, runtime: str, tem_mmproj: bool) -> str:
    if runtime == "image":
        return "Imagem"
    if runtime == "tts":
        return "TTS"
    if tem_mmproj or model_id in M.MODELOS_COM_VISAO:
        return "Chat/visão"
    return "Chat"


def listar_perfis_estruturados(estado: EstadoLocal) -> list[PerfilView]:
    """Constrói visão estruturada de todos os perfis do catálogo."""
    perfis = config.available_profiles()
    gpu_ref = estado.gpu_id
    itens_brutos: list[PerfilView] = []

    ordem_familias = list(M.FAMILIAS_MODELOS.values())

    def chave_ordenacao(p: config.Profile) -> tuple[int, str, int]:
        fam = M.nome_familia(p.catalog_model, p.name)
        idx_fam = ordem_familias.index(fam) if fam in ordem_familias else 99
        ctx = int(p.settings.get("max_model_len", 0))
        return (idx_fam, fam, ctx)

    for p in sorted(perfis, key=chave_ordenacao):
        entry = catalog.model_by_id(p.catalog_model) if p.catalog_model else None
        variant = (
            catalog.variant_by_id(p.catalog_model, p.catalog_variant)
            if p.catalog_model and p.catalog_variant
            else None
        )
        tem_mmproj = bool((p.worker or {}).get("mmproj_pattern"))
        tipo = _tipo_modelo(p.catalog_model, p.runtime, tem_mmproj)
        familia = M.nome_familia(p.catalog_model, p.name)
        variante_curta = M.rotulo_variante(
            p.catalog_model, p.catalog_variant, variant.label if variant else p.name
        )

        ctx_servido = int(p.settings.get("max_model_len", 0))
        ctx_doc = variant.context_doc if variant else ctx_servido
        drafter = catalog.drafter_gib(p.worker)
        if variant and p.catalog_model:
            # No contexto DESTE perfil, não no mínimo calibrado da variante.
            gpu_min = catalog.min_gpu_for(
                p.catalog_model,
                p.catalog_variant,
                ctx_servido,
                kv_cache_dtype=p.settings.get("kv_cache_dtype"),
                drafter_gib=drafter,
            )
        else:
            gpu_min = str(p.settings.get("gpu", "L4"))
        pesos = variant.memory_gib if variant else 0.0
        visao_gib = variant.vision_gib if variant else 0.0
        runtime_gib = catalog.RUNTIME_RESERVE_GIB
        kv_dtype = catalog.effective_kv_dtype(p.runtime, p.settings.get("kv_cache_dtype"))
        kv_gib = (
            0.0
            if not catalog.has_kv_cache(p.runtime)
            else catalog.kv_cache_gib(
                ctx_servido,
                entry,
                kv_cache_dtype=p.settings.get("kv_cache_dtype"),
                runtime=p.runtime,
            )
        )
        total_gib = (
            catalog.required_vram_gib(
                variant,
                ctx_servido,
                p.runtime,
                kv_cache_dtype=p.settings.get("kv_cache_dtype"),
                model=entry,
                drafter_gib=drafter,
            )
            if variant
            else pesos + runtime_gib + kv_gib
        )

        fit_atual = (
            catalog.check_fit(
                p.catalog_model,
                p.catalog_variant,
                gpu_ref,
                ctx_servido,
                kv_cache_dtype=p.settings.get("kv_cache_dtype"),
                drafter_gib=drafter,
            )
            if p.catalog_model and p.catalog_variant
            else None
        )
        cabe = bool(fit_atual.fits) if fit_atual else True

        esforco = p.settings.get("reasoning_effort") or (entry.reasoning_effort if entry else None)
        tem_think = bool(entry and entry.thinking is not None)
        raciocinio = M.traduzir_raciocinio(
            esforco, tem_thinking_prompt=tem_think, runtime=p.runtime
        )

        motivo = ""
        if p.catalog_model:
            try:
                ref = catalog.profile_context(p.id)
                motivo = M.motivo_contexto_perfil(p.id, ref.reason)
            except ValueError:
                motivo = ""

        notas = M.NOTAS_MODELOS.get(p.catalog_model, ())
        endpoint_aviso = (
            "/v1/images/generations"
            if p.runtime == "image"
            else "/v1/audio/speech"
            if p.runtime == "tts"
            else "/v1/chat/completions"
        )
        fornecedor = entry.provider if entry else ""
        pacote = catalog.package_owner(
            catalog.package_source(p.worker, str(p.settings.get("model", "")))
        )

        itens_brutos.append(
            PerfilView(
                indice=0,
                profile=p,
                familia=familia,
                variante_curta=variante_curta,
                tipo=tipo,
                runtime_nome=M.NOMES_RUNTIMES.get(p.runtime, p.runtime),
                gpu_minima=gpu_min,
                contexto_servido=ctx_servido,
                contexto_doc=ctx_doc,
                contexto_curto=M.formatar_contexto(ctx_servido, p.runtime),
                raciocinio=raciocinio,
                pesos_gib=pesos,
                visao_gib=visao_gib,
                runtime_gib=runtime_gib,
                drafter_gib=drafter,
                overhead_gib=variant.overhead_gib if variant else 0.0,
                kv_gib=kv_gib,
                kv_dtype=kv_dtype,
                kv_fonte=catalog.kv_shape_note(entry),
                total_gib=total_gib,
                cabe_gpu_atual=cabe,
                motivo_contexto=motivo,
                descricao=M.descricao_perfil(p.id, p.description),
                fornecedor=fornecedor,
                pacote=pacote,
                notas=notas,
                endpoint_aviso=endpoint_aviso,
            )
        )

    return [
        PerfilView(**{**item.__dict__, "indice": idx}) for idx, item in enumerate(itens_brutos, 1)
    ]


@dataclass(frozen=True)
class GpuView:
    indice: int
    gpu: catalog.Gpu
    compativeis: int
    nota: str


def listar_gpus_estruturadas() -> list[GpuView]:
    """GPU + quantos modelos têm receita e cabem, já com o contexto otimizado."""
    drafters = config.drafter_gib_by_profile()
    dtypes = config.kv_cache_dtype_by_profile()
    views: list[GpuView] = []
    for idx, gpu in enumerate(catalog.GPUS, 1):
        selection = catalog.compatible_variants(gpu.id, drafters, dtypes)
        compativeis = sum(1 for row in selection.rows if row.profile_id)
        views.append(
            GpuView(
                indice=idx,
                gpu=gpu,
                compativeis=compativeis,
                nota=M.NOTAS_GPUS.get(gpu.id, ""),
            )
        )
    return views


# ---------------------------------------------------------------------------
# Renderizadores estruturados (D7, D8, D9, D10, D11)
# ---------------------------------------------------------------------------


def renderizar_perfis(
    con: Console,
    estado: EstadoLocal,
    *,
    itens: Sequence[PerfilView] | None = None,
) -> list[PerfilView]:
    """Renderiza os perfis em tabela (completa/compacta) ou cartões conforme a largura."""
    lista = list(itens) if itens is not None else listar_perfis_estruturados(estado)
    sim = obter_simbolos(con)
    modo = _modo_layout(con)

    if _altura_terminal(con) <= 26:
        con.print(
            M.DICA_PAGINACAO.format(largura=_largura_terminal(con), altura=_altura_terminal(con)),
            style="dim",
        )

    titulo_lista = f"Perfis de modelo disponíveis ({len(lista)})"
    con.print(titulo_lista, style="bold cyan")
    if not lista:
        con.print(_erro("vazio", origem="catálogo de perfis"), style="yellow")
        return lista

    gpu_alvo = estado.gpu_id
    largura = _largura_terminal(con)
    # Coluna própria de fornecedor só a partir de 140 colunas (onde o nome
    # completo com "pesos <publicador>" cabe ao lado das outras colunas). Abaixo
    # disso o nome entra na segunda linha da célula "Modelo", só com o
    # fornecedor: o pacote de pesos fica no detalhe do perfil e na seleção.
    coluna_fornecedor = modo == "completo" and largura >= 160

    if modo == "cartoes":
        familia_atual = ""
        for item in lista:
            if item.familia != familia_atual:
                familia_atual = item.familia
                con.print(f"\n[bold cyan]{familia_atual}[/bold cyan]")
            marca_atual = f" {sim.estrela} em uso" if item.profile.id == estado.perfil_id else ""
            cabe_txt = (
                f"{sim.ok} cabe em {gpu_alvo}"
                if item.cabe_gpu_atual
                else f"{sim.erro} exige {item.gpu_minima}"
            )
            linhas_corpo = [
                f"Variante: {item.variante_curta}  |  Tipo: {item.tipo}",
                f"GPU mínima: {item.gpu_minima}  |  Contexto: {item.contexto_curto}",
                f"Raciocínio: {item.raciocinio}  |  {cabe_txt}",
            ]
            fornecedor_txt = M.fornecedor_resumo(item.fornecedor, item.pacote)
            if fornecedor_txt:
                linhas_corpo.insert(0, f"{M.ROTULO_FORNECEDOR}: {fornecedor_txt}")
            _painel(
                con,
                f"{item.indice}. {item.familia} — {item.variante_curta}{marca_atual}",
                "\n".join(linhas_corpo),
                estilo="green" if item.profile.id == estado.perfil_id else "cyan",
                expand=True,
            )
    else:
        tabela = Table(
            box=box.SIMPLE,
            padding=(0, 1),
            header_style="bold cyan",
            show_edge=False,
            expand=False,
        )
        tabela.add_column("#", justify="right", style="dim", min_width=2, no_wrap=True)
        # "Modelo" é a única coluna que pode quebrar (overflow="fold"): quando o
        # fornecedor entra na segunda linha, é ela que absorve a falta de espaço
        # em vez de truncar as colunas vizinhas. `min_width` reserva o tamanho do
        # maior fornecedor do catálogo para que ele caiba numa linha só.
        tabela.add_column("Modelo", overflow="fold")
        if coluna_fornecedor:
            tabela.add_column(M.COLUNA_FORNECEDOR, no_wrap=True)
        tabela.add_column("Variante", no_wrap=True)
        tabela.add_column("Tipo", no_wrap=True)
        tabela.add_column("GPU mín.", no_wrap=True)
        tabela.add_column("Contexto", no_wrap=True)
        if modo == "completo":
            tabela.add_column("Raciocínio", no_wrap=True)
            cabe_header = f"Em {gpu_alvo}" if largura >= 110 else "Cabe"
            tabela.add_column(cabe_header, justify="center", no_wrap=True)

        familia_atual = ""
        apertado_100 = modo == "completo" and largura < 110
        for idx, item in enumerate(lista):
            if idx > 0 and item.familia != familia_atual:
                tabela.add_section()
            familia_atual = item.familia

            if modo == "compacto" or apertado_100:
                tipo_cell = "Visão" if item.tipo == "Chat/visão" else item.tipo
                ctx_cell = item.contexto_curto
                var_cell = (
                    item.variante_curta.replace(" (GGUF)", " GGUF")
                    .replace(" (AWQ)", " AWQ")
                    .replace(" (FP8)", " FP8")
                    .replace(" • ", " ")
                )
            else:
                tipo_cell = item.tipo
                ctx_cell = item.contexto_curto
                var_cell = item.variante_curta

            fornecedor_txt = _fornecedor_em_tabela(
                item.fornecedor, item.pacote, largura, coluna_propria=coluna_fornecedor
            )
            modelo_cell = Text(item.familia)
            if item.profile.id == estado.perfil_id:
                modelo_cell.append(f" {sim.estrela}", style="green")
            if not coluna_fornecedor and fornecedor_txt:
                modelo_cell.append(f"\n{fornecedor_txt}", style="dim")

            linha: list[Any] = [str(item.indice), modelo_cell]
            if coluna_fornecedor:
                linha.append(fornecedor_txt or "—")
            linha.extend([var_cell, tipo_cell, item.gpu_minima, ctx_cell])
            if modo == "completo":
                linha.append(item.raciocinio)
                cabe_text = (
                    Text(sim.ok, style="green")
                    if item.cabe_gpu_atual
                    else Text(sim.erro, style="red")
                )
                linha.append(cabe_text)
            tabela.add_row(*linha)
        con.print(tabela)

    termos = ["Contexto", "GGUF", "AWQ"]
    if any("visão" in item.tipo for item in lista):
        termos.append("Visão")
    if modo == "completo" or modo == "cartoes":
        termos.append("Raciocínio")
    termo_fornecedor = ["Fornecedor"]
    if any(
        M.publicador_diverge(item.fornecedor, item.pacote) for item in lista
    ):
        termo_fornecedor.insert(0, "Publicado por")
    termos.extend(termo_fornecedor)
    _renderizar_glossario(con, termos)
    return lista


def renderizar_detalhe_perfil(con: Console, item: PerfilView, estado: EstadoLocal) -> None:
    """Exibe os detalhes completos de um perfil em português simples."""
    sim = obter_simbolos(con)
    p = item.profile

    linhas: list[Text] = []

    def add(rotulo: str, valor: str, estilo_valor: str = "") -> None:
        t = Text()
        t.append(f"{rotulo}: ", style="bold cyan")
        t.append(valor, style=estilo_valor)
        linhas.append(t)

    add("Modelo", f"{item.familia} ({item.variante_curta})")
    add("Tipo", f"{item.tipo}  {sim.barra}  Motor: {item.runtime_nome}")
    for rotulo, valor in M.linhas_fornecedor(item.fornecedor, item.pacote):
        add(rotulo, valor)
    add("Descrição", item.descricao)

    if not catalog.has_kv_cache(p.runtime):
        tipo_sem_kv = "modelos de imagem" if p.runtime == "image" else "modelos de fala"
        overhead = (
            f" + {M.formatar_gib(item.overhead_gib)} para o pipeline"
            if item.overhead_gib
            else ""
        )
        add(
            "Memória estimada",
            f"{M.formatar_gib(item.total_gib, aproximado=True)} "
            f"({M.formatar_gib(item.pesos_gib)} para os pesos do modelo + "
            f"{M.formatar_gib(item.runtime_gib)} para o motor{overhead}; "
            f"{tipo_sem_kv} não usam cache KV).",
        )
        add("Contexto", f"Não se aplica (atendido em POST {item.endpoint_aviso}).")
    else:
        visao = (
            f" + {M.formatar_gib(item.visao_gib)} para o projetor de visão"
            if item.visao_gib
            else ""
        )
        overhead = (
            f" + {M.formatar_gib(item.overhead_gib)} para o pipeline"
            if item.overhead_gib
            else ""
        )
        drafter = (
            f" + {M.formatar_gib(item.drafter_gib)} para o drafter DSpark"
            if item.drafter_gib
            else ""
        )
        add(
            "Memória estimada",
            f"{M.formatar_gib(item.total_gib, aproximado=True)} "
            f"({M.formatar_gib(item.pesos_gib)} para os pesos{visao} + "
            f"{M.formatar_gib(item.runtime_gib)} para o motor{overhead} + "
            f"{M.formatar_gib(item.kv_gib)} para o cache KV{drafter}).",
        )
        # O número do KV muda de ordem de grandeza quando vem da arquitetura;
        # sem dizer a procedência ele parece erro ao lado do heurístico.
        add(
            "Cache KV",
            f"{M.formatar_gib(item.kv_gib)} em {item.kv_dtype} — {item.kv_fonte}",
        )
        ctx_serv = M.formatar_contexto_detalhe(item.contexto_servido, p.runtime)
        ctx_max = M.formatar_contexto_detalhe(item.contexto_doc, p.runtime)
        add("Contexto servido", f"{ctx_serv}  {sim.barra}  Máximo do modelo: {ctx_max}")
        if item.motivo_contexto:
            add("Por que esse contexto", item.motivo_contexto)
        add("Raciocínio padrão", item.raciocinio)

    if item.cabe_gpu_atual:
        add(
            "Compatibilidade",
            f"{sim.ok} Cabe na sua GPU configurada ({estado.gpu_id}) "
            f"• GPU mínima: {item.gpu_minima}",
            "green",
        )
    else:
        add(
            "Compatibilidade",
            f"{sim.erro} Exige pelo menos {item.gpu_minima}; não cabe em {estado.gpu_id}",
            "red",
        )

    for nota in item.notas:
        add("Observação", nota)

    linhas.append(Text())
    add("ID do perfil", p.id, "dim")
    if p.catalog_model:
        add("Catálogo", f"{p.catalog_model}:{p.catalog_variant}", "dim")
    add("OpenCode", p.opencode_model, "dim")
    add("Equivalente na CLI", _comando_equivalente("configure", {"profile_id": p.id}), "dim")

    corpo = Text("\n").join(linhas)
    _painel(
        con,
        f"Detalhe do perfil — {item.familia} ({item.variante_curta})",
        corpo,
        estilo="cyan",
        expand=True,
    )

    termos = (
        ["GGUF"]
        if "GGUF" in item.variante_curta
        else ["AWQ"]
        if "AWQ" in item.variante_curta
        else []
    )
    if catalog.has_kv_cache(p.runtime):
        termos.extend(["Contexto", "Cache KV", "Raciocínio"])
    if "visão" in item.tipo:
        termos.append("Visão")
    termos.extend(rotulo for rotulo, _ in M.linhas_fornecedor(item.fornecedor, item.pacote))
    _renderizar_glossario(con, termos)


def renderizar_gpus(con: Console, estado: EstadoLocal) -> list[GpuView]:
    """Renderiza tabela real de GPUs com no máximo 5 colunas (ou cartões em <80)."""
    views = listar_gpus_estruturadas()
    sim = obter_simbolos(con)
    modo = _modo_layout(con)

    con.print(f"GPUs disponíveis no catálogo ({len(views)})", style="bold cyan")

    if modo == "cartoes":
        for gv in views:
            g = gv.gpu
            bf16_txt = "Sim" if g.bf16 else "Não"
            vram_txt = M.formatar_gib(g.vram_gib, aproximado=g.vram_approximate)
            marca = f" {sim.estrela} configurada" if g.id == estado.gpu_id else ""
            corpo = (
                f"VRAM: {vram_txt}  |  Suporta bf16: {bf16_txt}\n"
                f"Modelos compatíveis: {gv.compativeis}"
            )
            if gv.nota:
                corpo += f"\n{gv.nota}"
            _painel(
                con,
                f"{gv.indice}. {g.id} ({g.label}){marca}",
                corpo,
                estilo="green" if g.id == estado.gpu_id else "cyan",
                expand=True,
            )
    else:
        tabela = Table(
            box=box.SIMPLE,
            padding=(0, 1),
            header_style="bold cyan",
            show_edge=False,
            expand=False,
        )
        tabela.add_column("GPU", no_wrap=True)
        tabela.add_column("VRAM", justify="right", no_wrap=True)
        tabela.add_column("Suporta bf16", justify="center", no_wrap=True)
        tabela.add_column("Modelos compatíveis", no_wrap=True)
        if modo == "completo":
            tabela.add_column("Observação")

        for gv in views:
            g = gv.gpu
            nome_gpu = Text(g.label if g.label == g.id else f"{g.id} ({g.label})")
            if g.id == estado.gpu_id:
                nome_gpu.append(f" {sim.estrela}", style="green")
            vram_txt = M.formatar_gib(g.vram_gib, aproximado=g.vram_approximate)
            bf16_cell = Text("Sim", style="green") if g.bf16 else Text("Não", style="yellow")
            comp_txt = f"{gv.compativeis} modelo(s)"
            row: list[Any] = [nome_gpu, vram_txt, bf16_cell, comp_txt]
            if modo == "completo":
                row.append(gv.nota or "—")
            tabela.add_row(*row)
        con.print(tabela)

    _renderizar_glossario(con, ["VRAM (~)", "bf16"])
    data_ptbr = M.formatar_data_ptbr(catalog.DOCS_CHECKED_ON)
    con.print()
    con.print(M.FONTE_GPUS_RESUMO.format(data=data_ptbr), style="dim")
    return views


def _visao_otimizada(
    base: PerfilView, gpu: catalog.Gpu, row: catalog.CompatibleVariant
) -> PerfilView:
    """Copia a visão do perfil com a janela que o orçamento permite na GPU."""
    p = base.profile
    entry = catalog.model_by_id(row.model_id)
    variant = catalog.variant_by_id(row.model_id, row.variant_id)
    drafter = catalog.drafter_gib(p.worker)
    kv_dtype = catalog.effective_kv_dtype(p.runtime, p.settings.get("kv_cache_dtype"))
    kv_gib = (
        0.0
        if not catalog.has_kv_cache(p.runtime)
        else catalog.kv_cache_gib(
            row.context_served,
            entry,
            kv_cache_dtype=p.settings.get("kv_cache_dtype"),
            runtime=p.runtime,
        )
    )
    return replace(
        base,
        contexto_servido=row.context_served,
        contexto_curto=M.formatar_contexto(row.context_served, p.runtime),
        gpu_minima=gpu.id,
        cabe_gpu_atual=True,
        motivo_contexto=(
            f"Maior janela que cabe em {gpu.id}: "
            f"{M.formatar_contexto_detalhe(row.context_served, p.runtime)}. "
            "O limite é a VRAM da GPU, não o perfil."
        ),
        kv_gib=kv_gib,
        kv_dtype=kv_dtype,
        total_gib=catalog.required_vram_gib(
            variant,
            row.context_served,
            p.runtime,
            kv_cache_dtype=p.settings.get("kv_cache_dtype"),
            model=entry,
            drafter_gib=drafter,
        ),
    )


def renderizar_modelos_por_gpu(
    con: Console, gpu_id: str, estado: EstadoLocal
) -> tuple[catalog.CompatibleSelection, dict[str, PerfilView]]:
    """Renderiza variantes compatíveis com uma GPU usando Rich em português."""
    gpu = catalog.gpu_by_id(gpu_id)
    selection = catalog.compatible_variants(
        gpu.id,
        config.drafter_gib_by_profile(),
        config.kv_cache_dtype_by_profile(),
    )
    modo = _modo_layout(con)

    bases = {pv.profile.id: pv for pv in listar_perfis_estruturados(estado)}
    perfis_por_id = {
        row.profile_id: _visao_otimizada(bases[row.profile_id], gpu, row)
        for row in selection.rows
        if row.profile_id and row.profile_id in bases
    }
    vram_txt = M.formatar_gib(gpu.vram_gib, aproximado=gpu.vram_approximate)
    con.print(f"Modelos compatíveis com {gpu.id} ({gpu.label} — {vram_txt})", style="bold cyan")
    largura = _largura_terminal(con)
    # Coluna própria só em terminal muito largo (>=160): abaixo disso o nome do
    # fornecedor entra como segunda linha da célula "Modelo", sem criar coluna.
    coluna_fornecedor = modo == "completo" and largura >= 160

    if modo == "cartoes":
        for idx, row in enumerate(selection.rows, 1):
            fam = M.nome_familia(row.model_id, row.model_id)
            var = M.rotulo_variante(row.model_id, row.variant_id, row.variant_label)
            ctx = M.formatar_contexto(row.context_served, row.runtime)
            mem = M.formatar_gib(row.required_gib, aproximado=True)
            perfil_txt = (
                f"{obter_simbolos(con).ok} pronta"
                if row.profile_id in perfis_por_id
                else "sem receita"
            )
            fornecedor_txt = M.fornecedor_resumo(
                catalog.model_by_id(row.model_id).provider,
                perfis_por_id[row.profile_id].pacote if row.profile_id in perfis_por_id else "",
            )
            linhas_corpo = [
                f"Memória: {mem}  |  Contexto: {ctx}",
                f"Receita: {perfil_txt}",
            ]
            if fornecedor_txt:
                linhas_corpo.insert(0, f"{M.ROTULO_FORNECEDOR}: {fornecedor_txt}")
            _painel(
                con,
                f"{idx}. {fam} — {var}",
                "\n".join(linhas_corpo),
                estilo="cyan",
                expand=True,
            )
    else:
        tabela = Table(
            box=box.SIMPLE,
            padding=(0, 1),
            header_style="bold cyan",
            show_edge=False,
            expand=False,
        )
        tabela.add_column("#", justify="right", style="dim", min_width=2, no_wrap=True)
        tabela.add_column("Modelo", overflow="fold")
        if coluna_fornecedor:
            tabela.add_column(M.COLUNA_FORNECEDOR, no_wrap=True)
        tabela.add_column("Variante", no_wrap=True)
        if modo == "completo":
            tabela.add_column("Tipo", no_wrap=True)
        tabela.add_column("Memória", justify="right", no_wrap=True)
        tabela.add_column("Contexto", no_wrap=True)
        tabela.add_column("Receita", no_wrap=True)

        for idx, row in enumerate(selection.rows, 1):
            fam = M.nome_familia(row.model_id, row.model_id)
            var = M.rotulo_variante(row.model_id, row.variant_id, row.variant_label)
            if modo == "compacto":
                var = (
                    var.replace(" (GGUF)", " GGUF")
                    .replace(" (AWQ)", " AWQ")
                    .replace(" (FP8)", " FP8")
                    .replace(" • ", " ")
                )
            ctx = M.formatar_contexto(row.context_served, row.runtime)
            mem = M.formatar_gib(row.required_gib, aproximado=True)
            sim = obter_simbolos(con)
            if modo == "compacto":
                perfil_txt = f"{sim.ok} sim" if row.profile_id in perfis_por_id else "não"
            else:
                perfil_txt = (
                    f"{sim.ok} pronta" if row.profile_id in perfis_por_id else "sem receita"
                )
            entry = catalog.model_by_id(row.model_id)
            pacote = (
                perfis_por_id[row.profile_id].pacote if row.profile_id in perfis_por_id else ""
            )
            fornecedor_txt = _fornecedor_em_tabela(
                entry.provider, pacote, largura, coluna_propria=coluna_fornecedor
            )
            fam_cell: Any = fam
            if not coluna_fornecedor and fornecedor_txt:
                fam_cell = Text(fam)
                fam_cell.append(f"\n{fornecedor_txt}", style="dim")
            cells: list[Any] = [str(idx), fam_cell]
            if coluna_fornecedor:
                cells.append(fornecedor_txt or "—")
            cells.append(var)
            if modo == "completo":
                tipo = _tipo_modelo(row.model_id, entry.runtime, entry.id in M.MODELOS_COM_VISAO)
                cells.append(tipo)
            cells.extend([mem, ctx, perfil_txt])
            tabela.add_row(*cells)
        con.print(tabela)

    con.print(
        f"Resumo: {M.formatar_numero(selection.compatible_count)} variante(s) compatível(eis); "
        f"{M.formatar_numero(selection.dropped_for_memory)} descartada(s) por falta de VRAM.",
        style="dim",
    )
    _renderizar_glossario(
        con, ["VRAM (~)", "Contexto", "GGUF", "AWQ", "Fornecedor", "Publicado por"]
    )
    return selection, perfis_por_id


# ---------------------------------------------------------------------------
# Fluxos interativos de cada ação (P4, P5, P6, P10, P11, D4, D5, D6)
# ---------------------------------------------------------------------------


def _mostrar_resultado(
    con: Console,
    acao_id: str,
    *,
    titulo_ok: str,
    linhas_detalhe: Sequence[str] = (),
    duracao_s: float = 0.0,
    kwargs_cli: dict[str, Any] | None = None,
    detalhes_tecnicos: str = "",
) -> None:
    sim = obter_simbolos(con)
    con.print()
    cab = Text()
    cab.append(f"{sim.ok} {titulo_ok}", style="bold green")
    if duracao_s >= 2.0:
        cab.append(f"  ({duracao_s:.1f}s)", style="dim")
    con.print(cab)
    for linha in linhas_detalhe:
        con.print(f"  {sim.bullet} {linha}")
    if detalhes_tecnicos.strip():
        con.print()
        _painel(
            con,
            M.DETALHES_TECNICOS_TITULO,
            Text(detalhes_tecnicos.strip(), style="dim"),
            estilo="dim",
        )
    con.print()
    if acao_id == "harness":
        con.print(
            "Dica na CLI: byom up não altera o harness; aplique as mudanças por aqui "
            "e reinicie o agente",
            style="dim",
        )
    else:
        con.print(
            M.EQUIVALENTE_CLI.format(comando=_comando_equivalente(acao_id, kwargs_cli)),
            style="dim",
        )


def _escolher_gpu(con: Console, estado: EstadoLocal) -> str:
    import questionary

    views = listar_gpus_estruturadas()
    if not views:
        raise ValueError(_erro("vazio", origem="catálogo de GPUs"))
    escolhas = [
        questionary.Choice(
            title=(
                f"{gv.gpu.id} ({gv.gpu.label}) — "
                f"{M.formatar_gib(gv.gpu.vram_gib, aproximado=gv.gpu.vram_approximate)} • "
                f"{gv.compativeis} modelo(s)"
            ),
            value=gv.gpu.id,
        )
        for gv in views
    ]
    escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__voltar__"))
    escolha = questionary.select(
        M.SELECAO_GPU,
        choices=escolhas,
        use_search_filter=True,
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_SELECAO,
    ).ask()
    if escolha is None:
        raise KeyboardInterrupt
    return str(escolha)


def _aplicar_perfil_interativo(
    con: Console,
    item: PerfilView,
    *,
    pedir_confirmacao: bool = True,
    gpu_id: str | None = None,
    max_model_len: int | None = None,
) -> tuple[bool, float]:
    """Aplica um perfil em config.toml; com `gpu_id`, fixa essa GPU por último.

    `apply_profile` copia `profile.settings`, que inclui `gpu`/`gpu_high_mem`.
    Quando o usuário escolheu a GPU no caminho GPU + modelo, essa escolha
    sobrescreve o que o perfil declara, e `max_model_len` sobrescreve a janela
    fixa do perfil com o valor otimizado para a GPU. O par precisa passar por
    `config.check_compatibility` antes de ser gravado.
    """
    p = item.profile
    gpu = catalog.gpu_by_id(gpu_id) if gpu_id else None
    alvo = f"'{item.familia} — {item.variante_curta}'"
    if pedir_confirmacao:
        _mostrar_pre_acao(con, "configure")
        origem = f"{gpu.id} + {alvo}" if gpu else alvo
        if not _confirmar("configure", pergunta=f"Aplicar {origem} em config.toml?", default=True):
            return False, 0.0

    inicio = time.monotonic()
    state, erro_estado = _ler_estado_ou_erro()
    if erro_estado:
        # Pode haver GPU alocada sem registro: nada é gravado antes de o
        # usuário conferir o painel do Colab.
        _renderizar_erro_estado(con, erro_estado)
        return False, time.monotonic() - inicio
    if state is not None:
        _renderizar_erro(
            con,
            f"Existe uma sessão ativa ({state.session}).",
            "Não é permitido trocar de perfil enquanto uma VM está alocada no Colab.",
            "Encerre a sessão ativa antes de selecionar outro perfil.",
        )
        return False, time.monotonic() - inicio

    try:
        cfg = _carregar_config(con)
    except _ErroEtapa as exc:
        _renderizar_erro(
            con, exc.falha, exc.causa, exc.acao, detalhes_tecnicos=exc.detalhes_tecnicos
        )
        return False, time.monotonic() - inicio
    config.apply_profile(cfg, p.id)
    if max_model_len is not None:
        cfg.max_model_len = max_model_len
    fit: catalog.CompatibilityResult | None = None
    if gpu is not None:
        cfg.gpu, cfg.gpu_high_mem = catalog.colab_settings_for_gpu(gpu.id)
        try:
            fit = config.check_compatibility(cfg)
        except ValueError as exc:
            _renderizar_erro(
                con,
                f"{gpu.id} + '{item.familia} — {item.variante_curta}' não é um par válido.",
                str(exc),
                "Escolha outro modelo ou outra GPU.",
                detalhes_tecnicos=str(exc),
            )
            return False, time.monotonic() - inicio
        if not fit.fits:
            _renderizar_erro(
                con,
                f"'{item.familia} — {item.variante_curta}' não cabe em {gpu.id}.",
                fit.reason,
                "Escolha um modelo compatível com esta GPU ou volte e escolha outra GPU.",
            )
            return False, time.monotonic() - inicio

    caminho = config.save_config(cfg)
    duracao = time.monotonic() - inicio
    memoria = "memória estendida" if cfg.gpu_high_mem else "memória padrão"

    detalhes = [
        f"Modelo ativo: {item.familia} — {item.variante_curta}",
        f"GPU padrão: {cfg.gpu} ({memoria})",
        f"Contexto servido: {M.formatar_contexto_detalhe(cfg.max_model_len, cfg.runtime)}",
    ]
    if fit is not None:
        detalhes.append(
            f"Compatível: {M.formatar_gib(fit.required_gib, aproximado=True)} necessários "
            f"de {M.formatar_gib(fit.available_gib)} disponíveis em {fit.gpu_id}"
        )
    detalhes.append(f"Arquivo salvo: {M.encurtar_caminho(caminho)}")
    if p.runtime not in catalog.NON_CHAT_RUNTIMES:
        detalhes.append(f"No OpenCode, use o modelo: {p.opencode_model}")
    _mostrar_resultado(
        con,
        "configure",
        titulo_ok="Modelo selecionado",
        linhas_detalhe=detalhes,
        duracao_s=duracao,
        kwargs_cli={"profile_id": p.id},
    )
    return True, duracao


def _executar_init(con: Console, cli: Any, estado: EstadoLocal) -> str:
    renderizar_cabecalho(con, estado, subtela=M.ACOES["init"][0])
    _mostrar_pre_acao(con, "init")
    if not _confirmar("init", default=True):
        return "menu"

    etapas = [
        "Verificando cliente ssh",
        "Verificando CLI do Colab",
        "Verificando login no Colab",
        "Preparando chave SSH",
        "Salvando configuração local",
    ]
    with ExecutorEtapas(con, etapas) as exec_etapas:
        # 1. ssh
        exec_etapas.iniciar(0)
        ssh_path = cli.shutil.which("ssh")
        if ssh_path is None:
            exec_etapas.falhar(0, "não encontrado no PATH")
            exec_etapas.registrar_log("shutil.which('ssh') -> None")
            det = "\n".join(exec_etapas.detalhes_tecnicos)
            raise _ErroEtapa(
                "O cliente `ssh` não foi encontrado no PATH.",
                "O OpenSSH client não está instalado ou não está disponível no PATH do sistema.",
                "Instale o cliente OpenSSH (ex.: `sudo apt install openssh-client`) "
                "e tente novamente.",
                detalhes_tecnicos=det,
            )
        exec_etapas.concluir(0, M.encurtar_caminho(ssh_path))

        # 2. colab version
        exec_etapas.iniciar(1)
        try:
            versao_bruta = cli.colab.version()
            exec_etapas.registrar_log(f"colab --version -> {versao_bruta}")
        except cli.colab.ColabNotInstalled as exc:
            exec_etapas.falhar(1, "não instalada")
            exec_etapas.registrar_log(str(exc))
            raise _ErroEtapa(
                "A CLI oficial do Colab (`colab`) não está instalada.",
                "O pacote `google-colab-cli` não foi encontrado no PATH.",
                "Instale com `uv tool install google-colab-cli` e tente novamente.",
                detalhes_tecnicos="\n".join(exec_etapas.detalhes_tecnicos),
            ) from exc
        except cli.colab.ColabCliError as exc:
            exec_etapas.falhar(1, "falha ao consultar")
            exec_etapas.registrar_log(str(exc))
            raise _ErroEtapa(
                "Não foi possível consultar a CLI do Colab.",
                "A execução de `colab --version` retornou erro.",
                "Verifique a instalação do `google-colab-cli`.",
                detalhes_tecnicos="\n".join(exec_etapas.detalhes_tecnicos),
            ) from exc
        exec_etapas.concluir(1, _extrair_versao_colab(versao_bruta))

        # 3. colab login
        exec_etapas.iniciar(2)
        proc = cli.colab.run(["sessions"], check=False)
        for texto in (getattr(proc, "stdout", ""), getattr(proc, "stderr", "")):
            if texto:
                exec_etapas.registrar_log(texto)
        if proc.returncode != 0:
            exec_etapas.falhar(2, "não autenticado")
            raise _ErroEtapa(
                "A CLI do Colab ainda não está autenticada.",
                "Nenhuma credencial válida foi encontrada ao executar `colab sessions`.",
                "Execute `colab sessions` no terminal, conclua o login no navegador "
                "e tente novamente.",
                detalhes_tecnicos="\n".join(exec_etapas.detalhes_tecnicos),
            )
        exec_etapas.concluir(2, "autenticado")

        # 4. ssh key
        exec_etapas.iniciar(3)
        try:
            cfg = _carregar_config(con)
        except _ErroEtapa:
            exec_etapas.falhar(3, "config.toml inválido")
            raise
        criou_chave = False
        if not cfg.ssh_key_path.exists():
            cfg.ssh_key_path.parent.mkdir(parents=True, exist_ok=True)
            res = cli.subprocess.run(
                [
                    "ssh-keygen",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    "byom",
                    "-f",
                    str(cfg.ssh_key_path),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            for texto in (getattr(res, "stdout", ""), getattr(res, "stderr", "")):
                if texto:
                    exec_etapas.registrar_log(texto)
            if cfg.ssh_key_path.exists():
                cfg.ssh_key_path.chmod(0o600)
            criou_chave = True
            exec_etapas.concluir(3, f"criada em {M.encurtar_caminho(cfg.ssh_key_path)}")
        else:
            problema = cli.remote.validate_ssh_key(cfg.ssh_key_path)
            if problema:
                exec_etapas.falhar(3, "chave inválida")
                raise _ErroEtapa(
                    "A chave SSH existente não é válida.",
                    problema[0].upper() + problema[1:] + ".",
                    f"Renomeie ou apague {M.encurtar_caminho(cfg.ssh_key_path)} e rode "
                    "'Preparar ambiente local' de novo para gerar uma chave nova.",
                    detalhes_tecnicos="\n".join(exec_etapas.detalhes_tecnicos),
                )
            exec_etapas.registrar_log(f"Chave existente reutilizada: {cfg.ssh_key_path}")
            exec_etapas.concluir(3, f"já existente em {M.encurtar_caminho(cfg.ssh_key_path)}")

        # 5. save config
        exec_etapas.iniciar(4)
        caminho_cfg = config.save_config(cfg)
        exec_etapas.concluir(4, M.encurtar_caminho(caminho_cfg))

    duracao = exec_etapas.duracao_total()
    detalhes = [
        f"Chave SSH {'criada' if criou_chave else 'pronta'}: "
        f"{M.encurtar_caminho(cfg.ssh_key_path)}",
        f"Configuração salva em: {M.encurtar_caminho(caminho_cfg)}",
    ]
    _mostrar_resultado(
        con,
        "init",
        titulo_ok="Ambiente local pronto",
        linhas_detalhe=detalhes,
        duracao_s=duracao,
    )
    novo_estado = ler_estado_local()
    return _perguntar_proximo_passo("init", novo_estado)


def _troca_bloqueada_por_sessao(con: Console) -> str | None:
    """Devolve o destino quando a troca é bloqueada; None quando é permitida.

    Lê o `state.json` de verdade: a barra de estado marca `sessao_ativa=False`
    quando o arquivo está ilegível, e liberar a troca nesse caso esconderia
    uma VM possivelmente alocada.
    """
    state, erro_estado = _ler_estado_ou_erro()
    if erro_estado:
        _renderizar_erro_estado(con, erro_estado)
        return "menu"
    if state is None:
        return None
    _painel(
        con,
        "Sessão ativa encontrada",
        f"A sessão '{state.session}' está ativa no momento.\n"
        "É necessário encerrá-la antes de trocar o perfil de modelo.",
        estilo="yellow",
    )
    if _confirmar(
        "down", pergunta="Deseja ir para 'Encerrar sessão no Colab' agora?", default=False
    ):
        return "acao:down"
    return "menu"


def _renderizar_par_gpu_modelo(con: Console, gpu: catalog.Gpu, item: PerfilView) -> None:
    """Mostra o par que será gravado, incluindo o mapeamento do catálogo para o config.toml."""
    sim = obter_simbolos(con)
    gpu_cfg, high_mem = catalog.colab_settings_for_gpu(gpu.id)
    memoria = f"pesos {M.formatar_gib(item.pesos_gib)}"
    if item.visao_gib:
        memoria += f" + visão {M.formatar_gib(item.visao_gib)}"
    memoria += f" + motor {M.formatar_gib(item.runtime_gib)}"
    if item.overhead_gib:
        memoria += f" + pipeline {M.formatar_gib(item.overhead_gib)}"
    if item.drafter_gib:
        memoria += f" + drafter {M.formatar_gib(item.drafter_gib)}"
    if catalog.has_kv_cache(item.profile.runtime):
        memoria += f" + cache KV {M.formatar_gib(item.kv_gib)} ({item.kv_dtype})"

    corpo = Text()
    corpo.append("GPU: ", style="bold cyan")
    corpo.append(
        f"{gpu.id} ({gpu.label}) {sim.bullet} "
        f"{M.formatar_gib(gpu.vram_gib, aproximado=gpu.vram_approximate)}\n"
    )
    corpo.append("Modelo: ", style="bold cyan")
    corpo.append(f"{item.familia} — {item.variante_curta}\n")
    corpo.append("Contexto servido: ", style="bold cyan")
    corpo.append(f"{M.formatar_contexto_detalhe(item.contexto_servido, item.profile.runtime)}\n")
    corpo.append("Memória estimada: ", style="bold cyan")
    corpo.append(f"{M.formatar_gib(item.total_gib, aproximado=True)} ({memoria})\n")
    corpo.append("config.toml: ", style="bold cyan")
    corpo.append(f'gpu = "{gpu_cfg}"  {sim.barra}  gpu_high_mem = {str(high_mem).lower()}')
    _painel(con, "GPU + modelo escolhidos", corpo, estilo="cyan", expand=True)


def _escolher_modelo_para_gpu(con: Console, estado: EstadoLocal, gpu_id: str) -> str:
    """Lista os modelos compatíveis e grava o par escolhido; devolve o destino da tela."""
    import questionary

    gpu = catalog.gpu_by_id(gpu_id)
    while True:
        renderizar_cabecalho(con, estado, subtela=f"Modelos compatíveis com {gpu.id}")
        con.print(M.NADA_GRAVADO_ATE_CONFIRMAR, style="dim")
        con.print()
        selection, perfis_por_id = renderizar_modelos_por_gpu(con, gpu.id, estado)
        con.print()

        escolhas: list[Any] = []
        for row in selection.rows:
            pv = perfis_por_id.get(row.profile_id) if row.profile_id else None
            if pv is None:
                continue
            escolhas.append(
                questionary.Choice(
                    title=f"{pv.familia} — {pv.variante_curta} ({pv.contexto_curto})",
                    value=pv,
                )
            )
        if not escolhas:
            _renderizar_erro(
                con,
                f"Nenhum modelo compatível com {gpu.id} tem receita de execução.",
                "As variantes que cabem nesta GPU não têm perfil em config.available_profiles().",
                "Escolha outra GPU.",
            )
            con.print()
            escolha_vazio = questionary.select(
                "E agora?",
                choices=[
                    questionary.Choice(title="Escolher outra GPU", value="outra_gpu"),
                    questionary.Choice(title="Voltar ao menu principal", value="menu"),
                ],
                use_jk_keys=False,
                style=_estilo_select(),
                instruction=M.TECLAS_DETALHE,
            ).ask()
            if escolha_vazio is None or escolha_vazio == "menu":
                return "menu"
            return "outra_gpu"

        escolhas.append(questionary.Choice(title="Escolher outra GPU", value="__outra_gpu__"))
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__voltar__"))
        escolha = questionary.select(
            M.SELECAO_MODELO_GPU,
            choices=escolhas,
            use_search_filter=True,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_SELECAO,
        ).ask()
        if escolha is None or escolha == "__voltar__":
            return "menu"
        if escolha == "__outra_gpu__":
            return "outra_gpu"
        item: PerfilView = escolha

        renderizar_cabecalho(con, estado, subtela="Confirmar GPU e modelo")
        _renderizar_par_gpu_modelo(con, gpu, item)
        con.print()
        escolha_par = questionary.select(
            "Gravar este par em config.toml?",
            choices=[
                questionary.Choice(title=M.USAR_PAR_GPU_MODELO, value="usar"),
                questionary.Choice(title="Escolher outro modelo", value="modelo"),
                questionary.Choice(title="Voltar ao menu principal", value="menu"),
            ],
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_DETALHE,
        ).ask()
        if escolha_par is None or escolha_par == "menu":
            return "menu"
        if escolha_par == "modelo":
            continue

        ok, _ = _aplicar_perfil_interativo(
            con,
            item,
            pedir_confirmacao=True,
            gpu_id=gpu.id,
            max_model_len=item.contexto_servido,
        )
        if not ok:
            _aguardar_enter(con)
            continue
        return _perguntar_proximo_passo("configure", ler_estado_local())


def _rows_para_gpu(tarefa_id: str, gpu_id: str) -> list[catalog.CompatibleVariant]:
    selection = catalog.compatible_variants(
        gpu_id,
        config.drafter_gib_by_profile(),
        config.kv_cache_dtype_by_profile(),
    )
    # O fluxo guiado termina em `_aplicar_perfil_interativo`: sem profile_id
    # não há receita para gravar. A CLI `byom models` continua mostrando essas
    # variantes; a TUI não oferece um beco sem saída.
    return [
        row for row in tasks.rows_para_tarefa(tarefa_id, selection.rows) if row.profile_id
    ]


def _perfil_view_para_row(
    estado: EstadoLocal, gpu: catalog.Gpu, row: catalog.CompatibleVariant
) -> PerfilView:
    bases = {item.profile.id: item for item in listar_perfis_estruturados(estado)}
    base = bases.get(row.profile_id)
    if base is None:
        raise _ErroEtapa(
            "Este modelo não tem uma receita de execução.",
            f"O perfil {row.profile_id or '(vazio)'} não aparece em config.available_profiles().",
            "Escolha outro modelo ou atualize o byom.",
        )
    return _visao_otimizada(base, gpu, row)


def _renderizar_gpus_tarefa(con: Console, estado: EstadoLocal, tarefa: tasks.Tarefa) -> list[Any]:
    """Renderiza GPUs com contagem de opções da tarefa e devolve as escolhas."""
    import questionary

    sim = obter_simbolos(con)
    escolhas: list[Any] = []
    con.print(f"Tarefa: {tarefa.titulo}", style="bold cyan")
    con.print(tarefa.descricao)
    con.print()
    con.print("GPUs do catálogo (a disponibilidade real é confirmada na alocação).", style="dim")
    con.print()
    for gpu in catalog.GPUS:
        rows = _rows_para_gpu(tarefa.id, gpu.id)
        modelos = len({row.model_id for row in rows})
        quantizacoes = len(rows)
        vram = M.formatar_gib(gpu.vram_gib, aproximado=gpu.vram_approximate)
        marca = f" {sim.estrela} configurada" if gpu.id == estado.gpu_id else ""
        titulo = (
            f"{gpu.id} ({gpu.label}) — {vram} • "
            f"{modelos} modelo(s) / {quantizacoes} quantização(ões){marca}"
        )
        descricao = (
            "Sem modelo compatível com esta tarefa."
            if not rows
            else "Maior contexto/receita disponível para esta GPU."
        )
        escolhas.append(
            questionary.Choice(
                title=titulo,
                value=gpu.id,
                description=descricao,
                disabled=None if rows else "nenhum modelo desta tarefa cabe na GPU",
            )
        )
    escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__voltar__"))
    return escolhas


def _executar_gpu_tarefa(con: Console, estado: EstadoLocal, tarefa: tasks.Tarefa) -> str:
    import questionary

    while True:
        renderizar_cabecalho(con, estado, subtela=f"GPU — {tarefa.titulo}")
        try:
            escolha = questionary.select(
                "Escolha a GPU:",
                choices=_renderizar_gpus_tarefa(con, estado, tarefa),
                use_search_filter=True,
                use_jk_keys=False,
                style=_estilo_select(),
                instruction=M.TECLAS_SELECAO,
            ).ask()
        except KeyboardInterrupt:
            return "menu"
        if escolha is None or escolha == "__voltar__":
            return "menu"
        destino = _executar_familia_tarefa(con, estado, tarefa, str(escolha))
        if destino == "outra_gpu":
            continue
        return destino


def _executar_familia_tarefa(
    con: Console, estado: EstadoLocal, tarefa: tasks.Tarefa, gpu_id: str
) -> str:
    import questionary

    gpu = catalog.gpu_by_id(gpu_id)
    while True:
        renderizar_cabecalho(con, estado, subtela=f"Família — {tarefa.titulo} • {gpu.id}")
        rows = _rows_para_gpu(tarefa.id, gpu.id)
        familias = tasks.agrupar_por_familia(rows)
        con.print(f"Famílias com opções para {tarefa.titulo} em {gpu.id}", style="bold cyan")
        con.print(
            "Família é o fornecedor/linha do modelo. Escolha uma para ver os modelos.",
            style="dim",
        )
        con.print()
        if not familias:
            _painel(
                con,
                "Nenhum modelo compatível",
                f"Não há modelo de {tarefa.titulo} com receita para {gpu.id}.\n"
                "Volte e escolha outra GPU ou outra tarefa.",
                estilo="yellow",
            )
            escolha = questionary.select(
                "E agora?",
                choices=[
                    questionary.Choice(title="Escolher outra GPU", value="gpu"),
                    questionary.Choice(title="Voltar ao menu principal", value="menu"),
                ],
                use_jk_keys=False,
                style=_estilo_select(),
                instruction=M.TECLAS_DETALHE,
            ).ask()
            return "outra_gpu" if escolha == "gpu" else "menu"
        escolhas: list[Any] = []
        for familia, itens in familias.items():
            modelos = tasks.agrupar_por_modelo(itens)
            nomes = ", ".join(
                catalog.model_by_id(model_id).name for model_id in modelos
            )
            escolhas.append(
                questionary.Choice(
                    title=f"{familia} — {len(modelos)} modelo(s) / {len(itens)} opção(ões)",
                    value=familia,
                    description=nomes,
                )
            )
        escolhas.append(questionary.Choice(title="Escolher outra GPU", value="__gpu__"))
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__menu__"))
        escolha = questionary.select(
            "Escolha a família:",
            choices=escolhas,
            use_search_filter=True,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_SELECAO,
        ).ask()
        if escolha is None or escolha == "__menu__":
            return "menu"
        if escolha == "__gpu__":
            return "outra_gpu"
        destino = _executar_modelo_tarefa(con, estado, tarefa, gpu, str(escolha))
        if destino == "lista":
            continue
        return destino


def _executar_modelo_tarefa(
    con: Console,
    estado: EstadoLocal,
    tarefa: tasks.Tarefa,
    gpu: catalog.Gpu,
    familia: str,
) -> str:
    import questionary

    while True:
        renderizar_cabecalho(con, estado, subtela=f"Modelo — {familia} • {gpu.id}")
        rows = [
            row
            for row in _rows_para_gpu(tarefa.id, gpu.id)
            if tasks.familia_de(row) == familia
        ]
        modelos = tasks.agrupar_por_modelo(rows)
        con.print(f"Modelos de {familia} para {tarefa.titulo} em {gpu.id}", style="bold cyan")
        con.print("Escolha um modelo; a próxima tela mostra quantização, engine e contexto.")
        con.print()
        escolhas: list[Any] = []
        for model_id, itens in sorted(modelos.items(), key=lambda item: item[0]):
            model = catalog.model_by_id(model_id)
            recomendado = tasks.recomendado(itens, gpu.id)
            contexto = M.formatar_contexto(recomendado.context_served, recomendado.runtime)
            escolhas.append(
                questionary.Choice(
                    title=(
                        f"{model.name} — {len(itens)} quantização(ões) • "
                        f"recomendado: {M.rotulo_variante(model_id, recomendado.variant_id)}"
                    ),
                    value=model_id,
                    description=f"{model.provider} • contexto recomendado: {contexto}",
                )
            )
        escolhas.append(questionary.Choice(title="Voltar às famílias", value="__voltar__"))
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__menu__"))
        escolha = questionary.select(
            "Escolha o modelo:",
            choices=escolhas,
            use_search_filter=True,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_SELECAO,
        ).ask()
        if escolha is None or escolha == "__menu__":
            return "menu"
        if escolha == "__voltar__":
            return "lista"
        destino = _executar_detalhe_tarefa(
            con, estado, tarefa, gpu, str(escolha), rows
        )
        if destino == "lista":
            continue
        return destino


def _renderizar_detalhe_tarefa(
    con: Console,
    view: PerfilView,
    gpu: catalog.Gpu,
    tarefa: tasks.Tarefa,
    row: catalog.CompatibleVariant,
    opcoes: list[catalog.CompatibleVariant],
) -> None:
    sim = obter_simbolos(con)
    p = view.profile
    model = catalog.model_by_id(row.model_id)
    titulo = f"{model.name} — {M.rotulo_variante(row.model_id, row.variant_id)}"
    corpo = Text()
    corpo.append("Tarefa: ", style="bold cyan")
    corpo.append(f"{tarefa.titulo}\n")
    corpo.append("Engine: ", style="bold cyan")
    corpo.append(f"{view.runtime_nome} ({p.runtime})\n")
    corpo.append("Fornecedor: ", style="bold cyan")
    corpo.append(f"{view.fornecedor or 'não documentado'}")
    if view.pacote:
        corpo.append(f"  {sim.bullet}  Pacote: {view.pacote}")
    corpo.append("\nGPU: ", style="bold cyan")
    corpo.append(f"{gpu.id} ({gpu.label})\n")
    corpo.append("Pesos: ", style="bold cyan")
    corpo.append(f"{M.formatar_gib(view.pesos_gib)}")
    if view.visao_gib:
        corpo.append(f" + visão {M.formatar_gib(view.visao_gib)}")
    corpo.append(f" + motor {M.formatar_gib(view.runtime_gib)}")
    if view.overhead_gib:
        corpo.append(f" + pipeline {M.formatar_gib(view.overhead_gib)}")
    if view.drafter_gib:
        corpo.append(f" + drafter {M.formatar_gib(view.drafter_gib)}")
    if catalog.has_kv_cache(p.runtime):
        corpo.append(f" + KV {M.formatar_gib(view.kv_gib)} ({view.kv_dtype})")
    corpo.append(f"\nVRAM total estimada: {M.formatar_gib(view.total_gib)}\n")
    corpo.append("Contexto documentado: ", style="bold cyan")
    corpo.append(f"{M.formatar_contexto_detalhe(view.contexto_doc, p.runtime)}\n")
    corpo.append("Contexto servido nesta GPU: ", style="bold cyan")
    corpo.append(f"{M.formatar_contexto_detalhe(view.contexto_servido, p.runtime)}\n")
    original = p.settings.get("max_model_len")
    if isinstance(original, int) and original != view.contexto_servido:
        corpo.append("Perfil original: ", style="bold cyan")
        corpo.append(f"{M.formatar_contexto_detalhe(original, p.runtime)} ")
        corpo.append("(ampliado pela VRAM disponível)\n", style="dim")
    corpo.append("Por que este contexto: ", style="bold cyan")
    corpo.append(f"{view.motivo_contexto}\n")
    if view.kv_fonte:
        corpo.append(f"KV: {view.kv_fonte}\n")
    revisoes = list(p.model_repositories().items())
    if revisoes:
        corpo.append("Revisões fixadas: ", style="bold cyan")
        corpo.append(", ".join(f"{repo} @ {sha[:12]}" for repo, sha in revisoes[:3]))
        if len(revisoes) > 3:
            corpo.append(f" (+{len(revisoes) - 3})")
        corpo.append("\n")
    _painel(con, titulo, corpo, estilo="cyan", expand=True)
    recomendado = tasks.recomendado(opcoes, gpu.id)
    con.print("Quantizações disponíveis nesta GPU:", style="bold")
    for opcao in opcoes:
        marca = "*" if opcao == recomendado else " "
        atual = ">" if opcao == row else " "
        con.print(
            f"  {atual}{marca} {M.rotulo_variante(opcao.model_id, opcao.variant_id)}"
            f"  |  {M.formatar_gib(opcao.required_gib, aproximado=True)}"
            f"  |  {M.formatar_contexto(opcao.context_served, opcao.runtime)}",
            style="green" if opcao == row else "",
        )
    con.print("  * recomendado; > selecionado", style="dim")
    con.print()
    if view.descricao:
        con.print(view.descricao)
        con.print()
    for nota in view.notas:
        con.print(f"  {sim.bullet} {nota}", style="dim")
    if view.notas:
        con.print()
    con.print("O que acontece ao iniciar:", style="bold")
    for item in M.O_QUE_VAI_ACONTECER["up"]:
        con.print(f"  {sim.bullet} {item}")


def _executar_detalhe_tarefa(
    con: Console,
    estado: EstadoLocal,
    tarefa: tasks.Tarefa,
    gpu: catalog.Gpu,
    model_id: str,
    rows: list[catalog.CompatibleVariant],
) -> str:
    import questionary

    opcoes = [row for row in rows if row.model_id == model_id]
    if not opcoes:
        _renderizar_erro(
            con,
            "Modelo sem opção compatível.",
            f"Não há variante de {model_id} para {gpu.id}.",
            "Volte e escolha outro modelo ou outra GPU.",
        )
        _aguardar_enter(con)
        return "lista"

    escolhido = tasks.recomendado(opcoes, gpu.id)
    while True:
        try:
            view = _perfil_view_para_row(estado, gpu, escolhido)
        except _ErroEtapa as exc:
            _renderizar_erro(con, exc.falha, exc.causa, exc.acao)
            _aguardar_enter(con)
            return "lista"
        model = catalog.model_by_id(escolhido.model_id)
        renderizar_cabecalho(con, estado, subtela=f"Detalhes — {model.name}")
        _renderizar_detalhe_tarefa(con, view, gpu, tarefa, escolhido, opcoes)
        con.print()
        escolhas: list[Any] = [
            questionary.Choice(title="Usar este modelo", value="usar"),
        ]
        if len(opcoes) > 1:
            escolhas.append(
                questionary.Choice(title="Trocar quantização", value="trocar")
            )
        escolhas.append(questionary.Choice(title="Voltar aos modelos", value="voltar"))
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="menu"))
        escolha = questionary.select(
            "O que deseja fazer?",
            choices=escolhas,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_DETALHE,
        ).ask()
        if escolha is None or escolha == "menu":
            return "menu"
        if escolha == "voltar":
            return "lista"
        if escolha == "trocar":
            escolha_var = questionary.select(
                "Escolha a quantização:",
                choices=[
                    questionary.Choice(
                        title=(
                            f"{M.rotulo_variante(row.model_id, row.variant_id)} — "
                            f"{M.formatar_gib(row.required_gib, aproximado=True)}"
                        ),
                        value=row,
                        description=(
                            f"{row.runtime} • contexto "
                            f"{M.formatar_contexto(row.context_served, row.runtime)}"
                        ),
                    )
                    for row in opcoes
                ],
                use_jk_keys=False,
                style=_estilo_select(),
                instruction=M.TECLAS_SELECAO,
            ).ask()
            if escolha_var is not None:
                escolhido = escolha_var
            continue
        ok, _ = _aplicar_perfil_interativo(
            con,
            view,
            pedir_confirmacao=True,
            gpu_id=gpu.id,
            max_model_len=view.contexto_servido,
        )
        if not ok:
            _aguardar_enter(con)
            continue
        return _perguntar_proximo_passo("configure", ler_estado_local())


def _executar_selecionar_tarefa(con: Console, estado: EstadoLocal) -> str:
    import questionary

    if not estado.ambiente_configurado:
        _painel(
            con,
            "Ambiente ainda não preparado",
            "Prepare o ambiente local (ssh/Colab) antes de escolher tarefa e modelo.",
            estilo="yellow",
        )
        _aguardar_enter(con)
        return "menu"
    bloqueio = _troca_bloqueada_por_sessao(con)
    if bloqueio:
        return bloqueio
    while True:
        renderizar_cabecalho(con, estado, subtela=M.ACOES["selecionar_tarefa"][0])
        con.print("O que você quer fazer?", style="bold cyan")
        con.print(
            "A tarefa filtra as GPUs e os modelos. Nada é gravado até você confirmar.",
            style="dim",
        )
        con.print()
        escolhas = [
            questionary.Choice(
                title=tarefa.titulo,
                value=tarefa.id,
                description=tarefa.descricao,
                disabled=None if tarefa.disponivel else tarefa.motivo,
            )
            for tarefa in tasks.TAREFAS
        ]
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__menu__"))
        escolha = questionary.select(
            M.MENU_PERGUNTA,
            choices=escolhas,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_SELECAO,
        ).ask()
        if escolha is None or escolha == "__menu__":
            return "menu"
        tarefa = tasks.tarefa_por_id(str(escolha))
        if not tarefa.disponivel:
            _painel(con, "Tarefa indisponível", tarefa.motivo, estilo="yellow")
            _aguardar_enter(con)
            continue
        destino = _executar_gpu_tarefa(con, estado, tarefa)
        if destino == "menu":
            return "menu"
        return destino


def _executar_gpu_modelo(con: Console, estado: EstadoLocal) -> str:
    """Caminho GPU + modelo: escolhe a GPU, o modelo compatível e confirma o par."""
    renderizar_cabecalho(con, estado, subtela=M.ACOES["selecionar_gpu"][0])
    bloqueio = _troca_bloqueada_por_sessao(con)
    if bloqueio:
        return bloqueio

    while True:
        renderizar_cabecalho(con, estado, subtela=M.ACOES["selecionar_gpu"][0])
        # Esta tela termina gravando o par GPU + modelo: não é somente leitura.
        con.print(M.NADA_GRAVADO_ATE_CONFIRMAR, style="dim")
        con.print()
        renderizar_gpus(con, estado)
        con.print()
        try:
            gpu_id = _escolher_gpu(con, estado)
        except KeyboardInterrupt:
            return "menu"
        if gpu_id == "__voltar__":
            return "menu"
        destino = _escolher_modelo_para_gpu(con, ler_estado_local(), gpu_id)
        if destino == "outra_gpu":
            continue
        if destino == "lista":
            # "Voltar para a lista" no detalhe do perfil recua para a lista de GPUs.
            continue
        return destino


def renderizar_instrucoes_harness(
    con: Console, harness_id: str, cfg: config.Config, estado: EstadoLocal
) -> None:
    """Renderiza instruções manuais e dados da API para o harness escolhido."""
    import json

    sim = obter_simbolos(con)
    base_url = f"http://127.0.0.1:{cfg.proxy_port}/v1"
    perfil_obj = None
    if cfg.profile:
        try:
            perfil_obj = config.load_profile(cfg.profile)
        except ValueError:
            perfil_obj = None
    perfil_id = perfil_obj.id if perfil_obj else cfg.served_model_name
    perfil_nome = perfil_obj.name if perfil_obj else cfg.served_model_name
    output_limit = perfil_obj.opencode_output_limit if perfil_obj else 8192
    opencode_model = f"byom/{perfil_id}"
    tool_call = bool(cfg.enable_auto_tool_choice)
    estado_sessao = (
        f"{sim.ok} ativa ({estado.sessao_nome})"
        if estado.sessao_ativa
        else f"{sim.pendente} inativa (inicie pela opção {M.ATALHOS_MENU['up']} antes de usar)"
    )

    resumo = Text()
    resumo.append("Endpoint da API: ", style="bold cyan")
    resumo.append(f"{base_url}\n")
    resumo.append("Modelo servido: ", style="bold cyan")
    resumo.append(f"{cfg.served_model_name}  {sim.barra}  Contexto: {cfg.max_model_len}\n")
    resumo.append("Sessão no Colab: ", style="bold cyan")
    resumo.append(estado_sessao)
    _painel(con, "Dados da conexão local", resumo, estilo="cyan", expand=True)

    if harness_id == "opencode":
        # Caminho para exibir: um `.jsonc` é alvo válido de instrução manual,
        # mesmo que o sync automático se recuse a reescrevê-lo.
        caminho = M.encurtar_caminho(opencode.config_path())
        bloco = json.dumps(
            {
                "model": opencode_model,
                "provider": {
                    "byom": {
                        "npm": "@ai-sdk/openai-compatible",
                        "name": "BYOM Colab",
                        "options": {
                            "baseURL": base_url,
                            "modelsDiscovery": {
                                "enabled": True,
                                "modelInfoFormat": "vllm",
                            },
                        },
                        "models": {
                            perfil_id: {
                                "id": cfg.served_model_name,
                                "name": perfil_nome,
                                "limit": {
                                    "context": cfg.max_model_len,
                                    "output": output_limit,
                                },
                                "tool_call": tool_call,
                            }
                        },
                    }
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        instrucoes = (
            f"Arquivo de configuração: {caminho}\n\n"
            "Passo a passo para configurar manualmente:\n"
            f"  1. Abra o arquivo {caminho}.\n"
            f'  2. Adicione o provedor "byom" e defina "model": "{opencode_model}".\n'
            "     (Se o arquivo for .jsonc com comentários, mantenha seus comentários\n"
            "     e insira apenas o bloco abaixo.)\n"
            "  3. Reinicie o OpenCode após salvar.\n\n"
            f"{bloco}"
        )
        _painel(con, "Configuração manual — OpenCode", instrucoes, estilo="cyan", expand=True)
    elif harness_id == "dsh":
        caminho = M.encurtar_caminho(dsh.resolve_config_path())
        bloco = (
            "- id: llm-pi-ai\n"
            '  name: "@deepseek-ai/dsh-llm-pi-ai"\n'
            "  config:\n"
            "    providers:\n"
            "      byom:\n"
            "        apiKeyEnv: BYOM_API_KEY\n"
            "        api: openai-completions\n"
            f"        baseURL: {base_url}\n"
            "        models:\n"
            f'          - id: "{cfg.served_model_name}"\n'
            f'            name: "{perfil_nome}"\n'
            f"            contextWindow: {cfg.max_model_len}\n"
            "- id: agent-default-model\n"
            '  name: "@deepseek-ai/dsh-agent-default-model"\n'
            "  config:\n"
            '    provider: "byom"\n'
            f'    model: "{cfg.served_model_name}"'
        )
        instrucoes = (
            f"Arquivo de configuração: {caminho}\n\n"
            "Passo a passo para configurar manualmente:\n"
            "  1. No shell, defina qualquer valor para a variável de chave:\n"
            "       export BYOM_API_KEY=dummy\n"
            f"  2. Adicione os blocos abaixo ao arquivo {caminho}.\n"
            "  3. Reinicie o dsh após salvar.\n\n"
            f"{bloco}"
        )
        _painel(
            con,
            "Configuração manual — dsh (DeepSeek harness)",
            instrucoes,
            estilo="cyan",
            expand=True,
        )
    elif harness_id == "aider":
        instrucoes = (
            "Passo a passo para configurar manualmente:\n"
            "  1. Exporte as variáveis apontando para o proxy local do byom:\n"
            f"       export OPENAI_API_BASE={base_url}\n"
            "       export OPENAI_API_KEY=dummy\n"
            "  2. Execute o Aider informando o modelo servido:\n"
            f"       aider --model openai/{cfg.served_model_name}"
        )
        _painel(con, "Configuração manual — Aider", instrucoes, estilo="cyan", expand=True)
    else:
        instrucoes = (
            "Passo a passo para configurar manualmente:\n"
            "  1. Abra as configurações do Cline (ou outro cliente compatível com OpenAI).\n"
            "  2. Selecione o provedor: OpenAI Compatible.\n"
            f"  3. Base URL: {base_url}\n"
            "  4. API Key: dummy (o proxy local não exige chave externa).\n"
            f"  5. Model ID: {cfg.served_model_name}"
        )
        _painel(
            con,
            "Configuração manual — Cline / Cliente OpenAI",
            instrucoes,
            estilo="cyan",
            expand=True,
        )


def _aplicar_harness_automatico(con: Console, harness_id: str, cfg: config.Config) -> bool:
    """Configura automaticamente OpenCode ou dsh para usar o endpoint do Colab.

    Grava antes o padrão anterior em `harness_state.json` (mesmo contrato do
    sync que o `up` fazia): é isso que o `down` devolve depois.
    """
    anteriores = harness_state.capture(None, None)
    if anteriores:
        registro = harness_state.load() or {}
        for chave, valor in anteriores.items():
            registro.setdefault(chave, valor)
        harness_state.save(registro)
    if harness_id == "opencode":
        try:
            res = opencode.sync_config(cfg)
        except opencode.OpenCodeConfigError as exc:
            err_txt = str(exc)
            if "JSONC" in err_txt:
                _renderizar_erro(
                    con,
                    "Não foi possível atualizar o arquivo do OpenCode automaticamente.",
                    "O arquivo de configuração do OpenCode está em JSONC (comentários ou "
                    "vírgulas finais), e o byom não reescreve esse formato para evitar "
                    "apagar comentários.",
                    "Copie o bloco JSON exibido acima e adicione-o manualmente no arquivo.",
                    detalhes_tecnicos=err_txt,
                )
            else:
                _renderizar_erro(
                    con,
                    "Falha ao configurar o OpenCode automaticamente.",
                    err_txt,
                    "Use as instruções manuais exibidas acima ou corrija o arquivo informado.",
                    detalhes_tecnicos=err_txt,
                )
            return False

        detalhes = [
            f"Arquivo: {M.encurtar_caminho(res.path)}",
            f"Modelo padrão: {res.model}",
            "Reinicie o OpenCode para carregar a configuração atualizada."
            if res.changed
            else "Nenhuma alteração necessária (a configuração já estava atualizada).",
        ]
        _mostrar_resultado(
            con,
            "harness",
            titulo_ok="OpenCode configurado para a API do Colab",
            linhas_detalhe=detalhes,
        )
        return True

    if harness_id == "dsh":
        try:
            res_dsh = dsh.sync_config(cfg)
        except dsh.DshConfigError as exc:
            _renderizar_erro(
                con,
                "Falha ao configurar o dsh automaticamente.",
                str(exc),
                "Use as instruções manuais exibidas acima ou ajuste o arquivo YAML.",
                detalhes_tecnicos=str(exc),
            )
            return False

        detalhes = [
            f"Arquivo: {M.encurtar_caminho(res_dsh.path)}",
            f"Modelo padrão: {res_dsh.model}",
            "Defina `export BYOM_API_KEY=dummy` e reinicie o dsh.",
        ]
        _mostrar_resultado(
            con,
            "harness",
            titulo_ok="dsh configurado para a API do Colab",
            linhas_detalhe=detalhes,
        )
        return True

    return False


def _executar_harness(con: Console, cli: Any, estado: EstadoLocal) -> str:
    import questionary

    # A config é lida antes de qualquer pergunta: com config.toml inválido o
    # painel precisa aparecer já na entrada da tela.
    cfg = _carregar_config(con)

    while True:
        renderizar_cabecalho(con, estado, subtela=M.ACOES["harness"][0])
        _mostrar_pre_acao(con, "harness")

        escolhas = [
            questionary.Choice(
                title=f"{nome} — {desc}",
                value=hid,
            )
            for hid, nome, desc, _auto in M.HARNESS_OPCOES
        ]
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="__voltar__"))

        harness_id = questionary.select(
            M.SELECAO_HARNESS,
            choices=escolhas,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_LISTA,
        ).ask()
        if harness_id is None or harness_id == "__voltar__":
            return "menu"

        suporta_auto = next(
            auto for hid, _n, _d, auto in M.HARNESS_OPCOES if hid == str(harness_id)
        )

        renderizar_cabecalho(con, estado, subtela=M.ACOES["harness"][0])
        renderizar_instrucoes_harness(con, str(harness_id), cfg, estado)
        con.print()

        opcoes_tela: list[Any] = []
        if suporta_auto:
            opcoes_tela.append(
                questionary.Choice(
                    title="Configurar automaticamente a conexão com a API do Colab",
                    value="auto",
                )
            )
        opcoes_tela.append(questionary.Choice(title="Escolher outro harness", value="outro"))
        opcoes_tela.append(questionary.Choice(title="Voltar ao menu principal", value="menu"))

        acao_tela = questionary.select(
            "Como deseja prosseguir?",
            choices=opcoes_tela,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_DETALHE,
        ).ask()

        if acao_tela is None or acao_tela == "menu":
            return "menu"
        if acao_tela == "outro":
            continue
        if acao_tela == "auto":
            ok = _aplicar_harness_automatico(con, str(harness_id), cfg)
            if not ok:
                _aguardar_enter(con)
                continue
            return _perguntar_proximo_passo("harness", ler_estado_local())


def _executar_status(con: Console, cli: Any, estado: EstadoLocal) -> str:
    renderizar_cabecalho(con, estado, subtela=M.ACOES["status"][0])
    con.print(M.SOMENTE_LEITURA, style="dim")
    con.print()

    cfg = _carregar_config(con)
    detalhes_tecnicos: list[str] = []

    with ExecutorEtapas(
        con,
        [
            "Verificando estado local",
            "Verificando sessões no Colab",
            "Consultando worker e túnel local",
            "Consultando uso da conta",
        ],
    ) as exec_etapas:
        exec_etapas.iniciar(0)
        state, state_error = _ler_estado_ou_erro()
        if state_error:
            etapa_local = "estado ilegível"
        elif state is None:
            etapa_local = "sem sessão registrada"
        else:
            etapa_local = f"sessão {state.session}"
        exec_etapas.concluir(0, etapa_local, aviso=bool(state_error))

        exec_etapas.iniciar(1)
        try:
            orphans = cli.colab.orphan_assignments()
        except cli.colab.ColabCliError as exc:
            orphans = []
            exec_etapas.registrar_log(f"orphan_assignments -> {exc}")

        colab_status_txt = "sem sessão"
        if state is not None:
            try:
                line = cli.colab.status_line(state.session)
                if line is not None:
                    colab_status_txt = f"ativa ({line.hardware})"
                else:
                    allocated = cli.colab.is_allocated(state.session, state.endpoint)
                    colab_status_txt = "ativa" if allocated else "encerrada"
            except cli.colab.ColabCliError as exc:
                colab_status_txt = "desconhecida"
                exec_etapas.registrar_log(f"colab status -> {exc}")
        exec_etapas.concluir(1, colab_status_txt)

        exec_etapas.iniciar(2)
        payload = None
        if state is not None:
            payload = cli._daemon_status(cfg, expected_session=state.session)
            if payload is None:
                exec_etapas.concluir(2, "daemon local não responde", aviso=True)
            else:
                w_state = M.traduzir_estado_worker(payload.get("worker", {}).get("state"))
                exec_etapas.concluir(2, f"worker {w_state}")
        else:
            exec_etapas.concluir(2, "não aplicável")

        exec_etapas.iniciar(3)
        try:
            usage = cli.colab.usage()
        except cli.colab.ColabCliError as exc:
            usage = ""
            exec_etapas.registrar_log(f"colab usage -> {exc}")
        if usage:
            detalhes_tecnicos.append(usage)
            exec_etapas.concluir(3, "obtido")
        else:
            exec_etapas.concluir(3, "não disponível")

        detalhes_tecnicos.extend(exec_etapas.detalhes_tecnicos)

    if orphans:
        linhas_orf = "\n".join(f"• {o.endpoint} ({o.hardware})" for o in orphans)
        _painel(
            con,
            "Atenção: sessões sem registro local",
            f"Foram encontradas {len(orphans)} sessão(ões) no Colab sem registro local:\n"
            f"{linhas_orf}\n\nEncerre-as manualmente no Colab para evitar consumo de créditos.",
            estilo="yellow",
        )

    if state is None:
        if state_error:
            _renderizar_erro_estado(con, state_error)
        else:
            _mostrar_resultado(
                con,
                "status",
                titulo_ok="Nenhuma sessão ativa no momento",
                linhas_detalhe=[
                    f"Modelo configurado: {estado.perfil_nome or 'nenhum'} "
                    f"(GPU {estado.gpu_id}, contexto "
                    f"{M.formatar_contexto(cfg.max_model_len, cfg.runtime)})",
                ],
                duracao_s=exec_etapas.duracao_total(),
                detalhes_tecnicos="\n".join(detalhes_tecnicos),
            )
        return _perguntar_proximo_passo("status", ler_estado_local())

    tabela = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    tabela.add_column("Campo", style="bold cyan", no_wrap=True)
    tabela.add_column("Valor")
    tabela.add_row("Sessão", state.session)
    tabela.add_row("Criada em", M.formatar_data_ptbr(state.created_at))
    if state.endpoint:
        tabela.add_row("Endpoint remoto", state.endpoint)
    tabela.add_row("Sessão no Colab", colab_status_txt)
    tabela.add_row("Modelo ativo", f"{cfg.served_model_name} ({cfg.runtime})")
    tabela.add_row("API Byom", f"http://127.0.0.1:{cfg.proxy_port}/v1")
    tabela.add_row("Open WebUI", f"http://127.0.0.1:{cli.webui.DEFAULT_PORT} (`byom web`)")
    if payload is None:
        tabela.add_row("Worker local", "indisponível (daemon não está respondendo)")
    else:
        worker = payload.get("worker", {})
        tunnel = payload.get("tunnel", {})
        w_estado = M.traduzir_estado_worker(worker.get("state"))
        tabela.add_row("Worker", w_estado)
        if worker.get("error"):
            tabela.add_row("Motivo (worker)", str(worker["error"]))
        if worker.get("watchdog_silence_s") is not None:
            tabela.add_row("Watchdog", f"último sinal há {worker['watchdog_silence_s']:.0f}s")
        if worker.get("idle_s") is not None and worker.get("idle_timeout_min"):
            restante = max(0, worker["idle_timeout_min"] * 60 - worker["idle_s"])
            tabela.add_row(
                "Ociosidade",
                f"{worker['idle_s']:.0f}s (desliga em {restante:.0f}s)",
            )
        t_estado = M.traduzir_estado_worker(tunnel.get("state"))
        lat = tunnel.get("latency_ms") or "?"
        rec = tunnel.get("reconnects", 0)
        tabela.add_row("Túnel SSH", f"{t_estado} (reconexões: {rec}, latência: {lat} ms)")
        if tunnel.get("last_error"):
            tabela.add_row("Motivo (túnel)", str(tunnel["last_error"]))

    con.print()
    _painel(con, "Estado da sessão ativa", tabela, estilo="cyan", expand=True)
    _mostrar_resultado(
        con,
        "status",
        titulo_ok="Consulta de estado concluída",
        duracao_s=exec_etapas.duracao_total(),
        detalhes_tecnicos="\n".join(detalhes_tecnicos),
    )
    return _perguntar_proximo_passo("status", ler_estado_local())


def _partes_falha_up(exc: Exception) -> tuple[str, str]:
    """Causa e ação da falha de alocação, por tipo de erro do Colab.

    Sem classificação, a causa era o traceback inteiro e a ação mandava
    conferir a cota, mesmo quando o Colab devolvia 503 com saldo disponível.
    """
    if isinstance(exc, colab.ColabBackendUnavailable):
        return M.FALHAS_UP["colab_indisponivel"]
    if isinstance(exc, colab.ColabAllocationRefused):
        return M.FALHAS_UP["alocacao_recusada"]
    if isinstance(exc, colab.ColabAcceleratorRejected):
        return M.FALHAS_UP["acelerador_rejeitado"]
    return str(exc), M.FALHA_UP_GENERICA


def _executar_up(con: Console, cli: Any, estado: EstadoLocal) -> str:
    renderizar_cabecalho(con, estado, subtela=M.ACOES["up"][0])
    if not estado.ambiente_configurado:
        _painel(
            con,
            "Ambiente ainda não preparado",
            "É necessário verificar o SSH/Colab e gerar a chave local antes de iniciar uma sessão.",
            estilo="yellow",
        )
        if _confirmar(
            "init", pergunta="Deseja ir para 'Preparar ambiente local' agora?", default=True
        ):
            return "acao:init"
        return "menu"

    cfg = _carregar_config(con)
    if not estado.perfil_id:
        _painel(
            con,
            "Nenhum modelo selecionado",
            "Escolha uma tarefa e um modelo na opção 2 antes de iniciar a sessão.",
            estilo="yellow",
        )
        _aguardar_enter(con)
        return "menu"

    try:
        fit = config.check_compatibility(cfg)
    except ValueError as exc:
        raise _ErroEtapa(
            "Configuração de GPU ou modelo inválida.",
            str(exc),
            "Selecione um perfil válido antes de iniciar a sessão.",
        ) from exc

    if not fit.fits:
        raise _ErroEtapa(
            f"O perfil atual não cabe na GPU configurada ({fit.gpu_id}).",
            fit.reason,
            "Selecione um perfil compatível ou altere a GPU em config.toml.",
        )

    problema_chave = cli.remote.validate_ssh_key(cfg.ssh_key_path)
    if problema_chave:
        raise _ErroEtapa(
            "A chave SSH do byom não é válida.",
            problema_chave[0].upper() + problema_chave[1:] + ".",
            f"Renomeie ou apague {M.encurtar_caminho(cfg.ssh_key_path)} e rode "
            "'Preparar ambiente local' para gerar uma chave nova. Nenhuma GPU foi alocada.",
        )

    _mostrar_pre_acao(con, "up")
    try:
        opcoes = _opcoes_up()
    except KeyboardInterrupt:
        return "menu"
    force = bool(opcoes["force"])

    etapas = [
        "Verificando modelo no HF e sessões",
        "Alocando GPU no Colab",
        "Conectando e enviando worker",
        "Inicializando servidor do modelo",
        "Aguardando API ficar pronta",
    ]

    allocated = False
    state: config.State | None = None
    name = cli._new_session_name()
    client = cli.remote.Remote(session=name, cfg=cfg)
    buf = io.StringIO()

    with _guarda_up(), ExecutorEtapas(con, etapas) as exec_etapas:
        try:
            # 1. Preparar sessão
            exec_etapas.iniciar(0)
            existing, erro_estado = _ler_estado_ou_erro()
            if erro_estado:
                exec_etapas.falhar(0, "estado ilegível")
                raise _ErroEtapa(
                    *_partes_erro_estado(erro_estado), detalhes_tecnicos=erro_estado
                )
            conclusao = "modelo ok; sem conflitos"
            if cfg.profile:
                try:
                    preflight.check_profile(config.load_profile(cfg.profile))
                except preflight.PreflightUnavailable as exc:
                    exec_etapas.registrar_log(f"preflight inconclusivo: {exc}")
                    exec_etapas.atualizar_detalhe(0, "HF indisponível; não validado")
                    conclusao = "HF não verificado; sem conflitos"
                except preflight.PreflightError as exc:
                    exec_etapas.falhar(0, "arquivos do modelo mudaram no HF")
                    raise _ErroEtapa(
                        "O repositório do modelo mudou desde que o perfil foi criado.",
                        str(exc),
                        "Atualize o perfil (ou a revisão fixada) e tente novamente. "
                        "Nenhuma GPU foi alocada.",
                    ) from exc
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                cli._prepare_session(cfg, existing, force)
            exec_etapas.concluir(0, conclusao)

            # 2. Alocar GPU
            exec_etapas.iniciar(
                1,
                f"GPU {cfg.gpu}",
                dica="Pedindo a máquina ao Colab. Costuma levar de 1 a 3 minutos.",
            )
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                cli._create_colab_session(cfg, name)
                allocated = True
                state = cli._record_allocation(name)
            exec_etapas.concluir(1, f"sessão {name}")

            # 3. SSH + upload
            exec_etapas.iniciar(
                2,
                dica="Abrindo o túnel SSH com a VM. Se falhar, tenta de novo sozinho (até ~2 min).",
            )
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                client.start(on_progress=lambda msg: exec_etapas.atualizar_detalhe(2, msg))
            exec_etapas.concluir(2, "conectado")

            # 4. Bootstrap
            exec_etapas.iniciar(
                3,
                cfg.runtime,
                dica="Instalando dependências e baixando o modelo. Pode levar vários minutos.",
            )
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                cli._bootstrap_worker(cfg, state, client)
                client.stop()
            exec_etapas.concluir(3, "worker iniciado")

            # 5. Daemon + wait ready
            exec_etapas.iniciar(
                4,
                dica=(
                    "Carregando o modelo na GPU. Quando terminar, a API responde sozinha. "
                    "A primeira carga na T4 também compila kernels CUDA e pode levar ~5 min."
                ),
            )
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                cli._register_daemon(cfg, state)
                cli._wait_ready(
                    cfg,
                    cfg.bootstrap_timeout_min * 60,
                    expected_session=state.session,
                    state=state,
                )
            exec_etapas.concluir(4, "API respondendo")
        except KeyboardInterrupt:
            exec_etapas.registrar_log(buf.getvalue())
            for idx, et in enumerate(exec_etapas.etapas):
                if et.estado == "andamento":
                    exec_etapas.atualizar_detalhe(
                        idx,
                        "cancelado; encerrando sessão no Colab..."
                        if allocated
                        else "cancelado",
                    )
            if allocated:
                # Mesma ordem da CLI: `_terminate_local` antes de
                # `_stop_allocation`. O daemon precisa morrer com a VM ainda
                # viva para o `ssh -O exit` terminar; matar a VM primeiro deixa
                # o master `ssh -M -fN` órfão, surdo ao `-O exit`, em LISTEN na
                # porta do túnel por 80-120 s — e o próximo `up` recusa em
                # `_check_proxy_port` sem `state.json` para limpar.
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    if state is not None:
                        cli._terminate_local(state)
                    cli._stop_allocation(name, endpoint=state.endpoint if state else "")
            else:
                config.clear_state()
            raise
        except typer.Exit as exc:
            # ANTES do ramo genérico: `typer.Exit` herda de `RuntimeError`, que
            # está em `UP_FAILURE_TYPES`. Na ordem inversa este ramo era código
            # morto e o usuário via `Causa: 1` (o `str` do Exit) no lugar da
            # classificação abaixo.
            det_bruto = buf.getvalue().strip()
            exec_etapas.registrar_log(det_bruto)
            for idx, et in enumerate(exec_etapas.etapas):
                if et.estado == "andamento":
                    exec_etapas.falhar(idx, "interrompido")
            causa = "Uma verificação prévia impediu a alocação da GPU."
            acao = "Confira os detalhes técnicos ou execute `byom status`."
            if M.MARCADOR_SEM_REGISTRO in det_bruto:
                causa = "Foram encontradas sessões órfãs no Colab sem registro local."
                acao = "Encerre as sessões órfãs no Colab antes de iniciar uma nova."
            elif "already registered" in det_bruto:
                causa = "Já existe uma sessão registrada localmente."
                acao = "Use 'Verificar estado da sessão' ou 'Encerrar sessão no Colab' antes."
            elif "Could not check for orphaned" in det_bruto:
                causa = "Falha ao consultar sessões existentes na CLI do Colab."
                acao = "Verifique se `colab sessions` funciona e está autenticado no terminal."
            elif det_bruto:
                causa = det_bruto.splitlines()[-1].removeprefix("Error: ").strip()
            raise _ErroEtapa(
                "Não foi possível preparar a inicialização da sessão.",
                causa,
                acao,
                detalhes_tecnicos=det_bruto,
            ) from exc
        except cli.UP_FAILURE_TYPES as exc:
            exec_etapas.registrar_log(buf.getvalue())
            exec_etapas.registrar_log(str(exc))
            for idx, et in enumerate(exec_etapas.etapas):
                if et.estado == "andamento":
                    exec_etapas.falhar(
                        idx,
                        "falhou; encerrando sessão no Colab..."
                        if allocated
                        else "falhou",
                    )
            if allocated:
                # Mesma ordem da CLI: o daemon morre com a VM ainda viva, senão
                # o master detached fica órfão na porta do túnel por 80-120 s e
                # o próximo `up` recusa em `_check_proxy_port`.
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    if state is not None:
                        cli._terminate_local(state)
                    cli._stop_allocation(name, endpoint=state.endpoint if state else "")
            else:
                config.clear_state()
            raise _ErroEtapa(
                "Não foi possível iniciar a sessão no Colab.",
                *_partes_falha_up(exc),
                detalhes_tecnicos=buf.getvalue() + f"\n{exc}",
            ) from exc
        finally:
            client.stop()

    endpoint_api = f"http://127.0.0.1:{cfg.proxy_port}/v1"
    detalhes = [
        f"Endereço da API: {endpoint_api}",
        f"Modelo servido: {cfg.served_model_name} (motor {cfg.runtime})",
        f"Sessão no Colab: {name}",
    ]
    if cfg.runtime == "image":
        detalhes.append(f"API de imagens: {endpoint_api}/images/generations")
    elif cfg.runtime == "tts":
        detalhes.append(f"API de fala: {endpoint_api}/audio/speech")
    else:
        detalhes.append(f"Open WebUI: http://127.0.0.1:{cli.webui.DEFAULT_PORT} (`byom web`)")
    _mostrar_resultado(
        con,
        "up",
        titulo_ok="Sessão iniciada e API pronta",
        linhas_detalhe=detalhes,
        duracao_s=exec_etapas.duracao_total(),
        kwargs_cli={"force": force} if force else {},
        detalhes_tecnicos=buf.getvalue(),
    )
    return "acao:hub"


def _executar_chat(con: Console, cli: Any, estado: EstadoLocal) -> str:
    import questionary

    renderizar_cabecalho(con, estado, subtela=M.ACOES["chat"][0])
    if not estado.sessao_ativa:
        _painel(
            con,
            "Nenhuma sessão ativa",
            "O chat usa a API do modelo no Colab (127.0.0.1), que só existe com a sessão iniciada.",
            estilo="yellow",
        )
        if _confirmar(
            "up", pergunta="Deseja ir para 'Iniciar sessão no Colab' agora?", default=False
        ):
            return "acao:up"
        return "menu"

    cfg = _carregar_config(con)
    status_payload = cli._daemon_status(cfg, expected_session=estado.sessao_nome or None)
    if status_payload is not None:
        worker = status_payload.get("worker") or {}
        tunnel = status_payload.get("tunnel") or {}
        worker_state = worker.get("state")
        if worker_state == "initializing":
            _renderizar_erro(
                con,
                "O modelo ainda não está pronto para conversar.",
                "O worker remoto ainda está carregando o modelo na GPU "
                "(HTTP 503: Model is not ready yet).",
                "Aguarde a inicialização terminar ou use 'Verificar estado da sessão' "
                "para acompanhar o estado do worker.",
            )
            return _perguntar_proximo_passo("chat", ler_estado_local())
        if worker_state == "unavailable":
            motivo = (
                worker.get("error")
                or tunnel.get("last_error")
                or "O worker remoto está indisponível."
            )
            _renderizar_erro(
                con,
                "O modelo está indisponível nesta sessão.",
                str(motivo),
                "Use 'Verificar estado da sessão' para ver o diagnóstico "
                "ou encerre a sessão e inicie novamente.",
            )
            return _perguntar_proximo_passo("chat", ler_estado_local())

    endpoint = f"http://127.0.0.1:{cfg.proxy_port}/v1"
    try:
        resultado = llm_chat.run_setup(url=endpoint, model_name=cfg.served_model_name)
    except (llm_chat.LlmChatError, config.ConfigError) as exc:
        raise _ErroEtapa(
            "Não foi possível preparar o chat.",
            str(exc),
            "Confira a pasta do byom e tente novamente (equivalente: `byom setup`).",
        ) from exc

    _mostrar_pre_acao(con, "chat")
    sim = obter_simbolos(con)
    con.print(f"  {sim.bullet} Modelo: {resultado.model_name}  {sim.barra}  API: {endpoint}")
    con.print(
        f"  {sim.bullet} Histórico (se ativado): {M.encurtar_caminho(resultado.home / 'logs.db')}",
        style="dim",
    )
    con.print()
    escolha = questionary.select(
        "Como deseja conversar?",
        choices=[
            questionary.Choice(title="Conversar e salvar o histórico", value="salvar"),
            questionary.Choice(title="Conversar sem salvar o histórico", value="sem"),
            questionary.Choice(title="Voltar ao menu principal", value="menu"),
        ],
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_DETALHE,
    ).ask()
    if escolha is None or escolha == "menu":
        return "menu"

    con.print()
    con.print(
        f"  {sim.bullet} Chat aberto: Ctrl+D encerra a conversa; Ctrl+C cancela sem erro."
    )
    inicio = time.monotonic()
    try:
        resultado_chat = llm_chat.run_chat(no_history=escolha == "sem")
    except llm_chat.LlmChatError as exc:
        raise _ErroEtapa(
            "Não foi possível abrir o chat.",
            str(exc),
            "Rode 'Conversar' de novo ou execute `byom setup` no terminal.",
        ) from exc

    codigo = resultado_chat.returncode
    renderizar_cabecalho(con, ler_estado_local(), subtela=M.ACOES["chat"][0])
    if codigo == 0 or resultado_chat.aborted:
        _mostrar_resultado(
            con,
            "chat",
            titulo_ok="Conversa encerrada",
            linhas_detalhe=[
                "Histórico não foi salvo (modo sem histórico)."
                if escolha == "sem"
                else f"Histórico salvo em {M.encurtar_caminho(resultado.home / 'logs.db')}."
            ],
            duracao_s=time.monotonic() - inicio,
        )
    else:
        stderr = resultado_chat.stderr or ""
        if "Model is not ready yet" in stderr:
            causa = (
                "O modelo ainda está carregando na GPU do Colab "
                "(HTTP 503: Model is not ready yet)."
            )
            acao = (
                "Aguarde o carregamento terminar e confira em 'Verificar estado da sessão' "
                "antes de abrir o chat."
            )
        elif "vLLM unavailable" in stderr:
            causa = "O servidor do modelo no Colab encerrou ou falhou durante a execução."
            acao = "Use 'Verificar estado da sessão' para ver o motivo ou reinicie a sessão."
        else:
            causa = "A API do modelo pode estar indisponível ou a sessão pode ter sido encerrada."
            acao = "Use 'Verificar estado da sessão' para conferir o worker e o túnel."
        _renderizar_erro(
            con,
            f"O chat terminou com erro (código {codigo}).",
            causa,
            acao,
            detalhes_tecnicos=resultado_chat.stderr,
        )
    return _perguntar_proximo_passo("chat", ler_estado_local())


def _media_output_dir(name: str) -> Path:
    target = config.byom_home() / name
    target.mkdir(parents=True, exist_ok=True)
    return target


def _media_filename(prefix: str, suffix: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    return f"{prefix}-{stamp}{suffix}"


def _erro_da_resposta(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:500]
    if isinstance(payload, dict):
        erro = payload.get("error")
        if isinstance(erro, dict) and erro.get("message"):
            return str(erro["message"])
    return str(payload)[:500]


def _padroes_de_imagem(cfg: config.Config) -> tuple[int, float]:
    """Sem defaults no catálogo, mantém os 25 passos/1,0 que a tela já mostrava."""
    model_id, _variant_id = config.active_catalog_ref(cfg)
    defaults = catalog.model_by_id(model_id).generation_defaults
    return int(defaults.get("steps", 25)), float(defaults.get("guidance", 1.0))


def _executar_imagem(con: Console, cli: Any, estado: EstadoLocal) -> str:
    import questionary

    renderizar_cabecalho(con, estado, subtela=M.ACOES["imagem"][0])
    if not estado.sessao_ativa:
        _painel(
            con,
            "Nenhuma sessão ativa",
            "A geração de imagem usa a API do modelo no Colab, que só existe "
            "com a sessão iniciada.",
            estilo="yellow",
        )
        if _confirmar(
            "up", pergunta="Deseja ir para 'Iniciar sessão no Colab' agora?", default=False
        ):
            return "acao:up"
        return "menu"

    try:
        cfg = _carregar_config(con)
    except _ErroEtapa as exc:
        _renderizar_erro(
            con, exc.falha, exc.causa, exc.acao, detalhes_tecnicos=exc.detalhes_tecnicos
        )
        return "menu"
    if cfg.runtime != "image":
        _renderizar_erro(
            con,
            "O runtime atual não é de imagem.",
            f"Runtime atual: {cfg.runtime}. A tela de imagem exige um perfil Qwen-Image.",
            "Use 'Selecionar GPU' e escolha um modelo Qwen-Image.",
        )
        if _confirmar(
            "configure", pergunta="Ir para 'Selecionar GPU' agora?", default=True
        ):
            return "acao:selecionar_gpu"
        return "menu"

    prompt = questionary.text(M.PROMPT_IMAGEM).ask()
    if prompt is None or not prompt.strip():
        return "menu"
    tamanho = questionary.select(
        M.SELECAO_TAMANHO_IMAGEM,
        choices=[
            questionary.Choice(title=rotulo, value=valor)
            for valor, rotulo in M.TAMANHOS_IMAGEM
        ],
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_DETALHE,
    ).ask()
    if tamanho is None:
        return "menu"
    passos_padrao, guidance_padrao = _padroes_de_imagem(cfg)
    passos_raw = questionary.text(M.PASSOS_IMAGEM, default=str(passos_padrao)).ask()
    guidance_raw = questionary.text(M.GUIDANCE_IMAGEM, default=str(guidance_padrao)).ask()
    try:
        passos = max(1, int(passos_raw or str(passos_padrao)))
    except ValueError:
        passos = passos_padrao
    try:
        guidance = float(guidance_raw or str(guidance_padrao))
    except ValueError:
        guidance = guidance_padrao

    url = f"http://127.0.0.1:{cfg.proxy_port}/v1/images/generations"
    body = {
        "prompt": prompt.strip(),
        "size": tamanho,
        "steps": passos,
        "guidance": guidance,
        "response_format": "b64_json",
    }
    try:
        with con.status(M.GERANDO_IMAGEM, spinner="dots"):
            resposta = httpx.post(
                url,
                json=body,
                timeout=httpx.Timeout(connect=5.0, read=600.0, write=30.0, pool=5.0),
            )
    except httpx.HTTPError as exc:
        _renderizar_erro(
            con,
            "Não foi possível falar com o proxy local.",
            str(exc),
            "Confira `byom status` e se a sessão continua ativa.",
            detalhes_tecnicos=str(exc),
        )
        return "menu"
    if resposta.status_code != 200:
        _renderizar_erro(
            con,
            f"A geração falhou (HTTP {resposta.status_code}).",
            _erro_da_resposta(resposta),
            "Confira o log do runtime e tente novamente.",
        )
        return "menu"
    try:
        payload = resposta.json()
        raw = base64.b64decode(payload["data"][0]["b64_json"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        _renderizar_erro(
            con,
            "A resposta não trouxe uma imagem em b64_json.",
            str(exc),
            "Verifique o endpoint /v1/images/generations no worker.",
        )
        return "menu"
    try:
        destino = _media_output_dir("images") / _media_filename("imagem", ".png")
        destino.write_bytes(raw)
    except (OSError, config.ConfigError) as exc:
        _renderizar_erro(
            con,
            "Não foi possível salvar a imagem.",
            str(exc),
            "Confira as permissões do diretório do byom.",
        )
        return "menu"

    sim = obter_simbolos(con)
    _painel(
        con,
        "Imagem gerada",
        f"{sim.ok} Arquivo: {M.encurtar_caminho(destino)}\n"
        f"Prompt: {prompt.strip()}\n"
        f"Tamanho: {tamanho}  |  passos: {passos}  |  guidance: {guidance:g}\n"
        f"Bytes: {len(raw)}",
        estilo="green",
    )
    return _perguntar_proximo_passo("imagem", ler_estado_local())


def _executar_audio(con: Console, cli: Any, estado: EstadoLocal) -> str:
    import questionary

    renderizar_cabecalho(con, estado, subtela=M.ACOES["audio"][0])
    if not estado.sessao_ativa:
        _painel(
            con,
            "Nenhuma sessão ativa",
            "A geração de áudio usa a API do modelo no Colab, que só existe "
            "com a sessão iniciada.",
            estilo="yellow",
        )
        if _confirmar(
            "up", pergunta="Deseja ir para 'Iniciar sessão no Colab' agora?", default=False
        ):
            return "acao:up"
        return "menu"

    try:
        cfg = _carregar_config(con)
    except _ErroEtapa as exc:
        _renderizar_erro(
            con, exc.falha, exc.causa, exc.acao, detalhes_tecnicos=exc.detalhes_tecnicos
        )
        return "menu"
    if cfg.runtime != "tts":
        _renderizar_erro(
            con,
            "O runtime atual não é de áudio.",
            f"Runtime atual: {cfg.runtime}. A tela de áudio exige um perfil Qwen3-TTS.",
            "Use 'Selecionar GPU' e escolha um modelo Qwen3-TTS.",
        )
        if _confirmar(
            "configure", pergunta="Ir para 'Selecionar GPU' agora?", default=True
        ):
            return "acao:selecionar_gpu"
        return "menu"

    texto = questionary.text(M.PROMPT_AUDIO).ask()
    if texto is None or not texto.strip():
        return "menu"
    voz = questionary.select(
        M.SELECAO_VOZ_AUDIO,
        choices=[questionary.Choice(title=voz, value=voz) for voz in M.VOZES_AUDIO],
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_DETALHE,
    ).ask()
    if voz is None:
        return "menu"
    idioma = questionary.select(
        M.SELECAO_IDIOMA_AUDIO,
        choices=[
            questionary.Choice(title=idioma, value=idioma) for idioma in M.IDIOMAS_AUDIO
        ],
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_DETALHE,
    ).ask()
    if idioma is None:
        return "menu"

    url = f"http://127.0.0.1:{cfg.proxy_port}/v1/audio/speech"
    body = {"input": texto.strip(), "voice": voz, "language": idioma}
    try:
        with con.status(M.GERANDO_AUDIO, spinner="dots"):
            resposta = httpx.post(
                url,
                json=body,
                timeout=httpx.Timeout(connect=5.0, read=600.0, write=30.0, pool=5.0),
            )
    except httpx.HTTPError as exc:
        _renderizar_erro(
            con,
            "Não foi possível falar com o proxy local.",
            str(exc),
            "Confira `byom status` e se a sessão continua ativa.",
            detalhes_tecnicos=str(exc),
        )
        return "menu"
    content_type = resposta.headers.get("content-type", "")
    if resposta.status_code != 200 or "application/json" in content_type:
        _renderizar_erro(
            con,
            f"A geração falhou (HTTP {resposta.status_code}).",
            _erro_da_resposta(resposta),
            "Confira o log do runtime e tente novamente.",
        )
        return "menu"
    if not resposta.content:
        _renderizar_erro(
            con,
            "A resposta veio vazia.",
            "O endpoint não devolveu áudio.",
            "Confira o endpoint /v1/audio/speech no worker.",
        )
        return "menu"
    suffix = (
        ".wav"
        if "wav" in content_type
        else ".mp3"
        if "mpeg" in content_type or "mp3" in content_type
        else ".bin"
    )
    try:
        destino = _media_output_dir("audio") / _media_filename("audio", suffix)
        destino.write_bytes(resposta.content)
    except (OSError, config.ConfigError) as exc:
        _renderizar_erro(
            con,
            "Não foi possível salvar o áudio.",
            str(exc),
            "Confira as permissões do diretório do byom.",
        )
        return "menu"

    sim = obter_simbolos(con)
    _painel(
        con,
        "Áudio gerado",
        f"{sim.ok} Arquivo: {M.encurtar_caminho(destino)}\n"
        f"Texto: {texto.strip()}\n"
        f"Voz: {voz}  |  idioma: {idioma}\n"
        f"Bytes: {len(resposta.content)}",
        estilo="green",
    )
    return _perguntar_proximo_passo("audio", ler_estado_local())


def _renderizar_hub_resumo(con: Console, estado: EstadoLocal, cfg: config.Config) -> None:
    sim = obter_simbolos(con)
    base_url = f"http://127.0.0.1:{cfg.proxy_port}/v1"
    inicio = M.formatar_data_ptbr(estado.sessao_criada_em) or "desconhecido"
    corpo = Text()
    corpo.append("Sessão: ", style="bold cyan")
    corpo.append(f"{estado.sessao_nome} {sim.ativo}\n")
    corpo.append("Início: ", style="bold cyan")
    corpo.append(f"{inicio}\n")
    corpo.append("GPU: ", style="bold cyan")
    corpo.append(f"{cfg.gpu}" + (" (memória estendida)" if cfg.gpu_high_mem else "") + "\n")
    corpo.append("Modelo: ", style="bold cyan")
    corpo.append(f"{cfg.served_model_name}\n")
    corpo.append("Runtime: ", style="bold cyan")
    corpo.append(f"{M.NOMES_RUNTIMES.get(cfg.runtime, cfg.runtime)}\n")
    corpo.append("Contexto: ", style="bold cyan")
    corpo.append(f"{M.formatar_contexto_detalhe(cfg.max_model_len, cfg.runtime)}\n")
    corpo.append("API Byom: ", style="bold cyan")
    corpo.append(f"{base_url}\n")
    if cfg.runtime in ("vllm", "llama-cpp", "strata"):
        corpo.append("Open WebUI: ", style="bold cyan")
        corpo.append(f"http://127.0.0.1:{webui.DEFAULT_PORT} (`uv run byom web`)\n")
    corpo.append("Idle timeout: ", style="bold cyan")
    corpo.append(f"{cfg.idle_timeout_min:g} min sem requisições\n")
    corpo.append("\n")
    corpo.append(M.HUB_LEMBRETE, style="yellow")
    _painel(con, "Sessão ativa", corpo, estilo="green", expand=True)


def _renderizar_endpoints(con: Console, cfg: config.Config) -> None:
    base = f"http://127.0.0.1:{cfg.proxy_port}"
    linhas = [(f"{base}/v1/models", "GET", "Lista o modelo servido")]
    if cfg.runtime in ("vllm", "llama-cpp", "strata"):
        linhas.append((f"{base}/v1/chat/completions", "POST", "Chat e respostas"))
    if cfg.runtime == "image":
        linhas.append((f"{base}/v1/images/generations", "POST", "Gerar imagem"))
        linhas.append((f"{base}/v1/images/edits", "POST", "Editar imagem (multipart)"))
    if cfg.runtime == "tts":
        linhas.append((f"{base}/v1/audio/speech", "POST", "Sintetizar fala"))
        linhas.append((f"{base}/v1/audio/voices", "GET", "Listar vozes"))
    if _modo_layout(con) == "cartoes":
        for endpoint, metodo, descricao in linhas:
            con.print(f"{metodo} {endpoint}", style="bold cyan")
            con.print(f"  {descricao}", style="dim")
    else:
        tabela = Table(
            box=box.SIMPLE,
            padding=(0, 1),
            header_style="bold cyan",
            show_edge=False,
            expand=False,
        )
        tabela.add_column("Endpoint", no_wrap=True)
        tabela.add_column("Método", no_wrap=True)
        tabela.add_column("Para que serve")
        for endpoint, metodo, descricao in linhas:
            tabela.add_row(endpoint, metodo, descricao)
        con.print(tabela)
    con.print()
    if cfg.runtime in ("vllm", "llama-cpp", "strata"):
        exemplo = M.HUB_CURL_CHAT.format(port=cfg.proxy_port, model=cfg.served_model_name)
    elif cfg.runtime == "image":
        exemplo = M.HUB_CURL_IMAGEM.format(port=cfg.proxy_port, model=cfg.served_model_name)
    else:
        exemplo = M.HUB_CURL_AUDIO.format(port=cfg.proxy_port, model=cfg.served_model_name)
    _painel(con, "Exemplo de requisição", Text(exemplo), estilo="cyan", expand=True)
    con.print(
        "Use `uv run byom status` para ver o estado do worker e o saldo do Colab.",
        style="dim",
    )


def _mostrar_web_info(con: Console) -> None:
    import webbrowser

    url = f"http://127.0.0.1:{webui.DEFAULT_PORT}"
    ativo = False
    try:
        ativo = httpx.get(url, timeout=0.8).status_code < 500
    except httpx.HTTPError:
        ativo = False
    if ativo:
        abriu = webbrowser.open(url)
        texto = (
            f"Interface web: {url}\n\n"
            + ("Abrindo no navegador padrão.\n\n" if abriu else "Acesse a URL acima.\n\n")
            + "O Open WebUI usa a mesma API local do Byom. Ele não substitui "
            "`byom down`: a VM continua ativa até você encerrar."
        )
    else:
        texto = (
            f"Interface web: {url}\n\n"
            "O Open WebUI ainda não está respondendo. Inicie em outro terminal:\n"
            "  uv run byom web\n\n"
            "O Open WebUI usa a mesma API local do Byom. Ele não substitui "
            "`byom down`: a VM continua ativa até você encerrar."
        )
    _painel(con, "Open WebUI", texto, estilo="cyan", expand=True)


def _executar_hub(con: Console, cli: Any, estado: EstadoLocal) -> str:
    import questionary

    if not estado.sessao_ativa:
        _painel(
            con,
            "Nenhuma sessão ativa",
            "Inicie uma sessão para ver endpoints, exemplos e ações de uso.",
            estilo="yellow",
        )
        _aguardar_enter(con)
        return "menu"
    while True:
        # Subações podem encerrar a sessão (idle timeout, queda do worker);
        # reler evita oferecer chat/imagem contra uma API que já morreu.
        estado = ler_estado_local()
        if not estado.sessao_ativa:
            _painel(
                con,
                "Sessão encerrada",
                "A sessão não está mais ativa; voltando ao menu principal.",
                estilo="yellow",
            )
            _aguardar_enter(con)
            return "menu"
        cfg = _carregar_config(con)
        renderizar_cabecalho(con, estado, subtela=M.HUB_TITULO)
        _renderizar_hub_resumo(con, estado, cfg)
        con.print()
        escolhas: list[Any] = []
        if cfg.runtime == "image":
            escolhas.append(questionary.Choice(title=M.ACOES["imagem"][0], value="imagem"))
        elif cfg.runtime == "tts":
            escolhas.append(questionary.Choice(title=M.ACOES["audio"][0], value="audio"))
        else:
            escolhas.append(questionary.Choice(title=M.ACOES["chat"][0], value="chat"))
            escolhas.append(
                questionary.Choice(title="Abrir Open WebUI", value="web")
            )
            escolhas.append(questionary.Choice(title=M.ACOES["harness"][0], value="harness"))
        escolhas.append(
            questionary.Choice(title="Ver endpoints e exemplos de curl", value="endpoints")
        )
        escolhas.append(questionary.Choice(title=M.ACOES["status"][0], value="status"))
        escolhas.append(questionary.Choice(title=M.ACOES["down"][0], value="down"))
        escolhas.append(questionary.Choice(title="Voltar ao menu principal", value="menu"))
        escolha = questionary.select(
            M.HUB_TITULO,
            choices=escolhas,
            use_jk_keys=False,
            style=_estilo_select(),
            instruction=M.TECLAS_DETALHE,
        ).ask()
        if escolha is None or escolha == "menu":
            return "menu"
        if escolha == "endpoints":
            _renderizar_endpoints(con, cfg)
            _aguardar_enter(con)
            continue
        if escolha == "web":
            _mostrar_web_info(con)
            _aguardar_enter(con)
            continue
        if escolha == "down":
            _executar_down(con, cli, estado, ask_next=False)
            return "menu"
        destino = _despachar_acao(con, cli, str(escolha))
        if destino == "acao:hub":
            continue
        return destino


def _confirmar_saida_com_sessao(con: Console, estado: EstadoLocal) -> str:
    import questionary

    sim = obter_simbolos(con)
    inicio = M.formatar_data_ptbr(estado.sessao_criada_em)
    corpo = (
        f"Sessão: {estado.sessao_nome or '(estado local ilegível)'}"
        + (f"\nInício: {inicio}" if inicio else "")
        + "\n\n"
        + M.SAIDA_AVISO
        + "\n\n"
        + M.SAIDA_INSTRUCOES
    )
    _painel(con, f"{sim.aviso} {M.SAIDA_TITULO}", corpo, estilo="yellow", expand=True)
    escolha = questionary.select(
        "Como deseja sair?",
        choices=[
            questionary.Choice(
                title="Encerrar sessão e sair",
                value="down",
                description="Roda o encerramento da VM antes de fechar a TUI.",
            ),
            questionary.Choice(
                title="Sair mesmo assim",
                value="sair",
                description="A VM continuará ativa e consumindo unidades.",
            ),
            questionary.Choice(title="Cancelar", value="cancelar"),
        ],
        use_jk_keys=False,
        style=_estilo_select(),
        instruction=M.TECLAS_DETALHE,
    ).ask()
    return str(escolha or "cancelar")


def _sair_com_sessao(con: Console, cli: Any, estado: EstadoLocal) -> bool:
    """Decide se a TUI pode encerrar, confirmando quando há sessão pendente."""
    if not estado.sessao_ativa and not estado.erro_estado:
        return True
    decisao = _confirmar_saida_com_sessao(con, estado)
    if decisao == "cancelar":
        return False
    if decisao == "down":
        _executar_down(con, cli, estado, ask_next=False)
        return not ler_estado_local().sessao_ativa
    return True


def _executar_down(
    con: Console, cli: Any, estado: EstadoLocal, *, ask_next: bool = True
) -> str:
    renderizar_cabecalho(con, estado, subtela=M.ACOES["down"][0])
    if not estado.sessao_ativa and not estado.erro_estado:
        _mostrar_resultado(
            con,
            "down",
            titulo_ok="Nenhuma sessão ativa para encerrar",
            linhas_detalhe=["Nenhuma GPU está alocada segundo o registro local."],
        )
        return _perguntar_proximo_passo("down", ler_estado_local()) if ask_next else "menu"

    _mostrar_pre_acao(con, "down")
    try:
        _opcoes_down()
    except KeyboardInterrupt:
        return "menu"

    etapas = [
        "Lendo registro da sessão ativa",
        "Solicitando encerramento no Colab",
        "Confirmando liberação da GPU",
        "Encerrando processos locais",
    ]
    with _guarda_transacao("down"), ExecutorEtapas(con, etapas) as exec_etapas:
        exec_etapas.iniciar(0)
        try:
            state = config.load_state()
        except config.StateFileError as exc:
            exec_etapas.falhar(0, "estado inválido")
            raise _ErroEtapa(
                "Não foi possível ler o arquivo de estado local.",
                str(exc),
                "Verifique ~/.config/byom/state.json e o painel do Colab manualmente.",
            ) from exc
        if state is None:
            exec_etapas.concluir(0, "sem sessão ativa")
            for idx in (1, 2, 3):
                exec_etapas.concluir(idx, "não necessário")
            _mostrar_resultado(con, "down", titulo_ok="Nenhuma sessão ativa para encerrar")
            return _perguntar_proximo_passo("down", ler_estado_local()) if ask_next else "menu"
        exec_etapas.concluir(0, state.session)

        exec_etapas.iniciar(1)
        try:
            cli.colab.stop(state.session)
            exec_etapas.concluir(1, "enviado")
        except cli.colab.ColabCliError as exc:
            exec_etapas.registrar_log(str(exc))
            exec_etapas.concluir(1, "falha ao enviar comando", aviso=True)

        exec_etapas.iniciar(2)
        confirmed = False
        try:
            confirmed = not cli.colab.is_allocated(state.session, state.endpoint)
            if confirmed:
                exec_etapas.concluir(2, "GPU liberada")
            else:
                exec_etapas.concluir(2, "ainda aparece alocada", aviso=True)
        except cli.colab.ColabCliError as exc:
            exec_etapas.registrar_log(str(exc))
            exec_etapas.concluir(2, "não confirmado", aviso=True)

        exec_etapas.iniciar(3)
        try:
            cfg = config.load_config()
        except config.ConfigError as exc:
            # `down` precisa funcionar mesmo com config.toml inválido.
            cfg = config.Config()
            exec_etapas.registrar_log(f"config.toml inválido; usando padrões locais: {exc}")
        cli._terminate_local(state)
        cli.remote.Remote(session=state.session, cfg=cfg).stop()
        if confirmed:
            try:
                config.clear_state(expected_session=state.session)
            except config.StateFileError as exc:
                exec_etapas.registrar_log(str(exc))
                confirmed = False
        if confirmed:
            with contextlib.redirect_stdout(io.StringIO()):
                cli._restore_harness(lambda _msg: None)
            exec_etapas.concluir(3, "estado limpo")
        else:
            exec_etapas.concluir(3, "registro local mantido por segurança", aviso=True)

    det_tec = "\n".join(exec_etapas.detalhes_tecnicos)
    if confirmed:
        _mostrar_resultado(
            con,
            "down",
            titulo_ok=f"Sessão '{state.session}' encerrada e confirmada pelo Colab",
            duracao_s=exec_etapas.duracao_total(),
            detalhes_tecnicos=det_tec,
        )
    else:
        _renderizar_erro(
            con,
            f"Não foi possível confirmar a liberação da sessão '{state.session}'.",
            "O Colab ainda indica a sessão ativa ou falhou ao responder.",
            "Confira o painel do Google Colab no navegador para evitar gasto de créditos "
            "e rode `byom status`.",
            detalhes_tecnicos=det_tec,
        )
    return _perguntar_proximo_passo("down", ler_estado_local()) if ask_next else "menu"


class _ErroEtapa(Exception):
    def __init__(self, falha: str, causa: str, acao: str, *, detalhes_tecnicos: str = "") -> None:
        super().__init__(falha)
        self.falha = falha
        self.causa = causa
        self.acao = acao
        self.detalhes_tecnicos = detalhes_tecnicos


# ---------------------------------------------------------------------------
# Menu principal agrupado e loop de navegação (D1, D2, D3)
# ---------------------------------------------------------------------------


def _rotulo_item_menu(
    acao_id: str,
    estado: EstadoLocal,
    recomendado: str,
    sim: Simbolos,
    *,
    incluir_atalho: bool = True,
) -> str:
    atalho = M.ATALHOS_MENU[acao_id]
    rotulo = M.ACOES[acao_id][0]
    if acao_id == "up" and estado.sessao_ativa:
        # A sessão já existe: "Iniciar" viraria uma troca forçada. A mesma
        # posição passa a abrir o hub, que é o que o usuário precisa agora.
        rotulo = M.ACOES["hub"][0]
    prefixo = f"{atalho}. {rotulo}" if incluir_atalho else rotulo
    if acao_id == recomendado:
        prefixo += f" {sim.estrela} recomendado"

    aviso = ""
    if acao_id in ("selecionar_gpu", "selecionar_tarefa") and estado.sessao_ativa:
        aviso = " [requer encerrar sessão]"
    elif acao_id == "selecionar_tarefa" and not estado.ambiente_configurado:
        aviso = " [requer preparar ambiente]"
    elif acao_id == "up" and not estado.sessao_ativa:
        if not estado.ambiente_configurado:
            aviso = " [requer preparar ambiente]"
        elif not estado.perfil_id:
            aviso = " [requer selecionar tarefa]"
    elif acao_id in ("down", "chat", "imagem", "audio") and not estado.sessao_ativa:
        aviso = " [sem sessão ativa]"
    elif acao_id == "imagem" and estado.runtime != "image":
        aviso = " [requer runtime de imagem]"
    elif acao_id == "audio" and estado.runtime != "tts":
        aviso = " [requer runtime TTS]"

    return f"{prefixo}{aviso}"


def renderizar_menu_estatico(con: Console, estado: EstadoLocal) -> None:
    """Renderiza a tela inicial em texto estruturado (útil para snapshots/testes)."""
    renderizar_cabecalho(con, estado)
    sim = obter_simbolos(con)
    recomendado = proximo_passo_recomendado(estado)

    for acao_id in M.MENU_INICIAL:
        linha = _rotulo_item_menu(acao_id, estado, recomendado, sim)
        estilo = "green" if acao_id == recomendado else ""
        # `markup=False`: os avisos usam colchetes e Rich os trataria como estilo.
        con.print(f"  {linha}", style=estilo, markup=False)
        descricao = (
            M.DESCRICOES_MENU["hub"]
            if acao_id == "up" and estado.sessao_ativa
            else M.DESCRICOES_MENU.get(acao_id, "")
        )
        con.print(f"     {descricao}", style="dim")

    con.print("  q. Sair")
    saida = (
        M.SAIDA_AVISO
        if estado.sessao_ativa or estado.erro_estado
        else M.SAIDA_SEM_SESSAO
    )
    con.print(f"     {saida}", style="dim")
    con.print()
    con.print(M.TECLAS_MENU, style="dim")


def _construir_escolhas_menu(estado: EstadoLocal, sim: Simbolos) -> tuple[list[Any], Any]:
    import questionary

    recomendado = proximo_passo_recomendado(estado)
    escolhas: list[Any] = []
    escolha_padrao: Any = None
    for acao_id in M.MENU_INICIAL:
        descricao = (
            M.DESCRICOES_MENU["hub"]
            if acao_id == "up" and estado.sessao_ativa
            else M.DESCRICOES_MENU.get(acao_id, "")
        )
        disabled = None
        if acao_id == "selecionar_tarefa":
            if estado.sessao_ativa:
                disabled = "encerre a sessão ativa antes de trocar o modelo"
            elif not estado.ambiente_configurado:
                disabled = "prepare o ambiente local primeiro"
        elif acao_id == "up" and not estado.sessao_ativa:
            if not estado.ambiente_configurado:
                disabled = "prepare o ambiente local primeiro"
            elif not estado.perfil_id:
                disabled = "selecione uma tarefa e um modelo primeiro"
        item = questionary.Choice(
            title=_rotulo_item_menu(acao_id, estado, recomendado, sim, incluir_atalho=False),
            value=acao_id,
            shortcut_key=M.ATALHOS_MENU[acao_id],
            description=descricao,
            disabled=disabled,
        )
        if acao_id == recomendado:
            escolha_padrao = item
        escolhas.append(item)
    escolhas.append(
        questionary.Choice(
            title="Sair",
            value="__sair__",
            shortcut_key="q",
            description=(
                M.SAIDA_AVISO
                if estado.sessao_ativa or estado.erro_estado
                else M.SAIDA_SEM_SESSAO
            ),
        )
    )
    return escolhas, escolha_padrao


def _despachar_acao(con: Console, cli: Any, acao_id: str) -> str:
    estado = ler_estado_local()
    if acao_id == "init":
        return _executar_init(con, cli, estado)
    if acao_id in ("selecionar_tarefa", "selecionar_gpu"):
        return _executar_selecionar_tarefa(con, estado)
    if acao_id == "configure":
        return _executar_gpu_modelo(con, estado)
    if acao_id == "hub":
        return _executar_hub(con, cli, estado)
    if acao_id == "imagem":
        return _executar_imagem(con, cli, estado)
    if acao_id == "audio":
        return _executar_audio(con, cli, estado)
    if acao_id == "harness":
        return _executar_harness(con, cli, estado)
    if acao_id == "up":
        # Com sessão ativa, o rótulo da opção 3 é "O que fazer agora?".
        if estado.sessao_ativa:
            return _executar_hub(con, cli, estado)
        return _executar_up(con, cli, estado)
    if acao_id == "status":
        return _executar_status(con, cli, estado)
    if acao_id == "down":
        return _executar_down(con, cli, estado)
    if acao_id == "chat":
        return _executar_chat(con, cli, estado)
    return "menu"


def mostrar_menu(cli: Any) -> None:
    """Abre o menu principal. Chamado apenas pelo callback da CLI."""
    global console
    if bool(os.environ.get("NO_COLOR")) != bool(console.no_color):
        console = criar_console()
    try:
        import questionary
    except ImportError:
        console.print(M.ERRO.format(**_partes_erro_inesperado(Path("questionary"))), style="red")
        raise typer.Exit(2) from None

    sim = obter_simbolos(console)
    erros_consecutivos = 0
    proxima_acao: str | None = None

    while True:
        try:
            if proxima_acao is None:
                estado = ler_estado_local()
                renderizar_cabecalho(console, estado)
                escolhas, _escolha_padrao = _construir_escolhas_menu(estado, sim)
                escolha = questionary.select(
                    M.MENU_PERGUNTA,
                    choices=escolhas,
                    use_shortcuts=True,
                    use_jk_keys=False,
                    style=_estilo_select(),
                    instruction=M.TECLAS_MENU,
                ).ask()
                if escolha is None:
                    escolha = "__sair__"
                if escolha == "__sair__":
                    if _sair_com_sessao(console, cli, estado):
                        break
                    continue
                acao_id = str(escolha)
            else:
                acao_id = proxima_acao
                proxima_acao = None

            destino = _despachar_acao(console, cli, acao_id)
            if destino.startswith("acao:"):
                proxima_acao = destino.split(":", 1)[1]
            erros_consecutivos = 0
        except (KeyboardInterrupt, typer.Abort):
            console.print()
            if _sair_com_sessao(console, cli, ler_estado_local()):
                console.print(_erro("cancelado"), style="yellow")
                break
            proxima_acao = None
            continue
        except _ErroEtapa as exc:
            _renderizar_erro(
                console,
                exc.falha,
                exc.causa,
                exc.acao,
                detalhes_tecnicos=exc.detalhes_tecnicos,
            )
            try:
                _aguardar_enter(console)
            except KeyboardInterrupt:
                console.print(_erro("cancelado"), style="yellow")
                break
            proxima_acao = None
        except Exception as exc:  # noqa: BLE001 - nunca falhar em silêncio
            erros_consecutivos += 1
            caminho = _log_erro(exc)
            partes = _partes_erro_inesperado(caminho)
            _renderizar_erro(
                console,
                partes["falha"],
                partes["causa"],
                partes["acao"],
                detalhes_tecnicos=f"{type(exc).__name__}: {exc}",
            )
            proxima_acao = None
            if erros_consecutivos >= 3:
                console.print(
                    "Três falhas consecutivas. Encerrando a interface para evitar repetição.",
                    style="red",
                )
                break
            try:
                _aguardar_enter(console)
            except KeyboardInterrupt:
                console.print(_erro("cancelado"), style="yellow")
                break
        finally:
            console.show_cursor()
