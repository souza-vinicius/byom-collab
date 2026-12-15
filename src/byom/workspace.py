"""Confinamento estrito de caminhos de arquivo e diffs ao diretório de workspace."""

from __future__ import annotations

import difflib
from pathlib import Path


class ToolSecurityError(ValueError):
    """Violação de fronteira de workspace ou segurança de tool."""


class WorkspaceGuard:
    """Confina estritamente caminhos de leitura, escrita e execução ao `workspace_root`."""

    def __init__(self, root: Path) -> None:
        resolved = Path(root).expanduser().resolve()
        if not resolved.is_dir():
            raise ToolSecurityError(f"Workspace inválido (não é diretório): {resolved}")
        self.root = resolved

    def resolve(self, raw_path: str, *, allow_virtual_leading_slash: bool = False) -> Path:
        """Resolve `raw_path` e recusa traversal, escapes absolutos e symlinks externos."""
        texto = raw_path.strip()
        if not texto:
            raise ToolSecurityError("Caminho vazio não é permitido.")
        if "\x00" in texto:
            raise ToolSecurityError("Byte NUL não é permitido no caminho.")

        candidate = Path(texto)
        if (
            allow_virtual_leading_slash
            and texto.startswith("/")
            and not texto.startswith(str(self.root))
        ):
            candidate = self.root / texto.lstrip("/")
        elif not candidate.is_absolute():
            candidate = self.root / candidate

        resolved = candidate.resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise ToolSecurityError(
                f"Acesso negado fora do workspace ({self.root}): {raw_path!r}"
            )
        return resolved

    def relative(self, resolved: Path) -> str:
        try:
            return str(resolved.relative_to(self.root)) or "."
        except ValueError:
            return resolved.name

    def diff_preview(
        self,
        raw_path: str,
        new_content: str,
        *,
        allow_virtual_leading_slash: bool = False,
    ) -> str:
        target = self.resolve(
            raw_path, allow_virtual_leading_slash=allow_virtual_leading_slash
        )
        rel = self.relative(target)
        old_lines: list[str] = []
        if target.is_file():
            old_lines = target.read_text(encoding="utf-8", errors="replace").splitlines(
                keepends=True
            )
        new_lines = new_content.splitlines(keepends=True)
        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
        text = "".join(diff)
        return text or f"(sem alterações em {rel})"

    def edit_diff_preview(
        self,
        raw_path: str,
        old_text: str,
        new_text: str,
        *,
        replace_all: bool = False,
        allow_virtual_leading_slash: bool = False,
    ) -> str:
        target = self.resolve(
            raw_path, allow_virtual_leading_slash=allow_virtual_leading_slash
        )
        if not target.is_file():
            return f"(arquivo inexistente: {self.relative(target)})"
        current = target.read_text(encoding="utf-8", errors="replace")
        if old_text not in current:
            return f"(trecho alvo não encontrado em {self.relative(target)})"
        updated = (
            current.replace(old_text, new_text)
            if replace_all
            else current.replace(old_text, new_text, 1)
        )
        return self.diff_preview(
            raw_path,
            updated,
            allow_virtual_leading_slash=allow_virtual_leading_slash,
        )
