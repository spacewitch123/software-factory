"""Tests for factory/bin: the job state machine, the gate and the router.

Each test builds a throwaway git repo with a bare `origin`, copies the factory
scripts into it, and runs them as the orchestrator would. GitHub is the
stand-in `gh` in tests/bin. Run from the repo root:

    python3 -m unittest discover -s tests
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

INTAKE = "DECISION: {decision}\nRESCOPED: no\nRISK: {risk}\nSURFACES: {surfaces}\n\n## Summary\nA small change.\n"


class FactoryCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="factory-test-")))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.state_file = self.tmp / "gh.json"
        self.env = {
            **os.environ,
            "PATH": f"{ROOT / 'tests' / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_STATE": str(self.state_file),
            "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test",
        }
        self.sh("git", "init", "-q", "--bare", "-b", "main", str(self.tmp / "origin.git"), cwd=self.tmp)
        self.repo.mkdir()
        self.sh("git", "init", "-q", "-b", "main")
        shutil.copytree(ROOT / "factory" / "bin", self.repo / "factory" / "bin",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "factory" / "config.json", self.repo / "factory" / "config.json")
        self.checks("exit 0")
        (self.repo / "app.txt").write_text("hello\n")
        (self.repo / ".gitignore").write_text("/factory/jobs/\n/.worktrees/\n__pycache__/\n")
        self.sh("git", "add", "-A")
        self.sh("git", "commit", "-q", "-m", "init")
        self.sh("git", "remote", "add", "origin", str(self.tmp / "origin.git"))
        self.sh("git", "push", "-q", "-u", "origin", "main")
        self.write_state({"login": "operator", "issues": {}, "prs": {}, "labels": []})
        self.add_issue(1, "Add a thing")

    # ---- helpers ----

    def sh(self, *cmd, cwd=None, check=True, stdin=None):
        res = subprocess.run([str(c) for c in cmd], cwd=cwd or self.repo, env=self.env,
                             capture_output=True, text=True, input=stdin)
        if check and res.returncode != 0:
            self.fail(f"{' '.join(map(str, cmd))} failed:\n{res.stdout}{res.stderr}")
        return res

    def job(self, *args, check=True, stdin=None):
        return self.sh(self.repo / "factory" / "bin" / "job", *args, check=check, stdin=stdin)

    def gate(self, job_id, check=False):
        return self.sh(self.repo / "factory" / "bin" / "gate", job_id, check=check)

    def state(self):
        return json.loads(self.state_file.read_text())

    def write_state(self, state):
        self.state_file.write_text(json.dumps(state))

    def edit_state(self, change):
        state = self.state()
        change(state)
        self.write_state(state)

    def add_issue(self, number, title, labels=("factory",)):
        self.edit_state(lambda s: s["issues"].update({str(number): {
            "number": number, "title": title, "body": "Please add it.", "author": {"login": "author"},
            "labels": list(labels), "state": "OPEN", "url": f"https://github.test/o/r/issues/{number}",
            "comments": []}}))

    def config(self, **changes):
        path = self.repo / "factory" / "config.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))

    def checks(self, body):
        path = self.repo / "factory" / "checks.sh"
        path.write_text(f"#!/usr/bin/env bash\n{body}\n")
        path.chmod(0o755)

    def dir(self, job_id):
        return self.repo / "factory" / "jobs" / job_id

    def read(self, job_id):
        return json.loads((self.dir(job_id) / "job.json").read_text())

    def labels(self, number=1):
        return self.state()["issues"][str(number)]["labels"]

    def comments(self, number=1):
        return [c["body"] for c in self.state()["issues"][str(number)]["comments"]]

    def create(self, number=1):
        return self.job("create", number).stdout.strip()

    def intake(self, job_id, decision="ACCEPT", risk="low", surfaces="none"):
        (self.dir(job_id) / "intake.md").write_text(
            INTAKE.format(decision=decision, risk=risk, surfaces=surfaces))

    def to_build(self, job_id, risk="low"):
        self.intake(job_id, risk=risk)
        self.sh(self.repo / "factory" / "bin" / "route", job_id)
        self.job("advance", job_id, "spec")
        (self.dir(job_id) / "spec.md").write_text("# Spec\n")
        self.job("advance", job_id, "build")

    def build(self, job_id, path="feature.txt", pr=7):
        """What the builder does: commit, push, open the draft PR, write build.md."""
        job = self.read(job_id)
        worktree = Path(job["worktree"])
        target = worktree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"round {job['round']}\n")
        self.sh("git", "add", "-A", cwd=worktree)
        self.sh("git", "commit", "-q", "-m", f"round {job['round']}", cwd=worktree)
        self.sh("git", "push", "-q", "origin", job["branch"], cwd=worktree)
        self.edit_state(lambda s: s["prs"].setdefault(str(pr), {
            "number": pr, "url": f"https://github.test/o/r/pull/{pr}", "state": "OPEN", "isDraft": True,
            "head": job["branch"], "comments": []}))
        (self.dir(job_id) / "build.md").write_text("STATUS: READY\n")
        self.job("advance", job_id, "gate")

    def review(self, job_id, verdict="PASS", reviewer="code"):
        job = self.read(job_id)
        (self.dir(job_id) / f"round-{job['round']}" / f"review-{reviewer}.md").write_text(f"VERDICT: {verdict}\n")

    def to_approved(self, job_id):
        self.to_build(job_id)
        self.build(job_id)
        self.assertEqual(self.gate(job_id).returncode, 0)
        self.job("advance", job_id, "review")
        self.review(job_id)
        self.job("advance", job_id, "approve")
        (self.dir(job_id) / "decision.md").write_text("APPROVE\n\n## Summary\nLooks right.\n")

    def spend(self, job_id, model="claude-opus-5-5", output_tokens=2_000_000, started_in=""):
        """A subagent transcript for the job, ending in a half-written line."""
        project = re.sub(r"[^A-Za-z0-9]", "-", str(self.repo / started_in))
        folder = self.tmp / "claude" / "projects" / project / "session" / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        lines = [
            {"type": "user", "message": {"content": f"Job: {job_id}. Job folder: {self.dir(job_id)}/. Go."}},
            {"type": "assistant", "message": {"id": "m1", "model": model,
                                              "usage": {"input_tokens": 0, "output_tokens": output_tokens}}},
        ]
        (folder / f"agent-{model}.jsonl").write_text(
            "\n".join(json.dumps(l) for l in lines) + '\n{"type": "assistant", "mess')


class CreateAndIntake(FactoryCase):
    def test_create_quotes_the_issue_and_refuses_unlabeled(self):
        job_id = self.create()
        self.assertEqual(job_id, "001-add-a-thing")
        self.assertIn("> Please add it.", (self.dir(job_id) / "issue.md").read_text())
        self.add_issue(2, "Not for the factory", labels=())
        self.config(concurrency=2)
        res = self.job("create", 2, check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("isn't labeled factory", res.stderr)

    def test_illegal_transition_is_refused(self):
        job_id = self.create()
        res = self.job("advance", job_id, "review", check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not a legal transition", res.stderr)
        self.assertEqual(self.read(job_id)["stage"], "intake")

    def test_decision_must_match_intake(self):
        job_id = self.create()
        self.intake(job_id, decision="REJECT")
        self.assertIn("not ACCEPT", self.job("advance", job_id, "spec", check=False).stderr)

    def test_accept_creates_the_worktree_and_comments_once(self):
        job_id = self.create()
        self.intake(job_id)
        self.sh(self.repo / "factory" / "bin" / "route", job_id)
        self.job("advance", job_id, "spec")
        self.assertTrue((self.repo / ".worktrees" / job_id / "app.txt").exists())
        self.assertEqual(len(self.comments()), 1)
        self.assertIn("Factory intake: ACCEPT", self.comments()[0])

    def test_accept_reuses_a_branch_left_by_an_earlier_try(self):
        job_id = self.create()
        self.intake(job_id)
        self.sh(self.repo / "factory" / "bin" / "route", job_id)
        self.sh("git", "branch", f"factory/{job_id}")
        self.job("advance", job_id, "spec")
        self.assertEqual(self.read(job_id)["stage"], "spec")

    def test_a_retried_transition_does_not_comment_twice(self):
        job_id = self.create()
        self.intake(job_id, decision="NEEDS-INFO")
        self.edit_state(lambda s: s.update(fail=["issue edit"]))
        self.assertNotEqual(self.job("advance", job_id, "needs-info", check=False).returncode, 0)
        self.assertEqual(self.read(job_id)["stage"], "intake")
        self.job("advance", job_id, "needs-info")
        self.assertEqual(len(self.comments()), 1)
        self.assertIn("factory:needs-info", self.labels())

    def test_high_risk_gets_the_opus_reviewer_and_security_adds_one(self):
        job_id = self.create()
        self.intake(job_id, risk="high", surfaces="security")
        self.sh(self.repo / "factory" / "bin" / "route", job_id)
        self.assertEqual(self.read(job_id)["agents"]["reviewers"], {"code": "opus", "security": "opus"})

    def test_reject_then_retry_requeues_the_issue(self):
        job_id = self.create()
        self.intake(job_id, decision="REJECT")
        self.job("advance", job_id, "rejected")
        self.assertNotIn("factory", self.labels())
        self.job("retry", job_id)
        self.assertIn("factory", self.labels())
        self.assertTrue((self.repo / "factory" / "jobs" / ".retired" / job_id / "job.json").exists())
        self.assertRegex(self.job("queue").stdout, r"^new\t1\t")
        self.assertEqual(self.create(), "002-add-a-thing")


class Pipeline(FactoryCase):
    def test_approved_job_waits_as_ready_to_merge_then_merges(self):
        job_id = self.create()
        self.to_approved(job_id)
        self.job("merge", job_id)
        self.assertEqual(self.read(job_id)["stage"], "ready-to-merge")
        self.assertIn("factory:ready-to-merge", self.labels())
        self.assertNotIn("factory:needs-human", self.labels())
        pr = self.state()["prs"]["7"]
        self.assertFalse(pr["isDraft"])
        self.assertEqual(pr["state"], "OPEN")
        self.assertEqual(len(pr["comments"]), 1)
        self.assertIn("ready for you to merge", pr["comments"][0])
        self.assertIn("approved: merge PR #7", self.job("queue").stdout)
        # A person merges it on GitHub; the next queue run notices.
        self.edit_state(lambda s: s["prs"]["7"].update(state="MERGED"))
        self.job("queue")
        self.assertEqual(self.read(job_id)["stage"], "merged")
        self.assertNotIn("factory:ready-to-merge", self.labels())
        self.assertFalse((self.repo / ".worktrees" / job_id).exists())

    def test_auto_merge_merges_the_pr(self):
        self.config(auto_merge=True)
        job_id = self.create()
        self.to_approved(job_id)
        self.job("merge", job_id)
        self.assertEqual(self.read(job_id)["stage"], "merged")
        self.assertEqual(self.state()["prs"]["7"]["state"], "MERGED")

    def test_feedback_on_an_approved_job_starts_another_round(self):
        job_id = self.create()
        self.to_approved(job_id)
        self.job("merge", job_id)
        self.job("feedback", job_id, stdin="Rename the file.")
        job = self.read(job_id)
        self.assertEqual((job["stage"], job["round"], job["round_limit"]), ("build", 2, 4))
        self.assertNotIn("factory:ready-to-merge", self.labels())

    def test_escalation_is_needs_human(self):
        job_id = self.create()
        self.to_approved(job_id)
        (self.dir(job_id) / "decision.md").write_text("ESCALATE\n\n## Why\nIt changes billing.\n")
        self.job("advance", job_id, "needs-human")
        self.assertIn("factory:needs-human", self.labels())
        self.assertIn("needs a human", self.state()["prs"]["7"]["comments"][0])
        self.job("reject", job_id, stdin="Not now.")
        self.assertEqual(self.read(job_id)["stage"], "rejected")
        self.assertEqual(self.state()["prs"]["7"]["state"], "CLOSED")
        self.assertEqual(self.labels(), [])

    def test_reviews_wanting_changes_run_until_the_round_limit(self):
        self.config(max_rounds=2)
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id)
        self.gate(job_id)
        self.job("advance", job_id, "review")
        self.assertIn("missing reviews", self.job("advance", job_id, "approve", check=False).stderr)
        self.review(job_id, "CHANGES")
        self.assertIn("want CHANGES", self.job("advance", job_id, "approve", check=False).stderr)
        self.job("advance", job_id, "build")
        self.build(job_id)
        self.gate(job_id)
        self.job("advance", job_id, "review")
        self.review(job_id, "CHANGES")
        self.assertIn("go to needs-human", self.job("advance", job_id, "build", check=False).stderr)
        self.job("advance", job_id, "needs-human")
        self.assertIn("Review rounds exhausted", (self.dir(job_id) / "decision.md").read_text())

    def test_build_must_be_pushed(self):
        job_id = self.create()
        self.to_build(job_id)
        (self.dir(job_id) / "build.md").write_text("STATUS: READY\n")
        self.assertIn("no commits", self.job("advance", job_id, "gate", check=False).stderr)

    def test_concurrency_holds_the_second_issue(self):
        self.add_issue(2, "Second thing")
        self.create(1)
        self.assertIn("concurrency 1 reached", self.job("create", 2, check=False).stderr)
        self.assertRegex(self.job("queue").stdout, r"(?m)^hold\t2\t")


class Gate(FactoryCase):
    def test_failing_checks_fail_the_gate(self):
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id)
        self.checks("echo broken; exit 3")
        res = self.gate(job_id)
        self.assertEqual(res.returncode, 1)
        self.assertIn("GATE: FAIL", (self.dir(job_id) / "round-1" / "checks.md").read_text())
        self.assertIn("the gate didn't pass", self.job("advance", job_id, "review", check=False).stderr)
        self.job("advance", job_id, "build")
        self.assertEqual(self.read(job_id)["round"], 2)

    def test_changing_a_protected_path_fails_the_gate(self):
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id, path="factory/bin/job")
        res = self.gate(job_id)
        self.assertEqual(res.returncode, 1)
        self.assertIn("protected paths changed: M factory/bin/job", res.stdout)

    def test_new_file_beside_protected_ones_is_allowed(self):
        self.config(protected_paths=["app.txt"])
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id, path="other.txt")
        self.assertEqual(self.gate(job_id).returncode, 0)

    def test_hanging_checks_are_stopped(self):
        self.config(checks_timeout_seconds=1)
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id)
        self.checks("sleep 60")
        res = self.gate(job_id)
        self.assertEqual(res.returncode, 1)
        self.assertIn("exit 124", res.stdout)
        self.assertIn("was stopped", (self.dir(job_id) / "round-1" / "checks.log").read_text())

    def test_stale_checks_are_refused(self):
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id)
        self.gate(job_id)
        worktree = self.read(job_id)["worktree"]
        self.sh("git", "commit", "-q", "--allow-empty", "-m", "later", cwd=worktree)
        self.assertIn("another commit", self.job("advance", job_id, "review", check=False).stderr)


class Cost(FactoryCase):
    def test_cost_reads_transcripts_and_survives_a_half_written_line(self):
        job_id = self.create()
        self.spend(job_id, output_tokens=1_000_000)
        self.job("sync", job_id)
        self.assertEqual(self.read(job_id)["cost_usd"], 20.0)

    def test_cost_counts_a_session_started_in_a_subfolder(self):
        job_id = self.create()
        self.spend(job_id, output_tokens=1_000_000, started_in="apps/mobile")
        self.job("sync", job_id)
        self.assertEqual(self.read(job_id)["cost_usd"], 20.0)

    def test_unknown_model_version_is_priced_like_its_family(self):
        job_id = self.create()
        self.spend(job_id, model="claude-opus-5-9", output_tokens=1_000_000)
        res = self.job("sync", job_id)
        self.assertEqual(self.read(job_id)["cost_usd"], 20.0)
        self.assertIn("using claude-opus-5-5's", res.stderr)

    def test_cost_cap_stops_the_job_and_feedback_lifts_it(self):
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id)
        self.gate(job_id)
        self.spend(job_id)  # $40, over the $25 cap
        res = self.job("advance", job_id, "review", check=False)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("reached the cap of $25.00", res.stderr)
        self.job("advance", job_id, "needs-human")
        self.assertIn("over its cap", (self.dir(job_id) / "decision.md").read_text())
        self.job("feedback", job_id, stdin="Carry on.")
        job = self.read(job_id)
        self.assertEqual((job["stage"], job["cost_limit"]), ("build", 65.0))
        self.build(job_id)
        self.gate(job_id)
        self.job("advance", job_id, "review")

    def test_no_cap_when_max_cost_is_null(self):
        self.config(max_cost_usd=None)
        job_id = self.create()
        self.to_build(job_id)
        self.build(job_id)
        self.gate(job_id)
        self.spend(job_id)
        self.job("advance", job_id, "review")


class LinearTracker(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("tracker", ROOT / "factory" / "bin" / "tracker.py")
        self.tracker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tracker)
        config = json.loads((ROOT / "factory" / "config.json").read_text())
        config.update(tracker="linear", linear={"team": "ENG", "project": "App", "api_key_env": "LINEAR_API_KEY"})
        self.linear = self.tracker.tracker(config)
        self.linear._operator = {"id": "u1", "name": "Op"}

    def test_keys(self):
        self.assertTrue(self.linear.valid_key("ENG-12"))
        self.assertFalse(self.linear.valid_key("12"))

    def test_needs_a_team(self):
        with self.assertRaises(self.tracker.TrackerError):
            self.tracker.tracker({"tracker": "linear", "labels": {}, "linear": {"team": None}})

    def test_only_the_operators_factory_headings_are_factory_comments(self):
        ours = {"author": {"id": "u1"}, "body": "### Factory intake: ACCEPT"}
        self.assertTrue(self.linear.is_factory(ours))
        self.assertFalse(self.linear.is_factory({**ours, "author": {"id": "u2"}}))
        self.assertFalse(self.linear.is_factory({**ours, "body": "Looks good"}))

    def test_fetch_marks_issues_of_another_project_out_of_scope(self):
        issue = {"id": "i1", "identifier": "ENG-12", "title": "T", "description": None, "url": "u",
                 "state": {"type": "started"}, "team": {"id": "t", "key": "ENG"}, "project": {"name": "Other"},
                 "creator": None, "labels": {"nodes": [{"id": "l", "name": "factory"}]},
                 "comments": {"nodes": []}}
        self.linear._api = lambda query, **variables: {"issue": issue}
        got = self.linear.fetch("ENG-12")
        self.assertFalse(got["in_scope"])
        self.assertTrue(got["open"])
        self.assertEqual(got["labels"], {"factory"})
        issue["project"] = {"name": "App"}
        self.assertTrue(self.linear.fetch("ENG-12")["in_scope"])


if __name__ == "__main__":
    unittest.main()
