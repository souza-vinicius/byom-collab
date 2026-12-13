"""Núcleo da GUI de imagens e o comando `byom images`."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from byom import cli, config, images_gui

PNG = b"\x89PNG\r\n\x1a\n" + b"conteudo-de-teste"
JPEG = b"\xff\xd8\xff" + b"conteudo-de-teste"


def _ok_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"created": 1, "data": [{"b64_json": base64.b64encode(PNG).decode()}]},
    )


def _request(tmp_path: Path, images: tuple[Path, ...] = ()) -> images_gui.ImageRequest:
    return images_gui.ImageRequest(
        prompt="uma paisagem",
        images=images,
        size="1024x1024",
        steps=30,
        guidance=3.0,
        output_dir=tmp_path,
    )


def test_geracao_sem_imagens_usa_json_e_salva(tmp_path: Path):
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return _ok_response()

    data = images_gui.send_request(4000, _request(tmp_path), transport=httpx.MockTransport(handler))
    saved = images_gui.save_result(data, tmp_path)

    assert seen["path"] == "/v1/images/generations"
    assert seen["body"] == {
        "prompt": "uma paisagem",
        "size": "1024x1024",
        "steps": 30,
        "guidance": 3.0,
        "response_format": "b64_json",
    }
    assert saved.parent == tmp_path
    assert saved.suffix == ".png"
    assert saved.read_bytes() == PNG


def test_edicao_com_multiplas_imagens_usa_multipart(tmp_path: Path):
    first = tmp_path / "primeira.png"
    second = tmp_path / "segunda.jpg"
    first.write_bytes(PNG)
    second.write_bytes(JPEG)
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["content_type"] = request.headers["content-type"]
        seen["body"] = request.content
        return _ok_response()

    data = images_gui.send_request(
        4000,
        _request(tmp_path, images=(first, second)),
        transport=httpx.MockTransport(handler),
    )

    assert seen["path"] == "/v1/images/edits"
    assert str(seen["content_type"]).startswith("multipart/form-data")
    body = seen["body"]
    assert isinstance(body, bytes)
    assert body.count(b'name="image[]"') == 2
    assert b"primeira.png" in body and b"segunda.jpg" in body
    assert b"uma paisagem" in body
    assert b"sample_steps" in body and b"txt_cfg" in body
    assert base64.b64decode(base64.b64encode(data)) == PNG


def test_edicao_inclui_o_schedule_completo_do_turbo(tmp_path: Path):
    image = tmp_path / "x.png"
    image.write_bytes(PNG)
    cfg = config.Config(profile="qwen-image-2.1-turbo-uncensored-q4k", runtime="image")
    defaults = images_gui.generation_defaults(cfg)
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        return _ok_response()

    images_gui.send_request(
        4000,
        images_gui.ImageRequest(
            prompt="melhore",
            images=(image,),
            size="1024x1024",
            steps=int(defaults["steps"]),
            guidance=float(defaults["guidance"]),
            output_dir=tmp_path,
            sample_method=defaults.get("sample_method"),
            custom_sigmas=tuple(defaults["custom_sigmas"]),
        ),
        transport=httpx.MockTransport(handler),
    )

    body = seen["body"]
    assert isinstance(body, bytes)
    assert b'"sample_method":"euler"' in body
    assert b'"custom_sigmas":[1.0,0.978453' in body


def test_prompt_com_sd_cpp_extra_args_nao_recebe_outra_tag(tmp_path: Path):
    tagged = 'melhore <sd_cpp_extra_args>{"strength":0.3}</sd_cpp_extra_args>'
    request = images_gui.ImageRequest(
        prompt=tagged,
        images=(),
        size="1024x1024",
        steps=30,
        guidance=3.0,
        output_dir=tmp_path,
    )

    assert images_gui._prompt_with_schedule(request) == tagged


def test_generation_defaults_tolera_perfil_removido():
    cfg = config.Config(profile="perfil-removido", runtime="image")

    assert images_gui.generation_defaults(cfg) == {"steps": 25, "guidance": 1.0}


def test_generation_defaults_do_turbo_incluem_sampler_e_sigmas():
    cfg = config.Config(profile="qwen-image-2.1-turbo-uncensored-q4k", runtime="image")

    defaults = images_gui.generation_defaults(cfg)

    assert defaults["sample_method"] == "euler"
    assert len(defaults["custom_sigmas"]) == 9


def test_erro_http_vira_mensagem_legivel(tmp_path: Path):
    image = tmp_path / "x.png"
    image.write_bytes(PNG)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            501, json={"error": {"message": "Image editing needs the `vision` role"}}
        )

    with pytest.raises(images_gui.ImageGuiError, match="vision"):
        images_gui.send_request(
            4000,
            _request(tmp_path, images=(image,)),
            transport=httpx.MockTransport(handler),
        )


def test_imagem_ausente_falha_antes_de_abrir_conexao(tmp_path: Path):
    with pytest.raises(images_gui.ImageGuiError, match="não encontrada"):
        images_gui.send_request(
            4000,
            _request(tmp_path, images=(tmp_path / "nao-existe.png",)),
        )


def test_salvar_detecta_jpeg_e_cria_pasta(tmp_path: Path):
    destino = tmp_path / "saida" / "aninhada"

    saved = images_gui.save_result(JPEG, destino)

    assert saved.parent == destino
    assert saved.suffix == ".jpg"
    assert saved.read_bytes() == JPEG


def test_resposta_sem_b64_json_explica_o_formato(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"url": "http://x/1.png"}]})

    with pytest.raises(images_gui.ImageGuiError, match="b64_json"):
        images_gui.send_request(4000, _request(tmp_path), transport=httpx.MockTransport(handler))


def test_capacidade_de_visao_vem_do_perfil():
    com_visao = config.Config(profile="qwen-image-2.1-q4km", runtime="image")
    sem_visao = config.Config(profile="flux-3-image-klein-q5k", runtime="image")
    sem_perfil = config.Config(runtime="image")

    assert images_gui.profile_vision_capability(com_visao) is True
    assert images_gui.profile_vision_capability(sem_visao) is False
    assert images_gui.profile_vision_capability(sem_perfil) is None


def test_comando_images_abre_a_gui(monkeypatch):
    cfg = config.Config(runtime="image", profile="qwen-image-2.1-q4km")
    state = config.State(session="s", endpoint="", nonce="n", created_at="now")
    chamadas: list[config.Config] = []
    monkeypatch.setattr(cli, "_load_config_or_die", lambda: cfg)
    monkeypatch.setattr(cli.config, "load_state", lambda: state)
    monkeypatch.setattr(images_gui, "launch", lambda value: chamadas.append(value))

    result = CliRunner().invoke(cli.app, ["images"])

    assert result.exit_code == 0, result.output
    assert chamadas == [cfg]


def test_comando_images_recusa_runtime_que_nao_e_imagem(monkeypatch):
    cfg = config.Config(runtime="llama-cpp")
    monkeypatch.setattr(cli, "_load_config_or_die", lambda: cfg)
    monkeypatch.setattr(cli.config, "load_state", lambda: None)

    result = CliRunner().invoke(cli.app, ["images"])

    assert result.exit_code == 1
    assert "perfil de imagem" in result.output


def test_comando_images_recusa_sem_sessao(monkeypatch):
    cfg = config.Config(runtime="image", profile="qwen-image-2.1-q4km")
    monkeypatch.setattr(cli, "_load_config_or_die", lambda: cfg)
    monkeypatch.setattr(cli.config, "load_state", lambda: None)

    result = CliRunner().invoke(cli.app, ["images"])

    assert result.exit_code == 1
    assert "Nenhuma sessão ativa" in result.output
