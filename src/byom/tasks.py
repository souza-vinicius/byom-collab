"""Tarefas de alto nível e filtros puros sobre o catálogo.

A TUI escolhe primeiro a tarefa; estes helpers traduzem "Gerar Texto" etc.
para variantes compatíveis sem conhecer detalhes de tela. Nenhuma função aqui
aloca GPU ou lê arquivos locais.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from dataclasses import dataclass

from . import catalog

CHAT_RUNTIMES = frozenset({"vllm", "llama-cpp", "strata"})


@dataclass(frozen=True)
class Tarefa:
    id: str
    titulo: str
    descricao: str
    disponivel: bool = True
    motivo: str = ""


def tarefa_por_id(tarefa_id: str) -> Tarefa:
    for tarefa in TAREFAS:
        if tarefa.id == tarefa_id:
            return tarefa
    raise ValueError(f"Tarefa desconhecida: {tarefa_id!r}")


#: Ordem fixa da tela "Selecionar Tarefa". Vídeo fica visível e desabilitado
#: até existir um motor no catálogo; não inventamos uma opção que falharia.
TAREFAS: tuple[Tarefa, ...] = (
    Tarefa(
        "texto",
        "Gerar Texto",
        "Conversar, programar ou processar texto com modelos de chat.",
    ),
    Tarefa(
        "imagem",
        "Gerar Imagem",
        "Criar ou editar imagens com modelos de difusão.",
    ),
    Tarefa(
        "audio",
        "Gerar Áudio",
        "Sintetizar fala a partir de texto com modelos TTS.",
    ),
    Tarefa(
        "video",
        "Gerar Vídeo",
        "Criar vídeos a partir de texto ou imagem.",
        disponivel=False,
        motivo="Nenhum runtime de vídeo está configurado no catálogo.",
    ),
    Tarefa(
        "multimodal",
        "Multimodal",
        "Conversar enviando imagens e recebendo texto.",
    ),
)


def rows_para_tarefa(
    tarefa_id: str, rows: Iterable[catalog.CompatibleVariant]
) -> list[catalog.CompatibleVariant]:
    """Filtra variantes compatíveis com a tarefa escolhida."""
    if tarefa_id == "video":
        return []
    result: list[catalog.CompatibleVariant] = []
    for row in rows:
        if tarefa_id == "imagem":
            if row.runtime == "image":
                result.append(row)
            continue
        if tarefa_id == "audio":
            if row.runtime == "tts":
                result.append(row)
            continue
        if tarefa_id not in ("texto", "multimodal"):
            raise ValueError(f"Tarefa desconhecida: {tarefa_id!r}")
        if row.runtime not in CHAT_RUNTIMES:
            continue
        if tarefa_id == "multimodal":
            variant = catalog.variant_by_id(row.model_id, row.variant_id)
            if variant.vision_gib <= 0:
                continue
        result.append(row)
    return result


def familia_de(row: catalog.CompatibleVariant) -> str:
    """Provedor/linha dona do modelo; é o primeiro nível após a GPU."""
    return catalog.model_by_id(row.model_id).provider or "Outros"


def agrupar_por_familia(
    rows: Iterable[catalog.CompatibleVariant],
) -> dict[str, list[catalog.CompatibleVariant]]:
    grupos: dict[str, list[catalog.CompatibleVariant]] = {}
    for row in rows:
        grupos.setdefault(familia_de(row), []).append(row)
    return dict(sorted(grupos.items(), key=lambda item: item[0].casefold()))


def agrupar_por_modelo(
    rows: Iterable[catalog.CompatibleVariant],
) -> dict[str, list[catalog.CompatibleVariant]]:
    grupos: dict[str, list[catalog.CompatibleVariant]] = {}
    for row in rows:
        grupos.setdefault(row.model_id, []).append(row)
    return grupos


def recomendado(
    rows: Iterable[catalog.CompatibleVariant], gpu_id: str
) -> catalog.CompatibleVariant:
    """Escolhe a variante recomendada para a GPU.

    Prefere um perfil desenhado para a própria GPU, depois a maior janela de
    contexto e, em empate, a menor VRAM. Para imagem/TTS o contexto é 1, então
    a menor VRAM vence — o que é o recorte certo para teste.
    """

    def chave(row: catalog.CompatibleVariant) -> tuple[int, int, float, str]:
        exata = 1
        if row.profile_id:
            with contextlib.suppress(ValueError):
                exata = 0 if catalog.profile_context(row.profile_id).gpu_id == gpu_id else 1
        return (exata, -row.context_served, row.required_gib, row.variant_id)

    return min(rows, key=chave)
