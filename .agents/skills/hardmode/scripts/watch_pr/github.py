"""Integração com GitHub via CLI `gh` (REST/GraphQL), parsers e descoberta de pilha."""

from __future__ import annotations

import json
import re
import subprocess
from typing import Any, Sequence
from urllib.parse import urlparse

from .models import (
    MERGE_STATES,
    REVIEW_DECISIONS,
    ROLLUP_STATES,
    Check,
    CheckRead,
    ChecksFastPath,
    CommitRollup,
    GitHubReader,
    OpenPullRequest,
    PrContext,
    PullRequestFacts,
    QueryFailure,
    RawReviewThread,
    Repository,
    ReviewComment,
    ReviewDecision,
    ReviewThread,
    ReviewThreadPage,
    RollupPage,
    non_empty,
    parse_pr_number,
)

REVIEW_THREADS_QUERY = """
query ReviewThreads($owner: String!, $repo: String!, $pr: Int!, $after: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $pr) {
      reviewThreads(first: 100, after: $after) {
        pageInfo {
          hasNextPage
          endCursor
        }
        nodes {
          id
          isResolved
          comments(first: 10) {
            nodes {
              body
              createdAt
              path
              line
              author { login }
            }
          }
        }
      }
    }
  }
}
"""

PR_COMMIT_STATUS_QUERY = """
query PrCommitStatuses($owner: String!, $repo: String!, $pr: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $pr) {
      commits(last: 50) {
        nodes {
          commit {
            oid
            statusCheckRollup {
              state
            }
          }
        }
      }
    }
  }
}
"""

PR_CHECK_ROLLUP_QUERY = """
query PrCheckRollup($owner: String!, $repo: String!, $pr: Int!, $after: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $pr) {
      commits(last: 1) {
        nodes {
          commit {
            statusCheckRollup {
              contexts(first: 100, after: $after) {
                pageInfo {
                  hasNextPage
                  endCursor
                }
                nodes {
                  __typename
                  ... on CheckRun {
                    name
                    status
                    conclusion
                    detailsUrl
                  }
                  ... on StatusContext {
                    context
                    state
                    targetUrl
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

_PASS_KEY_PATTERNS = (
    re.compile(r"RUN_ID:\s*([a-zA-Z0-9_.:-]+)"),
    re.compile(r"AUTOMATION_ID:\s*([a-zA-Z0-9_.:-]+)"),
)

_BOT_BODY_MARKERS = (
    "agentic security review",
    "automated review",
    "review automation",
    "run_id:",
    "automation_id:",
)

_KNOWN_BOT_LOGINS = frozenset(
    {"coderabbitai", "github-actions", "dependabot", "renovate", "sonarcloud"}
)


class WatcherQueryError(Exception):
    """Erro estruturado ao consultar estado no GitHub."""

    def __init__(self, failure: QueryFailure) -> None:
        super().__init__(failure.detail)
        self.failure = failure


class ChecksUnavailable(WatcherQueryError):
    """Erro retentável quando nenhum check pôde ser lido."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            QueryFailure(kind="checks-unavailable", retryable=True, detail=detail)
        )


def first_line(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        return ""
    return stripped.splitlines()[0][:240]


def _run_command(argv: Sequence[str]) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            list(argv),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        return completed.returncode, completed.stdout, completed.stderr
    except FileNotFoundError as exc:
        raise WatcherQueryError(
            QueryFailure(
                kind="command-exit",
                retryable=False,
                code=127,
                detail=f"comando não encontrado: {argv[0]} ({exc})",
            )
        ) from exc


def _parse_json(text: str, label: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise WatcherQueryError(
            QueryFailure(
                kind="json-parse",
                retryable=True,
                detail=f"{label}: {exc}",
            )
        ) from exc


def _run_json(argv: Sequence[str]) -> Any:
    code, stdout, stderr = _run_command(argv)
    if code != 0:
        raise WatcherQueryError(
            QueryFailure(
                kind="command-exit",
                retryable=True,
                code=code,
                detail=first_line(stderr) or f"{' '.join(argv)} encerrou com código {code}",
            )
        )
    return _parse_json(stdout, " ".join(argv))


def _raw(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return str(value)


def _missing(path: str, value: Any = ...) -> Any:
    if value is ...:
        raise WatcherQueryError(
            QueryFailure(kind="missing-key", retryable=True, detail=f"missing {path}")
        )
    raw_value = _raw(value)
    raise WatcherQueryError(
        QueryFailure(
            kind="missing-key",
            retryable=True,
            detail=f"invalid {path}: {raw_value}",
            raw_value=raw_value,
        )
    )


def _record(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _missing(path, value)
    return value


def _list(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        _missing(path, value)
    return value


def _at(value: Any, path: Sequence[str]) -> Any:
    current = value
    joined = ".".join(path)
    for key in path:
        obj = _record(current, joined)
        if key not in obj:
            _missing(joined)
        current = obj[key]
    return current


def _string(value: Any, path: str) -> str:
    if not isinstance(value, str):
        _missing(path, value)
    return value


def _optional_string(value: Any, path: str) -> str | None:
    return None if value is None else _string(value, path)


def _enum_value(value: Any, allowed: tuple[str, ...], path: str) -> Any:
    if isinstance(value, str) and value in allowed:
        return value
    _missing(path, value)


def _nullable_enum(value: Any, allowed: tuple[str, ...], path: str) -> Any:
    return None if value is None else _enum_value(value, allowed, path)


def _review_decision(value: Any) -> ReviewDecision:
    # `gh pr view` retorna "" em vez de null quando não há decisão de revisão.
    normalized = None if value == "" else value
    return _nullable_enum(normalized, REVIEW_DECISIONS, "pull request.reviewDecision")


def parse_remote(value: str) -> Repository | None:
    normalized = value.strip()
    if normalized.startswith("git@github.com:"):
        normalized = f"https://github.com/{normalized[len('git@github.com:'):]}"
    elif normalized.startswith("ssh://git@github.com/"):
        normalized = f"https://github.com/{normalized[len('ssh://git@github.com/'):]}"
    parsed = urlparse(normalized)
    path = parsed.path[:-4] if parsed.path.endswith(".git") else parsed.path
    parts = [p for p in path.split("/") if p]
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.port is not None
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or len(parts) != 2
    ):
        return None
    return Repository(owner=parts[0], repo=parts[1])


def parse_pr_url(value: str) -> PrContext:
    try:
        parsed = urlparse(value)
        parts = [p for p in parsed.path.split("/") if p]
        if (
            parsed.scheme != "https"
            or parsed.hostname != "github.com"
            or parsed.port is not None
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or len(parts) != 4
            or parts[2] != "pull"
        ):
            raise ValueError("não é uma URL canônica de PR no GitHub")
        number = parse_pr_number(int(parts[3]))
        return PrContext(owner=parts[0], repo=parts[1], number=number)
    except Exception as exc:
        raise WatcherQueryError(
            QueryFailure(
                kind="invalid-context-url",
                retryable=False,
                raw_value=value,
                detail=f"não foi possível inferir owner/repo da URL do PR: {value} ({exc})",
            )
        ) from exc


def _check_details(obj: dict[str, Any], name_key: str) -> dict[str, str]:
    link = ""
    if isinstance(obj.get("link"), str):
        link = obj["link"]
    elif isinstance(obj.get("detailsUrl"), str):
        link = obj["detailsUrl"]
    return {
        "name": _string(obj.get(name_key), name_key),
        "description": obj["description"] if isinstance(obj.get("description"), str) else "",
        "link": link,
        "workflow": obj["workflow"] if isinstance(obj.get("workflow"), str) else "",
    }


def _gate_or(kind: str, details: dict[str, str], reported_state: str) -> Check:
    # Gate de aprovação de dono não conta como pending/failed para evitar esperar humano.
    if details["name"] == "Code Review Gate":
        return Check(
            kind="code-review-gate",
            name="Code Review Gate",
            reported_state=reported_state,
            description=details["description"],
            link=details["link"],
            workflow=details["workflow"],
        )
    return Check(
        kind=kind,  # type: ignore[arg-type]
        name=details["name"],
        reported_state=reported_state,
        description=details["description"],
        link=details["link"],
        workflow=details["workflow"],
    )


def parse_fast_check(value: Any) -> Check:
    obj = _record(value, "check")
    details = _check_details(obj, "name")
    state = _string(obj.get("state"), "check.state").upper()
    bucket = _string(obj.get("bucket"), "check.bucket")
    if state == "ACTION_REQUIRED":
        return _gate_or("failed", details, state)
    if bucket == "fail" or state in ("FAILURE", "ERROR"):
        return Check(kind="failed", reported_state=state, **details)
    if bucket == "pending":
        return _gate_or("pending", details, state)
    if bucket == "pass":
        return Check(kind="passed", reported_state=state, **details)
    if bucket == "skipping":
        return Check(kind="skipped", reported_state=state, **details)
    return Check(kind="failed", reported_state=state, **details)


def map_rollup_node(value: Any) -> Check | None:
    obj = _record(value, "rollup node")
    typename = obj.get("__typename")
    if typename not in ("CheckRun", "StatusContext"):
        return None
    details = _check_details(obj, "name" if typename == "CheckRun" else "context")
    if isinstance(obj.get("targetUrl"), str):
        details["link"] = obj["targetUrl"]
    if typename == "CheckRun":
        status = obj["status"].upper() if isinstance(obj.get("status"), str) else ""
        conclusion = (
            obj["conclusion"].upper() if isinstance(obj.get("conclusion"), str) else ""
        )
        if status != "COMPLETED":
            return _gate_or("pending", details, "PENDING")
        if conclusion == "SUCCESS":
            return Check(kind="passed", reported_state="SUCCESS", **details)
        if conclusion in ("NEUTRAL", "SKIPPED"):
            return Check(kind="skipped", reported_state=conclusion, **details)
        if conclusion == "ACTION_REQUIRED":
            return _gate_or("failed", details, conclusion)
        return Check(kind="failed", reported_state="FAILURE", **details)
    state = obj["state"].upper() if isinstance(obj.get("state"), str) else ""
    if state in ("PENDING", "EXPECTED"):
        return _gate_or("pending", details, "PENDING")
    if state == "SUCCESS":
        return Check(kind="passed", reported_state=state, **details)
    return Check(kind="failed", reported_state=state or "FAILURE", **details)


def _parse_comment(value: Any) -> ReviewComment:
    obj = _record(value, "review comment")
    author = None if obj.get("author") is None else _record(obj.get("author"), "review comment.author")
    line_raw = obj.get("line")
    if line_raw is None:
        line = None
    elif isinstance(line_raw, int) and not isinstance(line_raw, bool):
        line = line_raw
    else:
        _missing("review comment.line", line_raw)
    return ReviewComment(
        author_login=None if author is None else _optional_string(author.get("login"), "review comment.author.login"),
        body=_string(obj.get("body"), "review comment.body"),
        path=_optional_string(obj.get("path"), "review comment.path"),
        line=line,
        created_at=_string(obj.get("createdAt"), "review comment.createdAt"),
    )


def is_review_bot(comment: ReviewComment | None) -> bool:
    if comment is None:
        return False
    author = (comment.author_login or "").lower()
    body = comment.body.lower()
    if author.endswith(("[bot]", "-bot", "_bot")) or author in _KNOWN_BOT_LOGINS:
        return True
    return any(marker in body for marker in _BOT_BODY_MARKERS)


def _pass_key(comment: ReviewComment | None) -> str | None:
    if comment is None:
        return None
    for pattern in _PASS_KEY_PATTERNS:
        match = pattern.search(comment.body)
        if match and match.group(1):
            return match.group(1)
    return None


def parse_review_thread_page(value: Any) -> ReviewThreadPage:
    review_threads = _record(
        _at(value, ("data", "repository", "pullRequest", "reviewThreads")),
        "reviewThreads",
    )
    nodes = _list(review_threads.get("nodes"), "reviewThreads.nodes")
    threads: list[RawReviewThread] = []
    for node in nodes:
        thread = _record(node, "review thread")
        if not isinstance(thread.get("isResolved"), bool):
            _missing("review thread.isResolved", thread.get("isResolved"))
        comments = _list(_at(thread, ("comments", "nodes")), "review thread.comments.nodes")
        threads.append(
            RawReviewThread(
                id=_string(thread.get("id"), "review thread.id"),
                first_comment=None if not comments else _parse_comment(comments[0]),
                resolved=thread["isResolved"],
            )
        )
    page = _record(review_threads.get("pageInfo"), "reviewThreads.pageInfo")
    if not isinstance(page.get("hasNextPage"), bool):
        _missing("reviewThreads.pageInfo.hasNextPage", page.get("hasNextPage"))
    cursor = _optional_string(page.get("endCursor"), "reviewThreads.pageInfo.endCursor")
    return ReviewThreadPage(
        threads=tuple(threads),
        end_cursor=cursor if page["hasNextPage"] and cursor else None,
    )


def build_review_threads(threads: Sequence[RawReviewThread]) -> tuple[ReviewThread, ...]:
    keys: set[str] = set()
    keyless = False
    for thread in threads:
        if not is_review_bot(thread.first_comment):
            continue
        key = _pass_key(thread.first_comment)
        if key is None:
            keyless = True
        else:
            keys.add(key)
    passes = len(keys) if keys else (1 if keyless else 0)
    return tuple(
        ReviewThread(
            id=t.id,
            first_comment=t.first_comment,
            is_review_bot=is_review_bot(t.first_comment),
            bot_review_passes=passes,
        )
        for t in threads
        if not t.resolved
    )


def parse_pull_request(value: Any, context: PrContext) -> PullRequestFacts:
    obj = _record(value, "pull request")
    if not isinstance(obj.get("isDraft"), bool):
        _missing("pull request.isDraft", obj.get("isDraft"))
    return PullRequestFacts(
        context=context,
        mergeable=_enum_value(
            obj.get("mergeable"),
            ("MERGEABLE", "CONFLICTING", "UNKNOWN"),
            "pull request.mergeable",
        ),
        merge_state_status=_enum_value(
            obj.get("mergeStateStatus"),
            MERGE_STATES,
            "pull request.mergeStateStatus",
        ),
        review_decision=_review_decision(obj.get("reviewDecision")),
        head_ref_oid=_optional_string(obj.get("headRefOid"), "pull request.headRefOid"),
        head_ref_name=_string(obj.get("headRefName"), "pull request.headRefName"),
        base_ref_name=_string(obj.get("baseRefName"), "pull request.baseRefName"),
        state=_enum_value(obj.get("state"), ("OPEN", "CLOSED", "MERGED"), "pull request.state"),
        merged_at=_optional_string(obj.get("mergedAt"), "pull request.mergedAt"),
        is_draft=obj["isDraft"],
    )


def _graphql_args(query: str, context: PrContext) -> list[str]:
    return [
        "gh",
        "api",
        "graphql",
        "-f",
        f"query={query}",
        "-f",
        f"owner={context.owner}",
        "-f",
        f"repo={context.repo}",
        "-F",
        f"pr={context.number}",
    ]


class GhGitHubReader:
    """Leitor real baseado na CLI `gh` e `git`."""

    def origin_repo(self) -> Repository | None:
        code, stdout, _ = _run_command(["git", "remote", "get-url", "origin"])
        return parse_remote(stdout) if code == 0 else None

    def current_pr(self, pr: int | None) -> PrContext:
        argv = ["gh", "pr", "view"]
        if pr is not None:
            argv.append(str(pr))
        argv.extend(["--json", "number,url"])
        obj = _record(_run_json(argv), "current PR")
        parsed = parse_pr_url(_string(obj.get("url"), "current PR.url"))
        number = pr if pr is not None else parse_pr_number(obj.get("number"), "current PR.number")
        return PrContext(owner=parsed.owner, repo=parsed.repo, number=number)

    def pull_request(self, context: PrContext) -> PullRequestFacts:
        data = _run_json(
            [
                "gh",
                "pr",
                "view",
                str(context.number),
                "--repo",
                f"{context.owner}/{context.repo}",
                "--json",
                "mergeable,mergeStateStatus,reviewDecision,headRefOid,headRefName,baseRefName,state,mergedAt,isDraft",
            ]
        )
        return parse_pull_request(data, context)

    def open_pull_requests(self, repository: Repository) -> tuple[OpenPullRequest, ...]:
        value = _run_json(
            [
                "gh",
                "pr",
                "list",
                "--repo",
                f"{repository.owner}/{repository.repo}",
                "--state",
                "open",
                "--limit",
                "300",
                "--json",
                "number,headRefName,baseRefName,isCrossRepository",
            ]
        )
        items = _list(value, "open PRs")
        result: list[OpenPullRequest] = []
        for idx, item in enumerate(items):
            obj = _record(item, f"open PRs[{idx}]")
            if not isinstance(obj.get("isCrossRepository"), bool):
                _missing(f"open PRs[{idx}].isCrossRepository", obj.get("isCrossRepository"))
            result.append(
                OpenPullRequest(
                    number=parse_pr_number(obj.get("number"), f"open PRs[{idx}].number"),
                    is_cross_repository=obj["isCrossRepository"],
                    head_ref_name=_string(obj.get("headRefName"), f"open PRs[{idx}].headRefName"),
                    base_ref_name=_string(obj.get("baseRefName"), f"open PRs[{idx}].baseRefName"),
                )
            )
        return tuple(result)

    def checks_fast_path(self, context: PrContext) -> ChecksFastPath:
        code, stdout, stderr = _run_command(
            [
                "gh",
                "pr",
                "checks",
                str(context.number),
                "--repo",
                f"{context.owner}/{context.repo}",
                "--json",
                "name,state,description,link,workflow,bucket",
            ]
        )
        if code in (0, 1, 8) and stdout.strip():
            try:
                value = _parse_json(stdout, "gh pr checks")
                if isinstance(value, list):
                    return ChecksFastPath(
                        kind="checks",
                        checks=tuple(parse_fast_check(item) for item in value),
                    )
            except WatcherQueryError:
                pass
        return ChecksFastPath(kind="unusable", exit_code=code, stderr=stderr)

    def check_rollup_page(self, context: PrContext, after: str | None) -> RollupPage:
        argv = _graphql_args(PR_CHECK_ROLLUP_QUERY, context)
        if after is not None:
            argv.extend(["-f", f"after={after}"])
        value = _run_json(argv)
        commits = _list(
            _at(value, ("data", "repository", "pullRequest", "commits", "nodes")),
            "commits.nodes",
        )
        if not commits:
            return RollupPage(checks=(), end_cursor=None)
        commit = _record(_at(commits[-1], ("commit",)), "commit")
        if commit.get("statusCheckRollup") is None:
            return RollupPage(checks=(), end_cursor=None)
        contexts = _record(_at(commit, ("statusCheckRollup", "contexts")), "contexts")
        raw_nodes = _list(contexts.get("nodes"), "contexts.nodes")
        checks = tuple(c for c in (map_rollup_node(n) for n in raw_nodes) if c is not None)
        page = _record(contexts.get("pageInfo"), "contexts.pageInfo")
        if not isinstance(page.get("hasNextPage"), bool):
            _missing("contexts.pageInfo.hasNextPage", page.get("hasNextPage"))
        cursor = _optional_string(page.get("endCursor"), "contexts.pageInfo.endCursor")
        return RollupPage(
            checks=checks,
            end_cursor=cursor if page["hasNextPage"] and cursor else None,
        )

    def review_thread_page(self, context: PrContext, after: str | None) -> ReviewThreadPage:
        argv = _graphql_args(REVIEW_THREADS_QUERY, context)
        if after is not None:
            argv.extend(["-f", f"after={after}"])
        return parse_review_thread_page(_run_json(argv))

    def commit_rollups(self, context: PrContext) -> tuple[CommitRollup, ...]:
        value = _run_json(_graphql_args(PR_COMMIT_STATUS_QUERY, context))
        commits = _list(
            _at(value, ("data", "repository", "pullRequest", "commits", "nodes")),
            "commits.nodes",
        )
        rollups: list[CommitRollup] = []
        for idx, item in enumerate(commits):
            commit = _record(_at(item, ("commit",)), f"commits[{idx}].commit")
            rollup = commit.get("statusCheckRollup")
            state = (
                None
                if rollup is None
                else _nullable_enum(
                    _at(rollup, ("state",)),
                    ROLLUP_STATES,
                    f"commits[{idx}].statusCheckRollup.state",
                )
            )
            rollups.append(
                CommitRollup(
                    oid=_string(commit.get("oid"), f"commits[{idx}].oid"),
                    state=state,
                )
            )
        return tuple(rollups)


def resolve_checks(reader: GitHubReader, context: PrContext) -> CheckRead:
    fast = reader.checks_fast_path(context)
    direct = non_empty(fast.checks) if fast.kind == "checks" else None
    if direct is not None:
        return CheckRead(source="gh-pr-checks", checks=direct)
    checks: list[Check] = []
    after: str | None = None
    while True:
        page = reader.check_rollup_page(context, after)
        checks.extend(page.checks)
        after = page.end_cursor
        if after is None:
            break
    fallback = non_empty(checks)
    if fallback is not None:
        return CheckRead(source="graphql-rollup", checks=fallback)
    if fast.kind == "unusable":
        detail_err = first_line(fast.stderr)
        suffix = (
            f"fast path exit={fast.exit_code}; GraphQL rollup vazio"
            + (f"; {detail_err}" if detail_err else "")
        )
    else:
        suffix = "fast path e GraphQL rollup vazios"
    raise ChecksUnavailable(f"não foi possível ler checks do PR: {suffix}")


def resolve_review_threads(reader: GitHubReader, context: PrContext) -> tuple[ReviewThread, ...]:
    threads: list[RawReviewThread] = []
    after: str | None = None
    while True:
        page = reader.review_thread_page(context, after)
        threads.extend(page.threads)
        after = page.end_cursor
        if after is None:
            break
    return build_review_threads(threads)


def resolve_context(
    reader: GitHubReader,
    owner: str | None,
    repo: str | None,
    pr: int | None,
) -> PrContext:
    if pr is not None and owner is not None and repo is not None:
        return PrContext(owner=owner, repo=repo, number=pr)
    if pr is not None:
        origin = reader.origin_repo()
        if origin is not None:
            return PrContext(
                owner=owner or origin.owner,
                repo=repo or origin.repo,
                number=pr,
            )
    inferred = reader.current_pr(pr)
    return PrContext(
        owner=owner or inferred.owner,
        repo=repo or inferred.repo,
        number=pr if pr is not None else inferred.number,
    )


def order_stack(context: PrContext, open_prs: Sequence[OpenPullRequest]) -> tuple[PrContext, ...]:
    by_number = {pr.number: pr for pr in open_prs}
    # Branch base pertence ao próprio repositório; head de fork não pode ser pai na pilha.
    by_head = {pr.head_ref_name: pr for pr in open_prs if not pr.is_cross_repository}
    children: dict[str, list[OpenPullRequest]] = {}
    for pr in open_prs:
        children.setdefault(pr.base_ref_name, []).append(pr)
    for group in children.values():
        group.sort(key=lambda item: item.number)

    start = by_number.get(context.number)
    if start is None:
        return (context,)

    down: list[OpenPullRequest] = []
    visited_down = {start.number}
    current = start
    while current.base_ref_name in by_head:
        parent = by_head[current.base_ref_name]
        if parent.number in visited_down:
            break
        visited_down.add(parent.number)
        down.append(parent)
        current = parent

    seen = {pr.number for pr in down} | {start.number}
    up: list[OpenPullRequest] = []

    def visit(parent: OpenPullRequest) -> None:
        if parent.is_cross_repository:
            return
        for child in children.get(parent.head_ref_name, ()):
            if child.number in seen:
                continue
            seen.add(child.number)
            up.append(child)
            visit(child)

    visit(start)
    ordered = [*reversed(down), start, *up]
    return tuple(
        PrContext(owner=context.owner, repo=context.repo, number=pr.number)
        for pr in ordered
    )


def discover_stack(reader: GitHubReader, context: PrContext) -> tuple[PrContext, ...]:
    repo = Repository(owner=context.owner, repo=context.repo)
    return order_stack(context, reader.open_pull_requests(repo))
