"""Alert when any workflow keeps failing, one GitHub issue per workflow.

The registry (``pipelines.yaml``) watches a few pipelines in depth; most
workflows are not in it, so a collector could fail for weeks with only a red
mark in the Actions tab. This looks at every active workflow's recent runs on
the default branch and needs no registration.

An issue opens once a workflow has failed three times in a row, or twice over
at least six days (so weekly and monthly jobs do not wait months). It is
refreshed quietly while the failures go on and closed when a run succeeds.
Closing it by hand mutes it until the workflow has recovered once.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import Any, Callable

LABEL = "failure-streak"
FAILED = {"failure", "timed_out", "startup_failure"}
MIN_FAILURES = 3
SLOW_MIN_FAILURES = 2
SLOW_SPAN = timedelta(days=6)
# A workflow with no run for this long is paused, not failing. Longer than a
# month, so monthly jobs stay covered.
DORMANT_AFTER = timedelta(days=45)
RUNS_PER_PAGE = 100
_MARKER = re.compile(r"<!-- failure-streak: (?P<path>\S+) (?P<state>failing|recovered) -->")


@dataclass(frozen=True)
class Streak:
    path: str
    name: str
    failures: int
    capped: bool            # every run on the page failed: the true count may be higher
    first_failed_at: str
    latest_failed_at: str
    latest_run_id: int
    latest_run_url: str
    last_success_at: str | None

    @property
    def count_text(self) -> str:
        return f"{self.failures}+" if self.capped else str(self.failures)


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def failure_streak(workflow: dict[str, Any], runs: list[dict[str, Any]], *, now: datetime) -> Streak | None:
    """The run of failures up to the newest decided run, or None when it passed."""
    # Cancelled and skipped runs say nothing about whether the job works.
    decided = [r for r in runs if r.get("conclusion") in FAILED | {"success"}]
    decided.sort(key=lambda r: r["created_at"], reverse=True)
    failed = []
    last_success = None
    for run in decided:
        if run["conclusion"] == "success":
            last_success = run["created_at"]
            break
        failed.append(run)
    if not failed or now - _time(failed[0]["created_at"]) > DORMANT_AFTER:
        return None
    return Streak(
        path=workflow["path"],
        name=workflow["name"],
        failures=len(failed),
        capped=last_success is None and len(runs) >= RUNS_PER_PAGE,
        first_failed_at=failed[-1]["created_at"],
        latest_failed_at=failed[0]["created_at"],
        latest_run_id=failed[0]["id"],
        latest_run_url=failed[0]["html_url"],
        last_success_at=last_success,
    )


def should_alert(streak: Streak) -> bool:
    span = _time(streak.latest_failed_at) - _time(streak.first_failed_at)
    return streak.failures >= MIN_FAILURES or (streak.failures >= SLOW_MIN_FAILURES and span >= SLOW_SPAN)


def title_for(streak: Streak) -> str:
    return f"[Failing] {streak.name}"


def body_for(streak: Streak, failed_steps: list[str]) -> str:
    lines = [
        f"<!-- failure-streak: {streak.path} failing -->",
        f"**{streak.name}** has failed {streak.count_text} runs in a row, so its data is probably not updating.",
        "",
        f"- Failing since: {streak.first_failed_at}",
        f"- Last success: {streak.last_success_at or 'none in the runs checked'}",
        f"- Latest failure: {streak.latest_run_url}",
    ]
    if failed_steps:
        lines.append(f"- Failed step: {'; '.join(failed_steps)}")
    lines += [
        f"- Workflow: `{streak.path}`",
        "",
        "This issue closes itself when a run succeeds. Closing it by hand mutes it until then.",
    ]
    return "\n".join(lines)


def _tracked(issue: dict[str, Any]) -> tuple[str, str] | None:
    match = _MARKER.search(issue.get("body") or "")
    if match is None or issue.get("pull_request"):
        return None
    return match["path"], match["state"]


def _muted(issues: list[dict[str, Any]], streak: Streak) -> bool:
    """Closed by hand, and the workflow has not succeeded since."""
    for issue in issues:
        if issue["state"] != "closed" or _tracked(issue)[1] != "failing":
            continue
        if streak.last_success_at is None or _time(streak.last_success_at) < _time(issue["closed_at"]):
            return True
    return False


def alert_failure_streaks(
    *,
    repository: str,
    request: Callable[..., Any],
    now: datetime,
    dry_run: bool = False,
) -> dict[str, list[str]]:
    """Open, refresh and close the issues. ``request(path, method=, payload=)`` calls the API."""
    base = f"/repos/{repository}"
    branch = request(base)["default_branch"]
    workflows: list[dict[str, Any]] = []
    while True:
        page = request(f"{base}/actions/workflows?per_page=100&page={len(workflows) // 100 + 1}")
        workflows += page["workflows"]
        if len(page["workflows"]) < 100:
            break

    issues: dict[str, list[dict[str, Any]]] = {}
    page_number = 1
    while True:
        batch = request(f"{base}/issues?labels={LABEL}&state=all&per_page=100&page={page_number}")
        for issue in batch:
            tracked = _tracked(issue)
            if tracked:
                issues.setdefault(tracked[0], []).append(issue)
        if len(batch) < 100:
            break
        page_number += 1

    done: dict[str, list[str]] = {"opened": [], "updated": [], "closed": [], "muted": []}
    for workflow in workflows:
        if workflow["state"] != "active":
            continue
        runs = request(
            f"{base}/actions/workflows/{workflow['id']}/runs"
            f"?branch={branch}&status=completed&per_page={RUNS_PER_PAGE}"
        )["workflow_runs"]
        known = issues.get(workflow["path"], [])
        opened = [i for i in known if i["state"] == "open"]
        streak = failure_streak(workflow, runs, now=now)
        if streak is None:
            decided = [r for r in runs if r.get("conclusion") in FAILED | {"success"}]
            latest = max(decided, key=lambda r: r["created_at"], default=None)
            if latest is None or latest["conclusion"] != "success":
                continue                        # dormant: not evidence of a recovery
            for issue in opened:
                done["closed"].append(workflow["name"])
                if dry_run:
                    continue
                request(f"{base}/issues/{issue['number']}/comments", method="POST",
                        payload={"body": f"Recovered: {latest['html_url']} succeeded."})
                request(f"{base}/issues/{issue['number']}", method="PATCH", payload={
                    "state": "closed",
                    "body": issue["body"].replace(f"{workflow['path']} failing -->", f"{workflow['path']} recovered -->"),
                })
            continue
        if not opened and not should_alert(streak):
            continue
        if not opened and _muted(known, streak):
            done["muted"].append(workflow["name"])
            continue
        done["updated" if opened else "opened"].append(f"{workflow['name']} ({streak.count_text})")
        if dry_run:
            continue
        jobs = request(f"{base}/actions/runs/{streak.latest_run_id}/jobs?per_page=100")["jobs"]
        steps = [s["name"] for job in jobs for s in job.get("steps") or [] if s.get("conclusion") in FAILED]
        payload = {"title": title_for(streak), "body": body_for(streak, steps)}
        if opened:
            request(f"{base}/issues/{opened[0]['number']}", method="PATCH", payload=payload)
        else:
            # Assigned to the owner: an assignment notifies even without watching the repository.
            request(f"{base}/issues", method="POST",
                    payload={**payload, "labels": [LABEL], "assignees": [repository.split("/")[0]]})
    return done
