"""Wait for Bond Management's required push workflows on an exact main commit."""

import re
import time

REQUIRED_WORKFLOWS = {
    "ci.yml": ("Server", "UI (Playwright)"),
    "linter.yml": ("Frappe Linter", "Vulnerable Dependency Check"),
}
REQUIRED_CHECKS = frozenset(name for jobs in REQUIRED_WORKFLOWS.values() for name in jobs)


class MainCI:
    def __init__(self, query, repo, timeout=1800):
        self.query = query
        self.repo = repo
        self.timeout = timeout

    def wait(self, sha):
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("A full merge commit SHA is required to verify main CI.")

        deadline = time.monotonic() + self.timeout
        while True:
            passed = {}
            for workflow, jobs in REQUIRED_WORKFLOWS.items():
                run = self.latest_run(workflow, sha, deadline)
                if run is None:
                    print(f"Waiting for {workflow} on main at {sha[:12]}...", flush=True)
                elif self.jobs_passed(run, jobs, sha, deadline):
                    passed[workflow] = run["html_url"]

            if len(passed) == len(REQUIRED_WORKFLOWS):
                for workflow, url in passed.items():
                    print(f"{workflow} passed on {sha[:12]} ({url}).", flush=True)
                return passed
            time.sleep(min(20, self.remaining(deadline, sha)))

    def latest_run(self, workflow, sha, deadline):
        pages = self.pages(
            f"repos/{self.repo}/actions/workflows/{workflow}/runs?event=push&branch=main&head_sha={sha}&per_page=100",
            deadline,
            sha,
        )
        runs = (
            run
            for page in pages
            for run in page["workflow_runs"]
            if run["head_sha"] == sha
            and run["head_branch"] == "main"
            and run["event"] == "push"
            and run["path"] == f".github/workflows/{workflow}"
        )
        return max(runs, key=lambda run: (run["id"], run["run_attempt"]), default=None)

    def jobs_passed(self, run, required_jobs, sha, deadline):
        url = run["html_url"]
        if run["status"] != "completed":
            print(f"Main workflow is {run['status']} for {sha[:12]} ({url}).", flush=True)
            return False
        if run["conclusion"] != "success":
            raise ValueError(f"Main workflow failed for {sha[:12]} ({run['conclusion']}): {url}")

        run_id, attempt = run["id"], run["run_attempt"]
        pages = self.pages(
            f"repos/{self.repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100",
            deadline,
            sha,
        )
        jobs = [job for page in pages for job in page["jobs"]]
        pending = []
        for name in required_jobs:
            matches = [job for job in jobs if job["name"] == name]
            if len(matches) != 1:
                raise ValueError(f"Expected exactly one {name} job in the main workflow attempt: {url}")
            job = matches[0]
            if job["head_sha"] != sha or job["run_id"] != run_id:
                raise ValueError(f"{name} did not come from the expected main commit and run: {url}")
            if job["status"] in {"queued", "in_progress"} and job["conclusion"] is None:
                pending.append(name)
            elif job["status"] != "completed" or job["conclusion"] != "success":
                raise ValueError(f"Main job {name} did not succeed: {url}")
        if pending:
            print(f"Waiting for main jobs {', '.join(pending)} ({url}).", flush=True)
        return not pending

    def pages(self, endpoint, deadline, sha):
        return self.query(
            "api", "--paginate", "--slurp", endpoint, timeout=min(60, self.remaining(deadline, sha))
        )

    @staticmethod
    def remaining(deadline, sha):
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError(f"Timed out waiting for main CI on {sha}; use --resume to retry.")
        return seconds
