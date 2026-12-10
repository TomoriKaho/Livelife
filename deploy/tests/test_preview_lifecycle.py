"""Drive workflow_run and schedule with GitHub metadata and a temporary registry."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_actions import control, REPO, A, B
from test_web import artifact, Runtime
from test_web_actions import Metadata
from livelife.manager import dispatch
from livelife.registry import Registry
from livelife.web_actions import web_environment


class NoticeMetadata(Metadata):
    def __init__(self):
        super().__init__()
        self.pull = {"number": 40, "state": "open", "head": {"repo": {"full_name": REPO}, "ref": "feature", "sha": B},
                     "base": {"repo": {"full_name": REPO}}}
        self.run = {"id": 20, "name": "PR preview notice", "display_title": "PR preview notice",
                    "path": ".github/workflows/pr-preview-notice.yml", "event": "pull_request",
                    "repository": {"full_name": REPO}, "head_repository": {"full_name": REPO},
                    "head_sha": B, "head_branch": "feature", "conclusion": "success", "pull_requests": []}

    def call(self, path):
        if "/actions/runs/" in path:
            return self.run
        if path.endswith("/pulls/40"):
            return self.pull
        if "/pulls?" in path and "main" not in path:
            if "state=open" in path and self.pull["state"] == "closed":
                return []
            return [self.pull]
        return super().call(path)


class PreviewLifecycleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(os.environ, LIVELIFE_FRONTEND_ENABLED="true", LIVELIFE_ANDROID_ENABLED="false"))
        self.registry = Registry(directory.name, Runtime(), "https://192.144.253.40")
        self.registry.deploy("main", A, 1, b"backend")
        self.c = control.Controller.__new__(control.Controller)
        self.github = self.c.github = NoticeMetadata()
        self.c.repo = REPO
        self.c.generation = 90001
        self.c.summary = Mock()
        self.c.rpc = Mock(side_effect=lambda req: dispatch(self.registry, req))
        self.key = web_environment("feature")

    def notify(self, ident):
        self.github.run["id"] = ident
        event = {"workflow_run": {"id": ident, "name": "PR preview notice", "head_sha": A}}
        self.c.handle("workflow_run", event)

    def publish(self):
        manifest, bundle = artifact(B, 2)
        return self.c.sync_web("feature", B, manifest, bundle, 2001)["build_id"]

    def test_delayed_and_duplicate_notices_follow_current_state(self):
        build = self.publish()
        with patch.dict(self.github.run, pull_requests=[{"number": 40}]):
            self.notify(20)
        self.github.pull["state"] = "closed"
        self.registry.deploy("pr:40", B, 2001, b"backend")
        with patch.dict(os.environ, LIVELIFE_ANDROID_ENABLED="true"):
            self.notify(21)
            self.notify(21)
        with self.assertRaisesRegex(ValueError, "no active deployment"):
            self.registry.lookup("pr:40")
        self.assertEqual(self.registry.web.lookup(self.key)["last_build"], build)
        self.assertEqual(self.registry.apks.lookup("pr-40")["status"], "released")
        self.github.pull["state"] = "open"
        self.notify(22)
        self.notify(21)  # Old close observed after reopening.
        self.assertEqual(self.registry.web.lookup(self.key)["build_id"], build)
        self.assertEqual(self.registry.lookup("main")["backend_sha"], A)

    def test_unrelated_or_untrusted_notice_never_calls_registry(self):
        for changes in ({"repository": {"full_name": "other/repo"}}, {"head_repository": None},
                        {"path": ".github/workflows/other.yml"}, {"event": "push"}, {"conclusion": "failure"},
                        {"head_sha": A}, {"head_branch": "main"}, {"pull_requests": [{"number": 40}, {"number": 41}]}):
            with self.subTest(changes=changes), patch.dict(self.github.run, changes):
                self.notify(20)
        with patch.dict(self.github.pull["head"], repo={"full_name": "fork/Livelife"}):
            self.notify(20)
        with patch.dict(self.github.pull["base"], repo={"full_name": "other/repo"}):
            self.notify(20)
        self.c.rpc.assert_not_called()
        self.assertEqual(self.github.comments, [])

    def test_old_close_keeps_branch_environment_for_another_open_pr(self):
        self.publish()
        self.github.pull["state"] = "closed"
        read = self.github.call
        with patch.object(self.github, "call", side_effect=lambda path:
                          [{"number": 41}] if "/pulls?" in path and "state=open" in path else read(path)):
            self.notify(21)
        self.assertEqual(self.registry.web.lookup(self.key)["status"], "ready")

    def test_schedule_restores_preview_after_missed_reopen(self):
        build = self.publish()
        self.github.pull["state"] = "closed"
        self.c.handle("schedule", {})
        self.assertTrue(self.registry.web.lookup(self.key)["closed"])
        self.github.pull["state"] = "open"
        self.c.generation += 1000
        self.c.handle("schedule", {})
        self.assertEqual(self.registry.web.lookup(self.key)["build_id"], build)

    def test_failed_pr_lookup_never_interpreted_as_close(self):
        self.github.run["pull_requests"] = [{"number": 40}]
        self.c.pr = Mock(side_effect=OSError("GitHub unavailable"))
        with self.assertRaises(OSError):
            self.notify(20)
        self.c.rpc.assert_not_called()
