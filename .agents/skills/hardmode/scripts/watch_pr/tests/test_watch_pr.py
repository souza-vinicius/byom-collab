"""Suíte unitária completa do pacote watch_pr usando apenas unittest da stdlib."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parents[2]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from watch_pr.cli import CliRuntime, main, parse_args
from watch_pr.github import (
    ChecksUnavailable,
    WatcherQueryError,
    _run_command,
    is_review_bot,
    map_rollup_node,
    order_stack,
    parse_fast_check,
    parse_pull_request,
    parse_review_thread_page,
    resolve_checks,
    resolve_context,
    resolve_review_threads,
)
from watch_pr.models import (
    Check,
    ChecksFastPath,
    CommitRollup,
    OpenPullRequest,
    PollingOptions,
    PrContext,
    PullRequestFacts,
    QueryFailure,
    RawReviewThread,
    Repository,
    ReviewComment,
    ReviewThread,
    ReviewThreadPage,
    RollupPage,
)
from watch_pr.policy import (
    RunDependencies,
    apply_queue_snapshot,
    assess_github_merge,
    create_queue_state,
    evaluate_queue,
    plan_queue,
    read_snapshot,
    run_queued,
    run_simple,
    select_tier_major_stack_decision,
)


def make_ctx(number: int = 42, owner: str = "acme", repo: str = "app") -> PrContext:
    return PrContext(owner=owner, repo=repo, number=number)


def make_facts(
    number: int = 42,
    *,
    state: str = "OPEN",
    mergeable: str = "MERGEABLE",
    merge_state_status: str = "CLEAN",
    review_decision: str | None = "APPROVED",
    head_ref_oid: str | None = "sha-head",
    head_ref_name: str = "feat/x",
    base_ref_name: str = "main",
    merged_at: str | None = None,
    is_draft: bool = False,
) -> PullRequestFacts:
    return PullRequestFacts(
        context=make_ctx(number),
        mergeable=mergeable,  # type: ignore[arg-type]
        merge_state_status=merge_state_status,  # type: ignore[arg-type]
        review_decision=review_decision,  # type: ignore[arg-type]
        head_ref_oid=head_ref_oid,
        head_ref_name=head_ref_name,
        base_ref_name=base_ref_name,
        state=state,  # type: ignore[arg-type]
        merged_at=merged_at,
        is_draft=is_draft,
    )


def make_check(kind: str = "passed", name: str = "ci") -> Check:
    state_map = {
        "passed": "SUCCESS",
        "failed": "FAILURE",
        "pending": "PENDING",
        "skipped": "SKIPPED",
        "code-review-gate": "PENDING",
    }
    return Check(
        kind=kind,  # type: ignore[arg-type]
        name=name,
        reported_state=state_map[kind],
        description="",
        link="https://example.com/check",
        workflow="ci.yml",
    )


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self._now = start
        self.sleeps: list[float] = []
        self._tick = 0

    def now(self) -> float:
        return self._now

    def observed_at(self) -> str:
        self._tick += 1
        return f"2026-12-05T00:00:{self._tick:02d}Z"

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self._now += seconds


class FakeReader:
    def __init__(self) -> None:
        self.origin: Repository | None = Repository(owner="acme", repo="app")
        self.current: PrContext = make_ctx(42)
        self.facts_map: dict[int, Any] = {}
        self.open_prs: tuple[OpenPullRequest, ...] = ()
        self.fast_paths: dict[int, Any] = {}
        self.rollup_pages: dict[tuple[int, str | None], RollupPage] = {}
        self.thread_pages: dict[tuple[int, str | None], ReviewThreadPage] = {}
        self.commit_rollups_map: dict[int, tuple[CommitRollup, ...]] = {}
        self.calls: list[str] = []

    def set_pr(
        self,
        number: int,
        facts: PullRequestFacts | None = None,
        checks: tuple[Check, ...] | None = None,
        threads: tuple[RawReviewThread, ...] = (),
        rollups: tuple[CommitRollup, ...] | None = None,
    ) -> None:
        self.facts_map[number] = facts or make_facts(number)
        self.fast_paths[number] = ChecksFastPath(
            kind="checks",
            checks=checks if checks is not None else (make_check("passed"),),
        )
        self.thread_pages[(number, None)] = ReviewThreadPage(threads=threads, end_cursor=None)
        self.commit_rollups_map[number] = (
            rollups
            if rollups is not None
            else (CommitRollup(oid="sha-head", state="SUCCESS"),)
        )

    def origin_repo(self) -> Repository | None:
        self.calls.append("origin_repo")
        return self.origin

    def current_pr(self, pr: int | None) -> PrContext:
        self.calls.append(f"current_pr:{pr}")
        return self.current

    def pull_request(self, context: PrContext) -> PullRequestFacts:
        self.calls.append(f"pull_request:{context.number}")
        entry = self.facts_map[context.number]
        if callable(entry):
            return entry()
        return entry

    def open_pull_requests(self, repository: Repository) -> tuple[OpenPullRequest, ...]:
        self.calls.append("open_pull_requests")
        return self.open_prs

    def checks_fast_path(self, context: PrContext) -> ChecksFastPath:
        self.calls.append(f"checks_fast_path:{context.number}")
        entry = self.fast_paths.get(context.number, ChecksFastPath(kind="unusable", exit_code=1, stderr=""))
        return entry() if callable(entry) else entry

    def check_rollup_page(self, context: PrContext, after: str | None) -> RollupPage:
        self.calls.append(f"check_rollup_page:{context.number}:{after}")
        return self.rollup_pages.get((context.number, after), RollupPage(checks=(), end_cursor=None))

    def review_thread_page(self, context: PrContext, after: str | None) -> ReviewThreadPage:
        self.calls.append(f"review_thread_page:{context.number}:{after}")
        return self.thread_pages.get((context.number, after), ReviewThreadPage(threads=(), end_cursor=None))

    def commit_rollups(self, context: PrContext) -> tuple[CommitRollup, ...]:
        self.calls.append(f"commit_rollups:{context.number}")
        return self.commit_rollups_map.get(context.number, ())


class TestCli(unittest.TestCase):
    def test_defaults(self) -> None:
        out: list[str] = []
        err: list[str] = []
        opts = parse_args([], out.append, err.append)
        self.assertEqual(opts.mode, "single")
        self.assertEqual(opts.polling.interval, 60.0)
        self.assertEqual(opts.polling.sweep_interval, 300.0)
        self.assertEqual(opts.polling.timeout, 0.0)
        self.assertEqual(opts.polling.max_query_errors, 5)
        self.assertFalse(opts.polling.allow_draft)
        self.assertFalse(opts.status_only)
        self.assertFalse(opts.pretty)
        self.assertEqual(err, [])

    def test_parses_queued_stack_bottom_to_top(self) -> None:
        opts = parse_args(["--queued-stack", "--stack-prs", "#10, 11, 12"], lambda _: None, lambda _: None)
        self.assertEqual(opts.mode, "queued-stack")
        self.assertEqual(opts.stack_prs, (10, 11, 12))

    def test_rejects_invalid_shapes_with_usage_64_on_stderr_only(self) -> None:
        invalid_cases = [
            ["--stack", "--queued-stack"],
            ["--stack-prs", "1,2"],
            ["--queued-stack", "--stack-prs", "1,1"],
            ["--interval", "0"],
            ["--timeout", "-1"],
            ["--max-query-errors", "1.5"],
            ["--pr", "abc"],
        ]
        for argv in invalid_cases:
            out: list[str] = []
            err: list[str] = []
            rt = CliRuntime(reader=FakeReader(), clock=FakeClock(), stdout=out.append, stderr=err.append)
            code = main(argv, rt)
            self.assertEqual(code, 64, f"falhou para argv={argv}")
            self.assertEqual(out, [], f"stdout deveria estar vazio para argv={argv}")
            self.assertTrue("".join(err).strip(), f"stderr deveria conter erro para argv={argv}")

    def test_help_does_not_touch_reader(self) -> None:
        reader = FakeReader()
        out: list[str] = []
        err: list[str] = []
        rt = CliRuntime(reader=reader, clock=FakeClock(), stdout=out.append, stderr=err.append)
        code = main(["--help"], rt)
        self.assertEqual(code, 0)
        self.assertEqual(reader.calls, [])
        self.assertIn("--queued-stack", "".join(out))
        self.assertEqual(err, [])

    def test_emits_compact_ndjson_by_default_and_pretty_markdown_table(self) -> None:
        reader = FakeReader()
        reader.set_pr(42)
        out_json: list[str] = []
        rt_json = CliRuntime(reader=reader, clock=FakeClock(), stdout=out_json.append, stderr=lambda _: None)
        code = main(["--owner", "acme", "--repo", "app", "--pr", "42"], rt_json)
        self.assertEqual(code, 0)
        payload = json.loads("".join(out_json).strip())
        self.assertEqual(payload["kind"], "READY")
        self.assertEqual(payload["schemaVersion"], 1)

        out_pretty: list[str] = []
        rt_pretty = CliRuntime(reader=reader, clock=FakeClock(), stdout=out_pretty.append, stderr=lambda _: None)
        code2 = main(["--owner", "acme", "--repo", "app", "--pr", "42", "--status-only", "--pretty"], rt_pretty)
        self.assertEqual(code2, 0)
        self.assertIn("| [#42](https://github.com/acme/app/pull/42) | ✅ | ✅ | ✅ |", "".join(out_pretty))

    def test_bypasses_queue_for_queued_stack_status_only(self) -> None:
        reader = FakeReader()
        reader.set_pr(10)
        reader.set_pr(11)
        out: list[str] = []
        rt = CliRuntime(reader=reader, clock=FakeClock(), stdout=out.append, stderr=lambda _: None)
        code = main(
            ["--owner", "acme", "--repo", "app", "--queued-stack", "--stack-prs", "10,11", "--status-only"],
            rt,
        )
        self.assertEqual(code, 0)
        lines = [json.loads(line) for line in "".join(out).splitlines()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["kind"], "STATUS")
        self.assertEqual(lines[0]["reason"], "status-only")

    def test_returns_exit_4_for_hidden_github_ci_refusal(self) -> None:
        reader = FakeReader()
        reader.set_pr(
            42,
            facts=make_facts(42, merge_state_status="BLOCKED", head_ref_oid="h1"),
            checks=(make_check("passed"),),
            rollups=(CommitRollup(oid="h1", state="FAILURE"),),
        )
        out: list[str] = []
        rt = CliRuntime(reader=reader, clock=FakeClock(), stdout=out.append, stderr=lambda _: None)
        code = main(["--owner", "acme", "--repo", "app", "--pr", "42"], rt)
        self.assertEqual(code, 4)
        verdict = json.loads("".join(out).strip())
        self.assertEqual(verdict["blocker"]["ci"]["kind"], "ci-github-rejected")


class TestGitHubParsers(unittest.TestCase):
    def test_fast_path_skips_graphql_and_falls_back_when_unusable_or_empty(self) -> None:
        reader = FakeReader()
        reader.set_pr(1)
        res1 = resolve_checks(reader, make_ctx(1))
        self.assertEqual(res1.source, "gh-pr-checks")
        self.assertNotIn("check_rollup_page:1:None", reader.calls)

        reader.fast_paths[2] = ChecksFastPath(kind="checks", checks=())
        reader.rollup_pages[(2, None)] = RollupPage(checks=(make_check("passed", "r1"),), end_cursor="c2")
        reader.rollup_pages[(2, "c2")] = RollupPage(checks=(make_check("failed", "r2"),), end_cursor=None)
        res2 = resolve_checks(reader, make_ctx(2))
        self.assertEqual(res2.source, "graphql-rollup")
        self.assertEqual(len(res2.checks), 2)

        reader.fast_paths[3] = ChecksFastPath(kind="unusable", exit_code=1, stderr="boom")
        with self.assertRaises(ChecksUnavailable):
            resolve_checks(reader, make_ctx(3))

    def test_code_review_gate_and_rollup_mapping(self) -> None:
        gate_fast = parse_fast_check(
            {"name": "Code Review Gate", "state": "ACTION_REQUIRED", "bucket": "fail", "description": "", "link": "", "workflow": ""}
        )
        self.assertEqual(gate_fast.kind, "code-review-gate")

        gate_rollup = map_rollup_node(
            {"__typename": "CheckRun", "name": "Code Review Gate", "status": "IN_PROGRESS", "conclusion": None, "detailsUrl": ""}
        )
        assert gate_rollup is not None
        self.assertEqual(gate_rollup.kind, "code-review-gate")

        self.assertIsNone(map_rollup_node({"__typename": "OtherNode"}))
        status_ctx = map_rollup_node({"__typename": "StatusContext", "context": "lint", "state": "SUCCESS", "targetUrl": "https://x"})
        assert status_ctx is not None
        self.assertEqual(status_ctx.kind, "passed")

    def test_pull_request_normalization_and_fail_closed_enums(self) -> None:
        facts = parse_pull_request(
            {
                "mergeable": "CONFLICTING",
                "mergeStateStatus": "CONFLICTING",
                "reviewDecision": "",
                "headRefOid": "abc",
                "headRefName": "feat",
                "baseRefName": "main",
                "state": "OPEN",
                "mergedAt": None,
                "isDraft": False,
            },
            make_ctx(5),
        )
        self.assertIsNone(facts.review_decision)
        self.assertEqual(facts.merge_state_status, "CONFLICTING")

        with self.assertRaises(WatcherQueryError) as ctx:
            parse_pull_request(
                {
                    "mergeable": "WEIRD",
                    "mergeStateStatus": "CLEAN",
                    "reviewDecision": None,
                    "headRefOid": "abc",
                    "headRefName": "feat",
                    "baseRefName": "main",
                    "state": "OPEN",
                    "mergedAt": None,
                    "isDraft": False,
                },
                make_ctx(5),
            )
        self.assertTrue(ctx.exception.failure.retryable)
        self.assertEqual(ctx.exception.failure.raw_value, '"WEIRD"')

    def test_review_thread_pagination_and_bot_pass_counting(self) -> None:
        reader = FakeReader()
        reader.thread_pages[(9, None)] = ReviewThreadPage(
            threads=(
                RawReviewThread(
                    id="t1",
                    resolved=True,
                    first_comment=ReviewComment("copilot[bot]", "RUN_ID: run-1", "a.ts", 1, "2026-01-01"),
                ),
            ),
            end_cursor="p2",
        )
        reader.thread_pages[(9, "p2")] = ReviewThreadPage(
            threads=(
                RawReviewThread(
                    id="t2",
                    resolved=False,
                    first_comment=ReviewComment("coderabbit[bot]", "RUN_ID: run-2", "b.ts", 2, "2026-01-02"),
                ),
            ),
            end_cursor=None,
        )
        threads = resolve_review_threads(reader, make_ctx(9))
        self.assertEqual(len(threads), 1)
        self.assertEqual(threads[0].id, "t2")
        self.assertTrue(threads[0].is_review_bot)
        self.assertEqual(threads[0].bot_review_passes, 2)

        with self.assertRaises(WatcherQueryError):
            parse_review_thread_page({"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": []}}}}})

    def test_resolve_context_and_order_stack_with_forks_and_cycles(self) -> None:
        reader = FakeReader()
        explicit = resolve_context(reader, "o", "r", 7)
        self.assertEqual(explicit, PrContext("o", "r", 7))
        self.assertEqual(reader.calls, [])

        via_origin = resolve_context(reader, None, None, 8)
        self.assertEqual(via_origin, PrContext("acme", "app", 8))

        prs = (
            OpenPullRequest(1, False, "b1", "main"),
            OpenPullRequest(2, False, "b2", "b1"),
            OpenPullRequest(3, False, "b3", "b2"),
            OpenPullRequest(99, True, "b1", "main"),  # fork com mesmo nome não vira pai
            OpenPullRequest(100, True, "main", "main"),  # fork abrindo main->main é ignorado
            OpenPullRequest(200, False, "cyc-a", "cyc-b"),
            OpenPullRequest(201, False, "cyc-b", "cyc-a"),  # ciclo real no mesmo repo termina
        )
        ordered = order_stack(make_ctx(2), prs)
        self.assertEqual([p.number for p in ordered], [1, 2, 3])
        ordered_cycle = order_stack(make_ctx(200), prs)
        self.assertEqual([p.number for p in ordered_cycle], [201, 200])


class TestPolicyAndQueue(unittest.TestCase):
    def test_assess_github_merge_and_omit_pending_history(self) -> None:
        self.assertEqual(assess_github_merge("BLOCKED", "ERROR").kind, "refused")
        self.assertEqual(assess_github_merge("BLOCKED", "SUCCESS").kind, "allowed")
        self.assertEqual(assess_github_merge("CLEAN", None).kind, "allowed")

        reader = FakeReader()
        reader.set_pr(1, checks=(make_check("pending"),))
        snap = read_snapshot(reader, make_ctx(1), "omit", False)
        self.assertEqual(snap.kind, "open")
        assert snap.ci is not None
        self.assertEqual(snap.ci.kind, "ci-pending")
        self.assertNotIn("commit_rollups:1", reader.calls)

    def test_tier_major_and_waiting_attribution(self) -> None:
        reader = FakeReader()
        reader.set_pr(1, checks=(make_check("passed"),))
        reader.set_pr(2, checks=(make_check("pending"),))
        reader.set_pr(3, facts=make_facts(3, mergeable="CONFLICTING"))
        rows = [read_snapshot(reader, make_ctx(n), "include", False) for n in (1, 2, 3)]
        dec = select_tier_major_stack_decision(rows, False)
        self.assertEqual(dec.kind, "blocker")
        assert dec.blocker is not None
        self.assertEqual(dec.blocker.kind, "merge-conflicts")
        assert dec.blocker.pr is not None
        self.assertEqual(dec.blocker.pr.number, 3)

        # Sem conflito: atribuir WAIT ao PR 2, não ao PR 1
        reader.set_pr(3, checks=(make_check("passed"),))
        rows2 = [read_snapshot(reader, make_ctx(n), "include", False) for n in (1, 2, 3)]
        dec2 = select_tier_major_stack_decision(rows2, False)
        self.assertEqual(dec2.kind, "waiting")
        assert dec2.frontier is not None
        self.assertEqual(dec2.frontier.number, 2)

    def test_draft_waits_while_pending_then_reports_draft_gate(self) -> None:
        reader = FakeReader()
        calls = 0

        def next_checks() -> ChecksFastPath:
            nonlocal calls
            calls += 1
            return ChecksFastPath("checks", (make_check("pending" if calls == 1 else "passed"),))

        reader.set_pr(5, facts=make_facts(5, is_draft=True))
        reader.fast_paths[5] = next_checks
        events: list[dict[str, Any]] = []
        clock = FakeClock()
        verdict = run_simple(
            RunDependencies(reader, clock, events.append),
            (make_ctx(5),),
            "single",
            False,
            PollingOptions(interval=10.0, timeout=0.0, allow_draft=False),
        )
        self.assertEqual([e["kind"] for e in events], ["WAITING"])
        self.assertEqual(verdict["kind"], "BLOCKER")
        self.assertEqual(verdict["exitCode"], 6)
        self.assertEqual(verdict["blocker"]["reason"], "draft-pr")
        self.assertEqual(clock.sleeps, [10.0])

    def test_queue_sweep_resume_advance_and_dedup(self) -> None:
        reader = FakeReader()
        clock = FakeClock(0.0)
        opts = PollingOptions(interval=30.0, sweep_interval=300.0, timeout=0.0)
        q = (make_ctx(1), make_ctx(2))
        state = create_queue_state(q, clock.now())

        # Sweep falha no PR 2 -> deve retomar no PR 2 sem descartar PR 1
        reader.set_pr(1)
        snap1 = read_snapshot(reader, make_ctx(1), "omit", False)
        state, completed = apply_queue_snapshot(state, snap1, clock.now(), opts)
        self.assertIsNone(completed)
        assert state.work is not None
        self.assertEqual(state.work.remaining[0].number, 2)

        # Completa sweep e simula PR 1 mergeando na sequência
        step_round = 0

        def pr1_facts() -> PullRequestFacts:
            nonlocal step_round
            step_round += 1
            if step_round == 1:
                return make_facts(1, state="OPEN")
            return make_facts(1, state="MERGED", merged_at="2026-12-05T00:05:00Z")

        pr2_round = 0

        def pr2_facts() -> PullRequestFacts:
            nonlocal pr2_round
            pr2_round += 1
            if pr2_round <= 2:
                return make_facts(2, state="OPEN")
            return make_facts(2, state="MERGED", merged_at="2026-12-05T00:06:00Z")

        reader.set_pr(1)
        reader.set_pr(2)
        reader.facts_map[1] = pr1_facts
        reader.facts_map[2] = pr2_facts

        events: list[dict[str, Any]] = []
        verdict = run_queued(RunDependencies(reader, FakeClock(), events.append), q, opts)
        kinds = [e["kind"] for e in events]
        self.assertEqual(verdict["kind"], "COMPLETE")
        self.assertEqual(verdict["exitCode"], 0)
        self.assertEqual(kinds[0], "QUEUE")
        self.assertIn("STATUS", kinds)
        self.assertIn("ADVANCE", kinds)

    def test_retry_backoff_floor_and_cap(self) -> None:
        reader = FakeReader()
        err = WatcherQueryError(QueryFailure(kind="command-exit", retryable=True, code=1, detail="rate limit"))
        reader.facts_map[1] = lambda: (_ for _ in ()).throw(err)
        clock = FakeClock(0.0)
        events: list[dict[str, Any]] = []
        verdict = run_simple(
            RunDependencies(reader, clock, events.append),
            (make_ctx(1),),
            "single",
            False,
            PollingOptions(interval=10.0, timeout=0.0, max_query_errors=5),
        )
        self.assertEqual(verdict["kind"], "BLOCKER")
        self.assertEqual(verdict["exitCode"], 7)
        # Backoff com piso 60s e teto 300s: 60, 120, 240, 300
        self.assertEqual(clock.sleeps, [60.0, 120.0, 240.0, 300.0])

    def test_is_review_bot_avoids_human_false_positives(self) -> None:
        self.assertFalse(is_review_bot(ReviewComment("botelho", "LGTM", "a.py", 1, "2026-01-01")))
        self.assertFalse(is_review_bot(ReviewComment("sabotage", "fix typo", "a.py", 1, "2026-01-01")))
        self.assertFalse(is_review_bot(ReviewComment("alice", "The severity of this bug is high", "a.py", 1, "2026-01-01")))
        self.assertFalse(is_review_bot(ReviewComment("bob", "See description start of RFC", "a.py", 1, "2026-01-01")))

        self.assertTrue(is_review_bot(ReviewComment("copilot[bot]", "nit", "a.py", 1, "2026-01-01")))
        self.assertTrue(is_review_bot(ReviewComment("review-bot", "nit", "a.py", 1, "2026-01-01")))
        self.assertTrue(is_review_bot(ReviewComment("coderabbitai", "nit", "a.py", 1, "2026-01-01")))
        self.assertTrue(is_review_bot(ReviewComment("svc-account", "RUN_ID: run-9", "a.py", 1, "2026-01-01")))

    def test_missing_binary_raises_non_retryable_127(self) -> None:
        with self.assertRaises(WatcherQueryError) as ctx:
            _run_command(["__nonexistent_watch_pr_cmd_xyz__"])
        self.assertEqual(ctx.exception.failure.kind, "command-exit")
        self.assertFalse(ctx.exception.failure.retryable)
        self.assertEqual(ctx.exception.failure.code, 127)

    def test_queued_dedup_waiting_and_timeout_exit_5(self) -> None:
        reader = FakeReader()
        reader.set_pr(1, checks=(make_check("pending"),))
        reader.set_pr(2, checks=(make_check("passed"),))
        clock = FakeClock(0.0)
        events: list[dict[str, Any]] = []
        verdict = run_queued(
            RunDependencies(reader, clock, events.append),
            (make_ctx(1), make_ctx(2)),
            PollingOptions(interval=15.0, sweep_interval=300.0, timeout=30.0),
        )
        self.assertEqual(verdict["kind"], "TIMEOUT")
        self.assertEqual(verdict["exitCode"], 5)
        self.assertEqual(verdict["reason"]["kind"], "queued-stack")
        waits = [e for e in events if e["kind"] == "WAITING"]
        # Mesmo estado de espera repetido após timeout parcial deve ser deduplicado para 1 WAITING
        self.assertEqual(len(waits), 1)


if __name__ == "__main__":
    unittest.main()
