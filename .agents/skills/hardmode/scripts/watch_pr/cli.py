"""Interface de linha de comando (CLI) do watch-pr."""

from __future__ import annotations

import argparse
import math
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

from .github import GhGitHubReader, WatcherQueryError, discover_stack, resolve_context
from .models import (
    GitHubReader,
    PollingOptions,
    PrContext,
    WatchClock,
    WatchMode,
    parse_pr_number,
)
from .policy import VerdictFactory, run_queued, run_simple, status_query_verdict
from .render import render_json, render_pretty


@dataclass(frozen=True)
class CliOptions:
    owner: str | None
    repo: str | None
    pr: int | None
    mode: WatchMode
    stack_prs: tuple[int, ...]
    status_only: bool
    pretty: bool
    polling: PollingOptions


@dataclass(frozen=True)
class CliRuntime:
    reader: GitHubReader
    clock: WatchClock
    stdout: Callable[[str], Any]
    stderr: Callable[[str], Any]


class _RealClock:
    def now(self) -> float:
        return time.monotonic()

    def observed_at(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


def real_runtime() -> CliRuntime:
    return CliRuntime(
        reader=GhGitHubReader(),
        clock=_RealClock(),
        stdout=sys.stdout.write,
        stderr=sys.stderr.write,
    )


class _CliExit(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(str(code))
        self.code = code


class _WatchArgumentParser(argparse.ArgumentParser):
    def __init__(self, stdout: Callable[[str], Any], stderr: Callable[[str], Any]) -> None:
        super().__init__(
            prog="watch-pr",
            description=(
                "Monitora um pull request, uma pilha conectada ou uma fila imutável no GitHub.\n"
                "NDJSON é o padrão durante o polling; --pretty renderiza texto humano."
            ),
            formatter_class=argparse.RawDescriptionHelpFormatter,
            add_help=True,
        )
        self._out = stdout
        self._err = stderr

    def _print_message(self, message: str, file: Any = None) -> None:
        if not message:
            return
        if file is sys.stdout:
            self._out(message)
        else:
            self._err(message)

    def print_help(self, file: Any = None) -> None:
        self._out(self.format_help())

    def exit(self, status: int = 0, message: str | None = None) -> Any:
        if message:
            self._err(message)
        raise _CliExit(0 if status == 0 else 64)

    def error(self, message: str) -> Any:
        self._err(f"watch-pr: error: {message}\n")
        raise _CliExit(64)


def _positive_number(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be greater than zero") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def _non_negative_number(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be zero or greater") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def _positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed <= 0 or str(parsed) != value.strip().lstrip("+"):
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def _pr_number(value: str) -> int:
    stripped = value.strip().lstrip("#")
    try:
        num = int(stripped)
        if str(num) != stripped:
            raise ValueError("não inteiro")
        return parse_pr_number(num)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc


def _stack_pr_list(value: str) -> tuple[int, ...]:
    parts = [p.strip() for p in value.split(",")]
    if not parts or any(not p for p in parts):
        raise argparse.ArgumentTypeError("cannot be empty")
    numbers = tuple(_pr_number(p) for p in parts)
    if len(set(numbers)) != len(numbers):
        raise argparse.ArgumentTypeError("contains a duplicate PR")
    return numbers


def parse_args(
    argv: Sequence[str],
    stdout: Callable[[str], Any],
    stderr: Callable[[str], Any],
) -> CliOptions:
    parser = _WatchArgumentParser(stdout=stdout, stderr=stderr)
    parser.add_argument("--owner", help="Dono do repositório no GitHub")
    parser.add_argument("--repo", help="Nome do repositório no GitHub")
    parser.add_argument("--pr", type=_pr_number, help="Número do pull request")

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--stack", action="store_true", help="Observa a pilha aberta conectada")
    mode_group.add_argument(
        "--queued-stack",
        action="store_true",
        help="Observa a pilha capturada até todos os PRs serem integrados",
    )

    parser.add_argument(
        "--stack-prs",
        type=_stack_pr_list,
        help="Lista fixa de PRs de baixo para cima (somente com --queued-stack)",
    )
    parser.add_argument("--interval", type=_positive_number, default=60.0, help="Intervalo de polling em segundos")
    parser.add_argument(
        "--sweep-interval",
        type=_positive_number,
        default=300.0,
        help="Intervalo de varredura completa da pilha em segundos",
    )
    parser.add_argument(
        "--timeout",
        type=_non_negative_number,
        default=0.0,
        help="Prazo limite em segundos; 0 desabilita",
    )
    parser.add_argument(
        "--max-query-errors",
        type=_positive_integer,
        default=5,
        help="Limite de erros consecutivos de consulta",
    )
    parser.add_argument("--status-only", action="store_true", help="Imprime uma tabela de status e sai com 0")
    parser.add_argument("--allow-draft", action="store_true", help="Não trata PR draft como bloqueio de merge")
    parser.add_argument("--pretty", action="store_true", help="Renderiza texto legível em vez de JSON")

    ns = parser.parse_args(list(argv))
    if ns.stack_prs is not None and not ns.queued_stack:
        parser.error("--stack-prs requires --queued-stack")

    mode: WatchMode = "queued-stack" if ns.queued_stack else ("stack" if ns.stack else "single")
    return CliOptions(
        owner=ns.owner,
        repo=ns.repo,
        pr=ns.pr,
        mode=mode,
        stack_prs=ns.stack_prs or (),
        status_only=bool(ns.status_only),
        pretty=bool(ns.pretty),
        polling=PollingOptions(
            interval=ns.interval,
            sweep_interval=ns.sweep_interval,
            timeout=ns.timeout,
            max_query_errors=ns.max_query_errors,
            allow_draft=bool(ns.allow_draft),
        ),
    )


def main(argv: Sequence[str], runtime: CliRuntime | None = None) -> int:
    rt = runtime or real_runtime()
    try:
        options = parse_args(argv, rt.stdout, rt.stderr)
    except _CliExit as exc:
        return exc.code

    render = render_pretty if options.pretty else render_json
    emit = lambda verdict: rt.stdout(render(verdict))

    try:
        seed_pr = options.pr if options.pr is not None else (options.stack_prs[0] if options.stack_prs else None)
        seed = resolve_context(rt.reader, options.owner, options.repo, seed_pr)
        if options.stack_prs:
            contexts = tuple(PrContext(owner=seed.owner, repo=seed.repo, number=n) for n in options.stack_prs)
        elif options.mode == "single":
            contexts = (seed,)
        else:
            contexts = discover_stack(rt.reader, seed)
    except WatcherQueryError as err:
        verdict = status_query_verdict(VerdictFactory(rt.clock, options.mode), 1, err.failure)
        rt.stdout(render(verdict))
        return int(verdict["exitCode"])

    from .policy import RunDependencies

    deps = RunDependencies(reader=rt.reader, clock=rt.clock, emit=emit)
    if options.mode == "queued-stack" and not options.status_only:
        verdict = run_queued(deps, contexts, options.polling)
    else:
        verdict = run_simple(deps, contexts, options.mode, options.status_only, options.polling)

    rt.stdout(render(verdict))
    return int(verdict["exitCode"])
