"""Tipos imutáveis de domínio e validação de fronteira para o watch-pr."""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from typing import Any, Literal, Protocol, Sequence

MergeStateStatus = Literal[
    "BEHIND",
    "BLOCKED",
    "CLEAN",
    "CONFLICTING",
    "DIRTY",
    "DRAFT",
    "HAS_HOOKS",
    "UNKNOWN",
    "UNSTABLE",
]
MERGE_STATES: tuple[str, ...] = (
    "BEHIND",
    "BLOCKED",
    "CLEAN",
    "CONFLICTING",
    "DIRTY",
    "DRAFT",
    "HAS_HOOKS",
    "UNKNOWN",
    "UNSTABLE",
)

RollupState = Literal["ERROR", "EXPECTED", "FAILURE", "PENDING", "SUCCESS"] | None
ROLLUP_STATES: tuple[str, ...] = ("ERROR", "EXPECTED", "FAILURE", "PENDING", "SUCCESS")

ReviewDecision = Literal["APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED"] | None
REVIEW_DECISIONS: tuple[str, ...] = ("APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED")

WatchMode = Literal["single", "stack", "queued-stack"]
CheckKind = Literal["passed", "skipped", "failed", "pending", "code-review-gate"]
MergeGateReason = Literal["closed-without-merge", "draft-pr", "changes-requested"]


def parse_pr_number(value: Any, label: str = "PR number") -> int:
    """Valida que um número de PR é um inteiro estritamente positivo."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} deve ser um inteiro positivo")
    return value


@dataclass(frozen=True)
class Repository:
    owner: str
    repo: str


@dataclass(frozen=True)
class PrContext:
    owner: str
    repo: str
    number: int


@dataclass(frozen=True)
class PullRequestFacts:
    context: PrContext
    mergeable: Literal["MERGEABLE", "CONFLICTING", "UNKNOWN"]
    merge_state_status: MergeStateStatus
    review_decision: ReviewDecision
    head_ref_oid: str | None
    head_ref_name: str
    base_ref_name: str
    state: Literal["OPEN", "CLOSED", "MERGED"]
    merged_at: str | None
    is_draft: bool


@dataclass(frozen=True)
class OpenPullRequest:
    number: int
    is_cross_repository: bool
    head_ref_name: str
    base_ref_name: str


@dataclass(frozen=True)
class ReviewComment:
    author_login: str | None
    body: str
    path: str | None
    line: int | None
    created_at: str


@dataclass(frozen=True)
class RawReviewThread:
    id: str
    first_comment: ReviewComment | None
    resolved: bool


@dataclass(frozen=True)
class ReviewThread:
    id: str
    first_comment: ReviewComment | None
    is_review_bot: bool
    bot_review_passes: int


@dataclass(frozen=True)
class Check:
    kind: CheckKind
    name: str
    reported_state: str
    description: str
    link: str
    workflow: str


@dataclass(frozen=True)
class CheckRead:
    source: Literal["gh-pr-checks", "graphql-rollup"]
    checks: tuple[Check, ...]


@dataclass(frozen=True)
class CommitRollup:
    oid: str
    state: RollupState


@dataclass(frozen=True)
class GitHubMergeAssessment:
    kind: Literal["allowed", "refused"]
    merge_state_status: MergeStateStatus
    head_rollup_state: RollupState
    basis: Literal["merge-state", "rollup"] | None = None


@dataclass(frozen=True)
class CiState:
    kind: Literal["ci-failing", "ci-github-rejected", "ci-pending", "ci-clean"]
    source: Literal["gh-pr-checks", "graphql-rollup"]
    all: tuple[Check, ...]
    had_previous_passing_ci: bool
    failed: tuple[Check, ...] = ()
    pending: tuple[Check, ...] = ()
    github: GitHubMergeAssessment | None = None


@dataclass(frozen=True)
class PrSnapshot:
    kind: Literal["merged", "closed", "open"]
    context: PrContext
    facts: PullRequestFacts
    threads: tuple[ReviewThread, ...] = ()
    ci: CiState | None = None
    review_automation_running: bool = False


@dataclass(frozen=True)
class ReadyGate:
    state: Literal["OPEN"]
    review_decision: ReviewDecision
    draft: Literal["not-draft", "draft-allowed"]


@dataclass(frozen=True)
class ReadyProof:
    mergeability: Literal["clear"]
    threads: tuple[ReviewThread, ...]
    ci: CiState
    gate: ReadyGate


@dataclass(frozen=True)
class ReadyPr:
    context: PrContext
    proof: ReadyProof
    kind: Literal["ready-pr"] = "ready-pr"


@dataclass(frozen=True)
class MergedPr:
    context: PrContext
    merged_at: str | None
    kind: Literal["merged-pr"] = "merged-pr"


@dataclass(frozen=True)
class QueryFailure:
    kind: Literal[
        "json-parse",
        "missing-key",
        "command-exit",
        "checks-unavailable",
        "invalid-context-url",
    ]
    retryable: bool
    detail: str
    raw_value: str | None = None
    code: int | None = None


@dataclass(frozen=True)
class MergeBlocker:
    kind: Literal[
        "merge-conflicts",
        "review-threads",
        "failing-checks",
        "merge-gate",
        "status-query",
    ]
    pr: PrContext | None = None
    facts: PullRequestFacts | None = None
    threads: tuple[ReviewThread, ...] = ()
    ci: CiState | None = None
    reason: MergeGateReason | None = None
    failures: int | None = None
    failure: QueryFailure | None = None


@dataclass(frozen=True)
class ChecksFastPath:
    kind: Literal["checks", "unusable"]
    checks: tuple[Check, ...] = ()
    exit_code: int = 0
    stderr: str = ""


@dataclass(frozen=True)
class RollupPage:
    checks: tuple[Check, ...]
    end_cursor: str | None


@dataclass(frozen=True)
class ReviewThreadPage:
    threads: tuple[RawReviewThread, ...]
    end_cursor: str | None


@dataclass(frozen=True)
class PollingOptions:
    interval: float = 60.0
    sweep_interval: float = 300.0
    timeout: float = 0.0
    max_query_errors: int = 5
    allow_draft: bool = False


class GitHubReader(Protocol):
    def origin_repo(self) -> Repository | None: ...
    def current_pr(self, pr: int | None) -> PrContext: ...
    def pull_request(self, context: PrContext) -> PullRequestFacts: ...
    def open_pull_requests(self, repository: Repository) -> tuple[OpenPullRequest, ...]: ...
    def checks_fast_path(self, context: PrContext) -> ChecksFastPath: ...
    def check_rollup_page(self, context: PrContext, after: str | None) -> RollupPage: ...
    def review_thread_page(self, context: PrContext, after: str | None) -> ReviewThreadPage: ...
    def commit_rollups(self, context: PrContext) -> tuple[CommitRollup, ...]: ...


class WatchClock(Protocol):
    def now(self) -> float: ...
    def observed_at(self) -> str: ...
    def sleep(self, seconds: float) -> None: ...


def _to_camel(name: str) -> str:
    parts = name.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def to_wire_dict(value: Any) -> Any:
    """Converte dataclasses e tuplas recursivamente para JSON em camelCase."""
    if is_dataclass(value) and not isinstance(value, type):
        out: dict[str, Any] = {}
        for f in fields(value):
            v = getattr(value, f.name)
            if v is None and f.default is None and f.name in (
                "basis",
                "github",
                "ci",
                "raw_value",
                "code",
                "pr",
                "facts",
                "reason",
                "failures",
                "failure",
            ):
                continue
            if isinstance(value, PrSnapshot) and value.kind != "open" and f.name in (
                "threads",
                "review_automation_running",
            ):
                continue
            if isinstance(value, MergeBlocker):
                if v == () and f.name == "threads" and value.kind != "review-threads":
                    continue
            if isinstance(value, CiState) and value.kind == "ci-pending" and f.name == "github":
                continue
            out[_to_camel(f.name)] = to_wire_dict(v)
        return out
    if isinstance(value, dict):
        return {k: to_wire_dict(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_wire_dict(item) for item in value]
    return value


def non_empty(items: Sequence[Any]) -> tuple[Any, ...] | None:
    """Retorna tupla não vazia ou None."""
    tup = tuple(items)
    return tup if tup else None
