from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ops_control.failure_streaks import alert_failure_streaks

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
PATH = ".github/workflows/ramp.yml"


class FakeGitHub:
    def __init__(self, conclusions, *, every=timedelta(days=1), age=timedelta(0)):
        self.issues, self.comments = [], []
        self.set_runs(conclusions, every=every, age=age)

    def set_runs(self, conclusions, *, every=timedelta(days=1), age=timedelta(0)):
        """Newest first."""
        self.runs = [
            {"id": i, "conclusion": c, "html_url": f"https://run/{i}",
             "created_at": (NOW - age - every * i).isoformat().replace("+00:00", "Z")}
            for i, c in enumerate(conclusions)
        ]

    def __call__(self, path, *, method="GET", payload=None):
        if method == "POST" and path.endswith("/comments"):
            return self.comments.append(payload["body"])
        if method == "POST":
            return self.issues.append({"number": len(self.issues) + 1, "state": "open", **payload})
        if method == "PATCH":
            return self.issues[int(path.rsplit("/", 1)[1]) - 1].update(payload)
        if "/actions/workflows?" in path:
            return {"workflows": [{"id": 7, "name": "Ramp", "path": PATH, "state": "active"}]}
        if "/runs?" in path:
            return {"workflow_runs": self.runs}
        if "/jobs?" in path:
            return {"jobs": [{"steps": [{"name": "Fetch", "conclusion": "failure"}]}]}
        if "/issues?" in path:
            return list(self.issues)
        return {"default_branch": "main"}

    def check(self, **kwargs):
        return alert_failure_streaks(repository="me/data", request=self, now=NOW, **kwargs)


def test_opens_one_assigned_issue_then_updates_it():
    github = FakeGitHub(["failure"] * 3 + ["success"])
    assert github.check()["opened"] == ["Ramp (3)"]
    issue = github.issues[0]
    assert issue["assignees"] == ["me"] and "Failed step: Fetch" in issue["body"]
    github.set_runs(["failure"] * 4 + ["success"])
    assert github.check()["updated"] == ["Ramp (4)"]
    assert len(github.issues) == 1 and "failed 4 runs" in github.issues[0]["body"]


def test_two_failures_alert_only_when_spread_over_days():
    assert FakeGitHub(["failure", "failure", "success"]).check()["opened"] == []
    assert FakeGitHub(["failure", "failure", "success"], every=timedelta(days=7)).check()["opened"] == ["Ramp (2)"]


def test_cancelled_runs_neither_count_nor_break_a_streak():
    runs = ["failure", "cancelled", "failure", "success"]
    assert FakeGitHub(runs).check()["opened"] == []
    assert FakeGitHub(["cancelled", "failure", *runs]).check()["opened"] == ["Ramp (3)"]


def test_paused_workflow_is_not_reported():
    assert FakeGitHub(["failure"] * 5, age=timedelta(days=60)).check()["opened"] == []


def test_recovery_closes_and_a_later_streak_opens_a_new_issue():
    github = FakeGitHub(["failure"] * 3)
    github.check()
    github.set_runs(["success"] + ["failure"] * 3)
    assert github.check()["closed"] == ["Ramp"]
    assert github.issues[0]["state"] == "closed" and len(github.comments) == 1
    github.issues[0]["closed_at"] = "2027-01-01T12:00:00Z"
    github.set_runs(["failure"] * 3 + ["success"])
    assert github.check()["opened"] == ["Ramp (3)"]
    assert len(github.issues) == 2


def test_closing_by_hand_mutes_until_the_workflow_has_recovered():
    github = FakeGitHub(["failure"] * 3 + ["success"])
    github.check()
    github.issues[0].update(state="closed", closed_at="2026-12-31T18:00:00Z")
    assert github.check()["muted"] == ["Ramp"] and len(github.issues) == 1
    github.issues[0]["closed_at"] = "2026-12-20T00:00:00Z"      # it has succeeded since
    assert github.check()["opened"] == ["Ramp (3)"]


def test_dry_run_changes_nothing():
    github = FakeGitHub(["failure"] * 3)
    assert github.check(dry_run=True)["opened"] == ["Ramp (3)"]
    assert github.issues == []
