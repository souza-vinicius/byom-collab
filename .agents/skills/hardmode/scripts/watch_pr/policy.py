"""Máquina de estados determinística de classificação, polling e fila de PRs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal, Sequence

from .github import WatcherQueryError, resolve_checks, resolve_review_threads
from .models import (
    Check,
    CiState,
    GitHubMergeAssessment,
    GitHubReader,
    MergeBlocker,
    MergedPr,
    MergeGateReason,
    MergeStateStatus,
    PollingOptions,
    PrContext,
    PrSnapshot,
    PullRequestFacts,
    QueryFailure,
    ReadyGate,
    ReadyPr,
    ReadyProof,
    RollupState,
    WatchClock,
    WatchMode,
    non_empty,
    to_wire_dict,
)

AUTOMATION_TOKENS = (
    "review automation",
    "security review",
    "pr review",
    "code review bot",
    "coderabbit",
    "copilot",
)


def assess_github_merge(
    merge_state_status: MergeStateStatus,
    head_rollup_state: RollupState,
) -> GitHubMergeAssessment:
    if merge_state_status == "BLOCKED":
        if head_rollup_state in ("ERROR", "FAILURE"):
            return GitHubMergeAssessment(
                kind="refused",
                merge_state_status=merge_state_status,
                head_rollup_state=head_rollup_state,
            )
        return GitHubMergeAssessment(
            kind="allowed",
            basis="rollup",
            merge_state_status=merge_state_status,
            head_rollup_state=head_rollup_state,
        )
    return GitHubMergeAssessment(
        kind="allowed",
        basis="merge-state",
        merge_state_status=merge_state_status,
        head_rollup_state=head_rollup_state,
    )


def _merge_assessment(
    reader: GitHubReader,
    facts: PullRequestFacts,
) -> tuple[bool, GitHubMergeAssessment]:
    commits = reader.commit_rollups(facts.context)
    head_rollup_state: RollupState = None
    if facts.head_ref_oid is not None:
        for commit in commits:
            if commit.oid == facts.head_ref_oid:
                head_rollup_state = commit.state
                break
    had_prev = any(
        commit.oid != facts.head_ref_oid and commit.state == "SUCCESS"
        for commit in commits
    )
    return had_prev, assess_github_merge(facts.merge_state_status, head_rollup_state)


def read_snapshot(
    reader: GitHubReader,
    context: PrContext,
    pending_history: Literal["include", "omit"],
    allow_draft: bool,
) -> PrSnapshot:
    facts = reader.pull_request(context)
    if facts.state == "MERGED" or facts.merged_at is not None:
        return PrSnapshot(kind="merged", context=context, facts=facts)
    if facts.state == "CLOSED":
        return PrSnapshot(kind="closed", context=context, facts=facts)

    threads = resolve_review_threads(reader, context)
    check_read = resolve_checks(reader, context)
    failed = tuple(c for c in check_read.checks if c.kind == "failed")
    pending = tuple(c for c in check_read.checks if c.kind == "pending")

    if not failed and pending and pending_history == "omit":
        ci = CiState(
            kind="ci-pending",
            source=check_read.source,
            all=check_read.checks,
            had_previous_passing_ci=False,
            pending=pending,
        )
    else:
        had_prev, github = _merge_assessment(reader, facts)
        if failed:
            ci = CiState(
                kind="ci-failing",
                source=check_read.source,
                all=check_read.checks,
                had_previous_passing_ci=had_prev,
                failed=failed,
                pending=pending,
                github=github,
            )
        elif github.kind == "refused":
            ci = CiState(
                kind="ci-github-rejected",
                source=check_read.source,
                all=check_read.checks,
                had_previous_passing_ci=had_prev,
                pending=pending,
                github=github,
            )
        elif pending:
            ci = CiState(
                kind="ci-pending",
                source=check_read.source,
                all=check_read.checks,
                had_previous_passing_ci=had_prev,
                pending=pending,
            )
        else:
            ci = CiState(
                kind="ci-clean",
                source=check_read.source,
                all=check_read.checks,
                had_previous_passing_ci=had_prev,
                github=github,
            )

    automation_running = any(
        c.kind == "pending" and any(tok in c.name.lower() for tok in AUTOMATION_TOKENS)
        for c in check_read.checks
    )
    return PrSnapshot(
        kind="open",
        context=context,
        facts=facts,
        threads=threads,
        ci=ci,
        review_automation_running=automation_running,
    )


def _conflict_blocker(row: PrSnapshot) -> MergeBlocker | None:
    if row.kind == "open" and (
        row.facts.mergeable == "CONFLICTING"
        or row.facts.merge_state_status in ("DIRTY", "CONFLICTING")
    ):
        return MergeBlocker(kind="merge-conflicts", pr=row.context, facts=row.facts)
    return None


def _thread_blocker(row: PrSnapshot) -> MergeBlocker | None:
    if row.kind != "open" or not row.threads:
        return None
    return MergeBlocker(kind="review-threads", pr=row.context, threads=row.threads)


def _ci_blocker(row: PrSnapshot) -> MergeBlocker | None:
    if row.kind == "open" and row.ci is not None and row.ci.kind in ("ci-failing", "ci-github-rejected"):
        return MergeBlocker(kind="failing-checks", pr=row.context, ci=row.ci)
    return None


def _gate_reason(row: PrSnapshot, allow_draft: bool) -> MergeGateReason | None:
    if row.kind == "merged":
        return None
    if row.kind == "closed":
        return "closed-without-merge"
    if row.facts.is_draft and not allow_draft:
        return "draft-pr"
    if row.facts.review_decision == "CHANGES_REQUESTED":
        return "changes-requested"
    return None


def _gate_blocker(row: PrSnapshot, allow_draft: bool) -> MergeBlocker | None:
    reason = _gate_reason(row, allow_draft)
    if reason is None:
        return None
    if reason == "draft-pr" and row.kind == "open" and row.ci is not None and row.ci.kind == "ci-pending":
        return None
    return MergeBlocker(kind="merge-gate", pr=row.context, reason=reason)


def _ready_contribution(row: PrSnapshot, allow_draft: bool) -> ReadyPr | MergedPr | None:
    if row.kind == "merged":
        return MergedPr(context=row.context, merged_at=row.facts.merged_at)
    if (
        row.kind != "open"
        or row.ci is None
        or row.ci.kind != "ci-clean"
        or len(row.threads) != 0
        or _conflict_blocker(row) is not None
        or _gate_reason(row, allow_draft) is not None
    ):
        return None
    if row.facts.review_decision == "CHANGES_REQUESTED":
        return None
    return ReadyPr(
        context=row.context,
        proof=ReadyProof(
            mergeability="clear",
            threads=(),
            ci=row.ci,
            gate=ReadyGate(
                state="OPEN",
                review_decision=row.facts.review_decision,
                draft="draft-allowed" if row.facts.is_draft else "not-draft",
            ),
        ),
    )


@dataclass(frozen=True)
class PrDecision:
    kind: Literal["blocker", "waiting", "ready", "merged"]
    blocker: MergeBlocker | None = None
    frontier: PrContext | None = None
    pending: tuple[Check, ...] = ()
    pr: ReadyPr | MergedPr | None = None


@dataclass(frozen=True)
class StackDecision:
    kind: Literal["blocker", "waiting", "clear"]
    blocker: MergeBlocker | None = None
    frontier: PrContext | None = None
    pending: tuple[Check, ...] = ()
    prs: tuple[ReadyPr | MergedPr, ...] = ()


def classify_pr(row: PrSnapshot, allow_draft: bool = False) -> PrDecision:
    for blocker in (
        _conflict_blocker(row),
        _thread_blocker(row),
        _ci_blocker(row),
        _gate_blocker(row, allow_draft),
    ):
        if blocker is not None:
            return PrDecision(kind="blocker", blocker=blocker)
    if row.kind == "open" and row.ci is not None and row.ci.kind == "ci-pending":
        return PrDecision(kind="waiting", frontier=row.context, pending=row.ci.pending)
    ready = _ready_contribution(row, allow_draft)
    if ready is None:
        raise ValueError("snapshot não possui decisão classificável")
    return PrDecision(kind="merged" if isinstance(ready, MergedPr) else "ready", pr=ready)


def select_tier_major_stack_decision(
    rows: Sequence[PrSnapshot],
    allow_draft: bool = False,
) -> StackDecision:
    for tier in (_conflict_blocker, _thread_blocker, _ci_blocker):
        for row in rows:
            blocker = tier(row)
            if blocker is not None:
                return StackDecision(kind="blocker", blocker=blocker)
    for row in rows:
        blocker = _gate_blocker(row, allow_draft)
        if blocker is not None:
            return StackDecision(kind="blocker", blocker=blocker)
    for row in rows:
        if row.kind == "open" and row.ci is not None and row.ci.kind == "ci-pending":
            return StackDecision(kind="waiting", frontier=row.context, pending=row.ci.pending)
    prs = tuple(r for r in (_ready_contribution(row, allow_draft) for row in rows) if r is not None)
    if not prs or len(prs) != len(rows):
        raise ValueError("pilha não possui decisão classificável")
    return StackDecision(kind="clear", prs=prs)


def query_backoff_seconds(interval: float, failures: int) -> float:
    return min(max(interval, 60.0) * (2 ** (failures - 1)), 300.0)


class VerdictFactory:
    """Emissor sequencial de envelopes de veredito."""

    def __init__(self, clock: WatchClock, mode: WatchMode) -> None:
        self._clock = clock
        self._mode = mode
        self._sequence = 0

    def stamp(self, payload: dict[str, Any], mode: WatchMode | None = None) -> dict[str, Any]:
        self._sequence += 1
        envelope: dict[str, Any] = {
            "schemaVersion": 1,
            "sequence": self._sequence,
            "observedAt": self._clock.observed_at(),
            "mode": mode or self._mode,
        }
        envelope.update(to_wire_dict(payload))
        return envelope


def blocker_verdict(factory: VerdictFactory, blocker: MergeBlocker) -> dict[str, Any]:
    codes = {
        "merge-conflicts": 2,
        "review-threads": 3,
        "failing-checks": 4,
        "merge-gate": 6,
    }
    if blocker.kind not in codes:
        raise ValueError(f"bloqueador inesperado: {blocker.kind}")
    return factory.stamp(
        {
            "kind": "BLOCKER",
            "terminal": True,
            "exitCode": codes[blocker.kind],
            "blocker": blocker,
        }
    )


def status_query_verdict(
    factory: VerdictFactory,
    failures: int,
    failure: QueryFailure,
) -> dict[str, Any]:
    return factory.stamp(
        {
            "kind": "BLOCKER",
            "terminal": True,
            "exitCode": 7,
            "blocker": MergeBlocker(kind="status-query", failures=failures, failure=failure),
        }
    )


@dataclass(frozen=True)
class RunDependencies:
    reader: GitHubReader
    clock: WatchClock
    emit: Callable[[dict[str, Any]], None]


def _deadline_passed(started: float, options: PollingOptions, now: float) -> bool:
    return options.timeout > 0 and (now - started) >= options.timeout


@dataclass(frozen=True)
class _StepResult:
    kind: Literal["terminal", "sleep", "continue"]
    verdict: dict[str, Any] | None = None
    seconds: float = 0.0
    on_deadline: Callable[[], dict[str, Any]] | None = None


def _poll_until_terminal(
    dependencies: RunDependencies,
    options: PollingOptions,
    factory: VerdictFactory,
    step: Callable[[], _StepResult],
) -> dict[str, Any]:
    failures = 0
    started = dependencies.clock.now()

    def sleep_bounded(seconds: float) -> None:
        if options.timeout > 0:
            remaining = max(0.0, options.timeout - (dependencies.clock.now() - started))
            dependencies.clock.sleep(min(seconds, remaining))
        else:
            dependencies.clock.sleep(seconds)

    while True:
        try:
            result = step()
            failures = 0
        except WatcherQueryError as err:
            failures += 1
            if not err.failure.retryable or failures >= options.max_query_errors:
                return status_query_verdict(factory, failures, err.failure)
            retry_in = query_backoff_seconds(options.interval, failures)
            dependencies.emit(
                factory.stamp(
                    {
                        "kind": "RETRY",
                        "terminal": False,
                        "failure": err.failure,
                        "consecutiveFailures": failures,
                        "retryInSeconds": retry_in,
                    }
                )
            )
            if _deadline_passed(started, options, dependencies.clock.now()):
                return factory.stamp(
                    {
                        "kind": "TIMEOUT",
                        "terminal": True,
                        "exitCode": 5,
                        "reason": {"kind": "status-unavailable", "failure": err.failure},
                    }
                )
            sleep_bounded(retry_in)
            continue

        if result.kind == "terminal":
            assert result.verdict is not None
            return result.verdict
        if result.kind == "sleep":
            if result.on_deadline is not None and _deadline_passed(
                started, options, dependencies.clock.now()
            ):
                return result.on_deadline()
            sleep_bounded(result.seconds)


def run_simple(
    dependencies: RunDependencies,
    contexts: Sequence[PrContext],
    mode: WatchMode,
    status_only: bool,
    options: PollingOptions,
) -> dict[str, Any]:
    if not contexts:
        raise ValueError("contexto de observação não pode ser vazio")
    factory = VerdictFactory(dependencies.clock, mode)

    def step() -> _StepResult:
        rows = tuple(
            read_snapshot(dependencies.reader, ctx, "include", options.allow_draft)
            for ctx in contexts
        )
        if status_only:
            return _StepResult(
                kind="terminal",
                verdict=factory.stamp(
                    {
                        "kind": "STATUS",
                        "terminal": True,
                        "exitCode": 0,
                        "reason": "status-only",
                        "rows": rows,
                    }
                ),
            )
        if mode == "queued-stack":
            raise ValueError("queued-stack requer status-only no runner simples")
        if mode == "stack":
            dependencies.emit(
                factory.stamp(
                    {
                        "kind": "STATUS",
                        "terminal": False,
                        "reason": "poll",
                        "rows": rows,
                    },
                    mode=mode,
                )
            )
        if mode == "single":
            decision = classify_pr(rows[0], options.allow_draft)
            if decision.kind == "blocker":
                assert decision.blocker is not None
                return _StepResult(kind="terminal", verdict=blocker_verdict(factory, decision.blocker))
            if decision.kind in ("ready", "merged"):
                assert decision.pr is not None
                return _StepResult(
                    kind="terminal",
                    verdict=factory.stamp(
                        {
                            "kind": "READY",
                            "terminal": True,
                            "exitCode": 0,
                            "scope": {"kind": "single", "pr": decision.pr},
                        },
                        mode=mode,
                    ),
                )
            assert decision.frontier is not None
            pending = decision.pending
            frontier = decision.frontier
        else:
            stack_decision = select_tier_major_stack_decision(rows, options.allow_draft)
            if stack_decision.kind == "blocker":
                assert stack_decision.blocker is not None
                return _StepResult(
                    kind="terminal", verdict=blocker_verdict(factory, stack_decision.blocker)
                )
            if stack_decision.kind == "clear":
                return _StepResult(
                    kind="terminal",
                    verdict=factory.stamp(
                        {
                            "kind": "READY",
                            "terminal": True,
                            "exitCode": 0,
                            "scope": {"kind": "stack", "prs": stack_decision.prs},
                        },
                        mode=mode,
                    ),
                )
            assert stack_decision.frontier is not None
            pending = stack_decision.pending
            frontier = stack_decision.frontier

        dependencies.emit(
            factory.stamp(
                {
                    "kind": "WAITING",
                    "terminal": False,
                    "frontier": frontier,
                    "reason": {"kind": "pending-checks", "pending": pending},
                }
            )
        )
        return _StepResult(
            kind="sleep",
            seconds=options.interval,
            on_deadline=lambda: factory.stamp(
                {
                    "kind": "TIMEOUT",
                    "terminal": True,
                    "exitCode": 5,
                    "reason": {"kind": "pending-checks", "pending": pending},
                }
            ),
        )

    return _poll_until_terminal(dependencies, options, factory, step)


@dataclass(frozen=True)
class QueueWork:
    kind: Literal["whole-stack-sweep", "frontier-poll"]
    remaining: tuple[PrContext, ...] = ()
    frontier: PrContext | None = None


@dataclass(frozen=True)
class QueueState:
    queue: tuple[PrContext, ...]
    snapshots: dict[int, PrSnapshot]
    work: QueueWork | None
    next_sweep_at: float
    frontier: PrContext | None
    last_wait_key: str | None
    started_at: float


def create_queue_state(queue: Sequence[PrContext], now: float) -> QueueState:
    q = tuple(queue)
    if not q:
        raise ValueError("fila não pode ser vazia")
    return QueueState(
        queue=q,
        snapshots={},
        work=QueueWork(kind="whole-stack-sweep", remaining=q),
        next_sweep_at=now,
        frontier=None,
        last_wait_key=None,
        started_at=now,
    )


def _ordered_rows(state: QueueState) -> list[PrSnapshot]:
    return [state.snapshots[c.number] for c in state.queue if c.number in state.snapshots]


def _active_rows(state: QueueState) -> list[PrSnapshot]:
    return [row for row in _ordered_rows(state) if row.kind != "merged"]


def plan_queue(state: QueueState, now: float) -> QueueState:
    if state.work is not None:
        return state
    if not state.snapshots or now >= state.next_sweep_at:
        remaining = tuple(
            c
            for c in state.queue
            if c.number not in state.snapshots or state.snapshots[c.number].kind != "merged"
        )
        if remaining:
            return QueueState(
                queue=state.queue,
                snapshots=state.snapshots,
                work=QueueWork(kind="whole-stack-sweep", remaining=remaining),
                next_sweep_at=state.next_sweep_at,
                frontier=state.frontier,
                last_wait_key=state.last_wait_key,
                started_at=state.started_at,
            )
    active = _active_rows(state)
    if not active:
        return state
    return QueueState(
        queue=state.queue,
        snapshots=state.snapshots,
        work=QueueWork(kind="frontier-poll", frontier=active[0].context),
        next_sweep_at=state.next_sweep_at,
        frontier=state.frontier,
        last_wait_key=state.last_wait_key,
        started_at=state.started_at,
    )


def apply_queue_snapshot(
    state: QueueState,
    snapshot: PrSnapshot,
    now: float,
    options: PollingOptions,
) -> tuple[QueueState, tuple[PrSnapshot, ...] | None]:
    if state.work is None:
        raise ValueError("fila sem leitura em andamento")
    snapshots = dict(state.snapshots)
    snapshots[snapshot.context.number] = snapshot

    if state.work.kind == "frontier-poll":
        return (
            QueueState(
                queue=state.queue,
                snapshots=snapshots,
                work=None,
                next_sweep_at=state.next_sweep_at,
                frontier=state.frontier,
                last_wait_key=state.last_wait_key,
                started_at=state.started_at,
            ),
            None,
        )

    head = state.work.remaining[0]
    tail = state.work.remaining[1:]
    if head.number != snapshot.context.number:
        raise ValueError("snapshot não corresponde ao topo da varredura")
    if tail:
        return (
            QueueState(
                queue=state.queue,
                snapshots=snapshots,
                work=QueueWork(kind="whole-stack-sweep", remaining=tail),
                next_sweep_at=state.next_sweep_at,
                frontier=state.frontier,
                last_wait_key=state.last_wait_key,
                started_at=state.started_at,
            ),
            None,
        )

    rows = tuple(snapshots[c.number] for c in state.queue if c.number in snapshots)
    if len(rows) != len(state.queue):
        raise ValueError("varredura concluída sem todos os snapshots")
    return (
        QueueState(
            queue=state.queue,
            snapshots=snapshots,
            work=None,
            next_sweep_at=now + options.sweep_interval,
            frontier=state.frontier,
            last_wait_key=state.last_wait_key,
            started_at=state.started_at,
        ),
        rows,
    )


@dataclass(frozen=True)
class QueueEvaluation:
    kind: Literal["complete", "blocker", "advance", "timeout", "waiting"]
    state: QueueState
    merged: Any = None
    blocker: MergeBlocker | None = None
    frontier: PrContext | None = None
    remaining: int = 0
    unmerged_count: int = 0
    reason: dict[str, Any] | None = None
    emit: bool = False


def evaluate_queue(state: QueueState, now: float, options: PollingOptions) -> QueueEvaluation:
    active = _active_rows(state)
    if not active:
        merged = tuple(
            MergedPr(context=row.context, merged_at=row.facts.merged_at)
            for row in _ordered_rows(state)
            if row.kind == "merged"
        )
        if not merged:
            raise ValueError("fila vazia não pode concluir")
        return QueueEvaluation(kind="complete", state=state, merged=merged)

    decision = select_tier_major_stack_decision(active, options.allow_draft)
    if decision.kind == "blocker":
        return QueueEvaluation(kind="blocker", state=state, blocker=decision.blocker)

    frontier = active[0].context
    if state.frontier is not None and state.frontier.number != frontier.number:
        next_state = QueueState(
            queue=state.queue,
            snapshots=state.snapshots,
            work=state.work,
            next_sweep_at=state.next_sweep_at,
            frontier=frontier,
            last_wait_key=None,
            started_at=state.started_at,
        )
        return QueueEvaluation(
            kind="advance",
            state=next_state,
            merged=state.frontier,
            frontier=frontier,
            remaining=len(active),
        )

    if _deadline_passed(state.started_at, options, now):
        next_state = QueueState(
            queue=state.queue,
            snapshots=state.snapshots,
            work=state.work,
            next_sweep_at=state.next_sweep_at,
            frontier=frontier,
            last_wait_key=state.last_wait_key,
            started_at=state.started_at,
        )
        return QueueEvaluation(
            kind="timeout",
            state=next_state,
            frontier=frontier,
            unmerged_count=len(active),
        )

    row = active[0]
    pending = row.ci.pending if (row.kind == "open" and row.ci is not None and row.ci.kind == "ci-pending") else ()
    if pending:
        reason: dict[str, Any] = {"kind": "pending-checks", "pending": pending}
        key = f"pending:{frontier.number}:{len(pending)}"
    else:
        reason = {"kind": "merge-queue", "unmergedCount": len(active)}
        key = f"queue:{frontier.number}:{len(active)}"

    next_state = QueueState(
        queue=state.queue,
        snapshots=state.snapshots,
        work=state.work,
        next_sweep_at=state.next_sweep_at,
        frontier=frontier,
        last_wait_key=key,
        started_at=state.started_at,
    )
    return QueueEvaluation(
        kind="waiting",
        state=next_state,
        frontier=frontier,
        reason=reason,
        emit=(state.last_wait_key != key),
    )


def run_queued(
    dependencies: RunDependencies,
    contexts: Sequence[PrContext],
    options: PollingOptions,
) -> dict[str, Any]:
    state = create_queue_state(contexts, dependencies.clock.now())
    factory = VerdictFactory(dependencies.clock, "queued-stack")
    dependencies.emit(factory.stamp({"kind": "QUEUE", "terminal": False, "queue": state.queue}))

    def step() -> _StepResult:
        nonlocal state
        state = plan_queue(state, dependencies.clock.now())
        if state.work is None:
            complete = evaluate_queue(state, dependencies.clock.now(), options)
            if complete.kind != "complete":
                raise ValueError("fila sem trabalho enquanto ainda ativa")
            return _StepResult(
                kind="terminal",
                verdict=factory.stamp(
                    {
                        "kind": "COMPLETE",
                        "terminal": True,
                        "exitCode": 0,
                        "queue": state.queue,
                        "merged": complete.merged,
                    }
                ),
            )

        context = (
            state.work.remaining[0]
            if state.work.kind == "whole-stack-sweep"
            else state.work.frontier
        )
        assert context is not None
        snapshot = read_snapshot(dependencies.reader, context, "omit", options.allow_draft)
        state, completed_sweep_rows = apply_queue_snapshot(
            state, snapshot, dependencies.clock.now(), options
        )
        if completed_sweep_rows is not None:
            dependencies.emit(
                factory.stamp(
                    {
                        "kind": "STATUS",
                        "terminal": False,
                        "reason": "whole-stack-sweep",
                        "rows": completed_sweep_rows,
                    }
                )
            )
        if state.work is not None:
            return _StepResult(kind="continue")

        evaluation = evaluate_queue(state, dependencies.clock.now(), options)
        state = evaluation.state
        if evaluation.kind == "complete":
            return _StepResult(
                kind="terminal",
                verdict=factory.stamp(
                    {
                        "kind": "COMPLETE",
                        "terminal": True,
                        "exitCode": 0,
                        "queue": state.queue,
                        "merged": evaluation.merged,
                    }
                ),
            )
        if evaluation.kind == "blocker":
            assert evaluation.blocker is not None
            return _StepResult(kind="terminal", verdict=blocker_verdict(factory, evaluation.blocker))
        if evaluation.kind == "advance":
            dependencies.emit(
                factory.stamp(
                    {
                        "kind": "ADVANCE",
                        "terminal": False,
                        "merged": evaluation.merged,
                        "frontier": evaluation.frontier,
                        "remaining": evaluation.remaining,
                    }
                )
            )
            return _StepResult(kind="continue")
        if evaluation.kind == "timeout":
            return _StepResult(
                kind="terminal",
                verdict=factory.stamp(
                    {
                        "kind": "TIMEOUT",
                        "terminal": True,
                        "exitCode": 5,
                        "reason": {
                            "kind": "queued-stack",
                            "frontier": evaluation.frontier,
                            "unmergedCount": evaluation.unmerged_count,
                        },
                    }
                ),
            )
        if evaluation.emit:
            dependencies.emit(
                factory.stamp(
                    {
                        "kind": "WAITING",
                        "terminal": False,
                        "frontier": evaluation.frontier,
                        "reason": evaluation.reason,
                    }
                )
            )
        return _StepResult(kind="sleep", seconds=options.interval)

    return _poll_until_terminal(dependencies, options, factory, step)
