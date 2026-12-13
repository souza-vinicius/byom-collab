#!/usr/bin/env python3
"""Freia o crescimento de docs de agente: planos no git e raiz inflada.

Use no CI depois da poda. O check é deliberadamente estreito: ele não tenta
julgar qualidade de prosa, só impede os dois modos de falha que voltam sempre:
plano/captura de PR versionado e AGENTS.md/CLAUDE.md crescendo sem limite.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN = (
    "docs/plans/*",
    "docs/plans/**/*",
    "docs/plan/*",
    "docs/plan/**/*",
    "plans/*",
    "plans/**/*",
    "plan/*",
    "plan/**/*",
    "plan.md",
    "docs/plan.md",
    "**/*.plan.md",
    "**/implementation-plan.md",
    "**/PR_SUMMARY.md",
    "**/pr-summary.md",
    "**/FEATURE_SUMMARY.md",
    "**/feature-summary.md",
    "**/CHANGELOG_FEATURE.md",
)

ROOT_DOCS = ("AGENTS.md", "CLAUDE.md")

PHRASES = (
    re.compile(
        r"(?i)\b(escreva|salve|grave|crie|adicione|atualize)\b.{0,80}"
        r"\b(plano|plan|resumo da feature|feature summary|pr summary|implementation plan)\b"
    ),
    re.compile(r"(?i)\b(docs/plans|plans/|\.plan\.md|PR_SUMMARY|FEATURE_SUMMARY)\b"),
)
NEGATION = re.compile(r"(?i)\b(não|nao|nunca|jamais|proibido|evite)\b")


def norm(path: str) -> str:
    text = path.replace(os.sep, "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def matches(rel: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) for pattern in patterns)


def tracked_files(root: Path) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        return sorted(norm(p) for p in out.split("\0") if p)
    except (OSError, subprocess.CalledProcessError):
        files = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in {".git", "node_modules", ".venv", "dist", "build", ".context-audit", ".context-ablation"}]
            for name in filenames:
                files.append(norm(Path(dirpath, name).relative_to(root).as_posix()))
        return sorted(files)


def phrase_violations(root: Path) -> list[str]:
    violations: list[str] = []
    for name in ROOT_DOCS:
        path = root / name
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if NEGATION.search(line):
                continue
            if any(pattern.search(line) for pattern in PHRASES):
                violations.append(f"{name}:{number}: instrução de plano/resumo por PR sobreviveu: {line.strip()[:120]}")
    return violations


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="raiz do repositório")
    parser.add_argument("--max-root-lines", type=int, default=160, help="limite de linhas para AGENTS.md/CLAUDE.md")
    parser.add_argument("--max-root-bytes", type=int, default=12000, help="limite de bytes para AGENTS.md/CLAUDE.md")
    parser.add_argument("--allow", action="append", default=[], help="glob permitido (repetível)")
    parser.add_argument("--check-phrases", action="store_true", help="também reprova instruções de plano/resumo por PR")
    parser.add_argument("--json", dest="json_out", help="grava o relatório neste caminho")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    root = Path(args.root).resolve()
    files = tracked_files(root)
    forbidden = [rel for rel in files if matches(rel, FORBIDDEN) and not matches(rel, tuple(args.allow))]
    violations: list[str] = [f"{path}: arquivo de plano/captura de PR rastreado" for path in forbidden]
    budget: list[dict[str, object]] = []

    for name in ROOT_DOCS:
        path = root / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        size = len(text.encode("utf-8"))
        budget.append({"path": name, "lines": lines, "bytes": size, "limit_lines": args.max_root_lines, "limit_bytes": args.max_root_bytes})
        if lines > args.max_root_lines:
            violations.append(f"{name}: {lines} linhas > {args.max_root_lines}; mova detalhe para referência acionável")
        if size > args.max_root_bytes:
            violations.append(f"{name}: {size} bytes > {args.max_root_bytes}; corte ou mova para referência")

    if args.check_phrases:
        violations.extend(phrase_violations(root))

    report = {
        "root": str(root),
        "tracked_files": len(files),
        "forbidden": forbidden,
        "root_docs": budget,
        "violations": violations,
    }
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if violations:
        print(f"auditoria-de-contexto: {len(violations)} violação(ões)", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print(f"auditoria-de-contexto: ok ({len(files)} arquivos rastreados; raiz dentro do orçamento)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
