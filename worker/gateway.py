#!/usr/bin/env python3
"""Worker gateway: the authoritative activity point for the session.

Responsibilities:
* Forward `/v1/chat/completions` and `/v1/models` to the runtime behind the
  gateway (vLLM, llama-server or the Strata control), with streaming.
* Inject the model's documented `reasoning_effort` when the client omits it;
  never invent a value for a model whose docs do not define one.
* Apply the Gemma 4 thinking policy (explicit catalog key): `<|think|>` at the
  start of the system prompt and no thought blocks from prior assistant turns.
* Fill documented image generation defaults through sd-server's
  `sd_cpp_extra_args`, without overwriting a client's own choice.
* Maintain the idle clock, which starts when the model becomes ready and
  restarts when the last job ends.
* Refuse inference while the watchdog is silent, and stop vLLM.
* Coordinate shutdown with the watchdog via `/internal/begin-shutdown`.

No inference bypasses this process: vLLM listens on loopback only. No prompt
content is logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import math
import os
import re
import signal
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

DEFAULT_SESSION_FILE = "/content/byom/session.json"
READINESS_POLL_S = 2.0
REAPER_INTERVAL_S = 5.0
CANCEL_GRACE_S = 30.0

#: Teto do warmup multi-token do llama-cpp. A compilação PTX do prompt na T4
#: levou ~5 min em sessão real; 420 s dão folga sem abrir um espera sem fim
#: (era `timeout=None`, e um runtime que aceita `/v1/models` mas nunca responde
#: o chat travava o `[5/5]` do `byom up` até o `bootstrap_timeout_min`).
WARMUP_TIMEOUT_S = 420.0
#: Após esta contagem de falhas o warmup é desabilitado e o ready vem mesmo
#: (fail-open = comportamento pré-warmup): o primeiro prompt paga o JIT.
WARMUP_MAX_ATTEMPTS = 2

#: Fallback delay after shutdown is accepted. The watchdog normally
#: deallocates within seconds; this covers a dead watchdog cell or supervisor.
UNASSIGN_FALLBACK_DELAY_S = 30.0
UNASSIGN_FALLBACK_CHECK_S = 5.0

#: Conservative concurrency ceiling for the in-process inference queue.
DEFAULT_MAX_CONCURRENT_JOBS = 4
MAX_CONCURRENT_JOBS_ENV = "BYOM_MAX_CONCURRENT_JOBS"
#: União documentada, conferida em 2026-11-23. Origens por modelo no catálogo.
REASONING_EFFORTS = frozenset(
    {"off", "none", "minimal", "low", "medium", "high", "xhigh", "max"}
)
#: `strata` entra porque o control do engine serve a mesma API da OpenAI em
#: `/v1/chat/completions` e `/v1/models`; a prontidão é a mesma poll de
#: `/v1/models` que o vLLM e o llama-server usam. `tts` é o vLLM-Omni: a
#: prontidão usa `GET /v1/audio/voices` e o trabalho vai para
#: `POST /v1/audio/speech`.
RUNTIME_IDS = frozenset({"vllm", "llama-cpp", "image", "strata", "tts"})

THINKING_POLICY_FIELDS = frozenset(
    {"system_token", "thought_open", "thought_close", "strip_history_thought", "source"}
)
GENERATION_DEFAULT_FIELDS = frozenset({"steps", "guidance", "sample_method", "custom_sigmas"})
GENERATION_REQUIRED_DEFAULT_FIELDS = frozenset({"steps", "guidance"})
SD_EXTRA_TAG = "sd_cpp_extra_args"

log = logging.getLogger("byom.gateway")


def _max_concurrent_jobs() -> int:
    raw = os.environ.get(MAX_CONCURRENT_JOBS_ENV)
    if not raw:
        return DEFAULT_MAX_CONCURRENT_JOBS
    try:
        value = int(raw)
    except ValueError:
        log.warning(
            "Invalid %s=%r; using %d", MAX_CONCURRENT_JOBS_ENV, raw, DEFAULT_MAX_CONCURRENT_JOBS
        )
        return DEFAULT_MAX_CONCURRENT_JOBS
    if value < 1:
        log.warning(
            "Invalid %s=%r; using %d", MAX_CONCURRENT_JOBS_ENV, raw, DEFAULT_MAX_CONCURRENT_JOBS
        )
        return DEFAULT_MAX_CONCURRENT_JOBS
    return value


@dataclass
class GatewayConfig:
    """Configuration delivered by `byom` in `session.json`."""

    nonce: str
    runtime: str = "vllm"
    model: str = ""
    served_model_name: str = "qwen3.8-27b"
    #: Porta em que o runtime (vLLM, llama-server ou sd-server) escuta em
    #: loopback. `session.json` carrega `vllm_port`, escrita pelo byom; o
    #: gateway é quem monta a URL, para não existir uma segunda fonte (uma URL
    #: fixa em 8000 ignorava a porta configurada e o modelo nunca ficava pronto).
    vllm_port: int = 8000
    vllm_pid_file: str = "/content/byom/vllm.pid"
    gateway_port: int = 8001
    #: None = a página do modelo não documenta reasoning_effort (Gemma 4).
    reasoning_effort: str | None = None
    #: Chave explícita do catálogo; None = sem transformação de prompt.
    thinking_policy: dict[str, Any] | None = None
    #: Padrões de geração do modelo de imagem, com nomes da documentação.
    generation_defaults: dict[str, int | float | str | list[float]] | None = None
    #: Papéis de imagem declarados no perfil (`repo::pattern`). Ausência de
    #: `vision` desabilita só a edição; a geração continua válida.
    image_roles: dict[str, str] | None = None
    idle_timeout_min: float = 20.0
    max_job_min: float = 40.0
    watchdog_timeout_s: float = 60.0

    @classmethod
    def load(cls, path: str | os.PathLike[str] = DEFAULT_SESSION_FILE) -> GatewayConfig:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("session.json must contain a JSON object")
        known = set(cls.__dataclass_fields__)
        cfg = cls(**{k: v for k, v in raw.items() if k in known})
        cfg.validate()
        return cfg

    def validate(self) -> None:
        """Validate the `session.json` boundary before the gateway starts."""
        if not isinstance(self.nonce, str) or not self.nonce:
            raise ValueError(f"Invalid nonce: {self.nonce!r}; expected a non-empty string")
        if self.runtime not in RUNTIME_IDS:
            choices = ", ".join(sorted(RUNTIME_IDS))
            raise ValueError(f"Invalid runtime: {self.runtime!r}; expected one of {choices}")
        for key in ("gateway_port", "vllm_port"):
            value = getattr(self, key)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 65535:
                raise ValueError(f"Invalid {key}: {value!r}; expected a port between 1 and 65535")
        for key in ("idle_timeout_min", "max_job_min", "watchdog_timeout_s"):
            value = getattr(self, key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"Invalid {key}: {value!r}; expected a positive timeout")
        if self.reasoning_effort is not None and (
            not isinstance(self.reasoning_effort, str)
            or self.reasoning_effort not in REASONING_EFFORTS
        ):
            raise ValueError(
                f"Invalid reasoning_effort: {self.reasoning_effort!r}; "
                f"expected one of {', '.join(sorted(REASONING_EFFORTS))} or null"
            )
        if self.image_roles is not None and (
            not isinstance(self.image_roles, dict)
            or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in self.image_roles.items()
            )
        ):
            raise ValueError(f"Invalid image_roles: {self.image_roles!r}")
        if self.thinking_policy is not None:
            policy = self.thinking_policy
            if not isinstance(policy, dict) or set(policy) - THINKING_POLICY_FIELDS:
                raise ValueError(f"Invalid thinking_policy: {policy!r}")
            for key in ("system_token", "thought_open", "thought_close"):
                if not isinstance(policy.get(key), str) or not policy[key]:
                    raise ValueError(f"Invalid thinking_policy.{key}: {policy.get(key)!r}")
            if not isinstance(policy.get("strip_history_thought", True), bool):
                raise ValueError("thinking_policy.strip_history_thought must be boolean")
        if self.generation_defaults is not None:
            defaults = self.generation_defaults
            if not isinstance(defaults, dict) or set(defaults) - GENERATION_DEFAULT_FIELDS:
                raise ValueError(f"Invalid generation_defaults: {defaults!r}")
            if not set(defaults) >= GENERATION_REQUIRED_DEFAULT_FIELDS:
                raise ValueError("generation_defaults needs steps and guidance")
            steps = defaults["steps"]
            if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 1000:
                raise ValueError(f"Invalid generation_defaults.steps: {steps!r}")
            guidance = defaults["guidance"]
            if (
                isinstance(guidance, bool)
                or not isinstance(guidance, (int, float))
                or not 0 < guidance <= 1000
            ):
                raise ValueError(f"Invalid generation_defaults.guidance: {guidance!r}")
            if "sample_method" in defaults:
                method = defaults["sample_method"]
                if (
                    not isinstance(method, str)
                    or not method
                    or method != method.strip()
                    or any(char.isspace() for char in method)
                ):
                    raise ValueError(f"Invalid generation_defaults.sample_method: {method!r}")
            if "custom_sigmas" in defaults:
                sigmas = defaults["custom_sigmas"]
                if (
                    not isinstance(sigmas, list)
                    or not 2 <= len(sigmas) <= 1001
                    or any(
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or (isinstance(value, float) and not math.isfinite(value))
                        or value < 0
                        for value in sigmas
                    )
                    or sigmas[-1] != 0.0
                ):
                    raise ValueError(f"Invalid generation_defaults.custom_sigmas: {sigmas!r}")


@dataclass
class Job:
    """An inference job accepted by the gateway."""

    id: str
    started: float
    task: asyncio.Task[Any] | None = None
    cancel_requested_at: float | None = None
    finished: bool = False


@dataclass
class Gateway:
    cfg: GatewayConfig
    transport: httpx.AsyncBaseTransport | None = None
    shutdown_vllm: Callable[[], Awaitable[None]] | None = None
    unassign_runtime: Callable[[], Awaitable[bool]] | None = None
    jobs: dict[str, Job] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _next_id: int = 0
    _shutting_down: bool = False
    _shutdown_reason: str | None = None
    _model_ready: bool = False
    _watchdog_seen: bool = False
    _last_watchdog_poll: float = field(default_factory=time.monotonic)
    _idle_since: float = field(default_factory=time.monotonic)
    _vllm_down: bool = False
    _warmup_done: bool = False
    _warmup_attempts: int = 0
    _warming_up: bool = False
    _warmup_error: str = ""
    _client: httpx.AsyncClient | None = None
    _unassign_task: asyncio.Task[Any] | None = None

    # -- infrastructure ---------------------------------------------------
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{self.cfg.vllm_port}",
                transport=self.transport,
                timeout=None,
            )
        return self._client

    async def aclose(self) -> None:
        if self._unassign_task is not None:
            self._unassign_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._unassign_task
            self._unassign_task = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # -- state ----------------------------------------------------------
    @property
    def model_ready(self) -> bool:
        return self._model_ready

    @property
    def idle_s(self) -> float:
        return time.monotonic() - self._idle_since

    @property
    def watchdog_silence_s(self) -> float:
        return time.monotonic() - self._last_watchdog_poll

    @property
    def watchdog_stale(self) -> bool:
        """The watchdog is only required once the model is ready."""
        return self._model_ready and self.watchdog_silence_s > self.cfg.watchdog_timeout_s

    @property
    def shutting_down(self) -> bool:
        return self._shutting_down

    @property
    def active_jobs(self) -> int:
        return sum(1 for job in self.jobs.values() if not job.finished)

    def register_watchdog_poll(self) -> None:
        self._last_watchdog_poll = time.monotonic()
        self._watchdog_seen = True

    def refuse_reason(self) -> str | None:
        """Reason to refuse a new inference, or None if it can be accepted."""
        if self._shutting_down:
            return "Worker is shutting down due to inactivity"
        if self._vllm_down:
            return "vLLM stopped after watchdog failure"
        if self.watchdog_stale:
            return "Watchdog heartbeat lost; worker is unsupervised"
        if not self._model_ready:
            return "Model is not ready yet"
        limit = _max_concurrent_jobs()
        if self.active_jobs >= limit:
            return f"Too many active jobs (limit {limit})"
        return None

    # -- job lifecycle ----------------------------------------------------
    async def begin_job(self) -> Job | None:
        async with self._lock:
            if self.refuse_reason() is not None:
                return None
            self._next_id += 1
            job = Job(id=f"job-{self._next_id}", started=time.monotonic())
            self.jobs[job.id] = job
            return job

    async def attach_task(self, job: Job, task: asyncio.Task[Any]) -> None:
        job.task = task

    async def end_job(self, job: Job) -> None:
        async with self._lock:
            job.finished = True
            self.jobs.pop(job.id, None)
            if not self.jobs:
                self._idle_since = time.monotonic()

    async def try_begin_shutdown(self) -> tuple[bool, str]:
        """Accept shutdown only with no active jobs and enough idle time."""
        async with self._lock:
            if self._shutting_down:
                return True, "already shutting down"
            if self.active_jobs:
                return False, "active jobs"
            needed = self.cfg.idle_timeout_min * 60
            if self.idle_s < needed:
                return False, f"insufficient idle time ({int(self.idle_s)}s of {int(needed)}s)"
            self._shutting_down = True
            self._shutdown_reason = "idle"
            self._schedule_unassign_fallback("idle shutdown accepted")
            return True, "idle"

    def _check_runtime_alive(self) -> tuple[bool, str]:
        """Return (alive, reason) by checking if the runtime PID still exists."""
        pid_path = Path(self.cfg.vllm_pid_file)
        if not pid_path.is_file():
            return True, ""
        try:
            pid = int(pid_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return True, ""
        try:
            os.kill(pid, 0)
            return True, ""
        except PermissionError:
            return True, ""
        except ProcessLookupError:
            log_path = pid_path.parent / "logs" / f"{self.cfg.runtime}.log"
            tail = "process exited unexpectedly"
            if log_path.is_file():
                try:
                    raw_log = log_path.read_text(encoding="utf-8", errors="replace")
                    lines = [line.strip() for line in raw_log.splitlines() if line.strip()]
                    if lines:
                        joined = " | ".join(lines[-5:])
                        tail = joined[-300:] if len(joined) > 300 else joined
                except OSError:
                    pass
            return False, f"Runtime {self.cfg.runtime} (pid {pid}) exited during startup: {tail}"

    # -- readiness and supervision ----------------------------------------
    async def _warmup_llama_cpp(self) -> bool:
        """Run a short multi-token request so T4/A100 PTX JIT finishes before `ready`.

        llama-server's own startup warmup evaluates only 1 token (compiling MMVQ),
        which leaves multi-token prompt kernels (`mul_mat_q_few` / `mul_mat_q`)
        uncompiled until the user's first message arrives (~4-5 min stall on T4).
        Only runs when `vllm_pid_file` exists so unit tests without a spawned
        runtime do not issue extra inference requests.

        Bounded and fail-open: each attempt has `WARMUP_TIMEOUT_S`; after
        `WARMUP_MAX_ATTEMPTS` failures the warmup is disabled and the model is
        marked ready anyway (pre-warmup behavior). A runtime that answers
        `/v1/models` but never answers the chat warmup must never stall
        `poll_readiness` forever; the first prompt pays the JIT instead.
        """
        if self.cfg.runtime != "llama-cpp" or self._warmup_done:
            return True
        if not Path(self.cfg.vllm_pid_file).is_file():
            return True
        if self._warmup_attempts >= WARMUP_MAX_ATTEMPTS:
            log.warning(
                "llama-cpp warmup disabled after %d failed attempts", self._warmup_attempts
            )
            return True
        log.info("Running multi-token CUDA warmup for llama-cpp before marking model ready")
        warmup_body = {
            "model": self.cfg.served_model_name or self.cfg.model or "default",
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Warmup prompt for multi-token CUDA and MTP kernel compilation: "
                        "summarize this short sequence of numbers one two three four five "
                        "six seven eight nine ten eleven twelve in four words."
                    ),
                }
            ],
            "max_tokens": 4,
            "stream": False,
            "cache_prompt": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        failure = ""
        self._warming_up = True
        try:
            try:
                response = await asyncio.wait_for(
                    self.client().post("/v1/chat/completions", json=warmup_body),
                    WARMUP_TIMEOUT_S,
                )
            except Exception as exc:
                # `asyncio.TimeoutError` from `wait_for`, connect errors, etc.
                # Diagnostics only: never log a prompt or a response body here.
                failure = type(exc).__name__
            else:
                if response.status_code != 200:
                    failure = f"HTTP {response.status_code}"
        finally:
            self._warming_up = False
        if failure:
            self._warmup_attempts += 1
            self._warmup_error = failure
            log.warning("llama-cpp multi-token warmup failed (%s)", failure)
            return False
        self._warmup_done = True
        self._warmup_error = ""
        log.info("llama-cpp multi-token warmup completed")
        return True

    async def poll_readiness(self) -> bool:
        path = "/v1/audio/voices" if self.cfg.runtime == "tts" else "/v1/models"
        try:
            response = await self.client().get(path)
            ready = response.status_code == 200
        except Exception as exc:
            # Diagnostics only: never log a prompt or a response body here.
            log.warning("vLLM readiness poll failed: %s", exc)
            ready = False
        if ready and not self._model_ready:
            if not await self._warmup_llama_cpp():
                ready = False
            else:
                self._model_ready = True
                self._idle_since = time.monotonic()
                log.info("Model ready")
        if not ready:
            if self._model_ready:
                self._model_ready = False
                log.warning("Model readiness lost")
            if not self._vllm_down:
                alive, reason = self._check_runtime_alive()
                if not alive:
                    log.error("%s", reason)
                    await self.mark_failed(reason)
        return ready

    async def readiness_loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.poll_readiness()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=READINESS_POLL_S)

    async def reaper_loop(self, stop: asyncio.Event) -> None:
        """Cancel jobs that exceed `max_job_min`."""
        while not stop.is_set():
            await asyncio.sleep(REAPER_INTERVAL_S)
            limit = self.cfg.max_job_min * 60
            for job in list(self.jobs.values()):
                elapsed = time.monotonic() - job.started
                if job.cancel_requested_at is None and elapsed > limit:
                    log.warning("Job %s exceeded %.0fs; cancelling", job.id, limit)
                    job.cancel_requested_at = time.monotonic()
                    if job.task is not None:
                        job.task.cancel()
                elif (
                    job.cancel_requested_at is not None
                    and time.monotonic() - job.cancel_requested_at > CANCEL_GRACE_S
                ):
                    # If the job does not stop, treat it as a failure and stop
                    # vLLM to avoid leaving the VM consuming resources.
                    log.error("Job %s did not stop after cancellation", job.id)
                    await self.mark_failed("Stuck job did not stop after cancellation")

    async def watchdog_guard_loop(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            if self.watchdog_stale:
                log.error("Watchdog heartbeat lost; stopping vLLM")
                await self.mark_failed("Watchdog heartbeat lost")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=READINESS_POLL_S)

    async def mark_failed(self, reason: str) -> None:
        if self._vllm_down:
            return
        self._vllm_down = True
        self._shutdown_reason = reason
        await self.shutdown_vllm_process()
        self._schedule_unassign_fallback(reason)

    def _schedule_unassign_fallback(self, reason: str) -> None:
        """Start one deallocation task if the watchdog has not done its job."""
        if self._unassign_task is not None and not self._unassign_task.done():
            return
        self._unassign_task = asyncio.create_task(
            self._unassign_fallback(reason), name="unassign-fallback"
        )

    async def _unassign_fallback(self, reason: str) -> None:
        """Deallocate from inside the VM after the watchdog's grace period.

        This uses the same `google.colab.runtime` module as the watchdog cell.
        It never runs while a job is active: shutdown/refusal blocks new jobs,
        and the reaper stops stuck ones before this deadline.
        """
        try:
            await asyncio.sleep(UNASSIGN_FALLBACK_DELAY_S)
            deadline = time.monotonic() + self.cfg.max_job_min * 60 + CANCEL_GRACE_S
            while self.active_jobs:
                if time.monotonic() >= deadline:
                    log.error("Not deallocating: %d job(s) still active", self.active_jobs)
                    return
                await asyncio.sleep(UNASSIGN_FALLBACK_CHECK_S)
            if not (self._shutting_down or self._vllm_down):
                return
            log.warning("Watchdog did not deallocate the VM; gateway fallback: %s", reason)
            callback = self.unassign_runtime or _unassign_runtime
            await callback()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Gateway unassign fallback failed")

    async def shutdown_vllm_process(self) -> None:
        if self.shutdown_vllm is not None:
            await self.shutdown_vllm()
            return
        await asyncio.to_thread(_signal_vllm, self.cfg.vllm_pid_file)

    # -- endpoints -------------------------------------------------------
    def status_payload(self) -> dict[str, Any]:
        # Sem `nonce`: o payload de status vai para o proxy, para `byom status`
        # e (potencialmente) para log. A identidade é provada pelo header da
        # requisição, nunca pela resposta.
        return {
            "runtime": self.cfg.runtime,
            "model_ready": self._model_ready,
            "idle_s": round(self.idle_s, 3),
            "idle_timeout_min": self.cfg.idle_timeout_min,
            "active_jobs": self.active_jobs,
            "watchdog_silence_s": round(self.watchdog_silence_s, 3),
            "watchdog_seen": self._watchdog_seen,
            "shutting_down": self._shutting_down,
            "shutdown_reason": self._shutdown_reason,
            "vllm_down": self._vllm_down,
            "warming_up": self._warming_up,
            "warmup_error": self._warmup_error or None,
        }


def _signal_vllm(pid_file: str) -> None:
    """Stop vLLM using the PID written by `run_vllm.sh`."""
    try:
        pid = int(Path(pid_file).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        log.error("Could not read vLLM PID from %s", pid_file)
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError as exc:  # pragma: no cover - environment-dependent
        log.error("Failed to stop vLLM: %s", exc)


async def _unassign_runtime() -> bool:
    """Deallocate the VM from inside the worker, via the kernel runtime API.

    Same module as `worker/watchdog.py`; imported lazily because it only exists
    in the Colab kernel environment.
    """
    try:
        from google.colab import runtime  # type: ignore[import-not-found]
    except ImportError as exc:
        log.error("google.colab.runtime is unavailable; VM not deallocated: %s", exc)
        return False
    try:
        await asyncio.to_thread(runtime.unassign)
    except Exception as exc:  # pragma: no cover - runtime-dependent
        log.error("runtime.unassign() failed: %s", exc)
        return False
    log.warning("Gateway fallback deallocated the runtime")
    return True


def _json_object(body: bytes) -> dict[str, Any] | None:
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _inject_reasoning_effort(body: bytes, effort: str | None) -> bytes:
    """Add the model's documented `reasoning_effort` only when absent.

    `effort=None` means the model's documentation does not define the field
    (Gemma 4): nothing is injected and Gemma's `enable_thinking` is untouched.

    Qwen4's Jinja template raises HTTP 500 on conflicting thinking settings:
    - `enable_thinking=false` with `reasoning_effort != 'off'` (so do not
      inject a non-off default when the client explicitly disabled thinking);
    - `reasoning_effort='off'` with `enable_thinking=true` (llama-server's
      default when omitted, so pair `reasoning_effort='off'` with
      `enable_thinking=False` unless the client already specified it).
    """
    payload = _json_object(body)
    if payload is None:
        return body
    kwargs = payload.get("chat_template_kwargs")
    if "chat_template_kwargs" in payload and not isinstance(kwargs, dict):
        # Preserve the client's value: silently replacing it discards intent.
        log.warning("Preserving non-object chat_template_kwargs from client")
        return body
    if _thinking_disabled_by_client(payload):
        return body
    changed = False
    if kwargs is None:
        if effort is None:
            return body
        kwargs = {}
        payload["chat_template_kwargs"] = kwargs
    if effort is not None and "reasoning_effort" not in kwargs:
        kwargs["reasoning_effort"] = effort
        changed = True
    if (
        isinstance(kwargs.get("reasoning_effort"), str)
        and kwargs["reasoning_effort"].strip().lower() == "off"
        and "enable_thinking" not in kwargs
    ):
        kwargs["enable_thinking"] = False
        changed = True
    return json.dumps(payload).encode() if changed else body


def _thinking_disabled_by_client(payload: dict[str, Any]) -> bool:
    kwargs = payload.get("chat_template_kwargs")
    if not isinstance(kwargs, dict):
        return False
    value = kwargs.get("enable_thinking")
    if isinstance(value, bool):
        return value is False
    return isinstance(value, str) and value.strip().lower() == "false"


def _strip_thought_blocks(text: str, policy: dict[str, Any]) -> str:
    pattern = re.compile(
        re.escape(str(policy["thought_open"]))
        + r".*?"
        + re.escape(str(policy["thought_close"])),
        re.DOTALL,
    )
    return pattern.sub("", text).strip()


def _apply_thinking_policy(body: bytes, policy: dict[str, Any] | None) -> bytes:
    """Gemma 4: `<|think|>` in system; no thought blocks in assistant history.

    Driven by the explicit catalog key, never by comparing a model-name string.
    A client that already placed the token or cleaned the history keeps its
    payload; `enable_thinking: false` disables both transformations.
    """
    if not policy or not policy.get("strip_history_thought", True):
        return body
    payload = _json_object(body)
    if payload is None or _thinking_disabled_by_client(payload):
        return body
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return body
    token = str(policy["system_token"])
    changed = False

    system = next(
        (m for m in messages if isinstance(m, dict) and m.get("role") == "system"), None
    )
    if system is None:
        messages.insert(0, {"role": "system", "content": token})
        changed = True
    else:
        content = system.get("content")
        if isinstance(content, str):
            if not content.lstrip().startswith(token):
                system["content"] = token + content
                changed = True
        elif isinstance(content, list):
            for part in content:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                ):
                    if not part["text"].lstrip().startswith(token):
                        part["text"] = token + part["text"]
                        changed = True
                    break
            else:
                content.insert(0, {"type": "text", "text": token})
                changed = True

    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, str):
            cleaned = _strip_thought_blocks(content, policy)
            if cleaned != content:
                message["content"] = cleaned
                changed = True
        elif isinstance(content, list):
            for part in content:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                ):
                    cleaned = _strip_thought_blocks(part["text"], policy)
                    if cleaned != part["text"]:
                        part["text"] = cleaned
                        changed = True
    return json.dumps(payload).encode() if changed else body


def _inject_image_defaults(
    body: bytes, defaults: dict[str, int | float | str | list[float]] | None
) -> bytes:
    """Map Unsloth's `steps`/`guidance` to sd-server's documented schema.

    sd-server documents `sd_cpp_extra_args` embedded in `prompt`; its native
    fields are `sample_params.sample_steps` and `sample_params.guidance.txt_cfg`.
    Top-level `guidance` is NOT a documented sd-server field. The Turbo
    checkpoint adds `sample_params.sample_method` and `custom_sigmas`.
    """
    if not defaults:
        return body
    payload = _json_object(body)
    if payload is None:
        return body
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or f"<{SD_EXTRA_TAG}>" in prompt:
        return body
    steps = payload.pop("steps", defaults["steps"])
    guidance = payload.pop("guidance", defaults["guidance"])
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 1000:
        log.warning("Preserving image request with invalid client steps=%r", steps)
        return body
    if (
        isinstance(guidance, bool)
        or not isinstance(guidance, (int, float))
        or not 0 < guidance <= 1000
    ):
        log.warning("Preserving image request with invalid client guidance=%r", guidance)
        return body
    sample_params: dict[str, Any] = {
        "sample_steps": steps,
        "guidance": {"txt_cfg": guidance},
    }
    sample_method = defaults.get("sample_method")
    if sample_method is not None:
        sample_params["sample_method"] = sample_method
    custom_sigmas = defaults.get("custom_sigmas")
    if custom_sigmas is not None:
        sample_params["custom_sigmas"] = list(custom_sigmas)
    block = json.dumps({"sample_params": sample_params}, separators=(",", ":"))
    payload["prompt"] = f"{prompt} <{SD_EXTRA_TAG}>{block}</{SD_EXTRA_TAG}>"
    return json.dumps(payload).encode()


def _is_loopback(request: Request) -> bool:
    """Only processes inside the VM may call the internal control endpoints."""
    host = request.client.host if request.client is not None else ""
    return host in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}


#: Header com o nonce da sessão. O forward do byom é
#: `ssh -L 127.0.0.1:<porta>:127.0.0.1:<porta>`, então **todo** cliente do
#: túnel aparece como loopback: `_is_loopback` não prova identidade.
NONCE_HEADER = "X-BYOM-Nonce"


def _nonce_ok(request: Request, expected: str) -> bool:
    supplied = request.headers.get(NONCE_HEADER)
    if not supplied:
        return False
    return hmac.compare_digest(supplied, expected)


def _forbidden(message: str) -> JSONResponse:
    # Nunca devolva o nonce esperado nem parte dele.
    return JSONResponse(status_code=403, content={"error": {"message": message}})


def _guard(request: Request, cfg: GatewayConfig) -> JSONResponse | None:
    """Recusa quem não é loopback ou não apresenta o nonce da sessão."""
    if not _is_loopback(request):
        return _forbidden("Internal endpoints are loopback-only")
    if not _nonce_ok(request, cfg.nonce):
        return _forbidden("Internal endpoints require the session nonce")
    return None


def create_app(
    cfg: GatewayConfig,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    shutdown_vllm: Callable[[], Awaitable[None]] | None = None,
) -> FastAPI:
    """Build the gateway app. `transport` and `shutdown_vllm` are injectable."""
    gateway = Gateway(cfg, transport=transport, shutdown_vllm=shutdown_vllm)
    stop = asyncio.Event()

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [
            asyncio.create_task(gateway.readiness_loop(stop), name="readiness"),
            asyncio.create_task(gateway.reaper_loop(stop), name="reaper"),
            asyncio.create_task(gateway.watchdog_guard_loop(stop), name="watchdog-guard"),
        ]
        try:
            yield
        finally:
            stop.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await gateway.aclose()

    app = FastAPI(lifespan=lifespan)
    app.state.gateway = gateway

    @app.get("/health")
    async def health(request: Request) -> Any:
        """Does not count as activity and does not register a watchdog heartbeat."""
        denied = _guard(request, cfg)
        if denied is not None:
            return denied
        payload = gateway.status_payload()
        payload.pop("watchdog_seen", None)
        return payload

    @app.get("/internal/state")
    async def internal_state(request: Request) -> Any:
        """Called by the watchdog; each call refreshes the heartbeat."""
        denied = _guard(request, cfg)
        if denied is not None:
            return denied
        gateway.register_watchdog_poll()
        return gateway.status_payload()

    @app.post("/internal/begin-shutdown")
    async def begin_shutdown(request: Request) -> Any:
        denied = _guard(request, cfg)
        if denied is not None:
            return denied
        accepted, reason = await gateway.try_begin_shutdown()
        return {"accepted": accepted, "reason": reason}

    @app.get("/v1/models")
    async def models(request: Request) -> Any:
        reason = gateway.refuse_reason()
        if reason is not None:
            return JSONResponse(status_code=503, content={"error": {"message": reason}})
        if cfg.runtime == "tts":
            # O vLLM-Omni não publica /v1/models; o gateway anuncia o único
            # checkpoint carregado para o frontend e para o /v1/models do proxy.
            return {
                "object": "list",
                "data": [
                    {
                        "id": cfg.served_model_name,
                        "object": "model",
                        "created": 0,
                        "owned_by": "byom",
                    }
                ],
            }
        return await _forward_simple(gateway, request, "/v1/models")

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Any:
        if cfg.runtime in ("image", "tts"):
            endpoint = (
                "/v1/images/generations" if cfg.runtime == "image" else "/v1/audio/speech"
            )
            kind = "Image" if cfg.runtime == "image" else "TTS"
            return JSONResponse(
                status_code=501,
                content={
                    "error": {
                        "message": f"{kind} model. Use POST {endpoint}; "
                        "there is no /v1/chat/completions for this runtime."
                    }
                },
            )
        reason = gateway.refuse_reason()
        if reason is not None:
            return JSONResponse(status_code=503, content={"error": {"message": reason}})

        body = await request.body()
        body = _apply_thinking_policy(body, cfg.thinking_policy)
        body = _inject_reasoning_effort(body, cfg.reasoning_effort)

        job = await gateway.begin_job()
        if job is None:
            return JSONResponse(
                status_code=503,
                content={"error": {"message": gateway.refuse_reason() or "Request rejected"}},
            )
        task = asyncio.current_task()
        if task is not None:
            await gateway.attach_task(job, task)
        return await _forward_stream(gateway, "/v1/chat/completions", body, job)

    @app.post("/v1/images/generations")
    async def images_generations(request: Request) -> Any:
        """Qwen-Image-2.1: geração de imagem, não conclusão de chat."""
        if cfg.runtime != "image":
            return JSONResponse(
                status_code=501,
                content={"error": {"message": "Image generation is unavailable in this runtime."}},
            )
        return await _forward_image(gateway, request, "/v1/images/generations")

    @app.post("/v1/images/edits")
    async def images_edits(request: Request) -> Any:
        if cfg.runtime != "image":
            return JSONResponse(
                status_code=501,
                content={"error": {"message": "Image editing is unavailable in this runtime."}},
            )
        if not (cfg.image_roles or {}).get("vision"):
            return JSONResponse(
                status_code=501,
                content={
                    "error": {
                        "message": (
                            "Image editing needs the `vision` role: this profile does not "
                            "declare `[worker.image_roles].vision`, so sd-server runs "
                            "without --llm_vision. Add it to the profile to enable "
                            "/v1/images/edits; generation is unaffected."
                        )
                    }
                },
            )
        return await _forward_image(gateway, request, "/v1/images/edits")

    @app.post("/v1/audio/speech")
    async def audio_speech(request: Request) -> Any:
        """Qwen3-TTS via vLLM-Omni: fala, não conclusão de chat."""
        if cfg.runtime != "tts":
            return JSONResponse(
                status_code=501,
                content={"error": {"message": "Speech generation is unavailable in this runtime."}},
            )
        reason = gateway.refuse_reason()
        if reason is not None:
            return JSONResponse(status_code=503, content={"error": {"message": reason}})
        body = await request.body()
        job = await gateway.begin_job()
        if job is None:
            return JSONResponse(
                status_code=503,
                content={"error": {"message": gateway.refuse_reason() or "Request rejected"}},
            )
        task = asyncio.current_task()
        if task is not None:
            await gateway.attach_task(job, task)
        return await _forward_stream(gateway, "/v1/audio/speech", body, job)

    @app.get("/v1/audio/voices")
    async def audio_voices(request: Request) -> Any:
        if cfg.runtime != "tts":
            return JSONResponse(
                status_code=501,
                content={"error": {"message": "Voice listing is unavailable in this runtime."}},
            )
        return await _forward_simple(gateway, request, "/v1/audio/voices")

    return app


async def _forward_image(gateway: Gateway, request: Request, path: str) -> Any:
    """Encaminhe a chamada de imagem contando o tempo como trabalho ativo."""
    reason = gateway.refuse_reason()
    if reason is not None:
        return JSONResponse(status_code=503, content={"error": {"message": reason}})
    job = await gateway.begin_job()
    if job is None:
        return JSONResponse(status_code=503, content={"error": {"message": "Request rejected"}})
    body = await request.body()
    if path == "/v1/images/generations":
        body = _inject_image_defaults(body, gateway.cfg.generation_defaults)
    try:
        response = await gateway.client().post(
            path,
            content=body,
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )
    except httpx.HTTPError as exc:
        await gateway.end_job(job)
        return JSONResponse(status_code=503, content={"error": {"message": str(exc)}})
    await gateway.end_job(job)
    return JSONResponse(status_code=response.status_code, content=_safe_json(response))


async def _forward_simple(gateway: Gateway, request: Request, path: str) -> Any:
    try:
        response = await gateway.client().request(
            request.method,
            path,
            content=await request.body(),
            headers={"content-type": request.headers.get("content-type", "application/json")},
        )
    except httpx.HTTPError as exc:
        return JSONResponse(status_code=503, content={"error": {"message": str(exc)}})
    return JSONResponse(status_code=response.status_code, content=_safe_json(response))


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"error": {"message": response.text[:2000]}}


class _ReasoningStreamBridge:
    """Fold `delta.reasoning_content` into `<think>...</think>` inside `delta.content`.

    OpenAI chat clients like `llm` only display `delta.content`, leaving the
    user staring at a blank terminal while reasoning models stream hundreds of
    `delta.reasoning_content` tokens.
    """

    def __init__(self) -> None:
        self._buf = bytearray()
        self._in_reasoning = False

    def feed(self, chunk: bytes) -> bytes:
        self._buf.extend(chunk)
        out = bytearray()
        while True:
            nl = self._buf.find(b"\n")
            if nl < 0:
                break
            line = bytes(self._buf[: nl + 1])
            del self._buf[: nl + 1]
            out.extend(self._transform_line(line))
        return bytes(out)

    def flush(self) -> bytes:
        if not self._buf:
            return b""
        tail = bytes(self._buf)
        self._buf.clear()
        return self._transform_line(tail)

    def _transform_line(self, line: bytes) -> bytes:
        if not line.startswith(b"data:"):
            return line
        if not self._in_reasoning and b"reasoning_content" not in line:
            return line
        ending = b"\r\n" if line.endswith(b"\r\n") else b"\n" if line.endswith(b"\n") else b""
        raw_body = line[5 : len(line) - len(ending)].strip()
        if not raw_body or raw_body == b"[DONE]":
            return line
        try:
            payload = json.loads(raw_body)
        except (ValueError, UnicodeDecodeError):
            return line
        if not isinstance(payload, dict):
            return line
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return line
        choice = choices[0]
        if not isinstance(choice, dict):
            return line
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            return line

        rc = delta.pop("reasoning_content", None)
        content = delta.get("content")
        finished = choice.get("finish_reason") is not None
        modified = False

        if isinstance(rc, str) and rc:
            # O raciocínio entra SEMPRE no `content`. Quando o MESMO delta já traz
            # a resposta, o bloco é fechado antes dela; antes, esse caso caía fora
            # dos dois ramos e o pensamento sumia (ou vazava cru como
            # `reasoning_content`, que o cliente `llm` não exibe).
            prefix = "<think>\n" if not self._in_reasoning else ""
            if isinstance(content, str) and content:
                self._in_reasoning = False
                delta["content"] = f"{prefix}{rc}\n</think>\n\n{content}"
            else:
                self._in_reasoning = not finished
                suffix = "\n</think>" if finished else ""
                delta["content"] = f"{prefix}{rc}{suffix}"
            modified = True
        elif self._in_reasoning:
            if isinstance(content, str) and content:
                self._in_reasoning = False
                delta["content"] = f"\n</think>\n\n{content}"
                modified = True
            elif finished:
                self._in_reasoning = False
                delta["content"] = "\n</think>"
                modified = True

        if not modified:
            return line
        return b"data: " + json.dumps(payload, separators=(",", ":")).encode("utf-8") + ending


async def _forward_stream(gateway: Gateway, path: str, body: bytes, job: Job) -> Any:
    """Forward the vLLM response event by event, without buffering.

    The job only ends when the stream ends. Ending it when the handler
    returns would mark the worker idle during generation, because Starlette
    only iterates the body after the handler returns the response.
    """
    client = gateway.client()
    request = client.build_request(
        "POST",
        path,
        content=body,
        headers={"content-type": "application/json"},
    )
    try:
        response = await client.send(request, stream=True)
    except httpx.HTTPError as exc:
        await gateway.end_job(job)
        return JSONResponse(status_code=503, content={"error": {"message": str(exc)}})

    if response.status_code != 200:
        payload = await response.aread()
        await response.aclose()
        await gateway.end_job(job)
        try:
            content = json.loads(payload)
        except ValueError:
            content = {"error": {"message": payload.decode(errors="replace")[:2000]}}
        return JSONResponse(status_code=response.status_code, content=content)

    media_type = response.headers.get("content-type", "text/event-stream")
    bridge = _ReasoningStreamBridge() if path == "/v1/chat/completions" else None

    async def stream() -> AsyncIterator[bytes]:
        # Closing the stream on any exit (end, error, or cancellation from
        # client disconnect) aborts the request on vLLM and ends the job,
        # returning the worker to the idle clock.
        try:
            async for chunk in response.aiter_raw():
                if bridge is not None:
                    out = bridge.feed(chunk)
                    if out:
                        yield out
                else:
                    yield chunk
            if bridge is not None:
                tail = bridge.flush()
                if tail:
                    yield tail
        finally:
            await response.aclose()
            await gateway.end_job(job)

    return StreamingResponse(stream(), status_code=response.status_code, media_type=media_type)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    session_file = os.environ.get("BYOM_SESSION_FILE", DEFAULT_SESSION_FILE)
    cfg = GatewayConfig.load(session_file)
    app = create_app(cfg)
    uvicorn.run(app, host="127.0.0.1", port=cfg.gateway_port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
