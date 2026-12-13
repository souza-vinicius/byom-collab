#!/usr/bin/env python3
"""Prepara e roda uma ablação de contexto A/B/C, com snapshots isolados.

O script NÃO chama juiz e NÃO decide qualidade sozinho. Ele:

1. copia o repositório para snapshots sem `.git` e sem o diretório de saída;
2. remove os docs que não pertencem à condição;
3. roda o comando de avaliação em cada réplica e captura o score;
4. cria um `judge-bundle/` com rótulos neutros e um `judge-mapping.json` fora
   do bundle, para o juiz cego de outra família de modelos.

O comando de avaliação e a rubrica são do repositório. Sem eles, a ablação não
prova nada: só produz snapshots.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

DOC_GLOBS = (
    "*.md",
    "*.mdx",
    "*.markdown",
    "**/*.md",
    "**/*.mdx",
    "**/*.markdown",
    "SKILL.md",
    "**/SKILL.md",
    "AGENTS.md",
    "CLAUDE.md",
    ".cursorrules",
    ".windsurfrules",
    ".clinerules",
    ".cursor/rules/*",
    ".cursor/rules/**/*",
    ".github/copilot-instructions.md",
)

STRIP_DIRS = {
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
    ".context-ablation",
}

DEFAULT_EXCLUDE = {
    ".context-audit/inventory.json",
    ".context-audit/inventory-before.json",
    ".context-audit/inventory-after.json",
}

SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b", re.IGNORECASE)
REF_RE = re.compile(r"\b(?:refs/heads/|origin/)[\w./-]+")
BRANCH_RE = re.compile(r"(?i)\b(branch|head)\s*[:=]\s*[\w./-]+")


def norm(path: str) -> str:
    text = path.replace(os.sep, "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def matches(rel: str, patterns: tuple[str, ...] | list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pattern) for pattern in patterns)


def is_doc(rel: str, globs: list[str]) -> bool:
    return matches(rel, globs)


def selected(rel: str, specs: list[str]) -> bool:
    for spec in specs:
        spec = norm(spec)
        if not spec:
            continue
        if spec.endswith("/"):
            if rel.startswith(spec):
                return True
            continue
        if any(char in spec for char in "*?["):
            if fnmatch.fnmatch(rel, spec):
                return True
            continue
        if rel == spec or rel.startswith(spec + "/"):
            return True
    return False


def sanitize(text: str) -> str:
    text = REF_RE.sub("<ref>", text)
    text = SHA_RE.sub("<sha>", text)
    text = BRANCH_RE.sub(lambda m: f"{m.group(1)}: <branch>", text)
    return text


def copy_repo(root: Path, dest: Path, out: Path, strip: set[str], exclude: set[str]) -> None:
    out_rel = out.relative_to(root) if out.is_relative_to(root) else None
    out_parent = (root / out_rel).parent if out_rel is not None else None
    exclude_rel = {norm(path) for path in exclude}

    def ignore(directory: str, names: list[str]) -> set[str]:
        path = Path(directory).resolve()
        rel_dir = norm(path.relative_to(root).as_posix()) if path.is_relative_to(root) else ""
        ignored: set[str] = set()
        for name in names:
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if name in strip or rel in exclude_rel:
                ignored.add(name)
        if out_rel is not None and path == out_parent:
            ignored.add(out_rel.name)
        return ignored

    shutil.copytree(root, dest, ignore=ignore, symlinks=False)


def remove_unselected_docs(dest: Path, specs: list[str], globs: list[str], preserve: list[str]) -> tuple[list[str], list[str]]:
    kept: list[str] = []
    removed: list[str] = []
    for path in sorted(dest.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = norm(path.relative_to(dest).as_posix())
        if not is_doc(rel, globs) or matches(rel, preserve):
            continue
        if selected(rel, specs):
            kept.append(rel)
        else:
            path.unlink()
            removed.append(rel)
    for rel in kept:
        path = dest / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        path.write_text(sanitize(text), encoding="utf-8")
    return kept, removed


def score_from(text: str, regex: str | None) -> tuple[float | None, str]:
    if not regex:
        return None, "none"
    found = re.findall(regex, text, flags=re.MULTILINE)
    if not found:
        return None, "none"
    value = found[-1]
    if isinstance(value, tuple):
        value = value[0]
    try:
        return float(value), "regex"
    except (TypeError, ValueError):
        return None, "none"


def run_one(snapshot: Path, run_cfg: dict[str, Any], label: str, replica: int) -> dict[str, Any]:
    command = run_cfg.get("command")
    if not command:
        raise SystemExit("config.run.command é obrigatório")
    timeout = int(run_cfg.get("timeout_s", 1800))
    started = time.time()
    try:
        proc = subprocess.run(
            command,
            cwd=snapshot,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=isinstance(command, str),
        )
        stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        def as_text(value: str | bytes | None) -> str:
            if value is None:
                return ""
            return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value

        stdout = as_text(exc.stdout)
        stderr = as_text(exc.stderr)
        code = 124
    duration = round(time.time() - started, 2)
    (snapshot / "stdout.txt").write_text(stdout, encoding="utf-8")
    (snapshot / "stderr.txt").write_text(stderr, encoding="utf-8")
    parsed, source = score_from(stdout + "\n" + stderr, run_cfg.get("score_regex"))
    score = parsed if parsed is not None else (1.0 if code == 0 else 0.0)
    record = {
        "condition": label,
        "replica": replica,
        "score": score,
        "score_source": source if parsed is not None else "exit_code",
        "exit_code": code,
        "duration_s": duration,
        "stdout": stdout[-4000:],
        "stderr": stderr[-4000:],
    }
    (snapshot / "run.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return record


def make_judge_bundle(out: Path, results: list[dict[str, Any]], config: dict[str, Any]) -> None:
    bundle = out / "judge-bundle"
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    rng = random.Random(int(config.get("seed", 0)))
    order = list(results)
    rng.shuffle(order)
    mapping: dict[str, dict[str, Any]] = {}
    artifacts = list(config.get("copy_artifacts", []))
    for index, record in enumerate(order, 1):
        candidate = f"candidate-{index:02d}"
        target = bundle / candidate
        target.mkdir()
        snapshot = Path(record["_snapshot"])
        label = str(record["condition"])
        replica = int(record["replica"])
        for name in ("stdout.txt", "stderr.txt"):
            source = snapshot / name
            if source.is_file():
                text = source.read_text(encoding="utf-8", errors="replace")
                text = text.replace(str(snapshot), "<run>").replace(f"{label}-{replica}", "<run>")
                (target / name).write_text(text, encoding="utf-8")
        neutral = {
            "exit_code": record["exit_code"],
            "duration_s": record["duration_s"],
            "score_source": record["score_source"],
        }
        (target / "run.json").write_text(json.dumps(neutral, indent=2) + "\n", encoding="utf-8")
        if artifacts:
            artifact_dir = target / "artifacts"
            for path in snapshot.rglob("*"):
                if not path.is_file():
                    continue
                rel = norm(path.relative_to(snapshot).as_posix())
                if matches(rel, artifacts):
                    destination = artifact_dir / rel
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, destination)
        mapping[candidate] = {"condition": record["condition"], "replica": record["replica"]}
        record.pop("_snapshot", None)
    (out / "judge-mapping.json").write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
    (bundle / "README.md").write_text(
        "# Julgamento cego\n\n"
        "Cada `candidate-XX` é uma execução independente. Não tente inferir a condição pelo nome.\n\n"
        "Avalie apenas os artefatos e os checks automatizados, com a rubrica do repositório:\n"
        "- 0-2: não resolve; quebra contrato ou teste.\n"
        "- 3-5: resolve parcialmente; falta caso de borda ou evidência.\n"
        "- 6-8: resolve; passa os checks; pequenos desvios.\n"
        "- 9-10: resolve com generalização e evidência clara.\n\n"
        "Devolva JSON: `[{candidate, score, rationale, evidence}]`. O mapa de condições fica fora do bundle e não deve ser lido antes do julgamento.\n",
        encoding="utf-8",
    )


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, help="JSON de configuração")
    parser.add_argument("--dry-run", action="store_true", help="só cria snapshots e manifesto")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    root = Path(config.get("root", ".")).resolve()
    out = Path(config.get("out", ".context-ablation")).resolve()
    if out == root or out.is_relative_to(root / ".git"):
        raise SystemExit("out não pode ser a raiz nem ficar dentro de .git")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    conditions: dict[str, list[str]] = config.get("conditions", {})
    if len(conditions) < 2:
        raise SystemExit("defina ao menos duas condições em conditions")
    replicas = int(config.get("replicas", 3))
    globs = list(config.get("doc_globs", DOC_GLOBS))
    preserve = list(config.get("preserve", [".gitignore", "LICENSE", "LICENSE.md"]))
    strip = set(config.get("strip", [])) | STRIP_DIRS
    exclude = set(config.get("exclude", [])) | DEFAULT_EXCLUDE
    config_path = Path(args.config).resolve()
    if config_path.is_relative_to(root):
        exclude.add(config_path.relative_to(root).as_posix())

    manifest: dict[str, Any] = {"root": str(root), "conditions": {}, "replicas": replicas}
    snapshots: list[tuple[str, int, Path, list[str], list[str]]] = []
    for label, specs in conditions.items():
        for replica in range(1, replicas + 1):
            dest = out / "snapshots" / f"{label}-{replica}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy_repo(root, dest, out, strip, exclude)
            kept, removed = remove_unselected_docs(dest, specs, globs, preserve)
            kept_bytes = sum((dest / rel).stat().st_size for rel in kept if (dest / rel).is_file())
            removed_bytes = sum((root / rel).stat().st_size for rel in removed if (root / rel).is_file())
            manifest["conditions"].setdefault(label, []).append(
                {
                    "replica": replica,
                    "snapshot": str(dest.relative_to(out)),
                    "docs_kept": kept,
                    "docs_removed": removed,
                    "kept_bytes": kept_bytes,
                    "removed_bytes": removed_bytes,
                    "estimated_tokens": round(kept_bytes / int(config.get("token_divisor", 4))),
                }
            )
            snapshots.append((label, replica, dest, kept, removed))

    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"snapshots: {len(snapshots)} em {out / 'snapshots'}")
    if args.dry_run:
        print("dry-run: nenhum comando executado")
        return 0

    results: list[dict[str, Any]] = []
    for label, replica, snapshot, _kept, _removed in snapshots:
        record = run_one(snapshot, config.get("run", {}), label, replica)
        record["_snapshot"] = str(snapshot)
        results.append(record)
        print(f"{label}-{replica}: score={record['score']} ({record['score_source']}) {record['duration_s']}s")

    medians: dict[str, float] = {}
    for label in conditions:
        values = [float(r["score"]) for r in results if r["condition"] == label]
        medians[label] = statistics.median(values)
    rule = config.get("prune_rule", {})
    full = str(rule.get("full", "A"))
    pruned = str(rule.get("pruned", "B"))
    min_delta = float(rule.get("min_delta", 2.0))
    decision = "manter podado" if medians.get(full, 0) < medians.get(pruned, 0) + min_delta else "manter completo"
    summary = {
        "medians": medians,
        "prune_rule": {"full": full, "pruned": pruned, "min_delta": min_delta},
        "decision": decision,
        "results": [{k: v for k, v in r.items() if k != "_snapshot"} for r in results],
    }
    (out / "results.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    make_judge_bundle(out, results, config)

    print("\nmedianas:", ", ".join(f"{k}={v:g}" for k, v in medians.items()))
    print(f"regra: manter {full} se mediana({full}) >= mediana({pruned}) + {min_delta:g}; decisão: {decision}")
    print(f"juiz cego: {out / 'judge-bundle'} (mapa fora do bundle: {out / 'judge-mapping.json'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
