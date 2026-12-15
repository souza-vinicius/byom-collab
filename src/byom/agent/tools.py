"""Tools do agente (mídia, sessão Byom, workspace confinado) e política de risco."""

from __future__ import annotations

import json
import mimetypes
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
from langchain_core.tools import BaseTool, tool

from .. import catalog, config, local_llm, media, session, store, tasks
from ..workspace import ToolSecurityError, WorkspaceGuard

RiskLevel = Literal["safe", "confirm_write", "confirm_exec"]

TOOL_RISK_LEVELS: dict[str, RiskLevel] = {
    "byom_status": "safe",
    "byom_list_models": "safe",
    "list_audio_voices": "safe",
    "generate_image": "safe",
    "edit_image": "safe",
    "generate_audio": "safe",
    "list_files": "safe",
    "read_file": "safe",
    "search_files": "safe",
    "ls": "safe",
    "glob": "safe",
    "grep": "safe",
    "write_file": "confirm_write",
    "edit_file": "confirm_write",
    "delete": "confirm_exec",
    "execute": "confirm_exec",
    "run_command": "confirm_exec",
    "byom_start_session": "confirm_exec",
    "byom_stop_session": "confirm_exec",
}

INTERRUPT_ON_MAP: dict[str, bool] = {
    name: True for name, risk in TOOL_RISK_LEVELS.items() if risk != "safe"
}

_MAX_CMD_OUTPUT_CHARS = 16_384
_MAX_FILE_READ_LINES = 400
_IGNORED_DIRS = frozenset({".git", ".venv", "__pycache__", "node_modules", ".pytest_cache"})


@dataclass
class ToolContext:
    cfg: config.Config
    store: store.AppStore
    conversation_id: str | None
    workspace: WorkspaceGuard | None
    local_manager: local_llm.LocalRuntimeManager
    media_transport: httpx.BaseTransport | None = None
    on_artifact: Callable[[store.Artifact], None] | None = None


def _mime_for(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _resolve_allowed_input_image(ctx: ToolContext, raw_path: str) -> Path:
    images_root = media.default_images_dir().resolve()
    candidate = Path(raw_path.strip())
    if candidate.is_absolute():
        resolved = candidate.resolve()
        if resolved == images_root or images_root in resolved.parents:
            if resolved.is_file():
                return resolved
            raise ToolSecurityError(f"Imagem não encontrada: {raw_path}")
    else:
        in_images = (images_root / candidate).resolve()
        if (images_root in in_images.parents) and in_images.is_file():
            return in_images

    if ctx.workspace is not None:
        resolved = ctx.workspace.resolve(raw_path)
        if not resolved.is_file():
            raise ToolSecurityError(f"Imagem não encontrada no workspace: {raw_path}")
        return resolved

    raise ToolSecurityError(
        f"Imagem fora das pastas permitidas (workspace ou BYOM_HOME/images): {raw_path!r}"
    )


def _record_artifact(
    ctx: ToolContext,
    *,
    kind: str,
    path: Path,
    prompt: str | None,
    metadata: dict[str, Any],
) -> store.Artifact:
    artifact = ctx.store.add_artifact(
        kind=kind,
        path=path,
        mime_type=_mime_for(path),
        conversation_id=ctx.conversation_id,
        prompt=prompt,
        metadata=metadata,
    )
    if ctx.on_artifact is not None:
        ctx.on_artifact(artifact)
    return artifact


def make_media_tools(ctx: ToolContext) -> dict[str, BaseTool]:
    """Cria as tools de geração/edição de imagem e áudio TTS."""

    @tool
    def generate_image(
        prompt: str,
        size: Literal["1024x1024", "1152x864", "864x1152"] = "1024x1024",
    ) -> str:
        """Gera uma nova imagem do zero usando o runtime de imagem ativo no Colab."""
        defaults = media.generation_defaults(ctx.cfg)
        steps = int(defaults.get("steps", 25))
        guidance = float(defaults.get("guidance", 1.0))
        method = defaults.get("sample_method")
        sigmas = defaults.get("custom_sigmas")
        req = media.ImageRequest(
            prompt=prompt,
            size=size,
            steps=steps,
            guidance=guidance,
            sample_method=method if isinstance(method, str) else None,
            custom_sigmas=tuple(float(s) for s in sigmas) if isinstance(sigmas, list) else None,
        )
        try:
            res = media.generate_or_edit_image(
                ctx.cfg.proxy_port, req, transport=ctx.media_transport
            )
        except media.MediaError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        art = _record_artifact(
            ctx,
            kind="image",
            path=res.saved_path,
            prompt=prompt,
            metadata={"size": size, "steps": steps, "guidance": guidance, "bytes": len(res.data)},
        )
        return json.dumps(
            {
                "ok": True,
                "artifact_id": art.id,
                "path": str(res.saved_path),
                "bytes": len(res.data),
            },
            ensure_ascii=False,
        )

    @tool
    def edit_image(
        prompt: str,
        image_paths: list[str],
        size: Literal["1024x1024", "1152x864", "864x1152"] = "1024x1024",
    ) -> str:
        """Edita uma ou mais imagens existentes usando o runtime de imagem com visão no Colab."""
        if media.profile_vision_capability(ctx.cfg) is False:
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        "O perfil de imagem ativo não declara o papel `vision`, então "
                        "/v1/images/edits não está disponível. Use generate_image ou troque para "
                        "um perfil com visão (ex.: qwen-image-2.1-omni-uncensored-q4km)."
                    ),
                },
                ensure_ascii=False,
            )
        try:
            resolved = tuple(_resolve_allowed_input_image(ctx, p) for p in image_paths)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

        defaults = media.generation_defaults(ctx.cfg)
        steps = int(defaults.get("steps", 25))
        guidance = float(defaults.get("guidance", 1.0))
        method = defaults.get("sample_method")
        sigmas = defaults.get("custom_sigmas")
        req = media.ImageRequest(
            prompt=prompt,
            images=resolved,
            size=size,
            steps=steps,
            guidance=guidance,
            sample_method=method if isinstance(method, str) else None,
            custom_sigmas=tuple(float(s) for s in sigmas) if isinstance(sigmas, list) else None,
        )
        try:
            res = media.generate_or_edit_image(
                ctx.cfg.proxy_port, req, transport=ctx.media_transport
            )
        except media.MediaError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        art = _record_artifact(
            ctx,
            kind="image",
            path=res.saved_path,
            prompt=prompt,
            metadata={"size": size, "edited_from": [str(p) for p in resolved]},
        )
        return json.dumps(
            {
                "ok": True,
                "artifact_id": art.id,
                "path": str(res.saved_path),
                "bytes": len(res.data),
            },
            ensure_ascii=False,
        )

    @tool
    def generate_audio(
        text: str,
        voice: Literal[
            "vivian",
            "serena",
            "uncle_fu",
            "dylan",
            "eric",
            "ryan",
            "aiden",
            "ono_anna",
            "sohee",
        ] = "vivian",
        language: Literal[
            "Portuguese",
            "English",
            "Chinese",
            "Japanese",
            "Korean",
            "German",
            "French",
            "Russian",
            "Spanish",
            "Italian",
        ] = "Portuguese",
    ) -> str:
        """Sintetiza fala/áudio a partir de texto usando o runtime TTS ativo no Colab."""
        req = media.AudioRequest(text=text, voice=voice, language=language)
        try:
            res = media.generate_audio(
                ctx.cfg.proxy_port, req, transport=ctx.media_transport
            )
        except media.MediaError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        art = _record_artifact(
            ctx,
            kind="audio",
            path=res.saved_path,
            prompt=text,
            metadata={"voice": voice, "language": language, "bytes": len(res.data)},
        )
        return json.dumps(
            {
                "ok": True,
                "artifact_id": art.id,
                "path": str(res.saved_path),
                "bytes": len(res.data),
            },
            ensure_ascii=False,
        )

    @tool
    def list_audio_voices() -> str:
        """Lista as vozes disponíveis no endpoint TTS do Colab."""
        try:
            voices = media.list_voices(ctx.cfg.proxy_port, transport=ctx.media_transport)
        except media.MediaError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        return json.dumps({"ok": True, "voices": voices}, ensure_ascii=False)

    return {
        "generate_image": generate_image,
        "edit_image": edit_image,
        "generate_audio": generate_audio,
        "list_audio_voices": list_audio_voices,
    }


def make_byom_tools(ctx: ToolContext) -> dict[str, BaseTool]:
    """Cria as tools de consulta e gestão de sessão do Byom."""

    @tool
    def byom_status() -> str:
        """Consulta o estado real da sessão Colab, runtime ativo e modelo local llama.cpp."""
        snap = session.get_status(ctx.cfg, probe_colab=False, probe_usage=False)
        local_st = ctx.local_manager.status()
        payload = {
            "profile": snap.cfg.profile,
            "runtime": snap.cfg.runtime,
            "gpu": snap.cfg.gpu,
            "served_model_name": snap.cfg.served_model_name,
            "session": snap.state.session if snap.state else None,
            "daemon": snap.daemon,
            "local_llm": {
                "state": local_st.state,
                "model_id": local_st.model_id,
                "backend": local_st.backend,
                "rss_mib": local_st.rss_mib,
            },
        }
        return json.dumps(payload, ensure_ascii=False)

    @tool
    def byom_list_models(task: str = "", gpu: str = "") -> str:
        """Lista modelos compatíveis no catálogo do Byom, filtrados por tarefa e/ou GPU."""
        target_gpu = gpu.strip().upper() or ctx.cfg.gpu
        try:
            selection = catalog.compatible_variants(
                target_gpu,
                config.drafter_gib_by_profile(),
                config.kv_cache_dtype_by_profile(),
            )
            rows = list(selection.rows)
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        if task.strip():
            try:
                rows = tasks.rows_para_tarefa(task.strip().lower(), rows)
            except ValueError as exc:
                return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        items = [
            {
                "profile_id": r.profile_id,
                "model_id": r.model_id,
                "variant_id": r.variant_id,
                "runtime": r.runtime,
                "gpu": target_gpu,
                "required_gib": r.required_gib,
                "context_served": r.context_served,
            }
            for r in rows[:20]
        ]
        return json.dumps({"ok": True, "models": items}, ensure_ascii=False)

    @tool
    def byom_start_session(profile_id: str, force: bool = False) -> str:
        """Aplica um perfil e inicia uma sessão GPU no Google Colab (exige aprovação)."""
        try:
            configured = session.configure_profile(profile_id)
            state = session.start_session(configured.cfg, force=force)
        except session.SessionError as exc:
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)
        return json.dumps(
            {
                "ok": True,
                "session": state.session,
                "profile": configured.profile.id,
                "runtime": configured.cfg.runtime,
            },
            ensure_ascii=False,
        )

    @tool
    def byom_stop_session() -> str:
        """Encerra a sessão ativa no Google Colab e libera a GPU (exige aprovação)."""
        try:
            confirmed = session.stop_session(ctx.cfg)
        except session.SessionError as exc:
            return json.dumps({"ok": False, "error": exc.message}, ensure_ascii=False)
        return json.dumps({"ok": True, "confirmed": confirmed}, ensure_ascii=False)

    return {
        "byom_status": byom_status,
        "byom_list_models": byom_list_models,
        "byom_start_session": byom_start_session,
        "byom_stop_session": byom_stop_session,
    }


def make_workspace_tools(ctx: ToolContext, *, include_fs: bool = True) -> dict[str, BaseTool]:
    """Cria tools confinadas ao `WorkspaceGuard` (arquivos e execução de comandos)."""
    if ctx.workspace is None:
        return {}
    guard = ctx.workspace

    @tool
    def run_command(command: str, cwd: str = ".", timeout_s: int = 30) -> str:
        """Executa um comando shell dentro do workspace ativo (exige aprovação)."""
        if not command.strip():
            return json.dumps({"ok": False, "error": "Comando vazio."}, ensure_ascii=False)
        try:
            work_dir = guard.resolve(cwd)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        if not work_dir.is_dir():
            return json.dumps(
                {"ok": False, "error": f"Diretório não encontrado: {cwd}"},
                ensure_ascii=False,
            )
        bounded = max(1, min(int(timeout_s), 120))
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=str(work_dir),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=bounded,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return json.dumps(
                {"ok": False, "error": f"Comando excedeu timeout de {bounded}s."},
                ensure_ascii=False,
            )
        stdout = (proc.stdout or "")[:_MAX_CMD_OUTPUT_CHARS]
        stderr = (proc.stderr or "")[:_MAX_CMD_OUTPUT_CHARS]
        return json.dumps(
            {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": stdout,
                "stderr": stderr,
            },
            ensure_ascii=False,
        )

    result: dict[str, BaseTool] = {"run_command": run_command}
    if not include_fs:
        return result

    @tool
    def list_files(path: str = ".") -> str:
        """Lista arquivos e diretórios dentro do workspace ativo."""
        try:
            target = guard.resolve(path)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        if not target.is_dir():
            return json.dumps({"ok": False, "error": f"Não é diretório: {path}"})
        entries: list[str] = []
        for child in sorted(target.iterdir(), key=lambda p: p.name):
            if child.name in _IGNORED_DIRS:
                continue
            rel = guard.relative(child)
            entries.append(f"{rel}/" if child.is_dir() else rel)
            if len(entries) >= 200:
                break
        return json.dumps({"ok": True, "entries": entries}, ensure_ascii=False)

    @tool
    def read_file(path: str, start_line: int = 1, end_line: int = 200) -> str:
        """Lê linhas de um arquivo de texto dentro do workspace ativo."""
        try:
            target = guard.resolve(path)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        if not target.is_file():
            return json.dumps({"ok": False, "error": f"Arquivo não encontrado: {path}"})
        start = max(1, int(start_line))
        end = min(start + _MAX_FILE_READ_LINES - 1, max(start, int(end_line)))
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        selected = lines[start - 1 : end]
        numbered = "\n".join(f"{idx}: {ln}" for idx, ln in enumerate(selected, start=start))
        return json.dumps(
            {
                "ok": True,
                "path": guard.relative(target),
                "total_lines": len(lines),
                "content": numbered,
            },
            ensure_ascii=False,
        )

    @tool
    def search_files(query: str, path: str = ".") -> str:
        """Busca texto literal nos arquivos do workspace ativo."""
        needle = query.strip()
        if not needle:
            return json.dumps({"ok": False, "error": "Consulta vazia."})
        try:
            base = guard.resolve(path)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        matches: list[dict[str, Any]] = []
        candidates = [base] if base.is_file() else list(base.rglob("*"))
        for item in candidates:
            if any(part in _IGNORED_DIRS for part in item.parts):
                continue
            if not item.is_file():
                continue
            # Pula symlinks cujo destino escapa do workspace.
            try:
                guard.resolve(str(item))
            except ToolSecurityError:
                continue
            try:
                content = item.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for idx, line in enumerate(content.splitlines(), start=1):
                if needle in line:
                    matches.append(
                        {"path": guard.relative(item), "line": idx, "text": line[:200]}
                    )
                    if len(matches) >= 50:
                        return json.dumps({"ok": True, "matches": matches}, ensure_ascii=False)
        return json.dumps({"ok": True, "matches": matches}, ensure_ascii=False)

    @tool
    def write_file(path: str, content: str) -> str:
        """Cria ou sobrescreve um arquivo dentro do workspace ativo (exige aprovação)."""
        try:
            target = guard.resolve(path)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return json.dumps(
            {"ok": True, "path": guard.relative(target), "bytes": len(content.encode())},
            ensure_ascii=False,
        )

    @tool
    def edit_file(path: str, target: str, replacement: str) -> str:
        """Substitui um trecho exato em um arquivo do workspace (exige aprovação)."""
        try:
            resolved = guard.resolve(path)
        except ToolSecurityError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        if not resolved.is_file():
            return json.dumps({"ok": False, "error": f"Arquivo não encontrado: {path}"})
        current = resolved.read_text(encoding="utf-8", errors="replace")
        count = current.count(target)
        if count == 0:
            return json.dumps({"ok": False, "error": "Trecho alvo não encontrado no arquivo."})
        if count > 1:
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        f"Trecho alvo aparece {count} vezes; forneça contexto mais específico."
                    ),
                }
            )
        resolved.write_text(current.replace(target, replacement, 1), encoding="utf-8")
        return json.dumps({"ok": True, "path": guard.relative(resolved)}, ensure_ascii=False)

    result.update(
        {
            "list_files": list_files,
            "read_file": read_file,
            "search_files": search_files,
            "write_file": write_file,
            "edit_file": edit_file,
        }
    )
    return result


def build_tools(
    ctx: ToolContext,
    *,
    profile: Literal["deep_colab", "lean_local"],
    colab_runtime: str | None,
) -> list[BaseTool]:
    """Seleciona o conjunto de tools ideal para `deep_colab` ou `lean_local`."""
    media_tools = make_media_tools(ctx)
    byom_tools = make_byom_tools(ctx)

    if profile == "deep_colab":
        # No perfil `deep_colab`, o FilesystemBackend do Deep Agents fornece
        # `ls`/`read_file`/`write_file`/`edit_file`/`glob`/`grep` quando há workspace;
        # adicionamos apenas `run_command` + mídia + Byom.
        ws_tools = make_workspace_tools(ctx, include_fs=False)
        ordered = [
            *ws_tools.values(),
            *media_tools.values(),
            *byom_tools.values(),
        ]
        return ordered

    # Perfil `lean_local` (2B-3B): no máximo 5 ferramentas por contexto.
    selected: list[BaseTool] = [byom_tools["byom_status"]]
    if colab_runtime == "image":
        selected.extend([media_tools["generate_image"], media_tools["edit_image"]])
        if ctx.workspace is not None:
            ws_tools = make_workspace_tools(ctx, include_fs=True)
            selected.extend([ws_tools["list_files"], ws_tools["read_file"]])
        else:
            selected.append(byom_tools["byom_list_models"])
    elif colab_runtime == "tts":
        selected.extend([media_tools["generate_audio"], media_tools["list_audio_voices"]])
        if ctx.workspace is not None:
            ws_tools = make_workspace_tools(ctx, include_fs=True)
            selected.extend([ws_tools["list_files"], ws_tools["read_file"]])
    elif ctx.workspace is not None:
        ws_tools = make_workspace_tools(ctx, include_fs=True)
        selected.extend(
            [
                ws_tools["list_files"],
                ws_tools["read_file"],
                ws_tools["write_file"],
                ws_tools["run_command"],
            ]
        )
    return selected
