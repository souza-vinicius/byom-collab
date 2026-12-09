---
type: Runbook
title: Troubleshooting the Worker Session
description: Symptom to cause to action for the failures seen while bringing a session up: silent runtime exit, missing CUDA libraries, unsupported PTX, a worker stuck initializing, a tunnel that drops right after up, and Colab allocation refusals.
tags: [troubleshooting, runbook, bootstrap, cuda, gateway, tunnel, colab]
status: stable
generated: { by: antigravity/opus, at: 2026-12-09T03:30:00Z }
sources:
  - id: bootstrap
    resource: /worker/bootstrap.sh
    title: Startup diagnostics and the 10 s runtime liveness check
  - id: runtime-sh
    resource: /worker/run_runtime.sh
    title: CUDA 12 library path
  - id: gateway
    resource: /worker/gateway.py
    title: vllm_port derivation and the readiness poll
  - id: tunnel
    resource: /src/byom/tunnel.py
    title: Tunnel state and the separate control socket
  - id: cli
    resource: /src/byom/cli.py
    title: byom up wait and failure messages
  - id: colab
    resource: /src/byom/colab.py
    title: Allocation error classification (HTTP 5xx, 412 and 400)
  - id: mensagens
    resource: /src/byom/mensagens.py
    title: TUI cause and action for each allocation failure
---

# Troubleshooting the Worker Session

Start with `byom status`. It separates the three independent layers: the worker
state the proxy got from the gateway, the tunnel, and the watchdog.

When `byom up` looks stuck, the first place to look is
`~/.config/byom/logs/last-up.log`: the CLI tees every line it prints there
(step markers and readiness heartbeats, which stay silent in the default mode;
the file is truncated on each run). Re-running `byom up --verbose` (`-v`) echoes
the remote `bootstrap.sh` output and the heartbeats live, and a failure tail of
the last 18 bootstrap lines is printed before `Failed:` in any mode.

## Reading the VM logs without taking the SSH slot

Do not run a fresh `colab ssh`: it takes the single connection slot and can kill
the tunnel master. Reuse the daemon socket instead.

```bash
CONFIG_DIR="${BYOM_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/byom}"
SESSION=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["session"])' "$CONFIG_DIR/state.json")
ssh -S "$CONFIG_DIR/cm-$SESSION-tunnel.sock" -o BatchMode=yes -l root "$SESSION" \
  'tmux ls; tail -n 40 /content/byom/logs/llama-cpp.log'
```

Replace `llama-cpp.log` with `image.log` or `vllm.log` according to the runtime,
and check `gateway.log` in the same directory.

## Symptom map

In the CLI, `byom up` classifies allocation, timeout, and SSH errors and prints
`What to do:` directly below `Failed:`.

| Symptom | Cause | Action |
| :--- | :--- | :--- |
| `server exited unexpectedly`, no cause | The tmux session died with its only process and the bootstrap did not surface the log | On current code the bootstrap prints `--- tail of ...` first; read that block. If it is absent, the bundle predates the fix; rerun `byom up` with the current code. |
| `error while loading shared libraries: libcudart.so.12` | CUDA 12 libraries outside the loader path | The bootstrap adds them; confirm with `ldd /content/byom/llama-server` and check that no line says `not found`. If the image changed, extend the `nvidia/*/lib` lookup in `run_runtime.sh`. |
| `CUDA error: the provided PTX was compiled with an unsupported toolchain` | A CUDA 13 asset running on a GPU with no SASS for it (T4 sm_75, A100 sm_80) | Use the CUDA 12.8 pins. The 13.x assets only cover sm_86/89/120/121, and the Colab driver rejects their PTX. |
| `byom up` stuck at `Worker initializing` for minutes | The gateway cannot reach the runtime on `vllm_port` | With current code the gateway derives the URL from `session.json`; if it repeats, compare the runtime log line `listening on http://127.0.0.1:<port>` with `vllm_port` in `session.json` and look for `readiness poll failed` in `gateway.log`. |
| `Tunnel unavailable` or `SSH connection dropped` right after `Worker ready` | A previous master was stopped while the tunnel was using it | Current code gives the tunnel its own socket, so `byom status` should show `connected` with `reconnects: 0`. A persistent `failed` needs `byom down` and a new `byom up`. |
| `Worker unavailable` and `Gateway is inaccessible through the tunnel` during `up` | Normal transient while the daemon opens the tunnel | Wait; `up` keeps polling. If it lasts, check the tunnel state in `byom status`. |
| `Colab CLI could not list sessions` with `Last CLI output` | Authentication failure, network error, or a CLI error unrelated to login | For login text, run `colab sessions`; otherwise fix the reported CLI error and run `byom init` again |
| `colab new` fails with `Service Unavailable` at `/tun/m/assign` | Temporary Colab allocation service unavailability or GPU capacity shortage. The CLI already retries 502/503/504 for about three minutes before giving up | This is not a compute-unit balance problem. Wait a few minutes and retry, or select another GPU. `byom status` confirms the account balance with `colab usage` |
| `Allocation refused (precondition failed)` | Active Colab session limit or temporary capacity/usage limit (HTTP 412) | Stop other Colab sessions or wait a few minutes before retrying `byom up` |
| `Backend rejected accelerator` | Account lacks quota or entitlement for the requested GPU (HTTP 400) | Choose another GPU in `config.toml` or via `Selecionar GPU` in the TUI |
| `a porta 4000 do proxy já está em uso` or `a porta 4001 do túnel já está em uso` | A local process holds a port needed by the daemon; the 4001 case was often a stale byom tunnel master from an interrupted `up` (Ctrl+C killed the VM first, the detached `ssh -M -fN` lost its transport, ignored `ssh -O exit`, and kept LISTENing for 80-120 s) | Current `byom up` reaps stale byom masters before refusing (`remote.reap_tunnel_masters`, matched only by the config-dir `cm-` socket plus the `-L` forward plus master flags, so no foreign process is touched), waits up to 3 s for the port, and only then dies — the message says how many masters were killed if any. `byom down` and teardown now stop the local daemon (tunnel) before stopping the VM so the master cannot be orphaned again |
| `Worker did not become ready within ... (last state: ...)` | Model load failed, tunnel dropped, or the GPU quota ran out | Use the reported last state as the lead, run `byom status`, then read the VM logs with the command above |
| SSH drop (`Broken pipe` / `exit code 255`) during multi-GB model download | Colab WebSocket tunnel dropped mid-transfer while `prepare_runtime.py` downloaded weights | `cli._bootstrap_worker` automatically reconnects (up to 3 attempts) and `prepare_runtime.download` skips artifacts already written via atomic `.part` replacement (re-checking `sha256` when available) |
| Model loads cleanly in `byom up`, then chat hangs silently for minutes on first prompt | On T4 (`sm_75`), `llama-server` startup warmup compiles only 1-token `MMVQ` kernels while multi-token `mul_mat_q` and MTP PTX JIT run lazily on first prompt, and `llm chat` hides `delta.reasoning_content` | Current `worker/gateway.py` runs a short multi-token warmup (`max_tokens=4`) before `model_ready = True` (with `CUDA_CACHE_MAXSIZE=2147483648` in `run_runtime.sh`) and folds `delta.reasoning_content` into `<think>...</think>` inside `delta.content`. The warmup is bounded (420 s, 2 attempts): after 2 failed attempts the gateway fails open and `up` reaches `Worker ready` anyway, leaving the JIT to the first prompt; `[5/5]` shows `compilando kernels CUDA do prompt` while a warmup runs and `warmup do runtime falhou (<erro>)` after failures (`byom status` worker fields `warming_up`/`warmup_error`) |
| `colab ssh` fails immediately with HTTP 403 (`WebSocket handshake failed`) | `google-colab-cli 0.8.0` sends a mismatched `Origin` header rejected by the Colab SSH WebSocket backend | Upgrade to `google-colab-cli >= 0.8.1` (`uv tool upgrade google-colab-cli`) or point `BYOM_COLAB_BIN` to a 0.8.1 binary |
| Qwen4 returns HTTP 500 when disabling thinking (`enable_thinking: false` or `reasoning_effort: "off"`) | Qwen4's Jinja chat template rejects conflicting `enable_thinking=false` and non-off `reasoning_effort`, or `reasoning_effort="off"` without `enable_thinking=false` | Current `worker/gateway.py` normalizes both cases before forwarding to `llama-server`; if an older bundle is running on the VM, restart with `byom down && byom up` |
| `CUDA error: out of memory` on L4 when raising Qwen4 context above 64K with vision + MTP | Real Colab L4 VRAM is `23,034 MiB` (`22.49 GiB`), not `24.00 GiB`; 64K + `mmproj-BF16` + MTP + `q8_0` KV occupies `21,516–21,562 MiB` (`1,472 MiB` free), while 128K OOMs at `22,502–22,548 MiB` | Keep Qwen4 vision profiles at 64K on L4 (or use A100-40 for 512K / A100-80 for 1M) |

## Crashes after the bootstrap window

Previously, `bootstrap.sh` only proved the runtime lived for the first 10 s.
Now `worker/gateway.py` (`poll_readiness` -> `_check_runtime_alive`) monitors the
PID recorded in `vllm_pid_file` while waiting for HTTP readiness:

- If that PID exits unexpectedly (`ProcessLookupError`), the gateway reads the
  last lines of `/content/byom/logs/<runtime>.log`, transitions immediately to
  `vllm_down: true` with `shutdown_reason`, stops lingering processes, and
  schedules the unassign fallback.
- `cli._wait_ready` aborts immediately whenever `worker.vllm_down` is true
  instead of waiting up to `bootstrap_timeout_min` (30 min), surfacing the log
  tail (`CUDA error`, `out of memory`, etc.) directly to the CLI/TUI user.

## Recovering a session

`byom down` stops the VM and restores the harness config, including when the
deallocation cannot be confirmed. Failed `byom up` teardowns (`_stop_allocation`)
likewise confirm whether the session or endpoint is still active via
`colab.is_allocated` even when `colab stop` fails or times out (guarded by a
60 s default `COLAB_CLI_REQUEST_TIMEOUT`), clearing `state.json` whenever Colab
confirms the VM is gone. Both paths are idempotent: a session recorded in
`state.json` but already stopped clears local state cleanly, while unconfirmed
sessions retain `state.json` so `byom down` can retry. If the daemon is not
responding, `byom status` reports `Worker: unavailable (local daemon is not
responding)` and `byom down` still stops the allocation by the session name
recorded in `state.json`.

Related: [Worker Runtime](./worker-runtime.md) and
[Connection Path](./connection-path.md).
