"""Lançador mínimo do `byom` (GUI única + `_daemon` interno)."""

from __future__ import annotations

import argparse
import importlib
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

DEFAULT_UI_PORT = 4173


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="byom",
        description="Inicia a interface gráfica única do byom em 127.0.0.1.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_UI_PORT,
        help=f"Porta HTTP local da interface (padrão: {DEFAULT_UI_PORT}).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Inicia o servidor sem abrir o navegador automaticamente.",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help="Diretório inicial de workspace para o agente.",
    )
    return parser


def run(argv: Sequence[str] | None = None) -> int:
    """Executa o lançador da GUI ou o daemon interno (`_daemon`)."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "_daemon":
        if len(args_list) > 1:
            print("Uso interno: byom _daemon (sem argumentos extras).", file=sys.stderr)
            return 2
        from . import daemon

        return int(daemon.main())

    args = _build_parser().parse_args(args_list)
    if not 1 <= args.port <= 65535:
        print(
            f"Porta inválida: {args.port}; informe um inteiro entre 1 e 65535.",
            file=sys.stderr,
        )
        return 2

    workspace: Path | None = None
    if args.workspace is not None:
        workspace = args.workspace.expanduser().resolve()
        if not workspace.is_dir():
            print(
                f"Workspace inválido: {workspace} não existe ou não é um diretório.",
                file=sys.stderr,
            )
            return 2

    try:
        server = importlib.import_module("byom.server")
    except ModuleNotFoundError as exc:
        if exc.name == "byom.server":
            print(
                "Servidor da GUI ainda não está disponível nesta fase (PR-5).",
                file=sys.stderr,
            )
            return 2
        raise

    return int(
        server.run(port=args.port, open_browser=not args.no_browser, workspace=workspace)
    )


def main(argv: Sequence[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING)
    raise SystemExit(run(argv))


if __name__ == "__main__":
    main()
