"""Ações de integração desktop (revelar no navegador de arquivos e seletor de pasta)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


class DesktopActionError(RuntimeError):
    """Falha ao acionar o gerenciador de arquivos ou seletor nativo do sistema."""


def _has_linux_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _spawn_detached(cmd: list[str]) -> None:
    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=(sys.platform != "win32"),
        )
    except OSError as exc:
        raise DesktopActionError(f"Falha ao executar {cmd[0]}: {exc}") from exc


def reveal_in_file_manager(target: Path) -> Path:
    """Abre o navegador de arquivos do SO no diretório ou arquivo informado."""
    resolved = Path(target).expanduser().resolve()
    if not resolved.exists():
        raise DesktopActionError(f"Caminho não encontrado: {resolved}")

    if sys.platform == "darwin":
        if resolved.is_file():
            _spawn_detached(["open", "-R", str(resolved)])
            return resolved
        _spawn_detached(["open", str(resolved)])
        return resolved

    if sys.platform == "win32":
        if resolved.is_file():
            _spawn_detached(["explorer", f"/select,{resolved}"])
            return resolved
        _spawn_detached(["explorer", str(resolved)])
        return resolved

    if not _has_linux_display():
        raise DesktopActionError(
            "Ambiente sem sessão gráfica (DISPLAY/WAYLAND_DISPLAY ausente)."
        )

    opener = shutil.which("xdg-open")
    if not opener:
        raise DesktopActionError(
            "Utilitário xdg-open não encontrado no sistema para abrir o navegador de arquivos."
        )

    folder = resolved.parent if resolved.is_file() else resolved
    _spawn_detached([opener, str(folder)])
    return folder


def _pick_via_tkinter(start_dir: Path | None, title: str) -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise DesktopActionError(
            "Nenhum seletor gráfico disponível (zenity, kdialog ou tkinter). "
            "Informe o caminho do workspace manualmente."
        ) from exc

    root = tk.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(
            initialdir=str(start_dir) if start_dir else None,
            title=title,
            mustexist=True,
        )
    finally:
        root.destroy()

    if not selected:
        return None
    return Path(selected).expanduser().resolve()


def _pick_linux(start_dir: Path | None, title: str) -> Path | None:
    if not _has_linux_display():
        raise DesktopActionError(
            "Ambiente sem sessão gráfica (DISPLAY/WAYLAND_DISPLAY ausente). "
            "Informe o caminho do workspace manualmente."
        )

    zenity = shutil.which("zenity")
    if zenity:
        cmd = [zenity, "--file-selection", "--directory", f"--title={title}"]
        if start_dir:
            cmd.append(f"--filename={start_dir}/")
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return Path(proc.stdout.strip()).expanduser().resolve()
        if proc.returncode in (1, 5):
            return None

    kdialog = shutil.which("kdialog")
    if kdialog:
        cmd = [kdialog, "--getexistingdirectory", str(start_dir or Path.home()), "--title", title]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return Path(proc.stdout.strip()).expanduser().resolve()
        if proc.returncode == 1:
            return None

    return _pick_via_tkinter(start_dir, title)


def _pick_macos(start_dir: Path | None, title: str) -> Path | None:
    osascript = shutil.which("osascript")
    if not osascript:
        return _pick_via_tkinter(start_dir, title)

    escaped_title = title.replace('"', '\\"')
    if start_dir:
        escaped_dir = str(start_dir).replace('"', '\\"')
        script = (
            f'POSIX path of (choose folder with prompt "{escaped_title}" '
            f'default location (POSIX file "{escaped_dir}"))'
        )
    else:
        script = f'POSIX path of (choose folder with prompt "{escaped_title}")'

    proc = subprocess.run([osascript, "-e", script], capture_output=True, text=True, check=False)
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).expanduser().resolve()
    if "-128" in proc.stderr or "User canceled" in proc.stderr:
        return None
    raise DesktopActionError(proc.stderr.strip() or "Falha ao abrir seletor de pasta no macOS.")


def _pick_windows(start_dir: Path | None, title: str) -> Path | None:
    try:
        return _pick_via_tkinter(start_dir, title)
    except DesktopActionError as exc:
        powershell = shutil.which("powershell")
        if not powershell:
            raise
        escaped_title = title.replace("'", "''")
        init_clause = (
            f"$dlg.SelectedPath = '{str(start_dir).replace(chr(39), chr(39)*2)}';"
            if start_dir
            else ""
        )
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
            f"$dlg.Description = '{escaped_title}'; "
            f"{init_clause} "
            "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) "
            "{ Write-Output $dlg.SelectedPath }"
        )
        proc = subprocess.run(
            [powershell, "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            out = proc.stdout.strip()
            return Path(out).expanduser().resolve() if out else None
        raise DesktopActionError(
            proc.stderr.strip() or "Falha ao abrir seletor de pasta."
        ) from exc


def pick_directory(
    initial_dir: Path | None = None,
    *,
    title: str = "Selecionar pasta do workspace",
) -> Path | None:
    """Abre o seletor nativo de pastas do SO e retorna o diretório escolhido ou `None`."""
    start_dir: Path | None = None
    if initial_dir is not None:
        candidate = Path(initial_dir).expanduser().resolve()
        if candidate.is_dir():
            start_dir = candidate

    if sys.platform == "darwin":
        return _pick_macos(start_dir, title)
    if sys.platform == "win32":
        return _pick_windows(start_dir, title)
    return _pick_linux(start_dir, title)
