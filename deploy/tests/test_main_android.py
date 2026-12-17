"""Main workflow callbacks, real web/APK registries and queue, stub course tools."""
import base64
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from test_actions import REPO, control
from test_android_build import apk
from test_branch_database import BranchRuntime
from test_web import A, B, C, artifact
from test_web_actions import Metadata
from livelife.build_queue import BuildQueue
from livelife.manager import dispatch
from livelife.registry import Registry

BACKEND_ONLY = "e" * 40


class MainAndroidTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, LIVELIFE_ANDROID_ENABLED="true",
                                     LIVELIFE_FRONTEND_ENABLED="true", GITHUB_RUN_ID="100"))
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runtime = BranchRuntime()
        self.runtime.ensure_built = self.runtime.ensure
        self.bundles = {}
        self.runtime.rpc = lambda request: self.bundles[request["job"]]
        self.registry = Registry(directory / "registry", self.runtime, "https://192.144.253.40")
        self.enterContext(patch.object(self.registry.apks, "write_page"))
        self.queue = BuildQueue(directory / "queue")
        self.c = control.Controller.__new__(control.Controller)
        self.meta = Metadata()
        self.meta.heads["main"] = C
        self.meta.trees[BACKEND_ONLY] = {"frontend": "fb", "backend": "new-backend"}
        self.runs = {}
        self.c.github = Mock()
        self.c.github.call.side_effect = lambda path: (self.runs[int(path.rsplit("/", 1)[1])]
                                                       if "/actions/runs/" in path else self.meta.call(path))
        self.c.repo = REPO
        self.c.generation = 100001
        self.c.rpc = lambda request: dispatch(self.registry, request)
        self.c.summary = Mock()
        self.c.check_status = Mock()
        self.c.wait_build = self.course
        self.sign = self.enterContext(patch.object(self.registry.apks, "sign", side_effect=self.sign_fixture))
        self.barrier = None
        self.after_android_build = None

    def sign_fixture(self, directory, config):
        output = directory / "test.apk"
        output.write_bytes((directory / "unsigned.apk").read_bytes())
        return output

    def course(self, request):
        component, commit = request["component"], request["sha"]
        job = str(request["run_id"]).zfill(32)
        if component == "backend":
            result = {"sha": commit, "available": True}
        elif component == "frontend":
            result, data = artifact(commit, request["run_id"])
            self.bundles[job] = {"manifest": result, "bundle": base64.b64encode(data).decode()}
        else:
            job = self.queue.submit(request)["id"]
            config = request["config"]
            data = apk(config)
            result = {"config": config, "digest": hashlib.sha256(data).hexdigest()}
            self.bundles[job] = {"manifest": result, "bundle": base64.b64encode(data).decode()}
            if self.barrier:
                self.barrier.wait(timeout=5)
            if self.after_android_build:
                self.after_android_build()
        return {"id": job, "status": "success", "result": result}

    def complete(self, component, commit=C, run=10, attempt=1):
        name = component.title() + " build request"
        self.runs[run] = {"name": name, "path": f".github/workflows/{component}-checks.yml",
                          "conclusion": "success", "event": "push", "head_repository": {"full_name": REPO},
                          "head_branch": "main", "head_sha": commit, "id": run, "run_attempt": attempt}
        self.c.generation += 1000
        self.c.handle("workflow_run", {"workflow_run": {"name": name, "id": run}})

    def assert_package(self, commit, code=1):
        result = self.registry.apks.lookup("main")
        self.assertEqual((result["status"], result["frontend_sha"], result["version_code"]), ("ready", commit, code))

    def test_frontend_waits_then_backend_backfills_once_even_on_redelivery(self):
        self.complete("frontend", run=12)
        self.assertEqual(self.registry.apks.lookup("main")["status"], "missing")
        self.complete("backend", run=11)  # Smaller source run ID, later completion.
        self.assert_package(C)
        self.complete("backend", run=11, attempt=2)
        self.complete("frontend", run=12, attempt=2)
        self.assert_package(C)
        self.sign.assert_called_once()

    def test_backend_first_waits_for_new_frontend_and_ignores_old_event(self):
        self.meta.heads["main"] = A
        self.complete("backend", A, 8)
        self.complete("frontend", A, 9)
        self.meta.heads["main"] = C
        self.complete("backend", C, 11)
        self.complete("frontend", A, 9)
        self.assert_package(A)
        self.complete("frontend", C, 12)
        self.assert_package(C, 2)

    def test_later_backend_only_head_backfills_verified_frontend_then_reuses_it(self):
        self.complete("frontend", run=12)
        self.meta.heads["main"] = BACKEND_ONLY
        self.complete("backend", BACKEND_ONLY, 16)
        self.assert_package(C)
        self.assertEqual(self.registry.apks.lookup("main")["backend_sha"], BACKEND_ONLY)
        self.c.sync_android("main")  # Scheduled reconciliation.
        self.meta.heads["main"] = B  # Same frontend tree, another backend update.
        self.complete("backend", B, 17)
        self.assert_package(C)
        self.sign.assert_called_once()

    def test_concurrent_callbacks_share_one_queue_job_reservation_and_publication(self):
        self.complete("backend", run=11)
        with patch.object(self.c, "sync_android"):
            self.complete("frontend", run=12)
        self.barrier = threading.Barrier(2)
        other = copy.copy(self.c)
        other.generation += 1000
        # Let the older callback reserve first, then hold both at the queue.
        entered = threading.Event()
        def course(request):
            entered.set()
            return self.course(request)
        self.c.wait_build = course
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.c.sync_android, "main", C)
            self.assertTrue(entered.wait(5))
            second = pool.submit(other.sync_android, "main", C)
            self.assertEqual(first.result()["apk_id"], second.result()["apk_id"])
        self.assert_package(C)
        with self.queue.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs WHERE component='android'").fetchone()[0], 1)
        self.sign.assert_called_once()

    def test_backend_only_advance_during_frontend_checks_keeps_successful_source(self):
        for web_enabled in ("true", "false"):
            for backend_first in (True, False):
                with self.subTest(web=web_enabled, backend_first=backend_first):
                    case = MainAndroidTests()
                    case.setUp()
                    try:
                        with patch.dict(os.environ, LIVELIFE_FRONTEND_ENABLED=web_enabled):
                            def course(request):
                                result = case.course(request)
                                if request["component"] == "frontend":
                                    case.meta.heads["main"] = BACKEND_ONLY
                                    if backend_first:
                                        case.complete("backend", BACKEND_ONLY, 16)
                                return result
                            case.c.wait_build = course
                            case.complete("frontend", run=12)
                            checked = case.registry.web.lookup("main")["latest_frontend_check"]
                            self.assertIsNotNone(checked)
                            self.assertEqual(checked["source_sha"], C)
                            if not backend_first:
                                self.assertEqual(case.registry.apks.lookup("main")["status"], "missing")
                                case.complete("backend", BACKEND_ONLY, 16)
                            case.c.sync_android("main")
                            case.assert_package(C)
                            self.assertEqual(case.registry.apks.lookup("main")["backend_sha"], BACKEND_ONLY)
                            if web_enabled == "true":
                                page = case.registry.web.lookup("main")
                                self.assertEqual((page["status"], page["frontend_sha"]), ("ready", C))
                            case.sign.assert_called_once()
                    finally:
                        case.doCleanups()

    def test_delayed_frontend_callback_after_backend_only_advance_is_reusable(self):
        self.meta.heads["main"] = BACKEND_ONLY
        self.complete("backend", BACKEND_ONLY, 16)
        self.complete("frontend", C, 12)
        self.assert_package(C)
        self.assertEqual(self.registry.apks.lookup("main")["backend_sha"], BACKEND_ONLY)
        self.sign.assert_called_once()

    def test_changed_frontend_during_checks_does_not_save_or_package_old_result(self):
        def course(request):
            result = self.course(request)
            if request["component"] == "frontend":
                self.meta.heads["main"] = A
            return result
        self.c.wait_build = course
        self.complete("frontend", run=12)
        self.assertIsNone(self.registry.web.lookup("main")["latest_frontend_check"])
        self.complete("backend", A, 16)
        self.c.sync_android("main")
        self.assertEqual(self.registry.apks.lookup("main")["status"], "missing")
        self.sign.assert_not_called()

    def test_schedule_backfills_missing_apk_from_ready_web(self):
        self.complete("backend", run=11)
        with patch.object(self.c, "sync_android"):
            self.complete("frontend", run=12)
        read = self.c.github.call.side_effect
        self.c.github.call.side_effect = lambda path: [] if "/pulls?state=open" in path else read(path)
        self.c.handle("schedule", {})
        self.assert_package(C)

    def test_frontend_tree_changed_during_apk_build_cannot_publish(self):
        self.complete("backend", run=11)
        self.after_android_build = lambda: self.meta.heads.update(main=A)
        self.complete("frontend", run=12)
        self.sign.assert_not_called()
        self.assertEqual(self.registry.apks.lookup("main")["status"], "failure")

    def test_android_without_web_uses_successful_course_check_for_backfill(self):
        with patch.dict(os.environ, LIVELIFE_FRONTEND_ENABLED="false"):
            self.complete("frontend", run=12)
            self.assertEqual(self.registry.apks.lookup("main")["status"], "missing")
            self.complete("backend", run=11)
            self.assert_package(C)

    def test_failed_course_check_without_web_cannot_backfill(self):
        with patch.dict(os.environ, LIVELIFE_FRONTEND_ENABLED="false"):
            with patch.object(self.c, "wait_build", return_value={"status": "failure", "error": "test failure"}):
                with self.assertRaisesRegex(RuntimeError, "test failure"):
                    self.complete("frontend", run=12)
            self.complete("backend", run=11)
        self.sign.assert_not_called()
