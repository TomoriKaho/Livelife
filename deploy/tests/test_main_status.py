"""A completed cycle, SQL counts and a responding gateway carry different evidence."""

import fcntl
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))
from livelife import main_status

spec = importlib.util.spec_from_file_location("check_main", DEPLOY / "check-main.py")
public = importlib.util.module_from_spec(spec)
spec.loader.exec_module(public)
SHA = "a" * 40


class MainStatusTests(unittest.TestCase):
    def test_model_catalog_checks_access_without_generation_or_redirect(self):
        config = {
            "AGENT_LLM_BASE_URL": "https://example.test/v1",
            "AGENT_LLM_API_KEY": "fixture",
            "AGENT_LLM_MODEL": "configured-model",
        }
        with patch.object(main_status, "build_opener") as build:
            fetch = build.return_value.open
            fetch.return_value = BytesIO(b'{"data":[{"id":"configured-model"}]}')
            self.assertEqual(main_status.model_catalog(config), "model_listed")
            request = fetch.call_args.args[0]
            self.assertEqual(
                (request.get_method(), request.full_url),
                ("GET", "https://example.test/v1/models"),
            )
            self.assertIsNone(
                build.call_args.args[1].redirect_request(
                    request, None, 302, "", {}, "https://other.test/"
                )
            )
            for code, expected in [
                (401, "access_denied"),
                (429, "rate_limited"),
                (503, "unavailable"),
                (404, "unverified"),
            ]:
                fetch.side_effect = HTTPError(
                    request.full_url, code, "private text", {}, None
                )
                self.assertEqual(main_status.model_catalog(config), expected)

    def test_public_version_drift_and_degradation_are_independent(self):
        def get(path):
            return {
                "/staging/runtime-config.json": (
                    {
                        "backend_sha": SHA,
                        "frontend_sha": SHA,
                        "environment": "main",
                        "backend_mode": "staging",
                        "api_base_url": public.ORIGIN + "/api/staging/",
                    },
                    None,
                ),
                "/api/staging/health/ready": (
                    {"status": "ok", "database": "connected"},
                    "b" * 40,
                ),
                "/api/staging/content/articles?limit=1": ({"items": []}, SHA),
                "/api/staging/recommendations?limit=1": (
                    {"items": [{}], "degraded": True, "mode": "general"},
                    SHA,
                ),
            }[path]

        report = public.inspect_public(SHA, get)
        self.assertTrue(report["database_connection"]["version_mismatch"])
        self.assertEqual(report["public_articles"]["status"], "empty")
        self.assertEqual(report["public_recommendations"]["status"], "degraded")

    def test_recommendation_items_determine_health_and_exit_code(self):
        cases = [
            ({"items": [{}]}, False, "ok", 0),
            ({"items": [{}]}, True, "degraded", 1),
            ({"items": []}, False, "empty", 1),
            ({"items": []}, True, "empty", 1),
            ({"items": None}, False, "unverified", 1),
            ({"items": {}}, False, "unverified", 1),
            ({}, False, "unverified", 1),
        ]
        for payload, degraded, status, exit_code in cases:
            with self.subTest(payload=payload, degraded=degraded):
                responses = {
                    "/staging/runtime-config.json": (
                        {
                            "environment": "main",
                            "backend_mode": "staging",
                            "api_base_url": public.ORIGIN + "/api/staging/",
                            "frontend_sha": SHA,
                            "backend_sha": SHA,
                        },
                        None,
                    ),
                    "/api/staging/health/ready": (
                        {"status": "ok", "database": "connected"},
                        SHA,
                    ),
                    "/api/staging/content/articles?limit=1": (
                        {
                            "items": [{"fetched_at": "2026-12-09T00:00:00+00:00"}],
                        },
                        SHA,
                    ),
                    "/api/staging/recommendations?limit=1": (
                        {
                            "mode": "general",
                            "degraded": degraded,
                            **payload,
                        },
                        SHA,
                    ),
                }
                report = public.inspect_public(SHA, responses.__getitem__)
                self.assertEqual(report["public_recommendations"]["status"], status)
                with (
                    patch.object(public, "inspect_public", return_value=report),
                    patch.object(
                        sys, "argv", ["check-main.py", "--expected-backend-sha", SHA]
                    ),
                    patch("builtins.print"),
                ):
                    self.assertEqual(public.main(), exit_code)

    def test_exited_stale_and_wrong_release_cycle(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(main_status.subprocess, "run") as run,
        ):
            root = Path(tmp)
            now = datetime.now(UTC)
            (root / "supervisor").mkdir()
            log = root / "supervisor/rec.log"
            event = {
                "event": "recommendations_cycle_completed",
                "sha": SHA,
                "pid": 456,
                "completed_at": now.isoformat(),
            }
            run.return_value.returncode = 0
            run.return_value.stdout = "rec RUNNING pid 456, uptime 0:10:00"
            log.write_text(json.dumps(event))

            def check(when):
                return main_status.recommendation_worker(root, "rec", SHA, 300, when)[
                    "status"
                ]

            self.assertEqual(check(now), "ok")
            self.assertEqual(check(now + timedelta(seconds=301)), "stale_cycle")
            for changes in ({"sha": "b" * 40}, {"pid": 123}):
                log.write_text(json.dumps({**event, **changes}))
                self.assertEqual(check(now), "no_verified_cycle")
            run.return_value.stdout = "rec EXITED today"
            self.assertEqual(check(now), "exited")

    def test_index_lock_and_missing_state_do_not_create_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "worker.lock"
            self.assertEqual(
                main_status.index_worker(lock)["status"], "no_active_worker"
            )
            self.assertFalse(lock.exists())
            with lock.open("w") as active:
                fcntl.flock(active, fcntl.LOCK_EX)
                self.assertEqual(
                    main_status.index_worker(lock)["status"], "active_lock"
                )
            self.assertEqual(
                main_status.index_worker(lock)["status"], "no_active_worker"
            )
