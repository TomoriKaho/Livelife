"""Inspect the shared main web/API without an account or a database connection."""

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ORIGIN = "https://192.144.253.40"
SHA = re.compile(r"[0-9a-f]{40}")


def fetch(path):
    with urlopen(ORIGIN + path, timeout=12) as response:
        return json.load(response), response.headers.get("X-Livelife-Backend-SHA")


def sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError("invalid commit")
    return value


def inspect_public(expected=None, get=fetch):
    report = {}
    configured = None
    try:
        config, _ = get("/staging/runtime-config.json")
        if (
            config["environment"],
            config["backend_mode"],
            config["api_base_url"].rstrip("/"),
        ) != ("main", "staging", ORIGIN + "/api/staging"):
            raise ValueError("unexpected pairing")
        frontend, configured = sha(config["frontend_sha"]), sha(config["backend_sha"])
        report["web"] = {
            "status": "ok",
            "frontend_sha": frontend,
            "backend_sha": configured,
        }
    except (OSError, URLError, KeyError, TypeError, ValueError, AttributeError):
        report["web"] = {"status": "unverified"}

    for name, endpoint in (
        ("database_connection", "health/ready"),
        ("public_articles", "content/articles?limit=1"),
        ("public_recommendations", "recommendations?limit=1"),
    ):
        try:
            data, header = get("/api/staging/" + endpoint)
            observed = sha(header)
            result = {"status": "ok", "sha": observed}
            if name == "database_connection":
                if (data["status"], data["database"]) != ("ok", "connected"):
                    result["status"] = "degraded"
            elif name == "public_articles":
                rows = data["items"]
                if not isinstance(rows, list):
                    raise ValueError("invalid items")
                fetched = (
                    datetime.fromisoformat(rows[0]["fetched_at"]) if rows else None
                )
                if fetched is not None and fetched.tzinfo is None:
                    raise ValueError("timezone missing")
                result["latest_fetched_at"] = fetched.isoformat() if fetched else None
                if not rows:
                    result["status"] = "empty"
            else:
                if data["mode"] != "general" or type(data["degraded"]) is not bool:
                    raise ValueError("unexpected public response")
                rows = data["items"]
                if not isinstance(rows, list):
                    raise ValueError("invalid items")
                if not rows:
                    result["status"] = "empty"
                elif data["degraded"]:
                    result["status"] = "degraded"
            if (configured and observed != configured) or (
                expected and observed != expected
            ):
                result["version_mismatch"] = True
            report[name] = result
        except HTTPError as error:
            report[name] = {"status": "unavailable", "http_status": error.code}
        except (OSError, URLError, KeyError, TypeError, ValueError, IndexError):
            report[name] = {"status": "unverified"}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expected-backend-sha", type=sha, help="full deployed main commit"
    )
    parser.add_argument(
        "--course-root", type=Path, help="inspect this existing course deployment"
    )
    parser.add_argument("--worker-program", help="name in the Livelife Supervisor")
    parser.add_argument(
        "--model-catalog",
        action="store_true",
        help="also GET the configured provider's model list on the course host",
    )
    parser.add_argument(
        "--max-cycle-age",
        type=int,
        default=900,
        help="seconds since completed inbox sync",
    )
    args = parser.parse_args()
    if args.course_root:
        if (
            not args.expected_backend_sha
            or not args.worker_program
            or args.max_cycle_age <= 0
        ):
            parser.error(
                "course inspection needs a target SHA, worker program and positive cycle age"
            )
        from livelife.main_status import inspect_course

        try:
            report = inspect_course(
                args.course_root.resolve(),
                args.expected_backend_sha,
                args.worker_program,
                args.max_cycle_age,
                args.model_catalog,
            )
        except (OSError, KeyError, TypeError, ValueError):
            report = {"release": {"status": "unverified"}}
    else:
        if args.model_catalog or args.worker_program:
            parser.error("model and worker checks require --course-root")
        report = inspect_public(args.expected_backend_sha)
    print(json.dumps({"checked_at": datetime.now(UTC).isoformat(), **report}, indent=2))
    healthy = {"ok", "configured", "active_lock", "keyword_configured", "model_listed"}
    return int(
        any(
            item["status"] not in healthy or item.get("version_mismatch")
            for item in report.values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
