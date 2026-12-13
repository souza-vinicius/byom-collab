"""Benchmark serial da API OpenAI do gateway (llama.cpp e Strata).

Uso: uv run python scripts/bench_decode.py --model inkling-2-mini --experiment L0
     --output /tmp/L0.json --decisions /tmp/decisions.tsv
     [--baseline /tmp/L0.json] [--telemetry-command 'ssh HOST python3 probe.py ...']

N=5 por caso. O baseline congela os prompts calibrados pelo usage.prompt_tokens;
as execuções seguintes reutilizam o mesmo protocolo. Timings nativos têm
prioridade. Sem timings, decode é estimado por (completion_tokens - 1) /
(último conteúdo - primeiro conteúdo), nunca por contagem de chunks SSE.
Prefill não é inferido de TTFT. Telemetria deve rodar na máquina da GPU:
--telemetry-only --pid PID emite JSON (VRAM amostrada e /proc major faults).
O comando opcional de telemetria é argv, não shell, e deve emitir esse JSON.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import math
import re
import shlex
import statistics
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

VERSION = 1
METRICS = ("decode_tps", "prefill_tps", "ttft_s", "elapsed_s", "vram_mib", "major_faults")
TSV_FIELDS = (
    "timestamp", "experiment", "case", "n", "errors", "decode_tps", "decode_min",
    "decode_max", "prefill_tps", "ttft_s", "vram_mib", "major_faults", "acceptance",
    "delta_pct", "quality", "verdict",
)


def number(value: object) -> float | None:
    """Aceita apenas números finitos não negativos da fronteira JSON."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) and value >= 0 else None
    return None


def metrics(payload: dict, first: float | None, last: float | None, elapsed: float) -> dict:
    """Normalize timing/usage sem fabricar métricas indisponíveis."""
    usage = payload.get("usage") or {}
    timing = payload.get("timings") or {}
    prompt = number(usage.get("prompt_tokens"))
    completed = number(usage.get("completion_tokens"))
    decode = number(timing.get("predicted_per_second"))
    source = "native" if decode else "unavailable"
    if (not decode and completed and completed > 1 and first is not None
            and last is not None and last > first):
        decode = (completed - 1) / (last - first)
        source = "stream_estimate"
    proposed = number(timing.get("draft_n"))
    accepted = number(timing.get("draft_n_accepted"))
    if accepted is not None and proposed is not None and accepted > proposed:
        raise ValueError("draft_n_accepted exceeds draft_n")
    return {
        "decode_tps": decode, "decode_source": source,
        "prefill_tps": number(timing.get("prompt_per_second")),
        "prompt_tokens": prompt, "completion_tokens": completed,
        "ttft_s": first, "elapsed_s": elapsed,
        "draft_proposed": proposed, "draft_accepted": accepted,
        "acceptance": accepted / proposed if proposed and accepted is not None else None,
    }


def merge_event(result: dict, event: dict) -> bool:
    """Merge metadados SSE e devolve se houve conteúdo gerado."""
    if event.get("error"):
        raise ValueError(f"stream error: {event['error']}")
    for key in ("usage", "timings"):
        if isinstance(event.get(key), dict):
            result.setdefault(key, {}).update(event[key])
    generated = False
    for choice in event.get("choices") or []:
        delta = choice.get("delta") or {}
        for key in ("content", "reasoning_content"):
            value = delta.get(key)
            if value:
                result["text"] = result.get("text", "") + str(value)
                generated = True
        for call in delta.get("tool_calls") or []:
            target = result.setdefault("tool_calls", {}).setdefault(
                str(call.get("index", 0)), {"name": "", "arguments": ""}
            )
            for key in ("name", "arguments"):
                target[key] += (call.get("function") or {}).get(key, "")
            generated = True
        if choice.get("finish_reason") is not None:
            result["finish_reason"] = choice["finish_reason"]
    return generated


def request(client: httpx.Client, payload: dict, *, stream: bool = True) -> dict:
    started = time.monotonic()
    if not stream:
        response = client.post("/v1/chat/completions", json={**payload, "stream": False})
        response.raise_for_status()
        result = response.json()
        if result.get("error"):
            raise ValueError(str(result["error"]))
        return result
    result: dict = {}
    first = last = None
    done = False
    with client.stream("POST", "/v1/chat/completions", json={
        **payload, "stream": True, "stream_options": {"include_usage": True},
    }) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                done = True
                break
            if data and merge_event(result, json.loads(data)):
                last = time.monotonic() - started
                if first is None:
                    first = last
    if not done or "finish_reason" not in result:
        raise ValueError("incomplete SSE response")
    result.update(metrics(result, first, last, time.monotonic() - started))
    return result


def summarize(samples: list[dict], expected: int) -> dict:
    good = [s for s in samples if not s.get("error")]
    summary: dict = {"n": len(samples), "errors": len(samples) - len(good)}
    for key in METRICS:
        values = [s[key] for s in good if number(s.get(key)) is not None]
        summary[key] = statistics.median(values) if len(values) == expected else None
        if key == "decode_tps":
            summary["decode_min"] = min(values) if values else None
            summary["decode_max"] = max(values) if values else None
        if key == "vram_mib":
            summary[key] = max(values) if len(values) == expected else None
    pairs = [(s.get("draft_proposed"), s.get("draft_accepted")) for s in good]
    valid = [(p, a) for p, a in pairs if p is not None and a is not None]
    proposed = sum(p for p, _ in valid)
    summary["acceptance"] = (
        sum(a for _, a in valid) / proposed if len(valid) == expected and proposed else None
    )
    summary["valid"] = len(good) == expected and summary["decode_tps"] is not None
    summary["decode_sources"] = sorted({s.get("decode_source", "unavailable") for s in good})
    return summary


def telemetry(pid: int | None) -> dict:
    """Snapshot na VM: VRAM total da GPU e major faults cumulativos do runtime."""
    result: dict = {}
    gpu = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=5, check=True,
    )
    result["vram_mib"] = max(float(v) for v in gpu.stdout.splitlines())
    if pid:
        stat = Path(f"/proc/{pid}/stat").read_text()
        fields = stat[stat.rindex(")") + 2:].split()
        result["major_faults"] = int(fields[9])  # field 12; fields begin at state (3)
    return result


class Monitor:
    """Amostra o comando de telemetria remoto durante uma única requisição."""

    def __init__(self, command: str | None):
        self.command = shlex.split(command) if command else []
        self.stop = threading.Event()
        self.samples: list[dict] = []
        self.errors: list[str] = []
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                call = subprocess.run(
                    self.command, capture_output=True, text=True, check=True, timeout=10,
                )
                self.samples.append(json.loads(call.stdout))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.errors.append(str(exc))
            self.stop.wait(0.25)

    def __enter__(self) -> Monitor:
        if self.command:
            # A snapshot before the request is required for the fault delta.
            self.samples.append(json.loads(subprocess.run(
                self.command, capture_output=True, text=True, check=True, timeout=10,
            ).stdout))
            self.thread.start()
        return self

    def __exit__(self, *_args) -> None:
        self.stop.set()
        if self.command:
            self.thread.join()
            try:
                self.samples.append(json.loads(subprocess.run(
                    self.command, capture_output=True, text=True, check=True, timeout=10,
                ).stdout))
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.errors.append(str(exc))

    def result(self) -> dict:
        if not self.samples or self.errors:
            return {"vram_mib": None, "major_faults": None, "telemetry_errors": self.errors}
        peak = max(s["vram_mib"] for s in self.samples)
        before = self.samples[0].get("major_faults")
        after = self.samples[-1].get("major_faults")
        faults = after - before if before is not None and after is not None else None
        return {"vram_mib": peak, "major_faults": faults, "telemetry_samples": len(self.samples)}


def chat(model: str, text: str, tokens: int, effort: str = "high") -> dict:
    return {
        "model": model, "messages": [{"role": "user", "content": text}],
        "max_tokens": tokens, "temperature": 1.0, "top_p": 1.0,
        "top_k": 0, "min_p": 0.0, "seed": 12345, "cache_prompt": False,
        "chat_template_kwargs": {"reasoning_effort": effort},
    }


def calibrate(client: httpx.Client, model: str, target: int) -> dict:
    """Calibra tokens de entrada reportados; não confunde palavras com tokens."""
    suffix = "\nContinue with a detailed numbered explanation of sorting algorithms."
    low, high = 0, target * 2
    best = None
    for _ in range(18):
        count = (low + high) // 2
        text = "benchmark context: " + " alpha" * count + suffix
        answer = request(client, chat(model, text, 1), stream=False)
        actual = number((answer.get("usage") or {}).get("prompt_tokens"))
        if actual is None:
            raise ValueError("prompt calibration requires usage.prompt_tokens")
        best = {"text": text, "target_tokens": target, "actual_tokens": actual}
        if abs(actual - target) <= max(1, target * 0.001):
            return best
        if actual < target:
            low = count + 1
        else:
            high = count - 1
        if low > high:
            break
    raise ValueError(f"cannot calibrate prompt to {target} tokens: {best['actual_tokens']}")


def final_text(answer: dict) -> str:
    return re.sub(r"<think>.*?</think>", "", answer.get("text", ""), flags=re.S).strip()


def quality_pass(name: str, answer: dict) -> bool:
    text = final_text(answer)
    if name == "math":
        return text == "408"
    if name == "math_fraction":
        return text.replace(" ", "") == "5/6"
    if name == "niah_16k":
        return text == "ZEPHYR-7491-QUARTZ"
    if name == "tool":
        calls = list(answer.get("tool_calls", {}).values())
        if len(calls) != 1 or calls[0]["name"] != "get_weather":
            return False
        try:
            return json.loads(calls[0]["arguments"]) == {"city": "Tokyo"}
        except ValueError:
            return False
    if name == "code":
        text = re.sub(r"^```(?:python)?\s*|\s*```$", "", text)
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return False
        # Validate the requested pure expression without executing model code.
        expected = ast.parse("def add(a, b):\n    return a + b\n")
        return ast.dump(tree, include_attributes=False) == ast.dump(
            expected, include_attributes=False
        )
    raise ValueError(f"unknown quality case: {name}")


def quality_cases(niah: str) -> dict[str, str]:
    return {
        "math": "What is 17 * 24? Return only the integer, without explanation.",
        "math_fraction": "What is 1/2 + 1/3? Return only the reduced fraction.",
        "code": "Write only Python code: def add(a, b) returning a + b. No comments or prose.",
        "tool": "Call get_weather for Tokyo. Do not answer directly.",
        "niah_16k": niah,
    }


def run_quality(client: httpx.Client, model: str, cases: dict) -> dict:
    outcomes = {}
    for name, text in cases.items():
        payload = chat(model, text, 1024)
        if name == "tool":
            payload["tools"] = [{
                "type": "function", "function": {
                    "name": "get_weather", "description": "Weather for a city.",
                    "parameters": {"type": "object", "properties": {
                        "city": {"type": "string"},
                    }, "required": ["city"], "additionalProperties": False},
                },
            }]
            payload["tool_choice"] = "required"
        try:
            answer = request(client, payload)
            outcomes[name] = {"pass": quality_pass(name, answer), "response": answer}
        except (httpx.HTTPError, ValueError) as exc:
            outcomes[name] = {"pass": False, "error": str(exc)}
    return outcomes


def fingerprint(protocol: dict) -> str:
    return hashlib.sha256(json.dumps(protocol, sort_keys=True).encode()).hexdigest()


def compare(report: dict, baseline: dict | None) -> None:
    if baseline and report["protocol_sha256"] != baseline["protocol_sha256"]:
        raise ValueError("baseline protocol differs (prompts/model/sampling/N)")
    all_quality = all(item["pass"] for item in report["quality"].values())
    base_quality = baseline is None or all(v["pass"] for v in baseline["quality"].values())
    for name, summary in report["summary"].items():
        summary["quality"] = f"{sum(v['pass'] for v in report['quality'].values())}/5"
        summary["verdict"] = "baseline" if baseline is None else "inconclusive"
        summary["delta_pct"] = None
        if baseline:
            old = baseline["summary"][name]
            if (summary["valid"] and old["valid"] and all_quality and base_quality
                    and summary["decode_sources"] == old["decode_sources"]):
                delta = (summary["decode_tps"] / old["decode_tps"] - 1) * 100
                summary["delta_pct"] = delta
                summary["verdict"] = (
                    "faster" if summary["decode_min"] > old["decode_max"] else
                    "slower" if summary["decode_max"] < old["decode_min"] else "overlap"
                )


def append_tsv(path: Path, report: dict) -> None:
    if path.exists():
        with path.open(newline="") as handle:
            if next(csv.reader(handle, delimiter="\t"), []) != list(TSV_FIELDS):
                raise ValueError("decisions.tsv has an incompatible schema")
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=TSV_FIELDS, delimiter="\t")
        if handle.tell() == 0:
            writer.writeheader()
        for name, summary in report["summary"].items():
            row = {key: summary.get(key) for key in TSV_FIELDS}
            row.update(timestamp=report["timestamp"], experiment=report["experiment"], case=name)
            writer.writerow(row)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:4000")
    parser.add_argument("--model", default="inkling-2-mini")
    parser.add_argument("--experiment", default="baseline")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--decisions", type=Path, default=Path("decisions.tsv"))
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--long-context", type=int, default=32768)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--telemetry-command")
    parser.add_argument("--telemetry-only", action="store_true")
    parser.add_argument("--pid", type=int)
    args = parser.parse_args()
    if args.telemetry_only:
        print(json.dumps(telemetry(args.pid)))
        return 0
    if not args.output or args.output.exists():
        parser.error("--output must name a new JSON file")
    if args.runs < 5 or args.long_context < 16384 or args.max_tokens < 2:
        parser.error("requires runs >=5, long-context >=16384, max-tokens >=2")
    baseline = json.loads(args.baseline.read_text()) if args.baseline else None
    report: dict = {
        "version": VERSION, "experiment": args.experiment,
        "timestamp": datetime.now(UTC).isoformat(), "samples": {}, "summary": {},
    }
    with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=600) as client:
        if baseline:
            protocol = baseline["protocol"]
            if (protocol["model"], protocol["runs"], protocol["max_tokens"]) != (
                args.model, args.runs, args.max_tokens
            ):
                parser.error("baseline model/runs/max-tokens differ")
        else:
            prompts = {f"ctx_{size}": calibrate(client, args.model, size)
                       for size in (512, 8192, args.long_context)}
            niah = calibrate(client, args.model, 16384)["text"]
            middle = len(niah) // 2
            niah = (niah[:middle] + "\nThe secret key is ZEPHYR-7491-QUARTZ.\n"
                    + niah[middle:] + "\nReturn only the secret key, no explanation.")
            protocol = {
                "version": VERSION, "model": args.model, "runs": args.runs,
                "max_tokens": args.max_tokens, "prompts": prompts,
                "quality_cases": quality_cases(niah), "sampling": "t1-p1-k0-minp0-high-seed12345",
            }
        report["protocol"] = protocol
        report["protocol_sha256"] = fingerprint(protocol)
        for name, prompt in protocol["prompts"].items():
            payload = chat(args.model, prompt["text"], args.max_tokens)
            request(client, payload)  # Untimed warmup for this workload.
            samples = []
            for index in range(args.runs):
                try:
                    with Monitor(args.telemetry_command) as monitor:
                        sample = request(client, {**payload, "seed": 12345 + index})
                    sample.update(monitor.result())
                    actual = sample.get("prompt_tokens")
                    if actual is None or abs(actual - prompt["actual_tokens"]) > 1:
                        raise ValueError("prompt token count changed or usage missing")
                    if not sample.get("completion_tokens") or not sample.get("decode_tps"):
                        raise ValueError("no measured decode work")
                except (httpx.HTTPError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    sample = {"error": str(exc)}
                samples.append(sample)
                print(f"{name} {index + 1}/{args.runs}: "
                      f"{sample.get('error') or sample.get('decode_tps')}", flush=True)
            report["samples"][name] = samples
            report["summary"][name] = summarize(samples, args.runs)
        report["quality"] = run_quality(client, args.model, protocol["quality_cases"])
    compare(report, baseline)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    append_tsv(args.decisions, report)
    print(json.dumps(report["summary"], indent=2))
    return 0 if (all(s["valid"] for s in report["summary"].values())
                 and all(v["pass"] for v in report["quality"].values())) else 1


if __name__ == "__main__":
    raise SystemExit(main())
