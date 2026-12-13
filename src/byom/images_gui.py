"""GUI Tkinter para geração e edição de imagens pelo proxy local do byom.

O módulo separa o transporte (`send_request`, `save_result`) da janela para que
a lógica possa ser testada sem abrir um display. O Tkinter só é importado em
`launch`; assim, importar este módulo não exige `python3-tk`.
"""

from __future__ import annotations

import base64
import contextlib
import json
import mimetypes
import queue
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from . import catalog, config

#: Tempo de leitura generoso: uma imagem de 30 passos na T4 pode levar minutos.
DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=600.0, write=30.0, pool=5.0)
SUPPORTED_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
SD_EXTRA_TAG = "sd_cpp_extra_args"
FALLBACK_DEFAULTS: dict[str, int | float] = {"steps": 25, "guidance": 1.0}


class ImageGuiError(RuntimeError):
    """Erro com mensagem pronta para a interface, nunca um traceback."""


@dataclass(frozen=True)
class ImageRequest:
    prompt: str
    images: tuple[Path, ...]
    size: str
    steps: int
    guidance: float
    output_dir: Path
    sample_method: str | None = None
    custom_sigmas: tuple[float, ...] | None = None


@dataclass(frozen=True)
class ImageResult:
    data: bytes
    saved_path: Path


def default_output_dir() -> Path:
    """Pasta padrão de saída, a mesma usada pela tela de imagem da TUI."""
    return config.byom_home() / "images"


def generation_defaults(cfg: config.Config) -> dict[str, int | float | str | list[float]]:
    """Schedule documentado pelo modelo ativo, com fallback se o perfil sumiu."""
    try:
        model_id, _variant_id = config.active_catalog_ref(cfg)
        return dict(catalog.model_by_id(model_id).generation_defaults)
    except ValueError:
        return dict(FALLBACK_DEFAULTS)


def profile_vision_capability(cfg: config.Config) -> bool | None:
    """`True`/`False` quando o perfil declara papéis de imagem; `None` se não dá para saber."""
    if not cfg.profile:
        return None
    try:
        profile = config.load_profile(cfg.profile)
    except ValueError:
        return None
    roles = (profile.worker or {}).get("image_roles")
    if not isinstance(roles, dict):
        return None
    return bool(roles.get("vision"))


def _error_message(response: httpx.Response) -> str:
    """Mensagem curta do erro do servidor, sem despejar o corpo inteiro."""
    try:
        payload = response.json()
    except ValueError:
        text = response.text.strip()
        return text[:500] or f"HTTP {response.status_code}"
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])
        if payload.get("message"):
            return str(payload["message"])
    return str(payload)[:500]


def _prompt_with_schedule(request: ImageRequest) -> str:
    """Anexa o bloco nativo que o sd-server lê em `/v1/images/edits`.

    Um prompt que já traz `<sd_cpp_extra_args>` é preservado: o gateway faz a
    mesma checagem e duas tags conflitantes fariam o sd-server ignorar uma delas.
    """
    if f"<{SD_EXTRA_TAG}>" in request.prompt:
        return request.prompt
    params: dict[str, Any] = {
        "sample_steps": request.steps,
        "guidance": {"txt_cfg": request.guidance},
    }
    if request.sample_method is not None:
        params["sample_method"] = request.sample_method
    if request.custom_sigmas is not None:
        params["custom_sigmas"] = list(request.custom_sigmas)
    block = json.dumps({"sample_params": params}, separators=(",", ":"))
    return f"{request.prompt} <{SD_EXTRA_TAG}>{block}</{SD_EXTRA_TAG}>"


def _mime_for(path: Path) -> str:
    guessed, _encoding = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _decode_image(response: httpx.Response) -> bytes:
    try:
        payload = response.json()
        encoded = payload["data"][0]["b64_json"]
        return base64.b64decode(encoded)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ImageGuiError(
            "A resposta não trouxe `data[0].b64_json`; o servidor pode ter mudado o formato."
        ) from exc


def _post_generations(client: httpx.Client, request: ImageRequest) -> httpx.Response:
    return client.post(
        "/v1/images/generations",
        json={
            "prompt": request.prompt,
            "size": request.size,
            "steps": request.steps,
            "guidance": request.guidance,
            "response_format": "b64_json",
        },
    )


def _post_edits(client: httpx.Client, request: ImageRequest) -> httpx.Response:
    data = {
        "prompt": _prompt_with_schedule(request),
        "size": request.size,
        "n": "1",
    }
    with contextlib.ExitStack() as stack:
        files = []
        for path in request.images:
            handle = stack.enter_context(path.open("rb"))
            files.append(("image[]", (path.name, handle, _mime_for(path))))
        return client.post("/v1/images/edits", data=data, files=files)


def send_request(
    proxy_port: int,
    request: ImageRequest,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout = DEFAULT_TIMEOUT,
) -> bytes:
    """Envia geração (sem imagens) ou edição (com uma ou mais imagens)."""
    if request.images:
        for path in request.images:
            if not path.is_file():
                raise ImageGuiError(f"Imagem não encontrada: {path}")
    with httpx.Client(
        base_url=f"http://127.0.0.1:{proxy_port}",
        transport=transport,
        timeout=timeout,
    ) as client:
        try:
            response = (
                _post_edits(client, request)
                if request.images
                else _post_generations(client, request)
            )
        except (httpx.HTTPError, OSError) as exc:
            raise ImageGuiError(f"Não foi possível falar com o proxy local: {exc}") from exc
    if response.status_code != 200:
        raise ImageGuiError(
            f"A requisição falhou (HTTP {response.status_code}): {_error_message(response)}"
        )
    return _decode_image(response)


def _suffix_for(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    return ".png"


def save_result(data: bytes, directory: Path) -> Path:
    """Salva a imagem na pasta escolhida, com nome único por timestamp."""
    target = Path(directory).expanduser()
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ImageGuiError(f"Não foi possível criar a pasta de saída {target}: {exc}") from exc
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    path = target / f"imagem-{stamp}{_suffix_for(data)}"
    try:
        path.write_bytes(data)
    except OSError as exc:
        raise ImageGuiError(f"Não foi possível salvar a imagem em {path}: {exc}") from exc
    return path


def _model_label(cfg: config.Config) -> str:
    try:
        model_id, _variant_id = config.active_catalog_ref(cfg)
        return catalog.model_by_id(model_id).name
    except ValueError:
        return cfg.model or "modelo não identificado"


class ImagesApp:
    """Janela Tkinter. Construída apenas com um display disponível."""

    def __init__(self, root: Any, cfg: config.Config) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.cfg = cfg
        self.images: list[Path] = []
        self.results: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.busy = False
        self._preview: Any = None
        self._output_dir = default_output_dir()
        defaults = generation_defaults(cfg)
        self._steps = int(defaults.get("steps", 25))
        self._guidance = float(defaults.get("guidance", 1.0))
        method = defaults.get("sample_method")
        self._sample_method = method if isinstance(method, str) else None
        sigmas = defaults.get("custom_sigmas")
        self._custom_sigmas = (
            tuple(float(value) for value in sigmas) if isinstance(sigmas, list) else None
        )
        self._vision = profile_vision_capability(cfg)
        self._build()
        self._poll_results()

    def _build(self) -> None:
        tk, ttk = self.tk, self.ttk
        self.root.title("BYOM Images")
        self.root.geometry("900x760")
        self.root.minsize(720, 600)

        main = ttk.Frame(self.root, padding=12)
        main.grid(row=0, column=0, sticky="nsew")
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)

        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        title = ttk.Label(
            header,
            text=f"Modelo: {_model_label(self.cfg)}",
            font=("TkDefaultFont", 11, "bold"),
        )
        title.grid(row=0, column=0, sticky="w")
        ttk.Label(
            header,
            text=f"API: http://127.0.0.1:{self.cfg.proxy_port}/v1",
        ).grid(row=1, column=0, sticky="w")
        capability = {
            True: "Edição com imagens: disponível",
            False: "Edição com imagens: indisponível neste perfil (sem papel `vision`)",
            None: "Edição com imagens: capacidade não declarada pelo perfil",
        }[self._vision]
        ttk.Label(header, text=capability).grid(row=2, column=0, sticky="w")

        prompt_frame = ttk.LabelFrame(main, text="Prompt", padding=8)
        prompt_frame.grid(row=1, column=0, sticky="nsew", pady=(10, 6))
        prompt_frame.columnconfigure(0, weight=1)
        prompt_frame.rowconfigure(0, weight=1)
        self.prompt = tk.Text(prompt_frame, height=7, wrap="word", undo=True)
        self.prompt.grid(row=0, column=0, sticky="nsew")
        prompt_scroll = ttk.Scrollbar(prompt_frame, orient="vertical", command=self.prompt.yview)
        prompt_scroll.grid(row=0, column=1, sticky="ns")
        self.prompt.configure(yscrollcommand=prompt_scroll.set)

        images_frame = ttk.LabelFrame(main, text="Imagens de referência (opcional)", padding=8)
        images_frame.grid(row=2, column=0, sticky="nsew", pady=6)
        images_frame.columnconfigure(0, weight=1)
        self.image_list = tk.Listbox(images_frame, height=5, selectmode="extended")
        self.image_list.grid(row=0, column=0, sticky="nsew")
        image_scroll = ttk.Scrollbar(images_frame, orient="vertical", command=self.image_list.yview)
        image_scroll.grid(row=0, column=1, sticky="ns")
        self.image_list.configure(yscrollcommand=image_scroll.set)
        buttons = ttk.Frame(images_frame)
        buttons.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Button(buttons, text="Adicionar imagens...", command=self._add_images).pack(side="left")
        ttk.Button(buttons, text="Remover selecionada(s)", command=self._remove_images).pack(
            side="left", padx=6
        )
        ttk.Button(buttons, text="Limpar", command=self._clear_images).pack(side="left")

        options = ttk.LabelFrame(main, text="Opções", padding=8)
        options.grid(row=3, column=0, sticky="ew", pady=6)
        options.columnconfigure(3, weight=1)
        ttk.Label(options, text="Tamanho:").grid(row=0, column=0, sticky="w")
        self.size = ttk.Combobox(
            options,
            values=["1024x1024", "1152x864", "864x1152", "768x1152", "1152x768"],
            width=12,
        )
        self.size.set("1024x1024")
        self.size.grid(row=0, column=1, sticky="w", padx=(4, 12))
        ttk.Label(options, text="Passos:").grid(row=0, column=2, sticky="w")
        self.steps = tk.Spinbox(options, from_=1, to=1000, width=7)
        self.steps.delete(0, "end")
        self.steps.insert(0, str(self._steps))
        self.steps.grid(row=0, column=3, sticky="w", padx=(4, 12))
        ttk.Label(options, text="Guidance:").grid(row=0, column=4, sticky="w")
        self.guidance = ttk.Entry(options, width=8)
        self.guidance.insert(0, f"{self._guidance:g}")
        self.guidance.grid(row=0, column=5, sticky="w", padx=(4, 12))

        ttk.Label(options, text="Salvar em:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.output = ttk.Entry(options)
        self.output.insert(0, str(self._output_dir))
        self.output.grid(row=1, column=1, columnspan=4, sticky="ew", padx=(4, 6), pady=(8, 0))
        ttk.Button(options, text="Escolher pasta...", command=self._choose_output).grid(
            row=1, column=5, sticky="e", pady=(8, 0)
        )

        actions = ttk.Frame(main)
        actions.grid(row=4, column=0, sticky="ew", pady=6)
        self.generate_button = ttk.Button(actions, text="Gerar imagem", command=self._generate)
        self.generate_button.pack(side="left")
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=220)
        self.progress.pack(side="left", padx=10)

        self.status = ttk.Label(main, text="Pronto.", anchor="w")
        self.status.grid(row=5, column=0, sticky="ew")

        log_frame = ttk.LabelFrame(main, text="Feedback", padding=8)
        log_frame.grid(row=6, column=0, sticky="nsew", pady=(6, 0))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        main.rowconfigure(6, weight=1)
        self.log = tk.Text(log_frame, height=9, wrap="word", state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=log_scroll.set)

    # -- imagens ---------------------------------------------------------
    def _add_images(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askopenfilenames(
            title="Escolha uma ou mais imagens",
            filetypes=[
                ("Imagens", " ".join(f"*{suffix}" for suffix in SUPPORTED_SUFFIXES)),
                ("Todos os arquivos", "*.*"),
            ],
        )
        for name in chosen:
            path = Path(name)
            if path not in self.images:
                self.images.append(path)
        self._refresh_images()
        if self.images:
            self._log(f"{len(self.images)} imagem(ns) selecionada(s).")

    def _remove_images(self) -> None:
        selected = list(self.image_list.curselection())
        for index in reversed(selected):
            del self.images[index]
        self._refresh_images()

    def _clear_images(self) -> None:
        self.images.clear()
        self._refresh_images()

    def _refresh_images(self) -> None:
        self.image_list.delete(0, "end")
        for path in self.images:
            try:
                size = path.stat().st_size
                self.image_list.insert("end", f"{path.name}  ({size:,} bytes)")
            except OSError:
                self.image_list.insert("end", f"{path.name}  (indisponível)")

    # -- saída -----------------------------------------------------------
    def _choose_output(self) -> None:
        from tkinter import filedialog

        chosen = filedialog.askdirectory(
            title="Escolha a pasta de saída",
            initialdir=str(self._output_dir),
        )
        if chosen:
            self._output_dir = Path(chosen)
            self.output.delete(0, "end")
            self.output.insert(0, chosen)

    # -- execução --------------------------------------------------------
    def _generate(self) -> None:
        if self.busy:
            return
        prompt = self.prompt.get("1.0", "end").strip()
        if not prompt:
            self._fail("Escreva um prompt antes de gerar.")
            return
        try:
            steps = int(self.steps.get())
            guidance = float(self.guidance.get())
        except ValueError:
            self._fail("Passos e guidance precisam ser números.")
            return
        if not 1 <= steps <= 1000 or not 0 < guidance <= 1000:
            self._fail("Use passos entre 1 e 1000 e guidance maior que zero.")
            return
        output_text = self.output.get().strip()
        if not output_text:
            self._fail("Escolha a pasta de saída.")
            return
        output_dir = Path(output_text).expanduser()
        images = tuple(self.images)
        if images and self._vision is False:
            self._fail(
                "Este perfil não declara o papel `vision`, então /v1/images/edits "
                "responde 501. Remova as imagens ou selecione um perfil com visão."
            )
            return
        request = ImageRequest(
            prompt=prompt,
            images=images,
            size=self.size.get(),
            steps=steps,
            guidance=guidance,
            output_dir=output_dir,
            sample_method=self._sample_method,
            custom_sigmas=self._custom_sigmas,
        )
        self._set_busy(True)
        self._log(
            f"Enviando {'edição com ' + str(len(images)) + ' imagem(ns)' if images else 'geração'}"
            f" para http://127.0.0.1:{self.cfg.proxy_port} ..."
        )
        thread = threading.Thread(target=self._worker, args=(request,), daemon=True)
        thread.start()

    def _worker(self, request: ImageRequest) -> None:
        try:
            data = send_request(self.cfg.proxy_port, request)
            saved = save_result(data, request.output_dir)
            self.results.put(("ok", (saved, data)))
        except Exception as exc:  # a thread nunca pode derrubar a janela
            self.results.put(("erro", str(exc)))

    def _poll_results(self) -> None:
        try:
            kind, payload = self.results.get_nowait()
        except queue.Empty:
            self.root.after(100, self._poll_results)
            return
        self._set_busy(False)
        if kind == "ok":
            saved, data = payload
            self._log(f"Imagem salva em {saved} ({len(data):,} bytes).")
            self._set_status(f"Concluído: {saved}")
            self._show_preview(saved)
        else:
            self._fail(str(payload))
        self.root.after(100, self._poll_results)

    def _show_preview(self, path: Path) -> None:
        try:
            image = self.tk.PhotoImage(file=str(path))
        except self.tk.TclError:
            return
        factor = max(1, image.width() // 420, image.height() // 320)
        if factor > 1:
            image = image.subsample(factor, factor)
        self._preview = image
        if not hasattr(self, "preview_label"):
            self.preview_label = self.ttk.Label(self.root)
            self.preview_label.grid(row=1, column=0, sticky="s", padx=12, pady=(0, 12))
        self.preview_label.configure(image=image)

    # -- feedback --------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        if busy:
            self.generate_button.configure(state="disabled")
            self.progress.start(12)
            self._set_status("Gerando...")
        else:
            self.generate_button.configure(state="normal")
            self.progress.stop()

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _fail(self, message: str) -> None:
        self._set_status(message)
        self._log(f"ERRO: {message}")

    def _log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.configure(state="normal")
        self.log.insert("end", f"[{stamp}] {message}\n")
        self.log.see("end")
        self.log.configure(state="disabled")


def launch(cfg: config.Config) -> None:
    """Abre a janela; levanta `ImageGuiError` quando o Tkinter não pode iniciar."""
    try:
        import tkinter as tk
    except ImportError as exc:  # pragma: no cover - depende do sistema
        raise ImageGuiError(
            "Tkinter não está instalado. Instale o pacote do sistema "
            "(`python3-tk` no Debian/Ubuntu) e tente novamente."
        ) from exc
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - depende do display
        raise ImageGuiError(
            "Não foi possível abrir a janela Tkinter. Verifique se há um display "
            f"gráfico disponível (DISPLAY/WAYLAND_DISPLAY): {exc}"
        ) from exc
    ImagesApp(root, cfg)
    root.mainloop()
