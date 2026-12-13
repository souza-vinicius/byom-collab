#!/usr/bin/env python3
"""Inventaria documentos e regras de agente de um repositório.

Saída principal: um JSON com caminho, bytes, linhas, mtime, grupo sugerido,
sinais e links de entrada. O grupo é heurístico: o agente confirma ou corrige
com a tabela de `references/classification.md`. O script não apaga nada.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict

DocEntry = TypedDict(
    "DocEntry",
    {
        "path": str,
        "bytes": int,
        "lines": int,
        "words": int,
        "mtime": str,
        "group": str,
        "signals": list[str],
        "links_in": int,
    },
)

DOC_PATTERNS = (
    "*.md",
    "*.mdx",
    "*.markdown",
    "AGENTS.md",
    "CLAUDE.md",
    "SKILL.md",
    ".cursorrules",
    ".windsurfrules",
    ".clinerules",
    ".github/copilot-instructions.md",
    ".cursor/rules/*",
    ".cursor/rules/**/*",
)

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    ".next",
    ".cache",
    "coverage",
    "__pycache__",
    ".context-audit",
    ".context-ablation",
    ".context",
    ".agent-context",
}

PLAN_PATTERNS = (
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

RULE_PATTERNS = (
    "AGENTS.md",
    "CLAUDE.md",
    "SKILL.md",
    "**/SKILL.md",
    ".cursorrules",
    ".windsurfrules",
    ".clinerules",
    ".cursor/rules/*",
    ".cursor/rules/**/*",
    ".github/copilot-instructions.md",
)

IRREDUCIBLE_HINTS = (
    "adr",
    "decision",
    "postmortem",
    "runbook",
    "incident",
    "ops/",
    "infra/",
    "why",
    "tradeoff",
)

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FENCE_RE = re.compile(r"^```", re.MULTILINE)
HEADING_RE = re.compile(r"^#{1,6}\s+\S", re.MULTILINE)
SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b", re.IGNORECASE)


def norm(path: str) -> str:
    text = path.replace(os.sep, "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def matches(rel: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) for pattern in patterns)


def iter_docs(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".cache"))
        base = Path(dirpath)
        for filename in sorted(filenames):
            path = base / filename
            if path.is_symlink():
                continue
            rel = norm(path.relative_to(root).as_posix())
            if matches(rel, DOC_PATTERNS):
                found.append(path)
    return sorted(set(found))


def classify(rel: str, text: str) -> tuple[str, list[str]]:
    signals: list[str] = []
    if matches(rel, PLAN_PATTERNS):
        signals.append("plan-or-pr-capture")
        return "dead_plan", signals
    if rel in {"AGENTS.md", "CLAUDE.md"}:
        signals.append("root-agent-file")
        return "root_router", signals
    if matches(rel, RULE_PATTERNS):
        signals.append("agent-rule-or-skill")
    if any(hint in rel.lower() for hint in IRREDUCIBLE_HINTS):
        signals.append("decision-or-ops-hint")
    fences = len(FENCE_RE.findall(text))
    headings = len(HEADING_RE.findall(text))
    words = len(text.split())
    if fences >= 2:
        signals.append(f"code-blocks:{fences}")
    if headings >= 8:
        signals.append(f"many-headings:{headings}")
    if words > 1200:
        signals.append(f"long:{words}w")
    if not signals:
        signals.append("manual-review")
    if "agent-rule-or-skill" in signals:
        return "rule_or_skill", signals
    if "decision-or-ops-hint" in signals:
        return "irreducible_candidate", signals
    if fences >= 2:
        return "duplicate_code_candidate", signals
    return "manual_review", signals


def incoming_links(root: Path, docs: list[Path]) -> dict[str, int]:
    known = {norm(path.relative_to(root).as_posix()): path for path in docs}
    counts: Counter[str] = Counter()
    for source in docs:
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for target in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = target.split("#", 1)[0].split("?", 1)[0]
            if not target:
                continue
            resolved = (source.parent / target).resolve()
            try:
                rel = norm(resolved.relative_to(root.resolve()).as_posix())
            except ValueError:
                continue
            if rel in known and rel != norm(source.relative_to(root).as_posix()):
                counts[rel] += 1
    return dict(counts)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="raiz do repositório")
    parser.add_argument("--json", dest="json_out", help="grava o inventário neste caminho")
    parser.add_argument("--text", action="store_true", help="imprime tabela legível")
    parser.add_argument("--fail-on-plans", action="store_true", help="sai 1 se houver plano/captura de PR")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"root não é diretório: {root}", file=sys.stderr)
        return 2

    docs = iter_docs(root)
    links = incoming_links(root, docs)
    entries: list[DocEntry] = []
    for path in docs:
        rel = norm(path.relative_to(root).as_posix())
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        group, signals = classify(rel, text)
        entries.append(
            {
                "path": rel,
                "bytes": path.stat().st_size,
                "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
                "words": len(text.split()),
                "mtime": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                "group": group,
                "signals": signals,
                "links_in": links.get(rel, 0),
            }
        )

    summary = {
        "root": str(root),
        "file_count": len(entries),
        "bytes": sum(e["bytes"] for e in entries),
        "lines": sum(e["lines"] for e in entries),
        "by_group": dict(Counter(e["group"] for e in entries)),
        "plans": [e["path"] for e in entries if e["group"] == "dead_plan"],
        "files": entries,
    }

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"inventário: {out} ({len(entries)} arquivos, {summary['bytes']} bytes)")

    if args.text or not args.json_out:
        print(f"{'grupo':24} {'arquivos':>8} {'bytes':>10} {'links_in':>8}")
        for group, count in sorted(summary["by_group"].items()):
            group_entries = [e for e in entries if e["group"] == group]
            print(f"{group:24} {count:8} {sum(e['bytes'] for e in group_entries):10} {sum(e['links_in'] for e in group_entries):8}")
        if summary["plans"]:
            print("\nplanos/capturas de PR encontrados:")
            for plan in summary["plans"]:
                print(f"  - {plan}")

    if args.fail_on_plans and summary["plans"]:
        print("falha: planos ou capturas de PR rastreados; mova para o issue tracker e apague", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
