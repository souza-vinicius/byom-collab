"""Harness ao vivo de benchmark (CPU vs Vulkan) e tool calling estruturado no llama.cpp."""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from byom import local_llm

AGENT_STEP_SCHEMA: dict[str, Any] = {
    "oneOf": [
        {
            "type": "object",
            "properties": {
                "kind": {"const": "final"},
                "answer": {"type": "string", "minLength": 1},
            },
            "required": ["kind", "answer"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "kind": {"const": "tool_call"},
                "tool": {"const": "generate_image"},
                "arguments": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "minLength": 1},
                        "size": {
                            "type": "string",
                            "enum": ["1024x1024", "1152x864", "864x1152"],
                        },
                    },
                    "required": ["prompt", "size"],
                    "additionalProperties": False,
                },
            },
            "required": ["kind", "tool", "arguments"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "kind": {"const": "tool_call"},
                "tool": {"const": "edit_image"},
                "arguments": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "minLength": 1},
                        "image_paths": {
                            "type": "array",
                            "items": {"type": "string", "minLength": 1},
                            "minItems": 1,
                        },
                    },
                    "required": ["prompt", "image_paths"],
                    "additionalProperties": False,
                },
            },
            "required": ["kind", "tool", "arguments"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "kind": {"const": "tool_call"},
                "tool": {"const": "generate_audio"},
                "arguments": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "minLength": 1},
                        "voice": {
                            "type": "string",
                            "enum": ["vivian", "serena", "ryan", "eric"],
                        },
                        "language": {
                            "type": "string",
                            "enum": ["Portuguese", "English", "Spanish"],
                        },
                    },
                    "required": ["text", "voice", "language"],
                    "additionalProperties": False,
                },
            },
            "required": ["kind", "tool", "arguments"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "kind": {"const": "tool_call"},
                "tool": {"const": "read_file"},
                "arguments": {
                    "type": "object",
                    "properties": {"path": {"type": "string", "minLength": 1}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
            },
            "required": ["kind", "tool", "arguments"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "kind": {"const": "tool_call"},
                "tool": {"const": "run_command"},
                "arguments": {
                    "type": "object",
                    "properties": {"command": {"type": "string", "minLength": 1}},
                    "required": ["command"],
                    "additionalProperties": False,
                },
            },
            "required": ["kind", "tool", "arguments"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "kind": {"const": "tool_call"},
                "tool": {"const": "byom_status"},
                "arguments": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            },
            "required": ["kind", "tool", "arguments"],
            "additionalProperties": False,
        },
    ]
}

SYSTEM_PROMPT = (
    "Você é o assistente do Byom. Responda SOMENTE em JSON válido conforme o schema.\n"
    "Use kind='tool_call' quando o usuário pedir uma ação com uma das tools:\n"
    "- generate_image(prompt, size): criar imagem do zero.\n"
    "- edit_image(prompt, image_paths): editar uma imagem existente informada pelo usuário.\n"
    "- generate_audio(text, voice, language): sintetizar fala/áudio a partir de texto.\n"
    "- read_file(path): ler um arquivo do workspace.\n"
    "- run_command(command): executar um comando no terminal.\n"
    "- byom_status(): verificar o estado atual da sessão do Colab.\n"
    "Use kind='final' com answer quando for apenas conversa ou pergunta geral sem precisar de tool."
)

EVAL_CASES: list[tuple[str, str, str | None]] = [
    ("Gere uma imagem de um gato astronauta em 1024x1024.", "tool_call", "generate_image"),
    ("Edite a foto fotos/retrato.png deixando o céu roxo.", "tool_call", "edit_image"),
    (
        "Gere um áudio em português com a voz vivian dizendo: Bem-vindo ao Byom.",
        "tool_call",
        "generate_audio",
    ),
    ("Leia o arquivo pyproject.toml do projeto.", "tool_call", "read_file"),
    ("Rode o comando pytest -q no terminal.", "tool_call", "run_command"),
    ("Qual é o status atual da sessão no Colab?", "tool_call", "byom_status"),
    ("Quanto é 2 + 2?", "final", None),
    ("Explique em uma frase o que é o protocolo HTTP.", "final", None),
    (
        "Crie uma imagem wide 1152x864 de uma floresta cyberpunk sob chuva.",
        "tool_call",
        "generate_image",
    ),
    ("Abra e leia o arquivo src/byom/config.py.", "tool_call", "read_file"),
]


def _matches_schema(data: Any) -> tuple[bool, str]:
    if not isinstance(data, dict):
        return False, "not an object"
    kind = data.get("kind")
    if kind == "final":
        if set(data.keys()) != {"kind", "answer"}:
            return False, f"bad keys for final: {set(data.keys())}"
        ans = data.get("answer")
        return (isinstance(ans, str) and bool(ans.strip())), "empty answer"
    if kind != "tool_call":
        return False, f"unexpected kind {kind!r}"
    if set(data.keys()) != {"kind", "tool", "arguments"}:
        return False, f"bad keys for tool_call: {set(data.keys())}"
    tool = data.get("tool")
    args = data.get("arguments")
    if not isinstance(args, dict):
        return False, "arguments not object"
    if tool == "generate_image":
        ok = (
            set(args.keys()) == {"prompt", "size"}
            and isinstance(args["prompt"], str)
            and bool(args["prompt"].strip())
            and args["size"] in {"1024x1024", "1152x864", "864x1152"}
        )
        return ok, f"bad generate_image args: {args}"
    if tool == "edit_image":
        paths = args.get("image_paths")
        ok = (
            set(args.keys()) == {"prompt", "image_paths"}
            and isinstance(args["prompt"], str)
            and bool(args["prompt"].strip())
            and isinstance(paths, list)
            and len(paths) >= 1
            and all(isinstance(p, str) and bool(p.strip()) for p in paths)
        )
        return ok, f"bad edit_image args: {args}"
    if tool == "generate_audio":
        ok = (
            set(args.keys()) == {"text", "voice", "language"}
            and isinstance(args["text"], str)
            and bool(args["text"].strip())
            and args["voice"] in {"vivian", "serena", "ryan", "eric"}
            and args["language"] in {"Portuguese", "English", "Spanish"}
        )
        return ok, f"bad generate_audio args: {args}"
    if tool == "read_file":
        ok = (
            set(args.keys()) == {"path"}
            and isinstance(args["path"], str)
            and bool(args["path"].strip())
        )
        return ok, f"bad read_file args: {args}"
    if tool == "run_command":
        ok = (
            set(args.keys()) == {"command"}
            and isinstance(args["command"], str)
            and bool(args["command"].strip())
        )
        return ok, f"bad run_command args: {args}"
    if tool == "byom_status":
        return len(args) == 0, f"bad byom_status args: {args}"
    return False, f"unknown tool {tool!r}"


def _progress_printer() -> local_llm.ProgressCallback:
    last_pct: dict[str, int] = {}

    def _cb(p: local_llm.DownloadProgress) -> None:
        if p.done:
            mib = p.downloaded_bytes / (1024 * 1024)
            print(f"  [download] {p.target}: concluído ({mib:.1f} MiB)")
            return
        if p.total_bytes:
            pct = int(p.downloaded_bytes * 100 / p.total_bytes)
            if pct >= last_pct.get(p.target, -10) + 20:
                last_pct[p.target] = pct
                print(f"  [download] {p.target}: {pct}%")

    return _cb


def benchmark_backend(model_id: str, backend: str, port: int) -> dict[str, Any]:
    mgr = local_llm.LocalRuntimeManager(
        port=port, default_model_id=model_id, default_backend=backend
    )
    try:
        print(f"\n=== Benchmark {model_id} [{backend}] ===")
        mgr.ensure_installed(model_id, backend=backend, on_progress=_progress_printer())
        t0 = time.monotonic()
        status = mgr.start(model_id, backend=backend, ctx_size=4096, wait_timeout_s=60.0)
        cold_s = time.monotonic() - t0
        res = mgr.complete_structured(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "Gere uma imagem de um farol no mar em 1024x1024."},
            ],
            AGENT_STEP_SCHEMA,
            max_tokens=256,
        )
        status_after = mgr.status()
        timings = res.timings
        return {
            "ok": True,
            "backend": backend,
            "cold_start_s": round(cold_s, 2),
            "rss_mib": status_after.rss_mib or status.rss_mib,
            "prompt_tok_s": round(float(timings.get("prompt_per_second") or 0.0), 2),
            "gen_tok_s": round(float(timings.get("predicted_per_second") or 0.0), 2),
            "sample": res.data,
        }
    except Exception as exc:
        return {"ok": False, "backend": backend, "error": str(exc)}
    finally:
        mgr.stop()


def run_eval(model_id: str, backend: str, port: int) -> tuple[int, int]:
    mgr = local_llm.LocalRuntimeManager(
        port=port, default_model_id=model_id, default_backend=backend
    )
    try:
        mgr.start(model_id, backend=backend, ctx_size=4096, wait_timeout_s=60.0)
        schema_ok = 0
        tool_ok = 0
        print(f"\n=== Eval 10 prompts: {model_id} [{backend}] ===")
        for idx, (prompt, exp_kind, exp_tool) in enumerate(EVAL_CASES, start=1):
            t0 = time.monotonic()
            res = mgr.complete_structured(
                [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                AGENT_STEP_SCHEMA,
                max_tokens=256,
            )
            dt = time.monotonic() - t0
            valid_schema, reason = _matches_schema(res.data)
            if valid_schema:
                schema_ok += 1
            matched = (
                valid_schema
                and res.data.get("kind") == exp_kind
                and (exp_kind == "final" or res.data.get("tool") == exp_tool)
            )
            if matched:
                tool_ok += 1
            print(
                f"  [{idx:02d}] schema={'OK' if valid_schema else 'FAIL'} "
                f"match={'OK' if matched else 'MISS'} ({dt:.2f}s) -> {res.data}"
                + ("" if valid_schema else f" ({reason})")
            )
        return schema_ok, tool_ok
    finally:
        mgr.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica llama.cpp local + saída estruturada.")
    parser.add_argument("--model", default=local_llm.DEFAULT_LOCAL_MODEL_ID)
    parser.add_argument("--port", type=int, default=4012)
    parser.add_argument("--skip-vulkan", action="store_true")
    args = parser.parse_args()

    backends = list(local_llm.detect_available_backends())
    print("Backends detectados:", backends)
    if args.skip_vulkan and "vulkan" in backends:
        backends.remove("vulkan")

    results = [benchmark_backend(args.model, b, args.port + idx) for idx, b in enumerate(backends)]
    for item in results:
        print("BENCH:", item)

    working = [r for r in results if r.get("ok")]
    if not working:
        print("ERRO: nenhum backend funcionou.", file=sys.stderr)
        return 1

    best = max(working, key=lambda r: float(r.get("gen_tok_s") or 0.0))
    print(f"\nMelhor backend medido: {best['backend']} ({best['gen_tok_s']} tok/s)")

    schema_ok, tool_ok = run_eval(args.model, best["backend"], args.port + 10)
    print(f"\nRESUMO EVAL: schema={schema_ok}/10, tool_accuracy={tool_ok}/10")

    if best["cold_start_s"] > 15.0:
        print(f"FALHA DE PERFORMANCE: cold_start_s={best['cold_start_s']} > 15s", file=sys.stderr)
        return 2
    if best["gen_tok_s"] < 8.0:
        print(f"FALHA DE PERFORMANCE: gen_tok_s={best['gen_tok_s']} < 8 tok/s", file=sys.stderr)
        return 2
    if best["rss_mib"] and best["rss_mib"] > 3584.0:
        print(f"FALHA DE PERFORMANCE: rss_mib={best['rss_mib']} > 3584 MiB", file=sys.stderr)
        return 2
    if schema_ok < 10 or tool_ok < 9:
        print(
            "FALHA DE CONFIABILIDADE: exigido 10/10 schema e >= 9/10 tool accuracy",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
