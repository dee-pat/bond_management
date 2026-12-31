"""Test the GitHub Actions polling contract without network access or real sleeps."""

import contextlib
import io
import unittest
from unittest.mock import Mock, patch

from merge_ci import MainCI

SHA = "a" * 40
OTHER_SHA = "b" * 40
REPO = "example/app"


def run(run_id, workflow, **overrides):
    return {
        "id": run_id,
        "head_sha": SHA,
        "head_branch": "main",
        "event": "push",
        "path": f".github/workflows/{workflow}",
        "run_attempt": 2,
        "status": "completed",
        "conclusion": "success",
        "html_url": f"https://example.test/runs/{run_id}",
        **overrides,
    }


def jobs(run_id, *names):
    return [
        {"name": name, "run_id": run_id, "head_sha": SHA, "status": "completed", "conclusion": "success"}
        for name in names
    ]


class MainCITests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        output = contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        self.enterContext(patch("merge_ci.time.monotonic", side_effect=lambda: self.now))
        self.sleep = self.enterContext(patch("merge_ci.time.sleep", side_effect=self.advance))

    def advance(self, seconds):
        self.now += seconds

    def test_waits_for_both_workflows_on_the_exact_merge_commit(self):
        linter_jobs = jobs(20, "Frappe Linter", "Vulnerable Dependency Check")
        server_jobs = jobs(10, "Server", "UI (Playwright)")
        query = Mock(
            side_effect=[
                [{"workflow_runs": [run(90, "ci.yml", head_sha=OTHER_SHA)]}],
                [{"workflow_runs": [run(20, "linter.yml")]}],
                [{"jobs": linter_jobs}],
                [{"workflow_runs": [run(10, "ci.yml")]}],
                [{"jobs": server_jobs}],
                [{"workflow_runs": [run(20, "linter.yml")]}],
                [{"jobs": linter_jobs}],
            ]
        )

        self.assertEqual(
            MainCI(query, REPO).wait(SHA),
            {"ci.yml": "https://example.test/runs/10", "linter.yml": "https://example.test/runs/20"},
        )
        endpoints = [call.args[-1] for call in query.call_args_list]
        self.assertEqual(
            endpoints[0],
            f"repos/{REPO}/actions/workflows/ci.yml/runs?event=push&branch=main&head_sha={SHA}&per_page=100",
        )
        self.assertEqual(
            endpoints[1],
            f"repos/{REPO}/actions/workflows/linter.yml/runs?event=push&branch=main&head_sha={SHA}&per_page=100",
        )
        self.assertIn(f"repos/{REPO}/actions/runs/10/attempts/2/jobs?per_page=100", endpoints)
        self.assertNotIn(f"repos/{REPO}/actions/runs/90/attempts/2/jobs?per_page=100", endpoints)
        self.sleep.assert_called_once()

    def test_ignores_runs_for_other_branches_events_and_workflows(self):
        wrong_runs = [
            run(30, "ci.yml", head_branch="feature"),
            run(31, "ci.yml", event="pull_request"),
            run(32, "ci.yml", event="workflow_dispatch"),
            run(33, "other.yml"),
        ]
        query = Mock(return_value=[{"workflow_runs": wrong_runs}])
        with self.assertRaisesRegex(TimeoutError, SHA):
            MainCI(query, REPO, timeout=7).wait(SHA)

        self.sleep.assert_called_once_with(7)
        self.assertEqual(query.call_count, 2)
        self.assertTrue(all("/workflows/" in call.args[-1] for call in query.call_args_list))
        self.assertTrue(all(call.kwargs["timeout"] == 7 for call in query.call_args_list))

    def test_latest_attempt_must_succeed_even_if_an_older_run_passed(self):
        query = Mock(
            return_value=[
                {"workflow_runs": [run(9, "ci.yml")]},
                {"workflow_runs": [run(10, "ci.yml", conclusion="cancelled")]},
            ]
        )
        with self.assertRaisesRegex(ValueError, "cancelled"):
            MainCI(query, REPO).wait(SHA)
        query.assert_called_once()

    def test_polls_when_workflow_succeeds_before_job_status_catches_up(self):
        server_jobs = jobs(10, "Server", "UI (Playwright)")
        linter_jobs = jobs(20, "Frappe Linter", "Vulnerable Dependency Check")
        workflow = [{"workflow_runs": [run(10, "ci.yml")]}]
        linters = [{"workflow_runs": [run(20, "linter.yml")]}]
        pending = {**server_jobs[1], "status": "in_progress", "conclusion": None}
        query = Mock(
            side_effect=[
                workflow,
                [{"jobs": [server_jobs[0], pending]}],
                linters,
                [{"jobs": linter_jobs}],
                workflow,
                [{"jobs": server_jobs[:1]}, {"jobs": server_jobs[1:]}],
                linters,
                [{"jobs": linter_jobs}],
            ]
        )
        self.assertEqual(len(MainCI(query, REPO).wait(SHA)), 2)
        self.sleep.assert_called_once()

    def test_rejects_missing_duplicate_failed_or_wrong_commit_job(self):
        good = jobs(10, "Server", "UI (Playwright)")
        for bad in (
            good[:1],
            [*good, good[1]],
            [good[0], {**good[1], "conclusion": "failure"}],
            [good[0], {**good[1], "head_sha": OTHER_SHA}],
            [good[0], {**good[1], "run_id": 11}],
        ):
            with self.subTest(jobs=bad):
                query = Mock(side_effect=[[{"workflow_runs": [run(10, "ci.yml")]}], [{"jobs": bad}]])
                with self.assertRaisesRegex(ValueError, r"UI \(Playwright\)"):
                    MainCI(query, REPO).wait(SHA)

    def test_requires_a_full_commit_sha(self):
        query = Mock()
        with self.assertRaisesRegex(ValueError, "full merge commit SHA"):
            MainCI(query, REPO).wait("abc1234")
        query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
