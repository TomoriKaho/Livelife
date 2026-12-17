"""Course-host half of the main capability check; no control RPCs or lifecycle operations."""

import fcntl
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import model_config, retrieval_config
from .branch_database import release_id, validate_specification


def index_worker(lock_path):
    try:
        with lock_path.open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"status": "active_lock"}
            return {"status": "no_active_worker"}
    except FileNotFoundError:
        return {"status": "no_active_worker"}
    except OSError:
        return {"status": "unverified"}


def recommendation_worker(root, program, commit, max_age, now):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", program):
        raise ValueError("invalid program name")
    supervisor = root / "supervisor"
    try:
        result = subprocess.run(
            [
                str(root / "control-venv/bin/python"),
                "-m",
                "supervisor.supervisorctl",
                "-c",
                str(supervisor / "supervisord.conf"),
                "status",
                program,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        fields = result.stdout.strip().split()
        if len(fields) < 2 or fields[0] != program:
            return {"status": "unverified"}
        if fields[1] in {
            "STOPPED",
            "EXITED",
            "FATAL",
            "BACKOFF",
            "STARTING",
            "STOPPING",
        }:
            return {"status": fields[1].lower()}
        if result.returncode or len(fields) < 4 or fields[1:3] != ["RUNNING", "pid"]:
            return {"status": "unverified"}
        pid = int(fields[3].rstrip(","))
        # Project Supervisor's stdout_logfile holds only this program's cycles.
        with (supervisor / (program + ".log")).open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(0, size - 65536))
            lines = stream.read().splitlines()
        for line in reversed(lines):
            try:
                event = json.loads(line)
                if not isinstance(event, dict) or (
                    event.get("event"),
                    event.get("sha"),
                    event.get("pid"),
                ) != ("recommendations_cycle_completed", commit, pid):
                    continue
                completed = datetime.fromisoformat(event["completed_at"])
                age = (now - completed).total_seconds()
            except (ValueError, UnicodeError, KeyError, TypeError):
                continue
            return {
                "status": "ok" if 0 <= age <= max_age else "stale_cycle",
                "last_completed_at": completed.isoformat(),
            }
        return {"status": "no_verified_cycle"}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "unverified"}


class NoModelRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def model_catalog(settings):
    # Query the configured provider only; Authorization must never follow a redirect.
    proxy = {"https": settings["HTTPS_PROXY"]} if settings.get("HTTPS_PROXY") else {}
    opener = build_opener(ProxyHandler(proxy), NoModelRedirect())
    request = Request(
        settings["AGENT_LLM_BASE_URL"].rstrip("/") + "/models",
        headers={"Authorization": "Bearer " + settings["AGENT_LLM_API_KEY"]},
    )
    try:
        with opener.open(request, timeout=6) as response:
            body = response.read(1024 * 1024 + 1)
        if len(body) > 1024 * 1024:
            return "unverified"
        rows = json.loads(body)["data"]
        if not isinstance(rows, list):
            return "unverified"
        return (
            "model_listed"
            if any(
                isinstance(row, dict) and row.get("id") == settings["AGENT_LLM_MODEL"]
                for row in rows
            )
            else "model_unlisted"
        )
    except HTTPError as error:
        if error.code in {401, 403}:
            return "access_denied"
        if error.code == 429:
            return "rate_limited"
        return "unavailable" if error.code >= 500 else "unverified"
    except (OSError, URLError, KeyError, TypeError, ValueError):
        return "unverified"


def inspect_course(root, commit, program, max_age, check_model=False):
    ident = release_id(commit, "main")
    release = root / "releases" / ident
    metadata = json.loads((release / "release.json").read_text())
    spec = metadata["database"]
    validate_specification(spec)
    if spec["branch"] != "main" or metadata["sha"] != commit:
        raise ValueError("release does not match main")
    state = root / "databases" / spec["id"]
    now = datetime.now(UTC)
    report = {"release": {"status": "ok", "sha": commit}}
    try:
        settings = model_config.load(root, "be-" + commit)
        report["chat_configuration"] = {
            "status": "configured" if settings else "not_configured",
            "upstream_call": "unverified",
        }
        if settings and check_model:
            report["model_catalog"] = {"status": model_catalog(settings)}
    except ValueError:
        report["chat_configuration"] = {"status": "invalid"}
    try:
        retrieval = retrieval_config.load(root, "main")
    except ValueError:
        retrieval = None
    report["recommendation_notification_worker"] = recommendation_worker(
        root, program, commit, max_age, now
    )
    if retrieval is None:
        report["index_worker"] = {"status": "unverified"}
    elif retrieval:
        report["index_worker"] = index_worker(state / "retrieval/worker.lock")
    else:
        lock = index_worker(state / "retrieval/worker.lock")["status"]
        report["index_worker"] = {
            "status": {
                "active_lock": "active_worker_with_keyword_config",
                "no_active_worker": "keyword_configured",
                "unverified": "unverified",
            }[lock]
        }
    backend = release / "backend"
    inspector = backend
    if not (inspector / "app/capability_status.py").is_file():
        # An audited checkout can inspect the pre-inspector main release without a redeploy.
        inspector = Path(__file__).resolve().parents[2] / "backend"
    if (
        not (state / "initialized.json").is_file()
        or not (inspector / "app/capability_status.py").is_file()
    ):
        report["database_checks"] = {"status": "unverified"}
        return report
    # No chat, embedding, SMTP or deployment secrets reach release code. Pass only
    # the scalar settings that determine index coverage for this deployment profile.
    env = {
        key: value
        for key, value in (retrieval or {}).items()
        if key
        in {
            "RETRIEVAL_MODE",
            "EMBEDDING_MODEL",
            "EMBEDDING_MODEL_REVISION",
            "EMBEDDING_DIMENSIONS",
            "RETRIEVAL_CHUNK_CHARS",
            "RETRIEVAL_OVERLAP_CHARS",
        }
    }
    env["PYTHON_DOTENV_DISABLED"] = "1"
    env.setdefault("RETRIEVAL_MODE", "keyword")
    try:
        result = subprocess.run(
            [
                str(release / ".venv/bin/python"),
                "-B",
                "-m",
                "app.capability_status",
                str(state / "postgres"),
                str(backend / "alembic.ini"),
            ],
            cwd=inspector,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=45,
        )
        if result.returncode:
            raise ValueError("database inspection failed")
        data = json.loads(result.stdout)
        report.update(data)
    except (OSError, ValueError, subprocess.SubprocessError):
        report["database_checks"] = {"status": "unavailable"}
    if retrieval is None:
        report["vector_index"] = {"status": "invalid_configuration"}
    return report
