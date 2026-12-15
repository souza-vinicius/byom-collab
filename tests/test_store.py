"""Testes unitários da persistência SQLite (`byom.store`)."""

from __future__ import annotations

import os
from pathlib import Path

from byom import store


def test_store_crud_conversas_mensagens_artefatos_e_settings(tmp_path: Path):
    db_path = tmp_path / "app.db"
    st = store.AppStore(db_path)

    if os.name == "posix":
        assert db_path.stat().st_mode & 0o777 == 0o600

    c1 = st.create_conversation(title="Sessão Foto", brain_mode="auto", workspace=tmp_path)
    c2 = st.create_conversation(title="Código Python", brain_mode="local")
    assert len(st.list_conversations()) == 2

    st.add_message(
        c1.id,
        role="user",
        content="Gere um gato espacial",
    )
    m2 = st.add_message(
        c1.id,
        role="assistant",
        content="Imagem gerada.",
        thinking="Vou chamar generate_image",
        brain_target="local_llama",
        brain_model="qwen3.5-2b-q4km",
        tool_calls=[{"name": "generate_image", "args": {"prompt": "gato"}}],
    )
    assert m2.thinking == "Vou chamar generate_image"
    assert m2.tool_calls == [{"name": "generate_image", "args": {"prompt": "gato"}}]
    assert [m.role for m in st.list_messages(c1.id)] == ["user", "assistant"]

    # Busca encontra tanto por título quanto por conteúdo de mensagem.
    assert [c.id for c in st.list_conversations(search="espacial")] == [c1.id]
    assert [c.id for c in st.list_conversations(search="Python")] == [c2.id]

    art = st.add_artifact(
        kind="image",
        path=tmp_path / "gato.png",
        mime_type="image/png",
        conversation_id=c1.id,
        prompt="gato espacial",
        metadata={"size": "1024x1024"},
    )
    assert st.get_artifact(art.id) == art
    assert st.list_artifacts(kind="image") == [art]
    assert st.list_artifacts(kind="audio") == []

    # Atualizar e deletar conversa em cascata preserva artefato com conversation_id=None.
    updated = st.update_conversation(c2.id, title="Refatoração", workspace=None)
    assert updated is not None and updated.title == "Refatoração" and updated.workspace is None

    assert st.delete_conversation(c1.id) is True
    assert st.get_conversation(c1.id) is None
    assert st.list_messages(c1.id) == []
    kept = st.get_artifact(art.id)
    assert kept is not None and kept.conversation_id is None

    # Settings key-value.
    assert st.get_setting("missing", "fallback") == "fallback"
    st.set_setting("workspace", str(tmp_path))
    st.set_setting("brain_mode", "auto")
    assert st.get_setting("workspace") == str(tmp_path)
    assert st.all_settings() == {"brain_mode": "auto", "workspace": str(tmp_path)}


def test_store_se_autorecupera_apos_remocao_do_diretorio_em_disco(tmp_path: Path):
    import shutil

    byom_dir = tmp_path / "byom-home"
    db_path = byom_dir / "app.db"
    st = store.AppStore(db_path)
    st.set_setting("workspace", str(tmp_path))

    shutil.rmtree(byom_dir)
    assert not db_path.exists()

    assert st.get_setting("workspace") is None
    conv = st.create_conversation(title="Pós-uninstall")
    assert conv.title == "Pós-uninstall"
    assert db_path.is_file()


def test_store_recria_schema_quando_arquivo_db_esta_vazio_sem_tabelas(tmp_path: Path):
    import sqlite3

    db_path = tmp_path / "empty.db"
    st = store.AppStore(db_path)

    # Simula arquivo app.db existente mas sem tabelas (ex.: recriado vazio).
    sqlite3.connect(str(db_path)).close()
    with sqlite3.connect(str(db_path)) as conn:
        for (tbl,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall():
            conn.execute(f"DROP TABLE IF EXISTS {tbl}")
        conn.commit()

    assert st.list_artifacts() == []
    assert st.get_setting("workspace") is None
