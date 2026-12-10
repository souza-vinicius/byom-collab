"""Contrato de parsing, estatística e execução HTTP do harness."""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location(
    "bench_decode", Path(__file__).resolve().parents[1] / "scripts/bench_decode.py"
)
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


def test_native_timings_and_weighted_acceptance():
    sample = bench.metrics({
        "usage": {"prompt_tokens": 512, "completion_tokens": 100},
        "timings": {"predicted_per_second": 50, "prompt_per_second": 200,
                    "draft_n": 20, "draft_n_accepted": 10},
    }, 1, 3, 3.1)
    assert sample["decode_tps"] == 50
    assert sample["decode_source"] == "native"
    assert sample["prefill_tps"] == 200
    assert sample["acceptance"] == 0.5
    samples = [sample.copy() for _ in range(5)]
    samples[0].update(draft_proposed=100, draft_accepted=100)
    summary = bench.summarize(samples, 5)
    assert summary["acceptance"] == pytest.approx(140 / 180)
    assert summary["decode_tps"] == 50


def test_stream_estimate_not_chunk_count_or_prefill():
    sample = bench.metrics({"usage": {"completion_tokens": 101}}, 2, 4, 4.1)
    assert sample["decode_tps"] == 50
    assert sample["decode_source"] == "stream_estimate"
    assert sample["prefill_tps"] is None
    assert bench.metrics({}, 2, 4, 4.1)["decode_tps"] is None
    assert bench.metrics({"usage": {"completion_tokens": 1}}, 2, 2, 3)["decode_tps"] is None


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), True, "5", None])
def test_invalid_numbers(bad):
    assert bench.number(bad) is None


def test_invalid_acceptance():
    with pytest.raises(ValueError, match="exceeds"):
        bench.metrics({"timings": {"draft_n": 1, "draft_n_accepted": 2}}, 1, 2, 3)


def test_failures_and_missing_samples_invalidate_median():
    samples = [{"decode_tps": value, "decode_source": "native"} for value in (1, 2, 9, 4)]
    summary = bench.summarize([*samples, {"error": "HTTP 500"}], 5)
    assert summary["errors"] == 1
    assert not summary["valid"]
    assert summary["decode_tps"] is None
    assert summary["decode_min"] == 1
    assert summary["decode_max"] == 9
    assert not bench.summarize(samples, 5)["valid"]


def test_median_range_peak_and_faults():
    samples = [{"decode_tps": v, "decode_source": "native", "vram_mib": v * 100,
                "major_faults": v} for v in (10, 20, 30, 40, 100)]
    summary = bench.summarize(samples, 5)
    assert summary["decode_tps"] == 30
    assert summary["vram_mib"] == 10000
    assert summary["major_faults"] == 30
    assert summary["decode_max"] == 100


def test_sse_usage_reasoning_tool_fragments_and_finish():
    result = {}
    assert not bench.merge_event(result, {"choices": [{"delta": {"role": "assistant"}}]})
    assert bench.merge_event(result, {"choices": [{"delta": {"reasoning_content": "thought"}}]})
    assert bench.merge_event(result, {"choices": [{"delta": {"tool_calls": [{
        "index": 0, "function": {"name": "get_weather", "arguments": '{"city":'},
    }]}}]})
    bench.merge_event(result, {"choices": [{"delta": {"tool_calls": [{
        "index": 0, "function": {"arguments": '"Tokyo"}'},
    }]}, "finish_reason": "tool_calls"}], "usage": {"completion_tokens": 20}})
    assert result["text"] == "thought"
    assert bench.quality_pass("tool", result)
    assert result["usage"]["completion_tokens"] == 20
    with pytest.raises(ValueError, match="stream error"):
        bench.merge_event(result, {"error": {"message": "OOM"}})


def test_http_stream_consumed_and_native_metrics():
    def handler(req):
        assert req.url.path == "/v1/chat/completions"
        assert json.loads(req.content)["stream_options"]["include_usage"]
        events = [
            {"choices": [{"delta": {"content": "408"}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 512, "completion_tokens": 3},
             "timings": {"predicted_per_second": 42, "prompt_per_second": 1000}},
        ]
        body = "".join("data: " + json.dumps(e) + "\n\n" for e in events)
        return httpx.Response(200, text=body + "data: [DONE]\n\n")
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
        result = bench.request(client, bench.chat("model", "question", 512))
    assert result["decode_tps"] == 42
    assert result["prefill_tps"] == 1000
    assert bench.quality_pass("math", result)


@pytest.mark.parametrize("body", ["data: [DONE]\n", 'data: {"choices":[]}\n'])
def test_incomplete_stream_rejected(body):
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(
        lambda req: httpx.Response(200, text=body)
    )) as client, pytest.raises(ValueError, match="incomplete"):
        bench.request(client, {})


def test_quality_no_execution_and_exact_answers(tmp_path):
    assert bench.quality_pass("code", {"text": "```python\ndef add(a, b):\n return a+b\n```"})
    assert not bench.quality_pass("code", {"text": "import os\nos.system('bad')"})
    assert bench.quality_pass("math", {"text": "<think>calculate</think>\n408"})
    assert not bench.quality_pass("math", {"text": "1408"})
    assert not bench.quality_pass("niah_16k", {"text": "I think ZEPHYR-7491-QUARTZ"})


def test_compare_protocol_noise_and_quality(tmp_path):
    def report(values):
        return {
            "protocol_sha256": "fixed", "quality": {str(i): {"pass": True} for i in range(5)},
            "summary": {"ctx_512": bench.summarize([
                {"decode_tps": v, "decode_source": "native"} for v in values
            ], 5)},
        }
    baseline = report([10, 11, 12, 13, 14])
    candidate = report([15, 16, 17, 18, 19])
    bench.compare(candidate, baseline)
    assert candidate["summary"]["ctx_512"]["verdict"] == "faster"
    assert candidate["summary"]["ctx_512"]["delta_pct"] == pytest.approx(100 * (17 / 12 - 1))
    candidate["quality"]["0"]["pass"] = False
    bench.compare(candidate, baseline)
    assert candidate["summary"]["ctx_512"]["verdict"] == "inconclusive"
    candidate["protocol_sha256"] = "changed"
    with pytest.raises(ValueError, match="protocol differs"):
        bench.compare(candidate, baseline)


def test_tsv_append_and_schema_guard(tmp_path):
    path = tmp_path / "decisions.tsv"
    report = {"timestamp": "now", "experiment": "L0", "summary": {"ctx_512": {"n": 5}}}
    bench.append_tsv(path, report)
    bench.append_tsv(path, report)
    assert len(path.read_text().splitlines()) == 3
    path.write_text("old\tschema\n")
    with pytest.raises(ValueError, match="schema"):
        bench.append_tsv(path, report)


def test_prompt_calibration_uses_server_tokens():
    def handler(req):
        text = json.loads(req.content)["messages"][0]["content"]
        count = text.count(" alpha") + 37
        return httpx.Response(200, json={"usage": {"prompt_tokens": count}})
    with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
        prompt = bench.calibrate(client, "model", 512)
    assert abs(prompt["actual_tokens"] - 512) <= 1


def test_cli_over_real_http_writes_report_and_tsv(tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text = payload["messages"][0]["content"]
            answer = ("408" if "17 * 24" in text else
                      "5/6" if "1/2 + 1/3" in text else
                      "def add(a, b):\n    return a + b" if "def add" in text else
                      "ZEPHYR-7491-QUARTZ" if text == "needle" else "generated work")
            delta = {"content": answer}
            if "get_weather" in text:
                delta = {"tool_calls": [{"index": 0, "function": {
                    "name": "get_weather", "arguments": '{"city":"Tokyo"}',
                }}]}
            events = [{"choices": [{"delta": delta}]}, {
                "choices": [{"delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 512, "completion_tokens": 512},
                "timings": {"predicted_per_second": 50, "prompt_per_second": 200},
            }]
            body = "".join("data: " + json.dumps(e) + "\n\n" for e in events)
            body += "data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

    protocol = {
        "model": "inkling-2-mini", "runs": 5, "max_tokens": 512,
        "prompts": {"ctx_512": {"text": "context", "actual_tokens": 512}},
        "quality_cases": bench.quality_cases("needle"),
    }
    old_sample = {"decode_tps": 40, "decode_source": "native"}
    baseline = {
        "protocol": protocol, "protocol_sha256": bench.fingerprint(protocol),
        "summary": {"ctx_512": bench.summarize([old_sample] * 5, 5)},
        "quality": {str(i): {"pass": True} for i in range(5)},
    }
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps(baseline))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    output, tsv = tmp_path / "result.json", tmp_path / "decisions.tsv"
    monkeypatch.setattr("sys.argv", [
        "bench_decode.py", "--base-url", f"http://127.0.0.1:{server.server_port}",
        "--baseline", str(base), "--output", str(output), "--decisions", str(tsv),
    ])
    try:
        assert bench.main() == 0
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    result = json.loads(output.read_text())
    assert len(result["samples"]["ctx_512"]) == 5
    assert all(v["pass"] for v in result["quality"].values())
    assert result["summary"]["ctx_512"]["delta_pct"] == 25
    assert len(tsv.read_text().splitlines()) == 2
