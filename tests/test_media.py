"""Testes unitários diretos da camada pura `byom.media` (sem Tkinter)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from byom import config, media

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_generate_image_envia_json_e_salva_png(tmp_path: Path):
    seen: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content.decode())))
        b64 = base64.b64encode(PNG_1X1).decode()
        return httpx.Response(200, json={"data": [{"b64_json": b64}]})

    req = media.ImageRequest(
        prompt="um robo pintando",
        size="1024x1024",
        steps=20,
        guidance=2.5,
        output_dir=tmp_path,
    )
    res = media.generate_or_edit_image(4000, req, transport=httpx.MockTransport(handler))

    assert seen == [
        (
            "/v1/images/generations",
            {
                "prompt": "um robo pintando",
                "size": "1024x1024",
                "steps": 20,
                "guidance": 2.5,
                "response_format": "b64_json",
            },
        )
    ]
    assert res.data == PNG_1X1
    assert res.saved_path.parent == tmp_path
    assert res.saved_path.suffix == ".png"
    assert res.saved_path.read_bytes() == PNG_1X1


def test_edit_image_envia_multipart_e_schedule(tmp_path: Path):
    ref = tmp_path / "ref.png"
    ref.write_bytes(PNG_1X1)
    out_dir = tmp_path / "out"
    seen_body = b""
    seen_path = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_body, seen_path
        seen_path = request.url.path
        seen_body = request.content
        b64 = base64.b64encode(PNG_1X1).decode()
        return httpx.Response(200, json={"data": [{"b64_json": b64}]})

    req = media.ImageRequest(
        prompt="mude o fundo",
        images=(ref,),
        steps=8,
        guidance=1.0,
        sample_method="euler",
        custom_sigmas=(1.0, 0.5, 0.0),
        output_dir=out_dir,
    )
    res = media.generate_or_edit_image(4000, req, transport=httpx.MockTransport(handler))

    assert seen_path == "/v1/images/edits"
    assert b'name="image[]"' in seen_body
    assert b"<sd_cpp_extra_args>" in seen_body
    assert b'"sample_method":"euler"' in seen_body
    assert res.saved_path.parent == out_dir


def test_prompt_with_schedule_preserva_tag_existente():
    tagged = 'gato <sd_cpp_extra_args>{"sample_params":{"sample_steps":4}}</sd_cpp_extra_args>'
    req = media.ImageRequest(prompt=tagged, steps=25, guidance=1.0)
    assert media.prompt_with_schedule(req) == tagged


def test_image_erros_de_validacao_e_resposta(tmp_path: Path):
    with pytest.raises(media.MediaError, match="vazio"):
        media.send_image_request(4000, media.ImageRequest(prompt="   "))

    with pytest.raises(media.MediaError, match="não encontrada"):
        media.send_image_request(
            4000,
            media.ImageRequest(prompt="ok", images=(tmp_path / "missing.png",)),
        )

    def bad_json(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": []})

    with pytest.raises(media.MediaError, match="b64_json"):
        media.send_image_request(
            4000,
            media.ImageRequest(prompt="ok"),
            transport=httpx.MockTransport(bad_json),
        )

    def err_501(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(501, json={"error": {"message": "needs vision"}})

    with pytest.raises(media.MediaError, match="needs vision"):
        media.send_image_request(
            4000,
            media.ImageRequest(prompt="ok"),
            transport=httpx.MockTransport(err_501),
        )


def test_generate_audio_salva_wav_e_mp3(tmp_path: Path):
    seen_bodies: list[dict] = []

    def make_handler(content_type: str, payload: bytes):
        def handler(request: httpx.Request) -> httpx.Response:
            seen_bodies.append(json.loads(request.content.decode()))
            return httpx.Response(200, content=payload, headers={"content-type": content_type})

        return handler

    wav_res = media.generate_audio(
        4000,
        media.AudioRequest(
            text=" Olá mundo ", voice="vivian", language="Portuguese", output_dir=tmp_path
        ),
        transport=httpx.MockTransport(make_handler("audio/wav", b"RIFFDATA")),
    )
    assert seen_bodies[0] == {"input": "Olá mundo", "voice": "vivian", "language": "Portuguese"}
    assert wav_res.saved_path.suffix == ".wav"
    assert wav_res.saved_path.read_bytes() == b"RIFFDATA"

    mp3_res = media.generate_audio(
        4000,
        media.AudioRequest(text="Hello", voice="ryan", language="English", output_dir=tmp_path),
        transport=httpx.MockTransport(make_handler("audio/mpeg", b"ID3MP3")),
    )
    assert mp3_res.saved_path.suffix == ".mp3"
    assert mp3_res.saved_path.read_bytes() == b"ID3MP3"


def test_generate_audio_erros(tmp_path: Path):
    with pytest.raises(media.MediaError, match="vazio"):
        media.generate_audio(4000, media.AudioRequest(text="  ", output_dir=tmp_path))

    def json_error(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"error": {"message": "tts down"}},
            headers={"content-type": "application/json"},
        )

    with pytest.raises(media.MediaError, match="tts down"):
        media.generate_audio(
            4000,
            media.AudioRequest(text="oi", output_dir=tmp_path),
            transport=httpx.MockTransport(json_error),
        )

    def empty_bytes(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"", headers={"content-type": "audio/wav"})

    with pytest.raises(media.MediaError, match="vazia"):
        media.generate_audio(
            4000,
            media.AudioRequest(text="oi", output_dir=tmp_path),
            transport=httpx.MockTransport(empty_bytes),
        )


def test_list_voices_suporta_dict_e_lista():
    voices_dict = media.list_voices(
        4000,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"voices": ["vivian", "ryan"]})
        ),
    )
    assert voices_dict == ["vivian", "ryan"]

    voices_list = media.list_voices(
        4000,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=["serena"])),
    )
    assert voices_list == ["serena"]

    with pytest.raises(media.MediaError, match="HTTP 503"):
        media.list_voices(
            4000,
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(503, json={"error": {"message": "down"}})
            ),
        )


def test_generation_defaults_e_profile_vision_capability():
    cfg_turbo = config.Config()
    config.apply_profile(cfg_turbo, "qwen-image-2.1-turbo-uncensored-q4k")
    defaults = media.generation_defaults(cfg_turbo)
    assert defaults["steps"] == 8
    assert media.profile_vision_capability(cfg_turbo) is True

    cfg_flux = config.Config()
    config.apply_profile(cfg_flux, "flux-3-image-klein-q5k")
    assert media.profile_vision_capability(cfg_flux) is False

    cfg_none = config.Config()
    assert media.profile_vision_capability(cfg_none) is None
