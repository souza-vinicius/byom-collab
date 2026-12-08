"""Renderização de vereditos do watch-pr em JSON compacto (NDJSON) ou texto legível."""

from __future__ import annotations

import json
from typing import Any, Sequence


def render_json(verdict: dict[str, Any]) -> str:
    return json.dumps(verdict, separators=(",", ":"), ensure_ascii=False) + "\n"


def _ci_cell(row: dict[str, Any]) -> str:
    if row["kind"] != "open":
        return "\u2014"
    ci = row["ci"]
    was = ", was ✅" if ci.get("hadPreviousPassingCi") else ""
    kind = ci["kind"]
    if kind == "ci-clean":
        return "✅"
    if kind == "ci-pending":
        return f"⏳ {len(ci['pending'])} pending{was}"
    if kind == "ci-failing":
        pending = ci.get("pending") or []
        pend_txt = f", {len(pending)} pending" if pending else ""
        return f"❌ {len(ci['failed'])} failed{pend_txt}{was}"
    if kind == "ci-github-rejected":
        return f"❌ GitHub reports failing checks{was}"
    raise ValueError(f"ci kind desconhecido: {kind}")


def _review_cell(row: dict[str, Any]) -> str:
    if row["kind"] != "open":
        return "\u2014"
    open_count = len(row.get("threads", ()))
    if row.get("reviewAutomationRunning"):
        return f"🤖 running, {open_count} open" if open_count else "🤖 running"
    return f"📝 {open_count} open" if open_count else "✅"


def _merge_cell(row: dict[str, Any]) -> str:
    if row["kind"] == "merged":
        return "✅ merged"
    if row["kind"] == "closed":
        return "❌ closed"
    facts = row["facts"]
    if facts.get("isDraft"):
        return "⏸ draft"
    if facts.get("reviewDecision") == "CHANGES_REQUESTED":
        return "⚠️ changes requested"
    if (
        facts.get("mergeable") == "CONFLICTING"
        or facts.get("mergeStateStatus") in ("DIRTY", "CONFLICTING")
    ):
        return "⚠️ conflict"
    return "✅"


def render_status_table(rows: Sequence[dict[str, Any]]) -> str:
    lines = ["| PR | CI | Review | Merge |", "| --- | --- | --- | --- |"]
    for row in rows:
        ctx = row["context"]
        url = f"https://github.com/{ctx['owner']}/{ctx['repo']}/pull/{ctx['number']}"
        lines.append(
            f"| [#{ctx['number']}]({url}) | {_ci_cell(row)} | {_review_cell(row)} | {_merge_cell(row)} |"
        )
    return "\n".join(lines) + "\n"


def _thread_line(thread: dict[str, Any]) -> str:
    comment = thread.get("firstComment")
    path = comment.get("path") if comment else None
    line = comment.get("line") if comment else None
    author = comment.get("authorLogin") if comment else None
    body = (comment.get("body") or "") if comment else ""
    first = body.splitlines()[0][:180] if body.splitlines() else ""
    return " ".join(
        [
            str(thread["id"]),
            str(path if path is not None else "None"),
            str(line if line is not None else "None"),
            str(author if author is not None else "None"),
            f"isReviewBot={str(bool(thread.get('isReviewBot'))).lower()}",
            f"botReviewPasses={thread.get('botReviewPasses', 0)}",
            first,
        ]
    )


def _render_blocker(blocker: dict[str, Any]) -> str:
    kind = blocker["kind"]
    if kind == "merge-conflicts":
        return "\n".join(
            [
                "BLOCKER: merge-conflicts",
                f"pr={blocker['pr']['number']}",
                f"mergeable={blocker['facts']['mergeable']}",
                f"mergeStateStatus={blocker['facts']['mergeStateStatus']}",
                "action=resolve merge conflicts before waiting for CI",
            ]
        )
    if kind == "review-threads":
        threads = blocker.get("threads", ())
        return "\n".join(
            [
                "BLOCKER: review-threads",
                f"pr={blocker['pr']['number']}",
                f"unresolved={len(threads)}",
                *(_thread_line(t) for t in threads),
            ]
        )
    if kind == "failing-checks":
        ci = blocker["ci"]
        failed = ci.get("failed", ()) if ci["kind"] == "ci-failing" else ()
        details = [
            f"{c['name']} {c['reportedState']} {c['description']} {c['link']}"
            for c in failed
        ]
        if ci["kind"] == "ci-github-rejected":
            gh = ci["github"]
            details.extend(
                [
                    f"mergeStateStatus={gh['mergeStateStatus']}",
                    f"headRollupState={gh['headRollupState']}",
                ]
            )
        return "\n".join(
            [
                "BLOCKER: failing-checks",
                f"pr={blocker['pr']['number']}",
                f"failed={len(failed)}",
                *details,
            ]
        )
    if kind == "merge-gate":
        reason = blocker["reason"]
        if reason == "closed-without-merge":
            action = "restore or remove the closed PR from the queued stack"
        elif reason == "draft-pr":
            action = "mark the PR ready for review before waiting for the merge queue"
        else:
            action = "resolve the changes-requested review before waiting for the merge queue"
        return "\n".join(
            [
                f"BLOCKER: {reason}",
                f"pr={blocker['pr']['number']}",
                f"action={action}",
            ]
        )
    if kind == "status-query":
        return "\n".join(
            [
                "BLOCKER: status-query",
                f"failures={blocker['failures']}",
                f"detail={blocker['failure']['detail']}",
                "action=verify current PR context, GitHub authentication, and API availability, then rearm",
            ]
        )
    raise ValueError(f"bloqueador desconhecido: {kind}")


def render_pretty(verdict: dict[str, Any]) -> str:
    kind = verdict["kind"]
    if kind == "QUEUE":
        q = verdict["queue"]
        plural = "" if len(q) == 1 else "s"
        nums = ",".join(f"#{pr['number']}" for pr in q)
        return f"QUEUE: captured {len(q)} PR{plural} bottom-to-top: {nums}\n"
    if kind == "STATUS":
        return render_status_table(verdict["rows"])
    if kind == "WAITING":
        frontier = verdict["frontier"]["number"]
        reason = verdict["reason"]
        if reason["kind"] == "pending-checks":
            n = len(reason["pending"])
            plural = "" if n == 1 else "s"
            return f"WAITING: frontier=#{frontier}; {n} check{plural} pending\n"
        n = reason["unmergedCount"]
        plural = "" if n == 1 else "s"
        return f"WAITING: frontier=#{frontier} is blocker-free; waiting for merge queue ({n} PR{plural} unmerged)\n"
    if kind == "ADVANCE":
        return f"ADVANCE: merged #{verdict['merged']['number']}; next=#{verdict['frontier']['number']}; remaining={verdict['remaining']}\n"
    if kind == "RETRY":
        return f"RETRY: GitHub status query failed; retrying in {verdict['retryInSeconds']}s\ndetail={verdict['failure']['detail']}\n"
    if kind == "BLOCKER":
        return _render_blocker(verdict["blocker"]) + "\n"
    if kind == "READY":
        scope = verdict["scope"]
        detail = ""
        if scope["kind"] == "single" and scope["pr"]["kind"] == "ready-pr":
            proof = scope["pr"]["proof"]
            draft_allowed = proof["gate"]["draft"] == "draft-allowed"
            note = "\nnote=draft allowed (--allow-draft); leave draft \u2014 do not mark ready" if draft_allowed else ""
            detail = (
                f"\nmergeStateStatus={proof['ci']['github']['mergeStateStatus']}"
                f"\nreviewDecision={proof['gate']['reviewDecision']}"
                f"\nisDraft={'true' if draft_allowed else 'false'}"
                f"{note}"
            )
        return f"READY: no merge conflicts, no unresolved review threads, no failing or pending checks{detail}\n"
    if kind == "COMPLETE":
        n = len(verdict["queue"])
        plural = "" if n == 1 else "s"
        return f"COMPLETE: queued stack merged ({n} PR{plural})\n"
    if kind == "TIMEOUT":
        reason = verdict["reason"]
        if reason["kind"] == "pending-checks":
            return "TIMEOUT: checks still pending\n"
        if reason["kind"] == "status-unavailable":
            return "TIMEOUT: GitHub status remained unavailable\n"
        n = reason["unmergedCount"]
        plural = "" if n == 1 else "s"
        return f"TIMEOUT: queued stack still has {n} PR{plural} unmerged; frontier=#{reason['frontier']['number']}\n"
    raise ValueError(f"veredito desconhecido: {kind}")
