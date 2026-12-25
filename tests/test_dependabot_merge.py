import os
import unittest
from unittest.mock import patch

from deploy import dependabot_merge as m


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.repo = "example/app"
        self.sha = "a" * 40
        self.base = "b" * 40
        self.pr = {
            "number": 7,
            "state": "open",
            "draft": False,
            "mergeable_state": "clean",
            "user": {"login": m.BOT, "id": 49699333},
            "changed_files": 1,
            "commits": 1,
            "head": {
                "repo": {"full_name": self.repo},
                "ref": "dependabot/npm_and_yarn/frontend/pkg",
                "sha": self.sha,
            },
            "base": {"ref": "main", "sha": self.base},
        }
        self.runs = [
            dict(
                id=i,
                path=path,
                head_sha=self.sha,
                head_branch=self.pr["head"]["ref"],
                head_repository=self.pr["head"]["repo"],
                event="pull_request",
                status="completed",
                conclusion="success",
            )
            for i, path in enumerate((m.VERIFY, m.CPU))
        ]
        self.jobs = [dict(name=name, conclusion="success") for name in sorted(m.JOBS)]
        self.audit = next(j for j in self.jobs if j["name"] == "security-audit")
        self.audit["steps"] = [
            dict(name=n, conclusion="success")
            for n in ("Verify Pillow mitigation", "pip-audit (Python lock files)")
        ]
        self.commit = {"author": self.pr["user"], "commit": {"verification": {"verified": True}}}
        self.file = dict(filename="frontend/package.json", status="modified")
        self.writes = []
        self.checks = [dict(name="CodeQL", conclusion="success")]
        self.enterContext(patch.dict(os.environ, GITHUB_REPOSITORY=self.repo))

    def request(self, path, body=None):
        if body:
            self.writes.append((path, body))
            return {"merged": True}
        if path.startswith("pulls?"):
            return [self.pr]
        if path.startswith("actions/runs?"):
            return dict(total_count=len(self.runs), workflow_runs=self.runs)
        if path.startswith("actions/runs/"):
            jobs = self.jobs if "/0/" in path else [dict(name="sandybridge-build", conclusion="success")]
            return dict(total_count=len(jobs), jobs=jobs)
        if path.startswith("compare/"):
            return {"status": "ahead"}
        if "/check-runs?" in path:
            return dict(total_count=len(self.checks), check_runs=self.checks)
        if path.endswith("/status"):
            return dict(total_count=0, state="pending")
        return {
            "pulls/7": self.pr,
            "pulls/7/commits": [self.commit],
            "pulls/7/files": [self.file],
            "commits/main": {"sha": self.base},
        }[path.split("?")[0]]

    def test_exact_sha(self):
        m.main(self.request)
        self.assertEqual(self.writes, [("pulls/7/merge", dict(sha=self.sha, merge_method="merge"))])

    def test_non_frontend_does_not_need_cpu(self):
        self.file["filename"] = "terminal_service/requirements.in"
        self.runs.pop()
        m.main(self.request)
        self.assertEqual(len(self.writes), 1)

    def test_incomplete_or_failed(self):
        with patch.dict(self.audit["steps"][0], conclusion="skipped"):
            m.main(self.request)
        with patch.dict(self.audit, steps=[]):
            m.main(self.request)
        for state in ("cancelled", "failure", "skipped", None):
            with patch.dict(next(j for j in self.jobs if j["name"] == "security-audit"), conclusion=state):
                m.main(self.request)
        self.jobs.pop()
        m.main(self.request)
        self.assertFalse(self.writes)

    def test_cpu_and_external_checks(self):
        with patch.dict(self.checks[0], conclusion="failure"):
            m.main(self.request)
        self.runs.pop()
        m.main(self.request)
        self.assertFalse(self.writes)

    def test_identity_and_freshness(self):
        for target, change in [
            (self.pr, dict(draft=True)),
            (self.pr["user"], dict(id=10)),
            (self.pr["head"]["repo"], dict(full_name="another/fork")),
            (self.commit["commit"]["verification"], dict(verified=False)),
            (self.file, dict(filename=".github/workflows/verify.yml")),
            (self.runs[0], dict(head_sha="c" * 40)),
            (self.runs[0], dict(event="push")),
            (self.pr, dict(mergeable_state="blocked")),
        ]:
            with patch.dict(target, change):
                m.main(self.request)
        self.assertFalse(self.writes)

    def test_changed_during_checks(self):
        def changed(path):
            if path == "commits/main":
                return {"sha": "d" * 40}
            return self.request(path)

        self.assertIsNotNone(m.gate(7, self.repo, changed, self.sha))
        self.assertIsNotNone(m.gate(7, self.repo, self.request, "e" * 40))
