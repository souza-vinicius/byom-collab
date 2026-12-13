"""Tarefas de alto nível e filtros puros usados pela nova navegação da TUI."""

from __future__ import annotations

from byom import catalog, config, tasks


def _rows(gpu_id: str = "L4") -> list[catalog.CompatibleVariant]:
    return list(
        catalog.compatible_variants(
            gpu_id,
            config.drafter_gib_by_profile(),
            config.kv_cache_dtype_by_profile(),
        ).rows
    )


def test_tarefas_tem_video_desabilitado_e_multimodal_explicito():
    por_id = {tarefa.id: tarefa for tarefa in tasks.TAREFAS}

    assert por_id["video"].disponivel is False
    assert "runtime de vídeo" in por_id["video"].motivo
    assert "imagens" in por_id["multimodal"].descricao
    assert "texto" in por_id["multimodal"].descricao


def test_filtro_de_texto_inclui_chat_e_exclui_imagem_audio_e_video():
    rows = tasks.rows_para_tarefa("texto", _rows())

    assert rows
    assert {row.runtime for row in rows} <= {"vllm", "llama-cpp", "strata"}
    assert all(row.runtime not in ("image", "tts") for row in rows)
    assert tasks.rows_para_tarefa("video", _rows()) == []


def test_filtro_de_imagem_e_audio_usa_o_runtime():
    rows = _rows("L4")

    imagem = tasks.rows_para_tarefa("imagem", rows)
    audio = tasks.rows_para_tarefa("audio", rows)
    assert imagem and all(row.runtime == "image" for row in imagem)
    assert audio and all(row.runtime == "tts" for row in audio)


def test_multimodal_so_inclui_variantes_com_visao():
    linhas = tasks.rows_para_tarefa("multimodal", _rows("L4"))

    assert linhas
    for row in linhas:
        assert catalog.variant_by_id(row.model_id, row.variant_id).vision_gib > 0


def test_recomendado_prefere_perfil_da_gpu_e_maior_contexto():
    rows = [
        row
        for row in _rows("L4")
        if row.model_id == "qwen3.8-27b-gguf"
    ]

    escolhido = tasks.recomendado(rows, "L4")
    assert escolhido.context_served == max(row.context_served for row in rows)


def test_familias_agrupam_pelo_fornecedor():
    familias = tasks.agrupar_por_familia(tasks.rows_para_tarefa("texto", _rows("L4")))

    assert "Qwen (Alibaba Cloud)" in familias
    assert "Thinking Machines Lab" in familias
    assert all(
        tasks.familia_de(row) == "Qwen (Alibaba Cloud)"
        for row in familias["Qwen (Alibaba Cloud)"]
    )
